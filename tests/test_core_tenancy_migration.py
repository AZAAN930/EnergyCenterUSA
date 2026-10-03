"""Contract tests for the additive core-tenancy SQL Server migration."""

from pathlib import Path


MIGRATION = Path("Backend/Database/013_core_tenancy.sql")


def migration_sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").casefold()


def test_core_tenancy_migration_creates_the_four_approved_tables() -> None:
    sql = migration_sql()

    assert MIGRATION.is_file()
    for table in (
        "auth.companies",
        "auth.company_memberships",
        "auth.permissions",
        "auth.role_permissions",
    ):
        assert f"create table {table}" in sql


def test_membership_roles_exclude_platform_super_admin() -> None:
    sql = migration_sql()
    membership_check = sql.split("ck_company_memberships_role", 1)[1].split(")", 2)[0]

    assert "company_admin" in membership_check
    assert "manager" in membership_check
    assert "agent" in membership_check
    assert "viewer" in membership_check
    assert "super_admin" not in membership_check


def test_migration_is_transactional_idempotent_and_bootstraps_existing_users() -> None:
    sql = migration_sql()

    assert "set xact_abort on" in sql
    assert "begin transaction" in sql
    assert "commit" in sql
    assert sql.count("object_id(") >= 4
    assert "where not exists" in sql
    assert "energy-center-usa" in sql
    assert "ranked_company_roles" in sql
    assert "when 'admin' then 4" in sql


def test_permissions_are_action_based_and_company_roles_receive_defaults() -> None:
    sql = migration_sql()

    for permission in (
        "members.manage",
        "prospects.read",
        "offers.approve",
        "lead_search.jobs.create",
        "integrations.manage",
    ):
        assert permission in sql
    assert "select 'company_admin', code from @permissions" in sql

