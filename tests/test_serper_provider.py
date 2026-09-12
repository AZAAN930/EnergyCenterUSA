"""Tests for Serper Places HTTP, normalization, retries, and concurrency."""

import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest

from ecusa_lead_engine.models.discovery import DiscoveryRequest
from ecusa_lead_engine.providers import serper as serper_module
from ecusa_lead_engine.providers.address_validation import GoogleAddressValidator
from ecusa_lead_engine.providers.errors import (
    PermanentDiscoveryProviderError,
    TransientDiscoveryProviderError,
)
from ecusa_lead_engine.providers.serper import SerperMapsProvider


class Recorder:
    def __init__(self) -> None:
        self.count = 0

    async def record_request(self) -> int:
        self.count += 1
        return self.count


def request(page: int = 1, location_bias: str | None = None) -> DiscoveryRequest:
    return DiscoveryRequest(
        query="restaurant in 43001",
        zip_code="43001",
        page=page,
        location_bias=location_bias,
    )


async def test_serper_places_contract_and_response_normalization() -> None:
    captured: httpx.Request | None = None

    async def handler(value: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = value
        return httpx.Response(
            200,
            json={
                "ll": "@40.1,-82.9,14z",
                "places": [
                    {
                        "title": "Cafe",
                        "address": "1 Main St, Columbus, OH 43001",
                        "phoneNumber": "614-555-0100",
                        "type": "Cafe",
                        "website": "https://cafe.example",
                        "placeId": "place-1",
                    },
                    {
                        "title": "CID Business",
                        "address": "2 Main St, Columbus, OH 43001",
                        "cid": "12345",
                    },
                    {"title": "Missing identity", "address": "3 Main St"},
                ],
            },
        )

    recorder = Recorder()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await SerperMapsProvider(client, api_key="unit-test-key").search(
            request(2, "@40.1,-82.9,14z"), recorder
        )

    assert captured is not None
    assert str(captured.url) == "https://google.serper.dev/places"
    assert captured.headers["X-API-KEY"] == "unit-test-key"
    assert captured.read() == (
        b'{"q":"restaurant in 43001","gl":"us","hl":"en","page":2,"ll":"@40.1,-82.9,14z"}'
    )
    assert [item.provider_place_id for item in page.businesses] == ["place-1", "12345"]
    assert page.location_bias == "@40.1,-82.9,14z"
    assert page.skipped_results == 1
    assert page.skip_reasons == {"missing_provider_identity": 1}
    assert recorder.count == 1


async def test_missing_and_different_zip_are_accepted_without_validation() -> None:
    validation_calls = 0

    async def serper_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "title": "Recovered",
                        "address": "1 Main St, Columbus, OH",
                        "placeId": "a",
                    },
                    {
                        "title": "Wrong",
                        "address": "2 Main St, Columbus, OH 43215",
                        "placeId": "b",
                    },
                ]
            },
        )

    async def validation_handler(_: httpx.Request) -> httpx.Response:
        nonlocal validation_calls
        validation_calls += 1
        return httpx.Response(
            200,
            json={
                "result": {
                    "verdict": {"addressComplete": True},
                    "address": {"postalAddress": {"postalCode": "43001"}},
                }
            },
        )

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(serper_handler)) as client,
        httpx.AsyncClient(transport=httpx.MockTransport(validation_handler)) as validation_client,
    ):
        validation_recorder = Recorder()
        page = await SerperMapsProvider(
            client,
            api_key="test-key",
            address_validator=GoogleAddressValidator(validation_client, api_key="google-key"),
        ).search(request(), Recorder(), validation_recorder)

    assert [item.provider_place_id for item in page.businesses] == ["a", "b"]
    assert page.skip_reasons == {}
    assert validation_calls == 0
    assert validation_recorder.count == 0


async def test_successful_discovery_is_not_failed_by_observability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"places": []})

    monkeypatch.setattr(
        serper_module.logger,
        "info",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("logging unavailable")),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await SerperMapsProvider(client, api_key="unit-test-key").search(
            request(), Recorder()
        )

    assert page.page == 1
    assert page.businesses == []


async def test_all_provider_zips_contribute_to_average_search_center() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ll": "@99,99,14z",
                "places": [
                    {
                        "title": "One",
                        "address": "1 Main St, Columbus, OH 43001",
                        "placeId": "one",
                        "latitude": 40.0,
                        "longitude": -83.0,
                    },
                    {
                        "title": "Two",
                        "address": "2 Main St, Columbus, OH 43001-1234",
                        "placeId": "two",
                        "latitude": 40.2,
                        "longitude": -82.8,
                    },
                    {
                        "title": "Outside",
                        "address": "3 Main St, Columbus, OH 43002",
                        "placeId": "outside",
                        "latitude": 50.0,
                        "longitude": -70.0,
                    },
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await SerperMapsProvider(client, api_key="unit-test-key").search(
            request(location_bias="@39.0,-81.0,14z"), Recorder()
        )
    assert [item.provider_place_id for item in page.businesses] == ["one", "two", "outside"]
    assert page.skipped_results == 0
    assert page.skip_reasons == {}
    latitude, longitude = page.location_bias.removeprefix("@").removesuffix(",14z").split(",")
    assert float(latitude) == pytest.approx(43.4)
    assert float(longitude) == pytest.approx(-78.6)


async def test_page_two_reuses_page_one_provider_location_bias() -> None:
    payloads: list[dict[str, object]] = []

    async def handler(value: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(value.content))
        return httpx.Response(
            200,
            json={
                "ll": "@99,99,14z",
                "places": [
                    {
                        "title": "Exact ZIP",
                        "address": "1 Main St, Columbus, OH 43001",
                        "placeId": "exact",
                        "latitude": 40.1,
                        "longitude": -82.9,
                    },
                    {
                        "title": "Wrong ZIP",
                        "address": "2 Main St, Columbus, OH 43002",
                        "placeId": "wrong",
                        "latitude": 50.0,
                        "longitude": -70.0,
                    },
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SerperMapsProvider(client, api_key="unit-test-key")
        first = await provider.search(request(), Recorder())
        await provider.search(request(2, first.location_bias), Recorder())

    assert first.location_bias == "@45.05,-76.45,14z"
    assert payloads[1]["ll"] == first.location_bias


@pytest.mark.parametrize(
    "address",
    [
        "143001 Main St, Columbus, OH 43002",
        "1 Main St, Columbus, OH 430010",
        "43001st Ave, Columbus, OH 43002",
    ],
)
async def test_provider_postal_text_is_not_used_as_an_acceptance_filter(address: str) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "title": "Wrong ZIP",
                        "address": address,
                        "placeId": "wrong",
                        "latitude": 40.0,
                        "longitude": -83.0,
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await SerperMapsProvider(client, api_key="unit-test-key").search(
            request(), Recorder()
        )

    assert [item.provider_place_id for item in page.businesses] == ["wrong"]
    assert page.skip_reasons == {}
    assert page.location_bias == "@40.0,-83.0,14z"


@pytest.mark.parametrize("status_code", [500, 503])
async def test_transient_statuses_retry_with_bounded_attempts(status_code: int) -> None:
    calls = 0
    delays: list[float] = []
    recorder = Recorder()

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, headers={"Retry-After": "2"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SerperMapsProvider(
            client,
            api_key="unit-test-key",
            retry_attempts=3,
            sleep=lambda delay: _record_delay(delays, delay),
        )
        with pytest.raises(TransientDiscoveryProviderError):
            await provider.search(request(), recorder)

    assert calls == 3
    assert recorder.count == 3
    assert delays == [2.0, 2.0]


async def test_rate_limit_stops_serper_without_retrying() -> None:
    calls = 0
    recorder = Recorder()

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "2"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SerperMapsProvider(client, api_key="unit-test-key", retry_attempts=3)
        with pytest.raises(TransientDiscoveryProviderError, match="rate limit"):
            await provider.search(request(), recorder)

    assert calls == 1
    assert recorder.count == 1


async def test_timeout_retries_and_permanent_4xx_does_not() -> None:
    timeout_calls = 0

    async def timeout_handler(value: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("timed out", request=value)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        provider = SerperMapsProvider(
            client,
            api_key="unit-test-key",
            retry_attempts=2,
            sleep=_no_sleep,
        )
        with pytest.raises(TransientDiscoveryProviderError):
            await provider.search(request(), Recorder())
    assert timeout_calls == 2

    async def bad_request(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"message": "bad request"})

    recorder = Recorder()
    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_request)) as client:
        with pytest.raises(PermanentDiscoveryProviderError):
            await SerperMapsProvider(client, api_key="unit-test-key").search(request(), recorder)
    assert recorder.count == 1


async def test_http_date_retry_after_is_respected_for_server_error() -> None:
    delays: list[float] = []
    responses = iter(
        [
            httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
            httpx.Response(200, json={"places": []}),
        ]
    )

    async def handler(_: httpx.Request) -> httpx.Response:
        return next(responses)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SerperMapsProvider(
            client,
            api_key="unit-test-key",
            sleep=lambda delay: _record_delay(delays, delay),
            now=lambda: datetime(2026, 10, 21, 7, 27, 58, tzinfo=UTC),
        )
        await provider.search(request(), Recorder())
    assert delays == [2.0]


async def test_provider_concurrency_is_bounded() -> None:
    active = 0
    maximum = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        active -= 1
        return httpx.Response(200, json={"places": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = SerperMapsProvider(client, api_key="unit-test-key", max_concurrency=2)
        await asyncio.gather(*(provider.search(request(), Recorder()) for _ in range(5)))

    assert maximum == 2


async def _record_delay(delays: list[float], delay: float) -> None:
    delays.append(delay)


async def _no_sleep(_: float) -> None:
    await asyncio.sleep(0)
