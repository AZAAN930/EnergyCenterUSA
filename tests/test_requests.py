"""Tests for canonical request validation."""

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.models.requests import ScrapeRequest


def test_scrape_request_preserves_leading_zero_zip() -> None:
    request = ScrapeRequest(
        zip_codes=["01234"],
        target_leads=10,
        business_types=["restaurant", "coffee shop"],
        exclusions=["large chains"],
    )

    assert request.zip_codes == ["01234"]
    assert request.business_types == ["restaurant", "coffee shop"]
    assert request.exclusions == ["large chains"]


def test_scrape_request_supports_empty_business_types_and_exclusions() -> None:
    request = ScrapeRequest(zip_codes=["01234"], target_leads=10)

    assert request.business_types == []
    assert request.exclusions == []


@pytest.mark.parametrize("field_name", ["business_types", "exclusions"])
def test_scrape_request_rejects_blank_request_list_items(field_name: str) -> None:
    with pytest.raises(ValidationError):
        ScrapeRequest(zip_codes=["01234"], target_leads=10, **{field_name: ["  "]})


@pytest.mark.parametrize("zip_code", ["1234", "123456", "12A45", 12345])
def test_scrape_request_rejects_invalid_zip(zip_code: object) -> None:
    with pytest.raises(ValidationError):
        ScrapeRequest(zip_codes=[zip_code], target_leads=10)  # type: ignore[list-item]


def test_scrape_request_deduplicates_zips_in_input_order() -> None:
    request = ScrapeRequest(
        zip_codes=[" 01234 ", "56789", "01234"],
        target_leads=10,
    )

    assert request.zip_codes == ["01234", "56789"]


def test_scrape_request_requires_positive_target() -> None:
    with pytest.raises(ValidationError):
        ScrapeRequest(zip_codes=["01234"], target_leads=0)
