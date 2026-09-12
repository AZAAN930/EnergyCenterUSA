"""Tests for deterministic robots and bounded sitemap behavior."""

import asyncio
from uuid import UUID

import pytest

from ecusa_lead_engine.crawling.errors import PermanentFetchError
from ecusa_lead_engine.crawling.robots import RobotsPolicy, RobotsRules
from ecusa_lead_engine.crawling.sitemaps import SitemapDiscovery
from ecusa_lead_engine.models.crawling import FetchedPage


def test_robot_parser_allow_disallow_sitemap_and_delay() -> None:
    from urllib.robotparser import RobotFileParser

    parser = RobotFileParser()
    parser.parse(
        [
            "User-agent: ECUSALeadEngine",
            "Disallow: /private",
            "Allow: /",
            "Crawl-delay: 2",
            "Sitemap: https://example.com/sitemap.xml",
        ]
    )
    rules = RobotsRules(
        parser,
        "ECUSALeadEngine",
        tuple(parser.site_maps() or ()),
        float(parser.crawl_delay("ECUSALeadEngine") or 0),
    )
    assert rules.allows("https://example.com/contact")
    assert not rules.allows("https://example.com/private/page")
    assert rules.sitemap_urls == ("https://example.com/sitemap.xml",)
    assert rules.delay_seconds == 2


@pytest.mark.asyncio
async def test_missing_robots_means_no_explicit_restriction() -> None:
    class MissingFetcher:
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            raise PermanentFetchError("non-retryable HTTP status 404")

    policy = RobotsPolicy(MissingFetcher(), "ECUSALeadEngine")  # type: ignore[arg-type]
    rules = await policy.load("https://example.com/")

    assert rules.allows("https://example.com/contact")
    assert rules.sitemap_urls == ()


def test_legacy_parity_uses_robots_for_sitemaps_not_disallow_filtering() -> None:
    from ecusa_lead_engine.crawling.crawler import WebsiteCrawler
    from ecusa_lead_engine.models.crawling import CrawlDisposition

    class Robots:
        async def load(self, url: str) -> RobotsRules:
            class Deny:
                def can_fetch(self, user_agent: str, target: str) -> bool:
                    return False

            return RobotsRules(Deny(), "bot")  # type: ignore[arg-type]

    class Fetcher:
        async def fetch(self, url: str, *, starting_url: str) -> FetchedPage:
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="text/html",
                body=b"<html><body>Useful company homepage content for visitors.</body></html>",
                attempts=1,
            )

    class Sitemaps:
        async def discover(self, start: str, declared: tuple[str, ...]) -> list[str]:
            return ["https://example.com/contact"]

    crawler = WebsiteCrawler(  # type: ignore[arg-type]
        Fetcher(), Robots(), Sitemaps(), max_pages=2, page_concurrency=1
    )
    result = asyncio.run(
        crawler.crawl(UUID("00000000-0000-0000-0000-000000000001"), "https://example.com")
    )
    assert result.disposition is CrawlDisposition.NO_EMAIL_FOUND
    assert not result.requires_browser_fallback
    assert result.pages_attempted == 2
    assert result.robots_blocked_count == 0


@pytest.mark.asyncio
async def test_no_declared_sitemap_probes_exactly_two_legacy_fallbacks() -> None:
    calls: list[str] = []

    class Fetcher:
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            calls.append(url)
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="application/xml",
                body=b"<urlset></urlset>",
                attempts=1,
            )

    discovery = SitemapDiscovery(  # type: ignore[arg-type]
        Fetcher(), max_files=5, max_urls=20, max_depth=2
    )
    await discovery.discover("https://example.com/", ())
    assert calls == [
        "https://example.com/sitemap.xml",
        "https://example.com/sitemap_index.xml",
    ]


@pytest.mark.asyncio
async def test_sitemap_index_depth_file_and_url_limits_are_bounded() -> None:
    class Fetcher:
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            if url.endswith("sitemap.xml"):
                body = (
                    b"<sitemapindex><sitemap><loc>https://example.com/child.xml"
                    b"</loc></sitemap></sitemapindex>"
                )
            else:
                body = (
                    b"<urlset><url><loc>https://example.com/contact</loc></url>"
                    b"<url><loc>https://external.example/about</loc></url></urlset>"
                )
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="application/xml",
                body=body,
                attempts=1,
            )

    discovery = SitemapDiscovery(  # type: ignore[arg-type]
        Fetcher(), max_files=2, max_urls=1, max_depth=1
    )
    urls = await discovery.discover("https://example.com/", ())
    assert urls == ["https://example.com/contact"]


@pytest.mark.asyncio
async def test_sitemap_assets_are_removed_before_the_page_frontier() -> None:
    class Fetcher:
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="application/xml",
                body=(
                    b"<urlset><url><loc>https://example.com/contact</loc></url>"
                    b"<url><loc>https://example.com/gallery.webp</loc></url>"
                    b"<url><loc>https://example.com/brochure.pdf</loc></url></urlset>"
                ),
                attempts=1,
            )

    discovery = SitemapDiscovery(  # type: ignore[arg-type]
        Fetcher(), max_files=1, max_urls=20, max_depth=1
    )
    assert await discovery.discover("https://example.com/", ()) == ["https://example.com/contact"]


@pytest.mark.asyncio
async def test_declared_sitemap_index_fetches_only_one_level_of_child_urlsets() -> None:
    calls: list[str] = []

    class Fetcher:
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            calls.append(url)
            if url.endswith("top.xml"):
                body = (
                    b"<sitemapindex><sitemap><loc>https://example.com/child.xml</loc>"
                    b"</sitemap></sitemapindex>"
                )
            else:
                body = b"<urlset><url><loc>https://example.com/contact</loc></url></urlset>"
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="application/xml",
                body=body,
                attempts=1,
            )

    discovery = SitemapDiscovery(  # type: ignore[arg-type]
        Fetcher(), max_files=5, max_urls=20, max_depth=2
    )
    pages = await discovery.discover("https://example.com/", ("https://example.com/top.xml",))
    assert calls == ["https://example.com/top.xml", "https://example.com/child.xml"]
    assert pages == ["https://example.com/contact"]
