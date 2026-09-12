"""Durable, bounded, continuously replenished candidate-stage scheduler."""

import asyncio
import random
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.models.crawling import CrawlDisposition
from ecusa_lead_engine.models.persistence import CandidateStatus, JobStatus
from ecusa_lead_engine.repositories.candidates import CandidateRepository, ReservationResult
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.crawling import CandidateCrawlService
from ecusa_lead_engine.services.filtering import CandidateFilteringService
from ecusa_lead_engine.services.verification import EmailVerificationService

logger = structlog.get_logger(__name__)
CandidateDelivery = Callable[[UUID], Awaitable[int]]
ProgressEmission = Callable[[UUID], Awaitable[bool]]


@dataclass(slots=True)
class _PipelineOutcome:
    crawl_disposition: str | None = None
    static_email_count: int = 0
    fallback_required: bool = False
    fallback_attempted: bool = False
    fallback_email_count: int = 0
    final_email_candidate_count: int = 0
    verification_attempted: bool = False
    verified_email_count: int = 0
    dotnet_duplicate_checked: bool = False
    reservation_attempted: bool = False
    delivery_attempted: bool = False


class CandidateWorker:
    """Claim candidates from SQL and advance each immediately to its next durable boundary."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        filtering: CandidateFilteringService,
        crawling: CandidateCrawlService,
        verification: EmailVerificationService,
        *,
        delivery: CandidateDelivery | None,
        progress_emission: ProgressEmission | None,
        concurrency: int,
        per_user_concurrency: int,
        per_job_concurrency: int,
        per_zip_concurrency: int,
        poll_interval_seconds: float,
        lease_seconds: float,
        max_attempts: int,
        retry_base_seconds: float,
        retry_max_seconds: float,
        now: Callable[[], datetime] | None = None,
        random_value: Callable[[], float] = random.random,
    ) -> None:
        if (
            min(
                concurrency,
                per_user_concurrency,
                per_job_concurrency,
                per_zip_concurrency,
                max_attempts,
            )
            < 1
        ):
            raise ValueError("candidate worker integer bounds must be positive")
        if min(poll_interval_seconds, lease_seconds, retry_base_seconds, retry_max_seconds) <= 0:
            raise ValueError("candidate worker time bounds must be positive")
        if retry_max_seconds < retry_base_seconds:
            raise ValueError("candidate retry maximum must be at least its base")
        if per_user_concurrency > concurrency:
            raise ValueError("per-user candidate concurrency cannot exceed global concurrency")
        if per_job_concurrency > concurrency:
            raise ValueError("per-job candidate concurrency cannot exceed global concurrency")
        if per_zip_concurrency > per_job_concurrency:
            raise ValueError("per-ZIP candidate concurrency cannot exceed per-job concurrency")
        self._session_factory = session_factory
        self._filtering = filtering
        self._crawling = crawling
        self._verification = verification
        self._delivery = delivery
        self._progress_emission = progress_emission
        self._concurrency = concurrency
        self._per_user_concurrency = per_user_concurrency
        self._per_job_concurrency = per_job_concurrency
        self._per_zip_concurrency = per_zip_concurrency
        self._poll_interval = poll_interval_seconds
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts
        self._retry_base = retry_base_seconds
        self._retry_max = retry_max_seconds
        self._now = now or (lambda: datetime.now(UTC))
        self._random = random_value
        self._owner = f"candidate-worker:{uuid4()}"
        self._wake = asyncio.Event()

    def wake(self) -> None:
        """Advisory low-latency wake; SQL remains authoritative."""
        self._wake.set()

    async def run_once(self) -> int:
        active: set[asyncio.Task[None]] = set()
        processed = 0
        while True:
            while len(active) < self._concurrency:
                candidate = await self._claim()
                if candidate is None:
                    break
                processed += 1
                active.add(
                    asyncio.create_task(
                        self._advance(candidate),
                        name=f"candidate-work:{candidate.id}",
                    )
                )
            if not active:
                return processed
            done, active = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                try:
                    task.result()
                except Exception as exc:
                    logger.error("candidate_worker_task_failed", error_type=type(exc).__name__)

    async def _claim(self) -> Candidate | None:
        now = self._now()
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            await repository.fail_exhausted_work(now=now, max_attempts=self._max_attempts)
            return await repository.claim_next_work(
                owner=self._owner,
                now=now,
                lease_expires_at=now + timedelta(seconds=self._lease_seconds),
                per_user_limit=self._per_user_concurrency,
                per_job_limit=self._per_job_concurrency,
                per_zip_limit=self._per_zip_concurrency,
                max_attempts=self._max_attempts,
            )

    async def _advance(self, claimed: Candidate) -> None:
        heartbeat_stop = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._heartbeat(claimed.id, heartbeat_stop),
            name=f"candidate-heartbeat:{claimed.id}",
        )
        initial_state = CandidateStatus(claimed.processing_state)
        failure: Exception | None = None
        outcome = _PipelineOutcome()
        try:
            await self._advance_stages(claimed.id, claimed.job_id, outcome=outcome)
        except Exception as exc:
            failure = exc
            database_error_number, database_object = _integrity_details(exc)
            logger.warning(
                "candidate_work_failed",
                job_id=str(claimed.job_id),
                candidate_id=str(claimed.id),
                attempt=claimed.work_attempts,
                error_type=type(exc).__name__,
                database_error_number=database_error_number,
                database_object=database_object,
            )
        finally:
            heartbeat_stop.set()
            await heartbeat

        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            current = await repository.require(claimed.id)
            if current.work_owner != self._owner:
                return
            terminal = CandidateStatus(current.processing_state) in {
                CandidateStatus.PENDING_DELIVERY,
                CandidateStatus.DELIVERING,
                CandidateStatus.DELIVERED,
                CandidateStatus.RETRY,
                CandidateStatus.REJECTED,
                CandidateStatus.FAILED,
            }
            if terminal:
                self._log_pipeline_outcome(claimed, current, outcome)
                await repository.release_work(claimed.id, owner=self._owner)
                return
            if failure is not None and (
                isinstance(failure, IntegrityError) or current.work_attempts >= self._max_attempts
            ):
                await repository.fail_claimed_work(
                    claimed.id,
                    owner=self._owner,
                    reason=type(failure).__name__,
                )
                logger.info(
                    "CANDIDATE_PIPELINE_OUTCOME",
                    candidate_id=str(claimed.id),
                    job_id=str(claimed.job_id),
                    domain=getattr(claimed, "domain", None),
                    terminal_reason="candidate_work_attempts_exhausted",
                )
                return
            progressed = CandidateStatus(current.processing_state) is not initial_state
            retry_at = None
            failure_code = None
            recoverable_wait = CandidateStatus(current.processing_state) in {
                CandidateStatus.CRAWLING,
                CandidateStatus.VERIFYING,
            }
            if failure is not None or not progressed or recoverable_wait:
                retry_at = self._now() + timedelta(seconds=self._retry_delay(current.work_attempts))
                if failure is not None:
                    failure_code = type(failure).__name__
                elif recoverable_wait:
                    failure_code = "recoverable_wait"
                else:
                    failure_code = "no_progress"
            await repository.release_work(
                claimed.id,
                owner=self._owner,
                next_attempt_at=retry_at,
                failure_code=failure_code,
            )

    async def _advance_stages(
        self,
        candidate_id: UUID,
        job_id: UUID,
        *,
        outcome: _PipelineOutcome | None = None,
    ) -> None:
        outcome = outcome or _PipelineOutcome()
        crawl_email_count: int | None = None
        for _ in range(6):
            candidate = await self._claimed_candidate(candidate_id)
            if candidate is None:
                return
            state = CandidateStatus(candidate.processing_state)
            if state is CandidateStatus.DISCOVERED:
                if not await self._work_allowed(job_id):
                    return
                await self._filtering.filter_candidate(candidate_id)
                continue
            if state in {CandidateStatus.FILTERED, CandidateStatus.CRAWLING}:
                if not await self._work_allowed(job_id):
                    return
                direct = await self._crawling.crawl_candidate(
                    candidate_id,
                    recover_crawling=True,
                    continue_work=lambda: self._work_allowed(job_id),
                )
                crawl_email_count = direct.email_candidate_count
                outcome.crawl_disposition = direct.disposition.value
                outcome.static_email_count = direct.static_email_count
                outcome.fallback_required = direct.fallback_required
                outcome.fallback_attempted = direct.fallback_attempted
                outcome.fallback_email_count = direct.fallback_email_count
                outcome.final_email_candidate_count = direct.email_candidate_count
                if direct.requires_browser_fallback:
                    await self._crawling.fail_browser_unavailable(candidate_id)
                    return
                elif direct.disposition is not CrawlDisposition.EMAIL_FOUND:
                    return
                state = CandidateStatus.EMAIL_FOUND

            if state in {CandidateStatus.EMAIL_FOUND, CandidateStatus.VERIFYING}:
                verification_started = time.perf_counter()
                outcome.verification_attempted = True
                logger.info(
                    "EMAIL_VERIFICATION_STARTED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    zip_code=str(getattr(candidate, "zip_code", "")),
                    duration_ms=0,
                    page=None,
                    outcome="started",
                    email_count=(
                        crawl_email_count
                        if crawl_email_count is not None
                        else len(getattr(candidate, "discovered_email_candidates", ()))
                    ),
                )
                result = await self._verification.verify_candidate(
                    candidate_id,
                    recover_verifying=True,
                )
                outcome.verified_email_count = int(result.verified)
                outcome.dotnet_duplicate_checked = result.authoritative_duplicate_checked
                logger.info(
                    "EMAIL_VERIFICATION_COMPLETED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    zip_code=str(getattr(candidate, "zip_code", "")),
                    attempted=result.emails_checked,
                    verified=int(result.verified),
                    rejected=int(not result.verified),
                    duration_ms=(time.perf_counter() - verification_started) * 1_000,
                    page=None,
                    outcome="verified" if result.verified else "rejected",
                )
                if not result.verified:
                    return
                state = CandidateStatus.VERIFIED

            if state is CandidateStatus.VERIFIED:
                outcome.reservation_attempted = True
                reserve_started = time.perf_counter()
                async with self._session_factory.begin() as session:
                    reservation = await CandidateRepository(session).reserve(candidate_id)
                if reservation is ReservationResult.RESERVED:
                    reserve_duration_ms = (time.perf_counter() - reserve_started) * 1_000
                    logger.info(
                        "TARGET_SLOT_RESERVED",
                        job_id=str(job_id),
                        candidate_id=str(candidate_id),
                        zip_code=str(getattr(candidate, "zip_code", "")),
                        duration_ms=reserve_duration_ms,
                    )
                    await self._emit_progress(job_id)
                    if self._delivery is not None and await self._job_running(job_id):
                        outcome.delivery_attempted = True
                        await self._delivery(candidate_id)
                return
            return

    @staticmethod
    def _log_pipeline_outcome(
        claimed: Candidate,
        current: Candidate,
        outcome: _PipelineOutcome,
    ) -> None:
        status = CandidateStatus(current.processing_state)
        logger.info(
            "CANDIDATE_PIPELINE_OUTCOME",
            candidate_id=str(claimed.id),
            job_id=str(claimed.job_id),
            domain=getattr(claimed, "domain", None),
            filter_decision=("rejected" if status is CandidateStatus.REJECTED else "eligible"),
            crawl_disposition=outcome.crawl_disposition,
            static_email_count=outcome.static_email_count,
            fallback_required=outcome.fallback_required,
            fallback_attempted=outcome.fallback_attempted,
            fallback_email_count=outcome.fallback_email_count,
            final_email_candidate_count=(
                outcome.final_email_candidate_count
                or len(getattr(current, "discovered_email_candidates", ()))
            ),
            verification_attempted=outcome.verification_attempted,
            verified_email_count=outcome.verified_email_count,
            dotnet_duplicate_checked=outcome.dotnet_duplicate_checked,
            reservation_attempted=outcome.reservation_attempted,
            delivery_attempted=outcome.delivery_attempted,
            terminal_reason=getattr(current, "rejection_reason", None) or status.value,
        )

    async def _claimed_candidate(self, candidate_id: UUID) -> Candidate | None:
        async with self._session_factory() as session:
            candidate = await CandidateRepository(session).require(candidate_id)
            return candidate if candidate.work_owner == self._owner else None

    async def _work_allowed(self, job_id: UUID) -> bool:
        async with self._session_factory() as session:
            job = await JobRepository(session).require(job_id)
            return (
                JobStatus(job.status) is JobStatus.RUNNING
                and job.reserved_count < job.requested_total
            )

    async def _job_running(self, job_id: UUID) -> bool:
        async with self._session_factory() as session:
            job = await JobRepository(session).require(job_id)
            return JobStatus(job.status) is JobStatus.RUNNING

    async def _heartbeat(self, candidate_id: UUID, stop: asyncio.Event) -> None:
        interval = self._lease_seconds / 3
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                continue
            except TimeoutError:
                pass
            try:
                async with self._session_factory.begin() as session:
                    renewed = await CandidateRepository(session).renew_work_lease(
                        candidate_id,
                        owner=self._owner,
                        lease_expires_at=self._now() + timedelta(seconds=self._lease_seconds),
                    )
            except Exception as exc:
                logger.warning(
                    "candidate_heartbeat_failed",
                    candidate_id=str(candidate_id),
                    error_type=type(exc).__name__,
                )
                return
            if not renewed:
                return

    def _retry_delay(self, attempt: int) -> float:
        base = min(self._retry_max, self._retry_base * (2 ** max(0, attempt - 1)))
        return min(self._retry_max, base + (base * 0.2 * self._random()))

    async def _emit_progress(self, job_id: UUID) -> None:
        if self._progress_emission is not None:
            await self._progress_emission(job_id)

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            self._wake.clear()
            try:
                processed = await self.run_once()
            except Exception as exc:
                processed = 0
                logger.error("candidate_poll_failed", error_type=type(exc).__name__)
            if stop_event.is_set():
                return
            if processed:
                continue
            with suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=self._poll_interval)


def _integrity_details(exc: Exception) -> tuple[int | None, str | None]:
    """Extract safe SQL diagnostics without logging statements or parameter values."""
    if not isinstance(exc, IntegrityError):
        return None, None
    original = getattr(exc, "orig", None)
    message = " ".join(str(value) for value in getattr(original, "args", ()))
    number_match = re.search(r"\((2601|2627|547|515|8115)\)", message)
    object_match = re.search(
        r"(?:constraint|index)\s+['\"]([^'\"]+)['\"]",
        message,
        flags=re.IGNORECASE,
    )
    return (
        int(number_match.group(1)) if number_match else None,
        object_match.group(1)[:128] if object_match else None,
    )
