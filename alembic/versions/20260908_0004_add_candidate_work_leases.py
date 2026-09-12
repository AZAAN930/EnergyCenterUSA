"""Add durable candidate work ownership and recovery metadata.

Revision ID: 20260908_0004
Revises: 20260907_0003
Create Date: 2026-09-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "20260908_0004"
down_revision: str | Sequence[str] | None = "20260907_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"
SYSTEM_USER_ID_SQL = "00000000-0000-0000-0000-000000000000"


def upgrade() -> None:
    """Add only scraper-owned candidate scheduling fields and their ready index."""
    for table in ("jobs", "conversations", "schedules"):
        op.add_column(
            table,
            sa.Column(
                "owner_user_id",
                mssql.UNIQUEIDENTIFIER(),
                server_default=SYSTEM_USER_ID_SQL,
                nullable=False,
            ),
            schema=SCHEMA,
        )
    op.create_index(
        "ix_jobs_owner_status",
        "jobs",
        ["owner_user_id", "status", "created_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conversations_owner",
        "conversations",
        ["owner_user_id", "updated_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_schedules_owner",
        "schedules",
        ["owner_user_id", "created_at"],
        schema=SCHEMA,
    )
    op.add_column("candidates", sa.Column("work_owner", mssql.NVARCHAR(100)), schema=SCHEMA)
    op.add_column(
        "candidates",
        sa.Column("work_lease_expires_at", mssql.DATETIME2()),
        schema=SCHEMA,
    )
    op.add_column("candidates", sa.Column("work_claimed_at", mssql.DATETIME2()), schema=SCHEMA)
    op.add_column(
        "candidates",
        sa.Column("work_attempts", mssql.INTEGER(), server_default="0", nullable=False),
        schema=SCHEMA,
    )
    op.add_column(
        "candidates",
        sa.Column("next_work_attempt_at", mssql.DATETIME2()),
        schema=SCHEMA,
    )
    op.add_column(
        "candidates",
        sa.Column("work_failure_code", mssql.NVARCHAR(100)),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "work_attempts_nonnegative",
        "candidates",
        "work_attempts >= 0",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "work_lease_pair",
        "candidates",
        "(work_owner IS NULL AND work_lease_expires_at IS NULL) OR "
        "(work_owner IS NOT NULL AND work_lease_expires_at IS NOT NULL)",
        schema=SCHEMA,
    )
    op.create_index(
        "ix_candidates_work_ready",
        "candidates",
        [
            "processing_state",
            "next_work_attempt_at",
            "work_lease_expires_at",
            "work_claimed_at",
            "job_id",
            "zip_code",
            "created_at",
        ],
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Remove only the Phase 3 candidate scheduling additions."""
    op.drop_index("ix_candidates_work_ready", table_name="candidates", schema=SCHEMA)
    op.drop_constraint(
        "ck_candidates_work_lease_pair",
        "candidates",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_constraint(
        "ck_candidates_work_attempts_nonnegative",
        "candidates",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_column("candidates", "work_failure_code", schema=SCHEMA)
    op.drop_column("candidates", "next_work_attempt_at", schema=SCHEMA)
    op.drop_column("candidates", "work_attempts", schema=SCHEMA)
    op.drop_column("candidates", "work_claimed_at", schema=SCHEMA)
    op.drop_column("candidates", "work_lease_expires_at", schema=SCHEMA)
    op.drop_column("candidates", "work_owner", schema=SCHEMA)
    op.drop_index("ix_schedules_owner", table_name="schedules", schema=SCHEMA)
    op.drop_index("ix_conversations_owner", table_name="conversations", schema=SCHEMA)
    op.drop_index("ix_jobs_owner_status", table_name="jobs", schema=SCHEMA)
    op.drop_column("schedules", "owner_user_id", schema=SCHEMA)
    op.drop_column("conversations", "owner_user_id", schema=SCHEMA)
    op.drop_column("jobs", "owner_user_id", schema=SCHEMA)
