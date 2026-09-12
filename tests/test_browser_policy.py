"""Phase 8 request-policy tests without launching Chromium."""

import pytest

from ecusa_lead_engine.crawling.browser_policy import BrowserRequestPolicy
from ecusa_lead_engine.crawling.errors import UnsafeUrlError


async def public_resolver(hostname: str) -> set[str]:
    return {"93.184.216.34"}


class FakeRequest:
    def __init__(self, url: str, resource_type: str, navigation: bool = False) -> None:
        self.url = url
        self.resource_type = resource_type
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FakeRoute:
    def __init__(self) -> None:
        self.action: str | None = None

    async def abort(self, *, error_code: str) -> None:
        self.action = f"abort:{error_code}"

    async def continue_(self) -> None:
        self.action = "continue"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fc00::1]/",
    ],
)
async def test_top_level_ssrf_targets_are_rejected(url: str) -> None:
    policy = BrowserRequestPolicy("https://example.com", public_resolver)
    with pytest.raises(UnsafeUrlError):
        await policy.validate_top_level(url)


@pytest.mark.asyncio
@pytest.mark.parametrize("resource_type", ["image", "media", "font"])
async def test_route_blocks_heavy_and_unsafe_requests_but_allows_public_cdn(
    resource_type: str,
) -> None:
    policy = BrowserRequestPolicy("https://example.com", public_resolver)

    image_route = FakeRoute()
    await policy.handle(  # type: ignore[arg-type]
        image_route,
        FakeRequest("https://example.com/asset", resource_type),
    )
    assert image_route.action == "abort:blockedbyclient"

    private_route = FakeRoute()
    await policy.handle(  # type: ignore[arg-type]
        private_route,
        FakeRequest("http://192.168.1.1/api", "fetch"),
    )
    assert private_route.action == "abort:blockedbyclient"

    cdn_route = FakeRoute()
    await policy.handle(  # type: ignore[arg-type]
        cdn_route,
        FakeRequest("https://cdn.example.net/app.js", "script"),
    )
    assert cdn_route.action == "continue"


@pytest.mark.asyncio
async def test_external_navigation_is_blocked_but_www_equivalent_is_allowed() -> None:
    policy = BrowserRequestPolicy("https://example.com", public_resolver)
    external = FakeRoute()
    await policy.handle(  # type: ignore[arg-type]
        external,
        FakeRequest("https://external.example/page", "document", True),
    )
    canonical = FakeRoute()
    await policy.handle(  # type: ignore[arg-type]
        canonical,
        FakeRequest("https://www.example.com/contact", "document", True),
    )
    assert external.action == "abort:blockedbyclient"
    assert canonical.action == "continue"
