"""Separate job worker leases from progress timestamps.

Revision ID: 20260914_0007
Revises: 20260909_0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260914_0007"
down_revision: str | None = "20260909_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs", sa.Column("lease_owner", sa.Uuid(), nullable=True), schema="lead_scraper"
    )
    op.add_column(
        "jobs", sa.Column("lease_expires_at", sa.DateTime(), nullable=True), schema="lead_scraper"
    )
    op.create_index(
        "ix_jobs_status_lease_expires_at",
        "jobs",
        ["status", "lease_expires_at"],
        schema="lead_scraper",
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_status_lease_expires_at", table_name="jobs", schema="lead_scraper")
    op.drop_column("jobs", "lease_expires_at", schema="lead_scraper")
    op.drop_column("jobs", "lease_owner", schema="lead_scraper")
