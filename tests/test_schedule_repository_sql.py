"""Tests for SQL Server due-schedule claiming without a database connection."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.dialects import mssql

from ecusa_lead_engine.repositories.schedules import build_due_schedule_statement


def test_due_schedule_statement_uses_atomic_sql_server_claim_hints() -> None:
    statement = build_due_schedule_statement(datetime(2026, 9, 7, tzinfo=UTC))
    sql = str(statement.compile(dialect=mssql.dialect(), compile_kwargs={"literal_binds": True}))

    assert "TOP 1" in sql
    assert "WITH (UPDLOCK, READPAST, ROWLOCK)" in sql
    assert "lead_scraper.schedules.enabled = 1" in sql
    assert "lead_scraper.schedules.next_run_at <=" in sql
    assert "ORDER BY lead_scraper.schedules.next_run_at" in sql


def test_worker_wraps_each_claim_and_job_creation_in_one_transaction() -> None:
    worker = Path("src/ecusa_lead_engine/workers/scheduler.py").read_text()

    assert "async with self._session_factory.begin() as session:" in worker
    assert "ScheduleRepository(session)" in worker
    assert "JobCreationService(JobRepository(session))" in worker
