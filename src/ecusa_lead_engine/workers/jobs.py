"""Bounded multi-process-safe polling for durable scrape jobs."""

import asyncio
import random
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import uuid4

import structlog
from sqlalchemy.exc import (
    DataError,
    DBAPIError,
    DisconnectionError,
    IntegrityError,
    InvalidRequestError,
    NotSupportedError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import (
    TimeoutError as SQLAlchemyTimeoutError,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import (
    ACTIVE_JOB_PASSES,
    JOB_CLAIMS,
    JOB_OUTCOMES,
    JOB_PASS_DURATION,
)
from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.repositories.errors import ConcurrentStateChangeError
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.coordinator import JobCoordinator, JobPassError

logger = structlog.get_logger(__name__)
JobRepositoryFactory = Callable[[AsyncSession], JobRepository]
BeforeJobPass = Callable[[], Awaitable[None]]


class WorkerFailureKind(StrEnum):
    TRANSIENT = "transient"
    NON_RETRYABLE_INTERNAL = "non_retryable_internal"


class JobWorker:
    """Claim only a bounded number of jobs and advance each by one fair pass."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        coordinator: JobCoordinator,
        *,
        concurrency: int,
        poll_interval_seconds: float,
        stale_after_seconds: float,
        retry_max_attempts: int = 3,
        retry_initial_delay_seconds: float = 5.0,
        retry_max_delay_seconds: float = 60.0,
        retry_jitter_ratio: float = 0.2,
        now: Callable[[], datetime] | None = None,
        random_value: Callable[[], float] | None = None,
        job_repository_factory: JobRepositoryFactory = JobRepository,
        before_job_pass: BeforeJobPass | None = None,
    ) -> None:
        if (
            concurrency < 1
            or poll_interval_seconds <= 0
            or stale_after_seconds <= 0
            or retry_max_attempts < 1
            or retry_initial_delay_seconds <= 0
            or retry_max_delay_seconds < retry_initial_delay_seconds
            or not 0 <= retry_jitter_ratio <= 1
        ):
            raise ValueError("job worker bounds must be positive")
        self._session_factory = session_factory
        self._coordinator = coordinator
        self._concurrency = concurrency
        self._poll_interval = poll_interval_seconds
        self._stale_after = stale_after_seconds
        self._retry_max_attempts = retry_max_attempts
        self._retry_initial_delay = retry_initial_delay_seconds
        self._retry_max_delay = retry_max_delay_seconds
        self._retry_jitter_ratio = retry_jitter_ratio
        self._now = now or (lambda: datetime.now(UTC))
        self._random = random_value or random.random
        self._job_repository_factory = job_repository_factory
        self._before_job_pass = before_job_pass
        self._retry_attempts: OrderedDict[object, int] = OrderedDict()
        self._startup_recovery_complete = False
        self._owner = uuid4()

    async def run_once(self) -> int:
        if not self._startup_recovery_complete:
            async with self._session_factory.begin() as session:
                repository = self._job_repository_factory(session)
                recover = getattr(repository, "recover_interrupted_verified_jobs", None)
                recovered_job_ids = await recover() if recover is not None else []
            self._startup_recovery_complete = True
            for recovered_job_id in recovered_job_ids:
                logger.info(
                    "verified_candidate_recovered",
                    job_id=str(recovered_job_id),
                    recovery_state="verified_unreserved",
                )
        now = self._now()
        claimed: list[Job] = []
        for _ in range(self._concurrency):
            async with self._session_factory.begin() as session:
                job = await self._job_repository_factory(session).claim_next(
                    lease_owner=self._owner,
                    now=now,
                    lease_expires_at=now + timedelta(seconds=self._stale_after),
                )
            if job is None:
                break
            claimed.append(job)
            JOB_CLAIMS.inc()
        if not claimed:
            return 0
        await asyncio.gather(*(self._advance(job) for job in claimed))
        return len(claimed)

    async def _advance(self, job: Job) -> None:
        started = time.perf_counter()
        ACTIVE_JOB_PASSES.inc()
        heartbeat_stop = asyncio.Event()
        release_at: datetime | None = None
        terminal = False
        heartbeat = asyncio.create_task(
            self._heartbeat(job, heartbeat_stop),
            name=f"job-heartbeat-{job.id}",
        )
        try:
            if self._before_job_pass is not None:
                await self._before_job_pass()
            result = await self._coordinator.run_pass(job.id)
        except Exception as exc:
            failure = _failure_context(exc)
            kind = _classify_failure(failure.cause)
            attempt = self._retry_attempts.get(job.id, 0) + 1
            retryable = kind is WorkerFailureKind.TRANSIENT and attempt < self._retry_max_attempts
            delay = self._retry_delay(attempt) if retryable else None
            next_retry_at = self._now() + timedelta(seconds=delay) if delay is not None else None
            database_sqlstate, database_error_number = _database_error_details(failure.cause)
            logger.error(
                "job_worker_pass_failed",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                stage=failure.stage,
                error_type=type(failure.cause).__name__,
                error_message=_safe_exception_message(failure.cause),
                database_sqlstate=database_sqlstate,
                database_error_number=database_error_number,
                failure_kind=kind.value,
                retryable=retryable,
                retry_attempt=attempt,
                next_retry_at=next_retry_at.isoformat() if next_retry_at is not None else None,
                retry_delay_seconds=delay,
                session_in_transaction=failure.session_in_transaction,
                transaction_origin=failure.transaction_origin,
                discovery_persistence_committed=failure.discovery_committed,
            )
            if retryable:
                self._retry_attempts[job.id] = attempt
                self._retry_attempts.move_to_end(job.id)
                while len(self._retry_attempts) > 1_024:
                    self._retry_attempts.popitem(last=False)
                release_at = next_retry_at
            else:
                self._retry_attempts.pop(job.id, None)
                terminal = await self._fail_job(job)
        else:
            self._retry_attempts.pop(job.id, None)
            logger.info(
                "job_worker_pass_completed",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                disposition=result.disposition.value,
            )
            if result.terminal:
                JOB_OUTCOMES.labels(status=result.disposition.value).inc()
                terminal = True
            else:
                release_at = self._now() + timedelta(seconds=self._poll_interval)
        finally:
            heartbeat_stop.set()
            await heartbeat
            ACTIVE_JOB_PASSES.dec()
            JOB_PASS_DURATION.observe(time.perf_counter() - started)
        if terminal or release_at is None:
            return
        try:
            async with self._session_factory.begin() as session:
                await self._job_repository_factory(session).release_claim(
                    job.id, lease_owner=self._owner, available_at=release_at
                )
        except Exception as exc:
            logger.warning(
                "job_claim_release_failed",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                stage="claim_release",
                error_type=type(exc).__name__,
                error_message=_safe_exception_message(exc),
            )

    async def _fail_job(self, job: Job) -> bool:
        """Make a programming error durably terminal without persisting raw diagnostics."""
        try:
            async with self._session_factory.begin() as session:
                repository = self._job_repository_factory(session)
                current = await repository.require(job.id)
                if JobStatus(current.status) is not JobStatus.RUNNING:
                    return True
                await repository.update_state(
                    job.id,
                    JobStatus.FAILED,
                    failure_summary="Internal processing error",
                )
            return True
        except Exception as exc:
            logger.error(
                "job_worker_failure_finalization_failed",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                stage="failure_finalization",
                error_type=type(exc).__name__,
                error_message=_safe_exception_message(exc),
            )
            return False

    def _retry_delay(self, attempt: int) -> float:
        base = min(
            self._retry_initial_delay * (2 ** max(0, attempt - 1)),
            self._retry_max_delay,
        )
        jitter = base * self._retry_jitter_ratio * ((self._random() * 2) - 1)
        return max(0.0, min(self._retry_max_delay, base + jitter))

    async def _heartbeat(self, job: Job, stop_event: asyncio.Event) -> None:
        interval = self._stale_after / 3
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                continue
            except TimeoutError:
                pass
            try:
                async with self._session_factory.begin() as session:
                    active = await self._job_repository_factory(session).touch_claim(
                        job.id,
                        lease_owner=self._owner,
                        lease_expires_at=self._now() + timedelta(seconds=self._stale_after),
                    )
                if not active:
                    return
            except Exception as exc:
                logger.warning(
                    "job_heartbeat_failed",
                    job_id=str(job.id),
                    correlation_id=job.correlation_id,
                    error_type=type(exc).__name__,
                )

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                processed = await self.run_once()
            except Exception as exc:
                processed = 0
                logger.error("job_poll_failed", error_type=type(exc).__name__)
            if processed:
                continue
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval)
            except TimeoutError:
                continue


class _FailureContext:
    def __init__(
        self,
        cause: Exception,
        *,
        stage: str,
        discovery_committed: bool,
        session_in_transaction: bool | None,
        transaction_origin: str | None,
    ) -> None:
        self.cause = cause
        self.stage = stage
        self.discovery_committed = discovery_committed
        self.session_in_transaction = session_in_transaction
        self.transaction_origin = transaction_origin


def _failure_context(error: Exception) -> _FailureContext:
    if isinstance(error, JobPassError):
        return _FailureContext(
            error.cause,
            stage=error.stage,
            discovery_committed=error.discovery_committed,
            session_in_transaction=error.session_in_transaction,
            transaction_origin=error.transaction_origin,
        )
    return _FailureContext(
        error,
        stage="coordinator",
        discovery_committed=False,
        session_in_transaction=None,
        transaction_origin=None,
    )


def _classify_failure(error: Exception) -> WorkerFailureKind:
    if isinstance(
        error,
        (InvalidRequestError, AssertionError, ValueError, ConcurrentStateChangeError),
    ):
        return WorkerFailureKind.NON_RETRYABLE_INTERNAL
    if isinstance(error, (DataError, IntegrityError, ProgrammingError, NotSupportedError)):
        return WorkerFailureKind.NON_RETRYABLE_INTERNAL
    if isinstance(
        error,
        (
            OperationalError,
            DisconnectionError,
            SQLAlchemyTimeoutError,
            ConnectionError,
            TimeoutError,
        ),
    ):
        return WorkerFailureKind.TRANSIENT
    if isinstance(error, DBAPIError):
        # Drivers do not consistently promote deadlocks, lock timeouts, and connection
        # interruptions to OperationalError. Retrying an unclassified DBAPI failure is
        # bounded, while treating it as a programming failure can discard recoverable work.
        return WorkerFailureKind.TRANSIENT
    return WorkerFailureKind.NON_RETRYABLE_INTERNAL


_SQLSTATE_PATTERN = re.compile(r"^[A-Z0-9]{5}$", re.IGNORECASE)
_BRACKETED_SQLSTATE_PATTERN = re.compile(r"\[([A-Z0-9]{5})\]", re.IGNORECASE)
_NATIVE_ERROR_PATTERN = re.compile(r"\((-?\d{3,6})\)")


def _database_error_details(error: Exception) -> tuple[str | None, int | None]:
    """Extract non-sensitive driver identifiers without logging SQL or parameters."""
    if not isinstance(error, DBAPIError):
        return None, None
    original = getattr(error, "orig", None)
    values = getattr(original, "args", ())
    diagnostic = " ".join(str(value) for value in values)
    sqlstate = None
    for value in values:
        token = str(value).strip()
        if _SQLSTATE_PATTERN.fullmatch(token):
            sqlstate = token.upper()
            break
        sqlstate_match = _BRACKETED_SQLSTATE_PATTERN.search(token)
        if sqlstate_match is not None:
            sqlstate = sqlstate_match.group(1).upper()
            break
    native_match = _NATIVE_ERROR_PATTERN.search(diagnostic)
    native_error = int(native_match.group(1)) if native_match is not None else None
    return sqlstate, native_error


def _safe_exception_message(error: Exception) -> str:
    if isinstance(error, (InvalidRequestError, AssertionError, ConcurrentStateChangeError)):
        message = str(error).strip()
        return message[:500] if message else type(error).__name__
    if _classify_failure(error) is WorkerFailureKind.TRANSIENT:
        return "Temporary infrastructure failure"
    return "Internal processing failure"
