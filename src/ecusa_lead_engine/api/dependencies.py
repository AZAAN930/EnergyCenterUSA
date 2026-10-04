"""FastAPI dependencies for database-backed Phase 3 services."""

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.adapters.intents import ConversationIntentParser, IntentParser
from ecusa_lead_engine.repositories.conversations import ConversationRepository
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.repositories.schedules import ScheduleRepository
from ecusa_lead_engine.services.conversations import ConversationReadService, ConversationService
from ecusa_lead_engine.services.jobs import (
    JobCancellationService,
    JobCreationService,
    JobReadService,
    RecordingJobCreationService,
    dispatch_committed_job,
)
from ecusa_lead_engine.services.schedules import ScheduleService


async def get_job_creation_service(request: Request) -> AsyncIterator[JobCreationService]:
    """Provide one transaction-scoped shared job creation service."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database configuration is unavailable",
        )
    async with session_factory.begin() as session:
        service = RecordingJobCreationService(JobRepository(session))
        yield service
    if service.created_job is not None:
        await dispatch_committed_job(service.created_job, request.app.state.job_publisher)


async def get_job_read_service(request: Request) -> AsyncIterator[JobReadService]:
    """Provide a read-only durable job snapshot service."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database configuration is unavailable",
        )
    async with session_factory() as session:
        yield JobReadService(JobRepository(session))


def get_job_cancellation_service(request: Request) -> JobCancellationService:
    """Compose cancellation around its own commit-before-notification transaction."""
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database configuration is unavailable",
        )
    emitter = getattr(request.app.state, "job_progress_emitter", None)
    return JobCancellationService(
        session_factory,
        progress_emission=emitter.emit if emitter is not None else None,
    )


def get_intent_parser(request: Request) -> IntentParser:
    """Return the configured parser without making parser choice part of the route."""
    parser: IntentParser | None = getattr(request.app.state, "intent_parser", None)
    if parser is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="natural-language parsing is not configured",
        )
    return parser


def get_conversation_service(request: Request) -> ConversationService:
    """Compose durable conversational intake without opening a long transaction."""
    settings = request.app.state.settings
    session_factory = request.app.state.session_factory
    parser: ConversationIntentParser | None = request.app.state.intent_parser
    location_resolver = request.app.state.location_resolver
    if session_factory is None:
        raise HTTPException(status_code=503, detail="database configuration is unavailable")
    if parser is None or not hasattr(parser, "parse_patch"):
        raise HTTPException(status_code=503, detail="conversation parser is not configured")
    if location_resolver is None:
        raise HTTPException(status_code=503, detail="postal data file is not configured")
    if not settings.conversation_postal_data_file.is_file():
        raise HTTPException(status_code=503, detail="postal data file is unavailable")
    return ConversationService(
        session_factory,
        parser,
        location_resolver,
        retention_days=settings.conversation_retention_days,
        history_limit=settings.conversation_history_limit,
        replay_limit=settings.conversation_replay_limit,
        resolved_zip_limit=settings.conversation_resolved_zip_limit,
        message_max_length=settings.conversation_message_max_length,
        llm_context_max_chars=settings.conversation_llm_context_max_chars,
        job_publisher=request.app.state.job_publisher,
    )


async def get_conversation_read_service(
    request: Request,
    company_id: UUID,
) -> AsyncIterator[ConversationReadService]:
    """Provide recovery reads without requiring parser or postal services."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database configuration is unavailable",
        )
    async with session_factory() as session:
        yield ConversationReadService(
            ConversationRepository(session, company_id),
            history_limit=request.app.state.settings.conversation_history_limit,
        )


async def get_schedule_service(request: Request) -> AsyncIterator[ScheduleService]:
    """Provide schedule and job operations in one transaction-scoped session."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="database configuration is unavailable",
        )
    async with session_factory.begin() as session:
        job_creation = RecordingJobCreationService(JobRepository(session))
        yield ScheduleService(
            ScheduleRepository(session),
            job_creation,
        )
    if job_creation.created_job is not None:
        await dispatch_committed_job(job_creation.created_job, request.app.state.job_publisher)
