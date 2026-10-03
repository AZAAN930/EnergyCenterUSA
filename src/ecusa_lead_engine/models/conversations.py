"""Durable multi-turn conversational intake contracts."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import (
    RequestListItem,
    SearchQueryTerm,
    ZipCode,
    normalize_search_query_terms,
)

NonEmptyMessage = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

GENERIC_BUSINESS_TYPES = frozenset(
    {
        "business",
        "businesses",
        "commercial business",
        "commercial businesses",
        "company",
        "companies",
        "local businesses",
        "small businesses",
        "smb",
        "smbs",
    }
)


def canonicalize_business_types(values: list[str] | None) -> list[str] | None:
    """Remove generic discovery umbrellas while preserving ordered specific categories."""
    if values is None:
        return None
    canonical: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = " ".join(value.split())
        identity = normalized.casefold()
        if identity in GENERIC_BUSINESS_TYPES or identity in seen:
            continue
        seen.add(identity)
        canonical.append(normalized)
    return canonical


class ConversationStatus(StrEnum):
    COLLECTING = "collecting"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    JOB_CREATED = "job_created"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    FAILED = "failed"


CONVERSATION_TRANSITIONS: dict[ConversationStatus, frozenset[ConversationStatus]] = {
    ConversationStatus.COLLECTING: frozenset(
        {
            ConversationStatus.COLLECTING,
            ConversationStatus.AWAITING_CONFIRMATION,
            ConversationStatus.CANCELLED,
            ConversationStatus.EXPIRED,
            ConversationStatus.FAILED,
        }
    ),
    ConversationStatus.AWAITING_CONFIRMATION: frozenset(
        {
            ConversationStatus.COLLECTING,
            ConversationStatus.AWAITING_CONFIRMATION,
            ConversationStatus.JOB_CREATED,
            ConversationStatus.CANCELLED,
            ConversationStatus.EXPIRED,
            ConversationStatus.FAILED,
        }
    ),
    ConversationStatus.JOB_CREATED: frozenset({ConversationStatus.JOB_CREATED}),
    ConversationStatus.CANCELLED: frozenset({ConversationStatus.CANCELLED}),
    ConversationStatus.EXPIRED: frozenset({ConversationStatus.EXPIRED}),
    ConversationStatus.FAILED: frozenset({ConversationStatus.FAILED}),
}


def validate_conversation_transition(
    current: ConversationStatus,
    target: ConversationStatus,
) -> None:
    """Reject state changes outside the deterministic intake lifecycle."""
    if target not in CONVERSATION_TRANSITIONS[current]:
        raise ValueError(f"invalid conversation transition: {current.value} -> {target.value}")


class IntentAction(StrEnum):
    UPDATE_REQUEST = "update_request"
    CONFIRM = "confirm"
    CANCEL = "cancel"
    STATUS = "status"
    UNKNOWN = "unknown"


class IntentField(StrEnum):
    TARGET_LEADS = "target_leads"
    ZIP_CODES = "zip_codes"
    LOCATION = "location"
    BUSINESS_TYPES = "business_types"
    EXCLUSIONS = "exclusions"


class ConversationMissingField(StrEnum):
    TARGET_LEADS = "target_leads"
    LOCATION = "location"


class IntentPatch(BaseModel):
    """Strict LLM output containing only fields supplied in the current message."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
        json_schema_extra={"required": ["action", "provided_fields"]},
    )

    action: IntentAction
    provided_fields: list[IntentField] = Field(default_factory=list)
    target_leads: int | None = Field(default=None, gt=0)
    zip_codes: list[str] | None = None
    location: str | None = Field(default=None, min_length=1, max_length=200)
    business_types: list[RequestListItem] | None = None
    exclusions: list[RequestListItem] | None = None
    search_query_terms: list[SearchQueryTerm] = Field(default_factory=list, max_length=4)
    assistant_message: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("business_types")
    @classmethod
    def normalize_business_types(
        cls,
        values: list[str] | None,
    ) -> list[str] | None:
        return canonicalize_business_types(values)

    @field_validator("search_query_terms")
    @classmethod
    def normalize_queries(cls, values: list[str]) -> list[str]:
        return normalize_search_query_terms(values)

    @model_validator(mode="after")
    def validate_patch_shape(self) -> IntentPatch:
        if len(self.provided_fields) != len(set(self.provided_fields)):
            raise ValueError("provided_fields must not contain duplicates")
        values = {
            IntentField.TARGET_LEADS: self.target_leads,
            IntentField.ZIP_CODES: self.zip_codes,
            IntentField.LOCATION: self.location,
            IntentField.BUSINESS_TYPES: self.business_types,
            IntentField.EXCLUSIONS: self.exclusions,
        }
        supplied = set(self.provided_fields)
        if self.action is not IntentAction.UPDATE_REQUEST and supplied:
            raise ValueError("only update_request may provide request fields")
        for field, value in values.items():
            if field in supplied and value is None:
                raise ValueError(f"{field.value} was declared provided but has no value")
            if field not in supplied and value is not None:
                raise ValueError(f"{field.value} has a value but was not declared provided")
        if self.search_query_terms and IntentField.BUSINESS_TYPES not in supplied:
            raise ValueError("search_query_terms require newly provided business_types")
        return self


class PendingConversationRequest(BaseModel):
    """Authoritative accumulated request state; history is never authoritative."""

    model_config = ConfigDict(extra="forbid")

    target_leads: int | None = Field(default=None, gt=0)
    user_zip_codes: list[ZipCode] = Field(default_factory=list)
    location: str | None = Field(default=None, max_length=200)
    resolved_zip_codes: list[ZipCode] = Field(default_factory=list)
    resolved_location: str | None = Field(default=None, max_length=200)
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)
    search_query_terms: list[SearchQueryTerm] = Field(default_factory=list, max_length=4)

    @field_validator("business_types")
    @classmethod
    def normalize_business_types(cls, values: list[str]) -> list[str]:
        return canonicalize_business_types(values) or []

    @field_validator("search_query_terms")
    @classmethod
    def normalize_queries(cls, values: list[str]) -> list[str]:
        return normalize_search_query_terms(values)

    @property
    def usable_zip_codes(self) -> list[ZipCode]:
        return self.user_zip_codes or self.resolved_zip_codes

    @property
    def missing_fields(self) -> list[ConversationMissingField]:
        missing: list[ConversationMissingField] = []
        if self.target_leads is None:
            missing.append(ConversationMissingField.TARGET_LEADS)
        if not self.usable_zip_codes:
            missing.append(ConversationMissingField.LOCATION)
        return missing


class ConversationMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: NonEmptyMessage
    job_id: UUID | None = None
    job_status: JobStatus | None = None
    target_leads: int | None = Field(default=None, ge=0)
    delivered_leads: int | None = Field(default=None, ge=0)


class RequestSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_leads: int | None = None
    zip_codes: list[ZipCode] = Field(default_factory=list)
    location: str | None = None
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)


class ConversationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    state: ConversationStatus
    assistant_message: str
    missing_fields: list[ConversationMissingField] = Field(default_factory=list)
    structured_request: RequestSummary
    job_id: UUID | None = None


class ConversationRecoveryResponse(BaseModel):
    """Authoritative persisted conversation snapshot for reconnect recovery."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    state: ConversationStatus
    messages: list[ConversationMessage] = Field(default_factory=list)
    missing_fields: list[ConversationMissingField] = Field(default_factory=list)
    structured_request: RequestSummary
    job_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    is_expired: bool


class ConversationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID
    title: str = Field(min_length=1, max_length=100)
    state: ConversationStatus
    job_id: UUID | None = None
    updated_at: datetime


class ProcessedConversationMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_message_id: str = Field(min_length=1, max_length=100)
    response: ConversationResponse


class ConversationMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_id: UUID | None = None
    conversation_id: UUID | None = None
    client_message_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=20_000)
    trusted_location_hint: str | None = Field(default=None, min_length=1, max_length=200)
    user_id: UUID | None = None
    daily_prospect_limit: int | None = Field(default=None, ge=1, le=100_000)


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_at: datetime
    company_id: UUID = UUID(int=0)
