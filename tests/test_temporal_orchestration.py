"""Focused tests for Temporal ownership, continuation, retry, and cancellation boundaries."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.dispatch.publisher import TemporalJobPublisher
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.temporal.activities import LeadJobActivities
from ecusa_lead_engine.temporal.workflows import LeadJobWorkflow


@pytest.fixture(autouse=True)
def stub_workflow_logger(monkeypatch) -> None:
    """Direct workflow unit tests do not run inside Temporal's replay event loop."""
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.logger.info",
        lambda *args, **kwargs: None,
    )


def temporal_settings(**changes) -> Settings:
    values = {
        "environment": "test",
        "sql_server_host": "db",
        "sql_server_database": "ECUSA",
        "sql_server_username": "worker",
        "sql_server_password": SecretStr("secret"),
        "serper_api_key": SecretStr("serper"),
        "temporal_dispatch_enabled": True,
        "_env_file": None,
    }
    values.update(changes)
    return Settings(**values)


def test_temporal_and_celery_cannot_own_the_same_job() -> None:
    with pytest.raises(ValidationError, match="cannot be combined"):
        temporal_settings(
            celery_dispatch_enabled=True,
            celery_broker_url=SecretStr("amqp://localhost"),
        )


def test_temporal_and_legacy_poller_cannot_own_the_same_job() -> None:
    with pytest.raises(ValidationError, match="cannot be combined"):
        temporal_settings(job_worker_enabled=True)


@pytest.mark.asyncio
async def test_publisher_uses_stable_workflow_id_and_small_payload(monkeypatch) -> None:
    calls = []

    class Client:
        async def start_workflow(self, workflow, payload, **kwargs):
            calls.append((workflow, payload, kwargs))

    publisher = TemporalJobPublisher(
        target_host="localhost:7233",
        namespace="default",
        task_queue="ecusa-lead-jobs",
    )
    monkeypatch.setattr(publisher, "_get_client", lambda: _async_value(Client()))
    job_id = uuid4()
    company_id = uuid4()
    owner_user_id = uuid4()

    assert (
        await publisher.publish(
            job_id,
            company_id=company_id,
            owner_user_id=owner_user_id,
            correlation_id="corr",
        )
        is True
    )
    assert calls[0][0] == "LeadJobWorkflow"
    assert calls[0][1] == {
        "job_id": str(job_id),
        "company_id": str(company_id),
        "owner_user_id": str(owner_user_id),
    }
    assert calls[0][2]["id"] == f"lead-job-{job_id}"
    assert calls[0][2]["task_queue"] == "ecusa-lead-jobs"


@pytest.mark.asyncio
async def test_duplicate_workflow_start_is_idempotent(monkeypatch) -> None:
    class AlreadyStarted(Exception):
        pass

    class Client:
        async def start_workflow(self, *args, **kwargs):
            del args, kwargs
            raise AlreadyStarted

    publisher = TemporalJobPublisher(
        target_host="localhost:7233",
        namespace="default",
        task_queue="queue",
    )
    monkeypatch.setattr(publisher, "_get_client", lambda: _async_value(Client()))
    monkeypatch.setattr(
        "ecusa_lead_engine.dispatch.publisher.WorkflowAlreadyStartedError",
        AlreadyStarted,
    )

    assert await publisher.publish(uuid4()) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("passes", "terminal_disposition"),
    [
        (["progressed", "completed"], "completed"),
        (["progressed", "progressed", "completed"], "completed"),
        (["progressed", "failed"], "failed"),
    ],
    ids=["target_one", "duplicate_or_no_email_then_replenish", "genuine_exhaustion"],
)
async def test_workflow_continues_until_sql_terminal_decision(
    monkeypatch, passes, terminal_disposition
) -> None:
    outcomes = [
        {
            "terminal": index == len(passes) - 1,
            "disposition": disposition,
            "target_decision": (
                "target_reached" if disposition == "completed" else "continue_discovery"
            ),
            "wait_seconds": 0.0,
        }
        for index, disposition in enumerate(passes)
    ]
    calls = []

    async def execute_activity(name, job_id, **kwargs):
        calls.append((name, job_id, kwargs))
        return outcomes.pop(0)

    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.info",
        lambda: SimpleNamespace(workflow_id="lead-job-test"),
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.execute_activity",
        execute_activity,
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.sleep",
        lambda seconds: _async_value(seconds),
    )

    result = await LeadJobWorkflow().run("job-id")

    assert result["disposition"] == terminal_disposition
    assert len(calls) == len(passes)
    assert all(call[0] == "run_lead_job_pass" for call in calls)
    assert calls[0][2]["retry_policy"].maximum_attempts == 5


@pytest.mark.asyncio
async def test_workflow_uses_durable_wait_for_temporary_net_or_db_delay(monkeypatch) -> None:
    outcomes = iter(
        [
            {
                "terminal": False,
                "disposition": "waiting_delivery",
                "target_decision": "continue_deliveries",
                "wait_seconds": 5.0,
            },
            {
                "terminal": True,
                "disposition": "completed",
                "target_decision": "target_reached",
                "wait_seconds": 0.0,
            },
        ]
    )
    sleeps = []
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.info",
        lambda: SimpleNamespace(workflow_id="lead-job-test"),
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.execute_activity",
        lambda *args, **kwargs: _async_value(next(outcomes)),
    )

    async def sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("ecusa_lead_engine.temporal.workflows.workflow.sleep", sleep)

    result = await LeadJobWorkflow().run("job-id")

    assert result["disposition"] == "completed"
    assert sleeps == [5.0]


@pytest.mark.asyncio
async def test_temporal_cancellation_persists_sql_cleanup(monkeypatch) -> None:
    calls = []

    async def execute_activity(name, job_id, **kwargs):
        calls.append((name, job_id, kwargs))
        if name == "run_lead_job_pass":
            raise asyncio.CancelledError
        return None

    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.info",
        lambda: SimpleNamespace(workflow_id="lead-job-test"),
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.workflows.workflow.execute_activity",
        execute_activity,
    )

    with pytest.raises(asyncio.CancelledError):
        await LeadJobWorkflow().run("job-id")

    assert [call[0] for call in calls] == ["run_lead_job_pass", "cancel_lead_job"]


@pytest.mark.asyncio
async def test_activity_heartbeats_before_initial_sql_work(monkeypatch) -> None:
    heartbeat_seen = asyncio.Event()
    initial_sql_entered = asyncio.Event()
    job_id = uuid4()

    class Transaction:
        async def __aenter__(self):
            initial_sql_entered.set()
            await asyncio.wait_for(heartbeat_seen.wait(), timeout=0.5)
            return object()

        async def __aexit__(self, *args):
            del args

    class SessionFactory:
        def begin(self):
            return Transaction()

    class Jobs:
        def __init__(self, session):
            del session

        async def require(self, parsed_job_id):
            assert parsed_job_id == job_id
            return SimpleNamespace(status=JobStatus.COMPLETED)

    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.activities.activity.info",
        lambda: SimpleNamespace(workflow_id="lead-job-test", activity_id="1", attempt=1),
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.activities.activity.heartbeat",
        lambda *args, **kwargs: heartbeat_seen.set(),
    )
    monkeypatch.setattr("ecusa_lead_engine.temporal.activities.JobRepository", Jobs)
    activities = LeadJobActivities(
        SessionFactory(),
        SimpleNamespace(),
        stale_after_seconds=3600,
        wait_seconds=5,
    )

    outcome = await activities.run_lead_job_pass(str(job_id))

    assert initial_sql_entered.is_set()
    assert heartbeat_seen.is_set()
    assert outcome["disposition"] == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_temporal_heartbeat_pulses_at_its_own_interval(monkeypatch) -> None:
    stop = asyncio.Event()
    pulses = 0

    def heartbeat(*args, **kwargs):
        nonlocal pulses
        del args, kwargs
        pulses += 1
        if pulses == 3:
            stop.set()

    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.activities.TEMPORAL_HEARTBEAT_INTERVAL_SECONDS",
        0.001,
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.temporal.activities.activity.heartbeat",
        heartbeat,
    )
    activities = LeadJobActivities(
        SimpleNamespace(),
        SimpleNamespace(),
        stale_after_seconds=3600,
        wait_seconds=5,
    )

    await activities._temporal_heartbeat(uuid4(), stop)

    assert pulses == 3


async def _async_value(value):
    return value
