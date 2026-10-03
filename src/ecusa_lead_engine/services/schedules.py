"""Application services for schedule CRUD and job creation."""

from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from ecusa_lead_engine.db.models import Schedule
from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.models.schedules import (
    ScheduleCreate,
    ScheduleResponse,
    ScheduleUpdate,
)
from ecusa_lead_engine.repositories.schedules import ScheduleRepository
from ecusa_lead_engine.services.jobs import JobCreationService
from ecusa_lead_engine.services.recurrence import calculate_next_run


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class ScheduleService:
    """Coordinate validated definitions and job creation without running scraper work."""

    def __init__(
        self,
        repository: ScheduleRepository,
        job_creation: JobCreationService,
        clock: Clock | None = None,
    ) -> None:
        self._repository = repository
        self._job_creation = job_creation
        self._clock = clock or SystemClock()

    async def create(self, values: ScheduleCreate) -> ScheduleResponse:
        next_run_at = calculate_next_run(values, self._clock.now()) if values.enabled else None
        schedule = await self._repository.create(values, next_run_at)
        return schedule_response(schedule)

    async def get(self, schedule_id: UUID, company_id: UUID | None = None) -> ScheduleResponse:
        return schedule_response(
            await self._repository.require(schedule_id)
            if company_id is None
            else await self._repository.require(schedule_id, company_id)
        )

    async def list(self, company_id: UUID | None = None) -> list[ScheduleResponse]:
        schedules = (
            await self._repository.list()
            if company_id is None
            else await self._repository.list(company_id)
        )
        return [schedule_response(schedule) for schedule in schedules]

    async def update(
        self, schedule_id: UUID, patch: ScheduleUpdate, company_id: UUID | None = None
    ) -> ScheduleResponse:
        schedule = (
            await self._repository.require(schedule_id)
            if company_id is None
            else await self._repository.require(schedule_id, company_id)
        )
        definition = schedule_definition(schedule)
        merged = definition.model_dump()
        merged.update(patch.model_dump(exclude_unset=True))
        validated = ScheduleCreate.model_validate(merged)
        next_run_at = (
            calculate_next_run(validated, self._clock.now()) if validated.enabled else None
        )
        schedule = await self._repository.update(
            schedule,
            validated.model_dump(),
            next_run_at,
        )
        return schedule_response(schedule)

    async def run_now(self, schedule_id: UUID, company_id: UUID | None = None) -> JobResponse:
        schedule = (
            await self._repository.require(schedule_id)
            if company_id is None
            else await self._repository.require(schedule_id, company_id)
        )
        job = await self._job_creation.create(
            schedule_request(schedule),
            RequestSource.SCHEDULE,
        )
        await self._repository.record_last_created_job(schedule, job.job_id)
        return job


def schedule_definition(schedule: Schedule) -> ScheduleCreate:
    return ScheduleCreate(
        company_id=getattr(schedule, "company_id", None),
        name=schedule.name,
        enabled=schedule.enabled,
        recurrence_type=schedule.recurrence_type,
        timezone=schedule.timezone,
        one_time_at=_aware_utc(schedule.one_time_at),
        time_of_day=schedule.time_of_day,
        weekdays=schedule.weekdays,
        target_leads=schedule.target_leads,
        zip_codes=schedule.zip_codes,
        business_types=schedule.business_types,
        exclusions=schedule.exclusions,
        user_id=schedule.owner_user_id,
    )


def schedule_request(schedule: Schedule) -> ScrapeRequest:
    return ScrapeRequest(
        company_id=getattr(schedule, "company_id", None),
        target_leads=schedule.target_leads,
        zip_codes=schedule.zip_codes,
        business_types=schedule.business_types,
        exclusions=schedule.exclusions,
        user_id=schedule.owner_user_id,
    )


def schedule_response(schedule: Schedule) -> ScheduleResponse:
    definition = schedule_definition(schedule)
    return ScheduleResponse(
        **definition.model_dump(),
        schedule_id=schedule.id,
        next_run_at=_aware_utc(schedule.next_run_at),
        last_run_at=_aware_utc(schedule.last_run_at),
        last_created_job_id=schedule.last_created_job_id,
        created_at=_aware_utc(schedule.created_at),
        updated_at=_aware_utc(schedule.updated_at),
    )


def occurrence_correlation_id(schedule_id: UUID, scheduled_for: datetime) -> str:
    occurrence = _aware_utc(scheduled_for)
    assert occurrence is not None
    return f"schedule:{schedule_id}:{occurrence.strftime('%Y%m%dT%H%M%S%fZ')}"


def _aware_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
