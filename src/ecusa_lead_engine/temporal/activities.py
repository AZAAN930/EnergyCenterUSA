"""Idempotent Temporal activities over existing SQL-authoritative services."""

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import structlog
from temporalio import activity
from temporalio.exceptions import ApplicationError

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.coordinator import JobCoordinator
from ecusa_lead_engine.services.target_controller import TargetDecision
from ecusa_lead_engine.workers.jobs import (
    WorkerFailureKind,
    _classify_failure,
    _failure_context,
)

logger = structlog.get_logger(__name__)

TEMPORAL_HEARTBEAT_INTERVAL_SECONDS = 10.0


class LeadJobActivities:
    """Run bounded coordinator passes; repeated execution is safe after crashes."""

    def __init__(
        self,
        session_factory,
        coordinator: JobCoordinator,
        *,
        stale_after_seconds: float,
        wait_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._coordinator = coordinator
        self._stale_after_seconds = stale_after_seconds
        self._wait_seconds = wait_seconds

    @activity.defn(name="run_lead_job_pass")
    async def run_lead_job_pass(self, envelope: str | dict[str, str]) -> dict[str, object]:
        job_id = envelope if isinstance(envelope, str) else envelope["job_id"]
        parsed = UUID(job_id)
        company_id = UUID(envelope["company_id"]) if isinstance(envelope, dict) else None
        owner_user_id = UUID(envelope["owner_user_id"]) if isinstance(envelope, dict) else None
        info = activity.info()
        logger.info(
            "TEMPORAL_ACTIVITY_STARTED",
            workflow_id=info.workflow_id,
            activity_id=info.activity_id,
            attempt=info.attempt,
            job_id=job_id,
        )
        stop = asyncio.Event()
        temporal_heartbeat = asyncio.create_task(
            self._temporal_heartbeat(parsed, stop),
            name=f"temporal-heartbeat:{job_id}",
        )
        lease_refresh: asyncio.Task[None] | None = None
        lease_owner = uuid4()
        try:
            async with self._session_factory.begin() as session:
                repository = JobRepository(session)
                job = (
                    await repository.require(parsed)
                    if company_id is None
                    else await repository.require(parsed, company_id)
                )
                status = JobStatus(job.status)
                if status in {JobStatus.PENDING, JobStatus.RUNNING}:
                    job = await repository.claim_by_id(
                        parsed,
                        lease_owner=lease_owner,
                        now=datetime.now(UTC),
                        lease_expires_at=datetime.now(UTC)
                        + timedelta(seconds=self._stale_after_seconds),
                        company_id=company_id,
                        owner_user_id=owner_user_id,
                    )
                    if job is None:
                        raise RuntimeError("Temporal could not acquire the SQL job lease")
                else:
                    return {
                        "terminal": True,
                        "disposition": status.value,
                        "target_decision": None,
                        "wait_seconds": 0.0,
                    }

            lease_refresh = asyncio.create_task(
                self._refresh_sql_lease(parsed, lease_owner, stop),
                name=f"sql-lease-refresh:{job_id}",
            )
            try:
                result = await self._coordinator.run_pass(parsed)
            except Exception as exc:
                failure = _failure_context(exc)
                if _classify_failure(failure.cause) is WorkerFailureKind.TRANSIENT:
                    raise
                await self._fail_running_job(parsed)
                raise ApplicationError(
                    "non-retryable lead pipeline failure",
                    type=type(failure.cause).__name__,
                    non_retryable=True,
                ) from exc
        finally:
            stop.set()
            with suppress(asyncio.CancelledError):
                background_tasks = [temporal_heartbeat]
                if lease_refresh is not None:
                    background_tasks.append(lease_refresh)
                await asyncio.gather(*background_tasks)
        waiting = result.target_decision in {
            TargetDecision.CONTINUE_DELIVERIES,
            TargetDecision.WAIT_FOR_INFLIGHT,
        }
        outcome: dict[str, object] = {
            "terminal": result.terminal,
            "disposition": result.disposition.value,
            "target_decision": (
                result.target_decision.value if result.target_decision is not None else None
            ),
            "wait_seconds": self._wait_seconds if waiting else 0.0,
        }
        logger.info(
            "TEMPORAL_ACTIVITY_COMPLETED",
            workflow_id=info.workflow_id,
            activity_id=info.activity_id,
            attempt=info.attempt,
            job_id=job_id,
            **outcome,
        )
        return outcome

    @activity.defn(name="cancel_lead_job")
    async def cancel_lead_job(self, envelope: str | dict[str, str]) -> None:
        job_id = envelope if isinstance(envelope, str) else envelope["job_id"]
        parsed = UUID(job_id)
        company_id = UUID(envelope["company_id"]) if isinstance(envelope, dict) else None
        async with self._session_factory.begin() as session:
            repository = JobRepository(session)
            job = await repository.require(parsed, company_id)
            if JobStatus(job.status) in {JobStatus.PENDING, JobStatus.RUNNING}:
                await repository.cancel(parsed, company_id)
        async with self._session_factory.begin() as session:
            await CandidateRepository(session).cancel_pending_deliveries(parsed)
        logger.info(
            "TEMPORAL_CANCELLATION_PERSISTED",
            workflow_id=activity.info().workflow_id,
            activity_id=activity.info().activity_id,
            job_id=job_id,
        )

    async def _fail_running_job(self, job_id: UUID) -> None:
        async with self._session_factory.begin() as session:
            repository = JobRepository(session)
            job = await repository.require(job_id)
            if JobStatus(job.status) is JobStatus.RUNNING:
                await repository.update_state(
                    job_id,
                    JobStatus.FAILED,
                    failure_summary="Internal processing error",
                )

    async def _temporal_heartbeat(self, job_id: UUID, stop: asyncio.Event) -> None:
        """Pulse Temporal independently of SQL latency, starting immediately."""
        while not stop.is_set():
            activity.heartbeat({"job_id": str(job_id)})
            with suppress(TimeoutError):
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=TEMPORAL_HEARTBEAT_INTERVAL_SECONDS,
                )

    async def _refresh_sql_lease(
        self, job_id: UUID, lease_owner: UUID, stop: asyncio.Event
    ) -> None:
        """Refresh the durable SQL claim without delaying Temporal heartbeats."""
        interval = min(self._stale_after_seconds / 3, 20.0)
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                continue
            except TimeoutError:
                pass
            async with self._session_factory.begin() as session:
                if not await JobRepository(session).touch_claim(
                    job_id,
                    lease_owner=lease_owner,
                    lease_expires_at=datetime.now(UTC)
                    + timedelta(seconds=self._stale_after_seconds),
                ):
                    return
