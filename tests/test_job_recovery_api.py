"""Read-only durable job recovery contract tests."""

from datetime import datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.api.dependencies import get_job_read_service
from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.jobs import JobRecoveryResponse
from ecusa_lead_engine.models.persistence import JobStatus, ZipProgress, ZipState, ZipStatus
from ecusa_lead_engine.repositories.errors import RecordNotFoundError
from ecusa_lead_engine.services.jobs import JobReadService

JOB_ID = UUID("00000000-0000-0000-0000-000000000721")
NOW = datetime(2026, 9, 7, 12, 0)


def job(status: JobStatus = JobStatus.RUNNING) -> Job:
    return Job(
        id=JOB_ID,
        correlation_id="recovery-test",
        request_source="structured_api",
        requested_total=20,
        requested_zip_codes=["43001", "43002", "43003"],
        business_types=[],
        exclusions=[],
        zip_state=ZipState(
            {
                "43001": ZipProgress(
                    zip_code="43001",
                    status=ZipStatus.EXHAUSTED,
                    discovery_exhausted=False,
                ),
                "43002": ZipProgress(zip_code="43002", status=ZipStatus.RUNNING),
                "43003": ZipProgress(zip_code="43003", discovery_exhausted=True),
            }
        ),
        status=status.value,
        verified_count=14,
        reserved_count=10,
        delivered_count=7,
        serper_request_count=3,
        failure_summary="target could not be reached" if status is JobStatus.FAILED else None,
        created_at=NOW,
        started_at=NOW,
        updated_at=NOW,
        completed_at=NOW if status not in {JobStatus.PENDING, JobStatus.RUNNING} else None,
    )


class Repository:
    def __init__(self, record: Job | None) -> None:
        self.record = record
        self.require_calls: list[UUID] = []

    async def require(self, job_id: UUID) -> Job:
        self.require_calls.append(job_id)
        if self.record is None:
            raise RecordNotFoundError("job was not found")
        return self.record


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.PENDING,
        JobStatus.RUNNING,
        JobStatus.COMPLETED,
        JobStatus.PARTIALLY_COMPLETED,
        JobStatus.FAILED,
    ],
)
async def test_job_recovery_returns_truthful_durable_snapshot(status: JobStatus) -> None:
    repository = Repository(job(status))

    response = await JobReadService(repository).get_job(JOB_ID)

    assert repository.require_calls == [JOB_ID]
    assert response.status is status
    assert response.target_leads == 20
    assert response.verified_leads == 14
    assert response.reserved_leads == 10
    assert response.delivered_leads == 7
    assert response.serper_requests == 3
    assert response.current_zip == ("43002" if status is JobStatus.RUNNING else None)
    assert response.total_zips == 3
    assert response.exhausted_zips == 2
    assert response.failure_summary == (
        "target could not be reached" if status is JobStatus.FAILED else None
    )
    assert response.created_at == NOW
    assert response.started_at == NOW
    assert response.updated_at == NOW
    assert response.completed_at == (
        None if status in {JobStatus.PENDING, JobStatus.RUNNING} else NOW
    )


async def test_current_zip_is_null_when_multiple_zips_are_running() -> None:
    record = job()
    record.zip_state.root["43003"] = ZipProgress(zip_code="43003", status=ZipStatus.RUNNING)

    response = await JobReadService(Repository(record)).get_job(JOB_ID)

    assert response.current_zip is None


class ApiService:
    def __init__(self, result: JobRecoveryResponse | None) -> None:
        self.result = result

    async def get_job(
        self, job_id: UUID, company_id: UUID | None = None
    ) -> JobRecoveryResponse:
        del company_id
        if self.result is None:
            raise RecordNotFoundError(f"job {job_id} was not found")
        return self.result


async def test_job_recovery_route_and_safe_not_found(
    app: FastAPI,
    client: AsyncClient,
) -> None:
    result = await JobReadService(Repository(job())).get_job(JOB_ID)
    app.dependency_overrides[get_job_read_service] = lambda: ApiService(result)

    response = await client.get(f"/api/v1/jobs/{JOB_ID}?company_id={UUID(int=0)}")

    assert response.status_code == 200
    assert response.json()["job_id"] == str(JOB_ID)
    assert response.json()["current_zip"] == "43002"

    app.dependency_overrides[get_job_read_service] = lambda: ApiService(None)
    missing = await client.get(
        f"/api/v1/jobs/00000000-0000-0000-0000-000000000799?company_id={UUID(int=0)}"
    )
    assert missing.status_code == 404
    assert missing.json() == {"detail": "job was not found"}
