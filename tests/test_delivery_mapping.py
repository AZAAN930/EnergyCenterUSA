"""Exact ECUSA prospect DTO mapping tests."""

from types import SimpleNamespace
from uuid import UUID

import pytest

from ecusa_lead_engine.delivery.mapping import ProspectMappingError, ProspectPayloadMapper


def candidate(**overrides: object) -> SimpleNamespace:
    values = {
        "normalized_business_name": "acme heating",
        "category": "HVAC Contractor",
        "phone": "(614) 555-0100",
        "normalized_phone": "+16145550100",
        "final_verified_email": "Sales@example.com",
        "address": "1 Main St, Columbus, OH 43001",
        "normalized_address": "1 main st columbus oh 43001",
        "zip_code": "43001",
        "website": "https://example.com",
        "domain": "example.com",
        "provider_place_id": "provider-secret",
        "id": "internal-id",
        "job_id": UUID("00000000-0000-0000-0000-000000000789"),
        "latitude": 40.1573,
        "longitude": -82.8912,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_candidate_maps_to_exact_backend_dto() -> None:
    payload = ProspectPayloadMapper().build(candidate())
    assert payload == {
        "name": "acme heating",
        "type": "HVAC Contractor",
        "phone": "(614) 555-0100",
        "email": "Sales@example.com",
        "address": "1 Main St, Columbus, OH 43001",
        "website": "https://example.com",
        "zipcode": "43001",
        "latitude": 40.1573,
        "longitude": -82.8912,
        "status": "Queued",
        "sourceJobId": "00000000-0000-0000-0000-000000000789",
    }
    assert not {"domain", "provider_place_id", "id"} & payload.keys()


def test_delivery_uses_actual_address_zip_instead_of_requested_zip_provenance() -> None:
    payload = ProspectPayloadMapper().build(
        candidate(address="1 Main St, Columbus, OH 43215, United States", zip_code="43001")
    )

    assert payload["zipcode"] == "43215"


def test_delivery_includes_candidate_website() -> None:
    payload = ProspectPayloadMapper().build(candidate(website="https://example.com/contact"))

    assert payload["website"] == "https://example.com/contact"


def test_requested_niche_replaces_broad_provider_category() -> None:
    payload = ProspectPayloadMapper().build(
        candidate(category="Service"), business_types=["energy brokers"]
    )
    assert payload["type"] == "Energy Broker"


def test_requested_niche_preserves_known_acronym() -> None:
    payload = ProspectPayloadMapper().build(
        candidate(category="Point of interest"), business_types=["HVAC companies"]
    )
    assert payload["type"] == "HVAC"


@pytest.mark.parametrize("category", [None, "", "   "])
def test_missing_type_blocks_mapping(category: str | None) -> None:
    with pytest.raises(ProspectMappingError, match="missing_type"):
        ProspectPayloadMapper().build(candidate(category=category))


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("normalized_business_name", "n" * 201, "field_too_long:name"),
        ("category", "t" * 101, "field_too_long:type"),
        ("phone", "1" * 31, "field_too_long:phone"),
        ("final_verified_email", f"x@{'e' * 319}", "field_too_long:email"),
        ("website", f"https://example.com/{'x' * 2030}", "field_too_long:website"),
        ("zip_code", "1" * 11, "field_too_long:zipcode"),
    ],
)
def test_backend_length_violation_blocks_mapping(field: str, value: str, expected: str) -> None:
    overrides = {field: value}
    if field == "zip_code":
        overrides["address"] = "address without a postal code"
    with pytest.raises(ProspectMappingError, match=expected):
        ProspectPayloadMapper().build(candidate(**overrides))


def test_mapper_uses_only_persisted_candidate_data() -> None:
    mapper = ProspectPayloadMapper()
    assert not hasattr(mapper, "client")
    assert not hasattr(mapper, "crawler")
    assert not hasattr(mapper, "verifier")
