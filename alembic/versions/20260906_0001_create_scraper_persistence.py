"""Create the scraper-owned SQL Server persistence schema.

Revision ID: 20260906_0001
Revises:
Create Date: 2026-09-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "20260906_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lead_scraper"


def upgrade() -> None:
    """Create only lead_scraper.jobs and lead_scraper.candidates."""
    op.create_table(
        "jobs",
        sa.Column(
            "id",
            mssql.UNIQUEIDENTIFIER(),
            server_default=sa.text("NEWSEQUENTIALID()"),
            nullable=False,
        ),
        sa.Column("correlation_id", mssql.NVARCHAR(100), nullable=False),
        sa.Column("request_source", mssql.NVARCHAR(32), nullable=False),
        sa.Column("requested_total", mssql.INTEGER(), nullable=False),
        sa.Column("business_types", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("exclusions", mssql.NVARCHAR(None), server_default="[]", nullable=False),
        sa.Column("requested_zip_codes", mssql.NVARCHAR(None), nullable=False),
        sa.Column("zip_state", mssql.NVARCHAR(None), nullable=False),
        sa.Column("status", mssql.NVARCHAR(32), server_default="pending", nullable=False),
        sa.Column("verified_count", mssql.INTEGER(), server_default="0", nullable=False),
        sa.Column("reserved_count", mssql.INTEGER(), server_default="0", nullable=False),
        sa.Column("delivered_count", mssql.INTEGER(), server_default="0", nullable=False),
        sa.Column("serper_request_count", mssql.INTEGER(), server_default="0", nullable=False),
        sa.Column("failure_summary", mssql.NVARCHAR(None), nullable=True),
        sa.Column(
            "created_at",
            mssql.DATETIME2(),
            server_default=sa.text("SYSUTCDATETIME()"),
            nullable=False,
        ),
        sa.Column("started_at", mssql.DATETIME2(), nullable=True),
        sa.Column(
            "updated_at",
            mssql.DATETIME2(),
            server_default=sa.text("SYSUTCDATETIME()"),
            nullable=False,
        ),
        sa.Column("completed_at", mssql.DATETIME2(), nullable=True),
        sa.CheckConstraint("requested_total > 0", name="requested_total_positive"),
        sa.CheckConstraint("verified_count >= 0", name="verified_count_nonnegative"),
        sa.CheckConstraint("reserved_count >= 0", name="reserved_count_nonnegative"),
        sa.CheckConstraint("delivered_count >= 0", name="delivered_count_nonnegative"),
        sa.CheckConstraint("serper_request_count >= 0", name="serper_count_nonnegative"),
        sa.CheckConstraint("reserved_count <= requested_total", name="reserved_within_target"),
        sa.CheckConstraint("reserved_count <= verified_count", name="reserved_within_verified"),
        sa.CheckConstraint("delivered_count <= reserved_count", name="delivered_within_reserved"),
        sa.CheckConstraint("ISJSON(business_types) = 1", name="business_types_json"),
        sa.CheckConstraint("ISJSON(exclusions) = 1", name="exclusions_json"),
        sa.CheckConstraint("ISJSON(requested_zip_codes) = 1", name="requested_zips_json"),
        sa.CheckConstraint("ISJSON(zip_state) = 1", name="zip_state_json"),
        sa.CheckConstraint(
            "request_source IN ('structured_api', 'bulk_upload', 'natural_language', 'schedule')",
            name="request_source_values",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'partially_completed', "
            "'failed', 'cancelled')",
            name="job_status_values",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.UniqueConstraint("correlation_id", name="uq_jobs_correlation_id"),
        schema=SCHEMA,
    )
    op.create_index("ix_jobs_status_updated_at", "jobs", ["status", "updated_at"], schema=SCHEMA)

    op.create_table(
        "candidates",
        sa.Column(
            "id",
            mssql.UNIQUEIDENTIFIER(),
            server_default=sa.text("NEWSEQUENTIALID()"),
            nullable=False,
        ),
        sa.Column("job_id", mssql.UNIQUEIDENTIFIER(), nullable=False),
        sa.Column("discovery_provider", mssql.NVARCHAR(50), nullable=False),
        sa.Column("provider_place_id", mssql.NVARCHAR(255), nullable=True),
        sa.Column("business_name", mssql.NVARCHAR(300), nullable=False),
        sa.Column("normalized_business_name", mssql.NVARCHAR(300), nullable=False),
        sa.Column("address", mssql.NVARCHAR(500), nullable=False),
        sa.Column("normalized_address", mssql.NVARCHAR(500), nullable=False),
        sa.Column("zip_code", mssql.NVARCHAR(5), nullable=False),
        sa.Column("phone", mssql.NVARCHAR(64), nullable=True),
        sa.Column("normalized_phone", mssql.NVARCHAR(32), nullable=True),
        sa.Column("website", mssql.NVARCHAR(2048), nullable=True),
        sa.Column("domain", mssql.NVARCHAR(255), nullable=True),
        sa.Column("category", mssql.NVARCHAR(255), nullable=True),
        sa.Column(
            "processing_state", mssql.NVARCHAR(32), server_default="discovered", nullable=False
        ),
        sa.Column("rejection_reason", mssql.NVARCHAR(100), nullable=True),
        sa.Column(
            "discovered_email_candidates",
            mssql.NVARCHAR(None),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "email_verification_evidence",
            mssql.NVARCHAR(None),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("final_verified_email", mssql.NVARCHAR(320), nullable=True),
        sa.Column("normalized_email", mssql.NVARCHAR(320), nullable=True),
        sa.Column(
            "email_classification", mssql.NVARCHAR(32), server_default="unchecked", nullable=False
        ),
        sa.Column("reservation_state", mssql.NVARCHAR(32), server_default="none", nullable=False),
        sa.Column("delivery_state", mssql.NVARCHAR(32), server_default="not_ready", nullable=False),
        sa.Column("delivery_attempts", mssql.INTEGER(), server_default="0", nullable=False),
        sa.Column("next_delivery_attempt_at", mssql.DATETIME2(), nullable=True),
        sa.Column("last_delivery_error", mssql.NVARCHAR(None), nullable=True),
        sa.Column("delivery_idempotency_key", mssql.UNIQUEIDENTIFIER(), nullable=True),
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
            "ISJSON(discovered_email_candidates) = 1",
            name="email_candidates_json",
        ),
        sa.CheckConstraint(
            "ISJSON(email_verification_evidence) = 1",
            name="email_evidence_json",
        ),
        sa.CheckConstraint("delivery_attempts >= 0", name="delivery_attempts_nonnegative"),
        sa.CheckConstraint(
            "processing_state IN ('discovered', 'filtered', 'crawling', 'email_found', "
            "'verifying', 'verified', 'reserved', 'pending_delivery', 'delivering', "
            "'delivered', 'retry', 'rejected', 'failed')",
            name="candidate_state_values",
        ),
        sa.CheckConstraint(
            "email_classification IN ('unchecked', 'verified', 'rejected', 'uncertain')",
            name="email_class_values",
        ),
        sa.CheckConstraint(
            "reservation_state IN ('none', 'reserving', 'reserved', 'target_full')",
            name="reservation_state_values",
        ),
        sa.CheckConstraint(
            "delivery_state IN ('not_ready', 'pending', 'delivering', 'delivered', "
            "'retry', 'failed')",
            name="delivery_state_values",
        ),
        sa.CheckConstraint(
            "zip_code LIKE '[0-9][0-9][0-9][0-9][0-9]'",
            name="zip_code_five_digits",
        ),
        sa.CheckConstraint(
            "reservation_state <> 'reserved' OR "
            "(normalized_email IS NOT NULL AND email_classification = 'verified')",
            name="reserved_email_verified",
        ),
        sa.CheckConstraint(
            "reservation_state <> 'reserved' OR delivery_idempotency_key IS NOT NULL",
            name="reserved_idempotency_key",
        ),
        sa.CheckConstraint(
            "processing_state NOT IN ('verified', 'reserved', 'pending_delivery', "
            "'delivering', 'delivered', 'retry') OR "
            "(final_verified_email IS NOT NULL AND normalized_email IS NOT NULL "
            "AND email_classification = 'verified')",
            name="accepted_email_verified",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["lead_scraper.jobs.id"],
            name="fk_candidates_job_id_jobs",
            ondelete="NO ACTION",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_candidates"),
        schema=SCHEMA,
    )

    op.create_index("ix_candidates_job_id", "candidates", ["job_id"], schema=SCHEMA)
    op.create_index(
        "ix_candidates_job_processing",
        "candidates",
        ["job_id", "processing_state"],
        schema=SCHEMA,
    )
    op.create_index(
        "uq_candidates_job_provider_place",
        "candidates",
        ["job_id", "discovery_provider", "provider_place_id"],
        unique=True,
        schema=SCHEMA,
        mssql_where=sa.text("provider_place_id IS NOT NULL"),
    )
    op.create_index(
        "uq_candidates_reserved_email",
        "candidates",
        ["normalized_email"],
        unique=True,
        schema=SCHEMA,
        mssql_where=sa.text("normalized_email IS NOT NULL AND reservation_state = 'reserved'"),
    )
    op.create_index(
        "uq_candidates_reserved_phone",
        "candidates",
        ["normalized_phone"],
        unique=True,
        schema=SCHEMA,
        mssql_where=sa.text("normalized_phone IS NOT NULL AND reservation_state = 'reserved'"),
    )
    op.create_index(
        "uq_candidates_reserved_business_identity",
        "candidates",
        ["normalized_business_name", "normalized_address"],
        unique=True,
        schema=SCHEMA,
        mssql_where=sa.text("reservation_state = 'reserved'"),
    )
    op.create_index(
        "uq_candidates_delivery_idempotency_key",
        "candidates",
        ["delivery_idempotency_key"],
        unique=True,
        schema=SCHEMA,
        mssql_where=sa.text("delivery_idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_candidates_delivery_ready",
        "candidates",
        ["delivery_state", "next_delivery_attempt_at"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    """Remove only scraper-owned tables, leaving the Alembic version schema intact."""
    op.drop_table("candidates", schema=SCHEMA)
    op.drop_table("jobs", schema=SCHEMA)
