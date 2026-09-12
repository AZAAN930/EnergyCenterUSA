"""Add durable Google Address Validation request accounting.

Revision ID: 20260909_0006
Revises: 20260909_0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260909_0006"
down_revision: str | None = "20260909_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "address_validation_request_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        schema="lead_scraper",
    )
    op.create_check_constraint(
        "address_validation_count_nonnegative",
        "jobs",
        "address_validation_request_count >= 0",
        schema="lead_scraper",
    )


def downgrade() -> None:
    op.drop_constraint(
        "address_validation_count_nonnegative",
        "jobs",
        schema="lead_scraper",
        type_="check",
    )
    op.drop_column("jobs", "address_validation_request_count", schema="lead_scraper")
