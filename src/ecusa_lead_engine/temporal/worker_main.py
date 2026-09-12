"""Independent Temporal worker process for ECUSA lead workflows."""

import asyncio

import structlog
from temporalio.client import Client
from temporalio.worker import Worker

from ecusa_lead_engine.api.app import _shutdown_application, create_app
from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.temporal.activities import LeadJobActivities
from ecusa_lead_engine.temporal.workflows import LeadJobWorkflow


async def run_worker() -> None:
    """Build loop-local pipeline services and serve the Temporal task queue."""
    settings = get_settings()
    if not settings.temporal_dispatch_enabled:
        raise RuntimeError("ECUSA_TEMPORAL_DISPATCH_ENABLED must be true")

    # The worker uses the existing in-process coordinator composition, but Temporal—not the
    # legacy SQL poller or Celery—owns dispatch and durable continuation.
    runtime_settings = settings.model_copy(
        update={
            "environment": "development",
            "temporal_dispatch_enabled": False,
            "celery_dispatch_enabled": False,
            "job_worker_enabled": True,
            "candidate_worker_enabled": False,
        }
    )
    application = create_app(runtime_settings)
    coordinator = application.state.job_coordinator
    session_factory = application.state.session_factory
    if coordinator is None or session_factory is None:
        raise RuntimeError("Temporal worker pipeline composition is incomplete")

    client = await Client.connect(
        settings.temporal_target_host,
        namespace=settings.temporal_namespace,
    )
    activities = LeadJobActivities(
        session_factory,
        coordinator,
        stale_after_seconds=settings.job_worker_stale_after_seconds,
        wait_seconds=settings.target_recheck_delay_seconds,
    )
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[LeadJobWorkflow],
        activities=[activities.run_lead_job_pass, activities.cancel_lead_job],
        max_concurrent_activities=settings.job_worker_concurrency,
    )
    structlog.get_logger(__name__).info(
        "TEMPORAL_WORKER_STARTED",
        namespace=settings.temporal_namespace,
        task_queue=settings.temporal_task_queue,
        max_concurrent_activities=settings.job_worker_concurrency,
    )
    try:
        await worker.run()
    finally:
        await _shutdown_application(application)


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
