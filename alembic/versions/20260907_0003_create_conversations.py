"""Create durable conversational intake state.

Revision ID: 20260907_0003
Revises: 20260906_0002
Create Date: 2026-09-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "20260907_0003"
down_revision: str | Sequence[str] | None = "20260906_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"


def upgrade() -> None:
    """Create only lead_scraper.conversations."""
    op.create_table(
        "conversations",
        sa.Column(
            "id",
            mssql.UNIQUEIDENTIFIER(),
            server_default=sa.text("NEWSEQUENTIALID()"),
            nullable=False,
        ),
        sa.Column("status", mssql.NVARCHAR(32), server_default="collecting", nullable=False),
        sa.Column("pending_request", mssql.NVARCHAR(None), server_default="{}", nullable=False),
        sa.Column("missing_fields", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("messages", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("processed_messages", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("job_id", mssql.UNIQUEIDENTIFIER(), nullable=True),
        sa.Column("last_client_message_id", mssql.NVARCHAR(100), nullable=True),
        sa.Column("version", mssql.INTEGER(), server_default="1", nullable=False),
        sa.Column("expires_at", mssql.DATETIME2(), nullable=False),
        sa.Column(
            "created_at",
            mssql.DATETIME2(),
            server_default=sa.text("SYSUTCDATETIME()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mssql.DATETIME2(),
            server_default=sa.text("SYSUTCDATETIME()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('collecting', 'awaiting_confirmation', 'job_created', "
            "'cancelled', 'expired', 'failed')",
            name="conversation_status_values",
        ),
        sa.CheckConstraint("ISJSON(pending_request) = 1", name="pending_request_json"),
        sa.CheckConstraint("ISJSON(missing_fields) = 1", name="missing_fields_json"),
        sa.CheckConstraint("ISJSON(messages) = 1", name="messages_json"),
        sa.CheckConstraint("ISJSON(processed_messages) = 1", name="processed_messages_json"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint(
            "status <> 'job_created' OR job_id IS NOT NULL",
            name="created_requires_job",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["lead_scraper.jobs.id"],
            name="fk_conversations_job_id_jobs",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_conversations"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conversations_status_expires",
        "conversations",
        ["status", "expires_at"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Remove only lead_scraper.conversations."""
    op.drop_table("conversations", schema=SCHEMA)
