"""Deterministic Temporal workflows carrying only durable identifiers and decisions."""

import asyncio
from datetime import timedelta
from typing import TypedDict

from temporalio import workflow
from temporalio.common import RetryPolicy


class JobPassOutcome(TypedDict):
    terminal: bool
    disposition: str
    target_decision: str | None
    wait_seconds: float


@workflow.defn(name="LeadJobWorkflow")
class LeadJobWorkflow:
    """Continue one SQL-authoritative lead job until target or genuine exhaustion."""

    @workflow.run
    async def run(self, envelope: str | dict[str, str]) -> JobPassOutcome:
        job_id = envelope if isinstance(envelope, str) else envelope["job_id"]
        workflow.logger.info(
            "Temporal lead workflow started",
            extra={"job_id": job_id, "workflow_id": workflow.info().workflow_id},
        )
        try:
            while True:
                outcome = await workflow.execute_activity(
                    "run_lead_job_pass",
                    envelope,
                    start_to_close_timeout=timedelta(minutes=15),
                    heartbeat_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=2),
                        backoff_coefficient=2,
                        maximum_interval=timedelta(seconds=60),
                        maximum_attempts=5,
                    ),
                )
                if outcome["terminal"]:
                    return outcome
                if outcome["wait_seconds"] > 0:
                    await workflow.sleep(outcome["wait_seconds"])
        except asyncio.CancelledError:
            cleanup = workflow.execute_activity(
                "cancel_lead_job",
                envelope,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            await asyncio.shield(cleanup)
            raise
