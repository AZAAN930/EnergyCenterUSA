"""Conversation table ownership and migration tests."""

from pathlib import Path

from ecusa_lead_engine.db.base import Base
from ecusa_lead_engine.db.models import Conversation


def test_conversation_metadata_is_bounded_typed_scraper_state() -> None:
    assert Conversation.__table__.schema == "lead_scraper"
    assert set(Conversation.__table__.columns.keys()) == {
        "id",
        "company_id",
        "owner_user_id",
        "status",
        "pending_request",
        "missing_fields",
        "messages",
        "processed_messages",
        "job_id",
        "last_client_message_id",
        "version",
        "expires_at",
        "created_at",
        "updated_at",
    }
    checks = {constraint.name for constraint in Conversation.__table__.constraints}
    assert {
        "ck_conversations_pending_request_json",
        "ck_conversations_missing_fields_json",
        "ck_conversations_messages_json",
        "ck_conversations_processed_messages_json",
        "ck_conversations_version_positive",
        "ck_conversations_created_requires_job",
    } <= checks


def test_forward_migration_creates_only_conversations() -> None:
    migration = Path("alembic/versions/20260907_0003_create_conversations.py").read_text()
    assert 'down_revision: str | Sequence[str] | None = "20260906_0002"' in migration
    assert migration.count("op.create_table(") == 1
    assert '"conversations"' in migration
    assert "lead_management" not in migration
    assert '"auth"' not in migration
    assert "app_config" not in migration
    assert set(Base.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }
