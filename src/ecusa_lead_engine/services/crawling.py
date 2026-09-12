"""Candidate lifecycle ownership around direct-HTTP website crawling."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import (
    CRAWL_BROWSER_FALLBACKS,
    CRAWL_DURATION,
    CRAWL_EARLY_STOPS,
    CRAWL_HOMEPAGE_EMAIL_HITS,
    CRAWL_PAGES,
    CRAWL_STAGE_USAGE,
    CRAWL_STAGE_VERIFIED_STOPS,
    FILTER_TO_HOMEPAGE_MS,
    HOMEPAGE_FETCH_MS,
    HOMEPAGE_TO_VERIFICATION_MS,
)
from ecusa_lead_engine.crawling.crawler import WebsiteCrawler
from ecusa_lead_engine.crawling.errors import CrawlError
from ecusa_lead_engine.models.crawling import (
    CrawlDisposition,
    CrawlStage,
    CrawlStopReason,
    WebsiteCrawlResult,
)
from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    EmailCandidateRecord,
    EmailVerificationRecord,
)
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.errors import ConcurrentStateChangeError

logger = structlog.get_logger(__name__)


class CandidateCrawlService:
    """Claim quickly, crawl without a DB transaction, then persist once."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        crawler: WebsiteCrawler,
        *,
        candidate_concurrency: int,
    ) -> None:
        self._session_factory = session_factory
        self._crawler = crawler
        self._semaphore = asyncio.Semaphore(candidate_concurrency)

    async def crawl_candidate(
        self,
        candidate_id: UUID,
        *,
        recover_crawling: bool = False,
        continue_work: Callable[[], Awaitable[bool]] | None = None,
    ) -> WebsiteCrawlResult:
        started = time.perf_counter()
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            candidate = await repository.require(candidate_id)
            state = CandidateStatus(candidate.processing_state)
            filtered_at = candidate.updated_at
            if state is CandidateStatus.FILTERED:
                owned = await repository.claim_for_crawl(candidate_id)
            elif state is CandidateStatus.CRAWLING and recover_crawling:
                owned = True
            else:
                return _unchanged(candidate_id, started)
            website = candidate.website
            job_id = candidate.job_id
            domain = candidate.domain
        if not owned or website is None:
            return _unchanged(candidate_id, started)

        zip_code = str(candidate.zip_code)
        logger.info(
            "BUSINESS_STARTED",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            zip_code=zip_code,
            domain=domain,
        )
        logger.info(
            "CANDIDATE_CRAWL_STARTED",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            zip_code=zip_code,
            duration_ms=0,
            page=domain,
            outcome="started",
        )
        try:
            async with self._semaphore:
                if continue_work is not None and not await continue_work():
                    await self._release_claim(candidate_id)
                    return _unchanged(candidate_id, started)
                FILTER_TO_HOMEPAGE_MS.observe(_elapsed_ms(filtered_at))
                result = await self._crawler.crawl(
                    candidate_id,
                    website,
                    continue_work=continue_work,
                    job_id=job_id,
                    zip_code=zip_code,
                )
        except CrawlError as exc:
            logger.info(
                "candidate_homepage_fetch_failed",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                domain=domain,
                error_type=type(exc).__name__,
                failure_reason=str(exc),
            )
            result = WebsiteCrawlResult(
                candidate_id=candidate_id,
                disposition=CrawlDisposition.FAILED,
                pages_planned=1,
                pages_attempted=1,
                pages_succeeded=0,
                unique_email_count=0,
                early_stop_reason=CrawlStopReason.WEBSITE_FAILURE,
                errors_count=1,
                duration=time.perf_counter() - started,
            )
            await self._complete(candidate_id, CandidateStatus.FAILED, reason=type(exc).__name__)
        else:
            if result.early_stop_reason is CrawlStopReason.PIPELINE_STOPPED:
                await self._release_claim(candidate_id)
            elif result.disposition is CrawlDisposition.EMAIL_FOUND:
                await self._complete(
                    candidate_id,
                    CandidateStatus.EMAIL_FOUND,
                    emails=result.emails_found,
                    verification_evidence=result.verification_evidence,
                )
                if result.homepage_email_found and result.verified_early_stop:
                    logger.info(
                        "homepage_email_verified",
                        job_id=str(job_id),
                        candidate_id=str(candidate_id),
                        email_source="homepage",
                    )
                    logger.info(
                        "EMAIL_VERIFIED",
                        job_id=str(job_id),
                        candidate_id=str(candidate_id),
                        zip_code=str(getattr(candidate, "zip_code", "")),
                        duration_ms=(time.perf_counter() - started) * 1_000,
                    )
            elif result.disposition is CrawlDisposition.NO_EMAIL_FOUND:
                await self._complete(
                    candidate_id,
                    CandidateStatus.REJECTED,
                    reason="no_email_found",
                )
            elif result.disposition is CrawlDisposition.FAILED:
                await self._complete(
                    candidate_id,
                    CandidateStatus.FAILED,
                    reason=result.failure_reason or "crawl_incomplete",
                )
            # Browser fallback deliberately stays CRAWLING for Phase 8 routing.
        logger.info(
            "EMAIL_EXTRACTION_RESULT",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            raw_count=result.static_email_count + result.fallback_email_count,
            trusted_count=result.unique_email_count,
            normalized_count=result.unique_email_count,
            dropped_count=max(
                0,
                result.static_email_count + result.fallback_email_count - result.unique_email_count,
            ),
            drop_reasons=(
                ["untrusted_fallback_content"] if result.fallback_result == "unusable" else []
            ),
        )
        if not result.emails_found:
            logger.info(
                "EMAIL_VERIFICATION_SKIPPED",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                reason=result.failure_reason or "no_usable_email_candidates",
            )
        logger.info(
            "candidate_crawl_completed",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            domain=domain,
            disposition=result.disposition.value,
            pages_attempted=result.pages_attempted,
            pages_succeeded=result.pages_succeeded,
            pages_planned=result.pages_planned,
            unique_email_count=result.unique_email_count,
            email_candidate_count=result.email_candidate_count,
            early_stop_reason=(
                result.early_stop_reason.value if result.early_stop_reason else None
            ),
            verified_early_stop=result.verified_early_stop,
            homepage_email_found=result.homepage_email_found,
            stage_reached=result.stage_reached.value,
            fallback_reason=result.fallback_reason.value if result.fallback_reason else None,
            duration=result.duration,
            homepage_fetch_ms=result.homepage_fetch_ms,
            homepage_to_verification_ms=result.homepage_to_verification_ms,
            verification_ms=result.verification_ms,
            email_source=result.email_source,
            email_source_page=result.email_source_page,
            email_source_score=result.email_source_score,
            selected_page_count=result.selected_page_count,
            selected_pages_processed=result.selected_pages_processed,
            browser_fallback_count=result.browser_fallback_count,
            fallback_required=result.fallback_required,
            fallback_attempted=result.fallback_attempted,
            fallback_result=result.fallback_result,
            static_email_count=result.static_email_count,
            fallback_email_count=result.fallback_email_count,
            final_email_candidate_count=result.email_candidate_count,
            failure_reason=result.failure_reason,
        )
        logger.info(
            "CANDIDATE_CRAWL_COMPLETED",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            zip_code=zip_code,
            duration_ms=result.duration * 1_000,
            page=domain,
            outcome=result.early_stop_reason.value if result.early_stop_reason else None,
            disposition=result.disposition.value,
            selected_page_count=result.selected_page_count,
            selected_pages_processed=result.selected_pages_processed,
        )
        logger.info(
            "HOMEPAGE_FETCH",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            succeeded=result.pages_succeeded > 0,
            duration_ms=result.homepage_fetch_ms,
        )
        logger.info(
            "SELECTED_PAGES_COUNT",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            count=result.selected_page_count,
            processed=result.selected_pages_processed,
        )
        if result.unique_email_count:
            logger.info(
                "EMAIL_FOUND",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                count=result.unique_email_count,
                source=result.email_source,
            )
        if result.requires_browser_fallback or result.browser_fallback_count:
            logger.info(
                "BROWSER_FALLBACK",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                reason=result.fallback_reason.value if result.fallback_reason else None,
                count=result.browser_fallback_count,
            )
        branch_event = None
        if result.homepage_email_found:
            branch_event = "homepage_email_branch_selected"
        elif result.stage_reached is CrawlStage.SELECTED_PAGES:
            branch_event = "deep_crawl_branch_selected"
        if branch_event is not None:
            logger.info(
                branch_event,
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                homepage_deep_requests=(
                    result.selected_pages_processed if result.homepage_email_found else None
                ),
                selected_page_count=result.selected_page_count,
                selected_pages_processed=result.selected_pages_processed,
                email_source=result.email_source,
            )
        CRAWL_PAGES.observe(result.pages_attempted)
        CRAWL_DURATION.observe(result.duration)
        HOMEPAGE_FETCH_MS.observe(result.homepage_fetch_ms)
        if result.homepage_to_verification_ms is not None:
            HOMEPAGE_TO_VERIFICATION_MS.observe(result.homepage_to_verification_ms)
        CRAWL_STAGE_USAGE.labels(stage=result.stage_reached.value).inc()
        if result.homepage_email_found:
            CRAWL_HOMEPAGE_EMAIL_HITS.inc()
        if result.verified_early_stop:
            CRAWL_EARLY_STOPS.inc()
            CRAWL_STAGE_VERIFIED_STOPS.labels(stage=result.stage_reached.value).inc()
        if result.browser_fallback_count:
            CRAWL_BROWSER_FALLBACKS.inc(result.browser_fallback_count)
        return result

    async def _complete(
        self,
        candidate_id: UUID,
        target: CandidateStatus,
        *,
        emails: list[EmailCandidateRecord] | None = None,
        verification_evidence: list[EmailVerificationRecord] | None = None,
        reason: str | None = None,
    ) -> None:
        async with self._session_factory.begin() as session:
            completed = await CandidateRepository(session).complete_crawl(
                candidate_id,
                target=target,
                email_candidates=emails,
                verification_evidence=verification_evidence,
                rejection_reason=reason,
            )
            if not completed:
                raise ConcurrentStateChangeError(
                    f"candidate {candidate_id} changed during crawl completion"
                )

    async def fail_browser_unavailable(self, candidate_id: UUID) -> None:
        """Finish a typed browser fallback when browser execution is disabled."""
        await self._complete(
            candidate_id,
            CandidateStatus.FAILED,
            reason="browser_fallback_disabled",
        )

    async def _release_claim(self, candidate_id: UUID) -> None:
        async with self._session_factory.begin() as session:
            await CandidateRepository(session).release_crawl_claim(candidate_id)


def _unchanged(candidate_id: UUID, started: float) -> WebsiteCrawlResult:
    return WebsiteCrawlResult(
        candidate_id=candidate_id,
        disposition=CrawlDisposition.UNCHANGED,
        pages_attempted=0,
        pages_succeeded=0,
        unique_email_count=0,
        duration=time.perf_counter() - started,
    )


def _elapsed_ms(value: datetime) -> float:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return max(0.0, (datetime.now(UTC) - normalized).total_seconds() * 1_000)
