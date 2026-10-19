"""Durable attempt execution outside database transactions."""

import random
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import (
    DELIVERY_ATTEMPTS,
    DELIVERY_LATENCY,
    DELIVERY_RETRIES,
    DELIVERY_SUCCESSES,
    DELIVERY_TERMINAL_FAILURES,
    TIME_TO_FIRST_DELIVERED_MS,
)
from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.delivery.client import DotNetProspectClient
from ecusa_lead_engine.delivery.mapping import ProspectMappingError, ProspectPayloadMapper
from ecusa_lead_engine.models.delivery import DeliveryAttemptResult, DeliveryDisposition
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.errors import ConcurrentStateChangeError

logger = structlog.get_logger(__name__)


class CandidateDeliveryService:
    """Deliver one already-claimed candidate and persist exactly one outcome."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client: DotNetProspectClient,
        payload_mapper: ProspectPayloadMapper,
        *,
        max_attempts: int,
        backoff_base_seconds: float,
        backoff_max_seconds: float,
        jitter_ratio: float,
        now: Callable[[], datetime] | None = None,
        random_value: Callable[[], float] = random.random,
        progress_emission: Callable[[UUID], Awaitable[bool]] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._client = client
        self._payload_mapper = payload_mapper
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base_seconds
        self._backoff_max = backoff_max_seconds
        self._jitter_ratio = jitter_ratio
        self._now = now or (lambda: datetime.now(UTC))
        self._random = random_value
        self._progress_emission = progress_emission

    async def deliver_claimed(self, candidate: Candidate) -> DeliveryAttemptResult:
        """Perform HTTP without an open DB transaction, then conditionally finalize."""
        started = time.perf_counter()
        context_started = time.perf_counter()
        async with self._session_factory.begin() as session:
            context = await CandidateRepository(session).delivery_attempt_context(
                candidate.id
            )
            active, job_started_at = context[:2]
            business_types = context[2] if len(context) > 2 else []
        logger.info(
            "DELIVERY_DB_CONTEXT_TIMING",
            job_id=str(candidate.job_id),
            candidate_id=str(candidate.id),
            zip_code=str(getattr(candidate, "zip_code", "")),
            duration_ms=(time.perf_counter() - context_started) * 1_000,
            page=None,
            outcome="active" if active else "inactive",
            sql_execute_count=1,
        )
        if not active:
            logger.info(
                "prospect_delivery_skipped_inactive_job",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
            )
            inactive_result = DeliveryAttemptResult(
                disposition=DeliveryDisposition.TERMINAL_FAILURE,
                detail="job_not_running",
            )
            self._log_delivery_timing(candidate, started, inactive_result)
            return inactive_result

        key = candidate.delivery_idempotency_key
        if key is None:
            result = DeliveryAttemptResult(
                disposition=DeliveryDisposition.TERMINAL_FAILURE,
                detail="missing_delivery_idempotency_key",
            )
        else:
            try:
                payload = (
                    self._payload_mapper.build(candidate, business_types=business_types)
                    if business_types
                    else self._payload_mapper.build(candidate)
                )
            except ProspectMappingError as exc:
                result = DeliveryAttemptResult(
                    disposition=DeliveryDisposition.TERMINAL_FAILURE,
                    detail=f"payload_mapping_failed:{exc}",
                )
            except Exception as exc:
                result = DeliveryAttemptResult(
                    disposition=DeliveryDisposition.TERMINAL_FAILURE,
                    detail=f"payload_mapping_failed:{type(exc).__name__}",
                )
            else:
                DELIVERY_ATTEMPTS.inc()
                logger.info(
                    "PROSPECT_POST_STARTED",
                    job_id=str(candidate.job_id),
                    candidate_id=str(candidate.id),
                    zip_code=str(getattr(candidate, "zip_code", "")),
                    duration_ms=(time.perf_counter() - started) * 1_000,
                )
                with DELIVERY_LATENCY.time():
                    http_started = time.perf_counter()
                    result = await self._client.deliver(
                        payload,
                        key,
                        getattr(candidate, "company_id", None) or UUID(int=0),
                    )
                logger.info(
                    "DELIVERY_HTTP_TIMING",
                    job_id=str(candidate.job_id),
                    candidate_id=str(candidate.id),
                    zip_code=str(getattr(candidate, "zip_code", "")),
                    duration_ms=(time.perf_counter() - http_started) * 1_000,
                    page=None,
                    outcome=result.disposition.value,
                    http_status=result.http_status,
                )

        retry = (
            result.disposition is DeliveryDisposition.RETRY
            and candidate.delivery_attempts < self._max_attempts
        )
        error = self._failure_detail(result)
        persistence_started = time.perf_counter()
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            if result.disposition is DeliveryDisposition.DELIVERED:
                delivered_count = await repository.complete_delivery_success_with_count(
                    candidate.id
                )
                completed = delivered_count is not None
            elif result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE:
                delivered_count = None
                completed = await repository.compensate_delivery_duplicate(candidate.id)
            elif result.disposition is DeliveryDisposition.EMAIL_SUPPRESSED:
                delivered_count = None
                completed = await repository.compensate_delivery_suppression(candidate.id)
            else:
                delivered_count = None
                completed = await repository.complete_delivery_failure(
                    candidate.id,
                    retry=retry,
                    next_attempt_at=self._next_attempt(candidate.delivery_attempts, result)
                    if retry
                    else None,
                    error=error,
                )
        logger.info(
            "DELIVERY_DB_PERSIST_TIMING",
            job_id=str(candidate.job_id),
            candidate_id=str(candidate.id),
            zip_code=str(getattr(candidate, "zip_code", "")),
            duration_ms=(time.perf_counter() - persistence_started) * 1_000,
            page=None,
            outcome=result.disposition.value,
            sql_execute_count=(1 if result.disposition is DeliveryDisposition.DELIVERED else None),
        )
        if not completed:
            raise ConcurrentStateChangeError(
                f"candidate {candidate.id} changed during delivery completion"
            )

        if result.disposition is DeliveryDisposition.DELIVERED:
            DELIVERY_SUCCESSES.inc()
            if delivered_count == 1 and job_started_at is not None:
                TIME_TO_FIRST_DELIVERED_MS.observe(_elapsed_ms(job_started_at))
            await self._emit_progress(candidate.job_id)
            logger.info(
                "candidate_delivered",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
                http_status=result.http_status,
            )
            logger.info(
                "PROSPECT_POST_SUCCESS",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                zip_code=str(getattr(candidate, "zip_code", "")),
                attempt=candidate.delivery_attempts,
                http_status=result.http_status,
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            logger.info(
                "LEAD_DELIVERED_IMMEDIATE",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                zip_code=str(getattr(candidate, "zip_code", "")),
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
        elif result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE:
            logger.info(
                "candidate_delivery_duplicate_compensated",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
            )
            logger.info(
                "DUPLICATE_REJECTED",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                zip_code=str(getattr(candidate, "zip_code", "")),
                reason="prospect_api_duplicate",
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            await self._emit_progress(candidate.job_id)
        elif result.disposition is DeliveryDisposition.EMAIL_SUPPRESSED:
            logger.info(
                "candidate_delivery_suppression_compensated",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
            )
            logger.info(
                "DND_REJECTED",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                zip_code=str(getattr(candidate, "zip_code", "")),
                reason="email_suppressed",
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            await self._emit_progress(candidate.job_id)
        elif retry:
            DELIVERY_RETRIES.inc()
        else:
            DELIVERY_TERMINAL_FAILURES.inc()
        if result.disposition is not DeliveryDisposition.DELIVERED:
            logger.info(
                "PROSPECT_POST_FAILED",
                job_id=str(candidate.job_id),
                candidate_id=str(candidate.id),
                attempt=candidate.delivery_attempts,
                http_status=result.http_status,
                reason=result.disposition.value,
                retry_scheduled=retry,
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
        logger.info(
            "prospect_delivery_completed",
            job_id=str(candidate.job_id),
            candidate_id=str(candidate.id),
            attempt=candidate.delivery_attempts,
            http_status=result.http_status,
            disposition=result.disposition.value,
            retry_scheduled=retry,
            duration=time.perf_counter() - started,
        )
        self._log_delivery_timing(candidate, started, result)
        return result

    @staticmethod
    def _log_delivery_timing(
        candidate: Candidate,
        started: float,
        result: DeliveryAttemptResult,
    ) -> None:
        logger.info(
            "DELIVERY_TIMING",
            job_id=str(candidate.job_id),
            candidate_id=str(candidate.id),
            zip_code=str(getattr(candidate, "zip_code", "")),
            duration_ms=(time.perf_counter() - started) * 1_000,
            page=None,
            outcome=result.disposition.value,
            http_status=result.http_status,
        )

    async def _emit_progress(self, job_id: UUID) -> None:
        if self._progress_emission is None:
            return
        try:
            await self._progress_emission(job_id)
        except Exception as exc:
            logger.warning(
                "job_progress_callback_failed",
                job_id=str(job_id),
                error_type=type(exc).__name__,
            )

    def _next_attempt(
        self,
        attempt: int,
        result: DeliveryAttemptResult,
    ) -> datetime:
        exponential = min(self._backoff_max, self._backoff_base * (2 ** (attempt - 1)))
        jitter = exponential * self._jitter_ratio * self._random()
        configured_delay = exponential + jitter
        delay = max(configured_delay, result.retry_after_seconds or 0.0)
        return self._now() + timedelta(seconds=delay)

    @staticmethod
    def _failure_detail(result: DeliveryAttemptResult) -> str:
        parts = [result.disposition.value]
        if result.http_status is not None:
            parts.append(f"http_{result.http_status}")
        if result.detail:
            parts.append(result.detail)
        return ":".join(parts)[:500]


def _elapsed_ms(value: datetime) -> float:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return max(0.0, (datetime.now(UTC) - normalized).total_seconds() * 1_000)
