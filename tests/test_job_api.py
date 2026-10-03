"""Tests for Phase 3 API adapters without SQL Server, Ollama, or scraper work."""

from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.adapters.intents import IntentParserError, ParsedIntent
from ecusa_lead_engine.api.dependencies import get_job_creation_service
from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest

JOB_ID = UUID("00000000-0000-0000-0000-000000000001")
COMPANY_ID = UUID("00000000-0000-0000-0000-000000000002")
USER_ID = UUID("00000000-0000-0000-0000-000000000003")


class RecordingJobCreationService:
    def __init__(self) -> None:
        self.calls: list[tuple[ScrapeRequest, RequestSource]] = []

    async def create(self, request: ScrapeRequest, source: RequestSource) -> JobResponse:
        self.calls.append((request, source))
        return JobResponse(
            job_id=JOB_ID,
            correlation_id="generated-correlation-id",
            status=JobStatus.PENDING,
            target_leads=request.target_leads,
            zip_codes=request.zip_codes,
            business_types=request.business_types,
            exclusions=request.exclusions,
        )


class FakeIntentParser:
    def __init__(self, result: ParsedIntent) -> None:
        self.result = result

    async def parse(self, text: str) -> ParsedIntent:
        assert text
        return self.result


class MalformedIntentParser:
    async def parse(self, text: str) -> ParsedIntent:
        del text
        raise IntentParserError("malformed parser result")


def override_job_service(app: FastAPI) -> RecordingJobCreationService:
    service = RecordingJobCreationService()
    app.dependency_overrides[get_job_creation_service] = lambda: service
    return service


async def test_structured_job_endpoint_normalizes_and_persists(
    app: FastAPI, client: AsyncClient
) -> None:
    service = override_job_service(app)

    response = await client.post(
        "/api/v1/jobs",
        json={
            "company_id": str(COMPANY_ID),
            "user_id": str(USER_ID),
            "target_leads": 40,
            "zip_codes": [" 01234 ", "45001", "01234"],
            "business_types": [" restaurant "],
            "exclusions": [],
        },
    )

    assert response.status_code == 201
    assert response.json() == {
        "job_id": str(JOB_ID),
        "correlation_id": "generated-correlation-id",
        "status": "pending",
        "target_leads": 40,
        "zip_codes": ["01234", "45001"],
        "business_types": ["restaurant"],
        "exclusions": [],
    }
    assert service.calls[0][1] is RequestSource.STRUCTURED_API


async def test_structured_job_rejects_invalid_zip_and_target(
    app: FastAPI, client: AsyncClient
) -> None:
    service = override_job_service(app)

    response = await client.post(
        "/api/v1/jobs",
        json={"target_leads": 0, "zip_codes": ["1234"]},
    )

    assert response.status_code == 422
    assert service.calls == []


async def test_csv_bulk_endpoint_uses_shared_service(app: FastAPI, client: AsyncClient) -> None:
    service = override_job_service(app)

    response = await client.post(
        "/api/v1/jobs/from-file",
        data={
            "company_id": str(COMPANY_ID),
            "user_id": str(USER_ID),
            "target_leads": "5",
            "business_types": ["restaurant"],
            "exclusions": ["large chains"],
        },
        files={"file": ("zips.csv", b"zip_code\n01234\n45001\n01234\n", "text/csv")},
    )

    assert response.status_code == 201
    request, source = service.calls[0]
    assert source is RequestSource.BULK_UPLOAD
    assert request.zip_codes == ["01234", "45001"]
    assert request.business_types == ["restaurant"]
    assert request.exclusions == ["large chains"]


async def test_bulk_endpoint_rejects_unsupported_upload(app: FastAPI, client: AsyncClient) -> None:
    service = override_job_service(app)

    response = await client.post(
        "/api/v1/jobs/from-file",
        data={"target_leads": "5", "company_id": str(COMPANY_ID), "user_id": str(USER_ID)},
        files={"file": ("zips.pdf", b"not a PDF", "application/pdf")},
    )

    assert response.status_code == 422
    assert service.calls == []


async def test_bulk_endpoint_rejects_invalid_zip(app: FastAPI, client: AsyncClient) -> None:
    service = override_job_service(app)

    response = await client.post(
        "/api/v1/jobs/from-file",
        data={"target_leads": "5", "company_id": str(COMPANY_ID), "user_id": str(USER_ID)},
        files={"file": ("zips.csv", b"zip_code\n1234\n", "text/csv")},
    )

    assert response.status_code == 422
    assert service.calls == []


async def test_bulk_endpoint_enforces_upload_limit(app: FastAPI, client: AsyncClient) -> None:
    service = override_job_service(app)
    app.state.settings.bulk_upload_max_bytes = 1024

    response = await client.post(
        "/api/v1/jobs/from-file",
        data={"target_leads": "5", "company_id": str(COMPANY_ID), "user_id": str(USER_ID)},
        files={"file": ("zips.csv", b"1" * 1025, "text/csv")},
    )

    assert response.status_code == 413
    assert service.calls == []


async def test_natural_language_endpoint_uses_fake_parser(
    app: FastAPI, client: AsyncClient
) -> None:
    service = override_job_service(app)
    app.state.intent_parser = FakeIntentParser(
        ParsedIntent(
            target_leads=40,
            zip_codes=["01234", "45001"],
            business_types=["restaurant"],
        )
    )

    response = await client.post(
        "/api/v1/jobs/from-text",
        json={
            "text": "I want 40 restaurants across 01234 and 45001",
            "company_id": str(COMPANY_ID),
            "user_id": str(USER_ID),
        },
    )

    assert response.status_code == 201
    assert service.calls[0][1] is RequestSource.NATURAL_LANGUAGE
    assert response.json()["zip_codes"] == ["01234", "45001"]


async def test_natural_language_missing_fields_does_not_create_job(
    app: FastAPI, client: AsyncClient
) -> None:
    service = override_job_service(app)
    app.state.intent_parser = FakeIntentParser(ParsedIntent(zip_codes=["01234"]))

    response = await client.post(
        "/api/v1/jobs/from-text",
        json={
            "text": "Find restaurants in 01234",
            "company_id": str(COMPANY_ID),
            "user_id": str(USER_ID),
        },
    )

    assert response.status_code == 422
    assert response.json() == {"status": "missing_fields", "missing_fields": ["target_leads"]}
    assert service.calls == []


async def test_natural_language_malformed_result_does_not_create_job(
    app: FastAPI, client: AsyncClient
) -> None:
    service = override_job_service(app)
    app.state.intent_parser = MalformedIntentParser()

    response = await client.post(
        "/api/v1/jobs/from-text",
        json={"text": "Create something", "company_id": str(COMPANY_ID), "user_id": str(USER_ID)},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "intent parser returned invalid output"}
    assert service.calls == []
