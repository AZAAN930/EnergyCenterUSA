"""Bounded adaptive website crawling with immediate email verification."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import structlog
from lxml.etree import ParserError

from ecusa_lead_engine.crawling.errors import (
    BrowserFallbackExhaustedError,
    CrawlError,
    HttpStatusFetchError,
    TransientFetchError,
    UnsafeUrlError,
)
from ecusa_lead_engine.crawling.extraction import (
    CrawlUrlCandidate,
    extract_homepage,
    extract_selected_page_emails,
    link_priority,
    rank_emails,
    score_crawl_pages,
)
from ecusa_lead_engine.crawling.fetcher import WebsiteFetchAdapter
from ecusa_lead_engine.crawling.robots import RobotsPolicy
from ecusa_lead_engine.crawling.sitemaps import SitemapDiscovery
from ecusa_lead_engine.crawling.urls import (
    is_crawlable_page_url,
    normalize_url,
    same_business_host,
)
from ecusa_lead_engine.models.crawling import (
    BrowserFallbackReason,
    CrawlDisposition,
    CrawlStage,
    CrawlStopReason,
    FetchedPage,
    PageEvidence,
    WebsiteCrawlResult,
)
from ecusa_lead_engine.models.persistence import (
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
)

EarlyEmailVerifier = Callable[[str], Awaitable[EmailVerificationRecord]]
ContinueWork = Callable[[], Awaitable[bool]]
UNUSABLE_MARKERS = (
    b"enable javascript and cookies to continue",
    b"cf-chl-",
    b"just a moment...",
)
logger = structlog.get_logger(__name__)


class SelectedPageRenderer(Protocol):
    async def render(
        self,
        url: str,
        *,
        starting_url: str,
        business_key: str | None = None,
    ) -> bytes: ...

    async def close_business(self, business_key: str) -> None: ...


@dataclass(slots=True)
class _CrawlProgress:
    verification_evidence: list[EmailVerificationRecord] = field(default_factory=list)
    pages_planned: int = 1
    pages_attempted: int = 1
    pages_succeeded: int = 1
    errors: int = 0
    stage: CrawlStage = CrawlStage.HOMEPAGE
    homepage_fetch_ms: float = 0
    homepage_finished_at: float | None = None
    homepage_to_verification_ms: float | None = None
    verification_ms: float = 0
    selected_page_count: int = 0
    selected_pages_processed: int = 0
    browser_fallback_count: int = 0
    browser_fallback_ms: float = 0
    emails: list[EmailCandidateRecord] = field(default_factory=list)
    homepage_email_found: bool = False
    fallback_required: bool = False
    fallback_attempted: bool = False
    fallback_reason: BrowserFallbackReason | None = None
    fallback_result: str | None = None
    static_email_count: int = 0
    fallback_email_count: int = 0


@dataclass(frozen=True, slots=True)
class _CrawlLogContext:
    job_id: str
    candidate_id: str
    zip_code: str


class WebsiteCrawler:
    """Prefer cheap high-yield pages and stop network work after verification."""

    def __init__(
        self,
        fetcher: WebsiteFetchAdapter,
        robots: RobotsPolicy,
        sitemaps: SitemapDiscovery,
        *,
        max_pages: int,
        page_concurrency: int,
        homepage_pages: int = 1,
        early_verifier: EarlyEmailVerifier | None = None,
        browser_renderer: SelectedPageRenderer | None = None,
        first_tier_pages: int = 4,
        second_tier_pages: int = 8,
        max_email_candidates: int = 5,
        homepage_timeout_seconds: float = 8.0,
        fast_path_timeout_seconds: float | None = None,
        site_timeout_seconds: float | None = None,
    ) -> None:
        if min(max_pages, page_concurrency, first_tier_pages, second_tier_pages) < 1:
            raise ValueError("crawler limits must be positive")
        if first_tier_pages > second_tier_pages:
            raise ValueError("first crawl tier cannot exceed the second tier")
        if max_email_candidates < 1 or homepage_timeout_seconds <= 0:
            raise ValueError("email candidate limit must be positive")
        if fast_path_timeout_seconds is not None and fast_path_timeout_seconds <= 0:
            raise ValueError("fast-path timeout must be positive")
        if (
            fast_path_timeout_seconds is not None
            and site_timeout_seconds is not None
            and fast_path_timeout_seconds > site_timeout_seconds
        ):
            raise ValueError("fast-path timeout cannot exceed the site timeout")
        if homepage_pages != 1:
            raise ValueError("the homepage stage must contain exactly one page")
        self._fetcher = fetcher
        self._robots = robots
        self._sitemaps = sitemaps
        self._selected_page_limit = min(25, max_pages)
        self._first_tier_limit = min(first_tier_pages, self._selected_page_limit)
        self._second_tier_limit = min(second_tier_pages, self._selected_page_limit)
        self._max_email_candidates = max_email_candidates
        self._homepage_timeout_seconds = homepage_timeout_seconds
        self._page_concurrency = min(3, page_concurrency)
        self._early_verifier = early_verifier
        self._browser_renderer = browser_renderer
        self._fast_path_timeout_seconds = fast_path_timeout_seconds
        self._site_timeout_seconds = site_timeout_seconds

    async def crawl(
        self,
        candidate_id: UUID,
        website: str,
        *,
        continue_work: ContinueWork | None = None,
        job_id: UUID | None = None,
        zip_code: str = "",
    ) -> WebsiteCrawlResult:
        started = time.perf_counter()
        progress = _CrawlProgress()
        context = _CrawlLogContext(
            job_id=str(job_id) if job_id is not None else "",
            candidate_id=str(candidate_id),
            zip_code=zip_code,
        )
        try:
            if self._site_timeout_seconds is None:
                return await self._crawl(
                    candidate_id,
                    website,
                    progress,
                    started,
                    continue_work=continue_work,
                    context=context,
                )
            async with asyncio.timeout(self._site_timeout_seconds):
                return await self._crawl(
                    candidate_id,
                    website,
                    progress,
                    started,
                    continue_work=continue_work,
                    context=context,
                )
        except TimeoutError:
            verified_before_timeout = any(
                item.classification is EmailClassification.VERIFIED
                for item in progress.verification_evidence
            )
            stop_reason = (
                CrawlStopReason.VERIFIED_EMAIL
                if verified_before_timeout
                else CrawlStopReason.SITE_BUDGET_EXHAUSTED
            )
            elapsed_ms = (time.perf_counter() - started) * 1_000
            logger.info(
                "CRAWL_SITE_BUDGET_EXHAUSTED",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                elapsed_ms=elapsed_ms,
                duration_ms=elapsed_ms,
                pages_attempted=progress.pages_attempted,
                pages_succeeded=progress.pages_succeeded,
                stage=progress.stage,
                outcome=stop_reason.value,
            )
            return self._result(
                candidate_id,
                progress,
                progress.emails,
                stop_reason,
                progress.homepage_email_found,
                started,
                site_budget_exhausted=not verified_before_timeout,
            )
        finally:
            close_business = getattr(self._browser_renderer, "close_business", None)
            if close_business is not None:
                await close_business(str(candidate_id))

    async def _crawl(
        self,
        candidate_id: UUID,
        website: str,
        progress: _CrawlProgress,
        started: float,
        *,
        continue_work: ContinueWork | None = None,
        context: _CrawlLogContext,
    ) -> WebsiteCrawlResult:
        start = normalize_url(website)
        homepage_started = time.perf_counter()
        homepage_timeout = self._homepage_timeout_seconds
        if self._site_timeout_seconds is not None:
            homepage_timeout = min(
                homepage_timeout,
                max(0.001, self._site_timeout_seconds - (homepage_started - started)),
            )
        try:
            async with asyncio.timeout(homepage_timeout):
                fetched_homepage = await self._fetch_page(
                    start,
                    start,
                    context,
                    page_kind="homepage",
                )
        except HttpStatusFetchError as exc:
            if exc.status_code != 403:
                raise
            progress.pages_succeeded = 0
            progress.homepage_fetch_ms = (time.perf_counter() - homepage_started) * 1_000
            fetched_homepage = await self._homepage_fallback(
                candidate_id,
                start,
                progress,
                BrowserFallbackReason.HTTP_FORBIDDEN,
                started,
                continue_work,
            )
            if isinstance(fetched_homepage, WebsiteCrawlResult):
                return fetched_homepage
        except TimeoutError:
            if (
                self._site_timeout_seconds is not None
                and time.perf_counter() - started >= self._site_timeout_seconds
            ):
                raise
            progress.pages_succeeded = 0
            progress.homepage_fetch_ms = (time.perf_counter() - homepage_started) * 1_000
            fetched_homepage = await self._homepage_fallback(
                candidate_id,
                start,
                progress,
                BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE,
                started,
                continue_work,
            )
            if isinstance(fetched_homepage, WebsiteCrawlResult):
                return fetched_homepage
        except BrowserFallbackExhaustedError as exc:
            progress.pages_succeeded = 0
            progress.fallback_required = True
            progress.fallback_attempted = True
            progress.browser_fallback_count = 1
            progress.browser_fallback_ms = exc.duration_ms
            progress.fallback_result = "failed"
            reason = BrowserFallbackReason(exc.reason)
            progress.fallback_reason = reason
            return self._fallback_exhausted_result(
                candidate_id,
                progress,
                reason,
                started,
                "fallback_failed",
            )
        except TransientFetchError:
            progress.pages_succeeded = 0
            progress.homepage_fetch_ms = (time.perf_counter() - homepage_started) * 1_000
            fetched_homepage = await self._homepage_fallback(
                candidate_id,
                start,
                progress,
                BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE,
                started,
                continue_work,
            )
            if isinstance(fetched_homepage, WebsiteCrawlResult):
                return fetched_homepage
        canonical_start = fetched_homepage.url
        progress.browser_fallback_count += int(fetched_homepage.browser_used)
        progress.browser_fallback_ms += fetched_homepage.browser_duration_ms
        if fetched_homepage.browser_used:
            progress.fallback_required = True
            progress.fallback_attempted = True
            progress.fallback_reason = (
                fetched_homepage.browser_fallback_reason
                or BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE
            )
            progress.fallback_result = "rendered"
        progress.homepage_finished_at = time.perf_counter()
        progress.homepage_fetch_ms = (progress.homepage_finished_at - homepage_started) * 1_000
        try:
            homepage_emails, homepage_links, homepage_text_length = extract_homepage(
                fetched_homepage.body,
                canonical_start,
                canonical_start,
            )
        except (ParserError, ValueError):
            homepage_emails, homepage_links, homepage_text_length = [], [], 0
        progress.static_email_count = 0 if fetched_homepage.browser_used else len(homepage_emails)
        progress.fallback_email_count = len(homepage_emails) if fetched_homepage.browser_used else 0

        fallback_reason = classify_fallback(
            fetched_homepage.body,
            homepage_text_length,
            [item.url for item in homepage_links],
            homepage_emails,
        )
        trusted_homepage_emails = homepage_emails
        if fallback_reason is BrowserFallbackReason.ANTI_BOT_INTERSTITIAL:
            trusted_homepage_emails = []
        logger.info(
            "HOMEPAGE_EMAILS_FOUND",
            candidate_id=str(candidate_id),
            count=len(trusted_homepage_emails),
            raw_count=len(homepage_emails),
            trusted=fallback_reason is not BrowserFallbackReason.ANTI_BOT_INTERSTITIAL,
            duration_ms=progress.homepage_fetch_ms,
        )
        if fetched_homepage.browser_used:
            logger.info(
                "BROWSER_FALLBACK_COMPLETED",
                candidate_id=str(candidate_id),
                url=canonical_start,
                reason=(
                    progress.fallback_reason.value if progress.fallback_reason is not None else None
                ),
                attempt=1,
                duration_ms=fetched_homepage.browser_duration_ms,
                result_status="unusable" if fallback_reason is not None else "usable",
                email_count=len(trusted_homepage_emails),
            )
        homepage_emails = trusted_homepage_emails
        if fallback_reason is not None:
            # Content that still classifies as a challenge/shell after DynamicFetcher is
            # untrusted and must not feed verification or trigger an endless second fallback.
            if fetched_homepage.browser_used:
                progress.fallback_required = True
                progress.fallback_attempted = True
                progress.fallback_reason = fallback_reason
                progress.fallback_result = "unusable"
                return self._fallback_exhausted_result(
                    candidate_id, progress, fallback_reason, started, "fallback_unusable"
                )
            fetched_homepage = await self._homepage_fallback(
                candidate_id,
                start,
                progress,
                fallback_reason,
                started,
                continue_work,
            )
            if isinstance(fetched_homepage, WebsiteCrawlResult):
                return fetched_homepage
            canonical_start = fetched_homepage.url
            try:
                fallback_emails, homepage_links, homepage_text_length = extract_homepage(
                    fetched_homepage.body,
                    canonical_start,
                    canonical_start,
                )
            except (ParserError, ValueError):
                fallback_emails, homepage_links, homepage_text_length = [], [], 0
            second_reason = classify_fallback(
                fetched_homepage.body,
                homepage_text_length,
                [item.url for item in homepage_links],
                fallback_emails,
            )
            if second_reason is not None:
                progress.fallback_result = "unusable"
                return self._fallback_exhausted_result(
                    candidate_id, progress, fallback_reason, started, "fallback_unusable"
                )
            homepage_emails = fallback_emails
            progress.fallback_email_count = len(fallback_emails)
            progress.fallback_result = "usable"

        if not await _allowed(continue_work):
            return self._result(
                candidate_id,
                progress,
                [],
                CrawlStopReason.PIPELINE_STOPPED,
                bool(homepage_emails),
                started,
            )

        found_emails: list[EmailCandidateRecord] = []
        if homepage_emails:
            found_emails = homepage_emails[: self._max_email_candidates]
            progress.homepage_email_found = True
            progress.emails = found_emails
            for selected in found_emails:
                if await self._verify_one(candidate_id, selected, progress, context):
                    return self._result(
                        candidate_id,
                        progress,
                        found_emails,
                        CrawlStopReason.VERIFIED_EMAIL,
                        True,
                        started,
                    )

        if not await _allowed(continue_work):
            return self._result(
                candidate_id,
                progress,
                found_emails,
                CrawlStopReason.PIPELINE_STOPPED,
                bool(homepage_emails),
                started,
            )
        # The first wave is intentionally limited to the strongest email-bearing
        # page families. Generic service/product links are not a reason to spend
        # the full site budget.
        first_tier = score_crawl_pages(
            homepage_links,
            max_pages=self._first_tier_limit,
            max_tier=3,
        )
        progress.stage = CrawlStage.SELECTED_PAGES
        progress.selected_page_count = len(first_tier)
        succeeded_before_first_tier = progress.pages_succeeded
        fast_path_exhausted = False
        try:
            fast_path_deadline = (
                started + self._fast_path_timeout_seconds
                if self._fast_path_timeout_seconds is not None
                else None
            )
            page_results, verified, stopped = await self._process_selected_pages(
                first_tier,
                canonical_start,
                progress,
                continue_work,
                str(candidate_id),
                context,
                deadline=fast_path_deadline,
            )
        except TimeoutError:
            fast_path_exhausted = True
            elapsed_ms = (time.perf_counter() - started) * 1_000
            logger.info(
                "CRAWL_FAST_PATH_BUDGET_EXHAUSTED",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                duration_ms=elapsed_ms,
                page=_safe_log_url(canonical_start),
                outcome=CrawlStopReason.FAST_PATH_BUDGET_EXHAUSTED.value,
                selected_page_count=progress.selected_page_count,
                selected_pages_processed=progress.selected_pages_processed,
            )
            # Completed fast-wave pages may already have produced useful but
            # non-verified candidates. Preserve them while the remaining slow
            # page tasks are cancelled at the wave boundary.
            page_results, verified, stopped = list(progress.emails), False, False
        found_emails = rank_emails([*found_emails, *page_results])[: self._max_email_candidates]
        progress.emails = found_emails
        if stopped:
            return self._result(
                candidate_id,
                progress,
                found_emails,
                CrawlStopReason.PIPELINE_STOPPED,
                bool(homepage_emails),
                started,
            )
        if verified:
            return self._result(
                candidate_id,
                progress,
                found_emails,
                CrawlStopReason.VERIFIED_EMAIL,
                bool(homepage_emails),
                started,
            )

        if not await _allowed(continue_work):
            return self._result(
                candidate_id,
                progress,
                found_emails,
                CrawlStopReason.PIPELINE_STOPPED,
                bool(homepage_emails),
                started,
            )
        first_tier_succeeded = progress.pages_succeeded - succeeded_before_first_tier
        deep_wave_started = False
        if len(first_tier) < self._second_tier_limit and (
            not first_tier or first_tier_succeeded > 0
        ):
            rules = await self._robots.load(canonical_start)
            sitemap_links = await self._sitemap_links(canonical_start, rules.sitemap_urls)
            logger.info(
                "SITEMAPS_FOUND",
                candidate_id=str(candidate_id),
                declared_count=len(rules.sitemap_urls),
                page_count=len(sitemap_links),
            )
            pool = self._url_pool(canonical_start, homepage_links, sitemap_links)
            already_attempted = {item.url for item in first_tier}
            remaining = [item for item in pool if item.url not in already_attempted]
            second_tier = score_crawl_pages(
                remaining,
                max_pages=self._second_tier_limit - len(first_tier),
                max_tier=4,
            )
            deep_wave_started = bool(second_tier)
            if deep_wave_started:
                logger.info(
                    "CRAWL_DEEP_WAVE_STARTED",
                    job_id=context.job_id,
                    candidate_id=context.candidate_id,
                    zip_code=context.zip_code,
                    duration_ms=(time.perf_counter() - started) * 1_000,
                    page=_safe_log_url(canonical_start),
                    outcome="started",
                    fast_path_exhausted=fast_path_exhausted,
                    fast_pages_succeeded=first_tier_succeeded,
                    deep_page_count=len(second_tier),
                )
            progress.selected_page_count += len(second_tier)
            more_results, verified, stopped = await self._process_selected_pages(
                second_tier,
                canonical_start,
                progress,
                continue_work,
                str(candidate_id),
                context,
            )
            found_emails = rank_emails([*found_emails, *more_results])[: self._max_email_candidates]
            progress.emails = found_emails
            if deep_wave_started:
                logger.info(
                    "CRAWL_DEEP_WAVE_COMPLETED",
                    job_id=context.job_id,
                    candidate_id=context.candidate_id,
                    zip_code=context.zip_code,
                    duration_ms=(time.perf_counter() - started) * 1_000,
                    page=_safe_log_url(canonical_start),
                    outcome="verified" if verified else "completed",
                    deep_page_count=len(second_tier),
                    email_candidate_count=len(found_emails),
                )
            if stopped:
                return self._result(
                    candidate_id,
                    progress,
                    found_emails,
                    CrawlStopReason.PIPELINE_STOPPED,
                    bool(homepage_emails),
                    started,
                )
        return self._result(
            candidate_id,
            progress,
            found_emails,
            (
                CrawlStopReason.VERIFIED_EMAIL
                if verified
                else (
                    CrawlStopReason.FAST_PATH_BUDGET_EXHAUSTED
                    if fast_path_exhausted and not deep_wave_started
                    else CrawlStopReason.SELECTED_PAGES_COMPLETE
                )
            ),
            bool(homepage_emails),
            started,
        )

    async def _process_selected_pages(
        self,
        selected: list[CrawlUrlCandidate],
        start: str,
        progress: _CrawlProgress,
        continue_work: ContinueWork | None,
        business_key: str,
        context: _CrawlLogContext,
        deadline: float | None = None,
    ) -> tuple[list[EmailCandidateRecord], bool, bool]:
        results: list[EmailCandidateRecord] = []
        remaining = iter(selected)
        active: set[asyncio.Task[tuple[list[EmailCandidateRecord], bool, bool, float]]] = set()

        async def fill() -> bool:
            while len(active) < self._page_concurrency:
                if deadline is not None and time.perf_counter() >= deadline:
                    raise TimeoutError
                if not await _allowed(continue_work):
                    return False
                try:
                    item = next(remaining)
                except StopIteration:
                    break
                progress.pages_planned += 1
                active.add(
                    asyncio.create_task(
                        self._process_selected_page(
                            item,
                            start,
                            continue_work,
                            business_key,
                            context,
                        ),
                        name=f"selected-page:{item.url}",
                    )
                )
            return True

        try:
            if not await fill():
                return results, False, True
            while active:
                remaining_seconds = (
                    max(0.0, deadline - time.perf_counter()) if deadline is not None else None
                )
                done, active = await asyncio.wait(
                    active,
                    timeout=remaining_seconds,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    await _cancel_page_tasks(active)
                    raise TimeoutError
                for completed in done:
                    try:
                        result = completed.result()
                    except Exception:
                        progress.errors += 1
                        progress.pages_attempted += 1
                        progress.selected_pages_processed += 1
                    else:
                        progress.pages_attempted += 1
                        progress.selected_pages_processed += 1
                        emails, page_succeeded, browser_used, browser_ms = result
                        progress.pages_succeeded += int(page_succeeded)
                        progress.browser_fallback_count += int(browser_used)
                        progress.browser_fallback_ms += browser_ms
                        for email in emails:
                            if len(results) >= self._max_email_candidates:
                                break
                            if any(
                                item.normalized_email == email.normalized_email for item in results
                            ):
                                continue
                            email = email.model_copy(update={"first_seen_order": len(results)})
                            results.append(email)
                            progress.emails = rank_emails([*progress.emails, email])[
                                : self._max_email_candidates
                            ]
                            if await self._verify_one(
                                UUID(business_key),
                                email,
                                progress,
                                context,
                            ):
                                await _cancel_page_tasks([*active, *(done - {completed})])
                                return results, True, False
                if not await fill():
                    await _cancel_page_tasks(active)
                    return results, False, True
        except asyncio.CancelledError:
            await _cancel_page_tasks(active)
            raise
        except TimeoutError:
            await _cancel_page_tasks(active)
            raise
        return results, False, False

    async def _process_selected_page(
        self,
        selected: CrawlUrlCandidate,
        start: str,
        continue_work: ContinueWork | None,
        business_key: str,
        context: _CrawlLogContext,
    ) -> tuple[list[EmailCandidateRecord], bool, bool, float]:
        if not await _allowed(continue_work):
            return [], False, False, 0
        direct = None
        browser_fallback_exhausted = False
        browser_used = False
        browser_ms = 0.0
        try:
            direct = await self._fetch_page(
                selected.url,
                start,
                context,
                page_kind="selected",
            )
        except BrowserFallbackExhaustedError as exc:
            browser_fallback_exhausted = True
            browser_used = True
            browser_ms = exc.duration_ms
            logger.info(
                "selected_page_fetch_failed",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                url=selected.url,
                error_type=type(exc).__name__,
                failure_reason=str(exc),
                outcome="browser_fallback_exhausted",
            )
        except CrawlError as exc:
            logger.info(
                "selected_page_fetch_failed",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                url=selected.url,
                error_type=type(exc).__name__,
                failure_reason=str(exc),
                outcome="fetch_failed",
            )
        body = direct.body if direct is not None else b""
        page_url = direct.url if direct is not None else selected.url
        browser_used = browser_used or bool(direct and direct.browser_used)
        browser_ms = browser_ms + direct.browser_duration_ms if direct is not None else browser_ms
        rendered_here = False
        score = link_priority(
            selected.url,
            selected.anchor_text,
            homepage_derived=selected.source == "homepage",
        )
        direct_emails = _trusted_selected_emails(body, page_url, start, score)
        if not direct_page_usable(direct.status_code if direct else None, body):
            if (
                self._browser_renderer is None
                or browser_fallback_exhausted
                or browser_used
                or not await _allowed(continue_work)
            ):
                return direct_emails, direct is not None, browser_used, browser_ms
            browser_started = time.perf_counter()
            try:
                body = await self._browser_renderer.render(
                    selected.url,
                    starting_url=start,
                    business_key=business_key,
                )
            except Exception:
                if direct_emails:
                    return direct_emails, direct is not None, True, browser_ms
                raise
            page_url = selected.url
            browser_used = True
            rendered_here = True
            browser_ms += (time.perf_counter() - browser_started) * 1_000
        browser_emails = (
            _trusted_selected_emails(body, page_url, start, score) if rendered_here else []
        )
        emails = rank_emails([*direct_emails, *browser_emails])
        return (
            emails[: self._max_email_candidates],
            direct is not None or rendered_here,
            browser_used,
            browser_ms,
        )

    async def _verify_one(
        self,
        candidate_id: UUID,
        email: EmailCandidateRecord,
        progress: _CrawlProgress,
        context: _CrawlLogContext,
    ) -> bool:
        logger.info(
            "EMAIL_FOUND_ON_PAGE",
            job_id=context.job_id,
            candidate_id=context.candidate_id,
            zip_code=context.zip_code,
            duration_ms=0,
            page=_safe_log_url(str(email.source_url)),
            outcome="trusted_email_extracted",
        )
        if self._early_verifier is None:
            return False
        previous = next(
            (
                item
                for item in progress.verification_evidence
                if item.normalized_email == email.normalized_email
            ),
            None,
        )
        if previous is not None:
            return previous.classification is EmailClassification.VERIFIED
        verification_started = time.perf_counter()
        logger.info(
            "EMAIL_VERIFICATION_STARTED",
            job_id=context.job_id,
            candidate_id=str(candidate_id),
            zip_code=context.zip_code,
            duration_ms=0,
            page=_safe_log_url(str(email.source_url)),
            outcome="started",
            email_count=1,
        )
        if progress.homepage_finished_at is not None:
            progress.homepage_to_verification_ms = (
                verification_started - progress.homepage_finished_at
            ) * 1_000
        evidence = await self._early_verifier(email.normalized_email)
        progress.verification_ms += (time.perf_counter() - verification_started) * 1_000
        progress.verification_evidence.append(evidence)
        logger.info(
            "EMAIL_VERIFICATION_COMPLETED",
            job_id=context.job_id,
            candidate_id=str(candidate_id),
            zip_code=context.zip_code,
            attempted=1,
            verified=int(evidence.classification is EmailClassification.VERIFIED),
            rejected=int(evidence.classification is EmailClassification.REJECTED),
            duration_ms=(time.perf_counter() - verification_started) * 1_000,
            page=_safe_log_url(str(email.source_url)),
            outcome=evidence.classification.value,
        )
        return evidence.classification is EmailClassification.VERIFIED

    async def _fetch_page(
        self,
        url: str,
        starting_url: str,
        context: _CrawlLogContext,
        *,
        page_kind: str,
    ) -> FetchedPage:
        fetch_started = time.perf_counter()
        logger.info(
            "PAGE_FETCH_STARTED",
            job_id=context.job_id,
            candidate_id=context.candidate_id,
            zip_code=context.zip_code,
            duration_ms=0,
            page=_safe_log_url(url),
            outcome="started",
            page_kind=page_kind,
        )
        try:
            page = await self._fetcher.fetch(url, starting_url=starting_url)
        except asyncio.CancelledError:
            logger.info(
                "PAGE_FETCH_COMPLETED",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                duration_ms=(time.perf_counter() - fetch_started) * 1_000,
                page=_safe_log_url(url),
                outcome="cancelled",
                page_kind=page_kind,
            )
            raise
        except Exception as exc:
            logger.info(
                "PAGE_FETCH_COMPLETED",
                job_id=context.job_id,
                candidate_id=context.candidate_id,
                zip_code=context.zip_code,
                duration_ms=(time.perf_counter() - fetch_started) * 1_000,
                page=_safe_log_url(url),
                outcome=f"failed:{type(exc).__name__}",
                page_kind=page_kind,
            )
            raise
        logger.info(
            "PAGE_FETCH_COMPLETED",
            job_id=context.job_id,
            candidate_id=context.candidate_id,
            zip_code=context.zip_code,
            duration_ms=(time.perf_counter() - fetch_started) * 1_000,
            page=_safe_log_url(page.url),
            outcome="fetched",
            page_kind=page_kind,
            status_code=page.status_code,
            browser_used=page.browser_used,
        )
        return page

    @staticmethod
    def _url_pool(
        start: str,
        homepage_links: list[CrawlUrlCandidate],
        sitemap_links: list[CrawlUrlCandidate],
    ) -> list[CrawlUrlCandidate]:
        pool: dict[str, CrawlUrlCandidate] = {}
        for item in homepage_links:
            if item.url != start:
                pool.setdefault(item.url, item)
        for item in sitemap_links:
            try:
                url = normalize_url(item.url, start)
            except UnsafeUrlError:
                continue
            if url != start and same_business_host(url, start) and is_crawlable_page_url(url):
                pool.setdefault(url, item)
        return list(pool.values())

    async def _sitemap_links(
        self,
        start: str,
        declared: tuple[str, ...],
    ) -> list[CrawlUrlCandidate]:
        discover_parts = getattr(self._sitemaps, "discover_parts", None)
        if discover_parts is None:
            urls = await self._sitemaps.discover(start, declared)
            return [CrawlUrlCandidate(url=value, source="sitemap") for value in urls]
        result = await discover_parts(start, declared)
        return [
            *(CrawlUrlCandidate(url=value, source="sitemap") for value in result.sitemap_pages),
            *(CrawlUrlCandidate(url=value, source="child_sitemap") for value in result.child_pages),
        ]

    @staticmethod
    def _browser_fallback_result(
        candidate_id: UUID,
        progress: _CrawlProgress,
        reason: BrowserFallbackReason,
        started: float,
    ) -> WebsiteCrawlResult:
        return WebsiteCrawlResult(
            candidate_id=candidate_id,
            disposition=CrawlDisposition.REQUIRES_BROWSER,
            pages_planned=progress.pages_planned,
            pages_attempted=progress.pages_attempted,
            pages_succeeded=progress.pages_succeeded,
            unique_email_count=0,
            early_stop_reason=CrawlStopReason.BROWSER_FALLBACK,
            requires_browser_fallback=True,
            fallback_required=True,
            fallback_reason=reason,
            duration=time.perf_counter() - started,
            homepage_fetch_ms=progress.homepage_fetch_ms,
        )

    async def _homepage_fallback(
        self,
        candidate_id: UUID,
        start: str,
        progress: _CrawlProgress,
        reason: BrowserFallbackReason,
        started: float,
        continue_work: ContinueWork | None,
    ) -> FetchedPage | WebsiteCrawlResult:
        progress.fallback_required = True
        progress.fallback_reason = reason
        if self._browser_renderer is None:
            return self._browser_fallback_result(candidate_id, progress, reason, started)
        if not await _allowed(continue_work):
            return self._result(
                candidate_id,
                progress,
                [],
                CrawlStopReason.PIPELINE_STOPPED,
                False,
                started,
            )
        progress.fallback_attempted = True
        fallback_started = time.perf_counter()
        logger.info(
            "BROWSER_FALLBACK_STARTED",
            candidate_id=str(candidate_id),
            url=start,
            reason=reason.value,
            attempt=1,
        )
        try:
            body = await self._browser_renderer.render(
                start,
                starting_url=start,
                business_key=str(candidate_id),
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - fallback_started) * 1_000
            progress.errors += 1
            progress.fallback_result = "failed"
            progress.browser_fallback_count += 1
            progress.browser_fallback_ms += duration_ms
            logger.info(
                "BROWSER_FALLBACK_FAILED",
                candidate_id=str(candidate_id),
                url=start,
                reason=reason.value,
                attempt=1,
                duration_ms=duration_ms,
                result_status=type(exc).__name__,
                email_count=0,
            )
            return self._fallback_exhausted_result(
                candidate_id, progress, reason, started, "fallback_failed"
            )
        duration_ms = (time.perf_counter() - fallback_started) * 1_000
        progress.pages_succeeded = 1
        progress.homepage_finished_at = time.perf_counter()
        return FetchedPage(
            url=start,
            status_code=200,
            content_type="text/html",
            body=body,
            attempts=1,
            browser_used=True,
            browser_duration_ms=duration_ms,
            browser_fallback_reason=reason,
        )

    @staticmethod
    def _fallback_exhausted_result(
        candidate_id: UUID,
        progress: _CrawlProgress,
        reason: BrowserFallbackReason,
        started: float,
        failure_reason: str,
    ) -> WebsiteCrawlResult:
        return WebsiteCrawlResult(
            candidate_id=candidate_id,
            disposition=CrawlDisposition.FAILED,
            pages_planned=progress.pages_planned,
            pages_attempted=progress.pages_attempted,
            pages_succeeded=progress.pages_succeeded,
            unique_email_count=0,
            early_stop_reason=CrawlStopReason.FALLBACK_EXHAUSTED,
            fallback_required=True,
            fallback_attempted=True,
            fallback_reason=reason,
            fallback_result=progress.fallback_result,
            failure_reason=failure_reason,
            static_email_count=progress.static_email_count,
            fallback_email_count=0,
            errors_count=progress.errors,
            duration=time.perf_counter() - started,
            homepage_fetch_ms=progress.homepage_fetch_ms,
            browser_fallback_count=progress.browser_fallback_count,
            browser_fallback_ms=progress.browser_fallback_ms,
        )

    @staticmethod
    def _result(
        candidate_id: UUID,
        progress: _CrawlProgress,
        emails: list[EmailCandidateRecord],
        reason: CrawlStopReason,
        homepage_email_found: bool,
        started: float,
        *,
        site_budget_exhausted: bool = False,
    ) -> WebsiteCrawlResult:
        verified = any(
            item.classification is EmailClassification.VERIFIED
            for item in progress.verification_evidence
        )
        verified_addresses = {
            item.normalized_email
            for item in progress.verification_evidence
            if item.classification is EmailClassification.VERIFIED
        }
        emails = sorted(
            emails,
            key=lambda item: item.normalized_email not in verified_addresses,
        )
        email = emails[0] if emails else None
        logger.info(
            "CRAWL_RESULT_CONSTRUCTING",
            candidate_id=str(candidate_id),
            stop_reason=reason.value,
            verified_early_stop=verified,
            site_budget_exhausted=site_budget_exhausted,
            verified_email_present=bool(verified_addresses),
            verification_status=("verified" if verified else "not_verified"),
            pages_attempted=progress.pages_attempted,
            pages_processed=progress.selected_pages_processed,
            elapsed_ms=(time.perf_counter() - started) * 1_000,
        )
        return WebsiteCrawlResult(
            candidate_id=candidate_id,
            disposition=(
                CrawlDisposition.EMAIL_FOUND if email else CrawlDisposition.NO_EMAIL_FOUND
            ),
            pages_planned=progress.pages_planned,
            pages_attempted=progress.pages_attempted,
            pages_succeeded=progress.pages_succeeded,
            emails_found=emails,
            verification_evidence=progress.verification_evidence,
            unique_email_count=len(emails),
            email_candidate_count=len(emails),
            early_stop_reason=reason,
            verified_early_stop=verified,
            homepage_email_found=homepage_email_found,
            stage_reached=progress.stage,
            errors_count=progress.errors,
            duration=time.perf_counter() - started,
            homepage_fetch_ms=progress.homepage_fetch_ms,
            homepage_to_verification_ms=progress.homepage_to_verification_ms,
            verification_ms=progress.verification_ms,
            email_source=(
                "homepage" if homepage_email_found else "selected_page" if email else None
            ),
            email_source_page=str(email.source_url) if email else None,
            email_source_score=email.score if email else None,
            selected_page_count=progress.selected_page_count,
            selected_pages_processed=progress.selected_pages_processed,
            browser_fallback_count=progress.browser_fallback_count,
            browser_fallback_ms=progress.browser_fallback_ms,
            fallback_required=progress.fallback_required,
            fallback_attempted=progress.fallback_attempted,
            fallback_reason=progress.fallback_reason,
            fallback_result=progress.fallback_result,
            static_email_count=progress.static_email_count,
            fallback_email_count=progress.fallback_email_count,
            site_budget_exhausted=site_budget_exhausted,
        )


async def _allowed(callback: ContinueWork | None) -> bool:
    return callback is None or await callback()


def _safe_log_url(url: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def direct_page_usable(status_code: int | None, body: bytes) -> bool:
    lowered = body.lower()
    return bool(
        status_code is not None
        and 200 <= status_code < 400
        and len(body.strip()) > 100
        and not any(marker in lowered for marker in UNUSABLE_MARKERS)
    )


def _trusted_selected_emails(
    body: bytes,
    page_url: str,
    start: str,
    score: int,
) -> list[EmailCandidateRecord]:
    lowered = body[:100_000].lower()
    if any(marker in lowered for marker in UNUSABLE_MARKERS):
        return []
    try:
        return extract_selected_page_emails(body, page_url, start, score)
    except (ParserError, ValueError):
        return []


def detect_browser_fallback(page: PageEvidence) -> BrowserFallbackReason | None:
    return page.fallback_reason


def classify_fallback(
    body: bytes,
    text_length: int,
    links: list[str],
    emails: list[EmailCandidateRecord],
) -> BrowserFallbackReason | None:
    lowered = body[:100_000].lower()
    if (
        b"cf-chl-" in lowered
        or b"just a moment..." in lowered
        or (
            b"cloudflare" in lowered
            and (b"challenge" in lowered or b"verify you are human" in lowered)
        )
    ):
        return BrowserFallbackReason.ANTI_BOT_INTERSTITIAL
    if emails or links or text_length >= 40:
        return None
    if b"enable javascript" in lowered:
        return BrowserFallbackReason.JAVASCRIPT_REQUIRED
    return BrowserFallbackReason.EMPTY_HTML_SHELL


async def _cancel_tasks(tasks: Iterable[asyncio.Task[PageEvidence]]) -> None:
    """Compatibility helper retained for standalone tests and safe cancellation."""
    scheduled = list(tasks)
    for task in scheduled:
        if not task.done():
            task.cancel()
    if scheduled:
        await asyncio.gather(*scheduled, return_exceptions=True)


async def _cancel_page_tasks(
    tasks: Iterable[asyncio.Task[tuple[list[EmailCandidateRecord], bool, bool, float]]],
) -> None:
    scheduled = list(tasks)
    current = asyncio.current_task()
    for task in scheduled:
        if task is not current and not task.done():
            task.cancel()
    if scheduled:
        await asyncio.gather(*scheduled, return_exceptions=True)
