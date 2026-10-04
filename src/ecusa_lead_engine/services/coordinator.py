"""Bounded, restart-safe orchestration of the approved lead pipeline."""

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

import structlog
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import (
    RESERVATION_TO_DELIVERY_MS,
    TIME_TO_FIRST_VERIFIED_MS,
    VERIFIED_TO_RESERVATION_MS,
)
from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.crawling import CrawlDisposition
from ecusa_lead_engine.models.discovery import DiscoveryOutcome
from ecusa_lead_engine.models.persistence import CandidateStatus, JobStatus
from ecusa_lead_engine.models.requests import ZipCode
from ecusa_lead_engine.providers.errors import PermanentDiscoveryProviderError
from ecusa_lead_engine.repositories.candidates import CandidateRepository, ReservationResult
from ecusa_lead_engine.repositories.errors import ConcurrentStateChangeError
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.crawling import CandidateCrawlService
from ecusa_lead_engine.services.discovery import DiscoveryTransactionError
from ecusa_lead_engine.services.filtering import CandidateFilteringService
from ecusa_lead_engine.services.target_controller import (
    TargetController,
    TargetDecision,
    TargetEvaluation,
    TargetSnapshot,
)
from ecusa_lead_engine.services.verification import EmailVerificationService

logger = structlog.get_logger(__name__)

DiscoveryWave = Callable[[UUID, list[ZipCode]], Awaitable[list[DiscoveryOutcome]]]
DeliveryProgress = Callable[[UUID], Awaitable[int]]
CandidateDeliveryProgress = Callable[[UUID], Awaitable[int]]
ProgressEmission = Callable[[UUID], Awaitable[bool]]
CandidateWake = Callable[[], None]

PIPELINE_STATES = {
    CandidateStatus.DISCOVERED,
    CandidateStatus.FILTERED,
    CandidateStatus.CRAWLING,
    CandidateStatus.EMAIL_FOUND,
    CandidateStatus.VERIFYING,
    CandidateStatus.VERIFIED,
}
DELIVERY_OPEN_STATES = {
    CandidateStatus.RESERVED,
    CandidateStatus.PENDING_DELIVERY,
    CandidateStatus.DELIVERING,
    CandidateStatus.RETRY,
}


class JobPassDisposition(StrEnum):
    PROGRESSED = "progressed"
    WAITING_DELIVERY = "waiting_delivery"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class JobPassResult:
    job_id: UUID
    disposition: JobPassDisposition
    terminal: bool
    target_decision: TargetDecision | None = None


class JobPassError(RuntimeError):
    """Describe a failed coordinator stage while retaining the original exception type."""

    def __init__(
        self,
        cause: Exception,
        stage: str,
        discovery_committed: bool,
        session_in_transaction: bool | None = None,
        transaction_origin: str | None = None,
    ) -> None:
        super().__init__(f"job coordinator stage failed: {stage}")
        self.cause = cause
        self.stage = stage
        self.discovery_committed = discovery_committed
        self.session_in_transaction = session_in_transaction
        self.transaction_origin = transaction_origin


@dataclass(slots=True)
class _JobPassTrace:
    stage: str = "load_and_touch"
    discovery_committed: bool = False
    first_verified_observed: bool = False
    target_snapshot: TargetSnapshot | None = None
    pipeline_work_attempted: bool = False


@dataclass(frozen=True, slots=True)
class _CandidatePipelineResult:
    candidate_id: UUID
    verified: bool = False
    reserved: bool = False
    verified_at: float | None = None
    reservation_started_at: float | None = None


@dataclass(frozen=True, slots=True)
class _TargetActivity:
    processable_candidates: int
    active_candidates: int
    pending_deliveries: int
    retryable_deliveries: int

    @property
    def actionable_supply(self) -> int:
        return (
            self.processable_candidates
            + self.active_candidates
            + self.pending_deliveries
            + self.retryable_deliveries
        )


class JobCoordinator:
    """Advance one already-claimed job through one bounded pipeline pass."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        discovery_wave: DiscoveryWave,
        filtering: CandidateFilteringService,
        crawling: CandidateCrawlService,
        verification: EmailVerificationService,
        *,
        delivery_enabled: bool,
        candidate_batch_size: int,
        candidate_backlog: int,
        candidate_concurrency: int = 4,
        discovery_zip_wave_concurrency: int = 5,
        delivery_progress: DeliveryProgress | None = None,
        candidate_delivery_progress: CandidateDeliveryProgress | None = None,
        progress_emission: ProgressEmission | None = None,
        candidate_scheduler_enabled: bool = False,
        candidate_wake: CandidateWake | None = None,
    ) -> None:
        if (
            candidate_batch_size < 1
            or candidate_backlog < 1
            or candidate_concurrency < 1
            or discovery_zip_wave_concurrency < 1
        ):
            raise ValueError("coordinator candidate bounds must be positive")
        self._session_factory = session_factory
        self._discover = discovery_wave
        self._filtering = filtering
        self._crawling = crawling
        self._verification = verification
        self._delivery_enabled = delivery_enabled
        self._batch_size = candidate_batch_size
        self._backlog = candidate_backlog
        self._candidate_concurrency = candidate_concurrency
        self._discovery_zip_wave_concurrency = discovery_zip_wave_concurrency
        self._delivery_progress = delivery_progress
        self._candidate_delivery_progress = candidate_delivery_progress
        self._progress_emission = progress_emission
        self._candidate_scheduler_enabled = candidate_scheduler_enabled
        self._candidate_wake = candidate_wake
        self._target_controller = TargetController(session_factory)
        self._snapshot_evaluations: dict[UUID, TargetEvaluation] = {}

    async def run_pass(self, job_id: UUID) -> JobPassResult:
        """Perform bounded work without retaining a transaction across network calls."""
        pass_started = time.perf_counter()
        logger.info(
            "JOB_PASS_STARTED",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=None,
            duration_ms=0,
            page=None,
            outcome="started",
        )
        trace = _JobPassTrace()
        try:
            result = await self._run_pass(job_id, trace)
        except JobPassError:
            self._log_pass_completed(job_id, pass_started, "failed")
            raise
        except Exception as exc:
            cause = exc
            session_in_transaction = None
            transaction_origin = None
            committed = trace.discovery_committed
            if isinstance(exc, DiscoveryTransactionError):
                cause = exc.cause
                session_in_transaction = exc.session_in_transaction
                transaction_origin = exc.transaction_origin
                committed = committed or exc.discovery_committed
            self._log_pass_completed(job_id, pass_started, f"failed:{type(cause).__name__}")
            raise JobPassError(
                cause=cause,
                stage=trace.stage,
                discovery_committed=committed,
                session_in_transaction=session_in_transaction,
                transaction_origin=transaction_origin,
            ) from exc
        self._log_pass_completed(job_id, pass_started, result.disposition.value)
        return result

    async def _run_pass(self, job_id: UUID, trace: _JobPassTrace) -> JobPassResult:
        """Execute one pass and immediately consume newly discovered candidates."""
        job = await self._load_job(job_id)
        job_started_at = job.started_at or job.created_at or datetime.now(UTC)
        trace.first_verified_observed = job.verified_count > 0
        status = JobStatus(job.status)
        if status is JobStatus.CANCELLED:
            trace.stage = "cancellation_cleanup"
            await self._stop_cancelled_delivery(job_id)
            await self._emit_progress(job_id)
            return JobPassResult(job_id, JobPassDisposition.CANCELLED, True)
        if status is not JobStatus.RUNNING:
            await self._emit_progress(job_id)
            return JobPassResult(job_id, JobPassDisposition(status.value), True)

        trace.stage = "snapshot"
        job, pipeline_count, delivery_open_count, activity = await self._snapshot(job_id)
        evaluation = await self._evaluate_target(job_id)
        trace.target_snapshot = evaluation.snapshot
        if self._candidate_scheduler_enabled and evaluation.snapshot.discovered_candidates:
            trace.stage = "filtering"
            started = time.perf_counter()
            await self._filtering.filter_next_batch(job_id, limit=self._batch_size)
            self._log_stage_timing("filtering", started, job_id)
            trace.stage = "snapshot"
            job, pipeline_count, delivery_open_count, activity = await self._snapshot(job_id)
            evaluation = await self._evaluate_target(job_id)
            trace.target_snapshot = evaluation.snapshot
        if (
            self._candidate_scheduler_enabled
            and pipeline_count
            and self._candidate_wake is not None
        ):
            self._candidate_wake()
        if delivery_open_count and self._delivery_progress is not None:
            stopped = await self._stop_result(job_id)
            if stopped is not None:
                return stopped
            trace.stage = "delivery"
            await self._delivery_progress(job_id)
            await self._emit_progress(job_id)
            trace.stage = "snapshot"
            job, _, delivery_open_count, activity = await self._snapshot(job_id)
            evaluation = await self._evaluate_target(job_id)
            trace.target_snapshot = evaluation.snapshot
        target_result = await self._terminal_result(evaluation)
        if target_result is not None:
            return target_result

        if not self._candidate_scheduler_enabled and evaluation.decision not in {
            TargetDecision.CONTINUE_DELIVERIES,
            TargetDecision.WAIT_FOR_INFLIGHT,
        }:
            stopped = await self._advance_pipeline(job_id, trace, job_started_at)
            if stopped is not None:
                return stopped

        if trace.pipeline_work_attempted:
            trace.stage = "snapshot"
            job, pipeline_count, delivery_open_count, activity = await self._snapshot(job_id)
            evaluation = await self._evaluate_target(job_id)
            trace.target_snapshot = evaluation.snapshot
            target_result = await self._terminal_result(evaluation)
            if target_result is not None:
                return target_result

        if evaluation.decision is TargetDecision.CONTINUE_DISCOVERY:
            actionable_supply = activity.actionable_supply
            desired_backlog = self._desired_backlog(job, actionable_supply)
            zip_codes = self._fair_zip_wave(
                job,
                min(
                    self._discovery_page_limit(job, actionable_supply, desired_backlog),
                    self._discovery_zip_wave_concurrency,
                ),
            )
            if zip_codes:
                logger.info(
                    "DISCOVERY_CONTINUED_FOR_TARGET",
                    job_id=str(job.id),
                    target=job.requested_total,
                    delivered=job.delivered_count,
                    reserved=job.reserved_count,
                    remaining=max(0, job.requested_total - job.reserved_count),
                    processable_candidates=activity.processable_candidates,
                    active_candidates=activity.active_candidates,
                    pending_deliveries=activity.pending_deliveries,
                    retryable_deliveries=activity.retryable_deliveries,
                    discovery_remaining=True,
                    next_pages={
                        zip_code: job.zip_state.root[zip_code].discovery_next_page
                        for zip_code in zip_codes
                    },
                    zip_count=len(zip_codes),
                )
                stopped = await self._stop_result(job_id)
                if stopped is not None:
                    return stopped
                try:
                    trace.stage = "discovery"
                    discovery_started = time.perf_counter()
                    outcomes = await self._discover(job_id, zip_codes)
                    trace.discovery_committed = bool(outcomes)
                    self._log_stage_timing("discovery", discovery_started, job_id)
                    await self._emit_progress(job_id)
                except PermanentDiscoveryProviderError:
                    target = (
                        JobStatus.PARTIALLY_COMPLETED if job.delivered_count else JobStatus.FAILED
                    )
                    return await self._finalize(job, target)
                if outcomes:
                    if self._candidate_scheduler_enabled:
                        trace.stage = "filtering"
                        started = time.perf_counter()
                        await self._filtering.filter_next_batch(
                            job_id,
                            limit=self._batch_size,
                        )
                        self._log_stage_timing("filtering", started, job_id)
                        if self._candidate_wake is not None:
                            self._candidate_wake()
                    else:
                        trace.target_snapshot = replace(
                            evaluation.snapshot,
                            discovered_candidates=sum(
                                outcome.new_candidates for outcome in outcomes
                            ),
                            crawl_candidates=0,
                            verification_candidates=0,
                            verified_candidates=0,
                        )
                        stopped = await self._advance_pipeline(job_id, trace, job_started_at)
                        if stopped is not None:
                            return stopped

        trace.stage = "snapshot"
        job, pipeline_count, delivery_open_count, activity = await self._snapshot(job_id)
        evaluation = await self._evaluate_target(job_id)
        trace.target_snapshot = evaluation.snapshot
        if JobStatus(job.status) is JobStatus.CANCELLED:
            trace.stage = "cancellation_cleanup"
            await self._stop_cancelled_delivery(job_id)
            await self._emit_progress(job_id)
            return JobPassResult(job_id, JobPassDisposition.CANCELLED, True)
        target_result = await self._terminal_result(evaluation)
        if target_result is not None:
            return target_result
        stopped = await self._stop_result(job_id)
        if stopped is not None:
            return stopped
        disposition = (
            JobPassDisposition.WAITING_DELIVERY
            if evaluation.decision
            in {TargetDecision.CONTINUE_DELIVERIES, TargetDecision.WAIT_FOR_INFLIGHT}
            else JobPassDisposition.PROGRESSED
        )
        return JobPassResult(job_id, disposition, False, evaluation.decision)

    async def _evaluate_target(self, job_id: UUID) -> TargetEvaluation:
        evaluation = self._snapshot_evaluations.pop(job_id, None)
        if evaluation is None:
            evaluation = await self._target_controller.evaluate(job_id)
        self._target_controller.log(evaluation)
        return evaluation

    async def _terminal_result(self, evaluation: TargetEvaluation) -> JobPassResult | None:
        decision = evaluation.decision
        if decision is TargetDecision.TARGET_REACHED:
            return await self._finalize_decision(evaluation, JobStatus.COMPLETED)
        if decision is TargetDecision.EXHAUSTED_PARTIAL:
            target = (
                JobStatus.PARTIALLY_COMPLETED
                if evaluation.snapshot.delivered_count
                else JobStatus.FAILED
            )
            return await self._finalize_decision(evaluation, target)
        if decision is TargetDecision.CANCELLED:
            return JobPassResult(
                evaluation.snapshot.job_id,
                JobPassDisposition.CANCELLED,
                True,
                decision,
            )
        if decision is TargetDecision.FAILED:
            return JobPassResult(
                evaluation.snapshot.job_id,
                JobPassDisposition.FAILED,
                True,
                decision,
            )
        return None

    async def _load_job(self, job_id: UUID) -> Job:
        """Load job state; lease ownership is maintained by the invoking worker."""
        async with self._session_factory.begin() as session:
            repository = JobRepository(session)
            return await repository.require(job_id)

    async def _ids(self, job_id: UUID, states: set[CandidateStatus]) -> list[UUID]:
        async with self._session_factory() as session:
            return await CandidateRepository(session).list_ids_for_states(
                job_id,
                states,
                limit=self._batch_size,
            )

    async def _still_running(self, job_id: UUID) -> bool:
        async with self._session_factory() as session:
            job = await JobRepository(session).require(job_id)
            return JobStatus(job.status) is JobStatus.RUNNING

    async def _stop_result(self, job_id: UUID) -> JobPassResult | None:
        """Re-read SQL truth before starting another meaningful unit of work."""
        async with self._session_factory() as session:
            status = JobStatus((await JobRepository(session).require(job_id)).status)
        if status is JobStatus.RUNNING:
            return None
        if status is JobStatus.CANCELLED:
            await self._stop_cancelled_delivery(job_id)
            await self._emit_progress(job_id)
        return JobPassResult(job_id, JobPassDisposition(status.value), True)

    async def _stop_cancelled_delivery(self, job_id: UUID) -> None:
        async with self._session_factory.begin() as session:
            await CandidateRepository(session).cancel_pending_deliveries(job_id)

    async def _advance_pipeline(
        self,
        job_id: UUID,
        trace: _JobPassTrace,
        job_started_at: datetime,
    ) -> JobPassResult | None:
        """Advance one bounded candidate wave without waiting for another job claim."""
        trace.pipeline_work_attempted = False
        snapshot = trace.target_snapshot
        if snapshot is not None and (
            snapshot.discovered_candidates
            + snapshot.crawl_candidates
            + snapshot.verification_candidates
            + snapshot.verified_candidates
            == 0
            and snapshot.processable_candidates > 0
        ):
            # Compatibility for externally constructed snapshots that predate the
            # stage-specific aggregate fields. Production SQL always populates them.
            snapshot = None
        filter_needed = snapshot is None or snapshot.discovered_candidates > 0
        eligible_count = 0
        if filter_needed:
            trace.pipeline_work_attempted = True
            stopped = await self._stop_result(job_id)
            if stopped is not None:
                return stopped
            trace.stage = "filtering"
            started = time.perf_counter()
            filtering = await self._filtering.filter_next_batch(
                job_id,
                limit=self._batch_size,
            )
            eligible_count = filtering.eligible_count
            self._log_stage_timing("filtering", started, job_id)
        else:
            self._log_noop_stage("filtering", job_id)

        crawl_needed = snapshot is None or snapshot.crawl_candidates > 0 or eligible_count > 0
        if crawl_needed:
            trace.pipeline_work_attempted = True
            stopped = await self._stop_result(job_id)
            if stopped is not None:
                return stopped
            trace.stage = "crawling"
            started = time.perf_counter()
            crawl_results = await self._crawl_batch(job_id)
            self._log_stage_timing("crawl_pipeline", started, job_id)
        else:
            crawl_results = []
            self._log_noop_stage("crawl_pipeline", job_id)
        self._observe_first_verified(crawl_results, trace, job_started_at)

        verification_needed = snapshot is None or snapshot.verification_candidates > 0
        if verification_needed:
            trace.pipeline_work_attempted = True
            stopped = await self._stop_result(job_id)
            if stopped is not None:
                return stopped
            trace.stage = "verification"
            started = time.perf_counter()
            verification_results = await self._verify_batch(job_id)
            self._log_stage_timing("verification_recovery", started, job_id)
        else:
            verification_results = []
            self._log_noop_stage("verification_recovery", job_id)
        self._observe_first_verified(verification_results, trace, job_started_at)
        if crawl_needed or verification_needed:
            await self._emit_progress(job_id)

        trace.stage = "reservation"
        reservation_needed = snapshot is None or snapshot.verified_candidates > 0
        if reservation_needed:
            trace.pipeline_work_attempted = True
            stopped = await self._stop_result(job_id)
            if stopped is not None:
                return stopped
            await self._reserve_batch(job_id)
            await self._emit_progress(job_id)
        else:
            self._log_noop_stage("reservation", job_id)

        # Every successful reservation above already invokes the durable
        # candidate-specific delivery path. A second job-wide delivery sweep here
        # only rediscovers the same idempotency key and adds remote SQL round trips.
        return None

    async def _crawl_batch(self, job_id: UUID) -> list[_CandidatePipelineResult]:
        ids = await self._ids(job_id, {CandidateStatus.FILTERED, CandidateStatus.CRAWLING})
        return await self._run_candidate_tasks(
            job_id,
            ids,
            self._crawl_verify_reserve,
            "crawl",
        )

    async def _crawl_verify_reserve(
        self,
        job_id: UUID,
        candidate_id: UUID,
        stop: asyncio.Event,
    ) -> _CandidatePipelineResult:
        direct = await self._crawling.crawl_candidate(
            candidate_id,
            recover_crawling=True,
            continue_work=lambda: self._work_allowed(job_id, stop),
        )
        if direct.requires_browser_fallback:
            await self._crawling.fail_browser_unavailable(candidate_id)
            has_email = False
        else:
            has_email = direct.disposition is CrawlDisposition.EMAIL_FOUND
        if not has_email:
            return _CandidatePipelineResult(candidate_id)
        return await self._verify_and_reserve(job_id, candidate_id, stop)

    async def _verify_batch(self, job_id: UUID) -> list[_CandidatePipelineResult]:
        ids = await self._ids(job_id, {CandidateStatus.EMAIL_FOUND, CandidateStatus.VERIFYING})
        return await self._run_candidate_tasks(
            job_id,
            ids,
            self._verify_and_reserve,
            "verification",
        )

    async def _verify_and_reserve(
        self,
        job_id: UUID,
        candidate_id: UUID,
        stop: asyncio.Event,
    ) -> _CandidatePipelineResult:
        verification = await self._verification.verify_candidate(
            candidate_id,
            recover_verifying=True,
        )
        if not verification.verified:
            return _CandidatePipelineResult(candidate_id)
        verified_at = time.perf_counter()
        if stop.is_set():
            return _CandidatePipelineResult(
                candidate_id,
                verified=True,
                verified_at=verified_at,
            )
        reserve_started = time.perf_counter()
        async with self._session_factory.begin() as session:
            reservation = await CandidateRepository(session).reserve(candidate_id)
        reserved_at = time.perf_counter()
        reserved = reservation is ReservationResult.RESERVED
        logger.info(
            "RESERVATION_TIMING",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            zip_code=None,
            duration_ms=(reserved_at - reserve_started) * 1_000,
            page=None,
            outcome=reservation.value,
        )
        if reserved:
            VERIFIED_TO_RESERVATION_MS.observe((reserved_at - verified_at) * 1_000)
            logger.info(
                "candidate_reserved",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
            )
            logger.info(
                "TARGET_SLOT_RESERVED",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                zip_code=None,
                duration_ms=(reserved_at - reserve_started) * 1_000,
            )
            await self._deliver_reserved_immediately(job_id, candidate_id, reserved_at)
            if not await self._work_allowed(job_id):
                stop.set()
        return _CandidatePipelineResult(
            candidate_id,
            verified=True,
            reserved=reserved,
            verified_at=verified_at,
            reservation_started_at=reserved_at if reserved else None,
        )

    async def _reserve_batch(self, job_id: UUID) -> list[float]:
        ids = await self._ids(job_id, {CandidateStatus.VERIFIED})
        starts: list[float] = []
        for candidate_id in ids:
            if not await self._work_allowed(job_id):
                break
            reserve_started = time.perf_counter()
            async with self._session_factory.begin() as session:
                reservation = await CandidateRepository(session).reserve(candidate_id)
            logger.info(
                "RESERVATION_TIMING",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                zip_code=None,
                duration_ms=(time.perf_counter() - reserve_started) * 1_000,
                page=None,
                outcome=reservation.value,
            )
            if reservation is ReservationResult.RESERVED:
                reserved_at = time.perf_counter()
                starts.append(reserved_at)
                await self._deliver_reserved_immediately(job_id, candidate_id, reserved_at)
        return starts

    async def _deliver_reserved_immediately(
        self,
        job_id: UUID,
        candidate_id: UUID,
        reserved_at: float,
    ) -> None:
        """Use the durable Phase 10 path in the winning candidate's active wave."""
        delivery = self._candidate_delivery_progress or self._delivery_progress
        if delivery is None:
            logger.warning(
                "candidate_delivery_deferred",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                reason="delivery_worker_unavailable",
            )
            return
        # The by-id durable delivery claim below is itself conditional on the job
        # still running. A separate read here widened the race and added a SQL trip.
        await delivery(candidate_id if self._candidate_delivery_progress else job_id)
        RESERVATION_TO_DELIVERY_MS.observe((time.perf_counter() - reserved_at) * 1_000)
        await self._emit_progress(job_id)

    async def _run_candidate_tasks(
        self,
        job_id: UUID,
        candidate_ids: list[UUID],
        operation: Callable[
            [UUID, UUID, asyncio.Event],
            Awaitable[_CandidatePipelineResult],
        ],
        stage: str,
    ) -> list[_CandidatePipelineResult]:
        """Run a bounded frontier and stop scheduling after target or cancellation."""
        remaining = iter(candidate_ids)
        active: dict[asyncio.Task[_CandidatePipelineResult], UUID] = {}
        completed: list[_CandidatePipelineResult] = []
        stop = asyncio.Event()

        async def fill() -> None:
            if stop.is_set() or not await self._work_allowed(job_id, stop):
                return
            while len(active) < self._candidate_concurrency and not stop.is_set():
                try:
                    candidate_id = next(remaining)
                except StopIteration:
                    return
                task = asyncio.create_task(
                    operation(job_id, candidate_id, stop),
                    name=f"candidate-{stage}:{candidate_id}",
                )
                active[task] = candidate_id

        await fill()
        errors: list[tuple[UUID, BaseException]] = []
        while active:
            done, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                candidate_id = active.pop(task)
                try:
                    result = task.result()
                except BaseException as exc:
                    errors.append((candidate_id, exc))
                else:
                    completed.append(result)
            if not stop.is_set():
                await fill()
        self._log_candidate_errors(
            job_id,
            [candidate_id for candidate_id, _ in errors],
            [error for _, error in errors],
            stage,
        )
        return completed

    async def _work_allowed(
        self,
        job_id: UUID,
        stop: asyncio.Event | None = None,
    ) -> bool:
        if stop is not None and stop.is_set():
            return False
        async with self._session_factory() as session:
            job = await JobRepository(session).require(job_id)
            return (
                JobStatus(job.status) is JobStatus.RUNNING
                and job.reserved_count < job.requested_total
            )

    @staticmethod
    def _observe_first_verified(
        results: list[_CandidatePipelineResult],
        trace: _JobPassTrace,
        job_started_at: datetime,
    ) -> None:
        verified_times = [
            result.verified_at
            for result in results
            if result.verified and result.verified_at is not None
        ]
        if trace.first_verified_observed or not verified_times:
            return
        trace.first_verified_observed = True
        verified_at = min(verified_times)
        observation_delay = (time.perf_counter() - verified_at) * 1_000
        TIME_TO_FIRST_VERIFIED_MS.observe(max(0.0, _elapsed_ms(job_started_at) - observation_delay))

    @staticmethod
    def _log_stage_timing(stage: str, started: float, job_id: UUID) -> None:
        duration_ms = (time.perf_counter() - started) * 1_000
        logger.info(
            "job_pipeline_stage_timing",
            job_id=str(job_id),
            stage=stage,
            duration_ms=duration_ms,
        )

    @staticmethod
    def _log_noop_stage(stage: str, job_id: UUID) -> None:
        started = time.perf_counter()
        logger.info(
            "NOOP_STAGE_TIMING",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=None,
            duration_ms=(time.perf_counter() - started) * 1_000,
            page=None,
            outcome="no_work",
            stage=stage,
            sql_execute_count=0,
        )

    async def _snapshot(self, job_id: UUID) -> tuple[Job, int, int, _TargetActivity]:
        job, evaluation = await self._target_controller.evaluate_with_job(job_id)
        snapshot = evaluation.snapshot
        self._snapshot_evaluations[job_id] = evaluation
        pipeline = (
            snapshot.discovered_candidates
            + snapshot.crawl_candidates
            + snapshot.verification_candidates
            + snapshot.verified_candidates
        )
        delivery = (
            snapshot.active_reservations
            + snapshot.pending_deliveries
            + snapshot.retryable_deliveries
        )
        activity = _TargetActivity(
            processable_candidates=snapshot.processable_candidates,
            active_candidates=snapshot.active_candidates,
            pending_deliveries=snapshot.pending_deliveries + snapshot.active_reservations,
            retryable_deliveries=snapshot.retryable_deliveries,
        )
        return job, pipeline, delivery, activity

    @staticmethod
    def _log_pass_completed(job_id: UUID, started: float, outcome: str) -> None:
        logger.info(
            "JOB_PASS_COMPLETED",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=None,
            duration_ms=(time.perf_counter() - started) * 1_000,
            page=None,
            outcome=outcome,
        )

    def _desired_backlog(self, job: Job, actionable_supply: int) -> int:
        """Bound discovery using remaining demand and observed candidate yield."""
        remaining = max(0, job.requested_total - job.reserved_count)
        if remaining == 0:
            return 0
        discovered = sum(item.discovered_count for item in job.zip_state.root.values())
        processed = max(0, discovered - actionable_supply)
        if processed == 0:
            return min(self._backlog, max(2, remaining * 2))
        observed_yield = max(0.05, min(1.0, job.verified_count / processed))
        return min(self._backlog, max(remaining, math.ceil(remaining / observed_yield)))

    @staticmethod
    def _discovery_page_limit(job: Job, actionable_supply: int, desired_backlog: int) -> int:
        available_slots = max(1, desired_backlog - actionable_supply)
        pages_requested = sum(item.serper_pages_requested for item in job.zip_state.root.values())
        discovered = sum(item.discovered_count for item in job.zip_state.root.values())
        candidates_per_page = discovered / pages_requested if pages_requested else 2.0
        return max(1, math.ceil(available_slots / max(1.0, candidates_per_page)))

    @staticmethod
    def _fair_zip_wave(job: Job, limit: int) -> list[str]:
        """Choose least-served active ZIPs with stable requested-order tie breaking."""
        requested_order = {
            zip_code: index for index, zip_code in enumerate(job.requested_zip_codes)
        }
        eligible = (
            zip_code
            for zip_code in job.requested_zip_codes
            if not job.zip_state.root[zip_code].discovery_exhausted
        )
        return sorted(
            eligible,
            key=lambda zip_code: (
                job.zip_state.root[zip_code].serper_pages_requested,
                requested_order[zip_code],
            ),
        )[:limit]

    async def _finalize(self, job: Job, target: JobStatus) -> JobPassResult:
        summary = None
        if target is not JobStatus.COMPLETED:
            summary = "discovery exhausted before the requested delivery target was reached"
        async with self._session_factory.begin() as session:
            current = await JobRepository(session).require(job.id)
            if JobStatus(current.status) is JobStatus.CANCELLED:
                return JobPassResult(job.id, JobPassDisposition.CANCELLED, True)
            if current.delivered_count >= current.requested_total:
                target = JobStatus.COMPLETED
                summary = None
            try:
                await JobRepository(session).update_state(
                    job.id,
                    target,
                    failure_summary=summary,
                )
            except ConcurrentStateChangeError:
                session.expire(current)
                latest = await JobRepository(session).require(job.id)
                if JobStatus(latest.status) is JobStatus.CANCELLED:
                    return JobPassResult(job.id, JobPassDisposition.CANCELLED, True)
                raise
        await self._emit_progress(job.id)
        return JobPassResult(job.id, JobPassDisposition(target.value), True)

    async def _finalize_decision(
        self, evaluation: TargetEvaluation, target: JobStatus
    ) -> JobPassResult:
        """Recheck SQL truth immediately before a normal terminal transition."""
        latest = await self._evaluate_target(evaluation.snapshot.job_id)
        if latest.decision not in {
            TargetDecision.TARGET_REACHED,
            TargetDecision.EXHAUSTED_PARTIAL,
        }:
            disposition = (
                JobPassDisposition.WAITING_DELIVERY
                if latest.decision
                in {TargetDecision.CONTINUE_DELIVERIES, TargetDecision.WAIT_FOR_INFLIGHT}
                else JobPassDisposition.PROGRESSED
            )
            return JobPassResult(latest.snapshot.job_id, disposition, False, latest.decision)
        if latest.decision is TargetDecision.TARGET_REACHED:
            target = JobStatus.COMPLETED
        result = await self._finalize_for_target(latest.snapshot.job_id, target)
        logger.info(
            "TARGET_CONTROLLER_TERMINAL",
            job_id=str(latest.snapshot.job_id),
            terminal_reason=latest.decision.value,
            target=latest.snapshot.requested_total,
            delivered=latest.snapshot.delivered_count,
            shortfall=max(0, latest.snapshot.requested_total - latest.snapshot.delivered_count),
        )
        return JobPassResult(result.job_id, result.disposition, result.terminal, latest.decision)

    async def _finalize_for_target(self, job_id: UUID, target: JobStatus) -> JobPassResult:
        async with self._session_factory() as session:
            job = await JobRepository(session).require(job_id)
        return await self._finalize(job, target)

    async def _emit_progress(self, job_id: UUID) -> None:
        if self._progress_emission is None:
            return
        started = time.perf_counter()
        try:
            emitted = await self._progress_emission(job_id)
        except Exception as exc:
            try:
                logger.warning(
                    "job_progress_callback_failed",
                    job_id=str(job_id),
                    error_type=type(exc).__name__,
                )
            except Exception:
                return
            logger.info(
                "PROGRESS_EMISSION_TIMING",
                job_id=str(job_id),
                candidate_id=None,
                zip_code=None,
                duration_ms=(time.perf_counter() - started) * 1_000,
                page=None,
                outcome=f"failed:{type(exc).__name__}",
            )
            return
        logger.info(
            "PROGRESS_EMISSION_TIMING",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=None,
            duration_ms=(time.perf_counter() - started) * 1_000,
            page=None,
            outcome="posted" if emitted else "unchanged_or_unavailable",
        )

    @staticmethod
    def _log_candidate_errors(
        job_id: UUID,
        candidate_ids: list[UUID],
        results: list[object],
        stage: str,
    ) -> None:
        invariant_failure: Exception | None = None
        for candidate_id, result in zip(candidate_ids, results, strict=True):
            if isinstance(result, BaseException):
                logger.error(
                    "job_candidate_stage_failed",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    stage=stage,
                    error_type=type(result).__name__,
                )
                if isinstance(
                    result,
                    (InvalidRequestError, AssertionError, ValueError, ConcurrentStateChangeError),
                ):
                    invariant_failure = result
        if invariant_failure is not None:
            raise invariant_failure


def _elapsed_ms(value: datetime) -> float:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return max(0.0, (datetime.now(UTC) - normalized).total_seconds() * 1_000)
