"""Persistence operations for durable business candidates."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from hashlib import sha256
from uuid import UUID, uuid4

import structlog
from sqlalchemy import Select, and_, case, exists, func, insert, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ecusa_lead_engine.db.models import Candidate, Job
from ecusa_lead_engine.models.persistence import (
    CandidateCreate,
    CandidateStatus,
    DeliveryStatus,
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
    JobStatus,
    ReservationStatus,
    validate_candidate_transition,
)
from ecusa_lead_engine.repositories.errors import (
    ConcurrentStateChangeError,
    RecordNotFoundError,
)
from ecusa_lead_engine.repositories.jobs import JobRepository

logger = structlog.get_logger(__name__)


class DuplicateKind(StrEnum):
    PROVIDER_PLACE = "provider_place"
    EMAIL = "email"
    PHONE = "phone"
    BUSINESS_IDENTITY = "business_identity"


class ReservationDenial(StrEnum):
    """Truthful reason an atomic job-slot update affected no row."""

    CANCELLED = "cancelled"
    TARGET_FULL = "target_full"
    JOB_NOT_RUNNING = "job_not_running"
    INCONSISTENT = "inconsistent"


class ReservationResult(StrEnum):
    """Explicit outcome of one atomic candidate reservation attempt."""

    RESERVED = "reserved"
    DUPLICATE_EMAIL = "duplicate_email"
    TARGET_FULL = "target_full"
    JOB_NOT_RUNNING = "job_not_running"
    CANDIDATE_INVALID = "candidate_invalid"
    DB_ERROR = "db_error"


def classify_reservation_denial(job: Job) -> ReservationDenial:
    """Classify current SQL truth after the conditional slot update loses."""
    status = JobStatus(job.status)
    if status is JobStatus.CANCELLED:
        return ReservationDenial.CANCELLED
    if job.reserved_count >= job.requested_total:
        return ReservationDenial.TARGET_FULL
    if status is not JobStatus.RUNNING:
        return ReservationDenial.JOB_NOT_RUNNING
    return ReservationDenial.INCONSISTENT


def _is_provider_place_unique_conflict(exc: IntegrityError) -> bool:
    """Recognize only the SQL Server uniqueness race this batch can recover from."""
    original = getattr(exc, "orig", None)
    message = " ".join(str(value) for value in getattr(original, "args", ())).lower()
    return "uq_candidates_job_provider_place" in message and (
        "2601" in message or "2627" in message
    )


def is_reserved_email_unique_conflict(exc: IntegrityError) -> bool:
    """Recognize only the reserved-email SQL Server uniqueness invariant."""
    original = getattr(exc, "orig", None)
    message = " ".join(str(value) for value in getattr(original, "args", ())).lower()
    reserved_email_conflict = (
        "uq_candidates_reserved_email" in message
        or "uq_candidates_company_reserved_email" in message
    )
    return reserved_email_conflict and ("2601" in message or "2627" in message)


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    kind: DuplicateKind
    candidate_id: UUID


@dataclass(frozen=True, slots=True)
class CandidateBatchCreateResult:
    candidates: list[Candidate]
    concurrent_duplicate_ids: frozenset[str]
    retry_count: int


@dataclass(frozen=True, slots=True)
class TargetStateCounts:
    """Mutually meaningful durable work counts used by the target controller."""

    processable_candidates: int
    active_candidates: int
    active_reservations: int
    pending_deliveries: int
    retryable_deliveries: int
    discovered_candidates: int = 0
    crawl_candidates: int = 0
    verification_candidates: int = 0
    verified_candidates: int = 0


FILTER_ACCEPTED_STATES = (
    CandidateStatus.VERIFIED.value,
    CandidateStatus.RESERVED.value,
    CandidateStatus.PENDING_DELIVERY.value,
    CandidateStatus.DELIVERING.value,
    CandidateStatus.DELIVERED.value,
    CandidateStatus.RETRY.value,
)

FILTER_LOCK_SQL = text(
    """
    DECLARE @result int;
    EXEC @result = sys.sp_getapplock
        @Resource = :resource,
        @LockMode = 'Exclusive',
        @LockOwner = 'Transaction',
        @LockTimeout = :lock_timeout_ms;
    SELECT @result;
    """
)

EMAIL_LOCK_SQL = text(
    """
    DECLARE @result int;
    EXEC @result = sys.sp_getapplock
        @Resource = :resource,
        @LockMode = 'Exclusive',
        @LockOwner = 'Transaction',
        @LockTimeout = :lock_timeout_ms;
    SELECT @result;
    """
)

DELIVERY_SUCCESS_SQL = text(
    """
    SET NOCOUNT ON;
    DECLARE @completed TABLE (job_id uniqueidentifier NOT NULL);

    UPDATE candidate
    SET processing_state = 'delivered',
        delivery_state = 'delivered',
        next_delivery_attempt_at = NULL,
        last_delivery_error = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.job_id INTO @completed (job_id)
    FROM lead_scraper.candidates AS candidate WITH (ROWLOCK)
    WHERE id = :candidate_id
      AND processing_state = 'delivering'
      AND delivery_state = 'delivering';

    UPDATE job
    SET delivered_count = job.delivered_count + 1,
        status = CASE
            WHEN job.status = 'running'
             AND job.delivered_count + 1 >= job.requested_total
            THEN 'completed'
            ELSE job.status
        END,
        completed_at = CASE
            WHEN job.status = 'running'
             AND job.delivered_count + 1 >= job.requested_total
            THEN SYSUTCDATETIME()
            ELSE job.completed_at
        END,
        lease_owner = CASE
            WHEN job.status = 'running'
             AND job.delivered_count + 1 >= job.requested_total
            THEN NULL ELSE job.lease_owner END,
        lease_expires_at = CASE
            WHEN job.status = 'running'
             AND job.delivered_count + 1 >= job.requested_total
            THEN NULL ELSE job.lease_expires_at END,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.delivered_count
    FROM lead_scraper.jobs AS job WITH (ROWLOCK)
    INNER JOIN @completed AS completed ON completed.job_id = job.id;
    """
)

DELIVERY_ATTEMPT_CONTEXT_SQL = text(
    """
    SET NOCOUNT ON;

    UPDATE candidate
    SET processing_state = 'failed',
        delivery_state = 'failed',
        next_delivery_attempt_at = NULL,
        last_delivery_error = 'job_not_running',
        updated_at = SYSUTCDATETIME()
    FROM lead_scraper.candidates AS candidate WITH (ROWLOCK)
    WHERE candidate.id = :candidate_id
      AND candidate.processing_state = 'delivering'
      AND candidate.delivery_state = 'delivering'
      AND NOT EXISTS (
          SELECT 1
          FROM lead_scraper.jobs AS job
          WHERE job.id = candidate.job_id
            AND job.status = 'running'
      );

    SELECT job.started_at, job.business_types
    FROM lead_scraper.candidates AS candidate
    INNER JOIN lead_scraper.jobs AS job ON job.id = candidate.job_id
    WHERE candidate.id = :candidate_id
      AND candidate.processing_state = 'delivering'
      AND candidate.delivery_state = 'delivering'
      AND job.status = 'running';
    """
)

DELIVERY_CLAIM_SQL = text(
    """
    ;WITH next_delivery AS (
        SELECT TOP (1) candidate.id
        FROM lead_scraper.candidates AS candidate WITH (UPDLOCK, READPAST, ROWLOCK)
        INNER JOIN lead_scraper.jobs AS job WITH (READPAST)
            ON job.id = candidate.job_id
        WHERE job.status = 'running'
          AND reservation_state = 'reserved'
          AND email_classification = 'verified'
          AND final_verified_email IS NOT NULL
          AND delivery_idempotency_key IS NOT NULL
          AND processing_state IN ('pending_delivery', 'retry')
          AND delivery_state IN ('pending', 'retry')
          AND (next_delivery_attempt_at IS NULL OR next_delivery_attempt_at <= :now)
        ORDER BY COALESCE(candidate.next_delivery_attempt_at, candidate.created_at),
                 candidate.created_at, candidate.id
    )
    UPDATE candidate WITH (ROWLOCK)
    SET processing_state = 'delivering',
        delivery_state = 'delivering',
        delivery_attempts = delivery_attempts + 1,
        next_delivery_attempt_at = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    FROM lead_scraper.candidates AS candidate
    INNER JOIN next_delivery ON next_delivery.id = candidate.id;
    """
)

DELIVERY_CLAIM_BY_ID_SQL = text(
    """
    UPDATE candidate WITH (UPDLOCK, ROWLOCK)
    SET processing_state = 'delivering',
        delivery_state = 'delivering',
        delivery_attempts = delivery_attempts + 1,
        next_delivery_attempt_at = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    FROM lead_scraper.candidates AS candidate
    INNER JOIN lead_scraper.jobs AS job ON job.id = candidate.job_id
    WHERE candidate.id = :candidate_id
      AND job.status = 'running'
      AND reservation_state = 'reserved'
      AND email_classification = 'verified'
      AND final_verified_email IS NOT NULL
      AND delivery_idempotency_key IS NOT NULL
      AND processing_state IN ('pending_delivery', 'retry')
      AND delivery_state IN ('pending', 'retry')
      AND (next_delivery_attempt_at IS NULL OR next_delivery_attempt_at <= :now);
    """
)

CANDIDATE_WORK_STATES = (
    "'filtered', 'crawling', 'email_found', 'verifying', 'verified'"
)

CANDIDATE_WORK_CLAIM_SQL = text(
    f"""
    DECLARE @claim_lock_result int;
    EXEC @claim_lock_result = sys.sp_getapplock
        @Resource = 'lead_scraper:candidate-work-claim',
        @LockMode = 'Exclusive',
        @LockOwner = 'Transaction',
        @LockTimeout = 5000;
    IF @claim_lock_result < 0
        THROW 51010, 'candidate work claim lock unavailable', 1;

    ;WITH eligible AS (
        SELECT TOP (1) candidate.id
        FROM lead_scraper.candidates AS candidate WITH (UPDLOCK, READPAST, ROWLOCK)
        INNER JOIN lead_scraper.jobs AS job WITH (READPAST)
            ON job.id = candidate.job_id
        WHERE job.status = 'running'
          AND job.reserved_count < job.requested_total
          AND candidate.processing_state IN ({CANDIDATE_WORK_STATES})
          AND candidate.work_attempts < :max_attempts
          AND (candidate.next_work_attempt_at IS NULL OR candidate.next_work_attempt_at <= :now)
          AND (candidate.work_owner IS NULL OR candidate.work_lease_expires_at <= :now)
          AND (
              SELECT COUNT_BIG(*)
              FROM lead_scraper.candidates AS user_active WITH (READPAST)
              INNER JOIN lead_scraper.jobs AS user_job WITH (READPAST)
                  ON user_job.id = user_active.job_id
              WHERE user_job.owner_user_id = job.owner_user_id
                AND user_active.work_owner IS NOT NULL
                AND user_active.work_lease_expires_at > :now
          ) < :per_user_limit
          AND (
              SELECT COUNT_BIG(*)
              FROM lead_scraper.candidates AS active WITH (READPAST)
              WHERE active.job_id = candidate.job_id
                AND active.work_owner IS NOT NULL
                AND active.work_lease_expires_at > :now
          ) < :per_job_limit
          AND (
              SELECT COUNT_BIG(*)
              FROM lead_scraper.candidates AS zip_active WITH (READPAST)
              WHERE zip_active.job_id = candidate.job_id
                AND zip_active.zip_code = candidate.zip_code
                AND zip_active.work_owner IS NOT NULL
                AND zip_active.work_lease_expires_at > :now
          ) < :per_zip_limit
        ORDER BY COALESCE((
                     SELECT MAX(user_served.work_claimed_at)
                     FROM lead_scraper.candidates AS user_served
                     INNER JOIN lead_scraper.jobs AS served_job
                         ON served_job.id = user_served.job_id
                     WHERE served_job.owner_user_id = job.owner_user_id
                 ), CAST('19000101' AS datetime2)),
                 COALESCE((
                     SELECT MAX(job_served.work_claimed_at)
                     FROM lead_scraper.candidates AS job_served
                     WHERE job_served.job_id = candidate.job_id
                 ), CAST('19000101' AS datetime2)),
                 COALESCE((
                     SELECT MAX(zip_served.work_claimed_at)
                     FROM lead_scraper.candidates AS zip_served
                     WHERE zip_served.job_id = candidate.job_id
                       AND zip_served.zip_code = candidate.zip_code
                 ), CAST('19000101' AS datetime2)),
                 CASE WHEN job.delivered_count = 0 THEN 0 ELSE 1 END,
                 candidate.created_at, candidate.id
    )
    UPDATE candidate WITH (ROWLOCK)
    SET work_owner = :owner,
        work_lease_expires_at = :lease_expires_at,
        work_claimed_at = :now,
        work_attempts = work_attempts + 1,
        next_work_attempt_at = NULL,
        work_failure_code = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    FROM lead_scraper.candidates AS candidate
    INNER JOIN eligible ON eligible.id = candidate.id;
    """
)

DELIVERY_CLAIM_FOR_JOB_SQL = text(
    """
    ;WITH next_delivery AS (
        SELECT TOP (1) candidate.id
        FROM lead_scraper.candidates AS candidate WITH (UPDLOCK, READPAST, ROWLOCK)
        INNER JOIN lead_scraper.jobs AS job WITH (READPAST)
            ON job.id = candidate.job_id
        WHERE candidate.job_id = :job_id
          AND job.status = 'running'
          AND reservation_state = 'reserved'
          AND email_classification = 'verified'
          AND final_verified_email IS NOT NULL
          AND delivery_idempotency_key IS NOT NULL
          AND processing_state IN ('pending_delivery', 'retry')
          AND delivery_state IN ('pending', 'retry')
          AND (next_delivery_attempt_at IS NULL OR next_delivery_attempt_at <= :now)
        ORDER BY COALESCE(candidate.next_delivery_attempt_at, candidate.created_at),
                 candidate.created_at, candidate.id
    )
    UPDATE candidate WITH (ROWLOCK)
    SET processing_state = 'delivering',
        delivery_state = 'delivering',
        delivery_attempts = delivery_attempts + 1,
        next_delivery_attempt_at = NULL,
        updated_at = SYSUTCDATETIME()
    OUTPUT inserted.id
    FROM lead_scraper.candidates AS candidate
    INNER JOIN next_delivery ON next_delivery.id = candidate.id;
    """
)


def filtering_lock_resources(candidate: Candidate) -> tuple[str, ...]:
    """Build the bounded application-lock key that serializes one job's filtering."""
    return (f"lead_scraper:filter:job:{candidate.job_id}",)


def filtering_job_lock_resource(job_id: UUID) -> str:
    """Return the existing job-scoped filtering serialization resource."""
    return f"lead_scraper:filter:job:{job_id}"


def delivery_database_datetime(value: datetime) -> datetime:
    """Store and compare UTC values against SQL Server's timezone-naive datetime2."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


class CandidateRepository:
    """Focused candidate persistence; transaction ownership remains with the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, values: CandidateCreate) -> Candidate:
        candidate = Candidate(**values.model_dump())
        self._session.add(candidate)
        await self._session.flush()
        return candidate

    async def create_discovered_batch(
        self,
        values: list[CandidateCreate],
    ) -> CandidateBatchCreateResult:
        """Execute one parameter batch, retrying one known provider-place race set-wise."""
        if not values:
            return CandidateBatchCreateResult([], frozenset(), 0)
        pending = values
        concurrent_duplicate_ids: set[str] = set()
        for retry_count in range(2):
            try:
                async with self._session.begin_nested():
                    prepared = [(uuid4(), value.model_dump()) for value in pending]
                    await self._session.execute(
                        insert(Candidate.__table__),
                        [{"id": candidate_id, **payload} for candidate_id, payload in prepared],
                    )
                    candidates = [
                        Candidate(id=candidate_id, **payload) for candidate_id, payload in prepared
                    ]
                return CandidateBatchCreateResult(
                    candidates,
                    frozenset(concurrent_duplicate_ids),
                    retry_count,
                )
            except IntegrityError as exc:
                if retry_count or not _is_provider_place_unique_conflict(exc):
                    raise
                sample = pending[0]
                provider_place_ids = {
                    value.provider_place_id
                    for value in pending
                    if value.provider_place_id is not None
                }
                existing = await self.existing_provider_place_ids(
                    job_id=sample.job_id,
                    discovery_provider=sample.discovery_provider,
                    provider_place_ids=provider_place_ids,
                )
                if not existing:
                    raise
                concurrent_duplicate_ids.update(existing)
                pending = [value for value in pending if value.provider_place_id not in existing]
                if not pending:
                    return CandidateBatchCreateResult(
                        [],
                        frozenset(concurrent_duplicate_ids),
                        1,
                    )
        raise RuntimeError("unreachable candidate batch retry state")

    async def existing_provider_place_ids(
        self,
        *,
        job_id: UUID,
        discovery_provider: str,
        provider_place_ids: set[str],
    ) -> set[str]:
        if not provider_place_ids:
            return set()
        google_identity_providers = {"serper_maps", "google_places"}
        provider_filter = (
            Candidate.discovery_provider.in_(google_identity_providers)
            if discovery_provider in google_identity_providers
            else Candidate.discovery_provider == discovery_provider
        )
        statement = select(Candidate.provider_place_id).where(
            Candidate.job_id == job_id,
            provider_filter,
            Candidate.provider_place_id.in_(provider_place_ids),
        )
        return {
            value for value in (await self._session.scalars(statement)).all() if value is not None
        }

    async def get(self, candidate_id: UUID) -> Candidate | None:
        return await self._session.get(Candidate, candidate_id)

    async def require(self, candidate_id: UUID) -> Candidate:
        candidate = await self.get(candidate_id)
        if candidate is None:
            raise RecordNotFoundError(f"candidate {candidate_id} was not found")
        return candidate

    async def claim_next_work(
        self,
        *,
        owner: str,
        now: datetime,
        lease_expires_at: datetime,
        per_user_limit: int,
        per_job_limit: int,
        per_zip_limit: int,
        max_attempts: int,
    ) -> Candidate | None:
        """Atomically claim one due candidate across running jobs."""
        claimed_id = (
            await self._session.execute(
                CANDIDATE_WORK_CLAIM_SQL,
                {
                    "owner": owner,
                    "now": delivery_database_datetime(now),
                    "lease_expires_at": delivery_database_datetime(lease_expires_at),
                    "per_user_limit": per_user_limit,
                    "per_job_limit": per_job_limit,
                    "per_zip_limit": per_zip_limit,
                    "max_attempts": max_attempts,
                },
            )
        ).scalar()
        return await self.require(claimed_id) if claimed_id is not None else None

    async def fail_exhausted_work(self, *, now: datetime, max_attempts: int) -> int:
        """Make expired/no-owner work with no retry budget visibly terminal."""
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.processing_state.in_(
                    {
                        CandidateStatus.DISCOVERED.value,
                        CandidateStatus.FILTERED.value,
                        CandidateStatus.CRAWLING.value,
                        CandidateStatus.EMAIL_FOUND.value,
                        CandidateStatus.VERIFYING.value,
                        CandidateStatus.VERIFIED.value,
                    }
                ),
                Candidate.work_attempts >= max_attempts,
                or_(
                    Candidate.work_owner.is_(None),
                    Candidate.work_lease_expires_at <= delivery_database_datetime(now),
                ),
            )
            .values(
                processing_state=CandidateStatus.FAILED.value,
                rejection_reason="candidate_work_attempts_exhausted",
                work_owner=None,
                work_lease_expires_at=None,
                next_work_attempt_at=None,
                work_failure_code="candidate_work_attempts_exhausted",
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount

    async def renew_work_lease(
        self,
        candidate_id: UUID,
        *,
        owner: str,
        lease_expires_at: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(Candidate)
            .where(Candidate.id == candidate_id, Candidate.work_owner == owner)
            .values(
                work_lease_expires_at=delivery_database_datetime(lease_expires_at),
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount == 1

    async def release_work(
        self,
        candidate_id: UUID,
        *,
        owner: str,
        next_attempt_at: datetime | None = None,
        failure_code: str | None = None,
    ) -> bool:
        result = await self._session.execute(
            update(Candidate)
            .where(Candidate.id == candidate_id, Candidate.work_owner == owner)
            .values(
                work_owner=None,
                work_lease_expires_at=None,
                next_work_attempt_at=(
                    delivery_database_datetime(next_attempt_at)
                    if next_attempt_at is not None
                    else None
                ),
                work_failure_code=failure_code[:100] if failure_code else None,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount == 1

    async def fail_claimed_work(self, candidate_id: UUID, *, owner: str, reason: str) -> bool:
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.work_owner == owner,
                Candidate.processing_state.in_(
                    {
                        CandidateStatus.DISCOVERED.value,
                        CandidateStatus.FILTERED.value,
                        CandidateStatus.CRAWLING.value,
                        CandidateStatus.EMAIL_FOUND.value,
                        CandidateStatus.VERIFYING.value,
                        CandidateStatus.VERIFIED.value,
                    }
                ),
            )
            .values(
                processing_state=CandidateStatus.FAILED.value,
                rejection_reason="candidate_work_attempts_exhausted",
                work_owner=None,
                work_lease_expires_at=None,
                next_work_attempt_at=None,
                work_failure_code=reason[:100],
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount == 1

    async def list_for_job(self, job_id: UUID) -> list[Candidate]:
        statement = select(Candidate).where(Candidate.job_id == job_id)
        return list((await self._session.scalars(statement)).all())

    async def list_discovered_ids(self, job_id: UUID, *, limit: int) -> list[UUID]:
        """Return a deterministic bounded batch for incremental filtering."""
        if limit < 1:
            raise ValueError("filter batch limit must be positive")
        statement = (
            select(Candidate.id)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state == CandidateStatus.DISCOVERED.value,
            )
            .order_by(Candidate.created_at, Candidate.id)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def list_discovered(self, job_id: UUID, *, limit: int) -> list[Candidate]:
        """Load one deterministic filtering batch in a single round trip."""
        if limit < 1:
            raise ValueError("filter batch limit must be positive")
        statement = (
            select(Candidate)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state == CandidateStatus.DISCOVERED.value,
            )
            .order_by(Candidate.created_at, Candidate.id)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def list_ids_for_states(
        self,
        job_id: UUID,
        states: set[CandidateStatus],
        *,
        limit: int,
    ) -> list[UUID]:
        """Return a deterministic bounded batch in any requested durable states."""
        if limit < 1:
            raise ValueError("candidate batch limit must be positive")
        if not states:
            return []
        statement = (
            select(Candidate.id)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state.in_([state.value for state in states]),
            )
            .order_by(Candidate.created_at, Candidate.id)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def count_for_states(self, job_id: UUID, states: set[CandidateStatus]) -> int:
        """Count a job's candidates in the supplied durable processing states."""
        if not states:
            return 0
        statement = (
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state.in_([state.value for state in states]),
            )
        )
        return int((await self._session.scalar(statement)) or 0)

    async def count_active_work(self, job_id: UUID, *, now: datetime) -> int:
        """Count candidate claims whose leases still represent in-flight work."""
        statement = (
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state.in_(
                    [
                        state.value
                        for state in {
                            CandidateStatus.DISCOVERED,
                            CandidateStatus.FILTERED,
                            CandidateStatus.CRAWLING,
                            CandidateStatus.EMAIL_FOUND,
                            CandidateStatus.VERIFYING,
                            CandidateStatus.VERIFIED,
                        }
                    ]
                ),
                Candidate.work_owner.is_not(None),
                Candidate.work_lease_expires_at > delivery_database_datetime(now),
            )
        )
        return int((await self._session.scalar(statement)) or 0)

    async def count_processable_work(self, job_id: UUID, *, now: datetime) -> int:
        """Count pipeline work that a candidate worker may claim immediately."""
        database_now = delivery_database_datetime(now)
        statement = (
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.job_id == job_id,
                Candidate.processing_state.in_(
                    [
                        state.value
                        for state in {
                            CandidateStatus.DISCOVERED,
                            CandidateStatus.FILTERED,
                            CandidateStatus.CRAWLING,
                            CandidateStatus.EMAIL_FOUND,
                            CandidateStatus.VERIFYING,
                            CandidateStatus.VERIFIED,
                        }
                    ]
                ),
                or_(
                    Candidate.next_work_attempt_at.is_(None),
                    Candidate.next_work_attempt_at <= database_now,
                ),
                or_(
                    Candidate.work_owner.is_(None),
                    Candidate.work_lease_expires_at <= database_now,
                ),
            )
        )
        return int((await self._session.scalar(statement)) or 0)

    async def target_state_counts(self, job_id: UUID, *, now: datetime) -> TargetStateCounts:
        """Read all controller candidate counts in one aggregate SQL statement."""
        database_now = delivery_database_datetime(now)
        pipeline_states = [
            state.value
            for state in {
                CandidateStatus.DISCOVERED,
                CandidateStatus.FILTERED,
                CandidateStatus.CRAWLING,
                CandidateStatus.EMAIL_FOUND,
                CandidateStatus.VERIFYING,
                CandidateStatus.VERIFIED,
            }
        ]
        processable = and_(
            Candidate.processing_state.in_(pipeline_states),
            or_(
                Candidate.next_work_attempt_at.is_(None),
                Candidate.next_work_attempt_at <= database_now,
            ),
            or_(
                Candidate.work_owner.is_(None),
                Candidate.work_lease_expires_at <= database_now,
            ),
        )
        active = and_(
            Candidate.processing_state.in_(pipeline_states),
            Candidate.work_owner.is_not(None),
            Candidate.work_lease_expires_at > database_now,
        )
        statement = select(
            func.coalesce(func.sum(case((processable, 1), else_=0)), 0),
            func.coalesce(func.sum(case((active, 1), else_=0)), 0),
            func.coalesce(
                func.sum(
                    case(
                        (Candidate.processing_state == CandidateStatus.RESERVED.value, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Candidate.processing_state.in_(
                                [
                                    CandidateStatus.PENDING_DELIVERY.value,
                                    CandidateStatus.DELIVERING.value,
                                ]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (Candidate.processing_state == CandidateStatus.RETRY.value, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (Candidate.processing_state == CandidateStatus.DISCOVERED.value, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Candidate.processing_state.in_(
                                [
                                    CandidateStatus.FILTERED.value,
                                    CandidateStatus.CRAWLING.value,
                                ]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Candidate.processing_state.in_(
                                [
                                    CandidateStatus.EMAIL_FOUND.value,
                                    CandidateStatus.VERIFYING.value,
                                ]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (Candidate.processing_state == CandidateStatus.VERIFIED.value, 1),
                        else_=0,
                    )
                ),
                0,
            ),
        ).where(Candidate.job_id == job_id)
        row = (await self._session.execute(statement)).one()
        return TargetStateCounts(*(int(value) for value in row))

    async def cancel_pending_deliveries(self, job_id: UUID) -> int:
        """Release every undelivered reservation after durable job cancellation."""
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.job_id == job_id,
                exists(
                    select(Job.id).where(
                        Job.id == Candidate.job_id,
                        Job.status == "cancelled",
                    )
                ),
                Candidate.reservation_state == ReservationStatus.RESERVED.value,
                Candidate.delivery_state != DeliveryStatus.DELIVERED.value,
            )
            .values(
                processing_state=CandidateStatus.FAILED.value,
                reservation_state=ReservationStatus.NONE.value,
                delivery_state=DeliveryStatus.FAILED.value,
                next_delivery_attempt_at=None,
                last_delivery_error="job_cancelled",
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        await self._session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == JobStatus.CANCELLED.value)
            .values(
                reserved_count=Job.delivered_count,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount

    async def acquire_filter_locks(
        self,
        candidate: Candidate,
        *,
        lock_timeout_ms: int,
    ) -> None:
        """Serialize conflicting filter decisions until the current transaction ends."""
        for resource in filtering_lock_resources(candidate):
            result = await self._session.scalar(
                FILTER_LOCK_SQL,
                {"resource": resource, "lock_timeout_ms": lock_timeout_ms},
            )
            if result is None or result < 0:
                raise ConcurrentStateChangeError(
                    f"could not acquire candidate filtering lock for {candidate.id}"
                )

    async def acquire_filter_batch_lock(self, job_id: UUID, *, lock_timeout_ms: int) -> None:
        """Acquire the established job-scoped filter lock once for a whole batch."""
        result = await self._session.scalar(
            FILTER_LOCK_SQL,
            {
                "resource": filtering_job_lock_resource(job_id),
                "lock_timeout_ms": lock_timeout_ms,
            },
        )
        if result is None or result < 0:
            raise ConcurrentStateChangeError(f"could not acquire filtering lock for job {job_id}")

    async def find_filter_duplicate(self, candidate: Candidate) -> DuplicateMatch | None:
        """Find a deterministic current-job winner or a prior accepted lead."""
        earlier = or_(
            Candidate.created_at < candidate.created_at,
            and_(Candidate.created_at == candidate.created_at, Candidate.id < candidate.id),
        )
        scopes = or_(
            and_(Candidate.job_id == candidate.job_id, earlier),
            and_(
                Candidate.job_id != candidate.job_id,
                Candidate.processing_state.in_(FILTER_ACCEPTED_STATES),
            ),
        )
        if candidate.normalized_phone:
            phone_values = _phone_storage_variants(candidate.normalized_phone)
            duplicate_id = await self._session.scalar(
                select(Candidate.id)
                .where(
                    Candidate.id != candidate.id,
                    scopes,
                    Candidate.normalized_phone.in_(phone_values),
                )
                .order_by(Candidate.created_at, Candidate.id)
                .limit(1)
            )
            if duplicate_id is not None:
                return DuplicateMatch(DuplicateKind.PHONE, duplicate_id)

        duplicate_id = await self._session.scalar(
            select(Candidate.id)
            .where(
                Candidate.id != candidate.id,
                scopes,
                Candidate.normalized_business_name == candidate.normalized_business_name,
                Candidate.normalized_address == candidate.normalized_address,
                Candidate.zip_code == candidate.zip_code,
            )
            .order_by(Candidate.created_at, Candidate.id)
            .limit(1)
        )
        if duplicate_id is not None:
            return DuplicateMatch(DuplicateKind.BUSINESS_IDENTITY, duplicate_id)
        return None

    async def find_filter_duplicates(
        self,
        candidates: list[Candidate],
    ) -> dict[UUID, DuplicateMatch]:
        """Resolve a bounded batch's phone and business duplicates with one query."""
        phones = {
            value
            for item in candidates
            if item.normalized_phone
            for value in _phone_storage_variants(item.normalized_phone)
        }
        names = {item.normalized_business_name for item in candidates}
        addresses = {item.normalized_address for item in candidates}
        zip_codes = {item.zip_code for item in candidates}
        predicates = []
        if phones:
            predicates.append(Candidate.normalized_phone.in_(phones))
        if names and addresses:
            predicates.append(
                and_(
                    Candidate.normalized_business_name.in_(names),
                    Candidate.normalized_address.in_(addresses),
                    Candidate.zip_code.in_(zip_codes),
                )
            )
        if not predicates:
            return {}
        job_ids = {item.job_id for item in candidates}
        possible = list(
            (
                await self._session.scalars(
                    select(Candidate)
                    .where(
                        or_(*predicates),
                        or_(
                            Candidate.job_id.in_(job_ids),
                            Candidate.processing_state.in_(FILTER_ACCEPTED_STATES),
                        ),
                    )
                    .order_by(Candidate.created_at, Candidate.id)
                )
            ).all()
        )
        matches: dict[UUID, DuplicateMatch] = {}
        accepted = set(FILTER_ACCEPTED_STATES)
        for candidate in candidates:
            eligible = [
                other
                for other in possible
                if other.id != candidate.id
                and (
                    (
                        other.job_id == candidate.job_id
                        and (other.created_at, other.id) < (candidate.created_at, candidate.id)
                    )
                    or (other.job_id != candidate.job_id and other.processing_state in accepted)
                )
            ]
            phone = next(
                (
                    other
                    for other in eligible
                    if candidate.normalized_phone
                    and _phone_identity(other.normalized_phone)
                    == _phone_identity(candidate.normalized_phone)
                ),
                None,
            )
            if phone is not None:
                matches[candidate.id] = DuplicateMatch(DuplicateKind.PHONE, phone.id)
                continue
            identity = next(
                (
                    other
                    for other in eligible
                    if other.normalized_business_name == candidate.normalized_business_name
                    and other.normalized_address == candidate.normalized_address
                    and other.zip_code == candidate.zip_code
                ),
                None,
            )
            if identity is not None:
                matches[candidate.id] = DuplicateMatch(
                    DuplicateKind.BUSINESS_IDENTITY,
                    identity.id,
                )
        return matches

    async def record_filter_decisions_batch(
        self,
        decisions: dict[UUID, tuple[CandidateStatus, str | None]],
    ) -> set[UUID]:
        """Persist one bounded set of discovered filter decisions in one statement."""
        if not decisions:
            return set()
        for target, reason in decisions.values():
            validate_candidate_transition(CandidateStatus.DISCOVERED, target)
            if target not in {CandidateStatus.FILTERED, CandidateStatus.REJECTED}:
                raise ValueError("filter decisions may only produce filtered or rejected")
            if (target is CandidateStatus.REJECTED) != (reason is not None):
                raise ValueError("filter rejection reason does not match target state")
        ids = list(decisions)
        state = case(
            *(
                (Candidate.id == candidate_id, target.value)
                for candidate_id, (target, _) in decisions.items()
            ),
            else_=Candidate.processing_state,
        )
        rejection = case(
            *(
                (Candidate.id == candidate_id, reason)
                for candidate_id, (_, reason) in decisions.items()
            ),
            else_=Candidate.rejection_reason,
        )
        statement = (
            update(Candidate)
            .where(
                Candidate.id.in_(ids),
                Candidate.processing_state == CandidateStatus.DISCOVERED.value,
                exists(
                    select(Job.id).where(
                        Job.id == Candidate.job_id,
                        Job.status == "running",
                    )
                ),
            )
            .values(
                processing_state=state,
                rejection_reason=rejection,
                updated_at=text("SYSUTCDATETIME()"),
            )
            .returning(Candidate.id)
        )
        return set((await self._session.scalars(statement)).all())

    async def record_filter_decision(
        self,
        candidate_id: UUID,
        *,
        target: CandidateStatus,
        rejection_reason: str | None = None,
    ) -> bool:
        """Conditionally persist one discovered-to-filtered/rejected transition."""
        validate_candidate_transition(CandidateStatus.DISCOVERED, target)
        if target not in {CandidateStatus.FILTERED, CandidateStatus.REJECTED}:
            raise ValueError("filter decisions may only produce filtered or rejected")
        if target is CandidateStatus.REJECTED and rejection_reason is None:
            raise ValueError("rejected candidates require a rejection reason")
        if target is CandidateStatus.FILTERED and rejection_reason is not None:
            raise ValueError("eligible candidates cannot have a rejection reason")
        statement = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.DISCOVERED.value,
            )
            .values(
                processing_state=target.value,
                rejection_reason=rejection_reason,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return (await self._session.execute(statement)).rowcount == 1

    async def claim_for_crawl(self, candidate_id: UUID) -> bool:
        """Atomically give one worker ownership before any website request."""
        statement = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.FILTERED.value,
            )
            .values(
                processing_state=CandidateStatus.CRAWLING.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return (await self._session.execute(statement)).rowcount == 1

    async def release_crawl_claim(self, candidate_id: UUID) -> bool:
        """Return safely stopped pre-network crawl work to its recoverable filtered state."""
        statement = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.CRAWLING.value,
            )
            .values(
                processing_state=CandidateStatus.FILTERED.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return (await self._session.execute(statement)).rowcount == 1

    async def claim_for_verification(self, candidate_id: UUID) -> bool:
        """Atomically claim an email-bearing candidate before network verification."""
        statement = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.EMAIL_FOUND.value,
            )
            .values(
                processing_state=CandidateStatus.VERIFYING.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return (await self._session.execute(statement)).rowcount == 1

    async def acquire_email_lock(self, normalized_email: str, *, lock_timeout_ms: int) -> None:
        """Serialize the short finalization transaction for one normalized email."""
        digest = sha256(normalized_email.encode()).hexdigest()
        result = await self._session.scalar(
            EMAIL_LOCK_SQL,
            {"resource": f"lead_scraper:email:{digest}", "lock_timeout_ms": lock_timeout_ms},
        )
        if result is None or result < 0:
            raise ConcurrentStateChangeError("could not acquire verified-email lock")

    async def find_accepted_email_duplicate(
        self,
        candidate: Candidate,
        normalized_email: str,
    ) -> UUID | None:
        """Return the deterministic earlier winner or a previously accepted lead."""
        earlier = or_(
            Candidate.created_at < candidate.created_at,
            and_(Candidate.created_at == candidate.created_at, Candidate.id < candidate.id),
        )
        return await self._session.scalar(
            select(Candidate.id)
            .where(
                Candidate.id != candidate.id,
                Candidate.normalized_email == normalized_email,
                Candidate.processing_state.in_(FILTER_ACCEPTED_STATES),
                or_(Candidate.job_id != candidate.job_id, earlier),
            )
            .order_by(Candidate.created_at, Candidate.id)
            .limit(1)
        )

    async def reject_later_verified_email_duplicates(
        self,
        candidate: Candidate,
        normalized_email: str,
    ) -> int:
        """Let an earlier same-job candidate supersede a concurrently finalized winner."""
        later = or_(
            Candidate.created_at > candidate.created_at,
            and_(Candidate.created_at == candidate.created_at, Candidate.id > candidate.id),
        )
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.job_id == candidate.job_id,
                Candidate.id != candidate.id,
                later,
                Candidate.normalized_email == normalized_email,
                Candidate.processing_state == CandidateStatus.VERIFIED.value,
                Candidate.reservation_state == ReservationStatus.NONE.value,
            )
            .values(
                processing_state=CandidateStatus.REJECTED.value,
                rejection_reason="duplicate_email",
                final_verified_email=None,
                normalized_email=None,
                email_classification=EmailClassification.REJECTED.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        displaced = result.rowcount
        if displaced:
            await self._session.execute(
                update(Job)
                .where(Job.id == candidate.job_id)
                .values(
                    verified_count=Job.verified_count - displaced,
                    updated_at=text("SYSUTCDATETIME()"),
                )
            )
        return displaced

    async def complete_verification(
        self,
        candidate_id: UUID,
        *,
        target: CandidateStatus,
        evidence: list[EmailVerificationRecord],
        classification: EmailClassification,
        final_verified_email: str | None = None,
        normalized_email: str | None = None,
        rejection_reason: str | None = None,
    ) -> bool:
        """Conditionally finish a claimed verification without overwriting newer state."""
        validate_candidate_transition(CandidateStatus.VERIFYING, target)
        values: dict[str, object] = {
            "processing_state": target.value,
            "email_verification_evidence": evidence,
            "email_classification": classification.value,
            "final_verified_email": final_verified_email,
            "normalized_email": normalized_email,
            "rejection_reason": rejection_reason,
            "updated_at": text("SYSUTCDATETIME()"),
        }
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.VERIFYING.value,
            )
            .values(**values)
        )
        return result.rowcount == 1

    async def increment_verified_count(self, job_id: UUID) -> None:
        """Increment the durable count in the same transaction as verification finalization."""
        await self._session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                verified_count=Job.verified_count + 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )

    async def prepare_reserved_for_delivery(self, job_id: UUID | None = None) -> int:
        """Promote legacy reserved winners into the explicit pending-delivery state."""
        conditions = [
            Candidate.processing_state == CandidateStatus.RESERVED.value,
            Candidate.reservation_state == ReservationStatus.RESERVED.value,
            Candidate.delivery_state == DeliveryStatus.PENDING.value,
            Candidate.email_classification == EmailClassification.VERIFIED.value,
            Candidate.final_verified_email.is_not(None),
            Candidate.delivery_idempotency_key.is_not(None),
            exists(
                select(Job.id).where(
                    Job.id == Candidate.job_id,
                    Job.status == "running",
                )
            ),
        ]
        if job_id is not None:
            conditions.append(Candidate.job_id == job_id)
        result = await self._session.execute(
            update(Candidate)
            .where(*conditions)
            .values(
                processing_state=CandidateStatus.PENDING_DELIVERY.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount

    async def recover_stale_deliveries(
        self,
        *,
        stale_before: datetime,
        now: datetime,
        max_attempts: int,
        job_id: UUID | None = None,
    ) -> int:
        """Return stale claims to retry, or retain exhausted leads as visible failures."""
        scope = [Candidate.job_id == job_id] if job_id is not None else []
        running_job = exists(
            select(Job.id).where(
                Job.id == Candidate.job_id,
                Job.status == "running",
            )
        )
        exhausted_ids = list(
            (
                await self._session.scalars(
                    select(Candidate.id)
                    .where(
                        Candidate.processing_state == CandidateStatus.DELIVERING.value,
                        Candidate.delivery_state == DeliveryStatus.DELIVERING.value,
                        Candidate.updated_at <= delivery_database_datetime(stale_before),
                        Candidate.delivery_attempts >= max_attempts,
                        running_job,
                        *scope,
                    )
                    .order_by(Candidate.updated_at, Candidate.id)
                )
            ).all()
        )
        exhausted_count = 0
        for candidate_id in exhausted_ids:
            released = await self.complete_delivery_failure(
                candidate_id,
                retry=False,
                next_attempt_at=None,
                error="delivery_attempts_exhausted_after_stale_claim",
            )
            exhausted_count += int(released)
        retryable = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.processing_state == CandidateStatus.DELIVERING.value,
                Candidate.delivery_state == DeliveryStatus.DELIVERING.value,
                Candidate.updated_at <= delivery_database_datetime(stale_before),
                Candidate.delivery_attempts < max_attempts,
                running_job,
                *scope,
            )
            .values(
                processing_state=CandidateStatus.RETRY.value,
                delivery_state=DeliveryStatus.RETRY.value,
                next_delivery_attempt_at=delivery_database_datetime(now),
                last_delivery_error="stale_delivery_recovered",
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return exhausted_count + retryable.rowcount

    async def claim_next_delivery(self, now: datetime) -> Candidate | None:
        """Atomically claim one due final winner with SQL Server skip-locked semantics."""
        candidate_id = (
            await self._session.execute(
                DELIVERY_CLAIM_SQL,
                {"now": delivery_database_datetime(now)},
            )
        ).scalar()
        if candidate_id is None:
            return None
        return await self.require(candidate_id)

    async def claim_next_delivery_for_job(
        self,
        job_id: UUID,
        now: datetime,
    ) -> Candidate | None:
        """Atomically claim one due delivery belonging only to the requested job."""
        candidate_id = (
            await self._session.execute(
                DELIVERY_CLAIM_FOR_JOB_SQL,
                {"job_id": job_id, "now": delivery_database_datetime(now)},
            )
        ).scalar()
        if candidate_id is None:
            return None
        return await self.require(candidate_id)

    async def claim_delivery_by_id(self, candidate_id: UUID, now: datetime) -> Candidate | None:
        """Atomically claim only the requested candidate when it is currently eligible."""
        claimed_id = (
            await self._session.execute(
                DELIVERY_CLAIM_BY_ID_SQL,
                {
                    "candidate_id": candidate_id,
                    "now": delivery_database_datetime(now),
                },
            )
        ).scalar()
        if claimed_id is None:
            return None
        return await self.require(claimed_id)

    async def delivery_attempt_is_active(self, candidate_id: UUID) -> bool:
        """Make inactive-job work inert and authorize HTTP only for a live claim."""
        active, *_ = await self.delivery_attempt_context(candidate_id)
        return active

    async def delivery_attempt_context(
        self,
        candidate_id: UUID,
    ) -> tuple[bool, datetime | None, list[str]]:
        """Authorize delivery and return job context in one server round trip."""
        row = (
            await self._session.execute(
                DELIVERY_ATTEMPT_CONTEXT_SQL,
                {"candidate_id": candidate_id},
            )
        ).one_or_none()
        if row is None:
            return False, None, []
        business_types = row[1]
        if isinstance(business_types, str):
            import json

            business_types = json.loads(business_types)
        return True, row[0], list(business_types or [])

    async def complete_delivery_success(self, candidate_id: UUID) -> bool:
        """Conditionally mark one owned attempt delivered and increment once."""
        return (await self.complete_delivery_success_with_count(candidate_id)) is not None

    async def complete_delivery_success_with_count(self, candidate_id: UUID) -> int | None:
        """Atomically complete delivery and increment its job in one server round trip."""
        delivered_count = (
            await self._session.execute(
                DELIVERY_SUCCESS_SQL,
                {"candidate_id": candidate_id},
            )
        ).scalar_one_or_none()
        return int(delivered_count) if delivered_count is not None else None

    async def complete_delivery_failure(
        self,
        candidate_id: UUID,
        *,
        retry: bool,
        next_attempt_at: datetime | None,
        error: str,
    ) -> bool:
        """Conditionally retain a failed attempt for retry or terminal diagnosis."""
        candidate = await self.require(candidate_id)
        job_running = await JobRepository(self._session).is_running(candidate.job_id)
        if not job_running:
            retry = False
            next_attempt_at = None
            error = "job_not_running"
        target = CandidateStatus.RETRY if retry else CandidateStatus.FAILED
        delivery = DeliveryStatus.RETRY if retry else DeliveryStatus.FAILED
        values: dict[str, object] = {
            "processing_state": target.value,
            "delivery_state": delivery.value,
            "next_delivery_attempt_at": (
                delivery_database_datetime(next_attempt_at)
                if retry and next_attempt_at is not None
                else None
            ),
            "last_delivery_error": error[:500],
            "updated_at": text("SYSUTCDATETIME()"),
        }
        if not retry:
            values["reservation_state"] = ReservationStatus.NONE.value
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.DELIVERING.value,
                Candidate.delivery_state == DeliveryStatus.DELIVERING.value,
            )
            .values(**values)
        )
        if result.rowcount != 1:
            return False
        if retry:
            return True
        decremented = await self._session.execute(
            update(Job)
            .where(
                Job.id == candidate.job_id,
                Job.reserved_count > Job.delivered_count,
                Job.reserved_count > 0,
            )
            .values(
                reserved_count=Job.reserved_count - 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        if decremented.rowcount != 1:
            raise ConcurrentStateChangeError("terminal delivery slot could not be released")
        return True

    async def compensate_delivery_duplicate(self, candidate_id: UUID) -> bool:
        """Release exactly one reserved slot after an authoritative create-time duplicate."""
        candidate = await self.require(candidate_id)
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.DELIVERING.value,
                Candidate.reservation_state == ReservationStatus.RESERVED.value,
                Candidate.delivery_state == DeliveryStatus.DELIVERING.value,
            )
            .values(
                processing_state=CandidateStatus.REJECTED.value,
                reservation_state=ReservationStatus.NONE.value,
                delivery_state=DeliveryStatus.FAILED.value,
                rejection_reason="duplicate_email_existing_prospect",
                next_delivery_attempt_at=None,
                last_delivery_error="business_duplicate:http_409",
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        if result.rowcount != 1:
            return False
        decremented = await self._session.execute(
            update(Job)
            .where(
                Job.id == candidate.job_id,
                Job.reserved_count > Job.delivered_count,
                Job.reserved_count > 0,
            )
            .values(
                reserved_count=Job.reserved_count - 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        if decremented.rowcount != 1:
            raise ConcurrentStateChangeError("reserved slot could not be compensated")
        return True

    async def compensate_delivery_suppression(self, candidate_id: UUID) -> bool:
        """Release one reserved slot when .NET detects a newly active suppression."""
        candidate = await self.require(candidate_id)
        result = await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.DELIVERING.value,
                Candidate.reservation_state == ReservationStatus.RESERVED.value,
                Candidate.delivery_state == DeliveryStatus.DELIVERING.value,
            )
            .values(
                processing_state=CandidateStatus.REJECTED.value,
                reservation_state=ReservationStatus.NONE.value,
                delivery_state=DeliveryStatus.FAILED.value,
                rejection_reason="email_suppressed",
                next_delivery_attempt_at=None,
                last_delivery_error="email_suppressed:http_409",
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        if result.rowcount != 1:
            return False
        decremented = await self._session.execute(
            update(Job)
            .where(
                Job.id == candidate.job_id,
                Job.reserved_count > Job.delivered_count,
                Job.reserved_count > 0,
            )
            .values(
                reserved_count=Job.reserved_count - 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        if decremented.rowcount != 1:
            raise ConcurrentStateChangeError("suppressed delivery slot could not be compensated")
        return True

    async def complete_crawl(
        self,
        candidate_id: UUID,
        *,
        target: CandidateStatus,
        email_candidates: list[EmailCandidateRecord] | None = None,
        verification_evidence: list[EmailVerificationRecord] | None = None,
        rejection_reason: str | None = None,
    ) -> bool:
        """Persist one completed crawl without a concurrent JSON read-modify-write."""
        validate_candidate_transition(CandidateStatus.CRAWLING, target)
        if target not in {
            CandidateStatus.EMAIL_FOUND,
            CandidateStatus.REJECTED,
            CandidateStatus.FAILED,
        }:
            raise ValueError("invalid crawl completion state")
        statement = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.CRAWLING.value,
            )
            .values(
                processing_state=target.value,
                discovered_email_candidates=email_candidates or [],
                email_verification_evidence=verification_evidence or [],
                rejection_reason=rejection_reason,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return (await self._session.execute(statement)).rowcount == 1

    async def update_state(self, candidate_id: UUID, target: CandidateStatus) -> Candidate:
        candidate = await self.require(candidate_id)
        current = CandidateStatus(candidate.processing_state)
        validate_candidate_transition(current, target)
        if target is CandidateStatus.VERIFIED:
            raise ValueError("use record_verified to persist verification evidence and email")
        statement = (
            update(Candidate)
            .where(Candidate.id == candidate_id, Candidate.processing_state == current.value)
            .values(processing_state=target.value, updated_at=text("SYSUTCDATETIME()"))
        )
        result = await self._session.execute(statement)
        if result.rowcount != 1:
            raise ConcurrentStateChangeError(f"candidate {candidate_id} changed concurrently")

        if target is CandidateStatus.DELIVERED:
            await self._session.execute(
                update(Job)
                .where(Job.id == candidate.job_id)
                .values(
                    delivered_count=Job.delivered_count + 1,
                    updated_at=text("SYSUTCDATETIME()"),
                )
            )

        self._session.expire(candidate)
        return await self.require(candidate_id)

    async def record_verified(
        self,
        candidate_id: UUID,
        *,
        final_verified_email: str,
        normalized_email: str,
        evidence: list[EmailVerificationRecord],
    ) -> Candidate:
        """Persist a verified result and increment its durable job counter atomically."""
        if not final_verified_email.strip() or not normalized_email.strip():
            raise ValueError("verified email values must not be empty")
        if len(final_verified_email) > 320 or len(normalized_email) > 320:
            raise ValueError("verified email values must not exceed 320 characters")

        candidate = await self.require(candidate_id)
        current = CandidateStatus(candidate.processing_state)
        validate_candidate_transition(current, CandidateStatus.VERIFIED)
        statement = (
            update(Candidate)
            .where(Candidate.id == candidate_id, Candidate.processing_state == current.value)
            .values(
                processing_state=CandidateStatus.VERIFIED.value,
                final_verified_email=final_verified_email,
                normalized_email=normalized_email,
                email_classification=EmailClassification.VERIFIED.value,
                email_verification_evidence=evidence,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        result = await self._session.execute(statement)
        if result.rowcount != 1:
            raise ConcurrentStateChangeError(f"candidate {candidate_id} changed concurrently")

        await self._session.execute(
            update(Job)
            .where(Job.id == candidate.job_id)
            .values(
                verified_count=Job.verified_count + 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        self._session.expire(candidate)
        return await self.require(candidate_id)

    async def find_duplicate(
        self,
        *,
        job_id: UUID,
        discovery_provider: str,
        provider_place_id: str | None = None,
        normalized_email: str | None = None,
        normalized_phone: str | None = None,
        normalized_business_name: str | None = None,
        normalized_address: str | None = None,
    ) -> DuplicateMatch | None:
        checks: list[tuple[DuplicateKind, Select[tuple[UUID]]]] = []
        if provider_place_id is not None:
            checks.append(
                (
                    DuplicateKind.PROVIDER_PLACE,
                    select(Candidate.id).where(
                        Candidate.job_id == job_id,
                        Candidate.discovery_provider == discovery_provider,
                        Candidate.provider_place_id == provider_place_id,
                    ),
                )
            )

        reserved = Candidate.reservation_state == ReservationStatus.RESERVED.value
        if normalized_email is not None:
            checks.append(
                (
                    DuplicateKind.EMAIL,
                    select(Candidate.id).where(
                        reserved, Candidate.normalized_email == normalized_email
                    ),
                )
            )
        if normalized_phone is not None:
            checks.append(
                (
                    DuplicateKind.PHONE,
                    select(Candidate.id).where(
                        reserved, Candidate.normalized_phone == normalized_phone
                    ),
                )
            )
        if normalized_business_name is not None and normalized_address is not None:
            checks.append(
                (
                    DuplicateKind.BUSINESS_IDENTITY,
                    select(Candidate.id).where(
                        reserved,
                        Candidate.normalized_business_name == normalized_business_name,
                        Candidate.normalized_address == normalized_address,
                    ),
                )
            )

        for kind, statement in checks:
            candidate_id = await self._session.scalar(statement.limit(1))
            if candidate_id is not None:
                return DuplicateMatch(kind=kind, candidate_id=candidate_id)
        return None

    async def reserve(self, candidate_id: UUID) -> ReservationResult:
        """Claim and reserve a verified candidate in one caller-owned transaction."""
        try:
            async with self._session.begin_nested():
                return await self._reserve_in_savepoint(candidate_id)
        except IntegrityError as exc:
            if not is_reserved_email_unique_conflict(exc):
                raise
        await self._session.execute(
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.VERIFIED.value,
            )
            .values(
                processing_state=CandidateStatus.REJECTED.value,
                rejection_reason="duplicate_reserved_email",
                reservation_state=ReservationStatus.NONE.value,
                work_owner=None,
                work_lease_expires_at=None,
                next_work_attempt_at=None,
                work_failure_code=None,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        logger.info(
            "TARGET_SLOT_RESERVATION_DUPLICATE_EMAIL",
            candidate_id=str(candidate_id),
            constraint="uq_candidates_company_reserved_email",
        )
        return ReservationResult.DUPLICATE_EMAIL

    async def _reserve_in_savepoint(self, candidate_id: UUID) -> ReservationResult:
        claim = (
            update(Candidate)
            .where(
                Candidate.id == candidate_id,
                Candidate.processing_state == CandidateStatus.VERIFIED.value,
                Candidate.reservation_state == ReservationStatus.NONE.value,
            )
            .values(
                reservation_state=ReservationStatus.RESERVING.value,
                updated_at=text("SYSUTCDATETIME()"),
            )
            .returning(Candidate.job_id)
        )
        job_id = (await self._session.execute(claim)).scalar_one_or_none()
        if job_id is None:
            return ReservationResult.CANDIDATE_INVALID

        reserved_count = await JobRepository(self._session).try_reserve_slot(job_id)
        if reserved_count is None:
            job = await JobRepository(self._session).require(job_id)
            denial = classify_reservation_denial(job)
            if denial is ReservationDenial.CANCELLED:
                await self._session.execute(
                    update(Candidate)
                    .where(Candidate.id == candidate_id)
                    .values(
                        processing_state=CandidateStatus.FAILED.value,
                        rejection_reason="job_cancelled",
                        reservation_state=ReservationStatus.NONE.value,
                        updated_at=text("SYSUTCDATETIME()"),
                    )
                )
                return ReservationResult.JOB_NOT_RUNNING
            if denial is ReservationDenial.TARGET_FULL:
                await self._session.execute(
                    update(Candidate)
                    .where(Candidate.id == candidate_id)
                    .values(
                        processing_state=CandidateStatus.REJECTED.value,
                        rejection_reason="global_target_full",
                        reservation_state=ReservationStatus.TARGET_FULL.value,
                        updated_at=text("SYSUTCDATETIME()"),
                    )
                )
                return ReservationResult.TARGET_FULL
            if denial is ReservationDenial.JOB_NOT_RUNNING:
                logger.warning(
                    "TARGET_SLOT_RESERVATION_DEFERRED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    job_status=job.status,
                    reserved=job.reserved_count,
                    target=job.requested_total,
                    reason=denial.value,
                )
                await self._session.execute(
                    update(Candidate)
                    .where(Candidate.id == candidate_id)
                    .values(
                        reservation_state=ReservationStatus.NONE.value,
                        updated_at=text("SYSUTCDATETIME()"),
                    )
                )
                return ReservationResult.JOB_NOT_RUNNING
            raise ConcurrentStateChangeError(
                f"job {job_id} reservation lost despite remaining running capacity"
            )

        await self._session.execute(
            update(Candidate)
            .where(Candidate.id == candidate_id)
            .values(
                processing_state=CandidateStatus.PENDING_DELIVERY.value,
                reservation_state=ReservationStatus.RESERVED.value,
                delivery_state=DeliveryStatus.PENDING.value,
                delivery_idempotency_key=uuid4(),
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return ReservationResult.RESERVED


def _phone_identity(value: str | None) -> str | None:
    if value is None:
        return None
    digits = "".join(character for character in value if character.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits or None


def _phone_storage_variants(value: str) -> set[str]:
    identity = _phone_identity(value)
    if identity is None:
        return {value}
    return {identity, f"+1{identity}"}
