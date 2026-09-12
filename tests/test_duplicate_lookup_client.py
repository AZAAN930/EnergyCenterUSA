"""Authoritative .NET duplicate lookup contract tests using mock HTTP only."""

from uuid import uuid4

import httpx
import pytest

from ecusa_lead_engine.delivery.duplicates import (
    AuthoritativeEmailLookup,
    DotNetProspectDuplicateClient,
    DuplicateLookupUnavailable,
)


class TokenProvider:
    def __init__(self) -> None:
        self.tokens = ["old-token", "fresh-token"]
        self.calls = 0
        self.invalidated: list[str] = []

    async def access_token(self) -> str:
        token = self.tokens[min(self.calls, 1)]
        self.calls += 1
        return token

    async def invalidate(self, token: str) -> None:
        self.invalidated.append(token)


def client(http: httpx.AsyncClient, provider: TokenProvider | None = None):
    return DotNetProspectDuplicateClient(
        http,
        endpoint="/api/internal/prospects/duplicates:lookup",
        token_provider=provider or TokenProvider(),
        max_batch_size=2,
    )


@pytest.mark.asyncio
async def test_combined_lookup_classifies_prospects_and_suppressions_in_one_request() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "matches": [
                    {
                        "normalizedEmail": "existing@example.com",
                        "exists": True,
                        "matchedRule": "normalized_email",
                        "matchTypes": ["existing_prospect"],
                    },
                    {
                        "normalizedEmail": "blocked@example.com",
                        "exists": True,
                        "matchedRule": "normalized_email",
                        "matchTypes": ["email_suppressed"],
                    },
                ]
            },
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        matches = await client(http).lookup_email_matches(
            ["existing@example.com", "blocked@example.com"]
        )

    assert matches == AuthoritativeEmailLookup(
        existing_emails=frozenset({"existing@example.com"}),
        suppressed_emails=frozenset({"blocked@example.com"}),
    )
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_lookup_is_authenticated_bounded_and_emits_timing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx.Request] = []
    events: list[tuple[str, dict[str, object]]] = []
    job_id = uuid4()
    candidate_id = uuid4()
    monkeypatch.setattr(
        "ecusa_lead_engine.delivery.duplicates.logger.info",
        lambda event, **values: events.append((event, values)),
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "matches": [
                    {
                        "normalizedEmail": "one@example.com",
                        "exists": True,
                        "matchedRule": "normalized_email",
                    },
                    {
                        "normalizedEmail": "two@example.com",
                        "exists": False,
                        "matchedRule": None,
                    },
                ]
            },
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        existing = await client(http).existing_emails(
            ["one@example.com", "two@example.com"],
            job_id=job_id,
            candidate_id=candidate_id,
            zip_code="43001",
        )

    assert existing == frozenset({"one@example.com"})
    assert requests[0].headers["Authorization"] == "Bearer old-token"
    assert requests[0].url.path == "/api/internal/prospects/duplicates:lookup"
    assert [event for event, _ in events] == [
        "DOTNET_DUPLICATE_CHECK_STARTED",
        "DOTNET_DUPLICATE_REQUEST",
        "DOTNET_DUPLICATE_CHECK_COMPLETED",
        "DOTNET_DUPLICATE_TIMING",
    ]
    request_shape = events[1][1]
    assert request_shape["job_id"] == str(job_id)
    assert request_shape["candidate_id"] == str(candidate_id)
    assert request_shape["email_count"] == 2
    assert request_shape["batch_mode"] is True
    assert all(str(value).startswith("sha256:") for value in request_shape["emails"])
    assert "one@example.com" not in str(request_shape["emails"])
    completed = next(
        values for event, values in events if event == "DOTNET_DUPLICATE_CHECK_COMPLETED"
    )
    assert completed["job_id"] == str(job_id)
    assert completed["candidate_id"] == str(candidate_id)
    assert completed["zip_code"] == "43001"
    assert completed["duplicate_found"] is True
    assert completed["http_status"] == 200
    assert float(completed["dotnet_duplicate_ms"]) >= 0


@pytest.mark.asyncio
async def test_single_email_request_logs_non_batch_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        "ecusa_lead_engine.delivery.duplicates.logger.info",
        lambda event, **values: events.append((event, values)),
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "matches": [
                    {
                        "normalizedEmail": "one@example.com",
                        "exists": False,
                        "matchedRule": None,
                    }
                ]
            },
            request=request,
        )

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        existing = await client(http).existing_emails(["one@example.com"])

    request_shape = next(values for event, values in events if event == "DOTNET_DUPLICATE_REQUEST")
    assert existing == frozenset()
    assert request_shape["email_count"] == 1
    assert request_shape["batch_mode"] is False


@pytest.mark.asyncio
async def test_lookup_reauthenticates_once_after_401() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            401 if len(requests) == 1 else 200,
            json={
                "matches": [
                    {
                        "normalizedEmail": "one@example.com",
                        "exists": False,
                        "matchedRule": None,
                    }
                ]
            },
            request=request,
        )

    provider = TokenProvider()
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        existing = await client(http, provider).existing_emails(["one@example.com"])

    assert existing == frozenset()

    assert provider.invalidated == ["old-token"]
    assert [request.headers["Authorization"] for request in requests] == [
        "Bearer old-token",
        "Bearer fresh-token",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"matches": []},
        {
            "matches": [
                {
                    "normalizedEmail": "unexpected@example.com",
                    "exists": False,
                    "matchedRule": None,
                }
            ]
        },
        {
            "matches": [
                {
                    "normalizedEmail": "one@example.com",
                    "exists": True,
                    "matchedRule": None,
                }
            ]
        },
        {
            "matches": [
                {
                    "normalizedEmail": "one@example.com",
                    "exists": False,
                    "matchedRule": None,
                },
                {
                    "normalizedEmail": "one@example.com",
                    "exists": False,
                    "matchedRule": None,
                },
            ]
        },
    ],
)
@pytest.mark.asyncio
async def test_incomplete_or_invalid_success_response_fails_closed(payload: object) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        with pytest.raises(DuplicateLookupUnavailable):
            await client(http).existing_emails(["one@example.com"])


@pytest.mark.parametrize("status", [400, 401, 403, 408, 429, 500, 503])
@pytest.mark.asyncio
async def test_any_non_success_status_fails_closed(status: int) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        with pytest.raises(DuplicateLookupUnavailable):
            await client(http).existing_emails(["one@example.com"])


@pytest.mark.asyncio
async def test_batch_larger_than_configured_limit_never_calls_network() -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, request=request)

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        with pytest.raises(ValueError, match="configured maximum"):
            await client(http).existing_emails(
                ["one@example.com", "two@example.com", "three@example.com"]
            )
    assert calls == 0


@pytest.mark.asyncio
async def test_transport_failure_emits_timing_and_preserves_failure_behavior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []
    job_id = uuid4()
    candidate_id = uuid4()

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unavailable", request=request)

    monkeypatch.setattr(
        "ecusa_lead_engine.delivery.duplicates.logger.warning",
        lambda event, **values: events.append((event, values)),
    )
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        with pytest.raises(DuplicateLookupUnavailable, match="ConnectError"):
            await client(http).existing_emails(
                ["one@example.com"],
                job_id=job_id,
                candidate_id=candidate_id,
                zip_code="43001",
            )

    failed = next(values for event, values in events if event == "DOTNET_DUPLICATE_CHECK_FAILED")
    assert failed["job_id"] == str(job_id)
    assert failed["candidate_id"] == str(candidate_id)
    assert failed["error_type"] == "ConnectError"
    assert float(failed["duration_ms"]) >= 0
