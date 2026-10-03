"""Add tenant scope to scraper-owned data.

Revision ID: 20261003_0008
Revises: 20260914_0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261003_0008"
down_revision: str | None = "20260914_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"
TABLES = ("jobs", "candidates", "conversations", "schedules")


def _drop_default(table: str, column: str) -> None:
    op.execute(
        sa.text(
            f"""
            DECLARE @constraint sysname = (
                SELECT dc.name
                FROM sys.default_constraints dc
                JOIN sys.columns c
                  ON c.object_id=dc.parent_object_id
                 AND c.column_id=dc.parent_column_id
                WHERE dc.parent_object_id=OBJECT_ID('{SCHEMA}.{table}')
                  AND c.name='{column}'
            );
            IF @constraint IS NOT NULL
            BEGIN
                DECLARE @sql nvarchar(max) =
                    N'ALTER TABLE {SCHEMA}.{table} DROP CONSTRAINT ' + QUOTENAME(@constraint);
                EXEC sys.sp_executesql @sql;
            END;
            """
        )
    )


def upgrade() -> None:
    connection = op.get_bind()
    company_id = connection.execute(
        sa.text("SELECT id FROM auth.companies WHERE slug='energy-center-usa'")
    ).scalar_one_or_none()
    if company_id is None:
        raise RuntimeError("migration 0008 requires auth.companies from migration 013")
    fallback_owner_id = connection.execute(
        sa.text(
            """
            SELECT TOP (1) cm.user_id
            FROM auth.company_memberships cm
            WHERE cm.company_id=:company_id AND cm.status='active'
            ORDER BY CASE cm.role WHEN 'company_admin' THEN 1 WHEN 'manager' THEN 2
                                      WHEN 'agent' THEN 3 ELSE 4 END,
                     cm.created_at, cm.user_id
            """
        ),
        {"company_id": company_id},
    ).scalar_one_or_none()
    if fallback_owner_id is None:
        raise RuntimeError("migration 0008 requires an active default-company member")

    for table in TABLES:
        op.add_column(table, sa.Column("company_id", sa.Uuid(), nullable=True), schema=SCHEMA)

    company_literal = str(company_id)
    owner_literal = str(fallback_owner_id)
    op.execute(sa.text(f"UPDATE {SCHEMA}.jobs SET company_id='{company_literal}'"))
    op.execute(sa.text(f"UPDATE {SCHEMA}.candidates SET company_id='{company_literal}'"))
    op.execute(sa.text(f"UPDATE {SCHEMA}.conversations SET company_id='{company_literal}'"))
    op.execute(sa.text(f"UPDATE {SCHEMA}.schedules SET company_id='{company_literal}'"))

    op.execute(
        sa.text(
            f"""
            UPDATE target
            SET owner_user_id=COALESCE(valid_map.id, '{owner_literal}')
            FROM {SCHEMA}.jobs target
            LEFT JOIN app_config.lead_chat_resource_owners ownership
              ON ownership.resource_type='job' AND ownership.resource_id=target.id
            LEFT JOIN auth.users valid_map ON valid_map.id=ownership.owner_user_id
            LEFT JOIN auth.users valid_current ON valid_current.id=target.owner_user_id
            WHERE valid_current.id IS NULL;

            UPDATE target
            SET owner_user_id=COALESCE(valid_map.id, '{owner_literal}')
            FROM {SCHEMA}.conversations target
            LEFT JOIN app_config.lead_chat_resource_owners ownership
              ON ownership.resource_type='conversation' AND ownership.resource_id=target.id
            LEFT JOIN auth.users valid_map ON valid_map.id=ownership.owner_user_id
            LEFT JOIN auth.users valid_current ON valid_current.id=target.owner_user_id
            WHERE valid_current.id IS NULL;

            UPDATE target
            SET owner_user_id='{owner_literal}'
            FROM {SCHEMA}.schedules target
            LEFT JOIN auth.users valid_current ON valid_current.id=target.owner_user_id
            WHERE valid_current.id IS NULL;
            """
        )
    )

    orphan_count = connection.execute(
        sa.text(
            f"""
            SELECT
                (SELECT COUNT_BIG(*) FROM {SCHEMA}.jobs j
                 LEFT JOIN auth.companies c ON c.id=j.company_id
                 LEFT JOIN auth.users u ON u.id=j.owner_user_id
                 WHERE c.id IS NULL OR u.id IS NULL)
              + (SELECT COUNT_BIG(*) FROM {SCHEMA}.candidates x
                 LEFT JOIN {SCHEMA}.jobs j ON j.id=x.job_id
                 WHERE x.company_id IS NULL OR j.id IS NULL OR x.company_id<>j.company_id)
              + (SELECT COUNT_BIG(*) FROM {SCHEMA}.conversations x
                 LEFT JOIN auth.companies c ON c.id=x.company_id
                 LEFT JOIN auth.users u ON u.id=x.owner_user_id
                 WHERE c.id IS NULL OR u.id IS NULL)
              + (SELECT COUNT_BIG(*) FROM {SCHEMA}.schedules x
                 LEFT JOIN auth.companies c ON c.id=x.company_id
                 LEFT JOIN auth.users u ON u.id=x.owner_user_id
                 WHERE c.id IS NULL OR u.id IS NULL)
            """
        )
    ).scalar_one()
    if orphan_count:
        raise RuntimeError(f"migration 0008 found {orphan_count} orphaned tenant rows")

    for table in TABLES:
        op.alter_column(
            table,
            "company_id",
            existing_type=sa.Uuid(),
            nullable=False,
            server_default=sa.text(f"'{company_literal}'"),
            schema=SCHEMA,
        )
        op.create_foreign_key(
            f"fk_{table}_company_id_companies",
            table,
            "companies",
            ["company_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema="auth",
        )

    for table in ("jobs", "conversations", "schedules"):
        _drop_default(table, "owner_user_id")
        op.execute(
            sa.text(
                f"ALTER TABLE {SCHEMA}.{table} ADD CONSTRAINT "
                f"df_{table}_owner_user_id DEFAULT '{owner_literal}' FOR owner_user_id"
            )
        )
        op.create_foreign_key(
            f"fk_{table}_owner_user_id_users",
            table,
            "users",
            ["owner_user_id"],
            ["id"],
            source_schema=SCHEMA,
            referent_schema="auth",
        )

    op.drop_constraint("uq_jobs_correlation_id", "jobs", schema=SCHEMA, type_="unique")
    op.create_index(
        "uq_jobs_company_correlation_id",
        "jobs",
        ["company_id", "correlation_id"],
        unique=True,
        schema=SCHEMA,
    )
    op.create_index(
        "ix_jobs_company_owner_status",
        "jobs",
        ["company_id", "owner_user_id", "status", "created_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_candidates_company_job_processing",
        "candidates",
        ["company_id", "job_id", "processing_state"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_conversations_company_owner",
        "conversations",
        ["company_id", "owner_user_id", "updated_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_schedules_company_owner",
        "schedules",
        ["company_id", "owner_user_id", "created_at"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    for table, index in (
        ("schedules", "ix_schedules_company_owner"),
        ("conversations", "ix_conversations_company_owner"),
        ("candidates", "ix_candidates_company_job_processing"),
        ("jobs", "ix_jobs_company_owner_status"),
        ("jobs", "uq_jobs_company_correlation_id"),
    ):
        op.drop_index(index, table_name=table, schema=SCHEMA)
    op.create_unique_constraint("uq_jobs_correlation_id", "jobs", ["correlation_id"], schema=SCHEMA)
    for table in ("schedules", "conversations", "jobs"):
        op.drop_constraint(
            f"fk_{table}_owner_user_id_users", table, schema=SCHEMA, type_="foreignkey"
        )
    for table in reversed(TABLES):
        op.drop_constraint(
            f"fk_{table}_company_id_companies", table, schema=SCHEMA, type_="foreignkey"
        )
        op.drop_column(table, "company_id", schema=SCHEMA)
