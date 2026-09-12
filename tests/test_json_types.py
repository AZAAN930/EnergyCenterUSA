"""Tests for validated JSON text persistence without database access."""

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import mssql

from ecusa_lead_engine.db.types import PydanticJSONText
from ecusa_lead_engine.models.persistence import EmailCandidateRecord, ZipProgress, ZipState
from ecusa_lead_engine.models.requests import RequestListItem
from ecusa_lead_engine.models.schedules import Weekday


def test_zip_state_round_trips_through_nvarchar_json() -> None:
    field_type = PydanticJSONText(ZipState)
    dialect = mssql.dialect()
    state = ZipState({"01234": ZipProgress(zip_code="01234", discovered_count=3)})

    stored = field_type.process_bind_param(state, dialect)
    restored = field_type.process_result_value(stored, dialect)

    assert isinstance(stored, str)
    assert restored == state


def test_discovery_zip_state_round_trips_for_restart_continuation() -> None:
    field_type = PydanticJSONText(ZipState)
    state = ZipState(
        {
            "01234": ZipProgress(
                zip_code="01234",
                status="running",
                discovery_query_index=1,
                discovery_next_page=4,
                discovery_stale_pages=2,
                discovery_location_bias="@42.1,-73.2,14z",
                discovery_last_page_signature="signature",
                discovery_last_error="TransientDiscoveryProviderError",
                serper_pages_requested=3,
            )
        }
    )

    stored = field_type.process_bind_param(state, mssql.dialect())
    restored = field_type.process_result_value(stored, mssql.dialect())

    assert restored == state


def test_invalid_json_from_database_is_rejected() -> None:
    field_type = PydanticJSONText(ZipState)

    with pytest.raises(ValidationError):
        field_type.process_result_value('{"01234": {"zip_code": "wrong"}}', mssql.dialect())


@pytest.mark.parametrize("values", [[], ["restaurant", "coffee shop"]])
def test_request_lists_round_trip_through_nvarchar_json(values: list[str]) -> None:
    field_type = PydanticJSONText(list[RequestListItem])
    dialect = mssql.dialect()

    stored = field_type.process_bind_param(values, dialect)
    restored = field_type.process_result_value(stored, dialect)

    assert stored is not None
    assert restored == values


def test_schedule_weekdays_round_trip_through_nvarchar_json() -> None:
    field_type = PydanticJSONText(list[Weekday])
    dialect = mssql.dialect()

    stored = field_type.process_bind_param([Weekday.MONDAY, Weekday.FRIDAY], dialect)
    restored = field_type.process_result_value(stored, dialect)

    assert stored == "[0,4]"
    assert restored == [Weekday.MONDAY, Weekday.FRIDAY]


def test_discovered_email_evidence_round_trips_without_verification_state() -> None:
    field_type = PydanticJSONText(list[EmailCandidateRecord])
    values = [
        EmailCandidateRecord(
            email="info@acmebusiness.com",
            normalized_email="info@acmebusiness.com",
            source_url="https://acmebusiness.com/contact",
            source_type="mailto",
            same_domain=True,
            score=150,
            first_seen_order=0,
            occurrences=2,
        )
    ]
    stored = field_type.process_bind_param(values, mssql.dialect())
    restored = field_type.process_result_value(stored, mssql.dialect())
    assert restored == values
    assert "classification" not in stored
