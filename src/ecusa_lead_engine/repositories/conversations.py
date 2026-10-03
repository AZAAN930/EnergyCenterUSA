"""Optimistic persistence for bounded conversational intake state."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from ecusa_lead_engine.db.models import SYSTEM_USER_ID, Conversation
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    ConversationMissingField,
    ConversationResponse,
    ConversationStatus,
    PendingConversationRequest,
    ProcessedConversationMessage,
)
from ecusa_lead_engine.repositories.errors import RecordNotFoundError


class ConversationRepository:
    def __init__(self, session: AsyncSession, company_id: UUID | None = None) -> None:
        self._session = session
        self._company_id = company_id

    async def create(
        self,
        *,
        conversation_id: UUID,
        owner_user_id: UUID = SYSTEM_USER_ID,
        expires_at: datetime,
    ) -> Conversation:
        conversation = Conversation(
            id=conversation_id,
            company_id=self._company_id or UUID(int=0),
            owner_user_id=owner_user_id,
            status=ConversationStatus.COLLECTING.value,
            pending_request=PendingConversationRequest(),
            missing_fields=[
                ConversationMissingField.TARGET_LEADS,
                ConversationMissingField.LOCATION,
            ],
            messages=[],
            processed_messages=[],
            expires_at=expires_at,
        )
        self._session.add(conversation)
        await self._session.flush()
        return conversation

    async def get(self, conversation_id: UUID) -> Conversation | None:
        statement = (
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .execution_options(populate_existing=True)
        )
        if self._company_id is not None:
            statement = statement.where(Conversation.company_id == self._company_id)
        return (await self._session.scalars(statement)).one_or_none()

    async def require(self, conversation_id: UUID) -> Conversation:
        conversation = await self.get(conversation_id)
        if conversation is None:
            raise RecordNotFoundError(f"conversation {conversation_id} was not found")
        return conversation

    async def list_recent(self, owner_user_id: UUID, limit: int) -> list[Conversation]:
        statement = (
            select(Conversation)
            .where(Conversation.owner_user_id == owner_user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
        if self._company_id is not None:
            statement = statement.where(Conversation.company_id == self._company_id)
        return list((await self._session.scalars(statement)).all())

    @staticmethod
    def replay(conversation: Conversation, client_message_id: str) -> ConversationResponse | None:
        for item in reversed(conversation.processed_messages):
            if item.client_message_id == client_message_id:
                return item.response
        return None

    async def update_if_version(
        self,
        conversation_id: UUID,
        *,
        expected_version: int,
        status: ConversationStatus,
        pending_request: PendingConversationRequest,
        missing_fields: list[ConversationMissingField],
        messages: list[ConversationMessage],
        processed_messages: list[ProcessedConversationMessage],
        last_client_message_id: str,
    ) -> bool:
        result = await self._session.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                *(
                    [Conversation.company_id == self._company_id]
                    if self._company_id is not None
                    else []
                ),
                Conversation.version == expected_version,
            )
            .values(
                status=status.value,
                pending_request=pending_request,
                missing_fields=missing_fields,
                messages=messages,
                processed_messages=processed_messages,
                last_client_message_id=last_client_message_id,
                job_id=None,
                version=Conversation.version + 1,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
        return result.rowcount == 1

    async def finish_job_created(
        self,
        conversation_id: UUID,
        *,
        job_id: UUID,
        messages: list[ConversationMessage],
        processed_messages: list[ProcessedConversationMessage],
    ) -> None:
        await self._session.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                *(
                    [Conversation.company_id == self._company_id]
                    if self._company_id is not None
                    else []
                ),
            )
            .values(
                status=ConversationStatus.JOB_CREATED.value,
                job_id=job_id,
                messages=messages,
                processed_messages=processed_messages,
                updated_at=text("SYSUTCDATETIME()"),
            )
        )
