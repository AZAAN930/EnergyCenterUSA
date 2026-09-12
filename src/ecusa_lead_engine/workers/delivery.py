"""Bounded polling worker using candidates as the durable delivery queue."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import DELIVERY_STALE_RECOVERIES
from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.services.delivery import CandidateDeliveryService

logger = structlog.get_logger(__name__)


class DeliveryWorker:
    """Claim bounded durable work, commit, then deliver concurrently."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        service: CandidateDeliveryService,
        *,
        concurrency: int,
        batch_size: int,
        poll_interval_seconds: float,
        stale_after_seconds: float,
        max_attempts: int,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._service = service
        self._semaphore = asyncio.Semaphore(concurrency)
        self._batch_size = batch_size
        self._poll_interval = poll_interval_seconds
        self._stale_after = stale_after_seconds
        self._max_attempts = max_attempts
        self._now = now or (lambda: datetime.now(UTC))

    async def run_once(self) -> int:
        return await self._run_once()

    async def run_job_once(self, job_id: UUID) -> int:
        """Run the existing delivery path for one explicitly owned job only."""
        return await self._run_once(job_id)

    async def run_candidate_once(self, candidate_id: UUID) -> int:
        """Attempt the newly reserved candidate itself without bypassing durable claiming."""
        async with self._session_factory.begin() as session:
            candidate = await CandidateRepository(session).claim_delivery_by_id(
                candidate_id,
                self._now(),
            )
        if candidate is None:
            return 0
        await self._deliver(candidate)
        return 1

    async def _run_once(self, job_id: UUID | None = None) -> int:
        now = self._now()
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            await repository.prepare_reserved_for_delivery(job_id)
            recovered = await repository.recover_stale_deliveries(
                stale_before=now - timedelta(seconds=self._stale_after),
                now=now,
                max_attempts=self._max_attempts,
                job_id=job_id,
            )
        if recovered:
            DELIVERY_STALE_RECOVERIES.inc(recovered)

        claimed: list[Candidate] = []
        for _ in range(self._batch_size):
            async with self._session_factory.begin() as session:
                repository = CandidateRepository(session)
                candidate = (
                    await repository.claim_next_delivery(now)
                    if job_id is None
                    else await repository.claim_next_delivery_for_job(job_id, now)
                )
            if candidate is None:
                break
            claimed.append(candidate)
        if claimed:
            results = await asyncio.gather(
                *(self._deliver(candidate) for candidate in claimed),
                return_exceptions=True,
            )
            for candidate, result in zip(claimed, results, strict=True):
                if isinstance(result, BaseException):
                    logger.error(
                        "prospect_delivery_worker_error",
                        job_id=str(candidate.job_id),
                        candidate_id=str(candidate.id),
                        error_type=type(result).__name__,
                    )
        return len(claimed)

    async def _deliver(self, candidate: Candidate) -> None:
        async with self._semaphore:
            logger.info(
                "delivery_started",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
            )
            await self._service.deliver_claimed(candidate)

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                processed = await self.run_once()
            except Exception as exc:
                processed = 0
                logger.error("delivery_poll_failed", error_type=type(exc).__name__)
            if processed:
                continue
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval)
            except TimeoutError:
                continue
