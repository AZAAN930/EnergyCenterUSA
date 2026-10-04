"""Conversation merge, clarification, bounds, and Phase 11A boundary tests."""

from pathlib import Path
from uuid import UUID

from ecusa_lead_engine.locations import LocationResolution, LocationResolutionStatus
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    ConversationMissingField,
    ConversationResponse,
    ConversationStatus,
    IntentAction,
    IntentField,
    IntentPatch,
    PendingConversationRequest,
    ProcessedConversationMessage,
    RequestSummary,
)
from ecusa_lead_engine.services.conversations import (
    ConversationService,
    _unambiguous_confirmation,
)

CONVERSATION_ID = UUID("00000000-0000-0000-0000-000000000111")


def test_only_unambiguous_confirmation_phrases_skip_the_intent_provider() -> None:
    assert _unambiguous_confirmation("Yes, start the search.")
    assert _unambiguous_confirmation("Go ahead!")
    assert not _unambiguous_confirmation("Yes, but change it to 20")


class Resolver:
    def __init__(self, result: LocationResolution | None = None) -> None:
        self.result = result or LocationResolution(
            status=LocationResolutionStatus.RESOLVED,
            zip_codes=["43085", "43201"],
            display_name="Columbus, OH",
        )

    async def resolve(self, location: str, *, limit: int) -> LocationResolution:
        assert location
        return self.result.model_copy(update={"zip_codes": self.result.zip_codes[:limit]})


def service(resolver: Resolver | None = None) -> ConversationService:
    return ConversationService(
        object(),
        object(),
        resolver or Resolver(),
        retention_days=30,
        history_limit=4,
        replay_limit=2,
        resolved_zip_limit=2,
        message_max_length=100,
        llm_context_max_chars=100,
    )


async def test_target_patch_preserves_existing_business_and_location() -> None:
    pending = PendingConversationRequest(
        target_leads=20,
        location="Columbus Ohio",
        resolved_zip_codes=["43085", "43201"],
        resolved_location="Columbus, OH",
        business_types=["restaurants"],
    )
    merged, _ = await service()._apply_patch(
        pending,
        IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.TARGET_LEADS],
            target_leads=50,
        ),
        "Actually make it 50",
        None,
    )
    assert merged.target_leads == 50
    assert merged.business_types == ["restaurants"]
    assert merged.resolved_zip_codes == ["43085", "43201"]


async def test_business_patch_persists_only_bounded_location_free_query_terms() -> None:
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.BUSINESS_TYPES],
        business_types=["commercial cleaning companies"],
        search_query_terms=["Commercial cleaners", "Janitorial services"],
    )

    merged, _ = await service()._apply_patch(
        PendingConversationRequest(target_leads=20, user_zip_codes=["10001"]),
        patch,
        "commercial cleaning companies",
        None,
    )

    assert merged.search_query_terms == ["commercial cleaners", "janitorial services"]


async def test_user_supplied_multiple_zips_are_preserved_and_llm_zips_are_not_trusted() -> None:
    pending = PendingConversationRequest(target_leads=40)
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.ZIP_CODES],
        zip_codes=["99999"],
    )
    merged, _ = await service()._apply_patch(
        pending,
        patch,
        "Use 43001 and 43002",
        None,
    )
    assert merged.user_zip_codes == ["43001", "43002"]
    ignored, _ = await service()._apply_patch(pending, patch, "use those areas", None)
    assert ignored.user_zip_codes == []


async def test_city_state_resolution_and_around_here_hint() -> None:
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.LOCATION],
        location="around here",
    )
    merged, problem = await service()._apply_patch(
        PendingConversationRequest(target_leads=10),
        patch,
        "around here",
        "Columbus Ohio",
    )
    assert problem is LocationResolutionStatus.RESOLVED
    assert merged.resolved_location == "Columbus, OH"
    assert merged.resolved_zip_codes == ["43085", "43201"]


async def test_around_here_without_trusted_hint_remains_missing() -> None:
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.LOCATION],
        location="around here",
    )

    merged, problem = await service()._apply_patch(
        PendingConversationRequest(target_leads=10),
        patch,
        "around here",
        None,
    )

    assert problem is None
    assert merged.resolved_zip_codes == []
    assert merged.missing_fields == [ConversationMissingField.LOCATION]


async def test_ambiguous_and_unknown_locations_remain_missing() -> None:
    for status in (LocationResolutionStatus.AMBIGUOUS, LocationResolutionStatus.UNKNOWN):
        resolver = Resolver(LocationResolution(status=status))
        patch = IntentPatch(
            action=IntentAction.UPDATE_REQUEST,
            provided_fields=[IntentField.LOCATION],
            location="Columbus",
        )
        merged, problem = await service(resolver)._apply_patch(
            PendingConversationRequest(target_leads=10), patch, "Columbus", None
        )
        assert problem is status
        assert merged.resolved_zip_codes == []
        assert [item.value for item in merged.missing_fields] == ["location"]


def test_history_and_replay_records_are_bounded() -> None:
    instance = service()
    messages = [ConversationMessage(role="user", content=f"message {index}") for index in range(6)]
    assert len(instance._bounded_history(messages)) == 4
    response = ConversationResponse(
        conversation_id=CONVERSATION_ID,
        state=ConversationStatus.COLLECTING,
        assistant_message="More information is needed.",
        structured_request=RequestSummary(),
    )
    replays = [
        ProcessedConversationMessage(client_message_id=str(index), response=response)
        for index in range(3)
    ]
    bounded = instance._bounded_replays(replays, "new", response)
    assert [item.client_message_id for item in bounded] == ["2", "new"]


def test_llm_history_is_bounded_by_count_and_characters() -> None:
    history = [
        ConversationMessage(role="user", content="older"),
        ConversationMessage(role="assistant", content="1234567890"),
        ConversationMessage(role="user", content="abcdefghij"),
    ]
    instance = service()
    instance._llm_context_max_chars = 12

    bounded = instance._bounded_llm_history(history)

    assert [message.content for message in bounded] == ["90", "abcdefghij"]


def test_phase_11a_service_does_not_execute_scraping_stages() -> None:
    source = Path("src/ecusa_lead_engine/services/conversations.py").read_text()
    assert "Serper" not in source
    assert "Crawler" not in source
    assert "Smtp" not in source
    assert "CandidateDeliveryService" not in source
    assert "JobCreationService" in source
    assert "structlog" not in source
