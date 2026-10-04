"""Tests for scraper schema ownership, constraints, and indexes."""

from pathlib import Path

from ecusa_lead_engine.db.base import SCRAPER_SCHEMA, Base
from ecusa_lead_engine.db.models import Candidate, Conversation, Job, Schedule


def test_metadata_contains_exactly_four_scraper_owned_tables() -> None:
    assert set(Base.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }
    assert {
        Job.__table__.schema,
        Candidate.__table__.schema,
        Schedule.__table__.schema,
        Conversation.__table__.schema,
    } == {SCRAPER_SCHEMA}


def test_candidate_duplicate_indexes_match_policy() -> None:
    indexes = {index.name: index for index in Candidate.__table__.indexes}

    assert indexes["uq_candidates_job_provider_place"].unique
    assert indexes["uq_candidates_company_reserved_email"].unique
    assert indexes["uq_candidates_company_reserved_phone"].unique
    assert indexes["uq_candidates_company_reserved_business_identity"].unique
    assert not any(
        index.unique and [column.name for column in index.columns] == ["domain"]
        for index in indexes.values()
    )


def test_json_columns_have_isjson_constraints() -> None:
    job_checks = {constraint.name for constraint in Job.__table__.constraints}
    candidate_checks = {constraint.name for constraint in Candidate.__table__.constraints}

    assert "ck_jobs_business_types_json" in job_checks
    assert "ck_jobs_exclusions_json" in job_checks
    assert "ck_jobs_requested_zips_json" in job_checks
    assert "ck_jobs_zip_state_json" in job_checks
    assert "ck_candidates_email_candidates_json" in candidate_checks
    assert "ck_candidates_email_evidence_json" in candidate_checks
    assert "ck_candidates_accepted_email_verified" in candidate_checks


def test_jobs_persist_complete_normalized_request() -> None:
    columns = Job.__table__.columns

    assert "business_type" not in columns
    assert columns["business_types"].type.impl.length is None
    assert columns["exclusions"].type.impl.length is None
    assert not columns["business_types"].nullable
    assert not columns["exclusions"].nullable
    assert not columns["owner_user_id"].nullable


def test_check_constraint_names_have_one_convention_prefix() -> None:
    checks = {
        constraint.name
        for table in (Job.__table__, Candidate.__table__, Schedule.__table__)
        for constraint in table.constraints
        if constraint.name is not None and constraint.name.startswith("ck_")
    }

    assert checks
    assert not any("ck_jobs_ck_jobs_" in name for name in checks)
    assert not any("ck_candidates_ck_candidates_" in name for name in checks)
    assert not any("ck_schedules_ck_schedules_" in name for name in checks)


def test_migration_does_not_name_dotnet_owned_schemas() -> None:
    migration = Path("alembic/versions/20260906_0001_create_scraper_persistence.py").read_text()

    assert "lead_management" not in migration
    assert "app_config" not in migration
    assert '"auth"' not in migration
    assert migration.count("op.create_table(") == 2
    assert "CREATE SCHEMA" not in migration
    assert 'name="ck_jobs_' not in migration
    assert 'name="ck_candidates_' not in migration


def test_alembic_environment_bootstraps_schema_before_migrations() -> None:
    environment = Path("alembic/env.py").read_text()

    offline_bootstrap = "context.execute(text(SCHEMA_BOOTSTRAP_SQL))"
    online_bootstrap = "await connection.execute(text(SCHEMA_BOOTSTRAP_SQL))"
    assert environment.index(offline_bootstrap) < environment.index("context.run_migrations()")
    assert online_bootstrap in environment
    assert "version_table_schema=SCRAPER_SCHEMA" in environment


def test_schedule_metadata_has_required_json_constraints_and_due_index() -> None:
    checks = {constraint.name for constraint in Schedule.__table__.constraints}
    indexes = {index.name: index for index in Schedule.__table__.indexes}

    assert {
        "ck_schedules_zip_codes_json",
        "ck_schedules_business_types_json",
        "ck_schedules_exclusions_json",
        "ck_schedules_weekdays_json",
    } <= checks
    assert [column.name for column in indexes["ix_schedules_due"].columns] == [
        "enabled",
        "next_run_at",
    ]


def test_schedule_migration_owns_only_schedules_table() -> None:
    migration = Path("alembic/versions/20260906_0002_create_schedules.py").read_text()

    assert 'down_revision: str | Sequence[str] | None = "20260906_0001"' in migration
    assert migration.count("op.create_table(") == 1
    assert '"schedules"' in migration
    assert 'op.drop_table("schedules", schema=SCHEMA)' in migration
    assert "lead_management" not in migration
    assert "app_config" not in migration
    assert '"auth"' not in migration
    assert 'op.alter_column("jobs"' not in migration
    assert 'op.alter_column("candidates"' not in migration


def test_expected_schema_revisions_and_tables_are_present() -> None:
    revisions = sorted(Path("alembic/versions").glob("*.py"))

    assert [path.name for path in revisions] == [
        "20260906_0001_create_scraper_persistence.py",
        "20260906_0002_create_schedules.py",
        "20260907_0003_create_conversations.py",
        "20260908_0004_add_candidate_work_leases.py",
        "20260909_0005_add_google_places_usage.py",
        "20260909_0006_add_address_validation_usage.py",
        "20260914_0007_add_job_leases.py",
        "20261003_0008_tenant_scope_scraper_data.py",
        "20261003_0009_enforce_scraper_tenant_identity.py",
        "20261004_0010_add_candidate_coordinates.py",
        "20261004_0011_release_stale_reservations.py",
        "20261004_0012_requeue_stale_duplicate_rejections.py",
    ]
    assert set(Base.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }
