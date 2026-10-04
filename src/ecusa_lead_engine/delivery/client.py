"""Async client and conservative HTTP classification for prospect delivery."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from uuid import UUID

import httpx
import structlog

from ecusa_lead_engine.delivery.auth import AuthenticationError, TokenProvider
from ecusa_lead_engine.delivery.mapping import JsonValue
from ecusa_lead_engine.models.delivery import DeliveryAttemptResult, DeliveryDisposition

logger = structlog.get_logger(__name__)


def retry_after_seconds(value: str | None, now: datetime) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return max(0.0, (parsed - now).total_seconds())


def bounded_detail(response: httpx.Response) -> str | None:
    text = " ".join(response.text.split())[:500]
    return text or None


def response_machine_code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    code = body.get("code")
    return code if isinstance(code, str) else None


class DotNetProspectClient:
    """POST prospects with a stable key; the backend must enforce that key."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        prospect_endpoint: str,
        token_provider: TokenProvider,
        idempotent_conflict: Callable[[httpx.Response], bool] | None = None,
    ) -> None:
        self._client = client
        self._endpoint = prospect_endpoint
        self._token_provider = token_provider
        self._idempotent_conflict = idempotent_conflict

    async def deliver(
        self,
        payload: Mapping[str, JsonValue],
        idempotency_key: UUID,
        company_id: UUID | None = None,
    ) -> DeliveryAttemptResult:
        response: httpx.Response | None = None
        for auth_attempt in range(2):
            try:
                token = await self._token_provider.access_token()
                response = await self._client.post(
                    self._endpoint,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Idempotency-Key": str(idempotency_key),
                        **({"X-Company-Id": str(company_id)} if company_id is not None else {}),
                    },
                )
            except AuthenticationError as exc:
                return DeliveryAttemptResult(
                    disposition=(
                        DeliveryDisposition.RETRY
                        if exc.retryable
                        else DeliveryDisposition.TERMINAL_FAILURE
                    ),
                    detail=exc.reason,
                )
            except httpx.TransportError as exc:
                return DeliveryAttemptResult(
                    disposition=DeliveryDisposition.RETRY,
                    detail=type(exc).__name__,
                )
            if response.status_code != 401 or auth_attempt == 1:
                break
            await self._token_provider.invalidate(token)

        assert response is not None

        status = response.status_code
        detail = bounded_detail(response)
        if 200 <= status < 300:
            disposition = DeliveryDisposition.DELIVERED
        elif status == 409:
            machine_code = response_machine_code(response)
            if machine_code == "prospect_email_already_exists":
                disposition = DeliveryDisposition.BUSINESS_DUPLICATE
            elif machine_code == "email_suppressed":
                disposition = DeliveryDisposition.EMAIL_SUPPRESSED
            elif machine_code == "idempotency_replay" or (
                self._idempotent_conflict is not None and self._idempotent_conflict(response)
            ):
                disposition = DeliveryDisposition.DELIVERED
            else:
                disposition = DeliveryDisposition.CONFLICT
        elif status in {408, 429} or 500 <= status < 600:
            disposition = DeliveryDisposition.RETRY
        elif status in {400, 401, 403, 404, 405, 422}:
            disposition = DeliveryDisposition.TERMINAL_FAILURE
        else:
            disposition = DeliveryDisposition.TERMINAL_FAILURE
        logger.info(
            "prospect_api_response",
            status_code=status,
            disposition=disposition.value,
        )
        return DeliveryAttemptResult(
            disposition=disposition,
            http_status=status,
            retry_after_seconds=(
                retry_after_seconds(
                    response.headers.get("Retry-After"),
                    datetime.now(UTC),
                )
                if disposition is DeliveryDisposition.RETRY
                else None
            ),
            detail=detail,
        )
