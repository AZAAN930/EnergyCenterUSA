"""Validated schedule contracts for persistent Phase 4 recurrence."""

from __future__ import annotations

from datetime import UTC, datetime, time
from enum import IntEnum, StrEnum
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from ecusa_lead_engine.models.requests import RequestListItem, ScrapeRequest, ZipCode

ScheduleName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
TimezoneName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class RecurrenceType(StrEnum):
    ONE_TIME = "one_time"
    DAILY = "daily"
    WEEKLY = "weekly"


class Weekday(IntEnum):
    MONDAY = 0
    TUESDAY = 1
    WEDNESDAY = 2
    THURSDAY = 3
    FRIDAY = 4
    SATURDAY = 5
    SUNDAY = 6


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("timezone must be a valid IANA timezone identifier") from exc
    return value


class ScheduleCreate(BaseModel):
    """Complete validated definition for a durable schedule."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_id: UUID | None = None
    name: ScheduleName | None = None
    enabled: bool = True
    recurrence_type: RecurrenceType
    timezone: TimezoneName
    one_time_at: datetime | None = None
    time_of_day: time | None = None
    weekdays: list[Weekday] = Field(default_factory=list)
    target_leads: int = Field(gt=0)
    zip_codes: list[ZipCode] = Field(min_length=1)
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)
    user_id: UUID | None = Field(default=None, exclude=True)

    @field_validator("timezone")
    @classmethod
    def require_iana_timezone(cls, value: str) -> str:
        return validate_timezone(value)

    @field_validator("one_time_at")
    @classmethod
    def require_aware_execution_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("one_time_at must include a timezone offset")
        return value.astimezone(UTC) if value is not None else None

    @field_validator("time_of_day")
    @classmethod
    def require_local_wall_time(cls, value: time | None) -> time | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError("time_of_day must be a local wall time without an offset")
        return value

    @field_validator("weekdays")
    @classmethod
    def normalize_weekdays(cls, value: list[Weekday]) -> list[Weekday]:
        return sorted(set(value))

    @model_validator(mode="after")
    def validate_definition(self) -> ScheduleCreate:
        request = ScrapeRequest(
            target_leads=self.target_leads,
            zip_codes=self.zip_codes,
            business_types=self.business_types,
            exclusions=self.exclusions,
        )
        self.zip_codes = request.zip_codes
        self.business_types = request.business_types
        self.exclusions = request.exclusions
        if self.recurrence_type is RecurrenceType.ONE_TIME:
            if self.one_time_at is None:
                raise ValueError("one_time schedules require one_time_at")
            if self.time_of_day is not None or self.weekdays:
                raise ValueError("one_time schedules cannot define time_of_day or weekdays")
        elif self.recurrence_type is RecurrenceType.DAILY:
            if self.time_of_day is None:
                raise ValueError("daily schedules require time_of_day")
            if self.one_time_at is not None or self.weekdays:
                raise ValueError("daily schedules cannot define one_time_at or weekdays")
        elif self.time_of_day is None or not self.weekdays:
            raise ValueError("weekly schedules require time_of_day and at least one weekday")
        elif self.one_time_at is not None:
            raise ValueError("weekly schedules cannot define one_time_at")
        return self


class ScheduleUpdate(BaseModel):
    """Partial schedule update merged and revalidated against the stored definition."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: ScheduleName | None = None
    enabled: bool | None = None
    recurrence_type: RecurrenceType | None = None
    timezone: TimezoneName | None = None
    one_time_at: datetime | None = None
    time_of_day: time | None = None
    weekdays: list[Weekday] | None = None
    target_leads: int | None = Field(default=None, gt=0)
    zip_codes: list[ZipCode] | None = None
    business_types: list[RequestListItem] | None = None
    exclusions: list[RequestListItem] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_optional_timezone(cls, value: str | None) -> str | None:
        return validate_timezone(value) if value is not None else None

    @field_validator("one_time_at")
    @classmethod
    def validate_optional_execution_time(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("one_time_at must include a timezone offset")
        return value.astimezone(UTC) if value is not None else None

    @field_validator("time_of_day")
    @classmethod
    def validate_optional_wall_time(cls, value: time | None) -> time | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError("time_of_day must be a local wall time without an offset")
        return value


class ScheduleResponse(ScheduleCreate):
    """Stable public schedule representation with UTC operational timestamps."""

    schedule_id: UUID
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_created_job_id: UUID | None
    created_at: datetime
    updated_at: datetime
