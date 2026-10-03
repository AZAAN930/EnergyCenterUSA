"""Enforce tenant identity through scraper workers and candidates.

Revision ID: 20261003_0009
Revises: 20261003_0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261003_0009"
down_revision: str | None = "20261003_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"


def _drop_default(table: str, column: str) -> None:
    op.execute(
        sa.text(f"""
        DECLARE @name sysname=(SELECT dc.name FROM sys.default_constraints dc
        JOIN sys.columns c ON c.object_id=dc.parent_object_id AND c.column_id=dc.parent_column_id
        WHERE dc.parent_object_id=OBJECT_ID('{SCHEMA}.{table}') AND c.name='{column}');
        IF @name IS NOT NULL
        BEGIN
            DECLARE @sql nvarchar(max) =
                N'ALTER TABLE {SCHEMA}.{table} DROP CONSTRAINT ' + QUOTENAME(@name);
            EXEC sys.sp_executesql @sql;
        END;
    """)
    )


def upgrade() -> None:
    op.add_column("candidates", sa.Column("owner_user_id", sa.Uuid(), nullable=True), schema=SCHEMA)
    op.execute(
        sa.text(f"""
        UPDATE candidate SET owner_user_id=job.owner_user_id
        FROM {SCHEMA}.candidates candidate
        JOIN {SCHEMA}.jobs job ON job.company_id=candidate.company_id AND job.id=candidate.job_id;
        IF EXISTS(SELECT 1 FROM {SCHEMA}.candidates WHERE owner_user_id IS NULL)
            THROW 51030,'Candidate tenant owner backfill failed.',1;
    """)
    )
    op.alter_column(
        "candidates", "owner_user_id", existing_type=sa.Uuid(), nullable=False, schema=SCHEMA
    )
    op.create_foreign_key(
        "fk_candidates_owner_user_id_users",
        "candidates",
        "users",
        ["owner_user_id"],
        ["id"],
        source_schema=SCHEMA,
        referent_schema="auth",
    )

    for table in ("jobs", "candidates", "conversations", "schedules"):
        _drop_default(table, "company_id")
    for table in ("jobs", "conversations", "schedules"):
        _drop_default(table, "owner_user_id")

    op.create_index("uq_jobs_company_id", "jobs", ["company_id", "id"], unique=True, schema=SCHEMA)
    op.drop_constraint("fk_candidates_job_id_jobs", "candidates", schema=SCHEMA, type_="foreignkey")
    op.create_foreign_key(
        "fk_candidates_company_job",
        "candidates",
        "jobs",
        ["company_id", "job_id"],
        ["company_id", "id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.drop_constraint(
        "fk_conversations_job_id_jobs", "conversations", schema=SCHEMA, type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_conversations_company_job",
        "conversations",
        "jobs",
        ["company_id", "job_id"],
        ["company_id", "id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )
    op.drop_constraint(
        "fk_schedules_last_created_job_id_jobs", "schedules", schema=SCHEMA, type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_schedules_company_job",
        "schedules",
        "jobs",
        ["company_id", "last_created_job_id"],
        ["company_id", "id"],
        source_schema=SCHEMA,
        referent_schema=SCHEMA,
    )

    op.create_index(
        "ix_candidates_company_owner_job",
        "candidates",
        ["company_id", "owner_user_id", "job_id"],
        schema=SCHEMA,
    )
    for old, new, columns, where in (
        (
            "uq_candidates_reserved_email",
            "uq_candidates_company_reserved_email",
            ["company_id", "normalized_email"],
            "normalized_email IS NOT NULL AND reservation_state = 'reserved'",
        ),
        (
            "uq_candidates_reserved_phone",
            "uq_candidates_company_reserved_phone",
            ["company_id", "normalized_phone"],
            "normalized_phone IS NOT NULL AND reservation_state = 'reserved'",
        ),
        (
            "uq_candidates_reserved_business_identity",
            "uq_candidates_company_reserved_business_identity",
            ["company_id", "normalized_business_name", "normalized_address"],
            "reservation_state = 'reserved'",
        ),
        (
            "uq_candidates_delivery_idempotency_key",
            "uq_candidates_company_delivery_idempotency_key",
            ["company_id", "delivery_idempotency_key"],
            "delivery_idempotency_key IS NOT NULL",
        ),
    ):
        op.drop_index(old, table_name="candidates", schema=SCHEMA)
        op.create_index(
            new, "candidates", columns, unique=True, mssql_where=sa.text(where), schema=SCHEMA
        )


def downgrade() -> None:
    raise RuntimeError("Tenant enforcement migration is intentionally irreversible")
