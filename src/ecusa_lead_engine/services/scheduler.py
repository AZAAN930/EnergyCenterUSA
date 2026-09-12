"""Atomic persisted-schedule occurrence processing."""

from collections.abc import Callable
from datetime import datetime

from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.models.requests import RequestSource
from ecusa_lead_engine.models.schedules import RecurrenceType
from ecusa_lead_engine.repositories.schedules import ScheduleRepository
from ecusa_lead_engine.services.jobs import JobCreationService
from ecusa_lead_engine.services.recurrence import calculate_next_run, latest_due_occurrence
from ecusa_lead_engine.services.schedules import (
    occurrence_correlation_id,
    schedule_definition,
    schedule_request,
)


async def process_one_due_schedule(
    repository: ScheduleRepository,
    job_creation: JobCreationService,
    now_utc: datetime,
    created_job: Callable[[JobResponse], None] | None = None,
) -> bool:
    """Claim and process one due schedule inside the caller's transaction."""
    schedule = await repository.find_due(now_utc)
    if schedule is None or schedule.next_run_at is None:
        return False

    definition = schedule_definition(schedule)
    scheduled_for = latest_due_occurrence(definition, schedule.next_run_at, now_utc)
    job = await job_creation.create(
        schedule_request(schedule),
        RequestSource.SCHEDULE,
        correlation_id=occurrence_correlation_id(schedule.id, scheduled_for),
    )
    if created_job is not None:
        created_job(job)
    one_time = definition.recurrence_type is RecurrenceType.ONE_TIME
    next_run_at = None if one_time else calculate_next_run(definition, now_utc)
    await repository.advance_after_occurrence(
        schedule,
        scheduled_for=scheduled_for,
        next_run_at=next_run_at,
        created_job_id=job.job_id,
        disable=one_time,
    )
    return True
