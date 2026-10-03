"""Contracts for the ordered Phase 3 tenant-data migrations."""

from pathlib import Path


DOTNET = Path("Backend/Database/014_tenant_scope_existing_data.sql")
SCRAPER = Path("alembic/versions/20261003_0008_tenant_scope_scraper_data.py")


def test_dotnet_migration_orders_nullable_backfill_validation_and_enforcement() -> None:
    sql = DOTNET.read_text(encoding="utf-8").casefold()

    add = sql.index("add company_id uniqueidentifier null")
    backfill = sql.index("update app_config.background_services")
    validate = sql.index("migration 014 found tenant-owned rows")
    enforce = sql.index("alter column company_id uniqueidentifier not null")
    foreign_key = sql.index("fk_background_services_company")
    assert add < backfill < validate < enforce < foreign_key


def test_dotnet_migration_scopes_every_approved_dotnet_owned_table() -> None:
    sql = DOTNET.read_text(encoding="utf-8").casefold()

    for table in (
        "app_config.background_services",
        "app_config.lead_chat_resource_owners",
        "lead_management.prospects",
        "lead_management.live_feed",
        "lead_management.offers",
        "lead_management.unsubscribe_emails",
        "lead_management.activity_logs",
        "lead_management.realtime_events",
    ):
        assert table in sql
    assert "prospects add owner_user_id" in sql
    assert "live_feed add owner_user_id" in sql
    assert "activity_logs add owner_user_id" in sql
    assert "realtime_events add owner_user_id" in sql


def test_scraper_migration_scopes_all_scraper_tables_and_validates_lineage() -> None:
    migration = SCRAPER.read_text(encoding="utf-8").casefold()

    assert 'tables = ("jobs", "candidates", "conversations", "schedules")' in migration
    assert 'sa.column("company_id", sa.uuid(), nullable=true)' in migration
    assert "orphan_count" in migration
    assert "x.company_id<>j.company_id" in migration
    assert 'referent_schema="auth"' in migration
    assert "uq_jobs_company_correlation_id" in migration


def test_platform_tables_remain_unmodified() -> None:
    sql = DOTNET.read_text(encoding="utf-8").casefold()
    migration = SCRAPER.read_text(encoding="utf-8").casefold()

    assert "alter table auth.users add company_id" not in sql
    assert "alter table auth.roles add company_id" not in sql
    assert "scraper_configuration add company_id" not in sql
    assert "alembic_version" not in migration
