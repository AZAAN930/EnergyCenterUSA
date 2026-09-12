"""Tests for deterministic, duplicate-free discovery queries."""

from ecusa_lead_engine.models.requests import ScrapeRequest
from ecusa_lead_engine.services.query_planning import QueryPlanner


def test_one_business_type_query() -> None:
    request = ScrapeRequest(
        target_leads=5,
        zip_codes=["43001"],
        business_types=["Restaurant"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "43001")] == [
        "restaurants in 43001",
        "local restaurants in 43001",
        "places to eat in 43001",
    ]


def test_multiple_business_types_are_deterministic_and_deduplicated() -> None:
    request = ScrapeRequest(
        target_leads=5,
        zip_codes=["43001"],
        business_types=["Restaurant", "restaurant", "Plumber"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "43001")] == [
        "restaurants in 43001",
        "local restaurants in 43001",
        "places to eat in 43001",
        "plumbers in 43001",
        "plumbing contractors in 43001",
        "plumbing services in 43001",
    ]


def test_empty_business_types_use_neutral_broad_discovery() -> None:
    request = ScrapeRequest(target_leads=5, zip_codes=["01234"])

    assert QueryPlanner().plan(request, "01234")[0].text == "businesses in 01234"


def test_all_types_uses_legacy_broad_query() -> None:
    request = ScrapeRequest(
        target_leads=5,
        zip_codes=["43001"],
        business_types=["all types"],
    )
    assert QueryPlanner().plan(request, "43001")[0].text == "businesses in 43001"


def test_clear_typo_uses_controlled_known_type_variants() -> None:
    request = ScrapeRequest(
        target_leads=5,
        zip_codes=["10001"],
        business_types=["electricina"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "10001")] == [
        "electricians in 10001",
        "electrical contractors in 10001",
        "electrical services in 10001",
    ]


def test_unknown_type_preserves_normalized_user_wording() -> None:
    request = ScrapeRequest(
        target_leads=5,
        zip_codes=["10001"],
        business_types=["Commercial Aquarium Cleaners"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "10001")] == [
        "commercial aquarium cleaner in 10001"
    ]


def test_unknown_type_adds_ai_suggestions_without_changing_exact_zip() -> None:
    request = ScrapeRequest(
        target_leads=20,
        zip_codes=["10001"],
        business_types=["commercial cleaning companies"],
        search_query_terms=["commercial cleaners", "janitorial services"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "10001")] == [
        "commercial cleaning in 10001",
        "commercial cleaners in 10001",
        "janitorial services in 10001",
    ]


def test_unknown_company_type_has_deterministic_fallback_when_ai_returns_none() -> None:
    request = ScrapeRequest(
        target_leads=20,
        zip_codes=["10001"],
        business_types=["commercial cleaning companies"],
    )

    assert [item.text for item in QueryPlanner().plan(request, "10001")] == [
        "commercial cleaning services in 10001",
        "commercial cleaning companies in 10001",
        "commercial cleaning in 10001",
    ]
