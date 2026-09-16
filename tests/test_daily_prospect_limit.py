"""Focused guards for the Prospect Finder daily-limit boundary."""

from ecusa_lead_engine.repositories.errors import DailyProspectLimitExceededError
from ecusa_lead_engine.repositories.jobs import (
    DAILY_PROSPECT_CAPACITY_SQL,
    DAILY_PROSPECT_USAGE_SQL,
)


def test_daily_capacity_check_is_serialized_and_counts_only_delivered_prospects() -> None:
    sql = str(DAILY_PROSPECT_CAPACITY_SQL)

    assert "sys.sp_getapplock" in sql
    assert "@LockOwner = 'Transaction'" in sql
    assert ":daily_prospect_limit" in sql
    assert "auth." not in sql
    assert "candidate.processing_state = 'delivered'" in sql
    assert "active_job.status IN ('pending', 'running')" in sql
    assert "SYSUTCDATETIME()" in sql


def test_limit_error_reports_remaining_capacity() -> None:
    error = DailyProspectLimitExceededError(
        limit=100,
        used=72,
        reserved=20,
        requested=10,
    )

    assert error.remaining == 8
    assert str(error) == "You have 8 prospects remaining today. Request 8 or fewer."


def test_daily_usage_query_stays_inside_the_lead_engine_boundary() -> None:
    sql = str(DAILY_PROSPECT_USAGE_SQL)

    assert "auth." not in sql
    assert "app_config" not in sql
    assert "candidate.processing_state = 'delivered'" in sql
    assert "active_job.status IN ('pending', 'running')" in sql
    assert "SYSUTCDATETIME()" in sql
