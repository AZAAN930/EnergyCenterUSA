"""Release undelivered reservations owned by terminal jobs.

Revision ID: 20261004_0011
Revises: 20261004_0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261004_0011"
down_revision: str | None = "20261004_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("""
        UPDATE candidate
        SET reservation_state = 'none',
            processing_state = 'failed',
            delivery_state = 'failed',
            next_delivery_attempt_at = NULL,
            last_delivery_error = COALESCE(last_delivery_error, 'terminal_job_cleanup'),
            updated_at = SYSUTCDATETIME()
        FROM lead_scraper.candidates AS candidate
        JOIN lead_scraper.jobs AS job
          ON job.company_id = candidate.company_id AND job.id = candidate.job_id
        WHERE job.status IN ('cancelled', 'failed')
          AND candidate.reservation_state = 'reserved'
          AND candidate.delivery_state <> 'delivered';

        UPDATE lead_scraper.jobs
        SET reserved_count = delivered_count,
            updated_at = SYSUTCDATETIME()
        WHERE status IN ('cancelled', 'failed')
          AND reserved_count <> delivered_count;
        """)
    )


def downgrade() -> None:
    pass
