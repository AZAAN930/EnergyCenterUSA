"""Strict conversation request and intent-patch contract tests."""

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.models.conversations import (
    ConversationMessageRequest,
    ConversationStatus,
    IntentAction,
    IntentField,
    IntentPatch,
    PendingConversationRequest,
    validate_conversation_transition,
)
from ecusa_lead_engine.models.requests import ScrapeRequest


def test_patch_distinguishes_provided_fields_from_omissions() -> None:
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.TARGET_LEADS],
        target_leads=50,
    )
    assert patch.target_leads == 50
    assert patch.business_types is None
    assert patch.exclusions is None


@pytest.mark.parametrize(
    "generic_business_type",
    ["commercial businesses", "businesses", "companies"],
)
def test_patch_removes_generic_business_type_umbrellas(
    generic_business_type: str,
) -> None:
    patch = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.BUSINESS_TYPES],
        business_types=[generic_business_type],
    )

    assert patch.business_types == []


def test_patch_preserves_specific_business_types_and_removes_mixed_umbrellas() -> None:
    specific = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.BUSINESS_TYPES],
        business_types=["restaurant"],
    )
    mixed = IntentPatch(
        action=IntentAction.UPDATE_REQUEST,
        provided_fields=[IntentField.BUSINESS_TYPES],
        business_types=["  BuSiNeSsEs  ", "  restaurant  "],
    )

    assert specific.business_types == ["restaurant"]
    assert mixed.business_types == ["restaurant"]


def test_pending_request_and_canonical_scrape_request_keep_general_discovery_empty() -> None:
    pending = PendingConversationRequest(
        target_leads=5,
        user_zip_codes=["43001"],
        business_types=["  Commercial   Businesses  "],
    )
    request = ScrapeRequest(
        target_leads=pending.target_leads,
        zip_codes=pending.usable_zip_codes,
        business_types=pending.business_types,
        exclusions=pending.exclusions,
    )

    assert pending.business_types == []
    assert request.business_types == []


def test_patch_rejects_values_not_declared_provided() -> None:
    with pytest.raises(ValidationError, match="was not declared provided"):
        IntentPatch(action=IntentAction.UPDATE_REQUEST, target_leads=50)


def test_non_update_action_cannot_mutate_request_fields() -> None:
    with pytest.raises(ValidationError, match="only update_request"):
        IntentPatch(
            action=IntentAction.CONFIRM,
            provided_fields=[IntentField.TARGET_LEADS],
            target_leads=50,
        )


def test_terminal_conversation_cannot_return_to_collection() -> None:
    with pytest.raises(ValueError, match="invalid conversation transition"):
        validate_conversation_transition(
            ConversationStatus.JOB_CREATED,
            ConversationStatus.COLLECTING,
        )


def test_pending_business_type_and_exclusions_are_optional() -> None:
    pending = PendingConversationRequest(target_leads=10, user_zip_codes=["43001"])
    assert pending.missing_fields == []
    assert pending.business_types == []
    assert pending.exclusions == []


def test_message_contract_requires_client_identifier_and_bounded_context() -> None:
    request = ConversationMessageRequest(
        client_message_id="message-1",
        message="around here",
        trusted_location_hint="Columbus, Ohio",
    )
    assert request.conversation_id is None
    assert request.trusted_location_hint == "Columbus, Ohio"
