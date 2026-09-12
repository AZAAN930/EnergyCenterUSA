"""Tests for deterministic UTC recurrence and restart catch-up."""

from datetime import UTC, datetime, time

from ecusa_lead_engine.models.schedules import RecurrenceType, ScheduleCreate, Weekday
from ecusa_lead_engine.services.recurrence import calculate_next_run, latest_due_occurrence


def daily_schedule(at: time) -> ScheduleCreate:
    return ScheduleCreate(
        recurrence_type=RecurrenceType.DAILY,
        timezone="America/New_York",
        time_of_day=at,
        target_leads=1,
        zip_codes=["01234"],
    )


def test_daily_next_run_uses_configured_timezone() -> None:
    result = calculate_next_run(
        daily_schedule(time(9, 0)),
        datetime(2026, 1, 5, 13, 0, tzinfo=UTC),
    )

    assert result == datetime(2026, 1, 5, 14, 0, tzinfo=UTC)


def test_weekly_next_run_supports_multiple_weekdays() -> None:
    schedule = ScheduleCreate(
        recurrence_type=RecurrenceType.WEEKLY,
        timezone="America/New_York",
        time_of_day=time(9, 0),
        weekdays=[Weekday.MONDAY, Weekday.WEDNESDAY],
        target_leads=1,
        zip_codes=["01234"],
    )

    result = calculate_next_run(schedule, datetime(2026, 1, 5, 15, 0, tzinfo=UTC))

    assert result == datetime(2026, 1, 7, 14, 0, tzinfo=UTC)


def test_spring_forward_nonexistent_time_moves_to_first_valid_minute() -> None:
    result = calculate_next_run(
        daily_schedule(time(2, 30)),
        datetime(2026, 3, 8, 5, 0, tzinfo=UTC),
    )

    assert result == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)


def test_fall_back_ambiguous_time_uses_first_occurrence() -> None:
    result = calculate_next_run(
        daily_schedule(time(1, 30)),
        datetime(2026, 11, 1, 4, 0, tzinfo=UTC),
    )

    assert result == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)


def test_restart_catch_up_selects_latest_missed_occurrence_once() -> None:
    schedule = daily_schedule(time(9, 0))
    first_due = datetime(2026, 1, 1, 14, 0, tzinfo=UTC)
    restarted_at = datetime(2026, 1, 5, 16, 0, tzinfo=UTC)

    result = latest_due_occurrence(schedule, first_due, restarted_at)

    assert result == datetime(2026, 1, 5, 14, 0, tzinfo=UTC)
