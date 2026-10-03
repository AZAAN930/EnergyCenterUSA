"""Phase 7 administrative context audit migration contracts."""

from pathlib import Path


MIGRATION = Path("Backend/Database/015_administrative_context_audit.sql")


def test_context_entry_audit_is_tenant_scoped_and_append_only() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").casefold()

    assert "set xact_abort on" in sql
    assert "object_id('auth.tenant_context_audit', 'u') is null" in sql
    assert "company_id uniqueidentifier not null" in sql
    assert "actor_user_id uniqueidentifier not null" in sql
    assert "context_entered" in sql
    assert "fk_tenant_context_audit_company" in sql
    assert "fk_tenant_context_audit_actor" in sql
    assert "ix_tenant_context_audit_company_created" in sql
    assert "update auth.tenant_context_audit" not in sql
    assert "delete from auth.tenant_context_audit" not in sql
