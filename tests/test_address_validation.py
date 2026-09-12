"""Deterministic tests for conservative missing-ZIP recovery."""

import httpx

from ecusa_lead_engine.providers.address_validation import (
    GoogleAddressValidator,
    is_complete_street_address,
)


class Recorder:
    def __init__(self) -> None:
        self.calls = 0

    async def record_request(self) -> int:
        self.calls += 1
        return self.calls


async def test_complete_address_returns_authoritative_five_digit_zip() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1:validateAddress"
        assert request.headers["X-Goog-Api-Key"] == "test-key"
        return httpx.Response(
            200,
            json={
                "result": {
                    "verdict": {
                        "addressComplete": True,
                        "hasUnconfirmedComponents": False,
                    },
                    "address": {"postalAddress": {"postalCode": "43001-1234"}},
                }
            },
        )

    recorder = Recorder()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await GoogleAddressValidator(client, api_key="test-key").postal_code(
            "1 Main St, Columbus, OH", recorder
        )

    assert result == "43001"
    assert recorder.calls == 1


async def test_incomplete_or_unconfirmed_address_is_never_accepted() -> None:
    recorder = Recorder()
    async with httpx.AsyncClient() as client:
        validator = GoogleAddressValidator(client, api_key="test-key")
        assert await validator.postal_code("Columbus, OH", recorder) is None
    assert recorder.calls == 0
    assert not is_complete_street_address("Columbus, OH")
    assert is_complete_street_address("1 Main St, Columbus, OH")


async def test_unconfirmed_google_result_is_rejected() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "result": {
                    "verdict": {
                        "addressComplete": True,
                        "hasUnconfirmedComponents": True,
                    },
                    "address": {"postalAddress": {"postalCode": "43001"}},
                }
            },
        )

    recorder = Recorder()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await GoogleAddressValidator(client, api_key="test-key").postal_code(
            "1 Main St, Columbus, OH", recorder
        )
    assert result is None
