"""Typed outbound contract for advisory .NET job-progress notifications."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import ZipCode


class JobProgressEvent(BaseModel):
    """Exact camelCase payload accepted by the internal .NET progress endpoint."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID = Field(default=UUID(int=0), exclude=True)
    event_id: UUID = Field(serialization_alias="eventId")
    event_type: Literal["lead_search_job_progress"] = Field(
        default="lead_search_job_progress",
        serialization_alias="eventType",
    )
    occurred_at: datetime = Field(serialization_alias="occurredAt")
    job_id: UUID = Field(serialization_alias="jobId")
    status: JobStatus
    target_leads: int = Field(serialization_alias="targetLeads")
    verified_leads: int = Field(serialization_alias="verifiedLeads")
    reserved_leads: int = Field(serialization_alias="reservedLeads")
    delivered_leads: int = Field(serialization_alias="deliveredLeads")
    serper_requests: int = Field(serialization_alias="serperRequests")
    current_zip: ZipCode | None = Field(serialization_alias="currentZip")
    total_zips: int = Field(serialization_alias="totalZips")
    exhausted_zips: int = Field(serialization_alias="exhaustedZips")
    failure_summary: str | None = Field(serialization_alias="failureSummary")
