"""Tests for stable schedule API routes without a database connection."""

from datetime import UTC, datetime, time
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.api.dependencies import get_schedule_service
from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.schedules import (
    RecurrenceType,
    ScheduleCreate,
    ScheduleResponse,
    ScheduleUpdate,
)

SCHEDULE_ID = UUID("00000000-0000-0000-0000-000000000010")
JOB_ID = UUID("00000000-0000-0000-0000-000000000020")
COMPANY_ID = UUID("00000000-0000-0000-0000-000000000030")
USER_ID = UUID("00000000-0000-0000-0000-000000000040")
NOW = datetime(2026, 1, 5, 13, 0, tzinfo=UTC)


def response_model(enabled: bool = True) -> ScheduleResponse:
    return ScheduleResponse(
        schedule_id=SCHEDULE_ID,
        name="Morning leads",
        enabled=enabled,
        recurrence_type=RecurrenceType.DAILY,
        timezone="America/New_York",
        time_of_day=time(9),
        target_leads=10,
        zip_codes=["01234"],
        business_types=[],
        exclusions=[],
        next_run_at=datetime(2026, 1, 5, 14, 0, tzinfo=UTC) if enabled else None,
        last_run_at=None,
        last_created_job_id=None,
        created_at=NOW,
        updated_at=NOW,
    )


class FakeScheduleService:
    def __init__(self) -> None:
        self.created: ScheduleCreate | None = None
        self.updated: ScheduleUpdate | None = None

    async def create(self, values: ScheduleCreate) -> ScheduleResponse:
        self.created = values
        return response_model()

    async def list(self, company_id: UUID) -> list[ScheduleResponse]:
        assert company_id == COMPANY_ID
        return [response_model()]

    async def get(self, schedule_id: UUID, company_id: UUID) -> ScheduleResponse:
        assert schedule_id == SCHEDULE_ID
        assert company_id == COMPANY_ID
        return response_model()

    async def update(
        self, schedule_id: UUID, values: ScheduleUpdate, company_id: UUID
    ) -> ScheduleResponse:
        assert schedule_id == SCHEDULE_ID
        assert company_id == COMPANY_ID
        self.updated = values
        return response_model(enabled=False)

    async def run_now(self, schedule_id: UUID, company_id: UUID) -> JobResponse:
        assert schedule_id == SCHEDULE_ID
        assert company_id == COMPANY_ID
        return JobResponse(
            job_id=JOB_ID,
            correlation_id="manual-run-correlation",
            status=JobStatus.PENDING,
            target_leads=10,
            zip_codes=["01234"],
            business_types=[],
            exclusions=[],
        )


def override_schedule_service(app: FastAPI) -> FakeScheduleService:
    service = FakeScheduleService()
    app.dependency_overrides[get_schedule_service] = lambda: service
    return service


async def test_create_list_and_get_schedule_routes(app: FastAPI, client: AsyncClient) -> None:
    service = override_schedule_service(app)
    payload = {
        "company_id": str(COMPANY_ID),
        "user_id": str(USER_ID),
        "name": "Morning leads",
        "recurrence_type": "daily",
        "timezone": "America/New_York",
        "time_of_day": "09:00:00",
        "target_leads": 10,
        "zip_codes": ["01234"],
    }

    created = await client.post("/api/v1/schedules", json=payload)
    listed = await client.get(f"/api/v1/schedules?company_id={COMPANY_ID}")
    fetched = await client.get(f"/api/v1/schedules/{SCHEDULE_ID}?company_id={COMPANY_ID}")

    assert created.status_code == 201
    assert listed.status_code == fetched.status_code == 200
    assert listed.json() == [fetched.json()]
    assert service.created is not None
    assert service.created.timezone == "America/New_York"


async def test_patch_disables_schedule(app: FastAPI, client: AsyncClient) -> None:
    service = override_schedule_service(app)

    response = await client.patch(
        f"/api/v1/schedules/{SCHEDULE_ID}?company_id={COMPANY_ID}",
        json={"enabled": False},
    )

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["next_run_at"] is None
    assert service.updated == ScheduleUpdate(enabled=False)


async def test_run_now_returns_normal_job_response(app: FastAPI, client: AsyncClient) -> None:
    override_schedule_service(app)

    response = await client.post(f"/api/v1/schedules/{SCHEDULE_ID}/run-now?company_id={COMPANY_ID}")

    assert response.status_code == 201
    assert response.json()["job_id"] == str(JOB_ID)
    assert response.json()["status"] == "pending"
