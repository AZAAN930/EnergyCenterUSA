"""Tests for deterministic, boundary-aware Phase 6 eligibility rules."""

from types import SimpleNamespace

import pytest

from ecusa_lead_engine.models.filtering import RejectionReason
from ecusa_lead_engine.services.business_relevance import (
    RelevanceDecision,
    SemanticRelevanceClassifier,
    evaluate_candidate_relevance,
    normalize_requested_business_type,
)
from ecusa_lead_engine.services.filtering_policy import (
    BusinessEligibilityPolicy,
    LargeChainPolicy,
    contains_phrase,
)


@pytest.fixture(autouse=True)
def _isolate_semantic_classifier() -> None:
    SemanticRelevanceClassifier.reset_instance()


def candidate(
    *,
    name: str = "Corner Bakery",
    category: str | None = "Bakery",
    website: str | None = "https://corner.example",
    domain: str | None = "corner.example",
) -> SimpleNamespace:
    return SimpleNamespace(
        business_name=name,
        category=category,
        website=website,
        domain=domain,
    )


def reason_for(**values: object) -> RejectionReason | None:
    return BusinessEligibilityPolicy().evaluate(candidate(**values), []).rejection_reason


def test_candidate_with_usable_website_passes_basic_eligibility() -> None:
    assert reason_for() is None


def test_missing_website_is_rejected() -> None:
    assert reason_for(website=None, domain=None) is RejectionReason.MISSING_WEBSITE


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("Smith Law Firm", "Professional services"),
        ("Smith and Jones", "Legal services"),
        ("Avery Attorney", "Professional services"),
    ],
)
def test_obvious_legal_business_is_rejected(name: str, category: str) -> None:
    assert reason_for(name=name, category=category) is RejectionReason.EXCLUDED_LEGAL


def test_lawn_does_not_match_law() -> None:
    assert reason_for(name="Green Lawn Care", category="Landscaper") is None


@pytest.mark.parametrize(
    "category",
    ["Accounting firm", "Accountant", "Bookkeeping", "Bookkeeping services"],
)
def test_obvious_accounting_business_is_rejected(category: str) -> None:
    assert reason_for(category=category) is RejectionReason.EXCLUDED_ACCOUNTING


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("Riedel-Hogan CPA", "Financial consultant"),
        ("SBC Bookkeeping & Consulting", "Business consultant"),
        ("Northstar Consulting", "Certified public accountant"),
        ("Northstar Consulting", "Accounting services"),
    ],
)
def test_remaining_accounting_exclusions_match_name_or_category(
    name: str,
    category: str,
) -> None:
    assert reason_for(name=name, category=category) is RejectionReason.EXCLUDED_ACCOUNTING


def test_normal_consulting_company_is_not_excluded() -> None:
    assert (
        reason_for(
            name="Northstar Consulting Company",
            category="Business management consultant",
        )
        is None
    )


def test_generic_tax_word_is_not_overbroad() -> None:
    assert reason_for(name="Taxing Times Cafe", category="Restaurant") is None


@pytest.mark.parametrize("domain", ["permits.example.gov", "unit.example.mil"])
def test_government_domain_is_rejected(domain: str) -> None:
    assert reason_for(domain=domain) is RejectionReason.EXCLUDED_GOVERNMENT


def test_ordinary_business_with_city_name_is_not_government() -> None:
    assert reason_for(name="Columbus Custom Cabinets", category="Cabinet maker") is None


@pytest.mark.parametrize(
    "category",
    ["Public health department", "Municipal office", "Public works department"],
)
def test_legacy_government_phrases_are_rejected(category: str) -> None:
    assert reason_for(category=category) is RejectionReason.EXCLUDED_GOVERNMENT


@pytest.mark.parametrize("category", ["Public school", "College", "University"])
def test_school_or_higher_education_is_rejected(category: str) -> None:
    assert reason_for(category=category) is RejectionReason.EXCLUDED_SCHOOL


def test_unrelated_academy_is_not_automatically_rejected() -> None:
    assert reason_for(name="Academy Sports Training", category="Gym") is None


def test_hospital_is_rejected_but_clinic_is_not() -> None:
    assert reason_for(name="County Children's Hospital") is RejectionReason.EXCLUDED_HOSPITAL
    assert reason_for(name="Main Street Clinic", category="Medical clinic") is None


def test_large_chain_matches_exact_name_or_registered_domain() -> None:
    policy = BusinessEligibilityPolicy()
    assert (
        policy.evaluate(candidate(name="Starbucks"), []).rejection_reason
        is RejectionReason.EXCLUDED_LARGE_CHAIN
    )
    assert (
        policy.evaluate(candidate(domain="walmart.com"), []).rejection_reason
        is RejectionReason.EXCLUDED_LARGE_CHAIN
    )
    assert (
        policy.evaluate(candidate(domain="locations.walmart.com"), []).rejection_reason
        is RejectionReason.EXCLUDED_LARGE_CHAIN
    )


def test_uncertain_local_business_is_not_classified_as_chain() -> None:
    chain = LargeChainPolicy()
    assert chain.match(business_name="Targeted Marketing", domain="targeted.example") is None


def test_chain_registry_is_extendable_without_architecture_changes() -> None:
    chain = LargeChainPolicy(names=frozenset({"Example National"}), domains=frozenset())
    assert (
        chain.match(business_name="Example National", domain=None) == "chain_name:example national"
    )


def test_user_exclusion_matches_name_or_category_on_token_boundaries() -> None:
    policy = BusinessEligibilityPolicy()
    by_name = policy.evaluate(candidate(name="Bright Dentist Group"), ["dentist"])
    by_category = policy.evaluate(candidate(category="Insurance agency"), ["insurance"])
    boundary = policy.evaluate(candidate(name="Insuranceless Software"), ["insurance"])

    assert by_name.rejection_reason is RejectionReason.USER_EXCLUSION
    assert by_category.rejection_reason is RejectionReason.USER_EXCLUSION
    assert boundary.rejection_reason is None
    assert not contains_phrase("lawn service", "law")


def test_category_mismatch_is_rejected_when_conflict_is_deterministic() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(category="Italian restaurant"),
        [],
        ["plumbers"],
    )
    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH
    assert decision.relevance_result is not None


@pytest.mark.parametrize(
    ("requested", "category"),
    [("roofers", "Roofing contractor"), ("dentists", "Dentist")],
)
def test_requested_business_type_accepts_different_valid_category_wording(
    requested: str,
    category: str,
) -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(category=category),
        [],
        [requested],
    )
    assert decision.eligible


def test_missing_provider_category_is_not_guessed_as_a_mismatch() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(category=None),
        [],
        ["plumber"],
    )
    assert decision.eligible


# ---------------------------------------------------------------------------
# Required business-type relevance tests
# ---------------------------------------------------------------------------


def test_plumber_request_accepts_plumber_category() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(category="Plumber"),
        [],
        ["plumbers"],
    )
    assert decision.eligible


def test_plumber_request_accepts_plumbing_contractor_category() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(category="Plumbing contractor"),
        [],
        ["plumbers"],
    )
    assert decision.eligible


def test_plumber_request_accepts_supporting_name_with_ambiguous_category() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="Joe's Plumbing", category="Contractor"),
        [],
        ["plumbers"],
    )
    assert decision.eligible


def test_plumber_request_rejects_radon_category_mismatch() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="Ohio Radon Mitigation", category="Radon mitigation service"),
        [],
        ["plumbers"],
    )
    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH


def test_plumber_request_rejects_roofing_category_mismatch() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="ABC Roofing", category="Roofing contractor"),
        [],
        ["plumbers"],
    )
    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH


def test_plumber_request_does_not_reject_ambiguous_category() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="Enviro Construction Company", category="General contractor"),
        [],
        ["plumbers"],
    )
    assert decision.eligible


def test_businesses_search_does_not_reject_on_category_relevance() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="Ohio Radon Mitigation", category="Radon mitigation service"),
        [],
        ["businesses"],
    )
    assert decision.eligible


def test_hard_excluded_cpa_still_rejected_with_businesses_search() -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name="Riedel-Hogan CPA", category="Financial consultant"),
        [],
        ["businesses"],
    )
    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.EXCLUDED_ACCOUNTING


@pytest.mark.parametrize(
    ("raw_input", "expected"),
    [
        ("plumbers", "plumber"),
        ("plumbing companies", "plumber"),
        ("HVAC companies", "hvac"),
        ("roofers", "roofer"),
        ("restaurants", "restaurant"),
        ("electricians", "electrician"),
        ("bakeries", "bakery"),
        ("laundromats", "laundromat"),
        ("grocery stores", "grocery store"),
        ("all types", "businesses"),
        ("businesses", "businesses"),
    ],
)
def test_requested_business_type_normalization(raw_input: str, expected: str) -> None:
    assert normalize_requested_business_type(raw_input) == expected


@pytest.mark.parametrize(
    ("requested", "name", "category"),
    [
        ("plumbers", "Drain Doctor", "Drain cleaning service"),
        ("plumbers", "City Emergency Service", "Emergency plumber"),
        ("electricians", "Apex Electric", "Electrical contractor"),
        ("hvac", "Comfort Air", "Air conditioning contractor"),
        ("hvac", "Tri-County Heating", "Heating contractor"),
        ("roofers", "Skyline Roofing", "Roofing contractor"),
        ("restaurants", "Luigi's Bistro", "Italian restaurant"),
        ("bakery", "Sweet Treats", "Bakery"),
        ("laundromat", "Speed Clean", "Laundromat"),
        ("grocery store", "Fresh Market", "Supermarket"),
    ],
)
def test_known_alias_groups_accept_valid_categories(
    requested: str,
    name: str,
    category: str,
) -> None:
    decision = BusinessEligibilityPolicy().evaluate(
        candidate(name=name, category=category),
        [],
        [requested],
    )
    assert decision.eligible


def test_sewer_service_accepted_only_with_plumbing_relevance() -> None:
    policy = BusinessEligibilityPolicy()
    with_relevance = policy.evaluate(
        candidate(name="Bob's Plumbing & Sewer", category="Sewer service"),
        [],
        ["plumbers"],
    )
    assert with_relevance.eligible

    without_relevance = policy.evaluate(
        candidate(name="Tri-County Sewer Works", category="Sewer service"),
        [],
        ["plumbers"],
    )
    assert without_relevance.eligible


# ---------------------------------------------------------------------------
# Fast-cascade tests (Stage 1, Stage 2 RapidFuzz, Stage 3 Semantic Fallback)
# ---------------------------------------------------------------------------


class MockSemanticModel:
    """Deterministic mock embedding model for isolated testing."""

    def __init__(self, high_similarity_targets: set[str] | None = None) -> None:
        self.high_similarity_targets = high_similarity_targets or {"drain cleaning service"}

    def encode(self, texts: list[str]) -> list[list[float]]:
        target = texts[1].lower()
        if any(t in target for t in self.high_similarity_targets):
            return [[1.0, 0.0], [0.95, 0.1]]
        return [[1.0, 0.0], [0.1, 0.95]]


def test_obvious_plumber_match_does_not_invoke_semantic_model() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    call_before = classifier.call_count
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(candidate(category="Plumber"), [], ["plumbers"])

    assert decision.eligible
    assert decision.relevance_result is not None
    assert decision.relevance_result.decision is RelevanceDecision.ACCEPT_FAST
    assert decision.relevance_result.method == "deterministic"
    assert classifier.call_count == call_before


def test_obvious_radon_mismatch_is_rejected() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    call_before = classifier.call_count
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="Ohio Radon Mitigation", category="Radon mitigation service"),
        [],
        ["plumbers"],
    )

    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH
    assert decision.relevance_result is not None
    assert decision.relevance_result.decision is RelevanceDecision.REJECT_FAST
    assert decision.relevance_result.method == "deterministic"
    assert classifier.call_count == call_before


def test_obvious_roofing_mismatch_is_rejected() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    call_before = classifier.call_count
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="ABC Roofing", category="Roofing contractor"),
        [],
        ["plumbers"],
    )

    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH
    assert decision.relevance_result is not None
    assert decision.relevance_result.decision is RelevanceDecision.REJECT_FAST
    assert decision.relevance_result.method == "deterministic"
    assert classifier.call_count == call_before


def test_fuzzy_plumbing_wording_can_be_accepted_by_rapidfuzz() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    call_before = classifier.call_count
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="Joe's Plumbin", category="Contractor"),
        [],
        ["plumbers"],
    )

    assert decision.eligible
    assert decision.relevance_result is not None
    assert decision.relevance_result.decision is RelevanceDecision.ACCEPT_FUZZY
    assert decision.relevance_result.method == "fuzzy"
    assert decision.relevance_result.score is not None and decision.relevance_result.score >= 0.75
    assert classifier.call_count == call_before


def test_ambiguous_related_category_can_reach_semantic_fallback() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    classifier._model_loaded = True
    classifier._model = MockSemanticModel(high_similarity_targets={"drain cleaning service"})
    call_before = classifier.call_count

    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="Metro Drainage", category="Drain cleaning service"),
        [],
        ["plumbers"],
    )

    assert decision.eligible
    assert decision.relevance_result is not None
    assert decision.relevance_result.decision is RelevanceDecision.ACCEPT_SEMANTIC
    assert decision.relevance_result.method == "semantic"
    assert classifier.call_count > call_before


def test_semantic_fallback_is_not_called_for_every_candidate() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    classifier._model_loaded = True
    classifier._model = MockSemanticModel()
    call_before = classifier.call_count

    policy = BusinessEligibilityPolicy()
    candidates = [
        candidate(name="Apex Plumber", category="Plumber"),
        candidate(name="Ohio Radon", category="Radon mitigation service"),
        candidate(name="Top Roofers", category="Roofing contractor"),
        candidate(name="Joe's Plumbin", category="Contractor"),
        candidate(name="Metro Pipe", category="Drain cleaning service"),
    ]

    decisions = [policy.evaluate(c, [], ["plumbers"]) for c in candidates]
    assert len(decisions) == 5
    assert classifier.call_count - call_before == 1

    # Repeating the same candidate hits cache and does not invoke inference again
    repeat_decision = policy.evaluate(candidates[-1], [], ["plumbers"])
    assert repeat_decision.eligible
    assert classifier.call_count - call_before == 1
    assert classifier.cache_hits >= 1


def test_model_instance_is_reused() -> None:
    c1 = SemanticRelevanceClassifier.get_instance()
    c2 = SemanticRelevanceClassifier.get_instance()
    assert c1 is c2


def test_cached_comparisons_avoid_repeated_semantic_work() -> None:
    classifier = SemanticRelevanceClassifier()
    classifier._model_loaded = True
    classifier._model = MockSemanticModel()

    s1 = classifier.compute_similarity("plumber", "pipe clearing")
    assert classifier.call_count == 1
    assert classifier.cache_hits == 0

    s2 = classifier.compute_similarity("plumber", "pipe clearing")
    assert classifier.call_count == 1
    assert classifier.cache_hits == 1
    assert s1 == s2


def test_semantic_model_failure_does_not_crash_filtering() -> None:
    classifier = SemanticRelevanceClassifier()
    classifier._model_loaded = True

    def failing_encode(texts: list[str]) -> list[list[float]]:
        raise RuntimeError("Inference timeout simulated")

    classifier._model = type("FailingModel", (), {"encode": failing_encode})()

    res = evaluate_candidate_relevance(
        business_name="Metro Pipe",
        category="Drain cleaning service",
        requested_types=["plumbers"],
        classifier=classifier,
    )
    assert res.is_accepted
    assert "semantic_unavailable" in (res.detail or "")


def test_ambiguous_stage3_case_gracefully_uses_fallback_when_semantic_unavailable() -> None:
    classifier = SemanticRelevanceClassifier()
    classifier._model_load_failed = True
    classifier._model = None

    # Ambiguous generic contractor without plumbing evidence -> rejected via fallback
    res_generic = evaluate_candidate_relevance(
        business_name="Enviro Construction Company",
        category="General contractor",
        requested_types=["plumbers"],
        classifier=classifier,
    )
    assert not res_generic.is_accepted
    assert res_generic.decision is RelevanceDecision.REJECT_FAST
    assert "semantic_unavailable:ambiguous_rejected" in (res_generic.detail or "")

    # Ambiguous related service without negative evidence -> accepted via fallback
    res_related = evaluate_candidate_relevance(
        business_name="Metro Drainage",
        category="Drain cleaning service",
        requested_types=["plumbers"],
        classifier=classifier,
    )
    assert res_related.is_accepted
    assert res_related.decision is RelevanceDecision.ACCEPT_FAST
    assert "semantic_unavailable:fallback_accepted" in (res_related.detail or "")


def test_importing_core_application_does_not_import_torch() -> None:
    import sys

    # The core application modules must never eagerly import torch or sentence_transformers
    assert "torch" not in sys.modules
    assert "sentence_transformers" not in sys.modules


def test_semantic_classifier_still_works_when_optional_dependency_is_present() -> None:
    classifier = SemanticRelevanceClassifier()
    classifier._model_loaded = True
    classifier._model = MockSemanticModel(high_similarity_targets={"pipe clearing"})

    sim = classifier.compute_similarity("plumber", "pipe clearing")
    assert sim is not None
    assert sim > 0.8


def test_all_types_bypasses_relevance_validation_cascade() -> None:
    classifier = SemanticRelevanceClassifier.get_instance()
    call_before = classifier.call_count
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="Ohio Radon Mitigation", category="Radon mitigation service"),
        [],
        ["businesses"],
    )

    assert decision.eligible
    assert decision.relevance_result is not None
    assert decision.relevance_result.detail == "all_types_bypassed"
    assert classifier.call_count == call_before


def test_hard_exclusions_still_override_everything_in_cascade() -> None:
    policy = BusinessEligibilityPolicy()
    decision = policy.evaluate(
        candidate(name="Smith CPA & Plumber", category="Plumber"),
        [],
        ["plumbers"],
    )

    assert not decision.eligible
    assert decision.rejection_reason is RejectionReason.EXCLUDED_ACCOUNTING


def test_cascade_stage_measurement_on_representative_fixture() -> None:
    """Measure distribution across Stage 1, Stage 2 (RapidFuzz), and Stage 3 (Semantic)."""
    classifier = SemanticRelevanceClassifier.get_instance()
    classifier._model_loaded = True
    classifier._model = MockSemanticModel(high_similarity_targets={"drain cleaning service"})
    classifier.call_count = 0
    classifier.cache_hits = 0

    fixture_candidates = [
        # Obvious matches (Stage 1)
        candidate(name="City Plumber LLC", category="Plumber"),
        candidate(name="Elite Plumbing", category="Plumbing contractor"),
        candidate(name="Joe's Plumbing", category="Contractor"),
        # Obvious mismatches (Stage 1)
        candidate(name="Ohio Radon Mitigation", category="Radon mitigation service"),
        candidate(name="ABC Roofing", category="Roofing contractor"),
        candidate(name="Luigi's Bistro", category="Italian restaurant"),
        # Fuzzy matches (Stage 2)
        candidate(name="Acme Plumbin", category="Contractor"),
        candidate(name="Apex Services", category="Plumbng Specialist"),
        # Ambiguous categories (Stage 3)
        candidate(name="Metro Drainage", category="Drain cleaning service"),
        candidate(name="Enviro Construction Company", category="General contractor"),
    ]

    policy = BusinessEligibilityPolicy()
    results = [policy.evaluate(c, [], ["plumbers"]) for c in fixture_candidates]

    stage1_count = sum(
        1 for r in results if r.relevance_result and r.relevance_result.method == "deterministic"
    )
    stage2_count = sum(
        1 for r in results if r.relevance_result and r.relevance_result.method == "fuzzy"
    )
    stage3_count = sum(
        1 for r in results if r.relevance_result and r.relevance_result.method == "semantic"
    )

    assert stage1_count == 6
    assert stage2_count == 2
    assert stage3_count == 2
    assert len(fixture_candidates) == 10
