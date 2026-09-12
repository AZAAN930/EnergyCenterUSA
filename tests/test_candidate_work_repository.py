"""Phase 3 durable candidate claim, fairness, and ownership guards."""

from pathlib import Path

from ecusa_lead_engine.db.models import Candidate, Conversation, Job, Schedule
from ecusa_lead_engine.repositories.candidates import CANDIDATE_WORK_CLAIM_SQL


def test_candidate_work_claim_is_atomic_leased_and_multi_process_safe() -> None:
    sql = " ".join(str(CANDIDATE_WORK_CLAIM_SQL).split()).casefold()

    assert "sys.sp_getapplock" in sql
    assert "@lockowner = 'transaction'" in sql
    assert "top (1)" in sql
    assert "updlock, readpast, rowlock" in sql
    assert "output inserted.id" in sql
    assert "work_lease_expires_at <= :now" in sql
    assert "work_attempts = work_attempts + 1" in sql
    assert "candidate.work_attempts < :max_attempts" in sql
    assert "work_claimed_at = :now" in sql


def test_candidate_claim_fails_closed_for_stopped_or_target_full_jobs() -> None:
    sql = str(CANDIDATE_WORK_CLAIM_SQL).casefold()

    assert "job.status = 'running'" in sql
    assert "job.reserved_count < job.requested_total" in sql


def test_candidate_claim_enforces_user_job_zip_bulkheads_and_rotation() -> None:
    sql = str(CANDIDATE_WORK_CLAIM_SQL).casefold()

    assert "user_job.owner_user_id = job.owner_user_id" in sql
    assert ") < :per_user_limit" in sql
    assert ") < :per_job_limit" in sql
    assert ") < :per_zip_limit" in sql
    assert "max(user_served.work_claimed_at)" in sql
    assert "max(job_served.work_claimed_at)" in sql
    assert "max(zip_served.work_claimed_at)" in sql


def test_phase_three_metadata_persists_identity_and_recovery_fields() -> None:
    assert {"owner_user_id"} <= set(Job.__table__.columns.keys())
    assert {"owner_user_id"} <= set(Conversation.__table__.columns.keys())
    assert {"owner_user_id"} <= set(Schedule.__table__.columns.keys())
    assert {
        "work_owner",
        "work_lease_expires_at",
        "work_claimed_at",
        "work_attempts",
        "next_work_attempt_at",
        "work_failure_code",
    } <= set(Candidate.__table__.columns.keys())
    checks = {constraint.name for constraint in Candidate.__table__.constraints}
    assert "ck_candidates_work_lease_pair" in checks


def test_phase_three_migration_owns_only_scraper_schema() -> None:
    migration = Path("alembic/versions/20260908_0004_add_candidate_work_leases.py").read_text()

    assert 'down_revision: str | Sequence[str] | None = "20260907_0003"' in migration
    assert 'SCHEMA = "lead_scraper"' in migration
    assert "lead_management" not in migration
    assert "app_config" not in migration
    assert '"auth"' not in migration
    assert "owner_user_id" in migration
    assert "work_lease_expires_at" in migration
    assert "work_claimed_at" in migration
    assert "00000000-0000-0000-0000-000000000000" in migration
    assert "SYSTEM_USER_ID_SQL = \"'" not in migration
