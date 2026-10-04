"""Bounded Phase 11B polling worker tests without SQL Server or network access."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError, InvalidRequestError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import RequestSource
from ecusa_lead_engine.services.coordinator import JobPassDisposition, JobPassError, JobPassResult
from ecusa_lead_engine.workers.jobs import JobWorker, _database_error_details


@pytest.mark.asyncio
async def test_startup_reopens_stranded_verified_job_before_claiming_work() -> None:
    events: list[object] = []
    recovered_job_id = uuid4()

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Factory:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def recover_interrupted_verified_jobs(self):
            events.append("recover")
            return [recovered_job_id]

        async def claim_next(self, **kwargs):
            del kwargs
            events.append("claim")
            return None

    worker = JobWorker(
        Factory(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=30,
        job_repository_factory=Repository,  # type: ignore[arg-type]
    )

    assert await worker.run_once() == 0
    assert await worker.run_once() == 0
    assert events == ["recover", "claim", "claim"]


class SessionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class SessionFactory:
    def begin(self):
        return SessionContext()


class FakeJobRepository:
    def __init__(self, jobs):
        self.jobs = list(jobs)
        self.records = {job.id: job for job in jobs}
        self.claim_calls = 0
        self.released = []

    async def claim_next(self, **kwargs):
        del kwargs
        self.claim_calls += 1
        return self.jobs.pop(0) if self.jobs else None

    async def release_claim(self, job_id, **kwargs):
        self.released.append((job_id, kwargs["available_at"]))
        return True

    async def require(self, job_id):
        return self.records[job_id]

    async def update_state(self, job_id, target, *, failure_summary=None):
        record = self.records[job_id]
        record.status = target.value
        record.failure_summary = failure_summary
        return record


class FakeCoordinator:
    def __init__(self, *, terminal: bool = False, error: Exception | None = None) -> None:
        self.ids = []
        self.terminal = terminal
        self.active = 0
        self.maximum_active = 0
        self.error = error

    async def run_pass(self, job_id):
        self.ids.append(job_id)
        if self.error is not None:
            raise self.error
        self.active += 1
        self.maximum_active = max(self.maximum_active, self.active)
        await asyncio.sleep(0)
        self.active -= 1
        return JobPassResult(job_id, JobPassDisposition.PROGRESSED, self.terminal)


def job(source: RequestSource):
    return SimpleNamespace(
        id=uuid4(),
        correlation_id=source.value,
        request_source=source.value,
        status=JobStatus.RUNNING.value,
        failure_summary=None,
    )


@pytest.mark.asyncio
async def test_worker_uses_same_coordinator_for_every_request_source() -> None:
    jobs = [job(source) for source in RequestSource]
    repository = FakeJobRepository(jobs)
    coordinator = FakeCoordinator()
    worker = JobWorker(
        SessionFactory(),
        coordinator,
        concurrency=len(jobs),
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )

    processed = await worker.run_once()

    assert processed == len(jobs)
    assert coordinator.ids == [item.id for item in jobs]


@pytest.mark.asyncio
async def test_worker_refreshes_provider_credentials_before_running_job_pass() -> None:
    events: list[str] = []
    pending = job(RequestSource.STRUCTURED_API)
    repository = FakeJobRepository([pending])

    class OrderingCoordinator(FakeCoordinator):
        async def run_pass(self, job_id):
            events.append("coordinator")
            return await super().run_pass(job_id)

    async def refresh_credentials() -> None:
        events.append("credentials")

    worker = JobWorker(
        SessionFactory(),
        OrderingCoordinator(),
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
        before_job_pass=refresh_credentials,
    )

    await worker.run_once()

    assert events == ["credentials", "coordinator"]


@pytest.mark.asyncio
async def test_worker_never_claims_more_than_configured_concurrency() -> None:
    jobs = [job(RequestSource.STRUCTURED_API) for _ in range(5)]
    repository = FakeJobRepository(jobs)
    coordinator = FakeCoordinator()
    worker = JobWorker(
        SessionFactory(),
        coordinator,
        concurrency=2,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )

    assert await worker.run_once() == 2
    assert coordinator.maximum_active == 2
    assert len(repository.jobs) == 3


@pytest.mark.asyncio
async def test_nonterminal_pass_is_released_for_future_recovery() -> None:
    pending = job(RequestSource.NATURAL_LANGUAGE)
    repository = FakeJobRepository([pending])
    worker = JobWorker(
        SessionFactory(),
        FakeCoordinator(),
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )

    await worker.run_once()

    assert [job_id for job_id, _ in repository.released] == [pending.id]


@pytest.mark.asyncio
async def test_terminal_pass_is_not_released() -> None:
    pending = job(RequestSource.SCHEDULE)
    repository = FakeJobRepository([pending])
    worker = JobWorker(
        SessionFactory(),
        FakeCoordinator(terminal=True),
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )

    await worker.run_once()

    assert repository.released == []


@pytest.mark.asyncio
async def test_pre_signalled_shutdown_claims_no_new_jobs() -> None:
    repository = FakeJobRepository([job(RequestSource.BULK_UPLOAD)])
    worker = JobWorker(
        SessionFactory(),
        FakeCoordinator(),
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )
    stop = asyncio.Event()
    stop.set()

    await worker.run(stop)

    assert repository.claim_calls == 0


@pytest.mark.asyncio
async def test_idle_worker_waits_on_stop_event_instead_of_busy_loop() -> None:
    repository = FakeJobRepository([])
    worker = JobWorker(
        SessionFactory(),
        FakeCoordinator(),
        concurrency=1,
        poll_interval_seconds=60,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    await asyncio.sleep(0)
    stop.set()
    await task

    assert repository.claim_calls == 1


@pytest.mark.asyncio
async def test_invalid_request_error_is_non_retryable_and_durably_fails_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = job(RequestSource.STRUCTURED_API)
    repository = FakeJobRepository([pending])
    error = JobPassError(
        cause=InvalidRequestError(
            "This session is provisioning a new connection; concurrent operations are not permitted"
        ),
        stage="discovery",
        discovery_committed=False,
        session_in_transaction=True,
        transaction_origin="AUTOBEGIN",
    )
    coordinator = FakeCoordinator(error=error)
    logged: list[dict[str, object]] = []

    class CapturingLogger:
        def error(self, event, **values):
            logged.append({"event": event, **values})

        def info(self, event, **values):
            return None

        def warning(self, event, **values):
            return None

    monkeypatch.setattr("ecusa_lead_engine.workers.jobs.logger", CapturingLogger())
    worker = JobWorker(
        SessionFactory(),
        coordinator,
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        job_repository_factory=lambda session: repository,
    )

    await worker.run_once()

    assert coordinator.ids == [pending.id]
    assert pending.status == JobStatus.FAILED.value
    assert pending.failure_summary == "Internal processing error"
    assert repository.released == []
    failure_log = next(item for item in logged if item["event"] == "job_worker_pass_failed")
    assert failure_log == {
        "event": "job_worker_pass_failed",
        "job_id": str(pending.id),
        "correlation_id": pending.correlation_id,
        "stage": "discovery",
        "error_type": "InvalidRequestError",
        "error_message": (
            "This session is provisioning a new connection; concurrent operations are not permitted"
        ),
        "database_sqlstate": None,
        "database_error_number": None,
        "failure_kind": "non_retryable_internal",
        "retryable": False,
        "retry_attempt": 1,
        "next_retry_at": None,
        "retry_delay_seconds": None,
        "session_in_transaction": True,
        "transaction_origin": "AUTOBEGIN",
        "discovery_persistence_committed": False,
    }


@pytest.mark.asyncio
async def test_generic_dbapi_failure_is_retried_and_exposes_only_safe_driver_codes() -> None:
    pending = job(RequestSource.STRUCTURED_API)
    current = datetime(2026, 9, 7, 12, tzinfo=UTC)
    repository = FakeJobRepository([pending])
    original = Exception("HYT00", "[HYT00] SQL Server lock request timed out (1222)")
    error = DBAPIError("sensitive statement", {"secret": "value"}, original, False)
    worker = JobWorker(
        SessionFactory(),
        FakeCoordinator(error=error),
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        retry_max_attempts=3,
        retry_initial_delay_seconds=10,
        retry_max_delay_seconds=20,
        retry_jitter_ratio=0,
        now=lambda: current,
        job_repository_factory=lambda session: repository,
    )

    await worker.run_once()

    assert pending.status == JobStatus.RUNNING.value
    assert repository.released == [(pending.id, current + timedelta(seconds=10))]
    assert _database_error_details(error) == ("HYT00", 1222)


@pytest.mark.asyncio
async def test_transient_failures_use_bounded_backoff_then_fail_durably() -> None:
    pending = job(RequestSource.STRUCTURED_API)
    current = datetime(2026, 9, 7, 12, tzinfo=UTC)
    repository = FakeJobRepository([pending, pending, pending])
    coordinator = FakeCoordinator(error=SQLAlchemyTimeoutError("pool unavailable"))
    worker = JobWorker(
        SessionFactory(),
        coordinator,
        concurrency=1,
        poll_interval_seconds=1,
        stale_after_seconds=60,
        retry_max_attempts=3,
        retry_initial_delay_seconds=10,
        retry_max_delay_seconds=20,
        retry_jitter_ratio=0,
        now=lambda: current,
        random_value=lambda: 0.5,
        job_repository_factory=lambda session: repository,
    )

    await worker.run_once()
    await worker.run_once()
    await worker.run_once()

    assert len(repository.released) == 2
    assert [available for _, available in repository.released] == [
        current + timedelta(seconds=10),
        current + timedelta(seconds=20),
    ]
    assert pending.status == JobStatus.FAILED.value
    assert pending.failure_summary == "Internal processing error"
