"""Focused branch and fallback classification tests for the active parity crawler."""

from uuid import UUID

import pytest

from ecusa_lead_engine.crawling.crawler import WebsiteCrawler, classify_fallback
from ecusa_lead_engine.crawling.robots import RobotsRules
from ecusa_lead_engine.models.crawling import BrowserFallbackReason, FetchedPage

CANDIDATE_ID = UUID("00000000-0000-0000-0000-000000000001")


@pytest.mark.asyncio
async def test_unusable_homepage_invokes_one_bounded_browser_attempt() -> None:
    calls: list[str] = []

    class Fetcher:
        async def fetch(self, url: str, *, starting_url: str) -> FetchedPage:
            calls.append(url)
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="text/html",
                body=b"<html><div id='root'></div></html>",
                attempts=1,
            )

    class Robots:
        async def load(self, url: str) -> RobotsRules:
            return RobotsRules(None, "bot")

    class Sitemaps:
        async def discover(self, start: str, declared: tuple[str, ...]) -> list[str]:
            return []

    class Browser:
        calls = 0

        async def render(
            self,
            url: str,
            *,
            starting_url: str,
            business_key: str | None = None,
        ) -> bytes:
            del url, starting_url, business_key
            self.calls += 1
            raise TimeoutError

    browser = Browser()
    crawler = WebsiteCrawler(  # type: ignore[arg-type]
        Fetcher(),
        Robots(),
        Sitemaps(),
        max_pages=25,
        page_concurrency=2,
        browser_renderer=browser,
    )
    result = await crawler.crawl(CANDIDATE_ID, "https://acmeplumbing.com")
    assert calls == ["https://acmeplumbing.com/"]
    assert browser.calls == 1
    assert result.browser_fallback_count == 1
    assert result.disposition.value == "failed"
    assert result.failure_reason == "fallback_failed"


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"<html><div id='root'></div></html>", BrowserFallbackReason.EMPTY_HTML_SHELL),
        (
            b"<html>Please enable JavaScript to continue</html>",
            BrowserFallbackReason.JAVASCRIPT_REQUIRED,
        ),
        (
            b"<html><body>Just a moment... cf-chl-</body></html>",
            BrowserFallbackReason.ANTI_BOT_INTERSTITIAL,
        ),
    ],
)
def test_fallback_classification_remains_available_for_retained_browser_components(
    body: bytes,
    reason: BrowserFallbackReason,
) -> None:
    assert classify_fallback(body, 0, [], []) is reason
