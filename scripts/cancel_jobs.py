"""Safely cancel one job or explicitly confirmed active development jobs."""

import argparse
import asyncio
from collections.abc import Callable
from uuid import UUID

from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.repositories.errors import (
    JobCancellationConflictError,
    RecordNotFoundError,
)
from ecusa_lead_engine.services.jobs import JobCancellationService

CONFIRMATION = "CANCEL ACTIVE JOBS"


def confirm_all(reader: Callable[[str], str] = input) -> bool:
    prompt = f"Type {CONFIRMATION} to cancel every listed active job: "
    return reader(prompt) == CONFIRMATION


def print_active(jobs: list[Job]) -> None:
    pending = sum(job.status == JobStatus.PENDING.value for job in jobs)
    running = sum(job.status == JobStatus.RUNNING.value for job in jobs)
    print(f"pending_jobs={pending}")
    print(f"running_jobs={running}")
    print("job_ids:")
    for job in jobs:
        print(job.id)


async def run(
    *,
    job_id: UUID | None,
    all_active: bool,
    reader: Callable[[str], str] = input,
) -> int:
    settings = get_settings()
    if not settings.sql_server_configured:
        raise RuntimeError("complete ECUSA_SQL_SERVER_* settings are required")
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    service = JobCancellationService(session_factory)
    try:
        if job_id is not None:
            try:
                snapshot = await service.cancel(job_id)
            except RecordNotFoundError:
                print("job was not found")
                return 1
            except JobCancellationConflictError:
                print("job is already terminal and was not changed")
                return 1
            print(f"cancelled_job_id={snapshot.job_id}")
            print(f"status={snapshot.status.value}")
            return 0

        if not all_active:
            raise RuntimeError("one cancellation mode is required")
        jobs = await service.list_active()
        print_active(jobs)
        if not jobs:
            print("no active jobs")
            return 0
        if not confirm_all(reader):
            print("aborted")
            return 1
        changed = 0
        for job in jobs:
            try:
                await service.cancel(job.id)
            except JobCancellationConflictError:
                print(f"skipped_terminal_job_id={job.id}")
            else:
                changed += 1
                print(f"cancelled_job_id={job.id}")
        print(f"cancelled_jobs={changed}")
        return 0
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--job-id", type=UUID)
    modes.add_argument("--all-active", action="store_true")
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    raise SystemExit(asyncio.run(run(job_id=arguments.job_id, all_active=arguments.all_active)))


if __name__ == "__main__":
    main()
