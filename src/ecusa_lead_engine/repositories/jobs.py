"""Persistence operations for durable scrape jobs."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Update, and_, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.persistence import (
    JobCreate,
    JobStatus,
    ZipProgress,
    validate_job_transition,
)
from ecusa_lead_engine.repositories.errors import (
    ConcurrentStateChangeError,
    DailyProspectLimitExceededError,
    RecordNotFoundError,
)

DAILY_PROSPECT_CAPACITY_SQL = text(
    """
    SET NOCOUNT ON;
    DECLARE @lock_result int;
    DECLARE @lock_resource nvarchar(255) = CONCAT(
        'lead_scraper:daily-quota:',
        COALESCE(CONVERT(varchar(36), :company_id), 'legacy'), ':',
        CONVERT(varchar(36), :owner_user_id),
        ':',
        CONVERT(char(8), SYSUTCDATETIME(), 112)
    );
    EXEC @lock_result = sys.sp_getapplock
        @Resource = @lock_resource,
        @LockMode = 'Exclusive',
        @LockOwner = 'Transaction',
        @LockTimeout = 5000;
    IF @lock_result < 0 THROW 51020, 'Could not lock daily prospect quota.', 1;

    SELECT
        CAST(:daily_prospect_limit AS int) AS daily_prospect_limit,
        COALESCE((
            SELECT COUNT_BIG(*)
            FROM lead_scraper.candidates AS candidate
            INNER JOIN lead_scraper.jobs AS delivered_job ON delivered_job.id = candidate.job_id
            WHERE (:company_id IS NULL OR delivered_job.company_id = :company_id)
              AND delivered_job.owner_user_id = :owner_user_id
              AND candidate.processing_state = 'delivered'
              AND candidate.updated_at >= CONVERT(date, SYSUTCDATETIME())
              AND candidate.updated_at < DATEADD(day, 1, CONVERT(date, SYSUTCDATETIME()))
        ), 0) AS used_today,
        COALESCE((
            SELECT SUM(CASE
                WHEN active_job.requested_total > active_job.delivered_count
                THEN active_job.requested_total - active_job.delivered_count
                ELSE 0 END)
            FROM lead_scraper.jobs AS active_job
            WHERE (:company_id IS NULL OR active_job.company_id = :company_id)
              AND active_job.owner_user_id = :owner_user_id
              AND active_job.status IN ('pending', 'running')
        ), 0) AS reserved;
    """
)

DAILY_PROSPECT_USAGE_SQL = text(
    """
    SELECT
        COALESCE((
            SELECT COUNT_BIG(*)
            FROM lead_scraper.candidates AS candidate
            INNER JOIN lead_scraper.jobs AS delivered_job ON delivered_job.id = candidate.job_id
            WHERE (:company_id IS NULL OR delivered_job.company_id = :company_id)
              AND delivered_job.owner_user_id = :owner_user_id
              AND candidate.processing_state = 'delivered'
              AND candidate.updated_at >= CONVERT(date, SYSUTCDATETIME())
              AND candidate.updated_at < DATEADD(day, 1, CONVERT(date, SYSUTCDATETIME()))
        ), 0) AS used_today,
        COALESCE((
            SELECT SUM(CASE
                WHEN active_job.requested_total > active_job.delivered_count
                THEN active_job.requested_total - active_job.delivered_count
                ELSE 0 END)
            FROM lead_scraper.jobs AS active_job
            WHERE (:company_id IS NULL OR active_job.company_id = :company_id)
              AND active_job.owner_user_id = :owner_user_id
              AND active_job.status IN ('pending', 'running')
        ), 0) AS reserved;
    """
)

JOB_CLAIM_SQL = text(
    """
    ;WITH next_job AS (
        SELECT TOP (1) id
        FROM lead_scraper.jobs WITH (UPDLOCK, READPAST, ROWLOCK)
        WHERE status = 'pending'
           OR (status = 'running' AND (lease_expires_at IS NULL OR lease_expires_at <= :now))
        ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END,
                 COALESCE(lease_expires_at, created_at), created_at, id
    )
    UPDATE job WITH (ROWLOCK)
    SET status = 'running',
        started_at = COALESCE(started_at, SYSUTCDATETIME()),
        lease_owner = :lease_owner,
        lease_expires_at = :lease_expires_at,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    FROM lead_scraper.jobs AS job
    INNER JOIN next_job ON next_job.id = job.id;
    """
)

JOB_CLAIM_BY_ID_SQL = text(
    """
    UPDATE lead_scraper.jobs WITH (UPDLOCK, ROWLOCK)
    SET status = 'running',
        started_at = COALESCE(started_at, SYSUTCDATETIME()),
        lease_owner = :lease_owner,
        lease_expires_at = :lease_expires_at,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    WHERE id = :job_id
      AND (:company_id IS NULL OR company_id = :company_id)
      AND (:owner_user_id IS NULL OR owner_user_id = :owner_user_id)
      AND (status = 'pending'
           OR (status = 'running' AND (lease_expires_at IS NULL OR lease_expires_at <= :now)));
    """
)

JOB_CANCEL_SQL = text(
    """
    UPDATE lead_scraper.jobs WITH (UPDLOCK, ROWLOCK)
    SET status = CASE
            WHEN delivered_count >= requested_total THEN 'completed'
            ELSE 'cancelled'
        END,
        completed_at = SYSUTCDATETIME(),
        lease_owner = NULL,
        lease_expires_at = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT deleted.status
    WHERE id = :job_id
      AND (:company_id IS NULL OR company_id = :company_id)
      AND status IN ('pending', 'running');
    """
)


@dataclass(frozen=True, slots=True)
class JobCancellationResult:
    job: Job
    previous_status: JobStatus
    changed: bool


def database_datetime(value: datetime) -> datetime:
    """Normalize UTC timestamps for SQL Server datetime2 comparisons."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def build_reserve_slot_statement(job_id: UUID) -> Update:
    """Build the single conditional UPDATE that guards the global target."""
    return (
        update(Job)
        .where(
            Job.id == job_id,
            Job.status == JobStatus.RUNNING.value,
            Job.reserved_count < Job.requested_total,
        )
        .values(reserved_count=Job.reserved_count + 1, updated_at=text("SYSUTCDATETIME()"))
        .returning(Job.reserved_count)
    )


def build_zip_progress_statement(
    job_id: UUID,
    progress: ZipProgress,
    *,
    expected_query_index: int | None = None,
    expected_next_page: int | None = None,
) -> Update:
    """Build an atomic, optionally compare-and-update ZIP progress statement."""
    path = f'$."{progress.zip_code}"'
    payload = progress.model_dump_json()
    predicates = [
        Job.id == job_id,
        func.JSON_VALUE(Job.zip_state, f"{path}.zip_code") == progress.zip_code,
    ]
    if expected_query_index is not None:
        predicates.append(
            func.JSON_VALUE(Job.zip_state, f"{path}.discovery_query_index")
            == str(expected_query_index)
        )
    if expected_next_page is not None:
        predicates.append(
            func.JSON_VALUE(Job.zip_state, f"{path}.discovery_next_page") == str(expected_next_page)
        )
    return (
        update(Job)
        .where(*predicates)
        .values(
            zip_state=func.JSON_MODIFY(Job.zip_state, path, func.JSON_QUERY(payload)),
            updated_at=text("SYSUTCDATETIME()"),
        )
    )


def build_increment_serper_requests_statement(job_id: UUID) -> Update:
    """Authorize and count one provider request only while its job is running."""
    return (
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING.value)
        .values(
            serper_request_count=Job.serper_request_count + 1,
            updated_at=text("SYSUTCDATETIME()"),
        )
        .returning(Job.serper_request_count)
    )


def build_increment_google_places_requests_statement(job_id: UUID) -> Update:
    """Authorize and count one Google Places request while its job is running."""
    return (
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING.value)
        .values(
            google_places_request_count=Job.google_places_request_count + 1,
            updated_at=text("SYSUTCDATETIME()"),
        )
        .returning(Job.google_places_request_count)
    )


def build_increment_address_validation_requests_statement(job_id: UUID) -> Update:
    """Authorize and count one Google Address Validation request."""
    return (
        update(Job)
        .where(Job.id == job_id, Job.status == JobStatus.RUNNING.value)
        .values(
            address_validation_request_count=Job.address_validation_request_count + 1,
            updated_at=text("SYSUTCDATETIME()"),
        )
        .returning(Job.address_validation_request_count)
    )


class JobRepository:
    """Focused job persistence; transaction ownership remains with the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, values: JobCreate) -> Job:
        job = Job(
            company_id=values.company_id,
            correlation_id=values.correlation_id,
            owner_user_id=values.owner_user_id,
            request_source=values.request_source.value,
            requested_total=values.requested_total,
            business_types=values.business_types,
            exclusions=values.exclusions,
            requested_zip_codes=values.requested_zip_codes,
            zip_state=values.zip_state,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def ensure_daily_prospect_capacity(
        self,
        owner_user_id: UUID,
        requested: int,
        daily_prospect_limit: int | None,
        company_id: UUID | None = None,
    ) -> None:
        if daily_prospect_limit is None:
            return
        row = (
            await self._session.execute(
                DAILY_PROSPECT_CAPACITY_SQL,
                {
                    "owner_user_id": owner_user_id,
                    "company_id": company_id,
                    "daily_prospect_limit": daily_prospect_limit,
                },
            )
        ).one_or_none()
        if row is None:
            raise RuntimeError("Daily prospect capacity could not be read.")
        limit, used, reserved = map(int, row)
        if requested > max(0, limit - used - reserved):
            raise DailyProspectLimitExceededError(
                limit=limit,
                used=used,
                reserved=reserved,
                requested=requested,
            )

    async def get_daily_prospect_usage(
        self, owner_user_id: UUID, company_id: UUID | None = None
    ) -> tuple[int, int]:
        row = (
            await self._session.execute(
                DAILY_PROSPECT_USAGE_SQL,
                {"owner_user_id": owner_user_id, "company_id": company_id},
            )
        ).one()
        return int(row[0]), int(row[1])

    async def get(self, job_id: UUID, company_id: UUID | None = None) -> Job | None:
        statement = select(Job).where(Job.id == job_id)
        if company_id is not None:
            statement = statement.where(Job.company_id == company_id)
        return (await self._session.scalars(statement)).one_or_none()

    async def require(self, job_id: UUID, company_id: UUID | None = None) -> Job:
        job = await self.get(job_id, company_id)
        if job is None:
            raise RecordNotFoundError(f"job {job_id} was not found")
        return job

    async def cancel(self, job_id: UUID, company_id: UUID | None = None) -> JobCancellationResult:
        """Atomically cancel active work, then classify idempotent/terminal outcomes."""
        previous = (
            await self._session.execute(
                JOB_CANCEL_SQL, {"job_id": job_id, "company_id": company_id}
            )
        ).scalar_one_or_none()
        if previous is not None:
            job = await self.require(job_id, company_id)
            if company_id is not None and job.company_id != company_id:
                raise RecordNotFoundError(f"job {job_id} was not found")
            return JobCancellationResult(job, JobStatus(previous), True)
        job = await self.require(job_id, company_id)
        current = JobStatus(job.status)
        return JobCancellationResult(job, current, False)

    async def list_active(self) -> list[Job]:
        """List only currently cancellable jobs for controlled operations tooling."""
        statement = (
            select(Job)
            .where(Job.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]))
            .order_by(Job.created_at, Job.id)
        )
        return list((await self._session.scalars(statement)).all())

    async def is_running(self, job_id: UUID) -> bool:
        """Read authoritative eligibility without touching the worker lease."""
        return bool(
            await self._session.scalar(
                select(func.count())
                .select_from(Job)
                .where(
                    Job.id == job_id,
                    Job.status == JobStatus.RUNNING.value,
                )
            )
        )

    async def update_state(
        self,
        job_id: UUID,
        target: JobStatus,
        *,
        failure_summary: str | None = None,
    ) -> Job:
        job = await self.require(job_id)
        current = JobStatus(job.status)
        validate_job_transition(current, target)

        timestamps: dict[str, datetime | object | None] = {"updated_at": text("SYSUTCDATETIME()")}
        if target is JobStatus.RUNNING:
            timestamps["started_at"] = text("SYSUTCDATETIME()")
        if target in {
            JobStatus.COMPLETED,
            JobStatus.PARTIALLY_COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }:
            timestamps["completed_at"] = text("SYSUTCDATETIME()")
            timestamps["lease_owner"] = None
            timestamps["lease_expires_at"] = None

        statement = (
            update(Job)
            .where(Job.id == job_id, Job.status == current.value)
            .values(status=target.value, failure_summary=failure_summary, **timestamps)
        )
        result = await self._session.execute(statement)
        if result.rowcount != 1:
            raise ConcurrentStateChangeError(f"job {job_id} changed concurrently")
        self._session.expire(job)
        return await self.require(job_id)

    async def update_zip_progress(
        self,
        job_id: UUID,
        progress: ZipProgress,
        *,
        expected_query_index: int | None = None,
        expected_next_page: int | None = None,
    ) -> bool:
        """Update one ZIP, returning false only when an expected page lost ownership."""
        result = await self._session.execute(
            build_zip_progress_statement(
                job_id,
                progress,
                expected_query_index=expected_query_index,
                expected_next_page=expected_next_page,
            )
        )
        if result.rowcount != 1:
            if expected_query_index is not None or expected_next_page is not None:
                return False
            raise RecordNotFoundError(f"job {job_id} or ZIP {progress.zip_code} was not found")
        return True

    async def increment_serper_request_count(self, job_id: UUID) -> int:
        result = await self._session.execute(build_increment_serper_requests_statement(job_id))
        count = result.scalar_one_or_none()
        if count is None:
            raise RecordNotFoundError(f"job {job_id} was not found")
        return count

    async def increment_google_places_request_count(self, job_id: UUID) -> int:
        result = await self._session.execute(
            build_increment_google_places_requests_statement(job_id)
        )
        count = result.scalar_one_or_none()
        if count is None:
            raise RecordNotFoundError(f"job {job_id} was not found")
        return count

    async def increment_address_validation_request_count(self, job_id: UUID) -> int:
        result = await self._session.execute(
            build_increment_address_validation_requests_statement(job_id)
        )
        count = result.scalar_one_or_none()
        if count is None:
            raise RecordNotFoundError(f"job {job_id} was not found")
        return count

    async def find_recoverable(self) -> list[Job]:
        statement = select(Job).where(Job.status.in_([JobStatus.PENDING, JobStatus.RUNNING]))
        return list((await self._session.scalars(statement)).all())

    async def list_reconcilable(
        self,
        *,
        pending_before: datetime,
        stale_before: datetime,
        limit: int,
    ) -> list[Job]:
        """List bounded stranded work without taking coordinator ownership."""
        statement = (
            select(Job)
            .where(
                or_(
                    and_(
                        Job.status == JobStatus.PENDING.value,
                        Job.created_at <= database_datetime(pending_before),
                    ),
                    and_(
                        Job.status == JobStatus.RUNNING.value,
                        Job.updated_at <= database_datetime(stale_before),
                    ),
                )
            )
            .order_by(Job.updated_at, Job.created_at, Job.id)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def claim_next(
        self, *, lease_owner: UUID, now: datetime, lease_expires_at: datetime
    ) -> Job | None:
        """Atomically claim one pending or stale running job across processes."""
        job_id = (
            await self._session.execute(
                JOB_CLAIM_SQL,
                {
                    "lease_owner": lease_owner,
                    "now": database_datetime(now),
                    "lease_expires_at": database_datetime(lease_expires_at),
                },
            )
        ).scalar()
        if job_id is None:
            return None
        return await self.require(job_id)

    async def claim_by_id(
        self,
        job_id: UUID,
        *,
        lease_owner: UUID,
        now: datetime,
        lease_expires_at: datetime,
        company_id: UUID | None = None,
        owner_user_id: UUID | None = None,
    ) -> Job | None:
        """Atomically claim only one explicitly requested pending or stale job."""
        claimed_id = (
            await self._session.execute(
                JOB_CLAIM_BY_ID_SQL,
                {
                    "job_id": job_id,
                    "company_id": company_id,
                    "owner_user_id": owner_user_id,
                    "lease_owner": lease_owner,
                    "now": database_datetime(now),
                    "lease_expires_at": database_datetime(lease_expires_at),
                },
            )
        ).scalar()
        if claimed_id is None:
            return None
        return await self.require(claimed_id)

    async def touch_claim(
        self, job_id: UUID, *, lease_owner: UUID, lease_expires_at: datetime
    ) -> bool:
        """Refresh a lease only when it is still owned by this worker."""
        result = await self._session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.RUNNING.value,
                Job.lease_owner == lease_owner,
            )
            .values(lease_expires_at=database_datetime(lease_expires_at))
        )
        return result.rowcount == 1

    async def release_claim(
        self, job_id: UUID, *, lease_owner: UUID, available_at: datetime
    ) -> bool:
        """Make a nonterminal running job eligible for a later bounded worker pass."""
        result = await self._session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.RUNNING.value,
                Job.lease_owner == lease_owner,
            )
            .values(lease_owner=None, lease_expires_at=database_datetime(available_at))
        )
        return result.rowcount == 1

    async def try_reserve_slot(self, job_id: UUID) -> int | None:
        """Atomically increment below the target and return the new count, or None if full."""
        result = await self._session.execute(build_reserve_slot_statement(job_id))
        return result.scalar_one_or_none()

    async def recover_interrupted_verified_jobs(self) -> list[UUID]:
        """Reopen internal-failure jobs stranded after verified-email persistence."""
        statement = text(
            """
            UPDATE job WITH (UPDLOCK, ROWLOCK)
            SET status = 'pending',
                failure_summary = NULL,
                completed_at = NULL,
                updated_at = SYSUTCDATETIME()
            OUTPUT inserted.id
            FROM lead_scraper.jobs AS job
            WHERE job.status = 'failed'
              AND job.failure_summary = 'Internal processing error'
              AND job.reserved_count < job.requested_total
              AND EXISTS (
                  SELECT 1
                  FROM lead_scraper.candidates AS candidate WITH (READPAST)
                  WHERE candidate.job_id = job.id
                    AND candidate.processing_state = 'verified'
                    AND candidate.email_classification = 'verified'
                    AND candidate.final_verified_email IS NOT NULL
                    AND candidate.reservation_state = 'none'
                    AND candidate.delivery_state = 'not_ready'
                    AND candidate.delivery_idempotency_key IS NULL
              );
            """
        )
        return list((await self._session.scalars(statement)).all())
