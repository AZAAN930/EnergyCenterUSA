"""Focused SQL Server persistence for durable schedules."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from ecusa_lead_engine.db.models import SYSTEM_USER_ID, Schedule
from ecusa_lead_engine.models.schedules import ScheduleCreate
from ecusa_lead_engine.repositories.errors import RecordNotFoundError

DUE_LOCK_HINT = "WITH (UPDLOCK, READPAST, ROWLOCK)"


def build_due_schedule_statement(now_utc: datetime) -> Select[tuple[Schedule]]:
    """Build the ordered, row-locking claim used inside one caller transaction."""
    return (
        select(Schedule)
        .with_hint(Schedule, DUE_LOCK_HINT, dialect_name="mssql")
        .where(
            Schedule.enabled == true(),
            Schedule.next_run_at.is_not(None),
            Schedule.next_run_at <= _database_datetime(now_utc),
        )
        .order_by(Schedule.next_run_at, Schedule.id)
        .limit(1)
    )


class ScheduleRepository:
    """Schedule persistence with transaction ownership retained by the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, values: ScheduleCreate, next_run_at: datetime | None) -> Schedule:
        if values.company_id is None or values.user_id is None:
            raise ValueError("trusted company_id and user_id are required")
        payload = values.model_dump()
        owner_user_id = values.user_id or SYSTEM_USER_ID
        payload["one_time_at"] = _database_datetime(values.one_time_at)
        schedule = Schedule(
            **payload,
            owner_user_id=owner_user_id,
            next_run_at=_database_datetime(next_run_at),
        )
        self._session.add(schedule)
        await self._session.flush()
        await self._session.refresh(schedule)
        return schedule

    async def get(self, schedule_id: UUID, company_id: UUID | None = None) -> Schedule | None:
        statement = select(Schedule).where(Schedule.id == schedule_id)
        if company_id is not None:
            statement = statement.where(Schedule.company_id == company_id)
        return (await self._session.scalars(statement)).one_or_none()

    async def require(self, schedule_id: UUID, company_id: UUID | None = None) -> Schedule:
        schedule = await self.get(schedule_id, company_id)
        if schedule is None:
            raise RecordNotFoundError(f"schedule {schedule_id} was not found")
        return schedule

    async def list(self, company_id: UUID | None = None) -> list[Schedule]:
        statement = select(Schedule).order_by(Schedule.created_at, Schedule.id)
        if company_id is not None:
            statement = statement.where(Schedule.company_id == company_id)
        return list((await self._session.scalars(statement)).all())

    async def update(
        self,
        schedule: Schedule,
        values: dict[str, Any],
        next_run_at: datetime | None,
    ) -> Schedule:
        values.pop("user_id", None)
        for name, value in values.items():
            setattr(schedule, name, value)
        schedule.one_time_at = _database_datetime(schedule.one_time_at)
        schedule.next_run_at = _database_datetime(next_run_at)
        schedule.updated_at = text("SYSUTCDATETIME()")
        await self._session.flush()
        await self._session.refresh(schedule)
        return schedule

    async def find_due(self, now_utc: datetime) -> Schedule | None:
        return await self._session.scalar(build_due_schedule_statement(now_utc))

    async def enable(self, schedule: Schedule, next_run_at: datetime) -> Schedule:
        return await self.update(schedule, {"enabled": True}, next_run_at)

    async def disable(self, schedule: Schedule) -> Schedule:
        return await self.update(schedule, {"enabled": False}, None)

    async def advance_after_occurrence(
        self,
        schedule: Schedule,
        *,
        scheduled_for: datetime,
        next_run_at: datetime | None,
        created_job_id: UUID,
        disable: bool,
    ) -> None:
        schedule.last_run_at = _database_datetime(scheduled_for)
        schedule.last_created_job_id = created_job_id
        schedule.next_run_at = _database_datetime(next_run_at)
        schedule.enabled = not disable
        schedule.updated_at = text("SYSUTCDATETIME()")
        await self._session.flush()

    async def record_last_created_job(self, schedule: Schedule, job_id: UUID) -> None:
        schedule.last_created_job_id = job_id
        schedule.updated_at = text("SYSUTCDATETIME()")
        await self._session.flush()
        await self._session.refresh(schedule)


def _database_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)
