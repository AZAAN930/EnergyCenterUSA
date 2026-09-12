"""Deterministic Google Places fallback contract tests."""

import httpx
import pytest

from ecusa_lead_engine.models.discovery import DiscoveryRequest
from ecusa_lead_engine.providers import google_places as google_places_module
from ecusa_lead_engine.providers.address_validation import GoogleAddressValidator
from ecusa_lead_engine.providers.errors import PermanentDiscoveryProviderError
from ecusa_lead_engine.providers.google_places import GooglePlacesProvider


class Recorder:
    def __init__(self) -> None:
        self.calls = 0

    async def record_request(self) -> int:
        self.calls += 1
        return self.calls


@pytest.mark.asyncio
async def test_google_places_accepts_different_zip_and_preserves_page_token() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        captured["field_mask"] = request.headers["X-Goog-FieldMask"]
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "id": "shared-google-place-id",
                        "displayName": {"text": "Exact Plumber"},
                        "formattedAddress": "1 Main St, Columbus, OH 43085",
                        "addressComponents": [{"longText": "43085", "types": ["postal_code"]}],
                        "websiteUri": "https://example.com",
                    },
                    {
                        "id": "wrong-zip",
                        "displayName": {"text": "Other Plumber"},
                        "formattedAddress": "2 Main St, Columbus, OH 43215",
                        "addressComponents": [{"longText": "43215", "types": ["postal_code"]}],
                    },
                ],
                "nextPageToken": "opaque-next-token",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        recorder = Recorder()
        page = await GooglePlacesProvider(client, api_key="test-key").search(
            DiscoveryRequest(
                query="plumber in 43085",
                zip_code="43085",
                page=2,
                page_token="opaque-current-token",
            ),
            recorder,
        )

    assert recorder.calls == 1
    assert len(page.businesses) == 2
    assert page.businesses[0].provider_place_id == "shared-google-place-id"
    assert page.businesses[1].provider_place_id == "wrong-zip"
    assert page.skip_reasons == {}
    assert page.next_page_token == "opaque-next-token"
    assert '"pageToken":"opaque-current-token"' in str(captured["body"])
    assert "places.websiteUri" in str(captured["field_mask"])


@pytest.mark.asyncio
async def test_google_places_accepts_result_without_postal_component() -> None:
    validation_calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "id": "no-postal",
                        "displayName": {"text": "Unknown Location"},
                        "formattedAddress": "Columbus, Ohio",
                    }
                ]
            },
        )

    async def validation_handler(_: httpx.Request) -> httpx.Response:
        nonlocal validation_calls
        validation_calls += 1
        return httpx.Response(500)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client,
        httpx.AsyncClient(transport=httpx.MockTransport(validation_handler)) as validation_client,
    ):
        validation_recorder = Recorder()
        page = await GooglePlacesProvider(
            client,
            api_key="test-key",
            address_validator=GoogleAddressValidator(validation_client, api_key="validation-key"),
        ).search(
            DiscoveryRequest(query="plumber in 43085", zip_code="43085", page=1),
            Recorder(),
            validation_recorder,
        )

    assert [item.provider_place_id for item in page.businesses] == ["no-postal"]
    assert page.skip_reasons == {}
    assert validation_calls == 0
    assert validation_recorder.calls == 0


@pytest.mark.asyncio
async def test_google_places_logs_sanitized_non_retryable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": 403,
                    "status": "PERMISSION_DENIED",
                    "message": "API key test-key is not authorized.",
                }
            },
        )

    monkeypatch.setattr(
        google_places_module.logger,
        "warning",
        lambda event, **values: events.append((event, values)),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(PermanentDiscoveryProviderError, match="PERMISSION_DENIED"):
            await GooglePlacesProvider(client, api_key="test-key").search(
                DiscoveryRequest(query="plumber in 43085", zip_code="43085", page=1),
                Recorder(),
            )

    assert events == [
        (
            "GOOGLE_PLACES_REQUEST_FAILED",
            {
                "zip_code": "43085",
                "page": 1,
                "status_code": 403,
                "google_error_code": 403,
                "google_error_status": "PERMISSION_DENIED",
                "google_error_message": "API key [redacted] is not authorized.",
                "retry_attempt": 1,
                "retryable": False,
                "duration_ms": events[0][1]["duration_ms"],
            },
        )
    ]
