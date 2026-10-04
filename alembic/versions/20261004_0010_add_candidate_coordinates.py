"""Persist provider coordinates on scraper candidates.

Revision ID: 20261004_0010
Revises: 20261003_0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261004_0010"
down_revision: str | None = "20261003_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("""
        IF COL_LENGTH('lead_scraper.candidates', 'latitude') IS NULL
            ALTER TABLE lead_scraper.candidates ADD latitude FLOAT NULL;
        IF COL_LENGTH('lead_scraper.candidates', 'longitude') IS NULL
            ALTER TABLE lead_scraper.candidates ADD longitude FLOAT NULL;
        """)
    )


def downgrade() -> None:
    op.execute(
        sa.text("""
        IF COL_LENGTH('lead_scraper.candidates', 'longitude') IS NOT NULL
            ALTER TABLE lead_scraper.candidates DROP COLUMN longitude;
        IF COL_LENGTH('lead_scraper.candidates', 'latitude') IS NOT NULL
            ALTER TABLE lead_scraper.candidates DROP COLUMN latitude;
        """)
    )
