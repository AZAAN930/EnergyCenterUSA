"""Typed outcomes returned by the non-sending email verifier."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ecusa_lead_engine.models.persistence import CandidateStatus, EmailVerificationRecord


class CandidateVerificationResult(BaseModel):
    """Summary of one bounded, ordered candidate verification run."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: UUID
    emails_considered: int = Field(ge=0)
    emails_checked: int = Field(ge=0)
    verified_email: str | None = None
    verified: bool
    authoritative_duplicate_checked: bool = False
    rejected_count: int = Field(ge=0)
    uncertain_count: int = Field(ge=0)
    dns_attempts: int = Field(ge=0)
    smtp_attempts: int = Field(ge=0)
    catch_all_checks: int = Field(ge=0)
    final_disposition: CandidateStatus
    evidence: list[EmailVerificationRecord]
    duration: float = Field(ge=0)
