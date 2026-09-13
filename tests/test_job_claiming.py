"""Phase 11B SQL Server job ownership and recovery contract tests."""

from pathlib import Path

from ecusa_lead_engine.repositories.jobs import (
    JOB_CANCEL_SQL,
    JOB_CLAIM_BY_ID_SQL,
    JOB_CLAIM_SQL,
)


def normalized(statement: object) -> str:
    return " ".join(str(statement).lower().split())


def test_pending_job_claim_is_one_atomic_update() -> None:
    sql = normalized(JOB_CLAIM_SQL)

    assert "update job" in sql
    assert "output inserted.id" in sql
    assert "status = 'pending'" in sql


def test_claim_uses_sql_server_skip_locked_ownership_hints() -> None:
    sql = normalized(JOB_CLAIM_SQL)

    assert "updlock" in sql
    assert "readpast" in sql
    assert "rowlock" in sql


def test_stale_running_job_is_recoverable() -> None:
    sql = normalized(JOB_CLAIM_SQL)

    assert "status = 'running'" in sql
    assert "lease_expires_at is null or lease_expires_at <= :now" in sql
    assert "lease_owner = :lease_owner" in sql
    assert "coalesce(started_at" in sql


def test_cancelled_job_is_never_claimed_or_stale_recovered() -> None:
    for statement in (JOB_CLAIM_SQL, JOB_CLAIM_BY_ID_SQL):
        sql = normalized(statement)
        assert "status = 'pending'" in sql
        assert "status = 'running'" in sql
        assert "status = 'cancelled'" not in sql


def test_cancellation_is_one_guarded_atomic_update() -> None:
    sql = normalized(JOB_CANCEL_SQL)
    assert "with (updlock, rowlock)" in sql
    assert "status in ('pending', 'running')" in sql
    assert "delivered_count >= requested_total then 'completed'" in sql
    assert "else 'cancelled'" in sql
    assert "completed_at = sysutcdatetime()" in sql
    assert "output deleted.status" in sql
    assert sql.count("update ") == 1


def test_same_job_cannot_be_selected_then_updated_in_separate_statements() -> None:
    sql = normalized(JOB_CLAIM_SQL)

    assert sql.count("update ") == 1
    assert "inner join next_job" in sql


def test_manual_claim_is_restricted_to_supplied_job_id() -> None:
    sql = normalized(JOB_CLAIM_BY_ID_SQL)

    assert "where id = :job_id" in sql
    assert "readpast" not in sql


def test_job_claiming_never_references_dotnet_owned_schemas() -> None:
    source = Path("src/ecusa_lead_engine/repositories/jobs.py").read_text()

    assert "lead_management" not in source
    assert "auth." not in source
    assert "app_config" not in source
