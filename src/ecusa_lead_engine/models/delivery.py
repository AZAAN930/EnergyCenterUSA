"""Typed durable-delivery contracts."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DeliveryDisposition(StrEnum):
    DELIVERED = "delivered"
    RETRY = "retry"
    TERMINAL_FAILURE = "terminal_failure"
    CONFLICT = "conflict"
    BUSINESS_DUPLICATE = "business_duplicate"
    EMAIL_SUPPRESSED = "email_suppressed"


class DeliveryAttemptResult(BaseModel):
    """Sanitized result of one .NET prospect API attempt."""

    model_config = ConfigDict(extra="forbid")

    disposition: DeliveryDisposition
    http_status: int | None = Field(default=None, ge=100, le=599)
    retry_after_seconds: float | None = Field(default=None, ge=0)
    detail: str | None = Field(default=None, max_length=500)
