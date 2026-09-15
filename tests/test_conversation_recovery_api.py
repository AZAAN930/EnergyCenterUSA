"""Read-only conversation recovery contract tests without SQL Server or Ollama."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.api.dependencies import get_conversation_read_service
from ecusa_lead_engine.db.models import Conversation
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    ConversationMissingField,
    ConversationRecoveryResponse,
    ConversationStatus,
    PendingConversationRequest,
)
from ecusa_lead_engine.repositories.errors import RecordNotFoundError
from ecusa_lead_engine.services.conversations import ConversationReadService

CONVERSATION_ID = UUID("00000000-0000-0000-0000-000000000711")
JOB_ID = UUID("00000000-0000-0000-0000-000000000712")
NOW = datetime(2026, 9, 7, 12, 0)


def conversation(
    *,
    expires_at: datetime | None = None,
    status: ConversationStatus = ConversationStatus.COLLECTING,
    job_id: UUID | None = None,
) -> Conversation:
    messages = [ConversationMessage(role="user", content=f"message {index}") for index in range(5)]
    return Conversation(
        id=CONVERSATION_ID,
        status=status.value,
        pending_request=PendingConversationRequest(
            target_leads=5,
            location="Columbus Ohio",
            resolved_zip_codes=["43001"],
            resolved_location="Columbus, OH",
            business_types=["restaurants"],
            exclusions=["chains"],
        ),
        missing_fields=[],
        messages=messages,
        processed_messages=[],
        job_id=job_id,
        version=4,
        expires_at=expires_at or NOW + timedelta(days=1),
        created_at=NOW - timedelta(days=1),
        updated_at=NOW - timedelta(hours=1),
    )


class Repository:
    def __init__(self, record: Conversation | None) -> None:
        self.record = record
        self.require_calls: list[UUID] = []
        self.list_calls: list[tuple[UUID, int]] = []

    async def require(self, conversation_id: UUID) -> Conversation:
        self.require_calls.append(conversation_id)
        if self.record is None:
            raise RecordNotFoundError("conversation was not found")
        return self.record

    async def list_recent(self, owner_user_id: UUID, limit: int) -> list[Conversation]:
        self.list_calls.append((owner_user_id, limit))
        return [self.record][:limit] if self.record is not None else []


async def test_recovery_returns_bounded_persisted_state_without_mutation() -> None:
    record = conversation()
    original_version = record.version
    original_updated_at = record.updated_at
    repository = Repository(record)

    response = await ConversationReadService(
        repository,
        history_limit=3,
        now=lambda: NOW.replace(tzinfo=UTC),
    ).get_conversation(CONVERSATION_ID)

    assert repository.require_calls == [CONVERSATION_ID]
    assert [message.content for message in response.messages] == [
        "message 2",
        "message 3",
        "message 4",
    ]
    assert response.state is ConversationStatus.COLLECTING
    assert response.missing_fields == []
    assert response.structured_request.model_dump() == {
        "target_leads": 5,
        "zip_codes": ["43001"],
        "location": "Columbus, OH",
        "business_types": ["restaurants"],
        "exclusions": ["chains"],
    }
    assert response.job_id is None
    assert response.created_at == NOW - timedelta(days=1)
    assert response.updated_at == original_updated_at
    assert response.expires_at == NOW + timedelta(days=1)
    assert response.is_expired is False
    assert record.version == original_version
    assert record.updated_at == original_updated_at


async def test_recent_conversations_return_persisted_title_and_state() -> None:
    owner_user_id = UUID("00000000-0000-0000-0000-000000000713")
    record = conversation(status=ConversationStatus.JOB_CREATED, job_id=JOB_ID)
    repository = Repository(record)
    response = await ConversationReadService(
        repository, history_limit=12, now=lambda: NOW.replace(tzinfo=UTC)
    ).list_recent(owner_user_id, 10)

    assert repository.list_calls == [(owner_user_id, 10)]
    assert len(response) == 1
    assert response[0].conversation_id == CONVERSATION_ID
    assert response[0].title == "message 0"
    assert response[0].state is ConversationStatus.JOB_CREATED
    assert response[0].job_id == JOB_ID


async def test_expired_recovery_reports_expiration_without_transition() -> None:
    record = conversation(expires_at=NOW - timedelta(seconds=1))
    service = ConversationReadService(
        Repository(record),
        history_limit=12,
        now=lambda: NOW.replace(tzinfo=UTC),
    )

    response = await service.get_conversation(CONVERSATION_ID)

    assert response.is_expired is True
    assert response.state is ConversationStatus.COLLECTING
    assert record.status == ConversationStatus.COLLECTING.value
    assert record.version == 4


async def test_recovery_returns_persisted_job_id() -> None:
    record = conversation(status=ConversationStatus.JOB_CREATED, job_id=JOB_ID)

    response = await ConversationReadService(
        Repository(record), history_limit=12, now=lambda: NOW.replace(tzinfo=UTC)
    ).get_conversation(CONVERSATION_ID)

    assert response.state is ConversationStatus.JOB_CREATED
    assert response.job_id == JOB_ID


async def test_recovery_returns_persisted_missing_fields() -> None:
    record = conversation()
    record.pending_request = PendingConversationRequest(user_zip_codes=["43001"])
    record.missing_fields = [ConversationMissingField.TARGET_LEADS]

    response = await ConversationReadService(
        Repository(record), history_limit=12, now=lambda: NOW.replace(tzinfo=UTC)
    ).get_conversation(CONVERSATION_ID)

    assert response.missing_fields == [ConversationMissingField.TARGET_LEADS]
    assert response.structured_request.target_leads is None


class ApiService:
    def __init__(self, result: ConversationRecoveryResponse | None) -> None:
        self.result = result

    async def get_conversation(self, conversation_id: UUID) -> ConversationRecoveryResponse:
        if self.result is None:
            raise RecordNotFoundError(f"conversation {conversation_id} was not found")
        return self.result


async def test_conversation_recovery_route_and_safe_not_found(
    app: FastAPI,
    client: AsyncClient,
) -> None:
    result = await ConversationReadService(
        Repository(conversation(status=ConversationStatus.JOB_CREATED, job_id=JOB_ID)),
        history_limit=12,
        now=lambda: NOW.replace(tzinfo=UTC),
    ).get_conversation(CONVERSATION_ID)
    app.dependency_overrides[get_conversation_read_service] = lambda: ApiService(result)

    response = await client.get(f"/api/v1/conversations/{CONVERSATION_ID}")

    assert response.status_code == 200
    assert response.json()["conversation_id"] == str(CONVERSATION_ID)
    assert response.json()["job_id"] == str(JOB_ID)

    app.dependency_overrides[get_conversation_read_service] = lambda: ApiService(None)
    missing = await client.get("/api/v1/conversations/00000000-0000-0000-0000-000000000799")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "conversation was not found"}
