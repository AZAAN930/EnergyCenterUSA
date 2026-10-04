"""Validated persistence contracts and explicit lifecycle transitions."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    RootModel,
    StringConstraints,
    model_validator,
)

from ecusa_lead_engine.models.requests import RequestListItem, RequestSource, ZipCode

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ZipStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    EXHAUSTED = "exhausted"
    COMPLETED = "completed"
    FAILED = "failed"


class CandidateStatus(StrEnum):
    DISCOVERED = "discovered"
    FILTERED = "filtered"
    CRAWLING = "crawling"
    EMAIL_FOUND = "email_found"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    RESERVED = "reserved"
    PENDING_DELIVERY = "pending_delivery"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    RETRY = "retry"
    REJECTED = "rejected"
    FAILED = "failed"


class EmailClassification(StrEnum):
    UNCHECKED = "unchecked"
    VERIFIED = "verified"
    REJECTED = "rejected"
    UNCERTAIN = "uncertain"


class DnsMailStatus(StrEnum):
    MX = "mx"
    IMPLICIT_ADDRESS_FALLBACK = "implicit_address_fallback"
    NULL_MX = "null_mx"
    NXDOMAIN = "nxdomain"
    NO_ROUTE = "no_route"
    TEMPORARY_FAILURE = "temporary_dns_failure"


class SmtpStatus(StrEnum):
    NOT_ATTEMPTED = "not_attempted"
    ACCEPTED = "accepted"
    RECIPIENT_REJECTED = "recipient_rejected"
    TEMPORARY = "temporary"
    POLICY_REJECTED = "policy_rejected"
    UNAVAILABLE = "unavailable"


class CatchAllStatus(StrEnum):
    NOT_CHECKED = "not_checked"
    NOT_CATCH_ALL = "not_catch_all"
    CATCH_ALL = "catch_all"
    INCONCLUSIVE = "inconclusive"


class ReservationStatus(StrEnum):
    NONE = "none"
    RESERVING = "reserving"
    RESERVED = "reserved"
    TARGET_FULL = "target_full"


class DeliveryStatus(StrEnum):
    NOT_READY = "not_ready"
    PENDING = "pending"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    RETRY = "retry"
    FAILED = "failed"


class ZipProgress(BaseModel):
    """Durable, validated progress for one requested ZIP."""

    model_config = ConfigDict(extra="forbid")

    zip_code: ZipCode
    status: ZipStatus = ZipStatus.PENDING
    discovered_count: int = Field(default=0, ge=0)
    verified_count: int = Field(default=0, ge=0)
    reserved_count: int = Field(default=0, ge=0)
    serper_pages_requested: int = Field(default=0, ge=0)
    google_places_pages_requested: int = Field(default=0, ge=0)
    discovery_provider: str = "serper_maps"
    google_places_next_page_token: str | None = None
    discovery_query_index: int = Field(default=0, ge=0)
    discovery_query_terms: list[str] = Field(default_factory=list, max_length=4)
    discovery_next_page: int = Field(default=1, ge=1)
    discovery_stale_pages: int = Field(default=0, ge=0)
    discovery_exhausted: bool = False
    discovery_location_bias: str | None = None
    discovery_last_page_signature: str | None = None
    discovery_last_error: str | None = None
    failure_summary: str | None = None


class ZipState(RootModel[dict[ZipCode, ZipProgress]]):
    """Validated mapping whose keys must match their nested ZIP values."""

    def model_post_init(self, __context: object) -> None:
        mismatches = [key for key, value in self.root.items() if key != value.zip_code]
        if mismatches:
            raise ValueError("ZIP state keys must match nested zip_code values")


class EmailCandidateRecord(BaseModel):
    """Concise website evidence for one syntactically plausible email."""

    model_config = ConfigDict(extra="forbid")

    email: NonEmptyText
    normalized_email: NonEmptyText
    source_url: HttpUrl
    source_type: NonEmptyText
    same_domain: bool
    score: int = Field(ge=0)
    first_seen_order: int = Field(ge=0)
    occurrences: int = Field(ge=1)


class EmailVerificationRecord(BaseModel):
    """Persisted summary of one later verification attempt."""

    model_config = ConfigDict(extra="forbid")

    email: NonEmptyText
    normalized_email: NonEmptyText
    classification: EmailClassification
    syntax_valid: bool
    disposable: bool = False
    dns_status: DnsMailStatus | None = None
    mx_hosts_checked: list[NonEmptyText] = Field(default_factory=list)
    smtp_attempted: bool = False
    smtp_status: SmtpStatus = SmtpStatus.NOT_ATTEMPTED
    smtp_code: int | None = Field(default=None, ge=100, le=599)
    catch_all_status: CatchAllStatus = CatchAllStatus.NOT_CHECKED
    reason_codes: list[NonEmptyText] = Field(default_factory=list)
    verified_at: datetime | None = None


class JobCreate(BaseModel):
    """Validated values required to persist a new job."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_id: UUID = UUID(int=0)
    correlation_id: NonEmptyText = Field(max_length=100)
    owner_user_id: UUID = UUID(int=0)
    request_source: RequestSource
    requested_total: int = Field(gt=0)
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)
    requested_zip_codes: list[ZipCode] = Field(min_length=1)
    zip_state: ZipState

    @model_validator(mode="after")
    def validate_zip_state(self) -> JobCreate:
        if len(self.requested_zip_codes) != len(set(self.requested_zip_codes)):
            raise ValueError("requested_zip_codes must not contain duplicates")
        if set(self.requested_zip_codes) != set(self.zip_state.root):
            raise ValueError("zip_state must contain exactly the requested ZIP codes")
        return self


class CandidateCreate(BaseModel):
    """Validated values required to persist a discovered candidate."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_id: UUID = UUID(int=0)
    owner_user_id: UUID = UUID(int=0)
    job_id: UUID
    discovery_provider: NonEmptyText = Field(max_length=50)
    provider_place_id: str | None = Field(default=None, min_length=1, max_length=255)
    business_name: NonEmptyText = Field(max_length=300)
    normalized_business_name: NonEmptyText = Field(max_length=300)
    address: NonEmptyText = Field(max_length=500)
    normalized_address: NonEmptyText = Field(max_length=500)
    zip_code: ZipCode
    phone: str | None = Field(default=None, min_length=1, max_length=64)
    normalized_phone: str | None = Field(default=None, min_length=1, max_length=32)
    website: str | None = Field(default=None, min_length=1, max_length=2048)
    domain: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=255)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    discovered_email_candidates: list[EmailCandidateRecord] = Field(default_factory=list)
    email_verification_evidence: list[EmailVerificationRecord] = Field(default_factory=list)


JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.PENDING: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.FAILED}),
    JobStatus.RUNNING: frozenset(
        {
            JobStatus.COMPLETED,
            JobStatus.PARTIALLY_COMPLETED,
            JobStatus.CANCELLED,
            JobStatus.FAILED,
        }
    ),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.PARTIALLY_COMPLETED: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}

CANDIDATE_TRANSITIONS: dict[CandidateStatus, frozenset[CandidateStatus]] = {
    CandidateStatus.DISCOVERED: frozenset(
        {
            CandidateStatus.FILTERED,
            CandidateStatus.CRAWLING,
            CandidateStatus.REJECTED,
            CandidateStatus.FAILED,
        }
    ),
    CandidateStatus.FILTERED: frozenset(
        {CandidateStatus.CRAWLING, CandidateStatus.REJECTED, CandidateStatus.FAILED}
    ),
    CandidateStatus.CRAWLING: frozenset(
        {CandidateStatus.EMAIL_FOUND, CandidateStatus.REJECTED, CandidateStatus.FAILED}
    ),
    CandidateStatus.EMAIL_FOUND: frozenset(
        {CandidateStatus.VERIFYING, CandidateStatus.REJECTED, CandidateStatus.FAILED}
    ),
    CandidateStatus.VERIFYING: frozenset(
        {CandidateStatus.VERIFIED, CandidateStatus.REJECTED, CandidateStatus.FAILED}
    ),
    CandidateStatus.VERIFIED: frozenset(
        {CandidateStatus.RESERVED, CandidateStatus.REJECTED, CandidateStatus.FAILED}
    ),
    CandidateStatus.RESERVED: frozenset({CandidateStatus.PENDING_DELIVERY, CandidateStatus.FAILED}),
    CandidateStatus.PENDING_DELIVERY: frozenset(
        {CandidateStatus.DELIVERING, CandidateStatus.FAILED}
    ),
    CandidateStatus.DELIVERING: frozenset(
        {CandidateStatus.DELIVERED, CandidateStatus.RETRY, CandidateStatus.FAILED}
    ),
    CandidateStatus.RETRY: frozenset({CandidateStatus.DELIVERING, CandidateStatus.FAILED}),
    CandidateStatus.DELIVERED: frozenset(),
    CandidateStatus.REJECTED: frozenset(),
    CandidateStatus.FAILED: frozenset(),
}


def validate_job_transition(current: JobStatus, target: JobStatus) -> None:
    if target not in JOB_TRANSITIONS[current]:
        raise ValueError(f"invalid job transition: {current.value} -> {target.value}")


def validate_candidate_transition(current: CandidateStatus, target: CandidateStatus) -> None:
    if target not in CANDIDATE_TRANSITIONS[current]:
        raise ValueError(f"invalid candidate transition: {current.value} -> {target.value}")
