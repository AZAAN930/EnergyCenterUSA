"""Shared durable job lifecycle services."""

from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID, uuid4

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.db.models import SYSTEM_USER_ID, Job
from ecusa_lead_engine.dispatch.publisher import JobPublisher
from ecusa_lead_engine.models.jobs import (
    DailyProspectQuotaResponse,
    JobRecoveryResponse,
    JobResponse,
)
from ecusa_lead_engine.models.persistence import (
    JobCreate,
    JobStatus,
    ZipProgress,
    ZipState,
    ZipStatus,
)
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.errors import JobCancellationConflictError
from ecusa_lead_engine.repositories.jobs import JobRepository

logger = structlog.get_logger(__name__)


class JobWriter(Protocol):
    """Minimum persistence capability required by job creation."""

    async def create(self, values: JobCreate) -> Job: ...


class JobReader(Protocol):
    async def require(self, job_id: UUID) -> Job: ...

    async def get_daily_prospect_usage(
        self, owner_user_id: UUID, company_id: UUID | None = None
    ) -> tuple[int, int]: ...


class JobReadService:
    """Return a cheap authoritative job-row snapshot without claiming work."""

    def __init__(self, repository: JobReader) -> None:
        self._repository = repository

    async def get_job(self, job_id: UUID, company_id: UUID | None = None) -> JobRecoveryResponse:
        job = (
            await self._repository.require(job_id)
            if company_id is None
            else await self._repository.require(job_id, company_id)
        )
        status = JobStatus(job.status)
        progress = list(job.zip_state.root.values())
        current = [
            item.zip_code
            for item in progress
            if item.status is ZipStatus.RUNNING and not item.discovery_exhausted
        ]
        return JobRecoveryResponse(
            company_id=getattr(job, "company_id", None) or UUID(int=0),
            job_id=job.id,
            status=status,
            target_leads=job.requested_total,
            verified_leads=job.verified_count,
            reserved_leads=job.reserved_count,
            delivered_leads=job.delivered_count,
            serper_requests=job.serper_request_count,
            current_zip=(current[0] if status is JobStatus.RUNNING and len(current) == 1 else None),
            total_zips=len(job.requested_zip_codes),
            exhausted_zips=sum(
                item.discovery_exhausted or item.status is ZipStatus.EXHAUSTED for item in progress
            ),
            failure_summary=job.failure_summary,
            created_at=job.created_at,
            started_at=job.started_at,
            updated_at=job.updated_at,
            completed_at=job.completed_at,
        )

    async def get_daily_quota(
        self,
        owner_user_id: UUID,
        daily_limit: int | None,
        company_id: UUID | None = None,
    ) -> DailyProspectQuotaResponse:
        used, reserved = (
            await self._repository.get_daily_prospect_usage(owner_user_id)
            if company_id is None
            else await self._repository.get_daily_prospect_usage(owner_user_id, company_id)
        )
        return DailyProspectQuotaResponse(
            daily_limit=daily_limit,
            used_today=used,
            reserved=reserved,
            remaining=(None if daily_limit is None else max(0, daily_limit - used - reserved)),
        )


class JobCancellationService:
    """Commit durable cancellation before emitting its authoritative snapshot."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        progress_emission: Callable[[UUID], Awaitable[bool]] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._progress_emission = progress_emission

    async def cancel(self, job_id: UUID, company_id: UUID | None = None) -> JobRecoveryResponse:
        logger.info(
            "job_cancel_requested",
            job_id=str(job_id),
            previous_status=None,
            resulting_status=None,
        )
        async with self._session_factory.begin() as session:
            repository = JobRepository(session)
            result = (
                await repository.cancel(job_id)
                if company_id is None
                else await repository.cancel(job_id, company_id)
            )
            if not result.changed and result.previous_status is not JobStatus.CANCELLED:
                logger.info(
                    "job_cancel_already_terminal",
                    job_id=str(job_id),
                    previous_status=result.previous_status.value,
                    resulting_status=result.previous_status.value,
                )
                raise JobCancellationConflictError(
                    f"job {job_id} is already terminal as {result.previous_status.value}"
                )

        if result.changed:
            try:
                async with self._session_factory.begin() as session:
                    await CandidateRepository(session).cancel_pending_deliveries(job_id)
            except Exception as exc:
                logger.warning(
                    "job_cancel_delivery_cleanup_failed",
                    job_id=str(job_id),
                    previous_status=result.previous_status.value,
                    resulting_status=JobStatus.CANCELLED.value,
                    error_type=type(exc).__name__,
                )

        if result.changed:
            logger.info(
                "job_cancelled",
                job_id=str(job_id),
                previous_status=result.previous_status.value,
                resulting_status=JobStatus.CANCELLED.value,
            )
        else:
            logger.info(
                "job_cancel_already_cancelled",
                job_id=str(job_id),
                previous_status=JobStatus.CANCELLED.value,
                resulting_status=JobStatus.CANCELLED.value,
            )
        await self._emit(
            job_id,
            required=result.changed,
            previous_status=result.previous_status,
        )
        async with self._session_factory() as session:
            return await JobReadService(JobRepository(session)).get_job(job_id, company_id)

    async def list_active(self) -> list[Job]:
        async with self._session_factory() as session:
            return await JobRepository(session).list_active()

    async def _emit(
        self,
        job_id: UUID,
        *,
        required: bool,
        previous_status: JobStatus,
    ) -> None:
        if self._progress_emission is None:
            return
        try:
            emitted = await self._progress_emission(job_id)
            if required and not emitted:
                logger.warning(
                    "job_cancel_progress_emit_failed",
                    job_id=str(job_id),
                    previous_status=previous_status.value,
                    resulting_status=JobStatus.CANCELLED.value,
                    error_type=None,
                )
        except Exception as exc:
            logger.warning(
                "job_cancel_progress_emit_failed",
                job_id=str(job_id),
                previous_status=previous_status.value,
                resulting_status=JobStatus.CANCELLED.value,
                error_type=type(exc).__name__,
            )


class JobCreationService:
    """Normalize provenance and initial ZIP state into one persisted job mapping."""

    def __init__(self, repository: JobWriter) -> None:
        self._repository = repository

    async def create(
        self,
        request: ScrapeRequest,
        source: RequestSource,
        correlation_id: str | None = None,
    ) -> JobResponse:
        resolved_correlation_id = correlation_id or str(uuid4())
        zip_state = ZipState(
            {
                zip_code: ZipProgress(
                    zip_code=zip_code,
                    discovery_query_terms=request.search_query_terms,
                )
                for zip_code in request.zip_codes
            }
        )
        job = await self._repository.create(
            JobCreate(
                company_id=request.company_id or UUID(int=0),
                correlation_id=resolved_correlation_id,
                owner_user_id=request.user_id or SYSTEM_USER_ID,
                request_source=source,
                requested_total=request.target_leads,
                business_types=request.business_types,
                exclusions=request.exclusions,
                requested_zip_codes=request.zip_codes,
                zip_state=zip_state,
            )
        )
        logger.info(
            "JOB_CREATED",
            job_id=str(job.id),
            correlation_id=job.correlation_id,
            status=job.status,
        )
        return JobResponse(
            company_id=getattr(job, "company_id", None) or UUID(int=0),
            owner_user_id=getattr(job, "owner_user_id", None) or SYSTEM_USER_ID,
            job_id=job.id,
            correlation_id=job.correlation_id,
            status=JobStatus(job.status),
            target_leads=job.requested_total,
            zip_codes=job.requested_zip_codes,
            business_types=job.business_types,
            exclusions=job.exclusions,
        )


class RecordingJobCreationService(JobCreationService):
    """Expose the created response to a transaction-owning post-commit boundary."""

    def __init__(self, repository: JobWriter) -> None:
        super().__init__(repository)
        self.created_job: JobResponse | None = None

    async def create(
        self,
        request: ScrapeRequest,
        source: RequestSource,
        correlation_id: str | None = None,
    ) -> JobResponse:
        self.created_job = await super().create(request, source, correlation_id)
        return self.created_job


async def dispatch_committed_job(
    job: JobResponse,
    publisher: JobPublisher | None,
) -> bool:
    """Publish only after the caller's transaction context has committed."""
    logger.info(
        "JOB_COMMIT_COMPLETED",
        job_id=str(job.job_id),
        correlation_id=job.correlation_id,
        status=job.status.value,
    )
    if publisher is None:
        return False
    return await publisher.publish(
        job.job_id,
        company_id=job.company_id,
        owner_user_id=job.owner_user_id,
        correlation_id=job.correlation_id,
    )
