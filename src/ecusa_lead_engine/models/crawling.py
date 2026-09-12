"""Typed Phase 7 HTTP crawling contracts."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ecusa_lead_engine.models.persistence import (
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
)


class BrowserFallbackReason(StrEnum):
    HTTP_FORBIDDEN = "http_forbidden"
    DIRECT_HTTP_UNAVAILABLE = "direct_http_unavailable"
    JAVASCRIPT_REQUIRED = "javascript_required"
    ANTI_BOT_INTERSTITIAL = "anti_bot_interstitial"
    EMPTY_HTML_SHELL = "empty_html_shell"


class CrawlDisposition(StrEnum):
    EMAIL_FOUND = "email_found"
    NO_EMAIL_FOUND = "no_email_found"
    REQUIRES_BROWSER = "requires_browser_fallback"
    FAILED = "failed"
    UNCHANGED = "unchanged"


class CrawlStage(StrEnum):
    HOMEPAGE = "homepage"
    HOMEPAGE_LINKS = "homepage_links"
    SITEMAP_FRONTIER = "sitemap_frontier"
    SELECTED_PAGES = "selected_pages"


class CrawlStopReason(StrEnum):
    VERIFIED_EMAIL = "verified_email"
    HOMEPAGE_EMAIL_FOUND = "homepage_email_found"
    SELECTED_PAGES_COMPLETE = "selected_pages_complete"
    NORMAL_BUDGET_EXHAUSTED = "normal_budget_exhausted"
    NO_USEFUL_URLS = "no_useful_urls"
    BROWSER_FALLBACK = "browser_fallback"
    WEBSITE_FAILURE = "website_failure"
    PIPELINE_STOPPED = "pipeline_stopped"
    FAST_PATH_BUDGET_EXHAUSTED = "fast_path_budget_exhausted"
    SITE_BUDGET_EXHAUSTED = "site_budget_exhausted"
    FALLBACK_EXHAUSTED = "fallback_exhausted"


class FetchedPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    status_code: int
    content_type: str | None
    body: bytes
    attempts: int = Field(ge=1)
    browser_used: bool = False
    browser_duration_ms: float = Field(default=0, ge=0)
    browser_fallback_reason: BrowserFallbackReason | None = None


class PageEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    priority: int = Field(ge=0)
    text_length: int = Field(default=0, ge=0)
    fallback_reason: BrowserFallbackReason | None = None
    emails: list[EmailCandidateRecord] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)


class WebsiteCrawlResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: UUID
    disposition: CrawlDisposition
    pages_attempted: int = Field(ge=0)
    pages_succeeded: int = Field(ge=0)
    pages_planned: int = Field(default=0, ge=0)
    emails_found: list[EmailCandidateRecord] = Field(default_factory=list)
    verification_evidence: list[EmailVerificationRecord] = Field(default_factory=list)
    unique_email_count: int = Field(ge=0)
    email_candidate_count: int = Field(default=0, ge=0)
    early_stop_reason: CrawlStopReason | None = None
    verified_early_stop: bool = False
    homepage_email_found: bool = False
    stage_reached: CrawlStage = CrawlStage.HOMEPAGE
    requires_browser_fallback: bool = False
    fallback_required: bool = False
    fallback_attempted: bool = False
    fallback_reason: BrowserFallbackReason | None = None
    fallback_result: str | None = None
    failure_reason: str | None = None
    static_email_count: int = Field(default=0, ge=0)
    fallback_email_count: int = Field(default=0, ge=0)
    robots_blocked_count: int = Field(default=0, ge=0)
    errors_count: int = Field(default=0, ge=0)
    duration: float = Field(default=0, ge=0)
    homepage_fetch_ms: float = Field(default=0, ge=0)
    homepage_to_verification_ms: float | None = Field(default=None, ge=0)
    verification_ms: float = Field(default=0, ge=0)
    email_source: str | None = None
    email_source_page: str | None = None
    email_source_score: int | None = Field(default=None, ge=0)
    selected_page_count: int = Field(default=0, ge=0)
    selected_pages_processed: int = Field(default=0, ge=0)
    browser_fallback_count: int = Field(default=0, ge=0)
    browser_fallback_ms: float = Field(default=0, ge=0)
    site_budget_exhausted: bool = False

    @model_validator(mode="after")
    def validate_fallback_contract(self) -> WebsiteCrawlResult:
        is_fallback = self.disposition is CrawlDisposition.REQUIRES_BROWSER
        if self.requires_browser_fallback != is_fallback:
            raise ValueError("fallback flag must match crawl disposition")
        if self.fallback_required != (self.fallback_reason is not None):
            raise ValueError("fallback reason must match whether fallback was required")
        if is_fallback and self.fallback_attempted:
            raise ValueError("an attempted fallback must have a definitive disposition")
        if self.verified_early_stop != (self.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL):
            raise ValueError("verified early-stop flag must match its stop reason")
        has_verified_evidence = any(
            item.classification is EmailClassification.VERIFIED
            for item in self.verification_evidence
        )
        if self.verified_early_stop != has_verified_evidence:
            raise ValueError("verified early-stop flag must match verification evidence")
        if self.email_candidate_count not in {0, self.unique_email_count}:
            raise ValueError("email candidate count must match unique email count")
        return self
