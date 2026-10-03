"""Celery entrypoints for exact-ID bounded job passes."""

import os
from uuid import UUID

import structlog
from celery import Task
from celery.signals import worker_process_init, worker_process_shutdown

from ecusa_lead_engine.celery_app import celery_app
from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.dispatch.publisher import CeleryJobPublisher
from ecusa_lead_engine.workers.celery_runtime import AsyncCeleryWorkerRuntime
from ecusa_lead_engine.workers.jobs import (
    WorkerFailureKind,
    _classify_failure,
    _failure_context,
)

logger = structlog.get_logger(__name__)
_runtime: AsyncCeleryWorkerRuntime | None = None


@worker_process_init.connect
def initialize_worker_runtime(**_: object) -> None:
    """Create loop-bound resources only after Celery forks a child."""
    global _runtime
    settings = get_settings()
    if not settings.celery_dispatch_enabled:
        raise RuntimeError("ECUSA_CELERY_DISPATCH_ENABLED must be true in Celery workers")
    publisher = CeleryJobPublisher(celery_app, queue=settings.celery_queue_name)
    _runtime = AsyncCeleryWorkerRuntime(settings, publisher)
    _runtime.start()


@worker_process_shutdown.connect
def close_worker_runtime(**_: object) -> None:
    global _runtime
    if _runtime is not None:
        _runtime.close()
        _runtime = None


@celery_app.task(
    bind=True,
    name="ecusa_lead_engine.process_job",
    ignore_result=True,
    acks_late=True,
    reject_on_worker_lost=False,
)
def process_job(
    task: Task, job_id: str, company_id: str | None = None, owner_user_id: str | None = None
) -> None:
    """Run exactly one bounded pass for an exact durable job identifier."""
    logger.info("CELERY_JOB_RECEIVED", job_id=job_id, worker_pid=os.getpid())
    try:
        parsed = UUID(job_id)
        parsed_company = UUID(company_id) if company_id else None
        parsed_owner = UUID(owner_user_id) if owner_user_id else None
    except ValueError:
        logger.error("CELERY_JOB_CLAIM_FAILED", job_id=job_id, reason="invalid_job_id")
        return
    if _runtime is None:
        logger.error("CELERY_JOB_CLAIM_FAILED", job_id=job_id, reason="runtime_unavailable")
        return
    try:
        outcome = _runtime.execute(parsed, parsed_company, parsed_owner)
    except Exception as exc:
        settings = get_settings()
        failure = _failure_context(exc)
        retryable = _classify_failure(failure.cause) is WorkerFailureKind.TRANSIENT
        logger.error(
            "CELERY_COORDINATOR_PASS_FAILED",
            job_id=job_id,
            reason="runtime_failure",
            error_type=type(exc).__name__,
            retryable=retryable,
        )
        if retryable and task.request.retries < settings.job_worker_retry_max_attempts - 1:
            delay = min(
                settings.job_worker_retry_max_delay_seconds,
                settings.job_worker_retry_initial_delay_seconds * (2**task.request.retries),
            )
            raise task.retry(
                countdown=delay,
                max_retries=settings.job_worker_retry_max_attempts - 1,
            ) from exc
        _runtime.fail_job(parsed)
        return
    if outcome == "not_claimed":
        logger.info("CELERY_JOB_CLAIM_FAILED", job_id=job_id, reason="not_eligible")
