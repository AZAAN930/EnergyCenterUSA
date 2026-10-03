"""Best-effort authenticated delivery of authoritative job-progress snapshots."""

import asyncio
import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.db.models import SYSTEM_USER_ID, Job
from ecusa_lead_engine.delivery.auth import AuthenticationError, TokenProvider
from ecusa_lead_engine.models.jobs import JobRecoveryResponse
from ecusa_lead_engine.models.progress import JobProgressEvent
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.jobs import JobReadService

logger = structlog.get_logger(__name__)
PROGRESS_ENDPOINT = "/api/internal/lead-search/jobs/{job_id}/progress"
RETRYABLE_STATUSES = {408, 429}


@dataclass(frozen=True, slots=True)
class ProgressPostResult:
    delivered: bool
    status_code: int | None = None
    failure_category: str | None = None


class ProgressClient(Protocol):
    async def post(self, event: JobProgressEvent) -> ProgressPostResult: ...


class DotNetJobProgressClient:
    """POST advisory events with shared .NET authentication and bounded retries."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        token_provider: TokenProvider,
    ) -> None:
        self._client = client
        self._token_provider = token_provider

    async def post(self, event: JobProgressEvent) -> ProgressPostResult:
        payload = event.model_dump(mode="json", by_alias=True)
        result = ProgressPostResult(False, failure_category="not_attempted")
        for request_attempt in range(2):
            result = await self._post_authenticated(event.job_id,event.company_id, payload)
            retryable = result.failure_category in {
                "authentication_unavailable",
                "transport_error",
                "retryable_http_status",
            }
            if result.delivered or not retryable or request_attempt == 1:
                return result
        return result

    async def _post_authenticated(
        self,
        job_id: UUID,
        company_id: UUID,
        payload: dict[str, object],
    ) -> ProgressPostResult:
        for auth_attempt in range(2):
            try:
                token = await self._token_provider.access_token()
            except AuthenticationError as exc:
                return ProgressPostResult(
                    False,
                    failure_category=(
                        "authentication_unavailable" if exc.retryable else "authentication_rejected"
                    ),
                )
            try:
                response = await self._client.post(
                    PROGRESS_ENDPOINT.format(job_id=job_id),
                    json=payload,
                    headers={"Authorization": f"Bearer {token}","X-Company-Id":str(company_id)},
                )
            except httpx.TransportError:
                return ProgressPostResult(False, failure_category="transport_error")
            if response.status_code == 401 and auth_attempt == 0:
                await self._token_provider.invalidate(token)
                continue
            if 200 <= response.status_code < 300:
                return ProgressPostResult(True, status_code=response.status_code)
            if response.status_code in RETRYABLE_STATUSES or response.status_code >= 500:
                category = "retryable_http_status"
            elif response.status_code == 404:
                category = "ownership_not_found"
            else:
                category = "rejected_http_status"
            return ProgressPostResult(
                False,
                status_code=response.status_code,
                failure_category=category,
            )
        return ProgressPostResult(
            False,
            status_code=401,
            failure_category="authentication_rejected",
        )


class JobProgressEmitter:
    """Read committed truth, suppress unchanged snapshots, and notify .NET safely."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client: ProgressClient,
        *,
        now: Callable[[], datetime] | None = None,
        cache_size: int = 1_024,
    ) -> None:
        if cache_size < 1:
            raise ValueError("progress cache size must be positive")
        self._session_factory = session_factory
        self._client = client
        self._now = now or (lambda: datetime.now(UTC))
        self._cache_size = cache_size
        self._last_signatures: OrderedDict[UUID, str] = OrderedDict()
        self._locks = tuple(asyncio.Lock() for _ in range(64))

    async def emit(self, job_id: UUID) -> bool:
        """Never propagate advisory read or HTTP failures into scraper work."""
        lock = self._locks[job_id.int % len(self._locks)]
        async with lock:
            try:
                if not await self._has_notification_owner(job_id):
                    return False
                snapshot = await self._snapshot(job_id)
                signature = self._signature(snapshot)
                if self._last_signatures.get(job_id) == signature:
                    return False
                event = self._event(snapshot, signature)
                result = await self._client.post(event)
                if result.delivered:
                    self._remember(job_id, signature)
                    return True
                logger.warning(
                    "job_progress_delivery_failed",
                    job_id=str(job_id),
                    event_id=str(event.event_id),
                    status_code=result.status_code,
                    failure_category=result.failure_category,
                )
            except Exception as exc:
                logger.warning(
                    "job_progress_emission_failed",
                    job_id=str(job_id),
                    error_type=type(exc).__name__,
                )
            return False

    async def _has_notification_owner(self, job_id: UUID) -> bool:
        """Only UI-owned jobs have a matching .NET SignalR notification owner."""
        async with self._session_factory() as session:
            owner_user_id = await session.scalar(
                select(Job.owner_user_id).where(Job.id == job_id)
            )
        return owner_user_id is not None and owner_user_id != SYSTEM_USER_ID

    async def _snapshot(self, job_id: UUID) -> JobRecoveryResponse:
        async with self._session_factory() as session:
            return await JobReadService(JobRepository(session)).get_job(job_id)

    @staticmethod
    def _visible_values(snapshot: JobRecoveryResponse) -> dict[str, object]:
        return {
            "job_id": str(snapshot.job_id),
            "status": snapshot.status.value,
            "target_leads": snapshot.target_leads,
            "verified_leads": snapshot.verified_leads,
            "reserved_leads": snapshot.reserved_leads,
            "delivered_leads": snapshot.delivered_leads,
            "serper_requests": snapshot.serper_requests,
            "current_zip": snapshot.current_zip,
            "total_zips": snapshot.total_zips,
            "exhausted_zips": snapshot.exhausted_zips,
            "failure_summary": snapshot.failure_summary,
        }

    @classmethod
    def _signature(cls, snapshot: JobRecoveryResponse) -> str:
        values = json.dumps(cls._visible_values(snapshot), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(values.encode()).hexdigest()

    def _event(self, snapshot: JobRecoveryResponse, signature: str) -> JobProgressEvent:
        return JobProgressEvent(
            company_id=snapshot.company_id,
            event_id=uuid5(
                NAMESPACE_URL,
                f"ecusa-lead-engine:job-progress:{snapshot.job_id}:{signature}",
            ),
            occurred_at=self._now(),
            **self._visible_values(snapshot),
        )

    def _remember(self, job_id: UUID, signature: str) -> None:
        self._last_signatures[job_id] = signature
        self._last_signatures.move_to_end(job_id)
        while len(self._last_signatures) > self._cache_size:
            self._last_signatures.popitem(last=False)
