"""Authentication contract tests use only HTTPX mock transport."""

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from ecusa_lead_engine.delivery.auth import AuthenticationError, DotNetTokenProvider
from ecusa_lead_engine.delivery.client import DotNetProspectClient
from ecusa_lead_engine.delivery.duplicates import DotNetProspectDuplicateClient


@pytest.mark.asyncio
async def test_login_contract_and_cached_token_reuse() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"accessToken": "jwt-value", "expiresAt": None, "user": {}},
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/worker-login",
            identifier="service-user",
            password="secret-value",
            worker_key="worker-key-value",
        )
        assert await provider.access_token() == "jwt-value"
        assert await provider.access_token() == "jwt-value"

    assert len(requests) == 1
    assert requests[0].url.path == "/api/auth/worker-login"
    assert requests[0].headers["X-Worker-Key"] == "worker-key-value"
    assert json.loads(requests[0].read()) == {
        "identifier": "service-user",
        "password": "secret-value",
    }


@pytest.mark.asyncio
async def test_invalidation_causes_login_again() -> None:
    login_count = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count
        login_count += 1
        return httpx.Response(
            200,
            json={"accessToken": f"token-{login_count}", "expiresAt": None},
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
        )
        first = await provider.access_token()
        await provider.invalidate(first)
        second = await provider.access_token()

    assert (first, second) == ("token-1", "token-2")


@pytest.mark.asyncio
async def test_concurrent_first_use_performs_one_login() -> None:
    login_count = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count
        login_count += 1
        await asyncio.sleep(0)
        return httpx.Response(200, json={"accessToken": "shared-token"}, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
        )
        tokens = await asyncio.gather(*(provider.access_token() for _ in range(10)))

    assert tokens == ["shared-token"] * 10
    assert login_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("advance_seconds", [40, 61])
async def test_expired_or_near_expiry_token_is_refreshed_once(advance_seconds: int) -> None:
    login_count = 0
    current = [datetime(2026, 9, 8, 12, 0, tzinfo=UTC)]

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count
        login_count += 1
        return httpx.Response(
            200,
            json={
                "accessToken": f"token-{login_count}",
                "expiresAt": (current[0] + timedelta(seconds=60)).isoformat(),
            },
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
            expiry_safety_seconds=30,
            now=lambda: current[0],
        )
        assert await provider.access_token() == "token-1"
        current[0] += timedelta(seconds=advance_seconds)
        tokens = await asyncio.gather(*(provider.access_token() for _ in range(10)))

    assert tokens == ["token-2"] * 10
    assert login_count == 2


@pytest.mark.asyncio
async def test_login_rejection_is_sanitized_terminal_failure() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="response body must not escape", request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
        )
        with pytest.raises(AuthenticationError, match="login_http_401") as caught:
            await provider.access_token()
    assert caught.value.retryable is False
    assert "response body" not in str(caught.value)


@pytest.mark.asyncio
async def test_credentials_and_tokens_are_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accessToken": "jwt-value"}, request=request)

    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
        )
        await provider.access_token()
    assert "secret-value" not in caplog.text
    assert "jwt-value" not in caplog.text


@pytest.mark.asyncio
async def test_duplicate_lookup_and_delivery_share_auth_and_http_client() -> None:
    async with httpx.AsyncClient(base_url="https://backend.example") as http:
        provider = DotNetTokenProvider(
            http,
            login_endpoint="/api/auth/login",
            identifier="service-user",
            password="secret-value",
        )
        delivery = DotNetProspectClient(
            http,
            prospect_endpoint="/api/prospects",
            token_provider=provider,
        )
        duplicates = DotNetProspectDuplicateClient(
            http,
            endpoint="/api/internal/prospects/duplicates:lookup",
            token_provider=provider,
            max_batch_size=10,
        )

        assert delivery._client is duplicates._client is http
        assert delivery._token_provider is duplicates._token_provider is provider
