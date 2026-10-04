"""Stable API contracts for job creation and recovery."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import RequestListItem, ZipCode


class JobResponse(BaseModel):
    """Public representation of a persisted but not yet executing job."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID = Field(default=UUID(int=0), exclude=True)
    owner_user_id: UUID = Field(default=UUID(int=0), exclude=True)
    job_id: UUID
    correlation_id: str
    status: JobStatus
    target_leads: int
    zip_codes: list[ZipCode]
    business_types: list[RequestListItem]
    exclusions: list[RequestListItem]


class JobRecoveryResponse(BaseModel):
    """Authoritative durable job snapshot for reconnect recovery."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID = Field(default=UUID(int=0), exclude=True)
    job_id: UUID
    status: JobStatus
    target_leads: int
    verified_leads: int
    reserved_leads: int
    delivered_leads: int
    serper_requests: int
    current_zip: ZipCode | None
    total_zips: int
    exhausted_zips: int
    failure_summary: str | None
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    completed_at: datetime | None


class DailyProspectQuotaResponse(BaseModel):
    """Current UTC-day usage for one authenticated Prospect Finder owner."""

    model_config = ConfigDict(extra="forbid")

    daily_limit: int | None
    used_today: int = Field(ge=0)
    reserved: int = Field(ge=0)
    remaining: int | None = Field(default=None, ge=0)


NaturalLanguageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class NaturalLanguageJobRequest(BaseModel):
    """Natural-language input whose meaning is delegated only to an intent parser."""

    model_config = ConfigDict(extra="forbid")

    text: NaturalLanguageText = Field(max_length=4000)
    company_id: UUID | None = None
    user_id: UUID | None = None


class MissingFieldsResponse(BaseModel):
    """Structured response when an intent parser cannot establish required fields."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["missing_fields"] = "missing_fields"
    missing_fields: list[Literal["target_leads", "zip_codes"]]
