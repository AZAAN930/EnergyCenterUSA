"""Conversation API response contract tests without SQL Server or Ollama."""

from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from ecusa_lead_engine.api.dependencies import get_conversation_service
from ecusa_lead_engine.models.conversations import (
    ConversationResponse,
    ConversationStatus,
    RequestSummary,
)

CONVERSATION_ID = UUID("00000000-0000-0000-0000-000000000111")
COMPANY_ID = UUID("00000000-0000-0000-0000-000000000112")
USER_ID = UUID("00000000-0000-0000-0000-000000000113")


class Service:
    async def handle(self, request) -> ConversationResponse:
        return ConversationResponse(
            conversation_id=CONVERSATION_ID,
            state=ConversationStatus.COLLECTING,
            assistant_message="How many leads should I find?",
            missing_fields=["target_leads"],
            structured_request=RequestSummary(
                zip_codes=["43001"],
                business_types=["restaurants"],
            ),
        )


async def test_message_endpoint_exposes_frontend_contract(
    app: FastAPI,
    client: AsyncClient,
) -> None:
    app.dependency_overrides[get_conversation_service] = Service
    response = await client.post(
        "/api/v1/conversations/messages",
        json={
            "client_message_id": "message-1",
            "message": "Restaurants in 43001",
            "company_id": str(COMPANY_ID),
            "user_id": str(USER_ID),
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "conversation_id": str(CONVERSATION_ID),
        "state": "collecting",
        "assistant_message": "How many leads should I find?",
        "missing_fields": ["target_leads"],
        "structured_request": {
            "target_leads": None,
            "zip_codes": ["43001"],
            "location": None,
            "business_types": ["restaurants"],
            "exclusions": [],
        },
        "job_id": None,
    }


async def test_message_endpoint_validates_required_fields(
    app: FastAPI,
    client: AsyncClient,
) -> None:
    app.dependency_overrides[get_conversation_service] = Service
    response = await client.post(
        "/api/v1/conversations/messages",
        json={"message": "Restaurants in 43001"},
    )
    assert response.status_code == 422
