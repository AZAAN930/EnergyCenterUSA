"""Create the scraper-owned schedules table.

Revision ID: 20260906_0002
Revises: 20260906_0001
Create Date: 2026-09-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "20260906_0002"
down_revision: str | Sequence[str] | None = "20260906_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"


def upgrade() -> None:
    """Create only lead_scraper.schedules."""
    op.create_table(
        "schedules",
        sa.Column(
            "id",
            mssql.UNIQUEIDENTIFIER(),
            server_default=sa.text("NEWSEQUENTIALID()"),
            nullable=False,
        ),
        sa.Column("name", mssql.NVARCHAR(200), nullable=True),
        sa.Column("enabled", mssql.BIT(), server_default="1", nullable=False),
        sa.Column("recurrence_type", mssql.NVARCHAR(16), nullable=False),
        sa.Column("timezone", mssql.NVARCHAR(100), nullable=False),
        sa.Column("one_time_at", mssql.DATETIME2(), nullable=True),
        sa.Column("time_of_day", mssql.TIME(), nullable=True),
        sa.Column("weekdays", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("target_leads", mssql.INTEGER(), nullable=False),
        sa.Column("zip_codes", mssql.NVARCHAR(None), nullable=False),
        sa.Column("business_types", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("exclusions", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("next_run_at", mssql.DATETIME2(), nullable=True),
        sa.Column("last_run_at", mssql.DATETIME2(), nullable=True),
        sa.Column("last_created_job_id", mssql.UNIQUEIDENTIFIER(), nullable=True),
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
        sa.CheckConstraint("target_leads > 0", name="target_leads_positive"),
        sa.CheckConstraint("ISJSON(zip_codes) = 1", name="zip_codes_json"),
        sa.CheckConstraint("ISJSON(business_types) = 1", name="business_types_json"),
        sa.CheckConstraint("ISJSON(exclusions) = 1", name="exclusions_json"),
        sa.CheckConstraint("ISJSON(weekdays) = 1", name="weekdays_json"),
        sa.CheckConstraint(
            "recurrence_type IN ('one_time', 'daily', 'weekly')",
            name="recurrence_type_values",
        ),
        sa.CheckConstraint(
            "(recurrence_type = 'one_time' AND one_time_at IS NOT NULL "
            "AND time_of_day IS NULL AND JSON_VALUE(weekdays, '$[0]') IS NULL) OR "
            "(recurrence_type = 'daily' AND one_time_at IS NULL "
            "AND time_of_day IS NOT NULL AND JSON_VALUE(weekdays, '$[0]') IS NULL) OR "
            "(recurrence_type = 'weekly' AND one_time_at IS NULL "
            "AND time_of_day IS NOT NULL AND JSON_VALUE(weekdays, '$[0]') IS NOT NULL)",
            name="recurrence_fields",
        ),
        sa.ForeignKeyConstraint(
            ["last_created_job_id"],
            ["lead_scraper.jobs.id"],
            name="fk_schedules_last_created_job_id_jobs",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_schedules"),
        schema=SCHEMA,
    )
    op.create_index("ix_schedules_due", "schedules", ["enabled", "next_run_at"], schema=SCHEMA)


def downgrade() -> None:
    """Remove only lead_scraper.schedules."""
    op.drop_table("schedules", schema=SCHEMA)
