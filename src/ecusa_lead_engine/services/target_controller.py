"""Authoritative SQL-backed decisions for reaching a job's delivered target."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

import structlog
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.repositories.candidates import (
    CandidateRepository,
    TargetStateCounts,
)
from ecusa_lead_engine.repositories.jobs import JobRepository

logger = structlog.get_logger(__name__)

_SQL_SERVER_DEADLOCK_ERROR = 1205
_SNAPSHOT_DEADLOCK_RETRY_ATTEMPTS = 3
_SNAPSHOT_DEADLOCK_RETRY_DELAY_SECONDS = 0.05


class TargetDecision(StrEnum):
    TARGET_REACHED = "target_reached"
    CONTINUE_CANDIDATES = "continue_candidates"
    WAIT_FOR_INFLIGHT = "wait_for_inflight"
    CONTINUE_DELIVERIES = "continue_deliveries"
    CONTINUE_DISCOVERY = "continue_discovery"
    EXHAUSTED_PARTIAL = "exhausted_partial"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class TargetSnapshot:
    job_id: UUID
    job_status: JobStatus
    requested_total: int
    delivered_count: int
    reserved_count: int
    processable_candidates: int
    active_candidates: int
    active_reservations: int
    pending_deliveries: int
    retryable_deliveries: int
    discovery_remaining: bool
    zip_next_pages: tuple[tuple[str, int], ...]
    exhausted_zips: tuple[str, ...]
    discovered_candidates: int = 0
    crawl_candidates: int = 0
    verification_candidates: int = 0
    verified_candidates: int = 0

    @property
    def remaining(self) -> int:
        return max(0, self.requested_total - self.delivered_count)

    @property
    def effective_remaining_capacity(self) -> int:
        return max(0, self.requested_total - self.reserved_count)


@dataclass(frozen=True, slots=True)
class TargetEvaluation:
    snapshot: TargetSnapshot
    decision: TargetDecision
    reason: str

    @property
    def terminal(self) -> bool:
        return self.decision in {
            TargetDecision.TARGET_REACHED,
            TargetDecision.EXHAUSTED_PARTIAL,
            TargetDecision.CANCELLED,
            TargetDecision.FAILED,
        }


class TargetController:
    """Build one short-lived SQL snapshot and make the only normal terminal decision."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._session_factory = session_factory
        self._sleep = sleep

    async def evaluate(self, job_id: UUID) -> TargetEvaluation:
        _, evaluation = await self.evaluate_with_job(job_id)
        return evaluation

    async def evaluate_with_job(self, job_id: UUID) -> tuple[Job, TargetEvaluation]:
        """Return job and target truth, skipping candidate aggregation when terminal."""
        started = time.perf_counter()
        sql_execute_count = 0
        try:
            for attempt in range(1, _SNAPSHOT_DEADLOCK_RETRY_ATTEMPTS + 1):
                # Candidate state updates lock candidate rows before updating the owning job row.
                # Keep this read of the job in its own completed transaction so it cannot overlap
                # the aggregate candidate scan and invert that lock order.
                async with self._session_factory.begin() as session:
                    sql_execute_count += 1
                    job = await JobRepository(session).require(job_id)
                remaining_zips = tuple(
                    (zip_code, job.zip_state.root[zip_code].discovery_next_page)
                    for zip_code in job.requested_zip_codes
                    if not job.zip_state.root[zip_code].discovery_exhausted
                )
                exhausted_zips = tuple(
                    zip_code
                    for zip_code in job.requested_zip_codes
                    if job.zip_state.root[zip_code].discovery_exhausted
                )
                terminal_from_job = (
                    JobStatus(job.status)
                    in {
                        JobStatus.COMPLETED,
                        JobStatus.PARTIALLY_COMPLETED,
                        JobStatus.CANCELLED,
                        JobStatus.FAILED,
                    }
                    or job.delivered_count >= job.requested_total
                )
                if terminal_from_job:
                    counts = TargetStateCounts(0, 0, 0, 0, 0)
                    break
                try:
                    # This aggregate is advisory. Atomic candidate claims, reservation, and final
                    # job-state transitions remain the correctness boundaries.
                    async with self._session_factory.begin() as session:
                        sql_execute_count += 1
                        counts = await CandidateRepository(session).target_state_counts(
                            job_id, now=datetime.now(UTC)
                        )
                    break
                except DBAPIError as exc:
                    if (
                        not _is_sql_server_deadlock(exc)
                        or attempt == _SNAPSHOT_DEADLOCK_RETRY_ATTEMPTS
                    ):
                        raise
                    logger.warning(
                        "TARGET_SNAPSHOT_DEADLOCK_RETRY",
                        job_id=str(job_id),
                        attempt=attempt,
                        max_attempts=_SNAPSHOT_DEADLOCK_RETRY_ATTEMPTS,
                    )
                    await self._sleep(_SNAPSHOT_DEADLOCK_RETRY_DELAY_SECONDS * attempt)
            else:  # pragma: no cover - the bounded loop always breaks or raises.
                raise RuntimeError("target snapshot retry loop exited without a result")
            snapshot = TargetSnapshot(
                job_id=job.id,
                job_status=JobStatus(job.status),
                requested_total=job.requested_total,
                delivered_count=job.delivered_count,
                reserved_count=job.reserved_count,
                processable_candidates=counts.processable_candidates,
                active_candidates=counts.active_candidates,
                active_reservations=counts.active_reservations,
                pending_deliveries=counts.pending_deliveries,
                retryable_deliveries=counts.retryable_deliveries,
                discovery_remaining=bool(remaining_zips),
                zip_next_pages=remaining_zips,
                exhausted_zips=exhausted_zips,
                discovered_candidates=counts.discovered_candidates,
                crawl_candidates=counts.crawl_candidates,
                verification_candidates=counts.verification_candidates,
                verified_candidates=counts.verified_candidates,
            )
        except Exception as exc:
            logger.info(
                "TARGET_SNAPSHOT_TIMING",
                job_id=str(job_id),
                candidate_id=None,
                zip_code=None,
                duration_ms=(time.perf_counter() - started) * 1_000,
                page=None,
                outcome=f"failed:{type(exc).__name__}",
                sql_execute_count=sql_execute_count,
            )
            raise
        evaluation = self.evaluate_snapshot(snapshot)
        logger.info(
            "TARGET_SNAPSHOT_TIMING",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=None,
            duration_ms=(time.perf_counter() - started) * 1_000,
            page=None,
            outcome=evaluation.decision.value,
            sql_execute_count=sql_execute_count,
        )
        return job, evaluation

    @staticmethod
    def evaluate_snapshot(snapshot: TargetSnapshot) -> TargetEvaluation:
        status = snapshot.job_status
        if status is JobStatus.CANCELLED:
            return TargetEvaluation(snapshot, TargetDecision.CANCELLED, "job_cancelled")
        if status is JobStatus.FAILED:
            return TargetEvaluation(snapshot, TargetDecision.FAILED, "job_fatally_failed")
        if status in {JobStatus.COMPLETED, JobStatus.PARTIALLY_COMPLETED}:
            decision = (
                TargetDecision.TARGET_REACHED
                if status is JobStatus.COMPLETED
                else TargetDecision.EXHAUSTED_PARTIAL
            )
            return TargetEvaluation(snapshot, decision, "job_already_terminal")
        if snapshot.delivered_count >= snapshot.requested_total:
            return TargetEvaluation(snapshot, TargetDecision.TARGET_REACHED, "delivered_target")
        if snapshot.pending_deliveries or snapshot.retryable_deliveries:
            return TargetEvaluation(
                snapshot, TargetDecision.CONTINUE_DELIVERIES, "delivery_work_remaining"
            )
        if snapshot.active_reservations or snapshot.active_candidates:
            return TargetEvaluation(
                snapshot, TargetDecision.WAIT_FOR_INFLIGHT, "inflight_work_remaining"
            )
        if snapshot.processable_candidates:
            return TargetEvaluation(
                snapshot, TargetDecision.CONTINUE_CANDIDATES, "candidate_work_remaining"
            )
        if snapshot.discovery_remaining:
            return TargetEvaluation(
                snapshot, TargetDecision.CONTINUE_DISCOVERY, "discovery_path_remaining"
            )
        return TargetEvaluation(
            snapshot, TargetDecision.EXHAUSTED_PARTIAL, "all_work_and_discovery_exhausted"
        )

    @staticmethod
    def log(evaluation: TargetEvaluation) -> None:
        snapshot = evaluation.snapshot
        logger.info(
            "TARGET_CONTROLLER_SNAPSHOT",
            job_id=str(snapshot.job_id),
            target=snapshot.requested_total,
            delivered=snapshot.delivered_count,
            reserved=snapshot.reserved_count,
            remaining=snapshot.remaining,
            effective_remaining_capacity=snapshot.effective_remaining_capacity,
            processable_candidates=snapshot.processable_candidates,
            active_candidates=snapshot.active_candidates,
            active_reservations=snapshot.active_reservations,
            pending_deliveries=snapshot.pending_deliveries,
            retryable_deliveries=snapshot.retryable_deliveries,
            discovered_candidates=snapshot.discovered_candidates,
            crawl_candidates=snapshot.crawl_candidates,
            verification_candidates=snapshot.verification_candidates,
            verified_candidates=snapshot.verified_candidates,
            discovery_remaining=snapshot.discovery_remaining,
            zip_next_pages=dict(snapshot.zip_next_pages),
            exhausted_zips=list(snapshot.exhausted_zips),
        )
        logger.info(
            "TARGET_CONTROLLER_DECISION",
            job_id=str(snapshot.job_id),
            decision=evaluation.decision.value,
            reason=evaluation.reason,
            target=snapshot.requested_total,
            delivered=snapshot.delivered_count,
            remaining=snapshot.remaining,
        )


def _is_sql_server_deadlock(error: DBAPIError) -> bool:
    """Recognize only SQL Server's deadlock-victim error without exposing SQL text."""
    original = getattr(error, "orig", None)
    values = getattr(original, "args", ())
    return any(str(_SQL_SERVER_DEADLOCK_ERROR) in str(value) for value in values)
