"""Requeue verified candidates rejected only by stale reservations.

Revision ID: 20261004_0012
Revises: 20261004_0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261004_0012"
down_revision: str | None = "20261004_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("""
        UPDATE candidate
        SET processing_state = 'verified',
            rejection_reason = NULL,
            updated_at = SYSUTCDATETIME()
        FROM lead_scraper.candidates AS candidate
        JOIN lead_scraper.jobs AS job
          ON job.company_id = candidate.company_id AND job.id = candidate.job_id
        WHERE job.status = 'running'
          AND candidate.processing_state = 'rejected'
          AND candidate.rejection_reason = 'duplicate_reserved_email'
          AND candidate.email_classification = 'verified'
          AND candidate.normalized_email IS NOT NULL
          AND NOT EXISTS (
              SELECT 1
              FROM lead_scraper.candidates AS reserved
              WHERE reserved.company_id = candidate.company_id
                AND reserved.id <> candidate.id
                AND reserved.normalized_email = candidate.normalized_email
                AND reserved.reservation_state = 'reserved'
          );
        """)
    )


def downgrade() -> None:
    pass
