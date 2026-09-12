"""HTTP delivery classification tests use HTTPX mock transport only."""

from datetime import UTC, datetime
from uuid import UUID

import httpx
import pytest

from ecusa_lead_engine.delivery.client import DotNetProspectClient, retry_after_seconds
from ecusa_lead_engine.models.delivery import DeliveryDisposition

KEY = UUID("00000000-0000-0000-0000-000000000123")


class TokenProvider:
    def __init__(self, tokens: list[str] | None = None) -> None:
        self.tokens = tokens or ["access-token"]
        self.calls = 0
        self.invalidated: list[str] = []

    async def access_token(self) -> str:
        token = self.tokens[min(self.calls, len(self.tokens) - 1)]
        self.calls += 1
        return token

    async def invalidate(self, token: str) -> None:
        self.invalidated.append(token)


async def deliver_response(
    status: int,
    *,
    headers: dict[str, str] | None = None,
    conflict_detector=None,
):
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            status,
            headers=headers,
            text="bounded diagnostic",
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
            idempotent_conflict=conflict_detector,
        ).deliver({}, KEY)
    return result, requests


@pytest.mark.parametrize("status", [200, 201, 202, 204])
@pytest.mark.asyncio
async def test_successful_2xx_delivery(status: int) -> None:
    result, requests = await deliver_response(status)
    assert result.disposition is DeliveryDisposition.DELIVERED
    assert requests[0].headers["Idempotency-Key"] == str(KEY)
    assert requests[0].headers["Authorization"] == "Bearer access-token"
    assert requests[0].headers["Content-Type"] == "application/json"
    assert requests[0].url.path == "/api/prospects"


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
@pytest.mark.asyncio
async def test_retryable_http_statuses(status: int) -> None:
    result, _ = await deliver_response(status)
    assert result.disposition is DeliveryDisposition.RETRY


@pytest.mark.parametrize("status", [400, 401, 403, 404, 405, 422, 418])
@pytest.mark.asyncio
async def test_terminal_and_unknown_http_statuses(status: int) -> None:
    result, _ = await deliver_response(status)
    assert result.disposition is DeliveryDisposition.TERMINAL_FAILURE


@pytest.mark.asyncio
async def test_unsafe_conflict_is_not_reported_delivered() -> None:
    result, _ = await deliver_response(409)
    assert result.disposition is DeliveryDisposition.CONFLICT


@pytest.mark.asyncio
async def test_confirmed_idempotent_conflict_can_be_delivered() -> None:
    result, _ = await deliver_response(409, conflict_detector=lambda response: True)
    assert result.disposition is DeliveryDisposition.DELIVERED


@pytest.mark.asyncio
async def test_documented_business_duplicate_has_distinct_disposition() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"code": "prospect_email_already_exists"},
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        ).deliver({}, KEY)

    assert result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE


@pytest.mark.asyncio
async def test_documented_email_suppression_has_distinct_disposition() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            409,
            json={"code": "email_suppressed"},
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        ).deliver({}, KEY)

    assert result.disposition is DeliveryDisposition.EMAIL_SUPPRESSED


@pytest.mark.asyncio
async def test_documented_idempotency_replay_is_delivered() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"code": "idempotency_replay"}, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        ).deliver({}, KEY)

    assert result.disposition is DeliveryDisposition.DELIVERED


@pytest.mark.asyncio
async def test_retry_after_seconds_is_honored() -> None:
    result, _ = await deliver_response(429, headers={"Retry-After": "120"})
    assert result.retry_after_seconds == 120
    assert (
        retry_after_seconds(
            "Sun, 06 Sep 2026 12:02:00 GMT",
            datetime(2026, 9, 6, 12, 0, tzinfo=UTC),
        )
        == 120
    )


@pytest.mark.parametrize(
    "exception",
    [httpx.ConnectError("down"), httpx.ReadTimeout("slow")],
)
@pytest.mark.asyncio
async def test_network_and_timeout_failures_retry(exception: Exception) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise exception

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        ).deliver({}, KEY)
    assert result.disposition is DeliveryDisposition.RETRY


@pytest.mark.asyncio
async def test_same_durable_idempotency_key_is_reused() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(503, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        client = DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        )
        await client.deliver({}, KEY)
        await client.deliver({}, KEY)
    assert [request.headers["Idempotency-Key"] for request in requests] == [
        str(KEY),
        str(KEY),
    ]


@pytest.mark.asyncio
async def test_timeout_after_possible_commit_retries_with_identical_key() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ReadTimeout("response lost", request=request)
        return httpx.Response(200, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        delivery = DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=TokenProvider(),
        )
        first = await delivery.deliver({}, KEY)
        second = await delivery.deliver({}, KEY)

    assert first.disposition is DeliveryDisposition.RETRY
    assert second.disposition is DeliveryDisposition.DELIVERED
    assert [request.headers["Idempotency-Key"] for request in requests] == [
        str(KEY),
        str(KEY),
    ]


@pytest.mark.asyncio
async def test_401_reauthenticates_once_and_retries_with_fresh_token() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(401 if len(requests) == 1 else 201, request=request)

    provider = TokenProvider(["expired-token", "fresh-token"])
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=provider,
        ).deliver({}, KEY)
    assert result.disposition is DeliveryDisposition.DELIVERED
    assert provider.invalidated == ["expired-token"]
    assert [request.headers["Authorization"] for request in requests] == [
        "Bearer expired-token",
        "Bearer fresh-token",
    ]
    assert [request.headers["Idempotency-Key"] for request in requests] == [
        str(KEY),
        str(KEY),
    ]


@pytest.mark.asyncio
async def test_repeated_401_stops_after_one_reauthentication() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(401, request=request)

    provider = TokenProvider(["first-token", "second-token"])
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=provider,
        ).deliver({}, KEY)
    assert result.disposition is DeliveryDisposition.TERMINAL_FAILURE
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_403_is_terminal_without_reauthentication() -> None:
    result, requests = await deliver_response(403)
    assert result.disposition is DeliveryDisposition.TERMINAL_FAILURE
    assert len(requests) == 1
