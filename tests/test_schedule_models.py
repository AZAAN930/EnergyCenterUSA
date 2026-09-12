"""Tests for schedule definition validation."""

from datetime import UTC, datetime, time

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.models.schedules import RecurrenceType, ScheduleCreate, Weekday


def schedule_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "recurrence_type": RecurrenceType.DAILY,
        "timezone": "America/New_York",
        "time_of_day": time(9, 0),
        "target_leads": 10,
        "zip_codes": ["01234"],
    }
    values.update(overrides)
    return values


def test_one_time_schedule_requires_aware_execution_time() -> None:
    schedule = ScheduleCreate(
        **schedule_values(
            recurrence_type=RecurrenceType.ONE_TIME,
            time_of_day=None,
            one_time_at=datetime(2026, 9, 7, 12, 0, tzinfo=UTC),
        )
    )

    assert schedule.one_time_at == datetime(2026, 9, 7, 12, 0, tzinfo=UTC)


def test_daily_schedule_rejects_weekdays() -> None:
    with pytest.raises(ValidationError, match="daily schedules cannot"):
        ScheduleCreate(**schedule_values(weekdays=[Weekday.MONDAY]))


def test_weekly_schedule_requires_one_or_more_weekdays() -> None:
    with pytest.raises(ValidationError, match="at least one weekday"):
        ScheduleCreate(**schedule_values(recurrence_type=RecurrenceType.WEEKLY))


def test_weekly_schedule_normalizes_multiple_weekdays() -> None:
    schedule = ScheduleCreate(
        **schedule_values(
            recurrence_type=RecurrenceType.WEEKLY,
            weekdays=[Weekday.FRIDAY, Weekday.MONDAY, Weekday.FRIDAY],
        )
    )

    assert schedule.weekdays == [Weekday.MONDAY, Weekday.FRIDAY]


def test_schedule_rejects_invalid_timezone() -> None:
    with pytest.raises(ValidationError, match="valid IANA timezone"):
        ScheduleCreate(**schedule_values(timezone="Not/A_Timezone"))


def test_schedule_reuses_scrape_request_normalization() -> None:
    schedule = ScheduleCreate(
        **schedule_values(
            zip_codes=[" 01234 ", "01234", "45001"],
            business_types=[" restaurant "],
            exclusions=[],
        )
    )

    assert schedule.zip_codes == ["01234", "45001"]
    assert schedule.business_types == ["restaurant"]
    assert schedule.exclusions == []
