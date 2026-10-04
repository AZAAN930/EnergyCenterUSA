"""Durable conversational intake without scraper execution."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.adapters.intents import (
    ConversationIntentParser,
    IntentParserError,
)
from ecusa_lead_engine.core.metrics import (
    CONVERSATION_CLARIFICATIONS,
    CONVERSATION_CONFIRMED_JOBS,
    CONVERSATION_LOCATION_FAILURES,
    CONVERSATION_MESSAGES,
    CONVERSATION_PARSE_FAILURES,
    CONVERSATION_REPLAY_HITS,
)
from ecusa_lead_engine.db.models import SYSTEM_USER_ID, Conversation
from ecusa_lead_engine.dispatch.publisher import JobPublisher
from ecusa_lead_engine.locations import (
    LocationResolutionStatus,
    LocationResolver,
)
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    ConversationMessageRequest,
    ConversationMissingField,
    ConversationRecoveryResponse,
    ConversationResponse,
    ConversationStatus,
    ConversationSummary,
    IntentAction,
    IntentField,
    IntentPatch,
    PendingConversationRequest,
    ProcessedConversationMessage,
    RequestSummary,
    validate_conversation_transition,
)
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.repositories.conversations import ConversationRepository
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.jobs import JobCreationService, dispatch_committed_job

ZIP_PATTERN = re.compile(r"(?<!\d)\d{5}(?!\d)")
TERMINAL_STATES = {
    ConversationStatus.CANCELLED,
    ConversationStatus.EXPIRED,
    ConversationStatus.FAILED,
}
CONFIRMATION_PHRASES = frozenset(
    {
        "confirm",
        "go ahead",
        "proceed",
        "run it",
        "start",
        "start search",
        "start the search",
        "yes",
        "yes start",
        "yes start the search",
    }
)


def _unambiguous_confirmation(message: str) -> bool:
    return " ".join(re.findall(r"[a-z0-9]+", message.casefold())) in CONFIRMATION_PHRASES


def request_summary(pending: PendingConversationRequest) -> RequestSummary:
    """Map authoritative pending intent into the shared public request shape."""
    return RequestSummary(
        target_leads=pending.target_leads,
        zip_codes=pending.usable_zip_codes,
        location=pending.resolved_location or pending.location,
        business_types=pending.business_types,
        exclusions=pending.exclusions,
    )


class ConversationReader(Protocol):
    async def require(self, conversation_id: UUID) -> Conversation: ...

    async def list_recent(self, owner_user_id: UUID, limit: int) -> list[Conversation]: ...


class ConversationReadService:
    """Read one durable conversation without invoking intake or mutating state."""

    def __init__(
        self,
        repository: ConversationReader,
        *,
        history_limit: int,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._history_limit = history_limit
        self._now = now or (lambda: datetime.now(UTC))

    async def get_conversation(self, conversation_id: UUID) -> ConversationRecoveryResponse:
        conversation = await self._repository.require(conversation_id)
        return ConversationRecoveryResponse(
            conversation_id=conversation.id,
            state=ConversationStatus(conversation.status),
            messages=list(conversation.messages[-self._history_limit :]),
            missing_fields=list(conversation.missing_fields),
            structured_request=request_summary(conversation.pending_request),
            job_id=conversation.job_id,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            expires_at=conversation.expires_at,
            is_expired=conversation.expires_at <= self._now().replace(tzinfo=None),
        )

    async def list_recent(self, owner_user_id: UUID, limit: int) -> list[ConversationSummary]:
        conversations = await self._repository.list_recent(owner_user_id, limit)
        return [
            ConversationSummary(
                conversation_id=conversation.id,
                title=next(
                    (
                        message.content
                        for message in conversation.messages
                        if message.role == "user" and message.content.strip().lower() != "start"
                    ),
                    "New lead search",
                )[:100],
                state=ConversationStatus(conversation.status),
                job_id=conversation.job_id,
                updated_at=conversation.updated_at,
            )
            for conversation in conversations
        ]


class ConversationConflictError(RuntimeError):
    """A concurrent message advanced the conversation first."""


class ConversationProcessingError(RuntimeError):
    """The parser or resolver could not safely process the message."""


class ConversationService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        parser: ConversationIntentParser,
        location_resolver: LocationResolver,
        *,
        retention_days: int,
        history_limit: int,
        replay_limit: int,
        resolved_zip_limit: int,
        message_max_length: int,
        llm_context_max_chars: int,
        job_publisher: JobPublisher | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._parser = parser
        self._resolver = location_resolver
        self._retention_days = retention_days
        self._history_limit = history_limit
        self._replay_limit = replay_limit
        self._resolved_zip_limit = resolved_zip_limit
        self._message_max_length = message_max_length
        self._llm_context_max_chars = llm_context_max_chars
        self._job_publisher = job_publisher
        self._now = now or (lambda: datetime.now(UTC))
        self._company_id: UUID | None = None

    async def handle(self, request: ConversationMessageRequest) -> ConversationResponse:
        self._company_id = request.company_id or UUID(int=0)
        if len(request.message) > self._message_max_length:
            raise ConversationProcessingError("conversation message exceeds the configured limit")
        conversation = await self._load_or_create(
            request.conversation_id,
            request.client_message_id,
            request.user_id or SYSTEM_USER_ID,
        )
        if conversation.owner_user_id != (request.user_id or SYSTEM_USER_ID):
            raise ConversationConflictError("conversation belongs to a different user")
        repository_replay = ConversationRepository.replay(conversation, request.client_message_id)
        if repository_replay is not None:
            CONVERSATION_REPLAY_HITS.inc()
            return repository_replay
        CONVERSATION_MESSAGES.inc()
        current_status = ConversationStatus(conversation.status)
        if current_status is ConversationStatus.JOB_CREATED:
            finished_job = await self._finished_job(conversation.job_id)
            if finished_job is None:
                return self._terminal_response(conversation, current_status)
            conversation.messages = self._bounded_history(
                [
                    *conversation.messages,
                    ConversationMessage(
                        role="assistant",
                        content=self._finished_job_message(finished_job),
                        job_id=finished_job.id,
                        job_status=JobStatus(finished_job.status),
                        target_leads=finished_job.requested_total,
                        delivered_leads=finished_job.delivered_count,
                    ),
                ]
            )
            current_status = ConversationStatus.COLLECTING
        if current_status in TERMINAL_STATES:
            return self._terminal_response(conversation, current_status)
        now = self._now()
        if conversation.expires_at <= now.replace(tzinfo=None):
            return await self._expire(conversation, request)

        history = list(conversation.messages)
        if (
            current_status is ConversationStatus.AWAITING_CONFIRMATION
            and _unambiguous_confirmation(request.message)
        ):
            patch = IntentPatch(action=IntentAction.CONFIRM)
        else:
            try:
                patch = await self._parser.parse_patch(
                    request.message,
                    self._bounded_llm_history(history),
                )
            except IntentParserError as exc:
                CONVERSATION_PARSE_FAILURES.inc()
                raise ConversationProcessingError(
                    "conversation intent could not be interpreted"
                ) from exc

        try:
            pending, location_problem = await self._apply_patch(
                conversation.pending_request,
                patch,
                request.message,
                request.trusted_location_hint,
            )
        except (OSError, UnicodeError) as exc:
            CONVERSATION_LOCATION_FAILURES.inc()
            raise ConversationProcessingError("postal location data is unavailable") from exc
        missing = pending.missing_fields
        if patch.action is IntentAction.CANCEL:
            target_status = ConversationStatus.CANCELLED
        elif missing:
            target_status = ConversationStatus.COLLECTING
        else:
            target_status = ConversationStatus.AWAITING_CONFIRMATION
        validate_conversation_transition(current_status, target_status)

        if (
            patch.action is IntentAction.CONFIRM
            and current_status is ConversationStatus.AWAITING_CONFIRMATION
            and not missing
        ):
            validate_conversation_transition(
                current_status,
                ConversationStatus.JOB_CREATED,
            )
            return await self._create_job(conversation, request, pending)

        assistant = self._assistant_message(
            target_status,
            pending,
            missing,
            location_problem=location_problem,
            action=patch.action,
            suggested=patch.assistant_message,
        )
        if missing:
            CONVERSATION_CLARIFICATIONS.inc()
        if location_problem in {
            LocationResolutionStatus.AMBIGUOUS,
            LocationResolutionStatus.UNKNOWN,
        }:
            CONVERSATION_LOCATION_FAILURES.inc()
        response = self._response(conversation.id, target_status, assistant, pending)
        messages = self._bounded_messages(history, request.message, assistant)
        processed = self._bounded_replays(
            conversation.processed_messages,
            request.client_message_id,
            response,
        )
        return await self._persist_update(
            conversation.id,
            expected_version=conversation.version,
            status=target_status,
            pending=pending,
            messages=messages,
            processed=processed,
            client_message_id=request.client_message_id,
            replay=response,
        )

    async def _load_or_create(
        self,
        conversation_id: UUID | None,
        client_message_id: str,
        owner_user_id: UUID,
    ):
        if conversation_id is not None:
            async with self._session_factory.begin() as session:
                return await ConversationRepository(session, self._company_id).require(
                    conversation_id
                )
        initial_id = uuid5(
            NAMESPACE_URL,
            f"ecusa-lead-engine:conversation:{self._company_id}:{owner_user_id}:{client_message_id}",
        )
        try:
            async with self._session_factory.begin() as session:
                return await ConversationRepository(session, self._company_id).create(
                    conversation_id=initial_id,
                    owner_user_id=owner_user_id,
                    expires_at=self._now().replace(tzinfo=None)
                    + timedelta(days=self._retention_days),
                )
        except IntegrityError:
            async with self._session_factory.begin() as session:
                return await ConversationRepository(session, self._company_id).require(initial_id)

    async def _apply_patch(
        self,
        current: PendingConversationRequest,
        patch: IntentPatch,
        raw_message: str,
        trusted_location_hint: str | None,
    ) -> tuple[PendingConversationRequest, LocationResolutionStatus | None]:
        values = current.model_dump()
        supplied = set(patch.provided_fields)
        literal_zips = list(dict.fromkeys(ZIP_PATTERN.findall(raw_message)))
        if IntentField.TARGET_LEADS in supplied:
            values["target_leads"] = patch.target_leads
        if IntentField.BUSINESS_TYPES in supplied:
            values["business_types"] = patch.business_types
            values["search_query_terms"] = patch.search_query_terms
        if IntentField.EXCLUSIONS in supplied:
            values["exclusions"] = patch.exclusions
        if literal_zips:
            values["user_zip_codes"] = literal_zips
            values["location"] = None
            values["resolved_zip_codes"] = []
            values["resolved_location"] = None
        location_problem: LocationResolutionStatus | None = None
        if IntentField.LOCATION in supplied and not literal_zips:
            location = patch.location or ""
            if location.casefold() in {"around here", "near me", "this area"}:
                location = trusted_location_hint or ""
            values["location"] = location or None
            values["user_zip_codes"] = []
            values["resolved_zip_codes"] = []
            values["resolved_location"] = None
            if location:
                resolution = await self._resolver.resolve(
                    location,
                    limit=self._resolved_zip_limit,
                )
                location_problem = resolution.status
                if resolution.status is LocationResolutionStatus.RESOLVED:
                    values["resolved_zip_codes"] = resolution.zip_codes
                    values["resolved_location"] = resolution.display_name
        return PendingConversationRequest.model_validate(values), location_problem

    async def _create_job(
        self,
        conversation,
        request: ConversationMessageRequest,
        pending: PendingConversationRequest,
    ) -> ConversationResponse:
        scrape_request = ScrapeRequest(
            company_id=self._company_id,
            target_leads=pending.target_leads,
            zip_codes=pending.usable_zip_codes,
            business_types=pending.business_types,
            exclusions=pending.exclusions,
            search_query_terms=pending.search_query_terms,
            user_id=conversation.owner_user_id,
        )
        user_messages = self._bounded_history(
            [*conversation.messages, ConversationMessage(role="user", content=request.message)]
        )
        async with self._session_factory.begin() as session:
            repository = ConversationRepository(session, self._company_id)
            replay = ConversationRepository.replay(
                await repository.require(conversation.id), request.client_message_id
            )
            if replay is not None:
                return replay
            locked = await repository.update_if_version(
                conversation.id,
                expected_version=conversation.version,
                status=ConversationStatus.AWAITING_CONFIRMATION,
                pending_request=pending,
                missing_fields=[],
                messages=user_messages,
                processed_messages=conversation.processed_messages,
                last_client_message_id=request.client_message_id,
            )
            if not locked:
                latest = await repository.require(conversation.id)
                replay = ConversationRepository.replay(latest, request.client_message_id)
                if replay is not None:
                    return replay
                raise ConversationConflictError("conversation changed concurrently")
            jobs = JobRepository(session)
            await jobs.ensure_daily_prospect_capacity(
                conversation.owner_user_id,
                scrape_request.target_leads,
                request.daily_prospect_limit,
                self._company_id,
            )
            job = await JobCreationService(jobs).create(
                scrape_request,
                RequestSource.NATURAL_LANGUAGE,
                correlation_id=(
                    f"conversation:{conversation.id}:"
                    f"{uuid5(conversation.id, request.client_message_id)}"
                ),
            )
            assistant = f"Request confirmed. Job {job.job_id} was created."
            response = self._response(
                conversation.id,
                ConversationStatus.JOB_CREATED,
                assistant,
                pending,
                job_id=job.job_id,
            )
            messages = self._bounded_history(
                [*user_messages, ConversationMessage(role="assistant", content=assistant)]
            )
            processed = self._bounded_replays(
                conversation.processed_messages,
                request.client_message_id,
                response,
            )
            await repository.finish_job_created(
                conversation.id,
                job_id=job.job_id,
                messages=messages,
                processed_messages=processed,
            )
            CONVERSATION_CONFIRMED_JOBS.inc()
        await dispatch_committed_job(job, self._job_publisher)
        return response

    async def _persist_update(
        self,
        conversation_id: UUID,
        *,
        expected_version: int,
        status: ConversationStatus,
        pending: PendingConversationRequest,
        messages: list[ConversationMessage],
        processed: list[ProcessedConversationMessage],
        client_message_id: str,
        replay: ConversationResponse,
    ) -> ConversationResponse:
        async with self._session_factory.begin() as session:
            repository = ConversationRepository(session, self._company_id)
            current = await repository.require(conversation_id)
            existing = ConversationRepository.replay(current, client_message_id)
            if existing is not None:
                return existing
            updated = await repository.update_if_version(
                conversation_id,
                expected_version=expected_version,
                status=status,
                pending_request=pending,
                missing_fields=pending.missing_fields,
                messages=messages,
                processed_messages=processed,
                last_client_message_id=client_message_id,
            )
            if not updated:
                latest = await repository.require(conversation_id)
                existing = ConversationRepository.replay(latest, client_message_id)
                if existing is not None:
                    return existing
                raise ConversationConflictError("conversation changed concurrently")
        return replay

    async def _expire(
        self,
        conversation,
        request: ConversationMessageRequest,
    ) -> ConversationResponse:
        validate_conversation_transition(
            ConversationStatus(conversation.status),
            ConversationStatus.EXPIRED,
        )
        pending = conversation.pending_request
        response = self._response(
            conversation.id,
            ConversationStatus.EXPIRED,
            "This conversation has expired. Start a new conversation.",
            pending,
        )
        return await self._persist_update(
            conversation.id,
            expected_version=conversation.version,
            status=ConversationStatus.EXPIRED,
            pending=pending,
            messages=self._bounded_messages(
                conversation.messages, request.message, response.assistant_message
            ),
            processed=self._bounded_replays(
                conversation.processed_messages, request.client_message_id, response
            ),
            client_message_id=request.client_message_id,
            replay=response,
        )

    def _assistant_message(
        self,
        status: ConversationStatus,
        pending: PendingConversationRequest,
        missing: list[ConversationMissingField],
        *,
        location_problem: LocationResolutionStatus | None,
        action: IntentAction,
        suggested: str | None,
    ) -> str:
        if status is ConversationStatus.CANCELLED:
            return "The request was cancelled."
        if location_problem is LocationResolutionStatus.AMBIGUOUS:
            return "That city is ambiguous. Please provide the city and state or a ZIP code."
        if location_problem is LocationResolutionStatus.UNKNOWN:
            return "I could not resolve that location. Please provide a city and state or ZIP code."
        if ConversationMissingField.LOCATION in missing:
            return self._safe_conversational_message(
                suggested,
                "What city and state or ZIP code should I search?",
            )
        if ConversationMissingField.TARGET_LEADS in missing:
            return self._safe_conversational_message(
                suggested,
                "How many leads should I find?",
            )
        if action is IntentAction.STATUS:
            return self._summary(pending)
        return f"{self._summary(pending)} Start?"

    @staticmethod
    def _safe_conversational_message(suggested: str | None, required: str) -> str:
        """Permit friendly model wording without replacing required clarification."""
        if not suggested:
            return required
        cleaned = " ".join(suggested.split())
        if cleaned.casefold() == required.casefold():
            return required
        return f"{cleaned} {required}"

    @staticmethod
    def _summary(pending: PendingConversationRequest) -> str:
        business = (
            ", ".join(pending.business_types) if pending.business_types else "commercial businesses"
        )
        location = pending.resolved_location or ", ".join(pending.usable_zip_codes)
        exclusions = f", excluding {', '.join(pending.exclusions)}" if pending.exclusions else ""
        return f"Ready to find {pending.target_leads} {business} across {location}{exclusions}."

    @staticmethod
    def _response(
        conversation_id: UUID,
        status: ConversationStatus,
        assistant: str,
        pending: PendingConversationRequest,
        *,
        job_id: UUID | None = None,
    ) -> ConversationResponse:
        return ConversationResponse(
            conversation_id=conversation_id,
            state=status,
            assistant_message=assistant,
            missing_fields=pending.missing_fields,
            structured_request=request_summary(pending),
            job_id=job_id,
        )

    def _bounded_messages(
        self, existing: list[ConversationMessage], user: str, assistant: str
    ) -> list[ConversationMessage]:
        return self._bounded_history(
            [
                *existing,
                ConversationMessage(role="user", content=user),
                ConversationMessage(role="assistant", content=assistant),
            ]
        )

    def _bounded_history(self, messages: list[ConversationMessage]) -> list[ConversationMessage]:
        return messages[-self._history_limit :]

    def _bounded_llm_history(
        self,
        messages: list[ConversationMessage],
    ) -> list[ConversationMessage]:
        remaining = self._llm_context_max_chars
        selected: list[ConversationMessage] = []
        for message in reversed(messages[-self._history_limit :]):
            if remaining <= 0:
                break
            content = message.content[-remaining:]
            selected.append(message.model_copy(update={"content": content}))
            remaining -= len(content)
        selected.reverse()
        return selected

    def _bounded_replays(
        self,
        existing: list[ProcessedConversationMessage],
        client_message_id: str,
        response: ConversationResponse,
    ) -> list[ProcessedConversationMessage]:
        return [
            *existing,
            ProcessedConversationMessage(client_message_id=client_message_id, response=response),
        ][-self._replay_limit :]

    async def _finished_job(self, job_id: UUID | None):
        if job_id is None:
            return None
        async with self._session_factory.begin() as session:
            job = await JobRepository(session).require(job_id)
        return (
            job
            if JobStatus(job.status)
            in {
                JobStatus.COMPLETED,
                JobStatus.PARTIALLY_COMPLETED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
            }
            else None
        )

    @staticmethod
    def _finished_job_message(job) -> str:
        if JobStatus(job.status) is JobStatus.COMPLETED:
            return "All requested prospects were delivered"
        if JobStatus(job.status) is JobStatus.PARTIALLY_COMPLETED:
            return f"{job.delivered_count} prospects were delivered"
        if JobStatus(job.status) is JobStatus.CANCELLED:
            return "Search stopped; delivered prospects were preserved"
        return job.failure_summary or "The search encountered a system error"

    @staticmethod
    def _terminal_response(conversation, status: ConversationStatus) -> ConversationResponse:
        message = {
            ConversationStatus.JOB_CREATED: (
                "This search is still running. Wait for it to finish before sending another "
                "request."
            ),
            ConversationStatus.CANCELLED: "This conversation was cancelled.",
            ConversationStatus.EXPIRED: "This conversation has expired.",
            ConversationStatus.FAILED: "This conversation cannot continue.",
        }[status]
        return ConversationService._response(
            conversation.id,
            status,
            message,
            conversation.pending_request,
            job_id=conversation.job_id,
        )
