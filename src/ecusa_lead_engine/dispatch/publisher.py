"""Post-commit publication of exact job identifiers."""

import asyncio
import time
from datetime import timedelta
from typing import Protocol
from uuid import UUID

import structlog
from celery import Celery
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError

logger = structlog.get_logger(__name__)
PROCESS_JOB_TASK = "ecusa_lead_engine.process_job"
LEAD_JOB_WORKFLOW = "LeadJobWorkflow"
ZERO_UUID = UUID(int=0)


class JobPublisher(Protocol):
    async def publish(
        self,
        job_id: UUID,
        *,
        company_id: UUID = ZERO_UUID,
        owner_user_id: UUID = ZERO_UUID,
        correlation_id: str | None = None,
        countdown: float | None = None,
    ) -> bool: ...


class CeleryJobPublisher:
    """Publish small JSON messages without exposing broker connection details."""

    def __init__(self, app: Celery, *, queue: str) -> None:
        self._app = app
        self._queue = queue

    async def publish(
        self,
        job_id: UUID,
        *,
        company_id: UUID = ZERO_UUID,
        owner_user_id: UUID = ZERO_UUID,
        correlation_id: str | None = None,
        countdown: float | None = None,
    ) -> bool:
        started = time.perf_counter()
        context = {"job_id": str(job_id), "correlation_id": correlation_id}
        logger.info("CELERY_JOB_PUBLISH_STARTED", **context)
        try:
            await asyncio.to_thread(
                self._app.send_task,
                PROCESS_JOB_TASK,
                args=[str(job_id), str(company_id), str(owner_user_id)],
                queue=self._queue,
                countdown=countdown,
                serializer="json",
            )
        except Exception as exc:
            logger.error(
                "CELERY_JOB_PUBLISH_FAILED",
                **context,
                duration_ms=(time.perf_counter() - started) * 1_000,
                error_type=type(exc).__name__,
            )
            return False
        logger.info(
            "CELERY_JOB_PUBLISHED",
            **context,
            duration_ms=(time.perf_counter() - started) * 1_000,
        )
        return True


class TemporalJobPublisher:
    """Start one stable-ID Temporal workflow for each committed SQL job."""

    def __init__(self, *, target_host: str, namespace: str, task_queue: str) -> None:
        self._target_host = target_host
        self._namespace = namespace
        self._task_queue = task_queue
        self._client: Client | None = None
        self._client_lock = asyncio.Lock()

    async def _get_client(self) -> Client:
        if self._client is not None:
            return self._client
        async with self._client_lock:
            if self._client is None:
                self._client = await Client.connect(
                    self._target_host,
                    namespace=self._namespace,
                )
        return self._client

    async def publish(
        self,
        job_id: UUID,
        *,
        company_id: UUID = ZERO_UUID,
        owner_user_id: UUID = ZERO_UUID,
        correlation_id: str | None = None,
        countdown: float | None = None,
    ) -> bool:
        started = time.perf_counter()
        context = {
            "job_id": str(job_id),
            "correlation_id": correlation_id,
            "workflow_id": f"lead-job-{job_id}",
        }
        logger.info("TEMPORAL_WORKFLOW_START_STARTED", **context)
        try:
            client = await self._get_client()
            await client.start_workflow(
                LEAD_JOB_WORKFLOW,
                {
                    "job_id": str(job_id),
                    "company_id": str(company_id),
                    "owner_user_id": str(owner_user_id),
                },
                id=context["workflow_id"],
                task_queue=self._task_queue,
                start_delay=(timedelta(seconds=countdown) if countdown is not None else None),
            )
        except WorkflowAlreadyStartedError:
            logger.info("TEMPORAL_WORKFLOW_ALREADY_STARTED", **context)
            return True
        except Exception as exc:
            logger.error(
                "TEMPORAL_WORKFLOW_START_FAILED",
                **context,
                duration_ms=(time.perf_counter() - started) * 1_000,
                error_type=type(exc).__name__,
            )
            return False
        logger.info(
            "TEMPORAL_WORKFLOW_STARTED",
            **context,
            duration_ms=(time.perf_counter() - started) * 1_000,
        )
        return True
