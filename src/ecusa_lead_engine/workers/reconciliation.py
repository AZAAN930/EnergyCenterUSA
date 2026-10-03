"""Low-frequency SQL-to-Celery recovery for the post-commit publish gap."""

import asyncio
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.dispatch.publisher import JobPublisher
from ecusa_lead_engine.repositories.jobs import JobRepository

logger = structlog.get_logger(__name__)


class JobReconciliationWorker:
    """Republish bounded stranded jobs; never run coordinator work itself."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        publisher: JobPublisher,
        *,
        interval_seconds: float,
        stale_after_seconds: float,
        batch_size: int = 100,
    ) -> None:
        if interval_seconds < 60 or stale_after_seconds <= 0 or batch_size < 1:
            raise ValueError("reconciliation bounds are invalid")
        self._session_factory = session_factory
        self._publisher = publisher
        self._interval = interval_seconds
        self._stale_after = stale_after_seconds
        self._batch_size = batch_size
        self._startup_recovery_complete = False

    async def run_once(self) -> int:
        now = datetime.now(UTC)
        if not self._startup_recovery_complete:
            async with self._session_factory.begin() as session:
                recovered = await JobRepository(session).recover_interrupted_verified_jobs()
            self._startup_recovery_complete = True
            for job_id in recovered:
                logger.info(
                    "verified_candidate_recovered",
                    job_id=str(job_id),
                    recovery_state="verified_unreserved",
                )
        async with self._session_factory() as session:
            jobs = await JobRepository(session).list_reconcilable(
                pending_before=now - timedelta(seconds=self._interval),
                stale_before=now - timedelta(seconds=self._stale_after),
                limit=self._batch_size,
            )
        published = 0
        for job in jobs:
            if await self._publisher.publish(
                job.id,
                company_id=job.company_id,
                owner_user_id=job.owner_user_id,
                correlation_id=job.correlation_id,
            ):
                published += 1
        return published

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await self.run_once()
            except Exception as exc:
                logger.error("job_reconciliation_failed", error_type=type(exc).__name__)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._interval)
            except TimeoutError:
                continue
