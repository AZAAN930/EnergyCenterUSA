"""Deterministic IANA-timezone recurrence calculations."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from ecusa_lead_engine.models.schedules import RecurrenceType, ScheduleCreate


def calculate_next_run(schedule: ScheduleCreate, after_utc: datetime) -> datetime:
    """Return the first configured occurrence strictly after an aware UTC instant."""
    after = _require_utc(after_utc)
    if schedule.recurrence_type is RecurrenceType.ONE_TIME:
        assert schedule.one_time_at is not None
        return schedule.one_time_at.astimezone(UTC)

    zone = ZoneInfo(schedule.timezone)
    local_after = after.astimezone(zone)
    allowed = (
        set(range(7))
        if schedule.recurrence_type is RecurrenceType.DAILY
        else set(schedule.weekdays)
    )
    for offset in range(8):
        day = local_after.date() + timedelta(days=offset)
        if day.weekday() not in allowed:
            continue
        candidate = _resolve_local(schedule, day)
        if candidate > after:
            return candidate
    raise RuntimeError("validated recurrence did not produce a next occurrence")


def latest_due_occurrence(
    schedule: ScheduleCreate,
    first_due_utc: datetime,
    now_utc: datetime,
) -> datetime:
    """Select only the latest missed occurrence for bounded restart catch-up."""
    first_due = _require_utc(first_due_utc)
    now = _require_utc(now_utc)
    if first_due > now:
        raise ValueError("schedule is not due")
    if schedule.recurrence_type is RecurrenceType.ONE_TIME:
        return first_due

    zone = ZoneInfo(schedule.timezone)
    local_now = now.astimezone(zone)
    allowed = (
        set(range(7))
        if schedule.recurrence_type is RecurrenceType.DAILY
        else set(schedule.weekdays)
    )
    for offset in range(7):
        day = local_now.date() - timedelta(days=offset)
        if day.weekday() not in allowed:
            continue
        candidate = _resolve_local(schedule, day)
        if first_due <= candidate <= now:
            return candidate
    return first_due


def _resolve_local(schedule: ScheduleCreate, day: date) -> datetime:
    assert schedule.time_of_day is not None
    zone = ZoneInfo(schedule.timezone)
    naive = datetime.combine(day, schedule.time_of_day)
    for minute in range(181):
        wall_time = naive + timedelta(minutes=minute)
        candidates = []
        for fold in (0, 1):
            aware = wall_time.replace(tzinfo=zone, fold=fold)
            utc_value = aware.astimezone(UTC)
            if utc_value.astimezone(zone).replace(tzinfo=None) == wall_time:
                candidates.append(utc_value)
        if candidates:
            return min(candidates)
    raise RuntimeError("timezone transition could not be resolved")


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("current time must be timezone-aware")
    return value.astimezone(UTC)
