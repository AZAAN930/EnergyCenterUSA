"""Small async polling worker backed entirely by SQL Server schedule state."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.dispatch.publisher import JobPublisher
from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.repositories.schedules import ScheduleRepository
from ecusa_lead_engine.services.jobs import JobCreationService, dispatch_committed_job
from ecusa_lead_engine.services.scheduler import process_one_due_schedule


class SchedulerWorker:
    """Poll due schedules sequentially with a bounded per-poll batch."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        poll_interval_seconds: float,
        max_occurrences_per_poll: int,
        now: Callable[[], datetime] | None = None,
        job_publisher: JobPublisher | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._poll_interval = poll_interval_seconds
        self._max_occurrences = max_occurrences_per_poll
        self._now = now or (lambda: datetime.now(UTC))
        self._job_publisher = job_publisher

    async def run_once(self) -> int:
        processed = 0
        now_utc = self._now()
        for _ in range(self._max_occurrences):
            created_job: JobResponse | None = None

            def record_created(job: JobResponse) -> None:
                nonlocal created_job
                created_job = job

            async with self._session_factory.begin() as session:
                repository = ScheduleRepository(session)
                created = await process_one_due_schedule(
                    repository,
                    JobCreationService(JobRepository(session)),
                    now_utc,
                    created_job=record_created,
                )
            if not created:
                break
            assert created_job is not None
            await dispatch_committed_job(created_job, self._job_publisher)
            processed += 1
        return processed

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval)
            except TimeoutError:
                continue
