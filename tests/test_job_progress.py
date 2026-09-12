"""Advisory .NET progress delivery tests without live services or SQL Server."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from ecusa_lead_engine.delivery.progress import (
    DotNetJobProgressClient,
    JobProgressEmitter,
    ProgressPostResult,
)
from ecusa_lead_engine.models.jobs import JobRecoveryResponse
from ecusa_lead_engine.models.persistence import JobStatus

JOB_ID = UUID("00000000-0000-0000-0000-000000000801")
NOW = datetime(2026, 9, 7, 12, 0, tzinfo=UTC)


def snapshot(**changes: object) -> JobRecoveryResponse:
    values: dict[str, object] = {
        "job_id": JOB_ID,
        "status": JobStatus.RUNNING,
        "target_leads": 20,
        "verified_leads": 7,
        "reserved_leads": 5,
        "delivered_leads": 4,
        "serper_requests": 3,
        "current_zip": "43215",
        "total_zips": 3,
        "exhausted_zips": 1,
        "failure_summary": None,
        "created_at": NOW,
        "started_at": NOW,
        "updated_at": NOW,
        "completed_at": None,
    }
    values.update(changes)
    return JobRecoveryResponse.model_validate(values)


class TokenProvider:
    def __init__(self, tokens: list[str] | None = None) -> None:
        self.tokens = tokens or ["token"]
        self.calls = 0
        self.invalidated: list[str] = []

    async def access_token(self) -> str:
        token = self.tokens[min(self.calls, len(self.tokens) - 1)]
        self.calls += 1
        return token

    async def invalidate(self, token: str) -> None:
        self.invalidated.append(token)


class RecordingClient:
    def __init__(self, results: list[ProgressPostResult] | None = None) -> None:
        self.results = results or [ProgressPostResult(True, status_code=202)]
        self.events = []

    async def post(self, event):
        self.events.append(event)
        return self.results.pop(0)


class FixedSnapshotEmitter(JobProgressEmitter):
    def __init__(self, current: JobRecoveryResponse, client: RecordingClient) -> None:
        super().__init__(object(), client, now=lambda: NOW)
        self.current = current
        self.snapshot_reads = 0

    async def _has_notification_owner(self, job_id: UUID) -> bool:
        assert job_id == JOB_ID
        return True

    async def _snapshot(self, job_id: UUID) -> JobRecoveryResponse:
        assert job_id == JOB_ID
        self.snapshot_reads += 1
        return self.current


class OwnerSession:
    def __init__(self, owner_user_id: UUID | None) -> None:
        self.owner_user_id = owner_user_id

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def scalar(self, _):
        return self.owner_user_id


class OwnerSessionFactory:
    def __init__(self, owner_user_id: UUID | None) -> None:
        self.owner_user_id = owner_user_id

    def __call__(self):
        return OwnerSession(self.owner_user_id)


async def test_system_or_missing_owner_suppresses_user_progress_callback() -> None:
    for owner_user_id in (UUID(int=0), None):
        client = RecordingClient()
        emitter = JobProgressEmitter(OwnerSessionFactory(owner_user_id), client)

        assert await emitter.emit(JOB_ID) is False
        assert client.events == []


async def test_payload_matches_exact_dotnet_contract() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202, request=request)

    recording = RecordingClient()
    emitter = FixedSnapshotEmitter(snapshot(), recording)
    await emitter.emit(JOB_ID)
    event = recording.events[0]

    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetJobProgressClient(http, token_provider=TokenProvider()).post(event)

    assert result.delivered is True
    assert requests[0].url.path == f"/api/internal/lead-search/jobs/{JOB_ID}/progress"
    assert json.loads(requests[0].read()) == {
        "eventId": str(event.event_id),
        "eventType": "lead_search_job_progress",
        "occurredAt": "2026-09-07T12:00:00Z",
        "jobId": str(JOB_ID),
        "status": "running",
        "targetLeads": 20,
        "verifiedLeads": 7,
        "reservedLeads": 5,
        "deliveredLeads": 4,
        "serperRequests": 3,
        "currentZip": "43215",
        "totalZips": 3,
        "exhaustedZips": 1,
        "failureSummary": None,
    }


async def test_401_reuses_existing_reauthentication_behavior() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(401 if len(requests) == 1 else 202, request=request)

    provider = TokenProvider(["expired", "fresh"])
    event_client = RecordingClient()
    emitter = FixedSnapshotEmitter(snapshot(), event_client)
    await emitter.emit(JOB_ID)
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetJobProgressClient(http, token_provider=provider).post(
            event_client.events[0]
        )

    assert result.delivered is True
    assert provider.invalidated == ["expired"]
    assert [request.headers["Authorization"] for request in requests] == [
        "Bearer expired",
        "Bearer fresh",
    ]


async def test_retry_reuses_event_id_and_failures_are_bounded() -> None:
    for status, expected_requests in [(503, 2), (404, 1)]:
        requests: list[httpx.Request] = []

        async def handler(
            request: httpx.Request,
            response_status: int = status,
            request_log: list[httpx.Request] = requests,
        ) -> httpx.Response:
            request_log.append(request)
            return httpx.Response(response_status, text="secret response", request=request)

        event_client = RecordingClient()
        emitter = FixedSnapshotEmitter(snapshot(), event_client)
        await emitter.emit(JOB_ID)
        async with httpx.AsyncClient(
            base_url="https://backend.example",
            transport=httpx.MockTransport(handler),
        ) as http:
            result = await DotNetJobProgressClient(http, token_provider=TokenProvider()).post(
                event_client.events[0]
            )

        assert result.delivered is False
        assert len(requests) == expected_requests
        assert len({json.loads(request.read())["eventId"] for request in requests}) == 1
        assert result.failure_category == (
            "retryable_http_status" if status == 503 else "ownership_not_found"
        )


async def test_transport_failure_is_non_throwing() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("secret timeout detail", request=request)

    event_client = RecordingClient()
    emitter = FixedSnapshotEmitter(snapshot(), event_client)
    await emitter.emit(JOB_ID)
    async with httpx.AsyncClient(
        base_url="https://backend.example",
        transport=httpx.MockTransport(handler),
    ) as http:
        result = await DotNetJobProgressClient(http, token_provider=TokenProvider()).post(
            event_client.events[0]
        )

    assert result.delivered is False
    assert result.failure_category == "transport_error"


async def test_authoritative_snapshot_suppression_and_deterministic_event_ids() -> None:
    client = RecordingClient(
        [ProgressPostResult(True, status_code=202), ProgressPostResult(True, status_code=202)]
    )
    emitter = FixedSnapshotEmitter(snapshot(), client)

    assert await emitter.emit(JOB_ID) is True
    first_id = client.events[0].event_id
    assert await emitter.emit(JOB_ID) is False
    emitter.current = snapshot(verified_leads=8)
    assert await emitter.emit(JOB_ID) is True

    assert emitter.snapshot_reads == 3
    assert len(client.events) == 2
    assert client.events[1].event_id != first_id
    restarted_client = RecordingClient()
    restarted = FixedSnapshotEmitter(snapshot(), restarted_client)
    await restarted.emit(JOB_ID)
    assert restarted_client.events[0].event_id == first_id


async def test_failed_advisory_post_does_not_suppress_later_retry() -> None:
    client = RecordingClient(
        [ProgressPostResult(False, status_code=404), ProgressPostResult(True, status_code=202)]
    )
    emitter = FixedSnapshotEmitter(snapshot(), client)

    assert await emitter.emit(JOB_ID) is False
    assert await emitter.emit(JOB_ID) is True
    assert len(client.events) == 2
    assert client.events[0].event_id == client.events[1].event_id


async def test_progress_diagnostics_never_include_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    client = RecordingClient(
        [ProgressPostResult(False, status_code=404, failure_category="ownership_not_found")]
    )
    emitter = FixedSnapshotEmitter(snapshot(), client)

    await emitter.emit(JOB_ID)

    assert "password-value" not in caplog.text
    assert "jwt-value" not in caplog.text
    assert "Authorization" not in caplog.text


def test_progress_module_has_no_pipeline_or_llm_calls() -> None:
    source = Path("src/ecusa_lead_engine/delivery/progress.py").read_text()
    assert "Ollama" not in source
    assert "Serper" not in source
    assert "JobCoordinator" not in source
    assert "JobReadService" in source
