"""Production conversational intake endpoint for the .NET gateway."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ecusa_lead_engine.api.dependencies import (
    get_conversation_read_service,
    get_conversation_service,
)
from ecusa_lead_engine.models.conversations import (
    ConversationMessageRequest,
    ConversationRecoveryResponse,
    ConversationResponse,
    ConversationSummary,
)
from ecusa_lead_engine.repositories.errors import (
    DailyProspectLimitExceededError,
    RecordNotFoundError,
)
from ecusa_lead_engine.services.conversations import (
    ConversationConflictError,
    ConversationProcessingError,
    ConversationReadService,
    ConversationService,
)

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationSummary])
async def list_conversations(
    owner_user_id: UUID,
    service: Annotated[ConversationReadService, Depends(get_conversation_read_service)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[ConversationSummary]:
    return await service.list_recent(owner_user_id, limit)


@router.get("/{conversation_id}", response_model=ConversationRecoveryResponse)
async def get_conversation(
    conversation_id: UUID,
    service: Annotated[ConversationReadService, Depends(get_conversation_read_service)],
) -> ConversationRecoveryResponse:
    try:
        return await service.get_conversation(conversation_id)
    except RecordNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="conversation was not found",
        ) from exc


@router.post("/messages", response_model=ConversationResponse)
async def post_conversation_message(
    message: ConversationMessageRequest,
    service: Annotated[ConversationService, Depends(get_conversation_service)],
) -> ConversationResponse:
    if message.company_id is None or message.user_id is None:
        raise HTTPException(status_code=422, detail="company_id and user_id are required")
    try:
        return await service.handle(message)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConversationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except DailyProspectLimitExceededError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ConversationProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
