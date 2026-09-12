"""Tests for schedule lifecycle and job creation without SQL Server."""

from datetime import UTC, datetime, time
from uuid import UUID, uuid4

from ecusa_lead_engine.db.models import Job, Schedule
from ecusa_lead_engine.models.persistence import JobCreate, JobStatus
from ecusa_lead_engine.models.requests import RequestSource
from ecusa_lead_engine.models.schedules import RecurrenceType, ScheduleCreate, ScheduleUpdate
from ecusa_lead_engine.services.jobs import JobCreationService
from ecusa_lead_engine.services.scheduler import process_one_due_schedule
from ecusa_lead_engine.services.schedules import ScheduleService, occurrence_correlation_id

SCHEDULE_ID = UUID("00000000-0000-0000-0000-000000000010")


class FrozenClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def now(self) -> datetime:
        return self.value


class FakeScheduleRepository:
    def __init__(self, schedule: Schedule | None = None) -> None:
        self.schedule = schedule

    async def create(self, values: ScheduleCreate, next_run_at: datetime | None) -> Schedule:
        now = datetime(2026, 1, 5, 13, 0, tzinfo=UTC)
        payload = values.model_dump()
        owner_user_id = values.user_id or UUID(int=0)
        self.schedule = Schedule(
            id=SCHEDULE_ID,
            **payload,
            owner_user_id=owner_user_id,
            next_run_at=next_run_at,
            created_at=now,
            updated_at=now,
        )
        return self.schedule

    async def require(self, schedule_id: UUID) -> Schedule:
        assert schedule_id == SCHEDULE_ID
        assert self.schedule is not None
        return self.schedule

    async def list(self) -> list[Schedule]:
        return [self.schedule] if self.schedule is not None else []

    async def update(
        self,
        schedule: Schedule,
        values: dict[str, object],
        next_run_at: datetime | None,
    ) -> Schedule:
        values.pop("user_id", None)
        for name, value in values.items():
            setattr(schedule, name, value)
        schedule.next_run_at = next_run_at
        return schedule

    async def find_due(self, now_utc: datetime) -> Schedule | None:
        if (
            self.schedule is not None
            and self.schedule.enabled
            and self.schedule.next_run_at is not None
            and self.schedule.next_run_at <= now_utc
        ):
            return self.schedule
        return None

    async def advance_after_occurrence(
        self,
        schedule: Schedule,
        *,
        scheduled_for: datetime,
        next_run_at: datetime | None,
        created_job_id: UUID,
        disable: bool,
    ) -> None:
        schedule.last_run_at = scheduled_for
        schedule.next_run_at = next_run_at
        schedule.last_created_job_id = created_job_id
        schedule.enabled = not disable

    async def record_last_created_job(self, schedule: Schedule, job_id: UUID) -> None:
        schedule.last_created_job_id = job_id


class RecordingJobWriter:
    def __init__(self) -> None:
        self.values: list[JobCreate] = []

    async def create(self, values: JobCreate) -> Job:
        self.values.append(values)
        return Job(
            id=uuid4(),
            correlation_id=values.correlation_id,
            owner_user_id=values.owner_user_id,
            request_source=values.request_source.value,
            requested_total=values.requested_total,
            business_types=values.business_types,
            exclusions=values.exclusions,
            requested_zip_codes=values.requested_zip_codes,
            zip_state=values.zip_state,
            status=JobStatus.PENDING.value,
        )


def daily_definition(enabled: bool = True) -> ScheduleCreate:
    return ScheduleCreate(
        name="Morning leads",
        enabled=enabled,
        recurrence_type=RecurrenceType.DAILY,
        timezone="America/New_York",
        time_of_day=time(9, 0),
        target_leads=10,
        zip_codes=["01234"],
        business_types=["restaurant"],
    )


async def test_schedule_owner_is_preserved_on_created_jobs() -> None:
    owner_user_id = uuid4()
    repository = FakeScheduleRepository()
    writer = RecordingJobWriter()
    service = ScheduleService(repository, JobCreationService(writer))
    definition = daily_definition().model_copy(update={"user_id": owner_user_id})

    await service.create(definition)
    await service.run_now(SCHEDULE_ID)

    assert writer.values[0].owner_user_id == owner_user_id


async def test_create_disable_reenable_and_recalculate_next_run() -> None:
    clock = FrozenClock(datetime(2026, 1, 5, 13, 0, tzinfo=UTC))
    repository = FakeScheduleRepository()
    service = ScheduleService(repository, JobCreationService(RecordingJobWriter()), clock)

    created = await service.create(daily_definition())
    assert created.next_run_at == datetime(2026, 1, 5, 14, 0, tzinfo=UTC)

    disabled = await service.update(SCHEDULE_ID, ScheduleUpdate(enabled=False))
    assert disabled.enabled is False
    assert disabled.next_run_at is None

    clock.value = datetime(2026, 1, 5, 15, 0, tzinfo=UTC)
    enabled = await service.update(SCHEDULE_ID, ScheduleUpdate(enabled=True))
    assert enabled.enabled is True
    assert enabled.next_run_at == datetime(2026, 1, 6, 14, 0, tzinfo=UTC)


async def test_run_now_creates_unique_schedule_jobs_without_changing_next_run() -> None:
    repository = FakeScheduleRepository()
    writer = RecordingJobWriter()
    service = ScheduleService(
        repository,
        JobCreationService(writer),
        FrozenClock(datetime(2026, 1, 5, 13, 0, tzinfo=UTC)),
    )
    await service.create(daily_definition())
    original_next_run = repository.schedule.next_run_at  # type: ignore[union-attr]

    first = await service.run_now(SCHEDULE_ID)
    second = await service.run_now(SCHEDULE_ID)

    assert first.correlation_id != second.correlation_id
    assert all(values.request_source is RequestSource.SCHEDULE for values in writer.values)
    assert repository.schedule is not None
    assert repository.schedule.next_run_at == original_next_run
    assert repository.schedule.last_run_at is None


async def test_automatic_occurrence_uses_deterministic_id_and_latest_catch_up() -> None:
    first_due = datetime(2026, 1, 1, 14, 0, tzinfo=UTC)
    now = datetime(2026, 1, 5, 16, 0, tzinfo=UTC)
    definition = daily_definition()
    repository = FakeScheduleRepository(
        Schedule(
            id=SCHEDULE_ID,
            **definition.model_dump(exclude={"user_id"}),
            owner_user_id=definition.user_id or UUID(int=0),
            next_run_at=first_due,
            created_at=first_due,
            updated_at=first_due,
        )
    )
    writer = RecordingJobWriter()

    created = await process_one_due_schedule(
        repository,
        JobCreationService(writer),
        now,
    )

    expected_occurrence = datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
    assert created is True
    assert writer.values[0].correlation_id == occurrence_correlation_id(
        SCHEDULE_ID, expected_occurrence
    )
    assert repository.schedule is not None
    assert repository.schedule.last_run_at == expected_occurrence
    assert repository.schedule.next_run_at == datetime(2026, 1, 6, 14, 0, tzinfo=UTC)

    duplicate = await process_one_due_schedule(
        repository,
        JobCreationService(writer),
        now,
    )
    assert duplicate is False
    assert len(writer.values) == 1


async def test_one_time_occurrence_disables_schedule_after_job_creation() -> None:
    due = datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
    definition = ScheduleCreate(
        recurrence_type=RecurrenceType.ONE_TIME,
        timezone="America/New_York",
        one_time_at=due,
        target_leads=1,
        zip_codes=["01234"],
    )
    repository = FakeScheduleRepository(
        Schedule(
            id=SCHEDULE_ID,
            **definition.model_dump(exclude={"user_id"}),
            owner_user_id=definition.user_id or UUID(int=0),
            next_run_at=due,
            created_at=due,
            updated_at=due,
        )
    )

    await process_one_due_schedule(
        repository,
        JobCreationService(RecordingJobWriter()),
        due,
    )

    assert repository.schedule is not None
    assert repository.schedule.enabled is False
    assert repository.schedule.next_run_at is None
