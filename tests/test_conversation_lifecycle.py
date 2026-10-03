"""Durable conversation lifecycle tests using in-memory repository fakes."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from pytest import MonkeyPatch

import ecusa_lead_engine.services.conversations as conversation_module
from ecusa_lead_engine.adapters.intents import IntentParserError
from ecusa_lead_engine.locations import LocationResolution, LocationResolutionStatus
from ecusa_lead_engine.models.conversations import (
    ConversationMessageRequest,
    ConversationMissingField,
    ConversationResponse,
    ConversationStatus,
    IntentAction,
    IntentField,
    IntentPatch,
    PendingConversationRequest,
)
from ecusa_lead_engine.models.persistence import JobCreate, JobStatus
from ecusa_lead_engine.models.requests import RequestSource
from ecusa_lead_engine.repositories.errors import RecordNotFoundError
from ecusa_lead_engine.services.conversations import (
    ConversationConflictError,
    ConversationProcessingError,
    ConversationService,
)

CONVERSATION_ID = UUID("00000000-0000-0000-0000-000000000111")
JOB_ID = UUID("00000000-0000-0000-0000-000000000222")
NOW = datetime(2026, 9, 7, tzinfo=UTC)
SYSTEM_USER_ID = UUID(int=0)


@dataclass
class Store:
    conversations: dict[UUID, SimpleNamespace] = field(default_factory=dict)
    jobs: list[JobCreate] = field(default_factory=list)
    job_statuses: dict[UUID, JobStatus] = field(default_factory=dict)


class Transaction:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def __aenter__(self) -> Store:
        return self.store

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        del exc_type, exc, traceback


class SessionFactory:
    def __init__(self, store: Store) -> None:
        self.store = store

    def begin(self) -> Transaction:
        return Transaction(self.store)


class ConversationRepository:
    def __init__(self, store: Store, company_id: UUID | None = None) -> None:
        self.store = store
        self.company_id = company_id

    async def create(
        self,
        *,
        conversation_id: UUID,
        owner_user_id: UUID = SYSTEM_USER_ID,
        expires_at: datetime,
    ) -> SimpleNamespace:
        if conversation_id in self.store.conversations:
            return self.store.conversations[conversation_id]
        conversation = SimpleNamespace(
            id=conversation_id,
            company_id=self.company_id,
            owner_user_id=owner_user_id,
            status=ConversationStatus.COLLECTING.value,
            pending_request=PendingConversationRequest(),
            missing_fields=[
                ConversationMissingField.TARGET_LEADS,
                ConversationMissingField.LOCATION,
            ],
            messages=[],
            processed_messages=[],
            job_id=None,
            last_client_message_id=None,
            version=1,
            expires_at=expires_at,
        )
        self.store.conversations[conversation.id] = conversation
        return conversation

    async def get(self, conversation_id: UUID) -> SimpleNamespace | None:
        return self.store.conversations.get(conversation_id)

    async def require(self, conversation_id: UUID) -> SimpleNamespace:
        conversation = await self.get(conversation_id)
        if conversation is None:
            raise RecordNotFoundError("conversation was not found")
        return conversation

    @staticmethod
    def replay(
        conversation: SimpleNamespace,
        client_message_id: str,
    ) -> ConversationResponse | None:
        for item in reversed(conversation.processed_messages):
            if item.client_message_id == client_message_id:
                return item.response
        return None

    async def update_if_version(
        self,
        conversation_id: UUID,
        *,
        expected_version: int,
        status: ConversationStatus,
        pending_request: PendingConversationRequest,
        missing_fields: list[ConversationMissingField],
        messages,
        processed_messages,
        last_client_message_id: str,
    ) -> bool:
        conversation = await self.require(conversation_id)
        if conversation.version != expected_version:
            return False
        conversation.status = status.value
        conversation.pending_request = pending_request
        conversation.missing_fields = missing_fields
        conversation.messages = messages
        conversation.processed_messages = processed_messages
        conversation.last_client_message_id = last_client_message_id
        conversation.job_id = None
        conversation.version += 1
        return True

    async def finish_job_created(
        self,
        conversation_id: UUID,
        *,
        job_id: UUID,
        messages,
        processed_messages,
    ) -> None:
        conversation = await self.require(conversation_id)
        conversation.status = ConversationStatus.JOB_CREATED.value
        conversation.job_id = job_id
        conversation.messages = messages
        conversation.processed_messages = processed_messages


class JobRepository:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def ensure_daily_prospect_capacity(
        self,
        owner_user_id: UUID,
        requested: int,
        daily_prospect_limit: int | None,
        company_id: UUID,
    ) -> None:
        del owner_user_id, requested, daily_prospect_limit, company_id

    async def create(self, values: JobCreate) -> SimpleNamespace:
        self.store.jobs.append(values)
        self.store.job_statuses[JOB_ID] = JobStatus.PENDING
        return SimpleNamespace(
            id=JOB_ID,
            correlation_id=values.correlation_id,
            status=JobStatus.PENDING.value,
            requested_total=values.requested_total,
            requested_zip_codes=values.requested_zip_codes,
            business_types=values.business_types,
            exclusions=values.exclusions,
        )

    async def require(self, job_id: UUID) -> SimpleNamespace:
        status = self.store.job_statuses.get(job_id)
        if status is None:
            raise RecordNotFoundError("job was not found")
        return SimpleNamespace(
            id=job_id,
            status=status.value,
            requested_total=50,
            delivered_count=50,
            failure_summary=None,
        )


class Parser:
    def __init__(self, *patches: IntentPatch) -> None:
        self.patches = list(patches)
        self.calls = 0

    async def parse_patch(self, message, history) -> IntentPatch:
        del message, history
        self.calls += 1
        return self.patches.pop(0)


class BrokenParser:
    async def parse_patch(self, message, history) -> IntentPatch:
        del message, history
        raise IntentParserError("invalid structured output")


class Resolver:
    async def resolve(self, location: str, *, limit: int) -> LocationResolution:
        del location
        return LocationResolution(
            status=LocationResolutionStatus.RESOLVED,
            zip_codes=["43085", "43201"][:limit],
            display_name="Columbus, OH",
        )


def make_service(
    monkeypatch: MonkeyPatch,
    store: Store,
    parser,
    *,
    message_max_length: int = 100,
) -> ConversationService:
    monkeypatch.setattr(conversation_module, "ConversationRepository", ConversationRepository)
    monkeypatch.setattr(conversation_module, "JobRepository", JobRepository)
    return ConversationService(
        SessionFactory(store),
        parser,
        Resolver(),
        retention_days=30,
        history_limit=6,
        replay_limit=6,
        resolved_zip_limit=2,
        message_max_length=message_max_length,
        llm_context_max_chars=200,
        now=lambda: NOW,
    )


async def test_multiturn_confirmation_creates_one_natural_language_job(
    monkeypatch: MonkeyPatch,
) -> None:
    parser = Parser(
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.BUSINESS_TYPES],
            business_types=["restaurants"],
        ),
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.TARGET_LEADS],
            target_leads=30,
        ),
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.TARGET_LEADS],
            target_leads=50,
        ),
        IntentPatch(action=IntentAction.CONFIRM),
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.BUSINESS_TYPES],
            business_types=["electricians"],
        ),
        IntentPatch(action=IntentAction.CONFIRM),
    )
    store = Store()
    service = make_service(monkeypatch, store, parser)

    first = await service.handle(
        ConversationMessageRequest(
            client_message_id="one",
            message="Find restaurants in 43001",
        )
    )
    assert first.state is ConversationStatus.COLLECTING
    assert first.missing_fields == [ConversationMissingField.TARGET_LEADS]
    assert store.jobs == []

    # A new service instance reloads the authoritative state from the durable store.
    service = make_service(monkeypatch, store, parser)
    replay = await service.handle(
        ConversationMessageRequest(
            client_message_id="one",
            message="Find restaurants in 43001",
        )
    )
    assert replay == first
    assert parser.calls == 1

    awaiting = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="two",
            message="Make it 30",
        )
    )
    assert awaiting.state is ConversationStatus.AWAITING_CONFIRMATION
    assert awaiting.structured_request.business_types == ["restaurants"]
    assert awaiting.structured_request.zip_codes == ["43001"]
    assert store.jobs == []

    modified = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="three",
            message="Actually make it 50",
        )
    )
    assert modified.state is ConversationStatus.AWAITING_CONFIRMATION
    assert modified.structured_request.target_leads == 50
    assert modified.structured_request.business_types == ["restaurants"]
    assert store.jobs == []

    created = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="four",
            message="Go ahead",
        )
    )
    assert created.state is ConversationStatus.JOB_CREATED
    assert created.job_id == JOB_ID
    assert len(store.jobs) == 1
    assert store.jobs[0].request_source is RequestSource.NATURAL_LANGUAGE
    assert store.jobs[0].correlation_id.startswith(f"conversation:{first.conversation_id}:")

    repeated_confirmation = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="four",
            message="Go ahead",
        )
    )
    assert repeated_confirmation == created
    assert len(store.jobs) == 1

    still_running = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="five",
            message="Now find electricians",
        )
    )
    assert still_running.state is ConversationStatus.JOB_CREATED
    assert parser.calls == 4

    store.job_statuses[JOB_ID] = JobStatus.COMPLETED
    continued = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="five",
            message="Now find electricians",
        )
    )
    assert continued.conversation_id == first.conversation_id
    assert continued.state is ConversationStatus.AWAITING_CONFIRMATION
    assert continued.structured_request.business_types == ["electricians"]
    archived_job = store.conversations[first.conversation_id].messages[-3]
    assert archived_job.job_id == JOB_ID
    assert archived_job.job_status is JobStatus.COMPLETED
    assert store.conversations[first.conversation_id].job_id is None
    assert len(store.jobs) == 1

    second_created = await service.handle(
        ConversationMessageRequest(
            conversation_id=first.conversation_id,
            client_message_id="six",
            message="Start",
        )
    )
    assert second_created.state is ConversationStatus.JOB_CREATED
    assert len(store.jobs) == 2
    assert store.jobs[1].correlation_id.startswith(f"conversation:{first.conversation_id}:")
    assert store.jobs[1].correlation_id != store.jobs[0].correlation_id


async def test_complete_request_waits_for_confirmation_and_business_type_is_optional(
    monkeypatch: MonkeyPatch,
) -> None:
    store = Store()
    service = make_service(
        monkeypatch,
        store,
        Parser(
            IntentPatch(
                action=IntentAction.UPDATE_REQUEST,
                provided_fields=[IntentField.TARGET_LEADS],
                target_leads=5,
            )
        ),
    )

    response = await service.handle(
        ConversationMessageRequest(client_message_id="one", message="Find 5 around 43001")
    )

    assert response.state is ConversationStatus.AWAITING_CONFIRMATION
    assert response.structured_request.business_types == []
    assert store.jobs == []


async def test_conversation_identity_cannot_change_between_messages(
    monkeypatch: MonkeyPatch,
) -> None:
    first_user = UUID("00000000-0000-0000-0000-000000000301")
    second_user = UUID("00000000-0000-0000-0000-000000000302")
    store = Store()
    service = make_service(
        monkeypatch,
        store,
        Parser(IntentPatch(action=IntentAction.CANCEL)),
    )
    first = await service.handle(
        ConversationMessageRequest(
            client_message_id="identity-one",
            message="Cancel",
            user_id=first_user,
        )
    )

    with pytest.raises(ConversationConflictError, match="different user"):
        await service.handle(
            ConversationMessageRequest(
                conversation_id=first.conversation_id,
                client_message_id="identity-two",
                message="Status",
                user_id=second_user,
            )
        )

    assert store.conversations[first.conversation_id].owner_user_id == first_user


async def test_missing_location_requests_clarification_without_job(
    monkeypatch: MonkeyPatch,
) -> None:
    store = Store()
    service = make_service(
        monkeypatch,
        store,
        Parser(
            IntentPatch(
                action=IntentAction.UPDATE_REQUEST,
                provided_fields=[IntentField.TARGET_LEADS],
                target_leads=5,
            )
        ),
    )

    response = await service.handle(
        ConversationMessageRequest(client_message_id="one", message="Find 5 restaurants")
    )

    assert response.state is ConversationStatus.COLLECTING
    assert response.missing_fields == [ConversationMissingField.LOCATION]
    assert "city and state or ZIP" in response.assistant_message
    assert store.jobs == []


async def test_cancelled_conversation_never_creates_job(monkeypatch: MonkeyPatch) -> None:
    store = Store()
    service = make_service(
        monkeypatch,
        store,
        Parser(IntentPatch(action=IntentAction.CANCEL)),
    )

    response = await service.handle(
        ConversationMessageRequest(client_message_id="one", message="Cancel")
    )

    assert response.state is ConversationStatus.CANCELLED
    assert store.jobs == []


async def test_parser_failure_leaves_initial_durable_state_unchanged(
    monkeypatch: MonkeyPatch,
) -> None:
    store = Store()
    service = make_service(monkeypatch, store, BrokenParser())

    with pytest.raises(ConversationProcessingError, match="could not be interpreted"):
        await service.handle(
            ConversationMessageRequest(client_message_id="one", message="Find businesses")
        )

    conversation = next(iter(store.conversations.values()))
    assert conversation.status == ConversationStatus.COLLECTING.value
    assert conversation.pending_request == PendingConversationRequest()
    assert conversation.messages == []
    assert store.jobs == []


async def test_stale_update_cannot_overwrite_reloaded_conversation(
    monkeypatch: MonkeyPatch,
) -> None:
    store = Store()
    service = make_service(monkeypatch, store, Parser())
    repository = ConversationRepository(store)
    conversation = await repository.create(
        conversation_id=CONVERSATION_ID,
        expires_at=datetime(2026, 10, 7),
    )
    conversation.version = 2
    pending = PendingConversationRequest(target_leads=5, user_zip_codes=["43001"])
    response = service._response(
        conversation.id,
        ConversationStatus.AWAITING_CONFIRMATION,
        "Ready?",
        pending,
    )

    with pytest.raises(ConversationConflictError, match="changed concurrently"):
        await service._persist_update(
            conversation.id,
            expected_version=1,
            status=ConversationStatus.AWAITING_CONFIRMATION,
            pending=pending,
            messages=[],
            processed=[],
            client_message_id="stale",
            replay=response,
        )


async def test_service_message_limit_fails_before_durable_or_network_work(
    monkeypatch: MonkeyPatch,
) -> None:
    store = Store()
    parser = Parser()
    service = make_service(monkeypatch, store, parser, message_max_length=5)

    with pytest.raises(ConversationProcessingError, match="configured limit"):
        await service.handle(
            ConversationMessageRequest(client_message_id="one", message="too long")
        )

    assert parser.calls == 0
    assert store.conversations == {}
