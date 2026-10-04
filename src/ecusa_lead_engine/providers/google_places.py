"""Bounded Google Places Text Search fallback provider."""

import asyncio
import math
import re
import time
from collections.abc import Awaitable, Callable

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

GOOGLE_PLACES_PROVIDER = "google_places"
logger = structlog.get_logger(__name__)


class GoogleDisplayName(BaseModel):
    model_config = ConfigDict(extra="ignore")
    text: str | None = None


class GoogleAddressComponent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    long_text: str | None = Field(default=None, alias="longText")
    short_text: str | None = Field(default=None, alias="shortText")
    types: list[str] = Field(default_factory=list)


class GoogleLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    latitude: float | None = None
    longitude: float | None = None


class GooglePlace(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str | None = None
    display_name: GoogleDisplayName | None = Field(default=None, alias="displayName")
    formatted_address: str | None = Field(default=None, alias="formattedAddress")
    address_components: list[GoogleAddressComponent] = Field(
        default_factory=list, alias="addressComponents"
    )
    primary_type: str | None = Field(default=None, alias="primaryType")
    types: list[str] = Field(default_factory=list)
    website_uri: str | None = Field(default=None, alias="websiteUri")
    national_phone_number: str | None = Field(default=None, alias="nationalPhoneNumber")
    location: GoogleLocation | None = None


class GooglePlacesResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    places: list[object] = Field(default_factory=list)
    next_page_token: str | None = Field(default=None, alias="nextPageToken")


class GoogleApiErrorDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")
    code: int | None = None
    status: str | None = None
    message: str | None = None


class GoogleApiErrorResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    error: GoogleApiErrorDetail | None = None


class GooglePlacesProvider:
    """Use Google as a bounded primary provider or fallback after Serper."""

    name = GOOGLE_PLACES_PROVIDER
    _FIELD_MASK = (
        "places.id,places.displayName,places.formattedAddress,"
        "places.addressComponents,places.primaryType,places.types,"
        "places.websiteUri,places.nationalPhoneNumber,places.location,nextPageToken"
    )

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str,
        base_url: str = "https://places.googleapis.com/v1",
        max_concurrency: int = 2,
        timeout_seconds: float = 20.0,
        retry_attempts: int = 3,
        retry_backoff_seconds: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        address_validator: GoogleAddressValidator | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Google Places API key is required")
        if max_concurrency < 1 or timeout_seconds <= 0 or retry_attempts < 1:
            raise ValueError("Google Places limits, timeout, and attempts must be positive")
        self._client = client
        self._api_key = api_key
        self._endpoint = f"{base_url.rstrip('/')}/places:searchText"
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._timeout = httpx.Timeout(timeout_seconds)
        self._attempts = retry_attempts
        self._backoff = max(0.0, retry_backoff_seconds)
        self._sleep = sleep
        del address_validator

    def update_api_key(self, api_key: str) -> None:
        """Rotate credentials for future requests without recreating the client."""
        normalized = api_key.strip()
        if not normalized:
            raise ValueError("Google Places API key is required")
        self._api_key = normalized

    async def search(
        self,
        request: DiscoveryRequest,
        recorder: ProviderRequestRecorder,
        address_validation_recorder: ProviderRequestRecorder | None = None,
    ) -> DiscoveryPage:
        del address_validation_recorder
        payload: dict[str, object] = {
            "textQuery": request.query,
            "pageSize": 20,
            "languageCode": "en",
            "regionCode": "US",
        }
        restriction = _location_restriction(request.location_bias)
        if restriction is not None:
            payload["locationRestriction"] = restriction
        if request.page_token:
            payload["pageToken"] = request.page_token
        headers = {
            "X-Goog-Api-Key": self._api_key,
            "X-Goog-FieldMask": self._FIELD_MASK,
        }
        for attempt in range(1, self._attempts + 1):
            started = time.perf_counter()
            try:
                async with self._semaphore:
                    await recorder.record_request()
                    response = await self._client.post(
                        self._endpoint, headers=headers, json=payload, timeout=self._timeout
                    )
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == self._attempts:
                    raise TransientDiscoveryProviderError(
                        "Google Places request failed after bounded retries"
                    ) from None
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue
            if response.status_code == 429 or 500 <= response.status_code < 600:
                self._log_http_error(response, request, attempt, started, retryable=True)
                if attempt == self._attempts:
                    raise TransientDiscoveryProviderError(
                        f"Google Places transient HTTP status {response.status_code}"
                    )
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue
            if response.is_error:
                detail = self._log_http_error(response, request, attempt, started, retryable=False)
                google_status = f" ({detail.status})" if detail.status else ""
                raise PermanentDiscoveryProviderError(
                    f"Google Places non-retryable HTTP status {response.status_code}{google_status}"
                )
            try:
                parsed = GooglePlacesResponse.model_validate(response.json())
            except (ValueError, ValidationError) as exc:
                raise PermanentDiscoveryProviderError(
                    "Google Places returned invalid JSON"
                ) from exc
            businesses, reasons = self._normalize(parsed.places)
            logger.info(
                "GOOGLE_PLACES_PAGE",
                zip_code=request.zip_code,
                page=request.page,
                results_received=len(parsed.places),
                accepted_results=len(businesses),
                skipped_results=sum(reasons.values()),
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            return DiscoveryPage(
                provider=self.name,
                page=request.page,
                location_bias=request.location_bias,
                businesses=businesses,
                skipped_results=sum(reasons.values()),
                skip_reasons=reasons,
                next_page_token=_clean(parsed.next_page_token),
            )
        raise RuntimeError("unreachable retry state")

    def _log_http_error(
        self,
        response: httpx.Response,
        request: DiscoveryRequest,
        attempt: int,
        started: float,
        *,
        retryable: bool,
    ) -> GoogleApiErrorDetail:
        detail = GoogleApiErrorDetail()
        try:
            parsed = GoogleApiErrorResponse.model_validate(response.json())
            if parsed.error is not None:
                detail = parsed.error
        except (ValueError, ValidationError):
            pass
        message = " ".join((detail.message or "").split())[:300] or None
        if message is not None:
            message = message.replace(self._api_key, "[redacted]")
        _safe_log(
            "warning",
            "GOOGLE_PLACES_REQUEST_FAILED",
            zip_code=request.zip_code,
            page=request.page,
            status_code=response.status_code,
            google_error_code=detail.code,
            google_error_status=_clean(detail.status),
            google_error_message=message,
            retry_attempt=attempt,
            retryable=retryable,
            duration_ms=(time.perf_counter() - started) * 1_000,
        )
        return detail

    @staticmethod
    def _normalize(places: list[object]) -> tuple[list[ProviderBusiness], dict[str, int]]:
        businesses: list[ProviderBusiness] = []
        reasons: dict[str, int] = {}
        for raw in places:
            try:
                place = GooglePlace.model_validate(raw)
            except ValidationError:
                _increment(reasons, "invalid_provider_result")
                continue
            identity = _clean(place.id)
            name = _clean(place.display_name.text if place.display_name else None)
            address = _clean(place.formatted_address)
            if not identity or not name or not address:
                _increment(reasons, "missing_required_identity")
                continue
            if not _is_us_place(place):
                _increment(reasons, "outside_us_or_missing_postal_code")
                continue
            category = _clean(place.primary_type) or next(
                (_clean(value) for value in place.types if _clean(value)), None
            )
            businesses.append(
                ProviderBusiness(
                    provider_place_id=identity,
                    business_name=name,
                    address=address,
                    website=_clean(place.website_uri),
                    phone=_clean(place.national_phone_number),
                    category=category,
                    latitude=place.location.latitude if place.location else None,
                    longitude=place.location.longitude if place.location else None,
                )
            )
        return businesses, reasons


def _increment(values: dict[str, int], key: str) -> None:
    values[key] = values.get(key, 0) + 1


def _clean(value: str | None) -> str | None:
    cleaned = value.strip() if value else ""
    return cleaned or None


LOCATION_BIAS_PATTERN = re.compile(
    r"^@(?P<latitude>-?\d+(?:\.\d+)?),(?P<longitude>-?\d+(?:\.\d+)?),\d+z$"
)


def _location_restriction(value: str | None) -> dict[str, object] | None:
    """Convert the shared map bias into a roughly 40 km Google restriction box."""
    match = LOCATION_BIAS_PATTERN.fullmatch(value or "")
    if match is None:
        return None
    latitude = float(match.group("latitude"))
    longitude = float(match.group("longitude"))
    latitude_delta = 0.36
    longitude_delta = min(1.0, latitude_delta / max(0.2, math.cos(math.radians(latitude))))
    return {
        "rectangle": {
            "low": {
                "latitude": max(-90.0, latitude - latitude_delta),
                "longitude": max(-180.0, longitude - longitude_delta),
            },
            "high": {
                "latitude": min(90.0, latitude + latitude_delta),
                "longitude": min(180.0, longitude + longitude_delta),
            },
        }
    }


def _is_us_place(place: GooglePlace) -> bool:
    country = next(
        (component for component in place.address_components if "country" in component.types),
        None,
    )
    postal = next(
        (component for component in place.address_components if "postal_code" in component.types),
        None,
    )
    country_value = _clean(country.short_text if country else None) or _clean(
        country.long_text if country else None
    )
    postal_value = _clean(postal.long_text if postal else None)
    if country_value and country_value.casefold() not in {"us", "usa", "united states"}:
        return False
    if postal_value and re.fullmatch(r"\d{5}(?:-\d{4})?", postal_value):
        return country_value is not None
    return bool(
        re.search(
            r"\b\d{5}(?:-\d{4})?\s*,?\s*(?:USA|US|United States)\s*$",
            place.formatted_address or "",
            re.IGNORECASE,
        )
    )


def _safe_log(level: str, event: str, **values: object) -> None:
    try:
        getattr(logger, level)(event, **values)
    except Exception:
        return
