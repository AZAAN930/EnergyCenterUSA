"""Bounded Google Address Validation recovery for complete addresses missing ZIPs."""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ecusa_lead_engine.models.discovery import ProviderRequestRecorder

logger = structlog.get_logger(__name__)
_STREET_NUMBER = re.compile(r"(?<!\w)\d+[A-Za-z]?(?!\w)")
_STATE = re.compile(r"\b[A-Z]{2}\b")
_ZIP = re.compile(r"(?<!\d)(\d{5})(?:-\d{4})?(?!\d)")


class _Verdict(BaseModel):
    model_config = ConfigDict(extra="ignore")
    address_complete: bool = Field(default=False, alias="addressComplete")
    has_unconfirmed_components: bool = Field(default=False, alias="hasUnconfirmedComponents")


class _PostalAddress(BaseModel):
    model_config = ConfigDict(extra="ignore")
    postal_code: str | None = Field(default=None, alias="postalCode")


class _ValidatedAddress(BaseModel):
    model_config = ConfigDict(extra="ignore")
    postal_address: _PostalAddress | None = Field(default=None, alias="postalAddress")


class _Result(BaseModel):
    model_config = ConfigDict(extra="ignore")
    verdict: _Verdict | None = None
    address: _ValidatedAddress | None = None


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")
    result: _Result | None = None


def is_complete_street_address(address: str) -> bool:
    """Conservatively require street number, city segment, and US state code."""
    parts = [part.strip() for part in address.split(",") if part.strip()]
    return (
        len(parts) >= 3
        and bool(_STREET_NUMBER.search(parts[0]))
        and any(_STATE.search(part.upper()) for part in parts[1:])
    )


class GoogleAddressValidator:
    """Resolve only missing postal codes; explicit provider ZIPs bypass this client."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str,
        base_url: str = "https://addressvalidation.googleapis.com/v1",
        max_concurrency: int = 2,
        timeout_seconds: float = 10.0,
        retry_attempts: int = 2,
        retry_backoff_seconds: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not api_key or max_concurrency < 1 or timeout_seconds <= 0 or retry_attempts < 1:
            raise ValueError("Address Validation configuration must be positive and include a key")
        self._client = client
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}:validateAddress"
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._timeout = httpx.Timeout(timeout_seconds)
        self._attempts = retry_attempts
        self._backoff = max(0.0, retry_backoff_seconds)
        self._sleep = sleep

    async def postal_code(
        self, address: str, recorder: ProviderRequestRecorder | None
    ) -> str | None:
        if recorder is None or not is_complete_street_address(address):
            return None
        for attempt in range(1, self._attempts + 1):
            started = time.perf_counter()
            try:
                async with self._semaphore:
                    request_number = await recorder.record_request()
                    response = await self._client.post(
                        self._endpoint,
                        headers={"X-Goog-Api-Key": self._api_key},
                        json={
                            "address": {"regionCode": "US", "addressLines": [address]},
                            "enableUspsCass": True,
                        },
                        timeout=self._timeout,
                    )
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == self._attempts:
                    _safe_log("warning", "ADDRESS_VALIDATION_FAILED", outcome="network_error")
                    return None
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue
            if response.status_code == 429 or 500 <= response.status_code < 600:
                if attempt < self._attempts:
                    await self._sleep(self._backoff * 2 ** (attempt - 1))
                    continue
                _safe_log("warning", "ADDRESS_VALIDATION_FAILED", outcome="retry_exhausted")
                return None
            if response.is_error:
                _safe_log(
                    "warning",
                    "ADDRESS_VALIDATION_FAILED",
                    outcome="non_retryable_status",
                    status_code=response.status_code,
                )
                return None
            try:
                parsed = _Response.model_validate(response.json())
            except (ValueError, ValidationError):
                _safe_log("warning", "ADDRESS_VALIDATION_FAILED", outcome="invalid_json")
                return None
            result = parsed.result
            verdict = result.verdict if result else None
            postal = result.address.postal_address if result and result.address else None
            value = postal.postal_code if postal else None
            match = _ZIP.search(value or "")
            accepted = bool(
                verdict
                and verdict.address_complete
                and not verdict.has_unconfirmed_components
                and match
            )
            _safe_log(
                "info",
                "ADDRESS_VALIDATION_TIMING",
                duration_ms=(time.perf_counter() - started) * 1_000,
                provider_request_number=request_number,
                outcome="confirmed" if accepted else "unconfirmed",
            )
            return match.group(1) if accepted and match else None
        return None


def _safe_log(level: str, event: str, **values: object) -> None:
    try:
        getattr(logger, level)(event, **values)
    except Exception:
        return
