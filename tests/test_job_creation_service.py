"""Tests for the shared normalized-request persistence service."""

from uuid import UUID, uuid4

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.persistence import JobCreate, JobStatus, ZipStatus
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.services.jobs import JobCreationService


class RecordingJobWriter:
    def __init__(self) -> None:
        self.values: JobCreate | None = None

    async def create(self, values: JobCreate) -> Job:
        self.values = values
        return Job(
            id=uuid4(),
            correlation_id=values.correlation_id,
            owner_user_id=values.owner_user_id,
            request_source=values.request_source.value,
            requested_total=values.requested_total,
            business_types=values.business_types,
            exclusions=values.exclusions,
            requested_zip_codes=values.requested_zip_codes,
            zip_state=values.zip_state,
            status=JobStatus.PENDING.value,
        )


async def test_shared_service_maps_request_and_initializes_zip_state() -> None:
    writer = RecordingJobWriter()
    service = JobCreationService(writer)
    request = ScrapeRequest(
        target_leads=40,
        zip_codes=["01234", "45001"],
        business_types=["restaurant"],
        exclusions=["large chains"],
        search_query_terms=["local dining"],
    )

    response = await service.create(request, RequestSource.BULK_UPLOAD)

    assert writer.values is not None
    assert writer.values.request_source is RequestSource.BULK_UPLOAD
    assert writer.values.requested_total == 40
    assert writer.values.business_types == ["restaurant"]
    assert writer.values.exclusions == ["large chains"]
    assert set(writer.values.zip_state.root) == {"01234", "45001"}
    assert all(
        progress.status is ZipStatus.PENDING
        and progress.discovered_count == 0
        and progress.reserved_count == 0
        and progress.serper_pages_requested == 0
        and progress.discovery_query_terms == ["local dining"]
        for progress in writer.values.zip_state.root.values()
    )
    assert response.target_leads == 40
    assert response.status is JobStatus.PENDING
    assert response.correlation_id == writer.values.correlation_id


async def test_shared_service_persists_authenticated_user_identity() -> None:
    owner_user_id = uuid4()
    writer = RecordingJobWriter()

    await JobCreationService(writer).create(
        ScrapeRequest(target_leads=1, zip_codes=["01234"], user_id=owner_user_id),
        RequestSource.STRUCTURED_API,
    )

    assert writer.values is not None
    assert writer.values.owner_user_id == owner_user_id


async def test_missing_identity_uses_explicit_system_owner() -> None:
    writer = RecordingJobWriter()

    await JobCreationService(writer).create(
        ScrapeRequest(target_leads=1, zip_codes=["01234"]),
        RequestSource.SCHEDULE,
    )

    assert writer.values is not None
    assert writer.values.owner_user_id == UUID(int=0)


async def test_shared_service_generates_distinct_correlation_ids() -> None:
    writer = RecordingJobWriter()
    service = JobCreationService(writer)
    request = ScrapeRequest(target_leads=1, zip_codes=["01234"])

    first = await service.create(request, RequestSource.STRUCTURED_API)
    second = await service.create(request, RequestSource.STRUCTURED_API)

    assert first.correlation_id != second.correlation_id


async def test_shared_service_accepts_internal_occurrence_correlation_id() -> None:
    writer = RecordingJobWriter()
    service = JobCreationService(writer)

    response = await service.create(
        ScrapeRequest(target_leads=1, zip_codes=["01234"]),
        RequestSource.SCHEDULE,
        correlation_id="schedule:stable-occurrence",
    )

    assert writer.values is not None
    assert writer.values.request_source is RequestSource.SCHEDULE
    assert writer.values.correlation_id == "schedule:stable-occurrence"
    assert response.correlation_id == "schedule:stable-occurrence"
