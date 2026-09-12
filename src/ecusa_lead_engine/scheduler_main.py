"""Independent process entry point for the persisted schedule polling worker."""

import asyncio

from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.dispatch.publisher import CeleryJobPublisher, TemporalJobPublisher
from ecusa_lead_engine.workers.scheduler import SchedulerWorker


async def run_scheduler() -> None:
    settings = get_settings()
    if not settings.scheduler_enabled:
        raise RuntimeError("ECUSA_SCHEDULER_ENABLED must be true to run the scheduler worker")
    engine = create_engine(settings)
    publisher = None
    if settings.celery_dispatch_enabled:
        from ecusa_lead_engine.celery_app import celery_app

        publisher = CeleryJobPublisher(celery_app, queue=settings.celery_queue_name)
    elif settings.temporal_dispatch_enabled:
        publisher = TemporalJobPublisher(
            target_host=settings.temporal_target_host,
            namespace=settings.temporal_namespace,
            task_queue=settings.temporal_task_queue,
        )
    worker = SchedulerWorker(
        create_session_factory(engine),
        poll_interval_seconds=settings.scheduler_poll_interval_seconds,
        max_occurrences_per_poll=settings.scheduler_max_occurrences_per_poll,
        job_publisher=publisher,
    )
    try:
        await worker.run(asyncio.Event())
    finally:
        await engine.dispose()


def main() -> None:
    asyncio.run(run_scheduler())


if __name__ == "__main__":
    main()
