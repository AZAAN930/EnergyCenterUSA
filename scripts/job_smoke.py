"""Controlled one-job Phase 11B inspection and execution tool."""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import ScrapeRequest
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.query_planning import QueryPlanner


def confirm_live(reader=input) -> bool:
    return reader("This will run a real lead job. Type RUN JOB to continue: ") == "RUN JOB"


def inspect_job(job) -> None:
    request = ScrapeRequest(
        target_leads=job.requested_total,
        zip_codes=job.requested_zip_codes,
        business_types=job.business_types,
        exclusions=job.exclusions,
    )
    planner = QueryPlanner()
    print(f"job_id={job.id}")
    print(f"status={job.status}")
    print(f"requested_total={job.requested_total}")
    print(f"verified_count={job.verified_count}")
    print(f"reserved_count={job.reserved_count}")
    print(f"delivered_count={job.delivered_count}")
    print(f"serper_request_count={job.serper_request_count}")
    eligible = JobStatus(job.status) in {JobStatus.PENDING, JobStatus.RUNNING}
    print(f"eligible={'yes' if eligible else 'no'}")
    for zip_code in request.zip_codes:
        queries = [query.text for query in planner.plan(request, zip_code)]
        print(f"zip={zip_code} queries={queries}")


async def run(job_id: UUID, *, live: bool) -> int:
    settings = Settings()
    if not settings.sql_server_configured:
        raise RuntimeError("complete ECUSA_SQL_SERVER_* settings are required")
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            job = await JobRepository(session).require(job_id)
        inspect_job(job)
        if not live:
            return 0
        if not settings.job_worker_enabled:
            raise RuntimeError("live smoke requires ECUSA_JOB_WORKER_ENABLED=true")
        if not confirm_live():
            print("aborted")
            return 1

        from ecusa_lead_engine.api.app import app as application

        coordinator = application.state.job_coordinator
        if coordinator is None:
            raise RuntimeError("production job coordinator is unavailable")
        now = datetime.now(UTC)
        async with session_factory.begin() as session:
            claimed = await JobRepository(session).claim_by_id(
                job_id,
                stale_before=now - timedelta(seconds=settings.job_worker_stale_after_seconds),
            )
        if claimed is None:
            raise RuntimeError("job is not pending or safely recoverable")
        try:
            result = await coordinator.run_pass(job_id)
            print(f"disposition={result.disposition.value}")
            async with session_factory() as session:
                final_job = await JobRepository(session).require(job_id)
            print(f"final_status={final_job.status}")
            print(f"final_reserved_count={final_job.reserved_count}")
            print(f"final_delivered_count={final_job.delivered_count}")
            if not result.terminal:
                async with session_factory.begin() as session:
                    await JobRepository(session).release_claim(
                        job_id,
                        available_before=now
                        - timedelta(seconds=settings.job_worker_stale_after_seconds),
                    )
        finally:
            if application.state.serper_http_client is not None:
                await application.state.serper_http_client.aclose()
            if application.state.crawler_fetch_adapter is not None:
                await application.state.crawler_fetch_adapter.aclose()
            if application.state.delivery_http_client is not None:
                await application.state.delivery_http_client.aclose()
            if application.state.engine is not None:
                await application.state.engine.dispose()
        return 0
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-id", type=UUID, required=True)
    parser.add_argument("--live", action="store_true")
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    raise SystemExit(asyncio.run(run(arguments.job_id, live=arguments.live)))


if __name__ == "__main__":
    main()
