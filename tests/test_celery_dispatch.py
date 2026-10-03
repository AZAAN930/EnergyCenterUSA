"""Focused Phase 1 tests for RabbitMQ/Celery job dispatch boundaries."""

import asyncio
import inspect
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ecusa_lead_engine.dispatch.publisher import CeleryJobPublisher
from ecusa_lead_engine.services.coordinator import JobPassDisposition, JobPassResult
from ecusa_lead_engine.services.target_controller import TargetDecision
from ecusa_lead_engine.workers.celery_runtime import AsyncCeleryWorkerRuntime
from ecusa_lead_engine.workers.reconciliation import JobReconciliationWorker


class Transaction:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class SessionFactory:
    def begin(self):
        return Transaction()

    def __call__(self):
        return Transaction()


class RecordingPublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[object, str | None]] = []
        self.countdowns: list[float | None] = []

    async def publish(
        self,
        job_id,
        *,
        company_id=None,
        owner_user_id=None,
        correlation_id=None,
        countdown=None,
    ):
        self.calls.append((job_id, company_id, owner_user_id, correlation_id))
        self.countdowns.append(countdown)
        return True


def runtime(coordinator, publisher):
    value = object.__new__(AsyncCeleryWorkerRuntime)
    value._settings = SimpleNamespace(
        job_worker_stale_after_seconds=3600,
        target_recheck_delay_seconds=5,
    )
    value._session_factory = SessionFactory()
    value._coordinator = coordinator
    value._publisher = publisher
    return value


def test_celery_uses_safe_initial_delivery_settings() -> None:
    from ecusa_lead_engine.celery_app import celery_app

    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.accept_content == ["json"]
    assert celery_app.conf.task_ignore_result is True
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is False
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.worker_concurrency == 1
    assert celery_app.conf.result_backend is None


@pytest.mark.asyncio
async def test_exact_job_id_is_published_as_json_string() -> None:
    calls = []

    class App:
        def send_task(self, name, **kwargs):
            calls.append((name, kwargs))

    job_id = uuid4()
    company_id = uuid4()
    owner_user_id = uuid4()
    publisher = CeleryJobPublisher(App(), queue="ecusa.jobs")  # type: ignore[arg-type]

    assert (
        await publisher.publish(
            job_id,
            company_id=company_id,
            owner_user_id=owner_user_id,
            correlation_id="corr",
        )
        is True
    )
    assert calls == [
        (
            "ecusa_lead_engine.process_job",
            {
                "args": [str(job_id), str(company_id), str(owner_user_id)],
                "queue": "ecusa.jobs",
                "countdown": None,
                "serializer": "json",
            },
        )
    ]


@pytest.mark.asyncio
async def test_task_claims_exact_id_and_nonterminal_pass_requeues(monkeypatch) -> None:
    company_id = uuid4()
    owner_user_id = uuid4()
    job = SimpleNamespace(
        id=uuid4(),
        company_id=company_id,
        owner_user_id=owner_user_id,
        correlation_id="corr",
        status="running",
    )
    calls = []

    class Repository:
        def __init__(self, session):
            del session

        async def claim_by_id(self, job_id, **kwargs):
            calls.append((job_id, kwargs["lease_expires_at"]))
            return job

        async def release_claim(self, job_id, **kwargs):
            calls.append(("release", job_id, kwargs["available_at"]))
            return True

        async def touch_claim(self, job_id, **kwargs):
            return True

    class Coordinator:
        async def run_pass(self, job_id):
            return JobPassResult(
                job_id,
                JobPassDisposition.PROGRESSED,
                False,
                TargetDecision.CONTINUE_DISCOVERY,
            )

    publisher = RecordingPublisher()
    monkeypatch.setattr("ecusa_lead_engine.workers.celery_runtime.JobRepository", Repository)
    worker_runtime = runtime(Coordinator(), publisher)

    assert await worker_runtime._execute(job.id) == "requeued"
    assert calls[0][0] == job.id
    assert publisher.calls == [(job.id, company_id, owner_user_id, "corr")]


@pytest.mark.asyncio
async def test_terminal_pass_does_not_requeue(monkeypatch) -> None:
    job = SimpleNamespace(id=uuid4(), correlation_id="corr", status="running")

    class Repository:
        def __init__(self, session):
            del session

        async def claim_by_id(self, job_id, **kwargs):
            del job_id, kwargs
            return job

        async def touch_claim(self, job_id, **kwargs):
            return True

    class Coordinator:
        async def run_pass(self, job_id):
            return JobPassResult(job_id, JobPassDisposition.COMPLETED, True)

    publisher = RecordingPublisher()
    monkeypatch.setattr("ecusa_lead_engine.workers.celery_runtime.JobRepository", Repository)

    assert await runtime(Coordinator(), publisher)._execute(job.id) == "terminal"
    assert publisher.calls == []


@pytest.mark.asyncio
async def test_waiting_pass_uses_delayed_guaranteed_recheck(monkeypatch) -> None:
    job = SimpleNamespace(id=uuid4(), correlation_id="corr", status="running")

    class Repository:
        def __init__(self, session):
            del session

        async def claim_by_id(self, job_id, **kwargs):
            del job_id, kwargs
            return job

        async def release_claim(self, job_id, **kwargs):
            del job_id, kwargs
            return True

        async def touch_claim(self, job_id, **kwargs):
            return True

    class Coordinator:
        async def run_pass(self, job_id):
            return JobPassResult(
                job_id,
                JobPassDisposition.WAITING_DELIVERY,
                False,
                TargetDecision.WAIT_FOR_INFLIGHT,
            )

    publisher = RecordingPublisher()
    monkeypatch.setattr("ecusa_lead_engine.workers.celery_runtime.JobRepository", Repository)

    assert await runtime(Coordinator(), publisher)._execute(job.id) == "requeued"
    assert publisher.countdowns == [5]


@pytest.mark.asyncio
async def test_duplicate_or_cancelled_message_that_cannot_claim_is_noop(monkeypatch) -> None:
    coordinator_calls = []

    class Repository:
        def __init__(self, session):
            del session

        async def claim_by_id(self, job_id, **kwargs):
            del job_id, kwargs
            return None

    class Coordinator:
        async def run_pass(self, job_id):
            coordinator_calls.append(job_id)

    monkeypatch.setattr("ecusa_lead_engine.workers.celery_runtime.JobRepository", Repository)
    publisher = RecordingPublisher()

    assert await runtime(Coordinator(), publisher)._execute(uuid4()) == "not_claimed"
    assert coordinator_calls == []
    assert publisher.calls == []


@pytest.mark.asyncio
async def test_duplicate_messages_cannot_run_coordinator_concurrently(monkeypatch) -> None:
    job = SimpleNamespace(id=uuid4(), correlation_id="corr", status="running")
    claim_lock = asyncio.Lock()
    claimed = False
    active = 0
    maximum = 0

    class Repository:
        def __init__(self, session):
            del session

        async def claim_by_id(self, job_id, **kwargs):
            nonlocal claimed
            del job_id, kwargs
            async with claim_lock:
                if claimed:
                    return None
                claimed = True
                return job

        async def release_claim(self, job_id, **kwargs):
            del job_id, kwargs
            return True

        async def touch_claim(self, job_id, **kwargs):
            return True

    class Coordinator:
        async def run_pass(self, job_id):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            await asyncio.sleep(0)
            active -= 1
            return JobPassResult(job_id, JobPassDisposition.PROGRESSED, False)

    monkeypatch.setattr("ecusa_lead_engine.workers.celery_runtime.JobRepository", Repository)
    worker_runtime = runtime(Coordinator(), RecordingPublisher())

    await asyncio.gather(worker_runtime._execute(job.id), worker_runtime._execute(job.id))
    assert maximum == 1


@pytest.mark.asyncio
async def test_publish_failure_leaves_committed_job_for_reconciliation() -> None:
    class App:
        def send_task(self, name, **kwargs):
            del name, kwargs
            raise ConnectionError("broker unavailable")

    publisher = CeleryJobPublisher(App(), queue="ecusa.jobs")  # type: ignore[arg-type]
    assert await publisher.publish(uuid4()) is False


@pytest.mark.asyncio
async def test_reconciliation_republishes_stranded_pending_job(monkeypatch) -> None:
    company_id = uuid4()
    owner_user_id = uuid4()
    job = SimpleNamespace(
        id=uuid4(),
        company_id=company_id,
        owner_user_id=owner_user_id,
        correlation_id="stranded",
    )

    class Repository:
        def __init__(self, session):
            del session

        async def list_reconcilable(self, **kwargs):
            assert kwargs["limit"] == 100
            return [job]

        async def recover_interrupted_verified_jobs(self):
            return []

    monkeypatch.setattr("ecusa_lead_engine.workers.reconciliation.JobRepository", Repository)
    publisher = RecordingPublisher()
    worker = JobReconciliationWorker(
        SessionFactory(),  # type: ignore[arg-type]
        publisher,
        interval_seconds=60,
        stale_after_seconds=3600,
    )

    assert await worker.run_once() == 1
    assert publisher.calls == [(job.id, company_id, owner_user_id, "stranded")]


def test_post_commit_dispatch_and_pipeline_boundaries_are_explicit() -> None:
    from ecusa_lead_engine.api import app, dependencies
    from ecusa_lead_engine.workers import candidates

    dependency_source = inspect.getsource(dependencies.get_job_creation_service)
    app_source = inspect.getsource(app.create_app)
    candidate_source = inspect.getsource(candidates)

    assert dependency_source.index("async with session_factory.begin()") < dependency_source.index(
        "dispatch_committed_job"
    )
    assert "claim_next(" not in inspect.getsource(AsyncCeleryWorkerRuntime._execute)
    assert "claim_by_id(" in inspect.getsource(AsyncCeleryWorkerRuntime._execute)
    assert "elif resolved_settings.job_worker_enabled:" in app_source
    assert "JobReconciliationWorker(" in app_source
    assert "celery" not in candidate_source.casefold()


def test_every_production_job_source_has_a_post_commit_dispatch_boundary() -> None:
    from ecusa_lead_engine.services import conversations
    from ecusa_lead_engine.workers import scheduler

    conversation_source = inspect.getsource(conversations.ConversationService._create_job)
    scheduler_source = inspect.getsource(scheduler.SchedulerWorker.run_once)

    assert conversation_source.index("async with self._session_factory.begin()") < (
        conversation_source.index("dispatch_committed_job")
    )
    assert scheduler_source.index("async with self._session_factory.begin()") < (
        scheduler_source.index("dispatch_committed_job")
    )
