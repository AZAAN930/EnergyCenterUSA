"""Contracts for the SQL Server email-campaign foundation."""

from pathlib import Path


MIGRATION = Path("Backend/Database/022_email_campaigns.sql")


def migration_sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").casefold()


def test_campaign_migration_is_transactional_and_idempotent() -> None:
    sql = migration_sql()

    assert "set xact_abort on" in sql
    assert "begin transaction" in sql
    assert "commit transaction" in sql
    for table in (
        "lead_management.campaigns",
        "lead_management.campaign_steps",
        "lead_management.campaign_enrollments",
        "lead_management.campaign_messages",
    ):
        assert f"object_id('{table}', 'u') is null" in sql
        assert f"create table {table}" in sql


def test_campaign_tables_enforce_company_scoped_relationships() -> None:
    sql = migration_sql()

    assert "foreign key(company_id, mailbox_id)" in sql
    assert "foreign key(company_id, prospect_id)" in sql
    assert "foreign key(company_id, campaign_id, enrollment_id)" in sql
    assert "foreign key(company_id, campaign_id, step_id)" in sql
    assert "ux_prospects_company_id" in sql
    assert "ux_mailpool_mailboxes_company_id" in sql


def test_campaign_limits_and_idempotency_are_database_constraints() -> None:
    sql = migration_sql()

    assert "check(position between 1 and 5)" in sql
    assert "unique(campaign_id, position)" in sql
    assert "unique(campaign_id, prospect_id)" in sql
    assert "unique(enrollment_id, step_id)" in sql
    assert "ux_campaign_enrollments_company_prospect_active" in sql
    assert "ux_campaign_messages_provider_message" in sql


def test_campaign_worker_has_due_and_lease_indexes() -> None:
    sql = migration_sql()

    assert "ix_campaign_enrollments_due" in sql
    assert "ix_campaign_messages_due" in sql
    assert "lease_token" in sql
    assert "lease_until" in sql
    assert "scheduled_at" in sql
