"""Deterministic Serper query planning with no LLM involvement."""

from dataclasses import dataclass

from ecusa_lead_engine.models.requests import ScrapeRequest, ZipCode
from ecusa_lead_engine.services.business_relevance import (
    KNOWN_BUSINESS_SPECS,
    compute_fuzzy_score,
    normalize_requested_business_type,
)

QUERY_VARIANTS: dict[str, tuple[str, ...]] = {
    "electrician": ("electricians", "electrical contractors", "electrical services"),
    "plumber": ("plumbers", "plumbing contractors", "plumbing services"),
    "hvac": ("hvac contractors", "heating and cooling companies", "air conditioning services"),
    "roofer": ("roofers", "roofing contractors", "roofing services"),
    "restaurant": ("restaurants", "local restaurants", "places to eat"),
    "bakery": ("bakeries", "bake shops", "pastry shops"),
    "laundromat": ("laundromats", "coin laundries", "laundry services"),
    "grocery store": ("grocery stores", "local grocers", "supermarkets"),
}
FUZZY_TYPE_THRESHOLD = 90.0
FUZZY_TYPE_MIN_MARGIN = 5.0


@dataclass(frozen=True, slots=True)
class DiscoveryQuery:
    zip_code: ZipCode
    index: int
    text: str


class QueryPlanner:
    """Build stable, duplicate-free query sequences for each requested ZIP."""

    def plan(
        self,
        request: ScrapeRequest,
        zip_code: ZipCode,
        suggested_terms: list[str] | None = None,
    ) -> list[DiscoveryQuery]:
        terms: list[str] = []
        for raw_type in request.business_types:
            normalized = normalize_requested_business_type(raw_type)
            canonical = _strict_fuzzy_canonical(normalized)
            known_variants = QUERY_VARIANTS.get(canonical)
            if known_variants:
                terms.extend(known_variants)
            elif suggested_terms or request.search_query_terms:
                terms.append(normalized or raw_type.casefold())
            else:
                terms.extend(_unknown_type_fallbacks(raw_type, normalized))
        terms.extend(suggested_terms or request.search_query_terms)
        terms = list(dict.fromkeys(terms or ["businesses"]))
        return [
            DiscoveryQuery(zip_code=zip_code, index=index, text=f"{term} in {zip_code}")
            for index, term in enumerate(terms)
        ]


def _unknown_type_fallbacks(raw_type: str, normalized: str) -> tuple[str, ...]:
    """Improve suffix-stripped phrases without guessing a different business category."""
    base = normalized or raw_type.casefold()
    raw = " ".join(raw_type.casefold().split())
    company_suffixes = (" company", " companies", " service", " services")
    if raw.endswith(company_suffixes):
        return (f"{base} services", f"{base} companies", base)
    return (base,)


def _strict_fuzzy_canonical(value: str) -> str:
    """Correct only a clear, high-confidence typo of a known canonical type."""
    if value in QUERY_VARIANTS or value == "businesses":
        return value
    scores = sorted(
        ((compute_fuzzy_score(value, canonical), canonical) for canonical in KNOWN_BUSINESS_SPECS),
        reverse=True,
    )
    if not scores or scores[0][0] < FUZZY_TYPE_THRESHOLD:
        return value
    runner_up = scores[1][0] if len(scores) > 1 else 0.0
    return scores[0][1] if scores[0][0] - runner_up >= FUZZY_TYPE_MIN_MARGIN else value
