"""Async HTTPX implementation of the Serper Places contract."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ecusa_lead_engine.models.discovery import (
    DiscoveryPage,
    DiscoveryRequest,
    ProviderBusiness,
    ProviderRequestRecorder,
)
from ecusa_lead_engine.providers.address_validation import GoogleAddressValidator
from ecusa_lead_engine.providers.errors import (
    PermanentDiscoveryProviderError,
    TransientDiscoveryProviderError,
)

SERPER_PROVIDER = "serper_maps"
logger = structlog.get_logger(__name__)


class SerperPlace(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    title: str | None = None
    address: str | None = None
    website: str | None = None
    phone_number: str | None = Field(default=None, alias="phoneNumber")
    phone: str | None = None
    category: str | None = Field(default=None, alias="type")
    types: list[str] = Field(default_factory=list)
    place_id: str | None = Field(default=None, alias="placeId")
    cid: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class SerperMapsResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    places: list[object] = Field(default_factory=list)


class SerperMapsProvider:
    """Send bounded, retried Serper Places requests without leaking its API key."""

    name = SERPER_PROVIDER

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str,
        base_url: str = "https://google.serper.dev",
        max_concurrency: int = 4,
        timeout_seconds: float = 20.0,
        retry_attempts: int = 3,
        retry_backoff_seconds: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        address_validator: GoogleAddressValidator | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Serper API key is required")
        if max_concurrency < 1 or retry_attempts < 1 or timeout_seconds <= 0:
            raise ValueError("Serper limits, attempts, and timeout must be positive")
        self._client = client
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}/places"
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._retry_attempts = retry_attempts
        self._timeout = httpx.Timeout(timeout_seconds)
        self._backoff = retry_backoff_seconds
        self._sleep = sleep
        self._now = now
        del address_validator

    def update_api_key(self, api_key: str) -> None:
        """Rotate credentials for future requests without recreating the client."""
        normalized = api_key.strip()
        if not normalized:
            raise ValueError("Serper API key is required")
        self._api_key = normalized

    async def search(
        self,
        request: DiscoveryRequest,
        recorder: ProviderRequestRecorder,
        address_validation_recorder: ProviderRequestRecorder | None = None,
    ) -> DiscoveryPage:
        del address_validation_recorder
        payload: dict[str, str | int] = {
            "q": request.query,
            "gl": "us",
            "hl": "en",
            "page": request.page,
        }
        if request.location_bias is not None:
            payload["ll"] = request.location_bias

        for attempt in range(1, self._retry_attempts + 1):
            started = time.perf_counter()
            request_number = 0
            try:
                async with self._semaphore:
                    request_number = await recorder.record_request()
                    response = await self._client.post(
                        self._endpoint,
                        headers={"X-API-KEY": self._api_key},
                        json=payload,
                        timeout=self._timeout,
                    )
            except (httpx.TimeoutException, httpx.NetworkError):
                _safe_log(
                    "warning",
                    "serper_request_transient_error",
                    provider=self.name,
                    query=request.query,
                    zip_code=request.zip_code,
                    page=request.page,
                    retry_attempt=attempt,
                    provider_request_number=request_number,
                    duration=time.perf_counter() - started,
                )
                if attempt == self._retry_attempts:
                    raise TransientDiscoveryProviderError(
                        "Serper request failed after bounded retries"
                    ) from None
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue

            if response.status_code == 429:
                _safe_log(
                    "warning",
                    "serper_request_retryable_status",
                    provider=self.name,
                    query=request.query,
                    zip_code=request.zip_code,
                    page=request.page,
                    provider_request_number=request_number,
                    retry_attempt=attempt,
                    status_code=response.status_code,
                    duration=time.perf_counter() - started,
                )
                raise TransientDiscoveryProviderError("Serper rate limit reached")
            if 500 <= response.status_code < 600:
                _safe_log(
                    "warning",
                    "serper_request_retryable_status",
                    provider=self.name,
                    query=request.query,
                    zip_code=request.zip_code,
                    page=request.page,
                    provider_request_number=request_number,
                    retry_attempt=attempt,
                    status_code=response.status_code,
                    duration=time.perf_counter() - started,
                )
                if attempt == self._retry_attempts:
                    raise TransientDiscoveryProviderError(
                        f"Serper transient HTTP status {response.status_code}"
                    )
                await self._sleep(self._retry_delay(response, attempt))
                continue
            if response.is_error:
                raise PermanentDiscoveryProviderError(
                    f"Serper non-retryable HTTP status {response.status_code}"
                )
            try:
                parsed = SerperMapsResponse.model_validate(response.json())
            except (ValueError, ValidationError) as exc:
                raise PermanentDiscoveryProviderError(
                    "Serper returned invalid Places JSON"
                ) from exc
            businesses, skip_reasons = self._normalize_places(parsed.places)
            skipped = sum(skip_reasons.values())
            location_bias = _average_location_bias(businesses) or request.location_bias
            _safe_log(
                "info",
                "serper_request_completed",
                provider=self.name,
                query=request.query,
                zip_code=request.zip_code,
                page=request.page,
                provider_request_number=request_number,
                retry_attempt=attempt,
                results_received=len(parsed.places),
                duration=time.perf_counter() - started,
            )
            _safe_log(
                "info",
                "SERPER_PAGE",
                zip_code=request.zip_code,
                page=request.page,
                results_received=len(parsed.places),
                accepted_results=len(businesses),
                skipped_results=skipped,
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            return DiscoveryPage(
                provider=SERPER_PROVIDER,
                page=request.page,
                location_bias=location_bias,
                businesses=businesses,
                skipped_results=skipped,
                skip_reasons=skip_reasons,
            )
        raise RuntimeError("unreachable retry state")

    def _retry_delay(self, response: httpx.Response, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return min(60.0, max(0.0, float(retry_after)))
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    delay = max(0.0, (retry_at - self._now()).total_seconds())
                    return min(60.0, delay)
                except (TypeError, ValueError):
                    pass
        return self._backoff * 2 ** (attempt - 1)

    @staticmethod
    def _normalize_places(places: list[object]) -> tuple[list[ProviderBusiness], dict[str, int]]:
        normalized: list[ProviderBusiness] = []
        skipped: dict[str, int] = {}
        for raw_place in places:
            try:
                place = SerperPlace.model_validate(raw_place)
            except ValidationError:
                _increment(skipped, "invalid_provider_result")
                continue
            place_id = _clean(place.place_id)
            cid = _clean(place.cid)
            identity = place_id or cid
            title = _clean(place.title)
            address = _clean(place.address)
            category = _clean(place.category) or next(
                (_clean(value) for value in place.types if _clean(value)), None
            )
            if not identity:
                _increment(skipped, "missing_provider_identity")
                continue
            if not title:
                _increment(skipped, "missing_business_name")
                continue
            if not address:
                _increment(skipped, "missing_address")
                continue
            normalized.append(
                ProviderBusiness(
                    provider_place_id=identity,
                    business_name=title,
                    address=address,
                    website=_clean(place.website),
                    phone=_clean(place.phone_number) or _clean(place.phone),
                    category=category,
                    latitude=place.latitude,
                    longitude=place.longitude,
                )
            )
        return normalized, skipped


def _increment(values: dict[str, int], reason: str) -> None:
    values[reason] = values.get(reason, 0) + 1


def _clean(value: str | None) -> str | None:
    cleaned = value.strip() if value is not None else ""
    return cleaned or None


def _safe_log(level: str, event: str, **values: object) -> None:
    """Keep observability failures outside the discovery control path."""
    try:
        getattr(logger, level)(event, **values)
    except Exception:
        return


def _average_location_bias(businesses: list[ProviderBusiness]) -> str | None:
    coordinates = [
        (business.latitude, business.longitude)
        for business in businesses
        if business.latitude is not None and business.longitude is not None
    ]
    if not coordinates:
        return None
    latitude = sum(value[0] for value in coordinates) / len(coordinates)
    longitude = sum(value[1] for value in coordinates) / len(coordinates)
    return f"@{latitude},{longitude},14z"
