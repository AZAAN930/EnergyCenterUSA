"""Tests for requested-ZIP provenance and discovery-time normalization."""

from uuid import UUID

import pytest

from ecusa_lead_engine.models.discovery import ProviderBusiness
from ecusa_lead_engine.services.business_normalization import (
    extract_us_zip,
    normalize_phone,
    normalize_website,
    to_candidate,
)

JOB_ID = UUID("00000000-0000-0000-0000-000000000001")


def business(address: str = "1 Main St, Albany, NY 01234") -> ProviderBusiness:
    return ProviderBusiness(
        provider_place_id="place-1",
        business_name="  Acme & Sons, LLC ",
        address=address,
        website="HTTPS://WWW.Example.COM/contact#team",
        phone="(518) 555-0100",
        category="Plumber",
        latitude=42.6526,
        longitude=-73.7562,
    )


def test_zip_parser_preserves_leading_zero_and_supports_zip_plus_four() -> None:
    assert extract_us_zip("Albany, NY 01234-5678") == "01234"
    assert extract_us_zip("12345 Main Street, Albany, NY") is None


@pytest.mark.parametrize("address", ["1 Main St, Albany, NY 01235", "1 Main St, Albany, NY"])
def test_different_or_missing_provider_zip_keeps_requested_zip_provenance(address: str) -> None:
    result = to_candidate(
        job_id=JOB_ID,
        provider="serper_maps",
        requested_zip="01234",
        business=business(address),
    )

    assert result is not None
    assert result.zip_code == "01234"
    assert result.address == address


def test_candidate_mapping_normalizes_supported_existing_columns() -> None:
    result = to_candidate(
        job_id=JOB_ID,
        provider="serper_maps",
        requested_zip="01234",
        business=business(),
    )

    assert result is not None
    assert result.zip_code == "01234"
    assert result.normalized_business_name == "acme sons llc"
    assert result.normalized_address == "1 main st albany ny 01234"
    assert result.normalized_phone == "5185550100"
    assert result.website == "https://www.example.com/contact"
    assert result.domain == "example.com"
    assert result.latitude == 42.6526
    assert result.longitude == -73.7562


def test_phone_and_domain_normalization_handle_missing_values() -> None:
    assert normalize_phone(None) is None
    assert normalize_website(None) == (None, None)


def test_website_is_not_required_during_discovery() -> None:
    without_website = business().model_copy(update={"website": None})

    result = to_candidate(
        job_id=JOB_ID,
        provider="serper_maps",
        requested_zip="01234",
        business=without_website,
    )

    assert result is not None
    assert result.website is None
    assert result.domain is None
