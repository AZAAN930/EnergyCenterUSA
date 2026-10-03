"""Durable job cancellation behavior without SQL Server or external calls."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.api.dependencies import get_job_cancellation_service
from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.jobs import JobRecoveryResponse
from ecusa_lead_engine.models.persistence import JobStatus, ZipProgress, ZipState
from ecusa_lead_engine.repositories.errors import (
    JobCancellationConflictError,
    RecordNotFoundError,
)
from ecusa_lead_engine.repositories.jobs import JobCancellationResult
from ecusa_lead_engine.services.coordinator import JobCoordinator, JobPassDisposition
from ecusa_lead_engine.services.jobs import JobCancellationService

JOB_ID = UUID("00000000-0000-0000-0000-000000000777")
NOW = datetime(2026, 9, 7, tzinfo=UTC)


def make_job(status: JobStatus) -> Job:
    job = Job()
    job.id = JOB_ID
    job.status = status.value
    job.requested_total = 3
    job.verified_count = 0
    job.reserved_count = 0
    job.delivered_count = 0
    job.serper_request_count = 0
    job.requested_zip_codes = ["43001"]
    job.zip_state = ZipState({"43001": ZipProgress(zip_code="43001")})
    job.failure_summary = None
    job.created_at = NOW
    job.started_at = NOW if status is not JobStatus.PENDING else None
    job.updated_at = NOW
    job.completed_at = NOW if status not in {JobStatus.PENDING, JobStatus.RUNNING} else None
    return job


class Context:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *args):
        return None


class Factory:
    def begin(self):
        return Context()

    def __call__(self):
        return Context()


class FakeJobs:
    job = make_job(JobStatus.PENDING)

    def __init__(self, session):
        del session

    async def cancel(self, job_id):
        if job_id != JOB_ID:
            raise RecordNotFoundError
        previous = JobStatus(self.job.status)
        if previous in {JobStatus.PENDING, JobStatus.RUNNING}:
            self.job.status = JobStatus.CANCELLED.value
            self.job.completed_at = NOW
            return JobCancellationResult(self.job, previous, True)
        return JobCancellationResult(self.job, previous, False)

    async def require(self, job_id):
        if job_id != JOB_ID:
            raise RecordNotFoundError
        return self.job


class FakeCandidates:
    cancellations = 0

    def __init__(self, session):
        del session

    async def cancel_pending_deliveries(self, job_id):
        assert job_id == JOB_ID
        type(self).cancellations += 1
        return 1


@pytest.mark.parametrize("initial", [JobStatus.PENDING, JobStatus.RUNNING])
@pytest.mark.asyncio
async def test_active_job_cancels_and_emits_after_commit(monkeypatch, initial) -> None:
    FakeJobs.job = make_job(initial)
    FakeCandidates.cancellations = 0
    emitted = []

    async def emit(job_id):
        emitted.append(job_id)
        return True

    monkeypatch.setattr("ecusa_lead_engine.services.jobs.JobRepository", FakeJobs)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.CandidateRepository", FakeCandidates)
    snapshot = await JobCancellationService(Factory(), progress_emission=emit).cancel(JOB_ID)

    assert snapshot.status is JobStatus.CANCELLED
    assert snapshot.completed_at == NOW
    assert FakeCandidates.cancellations == 1
    assert emitted == [JOB_ID]


@pytest.mark.asyncio
async def test_cancelled_is_idempotent(monkeypatch) -> None:
    FakeJobs.job = make_job(JobStatus.CANCELLED)
    FakeCandidates.cancellations = 0
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.JobRepository", FakeJobs)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.CandidateRepository", FakeCandidates)

    snapshot = await JobCancellationService(Factory()).cancel(JOB_ID)

    assert snapshot.status is JobStatus.CANCELLED
    assert FakeCandidates.cancellations == 0


@pytest.mark.parametrize(
    "terminal",
    [JobStatus.COMPLETED, JobStatus.PARTIALLY_COMPLETED, JobStatus.FAILED],
)
@pytest.mark.asyncio
async def test_terminal_history_cannot_be_cancelled(monkeypatch, terminal) -> None:
    FakeJobs.job = make_job(terminal)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.JobRepository", FakeJobs)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.CandidateRepository", FakeCandidates)

    with pytest.raises(JobCancellationConflictError):
        await JobCancellationService(Factory()).cancel(JOB_ID)
    assert FakeJobs.job.status == terminal.value


@pytest.mark.asyncio
async def test_progress_failure_does_not_undo_cancellation(monkeypatch) -> None:
    FakeJobs.job = make_job(JobStatus.RUNNING)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.JobRepository", FakeJobs)
    monkeypatch.setattr("ecusa_lead_engine.services.jobs.CandidateRepository", FakeCandidates)

    async def fail(job_id):
        del job_id
        raise TimeoutError

    snapshot = await JobCancellationService(Factory(), progress_emission=fail).cancel(JOB_ID)
    assert snapshot.status is JobStatus.CANCELLED


@pytest.mark.asyncio
async def test_old_worker_finalize_cannot_overwrite_cancelled(monkeypatch) -> None:
    cancelled = make_job(JobStatus.CANCELLED)

    class FinalizeRepository:
        updates = 0

        def __init__(self, session):
            del session

        async def require(self, job_id):
            assert job_id == JOB_ID
            return cancelled

        async def update_state(self, *args, **kwargs):
            type(self).updates += 1

    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.JobRepository", FinalizeRepository)
    coordinator = object.__new__(JobCoordinator)
    coordinator._session_factory = Factory()
    coordinator._progress_emission = None

    result = await coordinator._finalize(cancelled, JobStatus.COMPLETED)

    assert result.disposition is JobPassDisposition.CANCELLED
    assert cancelled.status == JobStatus.CANCELLED.value
    assert FinalizeRepository.updates == 0


class ApiService:
    def __init__(self, outcome):
        self.outcome = outcome

    async def cancel(self, job_id, company_id=None):
        assert job_id == JOB_ID
        del company_id
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def snapshot() -> JobRecoveryResponse:
    return JobRecoveryResponse(
        job_id=JOB_ID,
        status=JobStatus.CANCELLED,
        target_leads=3,
        verified_leads=0,
        reserved_leads=0,
        delivered_leads=0,
        serper_requests=0,
        current_zip=None,
        total_zips=1,
        exhausted_zips=0,
        failure_summary=None,
        created_at=NOW,
        started_at=None,
        updated_at=NOW,
        completed_at=NOW,
    )


@pytest.mark.asyncio
async def test_cancel_api_returns_typed_snapshot(app: FastAPI, client: AsyncClient) -> None:
    app.dependency_overrides[get_job_cancellation_service] = lambda: ApiService(snapshot())
    response = await client.post(f"/api/v1/jobs/{JOB_ID}/cancel?company_id={UUID(int=0)}")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


@pytest.mark.parametrize(
    ("error", "expected"),
    [(RecordNotFoundError(), 404), (JobCancellationConflictError(), 409)],
)
@pytest.mark.asyncio
async def test_cancel_api_maps_safe_errors(app, client, error, expected) -> None:
    app.dependency_overrides[get_job_cancellation_service] = lambda: ApiService(error)
    response = await client.post(f"/api/v1/jobs/{JOB_ID}/cancel?company_id={UUID(int=0)}")
    assert response.status_code == expected
