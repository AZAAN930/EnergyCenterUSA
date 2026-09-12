"""Typed decisions produced by deterministic candidate filtering."""

from __future__ import annotations

from collections import Counter
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RejectionReason(StrEnum):
    """Stable machine-readable Phase 6 rejection reasons."""

    MISSING_WEBSITE = "missing_website"
    EXCLUDED_LEGAL = "excluded_legal"
    EXCLUDED_ACCOUNTING = "excluded_accounting"
    EXCLUDED_GOVERNMENT = "excluded_government"
    EXCLUDED_SCHOOL = "excluded_school"
    EXCLUDED_HOSPITAL = "excluded_hospital"
    EXCLUDED_LARGE_CHAIN = "excluded_large_chain"
    USER_EXCLUSION = "user_exclusion"
    BUSINESS_TYPE_MISMATCH = "business_type_mismatch"
    DUPLICATE_PHONE = "duplicate_phone"
    DUPLICATE_BUSINESS_IDENTITY = "duplicate_business_identity"
    NO_EMAIL_FOUND = "no_email_found"


class FilterDecision(StrEnum):
    ELIGIBLE = "eligible"
    REJECTED = "rejected"
    UNCHANGED = "unchanged"


class CandidateFilterResult(BaseModel):
    """Outcome of one atomic, idempotent filtering attempt."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: UUID
    decision: FilterDecision
    rejection_reason: RejectionReason | None = None
    matched_rule: str | None = None
    duplicate_candidate_id: UUID | None = None

    @model_validator(mode="after")
    def validate_decision(self) -> CandidateFilterResult:
        if self.decision is FilterDecision.REJECTED and self.rejection_reason is None:
            raise ValueError("rejected filter results require a rejection reason")
        if self.decision is not FilterDecision.REJECTED and self.rejection_reason is not None:
            raise ValueError("only rejected filter results may have a rejection reason")
        if self.duplicate_candidate_id is not None and not self.is_duplicate:
            raise ValueError("duplicate candidate ID requires a duplicate rejection reason")
        return self

    @property
    def is_duplicate(self) -> bool:
        return self.rejection_reason in {
            RejectionReason.DUPLICATE_PHONE,
            RejectionReason.DUPLICATE_BUSINESS_IDENTITY,
        }


class FilteringSummary(BaseModel):
    """Small coordinator-facing summary; it is not persisted as a blob."""

    model_config = ConfigDict(extra="forbid")

    evaluated_count: int = Field(ge=0)
    eligible_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    duplicate_count: int = Field(ge=0)
    unchanged_count: int = Field(ge=0)
    rejection_counts: dict[RejectionReason, int]

    @classmethod
    def from_results(cls, results: list[CandidateFilterResult]) -> FilteringSummary:
        reasons = Counter(
            result.rejection_reason for result in results if result.rejection_reason is not None
        )
        return cls(
            evaluated_count=len(results),
            eligible_count=sum(result.decision is FilterDecision.ELIGIBLE for result in results),
            rejected_count=sum(result.decision is FilterDecision.REJECTED for result in results),
            duplicate_count=sum(result.is_duplicate for result in results),
            unchanged_count=sum(result.decision is FilterDecision.UNCHANGED for result in results),
            rejection_counts=dict(reasons),
        )
