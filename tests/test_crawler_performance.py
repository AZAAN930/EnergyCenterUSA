"""Golden regression tests for the legacy n8n crawler control flow."""

import asyncio
from dataclasses import dataclass, field
from uuid import UUID

import pytest

from ecusa_lead_engine.crawling.crawler import WebsiteCrawler, direct_page_usable
from ecusa_lead_engine.crawling.errors import (
    BrowserFallbackExhaustedError,
    HttpStatusFetchError,
    TransientFetchError,
)
from ecusa_lead_engine.crawling.extraction import (
    CrawlUrlCandidate,
    extract_selected_page_email,
    link_priority,
    score_crawl_pages,
)
from ecusa_lead_engine.crawling.robots import RobotsRules
from ecusa_lead_engine.models.crawling import (
    BrowserFallbackReason,
    CrawlDisposition,
    CrawlStopReason,
    FetchedPage,
)
from ecusa_lead_engine.models.persistence import EmailClassification, EmailVerificationRecord

CANDIDATE_ID = UUID("00000000-0000-0000-0000-000000000001")
HOME = b"<html><body>Established local business information for customers."
USABLE = b"<html><body>" + b"Useful business information. " * 6


class TrackingFetcher:
    def __init__(self, pages: dict[str, bytes], events: list[str] | None = None) -> None:
        self.pages = pages
        self.calls: list[str] = []
        self.events = events
        self.active = 0
        self.peak = 0

    async def fetch(
        self,
        url: str,
        *,
        starting_url: str,
        metadata: bool = False,
    ) -> FetchedPage:
        self.calls.append(url)
        if self.events is not None:
            self.events.append("homepage" if len(self.calls) == 1 else f"page:{url}")
        if len(self.calls) > 1:
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0)
            self.active -= 1
        return FetchedPage(
            url=url,
            status_code=200,
            content_type="application/xml" if metadata else "text/html",
            body=self.pages.get(url, USABLE + b"</body></html>"),
            attempts=1,
        )


class TrackingRobots:
    def __init__(self, events: list[str] | None = None, declared: tuple[str, ...] = ()) -> None:
        self.calls = 0
        self.events = events
        self.declared = declared

    async def load(self, url: str) -> RobotsRules:
        self.calls += 1
        if self.events is not None:
            self.events.append("robots")
        return RobotsRules(None, "bot", self.declared)


class TrackingSitemaps:
    def __init__(self, urls: list[str], events: list[str] | None = None) -> None:
        self.urls = urls
        self.calls = 0
        self.events = events

    async def discover(self, start: str, declared: tuple[str, ...]) -> list[str]:
        self.calls += 1
        if self.events is not None:
            self.events.append("sitemap")
        return self.urls


class TrackingBrowser:
    def __init__(self, html: bytes) -> None:
        self.html = html
        self.calls: list[str] = []
        self.closed_businesses: list[str] = []

    async def render(
        self,
        url: str,
        *,
        starting_url: str,
        business_key: str | None = None,
    ) -> bytes:
        self.calls.append(url)
        return self.html

    async def close_business(self, business_key: str) -> None:
        self.closed_businesses.append(business_key)


@dataclass
class Verifier:
    outcomes: dict[str, EmailClassification]
    events: list[str] | None = None
    calls: list[str] = field(default_factory=list)

    async def __call__(self, email: str) -> EmailVerificationRecord:
        self.calls.append(email)
        if self.events is not None:
            self.events.append(f"dns:{email}")
        return EmailVerificationRecord(
            email=email,
            normalized_email=email,
            classification=self.outcomes[email],
            syntax_valid=True,
        )


def crawler(
    fetcher: TrackingFetcher,
    *,
    robots: TrackingRobots | None = None,
    sitemaps: TrackingSitemaps | None = None,
    verifier: Verifier | None = None,
    browser: TrackingBrowser | None = None,
    concurrency: int = 2,
    fast_path_timeout_seconds: float | None = None,
    site_timeout_seconds: float | None = None,
) -> WebsiteCrawler:
    return WebsiteCrawler(  # type: ignore[arg-type]
        fetcher,
        robots or TrackingRobots(),
        sitemaps or TrackingSitemaps([]),
        max_pages=12,
        page_concurrency=concurrency,
        first_tier_pages=4,
        second_tier_pages=12,
        early_verifier=verifier,
        browser_renderer=browser,
        fast_path_timeout_seconds=fast_path_timeout_seconds,
        site_timeout_seconds=site_timeout_seconds,
    )


@pytest.mark.asyncio
async def test_verified_homepage_email_prevents_deep_crawl() -> None:
    homepage = HOME + b" info@acmeplumbing.com <a href='/contact'>Contact</a></body></html>"
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": homepage})
    robots = TrackingRobots()
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/contact"])
    browser = TrackingBrowser(USABLE + b" sales@acmeplumbing.com</body></html>")
    verifier = Verifier({"info@acmeplumbing.com": EmailClassification.VERIFIED})

    result = await crawler(
        fetcher,
        robots=robots,
        sitemaps=sitemaps,
        verifier=verifier,
        browser=browser,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.calls == ["https://acmeplumbing.com/"]
    assert verifier.calls == ["info@acmeplumbing.com"]
    assert robots.calls == sitemaps.calls == 0
    assert browser.calls == []
    assert result.homepage_email_found
    assert result.selected_pages_processed == 0


@pytest.mark.asyncio
async def test_transient_homepage_failure_requests_bounded_browser_fallback() -> None:
    fetcher = TrackingFetcher({})

    async def fail(*args: object, **kwargs: object) -> FetchedPage:
        raise TransientFetchError("temporary direct HTTP failure")

    fetcher.fetch = fail  # type: ignore[method-assign]
    result = await crawler(fetcher).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.requires_browser_fallback
    assert result.fallback_reason is BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE


@pytest.mark.asyncio
async def test_homepage_checks_ranked_candidates_until_one_is_verified() -> None:
    homepage = HOME + b" first@acmeplumbing.com second@acmeplumbing.com</body></html>"
    verifier = Verifier(
        {
            "first@acmeplumbing.com": EmailClassification.REJECTED,
            "second@acmeplumbing.com": EmailClassification.VERIFIED,
        }
    )
    result = await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": homepage}), verifier=verifier
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert verifier.calls == ["first@acmeplumbing.com", "second@acmeplumbing.com"]
    assert [item.normalized_email for item in result.emails_found] == [
        "second@acmeplumbing.com",
        "first@acmeplumbing.com",
    ]
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL


@pytest.mark.asyncio
async def test_unverified_homepage_email_continues_to_sitemap_deep_crawl() -> None:
    homepage = HOME + b" first@acmeplumbing.com <a href='/contact'>Contact</a></body></html>"
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": homepage})
    robots = TrackingRobots()
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/team"])
    verifier = Verifier({"first@acmeplumbing.com": EmailClassification.UNCERTAIN})

    result = await crawler(
        fetcher,
        robots=robots,
        sitemaps=sitemaps,
        verifier=verifier,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert robots.calls == sitemaps.calls == 1
    assert result.selected_pages_processed == 2


@pytest.mark.asyncio
async def test_dns_rejected_homepage_email_continues_to_sitemap_deep_crawl() -> None:
    homepage = HOME + b" invalid@acmeplumbing.com <a href='/contact'>Contact</a></body></html>"
    robots = TrackingRobots()
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/team"])
    verifier = Verifier({"invalid@acmeplumbing.com": EmailClassification.REJECTED})

    await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": homepage}),
        robots=robots,
        sitemaps=sitemaps,
        verifier=verifier,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert verifier.calls == ["invalid@acmeplumbing.com"]
    assert robots.calls == sitemaps.calls == 1


@pytest.mark.asyncio
async def test_junk_homepage_email_continues_to_sitemap_deep_crawl() -> None:
    homepage = HOME + b" test@example.com</body></html>"
    robots = TrackingRobots()
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/team"])

    await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": homepage}),
        robots=robots,
        sitemaps=sitemaps,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert robots.calls == sitemaps.calls == 1


@pytest.mark.asyncio
async def test_no_homepage_email_continues_to_sitemap_deep_crawl() -> None:
    homepage = HOME + b"</body></html>"
    robots = TrackingRobots()
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/team"])

    await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": homepage}),
        robots=robots,
        sitemaps=sitemaps,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert robots.calls == sitemaps.calls == 1


@pytest.mark.asyncio
async def test_homepage_prefers_own_domain_but_otherwise_preserves_order() -> None:
    homepage = HOME + b" owner@gmail.com sales@acmeplumbing.com office@yahoo.com</body></html>"
    verifier = Verifier({"sales@acmeplumbing.com": EmailClassification.VERIFIED})
    result = await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": homepage}), verifier=verifier
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")
    assert verifier.calls == ["sales@acmeplumbing.com"]
    assert result.email_source == "homepage"
    assert result.email_source_score == 1000


@pytest.mark.asyncio
async def test_first_tier_verifies_before_sitemap_discovery() -> None:
    events: list[str] = []
    homepage = (
        HOME
        + b"<a href='/product'>Product</a>"
        + b"<a href='/about'>About</a>"
        + b"<a href='/contact'>Contact</a></body></html>"
    )
    contact = USABLE + b'<a href="mailto:sales@acmeplumbing.com">Email</a></body></html>'
    about = USABLE + b" owner@acmeplumbing.com</body></html>"
    fetcher = TrackingFetcher(
        {
            "https://acmeplumbing.com/": homepage,
            "https://acmeplumbing.com/contact": contact,
            "https://acmeplumbing.com/about": about,
        },
        events,
    )
    verifier = Verifier({"sales@acmeplumbing.com": EmailClassification.VERIFIED}, events)
    result = await crawler(
        fetcher,
        robots=TrackingRobots(events),
        sitemaps=TrackingSitemaps(["https://acmeplumbing.com/about"], events),
        verifier=verifier,
        concurrency=1,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert events == [
        "homepage",
        "page:https://acmeplumbing.com/contact",
        "dns:sales@acmeplumbing.com",
    ]
    assert result.email_source == "selected_page"
    assert result.selected_pages_processed == 1
    assert verifier.calls == ["sales@acmeplumbing.com"]


def test_exact_page_scoring_and_limit() -> None:
    assert link_priority("https://business.com/contact") > link_priority(
        "https://business.com/services"
    )
    assert link_priority("https://business.com/services") > link_priority(
        "https://business.com/product"
    )
    assert (
        link_priority("https://business.com/contact", homepage_derived=True)
        - link_priority("https://business.com/contact")
        == 20
    )
    assert link_priority("https://business.com/privacy") == -1
    pages = [CrawlUrlCandidate(f"https://business.com/page-{index}") for index in range(30)]
    assert len(score_crawl_pages(pages)) == 25


def test_selected_page_mailto_precedes_body_regex() -> None:
    body = (
        USABLE
        + b' body@acmeplumbing.com <a href="mailto:mail@acmeplumbing.com;two@example.net?x=1">'
        + b"Email</a></body></html>"
    )
    result = extract_selected_page_email(
        body,
        "https://acmeplumbing.com/contact",
        "https://acmeplumbing.com",
        100,
    )
    assert result is not None
    assert result.normalized_email == "mail@acmeplumbing.com"


@pytest.mark.asyncio
async def test_browser_runs_only_for_unusable_selected_page() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"
    unusable = b"<html><body>Just a moment...</body></html>"
    rendered = USABLE + b" browser@acmeplumbing.com</body></html>"
    browser = TrackingBrowser(rendered)
    verifier = Verifier({"browser@acmeplumbing.com": EmailClassification.VERIFIED})
    result = await crawler(
        TrackingFetcher(
            {
                "https://acmeplumbing.com/": homepage,
                "https://acmeplumbing.com/contact": unusable,
            }
        ),
        verifier=verifier,
        browser=browser,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")
    assert browser.calls == ["https://acmeplumbing.com/contact"]
    assert browser.closed_businesses == [str(CANDIDATE_ID)]
    assert result.browser_fallback_count == 1


@pytest.mark.asyncio
async def test_exhausted_scrapling_browser_attempt_is_not_repeated() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"

    class ExhaustedFetcher(TrackingFetcher):
        async def fetch(self, url, *, starting_url, metadata=False):
            if url == "https://acmeplumbing.com/":
                return await super().fetch(url, starting_url=starting_url, metadata=metadata)
            self.calls.append(url)
            raise BrowserFallbackExhaustedError("direct_http_unavailable", 20.0)

    browser = TrackingBrowser(USABLE + b" ignored@acmeplumbing.com</body></html>")
    result = await crawler(
        ExhaustedFetcher({"https://acmeplumbing.com/": homepage}),
        browser=browser,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert browser.calls == []
    assert result.browser_fallback_count == 1


def test_direct_page_usability_is_exact() -> None:
    assert direct_page_usable(200, USABLE + b"</body></html>")
    assert not direct_page_usable(200, b"<html>short</html>")
    assert not direct_page_usable(200, USABLE + b" cf-chl- </body></html>")
    assert not direct_page_usable(404, USABLE + b"</body></html>")


@pytest.mark.asyncio
async def test_selected_page_concurrency_never_exceeds_two() -> None:
    links = b"".join(
        f"<a href='/locations/location-{index}'>Location</a>".encode() for index in range(4)
    )
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": HOME + links + b"</body></html>"})
    await crawler(fetcher, concurrency=2).crawl(CANDIDATE_ID, "https://acmeplumbing.com")
    assert fetcher.peak == 2


@pytest.mark.asyncio
async def test_selected_page_concurrency_supports_bounded_three() -> None:
    links = b"".join(
        f"<a href='/locations/location-{index}'>Location</a>".encode() for index in range(6)
    )
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": HOME + links + b"</body></html>"})

    await crawler(fetcher, concurrency=3).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.peak == 3


@pytest.mark.asyncio
async def test_selected_page_concurrency_is_hard_capped_at_three() -> None:
    links = b"".join(
        f"<a href='/locations/location-{index}'>Location</a>".encode() for index in range(6)
    )
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": HOME + links + b"</body></html>"})

    await crawler(fetcher, concurrency=4).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.peak == 3


@pytest.mark.asyncio
async def test_selected_page_pool_refills_when_one_slot_becomes_free() -> None:
    sitemap_urls = [f"https://acmeplumbing.com/locations/location-{index}" for index in range(3)]
    slow_release = asyncio.Event()
    third_started = asyncio.Event()

    class RollingFetcher(TrackingFetcher):
        async def fetch(self, url, *, starting_url, metadata=False):
            if url == "https://acmeplumbing.com/":
                return await super().fetch(url, starting_url=starting_url, metadata=metadata)
            self.calls.append(url)
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                if url == sitemap_urls[0]:
                    await slow_release.wait()
                if url == sitemap_urls[2]:
                    third_started.set()
                await asyncio.sleep(0)
                return FetchedPage(
                    url=url,
                    status_code=200,
                    content_type="text/html",
                    body=USABLE + b"</body></html>",
                    attempts=1,
                )
            finally:
                self.active -= 1

    fetcher = RollingFetcher({"https://acmeplumbing.com/": HOME + b"</body></html>"})
    crawl = asyncio.create_task(
        crawler(fetcher, sitemaps=TrackingSitemaps(sitemap_urls)).crawl(
            CANDIDATE_ID,
            "https://acmeplumbing.com",
        )
    )

    await asyncio.wait_for(third_started.wait(), timeout=1)
    assert not slow_release.is_set()
    assert fetcher.peak == 2
    slow_release.set()
    await crawl


@pytest.mark.asyncio
async def test_verified_page_cancels_active_peer_and_does_not_start_more() -> None:
    sitemap_urls = [f"https://acmeplumbing.com/staff/member-{index}" for index in range(5)]
    peer_started = asyncio.Event()
    peer_cancelled = asyncio.Event()

    class CancellingFetcher(TrackingFetcher):
        async def fetch(self, url, *, starting_url, metadata=False):
            if url == "https://acmeplumbing.com/":
                return await super().fetch(url, starting_url=starting_url, metadata=metadata)
            self.calls.append(url)
            if url == sitemap_urls[1]:
                peer_started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    peer_cancelled.set()
            await peer_started.wait()
            return FetchedPage(
                url=url,
                status_code=200,
                content_type="text/html",
                body=USABLE + b" sales@acmeplumbing.com</body></html>",
                attempts=1,
            )

    fetcher = CancellingFetcher({"https://acmeplumbing.com/": HOME + b"</body></html>"})
    result = await crawler(
        fetcher,
        sitemaps=TrackingSitemaps(sitemap_urls),
        verifier=Verifier({"sales@acmeplumbing.com": EmailClassification.VERIFIED}),
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.calls == ["https://acmeplumbing.com/", *sitemap_urls[:2]]
    assert peer_cancelled.is_set()
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL


@pytest.mark.asyncio
async def test_twenty_five_generic_links_do_not_precede_high_confidence_contact() -> None:
    generic = b"".join(f"<a href='/product-{index}'>Product</a>".encode() for index in range(25))
    homepage = HOME + generic + b"<a href='/contact'>Contact</a></body></html>"
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": homepage})

    result = await crawler(fetcher).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.selected_pages_processed == 1
    assert result.selected_page_count == 1
    assert fetcher.calls == [
        "https://acmeplumbing.com/",
        "https://acmeplumbing.com/contact",
    ]


@pytest.mark.asyncio
async def test_twenty_five_high_confidence_links_respect_selected_page_cap() -> None:
    sitemap_urls = [f"https://acmeplumbing.com/locations/location-{index}" for index in range(25)]
    fetcher = TrackingFetcher({"https://acmeplumbing.com/": HOME + b"</body></html>"})

    result = await crawler(
        fetcher,
        sitemaps=TrackingSitemaps(sitemap_urls),
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.selected_page_count == 12
    assert result.selected_pages_processed == 12
    assert len(fetcher.calls) == 13


@pytest.mark.asyncio
async def test_verified_email_on_third_page_stops_remaining_pages() -> None:
    sitemap_urls = [f"https://acmeplumbing.com/team/member-{index}" for index in range(10)]
    page_three = sitemap_urls[2]
    fetcher = TrackingFetcher(
        {
            "https://acmeplumbing.com/": HOME + b"</body></html>",
            page_three: USABLE + b" sales@acmeplumbing.com</body></html>",
        }
    )
    verifier = Verifier({"sales@acmeplumbing.com": EmailClassification.VERIFIED})

    result = await crawler(
        fetcher,
        sitemaps=TrackingSitemaps(sitemap_urls),
        verifier=verifier,
        concurrency=1,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.calls == ["https://acmeplumbing.com/", *sitemap_urls[:3]]
    assert result.selected_pages_processed == 3
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL


@pytest.mark.asyncio
async def test_total_site_deadline_cancels_active_pages_and_stops_scheduling() -> None:
    cancelled = asyncio.Event()
    sitemap_urls = [f"https://acmeplumbing.com/contact/slow-{index}" for index in range(6)]

    class SlowSelectedFetcher(TrackingFetcher):
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            if self.calls:
                self.calls.append(url)
                try:
                    await asyncio.sleep(1)
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            return await super().fetch(url, starting_url=starting_url, metadata=metadata)

    fetcher = SlowSelectedFetcher({"https://acmeplumbing.com/": HOME + b"</body></html>"})
    result = await crawler(
        fetcher,
        sitemaps=TrackingSitemaps(sitemap_urls),
        site_timeout_seconds=0.02,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.site_budget_exhausted is True
    assert result.early_stop_reason is CrawlStopReason.SITE_BUDGET_EXHAUSTED
    assert result.verified_early_stop is False
    assert cancelled.is_set()
    assert len(fetcher.calls) <= 3


@pytest.mark.asyncio
async def test_fast_path_budget_cancels_slow_high_confidence_pages() -> None:
    cancelled = asyncio.Event()
    homepage = HOME + b"<a href='/contact'>Contact</a><a href='/about'>About</a></body></html>"

    class SlowFastPathFetcher(TrackingFetcher):
        async def fetch(self, url, *, starting_url, metadata=False):
            if url == "https://acmeplumbing.com/":
                return await super().fetch(url, starting_url=starting_url, metadata=metadata)
            self.calls.append(url)
            try:
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            raise AssertionError("fast-path timeout did not cancel the request")

    result = await crawler(
        SlowFastPathFetcher({"https://acmeplumbing.com/": homepage}),
        fast_path_timeout_seconds=0.02,
        site_timeout_seconds=1,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.early_stop_reason is CrawlStopReason.FAST_PATH_BUDGET_EXHAUSTED
    assert cancelled.is_set()
    assert result.selected_page_count == 2


@pytest.mark.asyncio
async def test_healthy_partial_fast_wave_expands_to_sitemap_with_remaining_site_budget() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a><a href='/about'>About</a></body></html>"
    sitemap_email = USABLE + b" deep@acmeplumbing.com</body></html>"

    class PartialFastPathFetcher(TrackingFetcher):
        async def fetch(self, url, *, starting_url, metadata=False):
            if url == "https://acmeplumbing.com/about":
                self.calls.append(url)
                await asyncio.sleep(1)
                raise AssertionError("fast-path deadline did not cancel the slow page")
            return await super().fetch(url, starting_url=starting_url, metadata=metadata)

    fetcher = PartialFastPathFetcher(
        {
            "https://acmeplumbing.com/": homepage,
            "https://acmeplumbing.com/contact": USABLE,
            "https://acmeplumbing.com/team": sitemap_email,
        }
    )
    verifier = Verifier({"deep@acmeplumbing.com": EmailClassification.VERIFIED})

    result = await crawler(
        fetcher,
        sitemaps=TrackingSitemaps(["https://acmeplumbing.com/team"]),
        verifier=verifier,
        concurrency=1,
        fast_path_timeout_seconds=0.02,
        site_timeout_seconds=0.5,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert fetcher.calls == [
        "https://acmeplumbing.com/",
        "https://acmeplumbing.com/contact",
        "https://acmeplumbing.com/about",
        "https://acmeplumbing.com/team",
    ]
    assert verifier.calls == ["deep@acmeplumbing.com"]
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL
    assert result.selected_pages_processed == 2


@pytest.mark.asyncio
async def test_fast_path_budget_does_not_cancel_verification_from_completed_page() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"
    contact = USABLE + b" verified@acmeplumbing.com</body></html>"

    class SlowVerifier(Verifier):
        async def __call__(self, email: str) -> EmailVerificationRecord:
            await asyncio.sleep(0.06)
            return await super().__call__(email)

    verifier = SlowVerifier({"verified@acmeplumbing.com": EmailClassification.VERIFIED})
    result = await crawler(
        TrackingFetcher(
            {
                "https://acmeplumbing.com/": homepage,
                "https://acmeplumbing.com/contact": contact,
            }
        ),
        verifier=verifier,
        fast_path_timeout_seconds=0.05,
        site_timeout_seconds=1,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert verifier.calls == ["verified@acmeplumbing.com"]
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL
    assert result.verified_early_stop is True


@pytest.mark.asyncio
async def test_failed_first_tier_does_not_expand_into_sitemap_work() -> None:
    class FailingSelectedFetcher(TrackingFetcher):
        async def fetch(
            self,
            url: str,
            *,
            starting_url: str,
            metadata: bool = False,
        ) -> FetchedPage:
            if self.calls:
                self.calls.append(url)
                raise HttpStatusFetchError(404)
            return await super().fetch(url, starting_url=starting_url, metadata=metadata)

    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"
    fetcher = FailingSelectedFetcher({"https://acmeplumbing.com/": homepage})
    sitemaps = TrackingSitemaps(["https://acmeplumbing.com/about"])

    result = await crawler(fetcher, sitemaps=sitemaps).crawl(
        CANDIDATE_ID,
        "https://acmeplumbing.com",
    )

    assert result.selected_pages_processed == 1
    assert sitemaps.calls == 0


@pytest.mark.asyncio
async def test_target_or_cancellation_check_stops_before_deep_requests() -> None:
    fetcher = TrackingFetcher(
        {"https://acmeplumbing.com/": HOME + b"<a href='/contact'>Contact</a></body></html>"}
    )

    async def stopped() -> bool:
        return False

    result = await crawler(fetcher).crawl(
        CANDIDATE_ID,
        "https://acmeplumbing.com",
        continue_work=stopped,
    )
    assert fetcher.calls == ["https://acmeplumbing.com/"]
    assert result.early_stop_reason is CrawlStopReason.PIPELINE_STOPPED
    assert result.disposition is CrawlDisposition.NO_EMAIL_FOUND


@pytest.mark.asyncio
async def test_forbidden_homepage_routes_to_typed_browser_fallback() -> None:
    class ForbiddenFetcher:
        async def fetch(self, url: str, *, starting_url: str) -> FetchedPage:
            raise HttpStatusFetchError(403)

    result = await crawler(ForbiddenFetcher()).crawl(  # type: ignore[arg-type]
        CANDIDATE_ID,
        "https://acmeplumbing.com",
    )

    assert result.disposition is CrawlDisposition.REQUIRES_BROWSER
    assert result.requires_browser_fallback
    assert result.fallback_reason is BrowserFallbackReason.HTTP_FORBIDDEN
    assert result.pages_succeeded == 0


@pytest.mark.asyncio
async def test_forbidden_homepage_executes_configured_fallback_and_verifies_email() -> None:
    class ForbiddenFetcher(TrackingFetcher):
        async def fetch(self, url: str, *, starting_url: str) -> FetchedPage:
            del url, starting_url
            raise HttpStatusFetchError(403)

    browser = TrackingBrowser(USABLE + b" contact@acmeplumbing.com</body></html>")
    verifier = Verifier({"contact@acmeplumbing.com": EmailClassification.VERIFIED})

    result = await crawler(
        ForbiddenFetcher({}),
        browser=browser,
        verifier=verifier,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert browser.calls == ["https://acmeplumbing.com/"]
    assert verifier.calls == ["contact@acmeplumbing.com"]
    assert result.disposition is CrawlDisposition.EMAIL_FOUND
    assert result.fallback_required is True
    assert result.fallback_attempted is True
    assert result.fallback_email_count == 1


@pytest.mark.asyncio
async def test_anti_bot_email_is_untrusted_and_failed_fallback_is_definitive() -> None:
    challenge = b"<html><body>Just a moment... cf-chl- support@cloudflare.com</body></html>"
    browser = TrackingBrowser(challenge)
    verifier = Verifier({"support@cloudflare.com": EmailClassification.VERIFIED})

    result = await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": challenge}),
        browser=browser,
        verifier=verifier,
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert verifier.calls == []
    assert result.disposition is CrawlDisposition.FAILED
    assert result.early_stop_reason is CrawlStopReason.FALLBACK_EXHAUSTED
    assert result.failure_reason == "fallback_unusable"
    assert result.requires_browser_fallback is False


@pytest.mark.asyncio
async def test_empty_shell_fallback_failure_is_definitive() -> None:
    class FailingBrowser(TrackingBrowser):
        async def render(self, *args: object, **kwargs: object) -> bytes:
            del args, kwargs
            raise TimeoutError

    result = await crawler(
        TrackingFetcher({"https://acmeplumbing.com/": b"<html><div id='root'></div></html>"}),
        browser=FailingBrowser(b""),
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert result.disposition is CrawlDisposition.FAILED
    assert result.fallback_attempted is True
    assert result.failure_reason == "fallback_failed"
    assert result.requires_browser_fallback is False


@pytest.mark.asyncio
async def test_selected_page_merges_trusted_static_and_browser_emails() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"
    short_contact = b"<html><body>static@acmeplumbing.com</body></html>"
    fetcher = TrackingFetcher(
        {
            "https://acmeplumbing.com/": homepage,
            "https://acmeplumbing.com/contact": short_contact,
        }
    )
    browser = TrackingBrowser(
        USABLE + b" static@acmeplumbing.com browser@acmeplumbing.com</body></html>"
    )

    result = await crawler(fetcher, browser=browser).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert {item.normalized_email for item in result.emails_found} == {
        "static@acmeplumbing.com",
        "browser@acmeplumbing.com",
    }
    assert (
        sum(item.normalized_email == "static@acmeplumbing.com" for item in result.emails_found) == 1
    )


@pytest.mark.asyncio
async def test_selected_page_preserves_trusted_static_email_when_fallback_fails() -> None:
    homepage = HOME + b"<a href='/contact'>Contact</a></body></html>"
    short_contact = b"<html><body>static@acmeplumbing.com</body></html>"

    class FailingBrowser(TrackingBrowser):
        async def render(self, *args: object, **kwargs: object) -> bytes:
            del args, kwargs
            raise TimeoutError

    result = await crawler(
        TrackingFetcher(
            {
                "https://acmeplumbing.com/": homepage,
                "https://acmeplumbing.com/contact": short_contact,
            }
        ),
        browser=FailingBrowser(b""),
    ).crawl(CANDIDATE_ID, "https://acmeplumbing.com")

    assert [item.normalized_email for item in result.emails_found] == ["static@acmeplumbing.com"]
