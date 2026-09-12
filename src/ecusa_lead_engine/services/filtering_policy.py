"""Auditable deterministic business eligibility policies."""

import time
from dataclasses import dataclass

from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.models.filtering import RejectionReason
from ecusa_lead_engine.services.business_normalization import normalize_text
from ecusa_lead_engine.services.business_relevance import (
    RelevanceDecision,
    RelevanceResult,
    evaluate_candidate_relevance,
)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    rejection_reason: RejectionReason | None = None
    matched_rule: str | None = None
    relevance_result: RelevanceResult | None = None
    cheap_policy_ms: float = 0.0
    business_relevance_ms: float = 0.0

    @property
    def eligible(self) -> bool:
        return self.rejection_reason is None


@dataclass(frozen=True, slots=True)
class PhraseRule:
    phrase: str
    reason: RejectionReason


BUILT_IN_RULES = (
    PhraseRule("law firm", RejectionReason.EXCLUDED_LEGAL),
    PhraseRule("lawyer", RejectionReason.EXCLUDED_LEGAL),
    PhraseRule("attorney", RejectionReason.EXCLUDED_LEGAL),
    PhraseRule("legal services", RejectionReason.EXCLUDED_LEGAL),
    PhraseRule("accounting firm", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("accountant", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("certified public accountant", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("bookkeeping", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("bookkeeping company", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("bookkeeping service", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("accounting services", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("tax preparation service", RejectionReason.EXCLUDED_ACCOUNTING),
    PhraseRule("government office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("government agency", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("city government office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("county government office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("state government office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("federal government office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("public health department", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("health department", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("city hall", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("municipal office", RejectionReason.EXCLUDED_GOVERNMENT),
    PhraseRule("public works department", RejectionReason.EXCLUDED_GOVERNMENT),
    # These remain because the authoritative execution plan requires them even though
    # the attached legacy n8n hard-coded list does not.
    PhraseRule("school", RejectionReason.EXCLUDED_SCHOOL),
    PhraseRule("college", RejectionReason.EXCLUDED_SCHOOL),
    PhraseRule("university", RejectionReason.EXCLUDED_SCHOOL),
    PhraseRule("hospital", RejectionReason.EXCLUDED_HOSPITAL),
)
NORMALIZED_BUILT_IN_RULES = tuple((rule, normalize_text(rule.phrase)) for rule in BUILT_IN_RULES)

DEFAULT_LARGE_CHAIN_NAMES = frozenset(
    {
        "burger king",
        "chick fil a",
        "costco",
        "cvs pharmacy",
        "domino s pizza",
        "dunkin",
        "home depot",
        "kfc",
        "lowe s",
        "mcdonald s",
        "pizza hut",
        "starbucks",
        "subway",
        "taco bell",
        "walgreens",
        "walmart",
    }
)
DEFAULT_LARGE_CHAIN_DOMAINS = frozenset(
    {
        "burgerking.com",
        "chick-fil-a.com",
        "costco.com",
        "cvs.com",
        "dominos.com",
        "dunkindonuts.com",
        "homedepot.com",
        "kfc.com",
        "lowes.com",
        "mcdonalds.com",
        "pizzahut.com",
        "starbucks.com",
        "subway.com",
        "tacobell.com",
        "walgreens.com",
        "walmart.com",
    }
)


def contains_phrase(value: str, phrase: str) -> bool:
    """Match normalized token sequences, never arbitrary substrings."""
    value_tokens = normalize_text(value).split()
    phrase_tokens = normalize_text(phrase).split()
    width = len(phrase_tokens)
    return bool(width) and any(
        value_tokens[index : index + width] == phrase_tokens
        for index in range(len(value_tokens) - width + 1)
    )


def _contains_normalized_phrase(value: str, phrase: str) -> bool:
    value_tokens = value.split()
    phrase_tokens = phrase.split()
    width = len(phrase_tokens)
    return bool(width) and any(
        value_tokens[index : index + width] == phrase_tokens
        for index in range(len(value_tokens) - width + 1)
    )


class LargeChainPolicy:
    """Conservative exact-name/domain registry for obvious national chains."""

    def __init__(
        self,
        *,
        names: frozenset[str] = DEFAULT_LARGE_CHAIN_NAMES,
        domains: frozenset[str] = DEFAULT_LARGE_CHAIN_DOMAINS,
    ) -> None:
        self._names = frozenset(normalize_text(value) for value in names)
        self._domains = frozenset(
            value.casefold().removeprefix("www.").rstrip(".") for value in domains
        )

    def match(self, *, business_name: str, domain: str | None) -> str | None:
        normalized_name = normalize_text(business_name)
        if normalized_name in self._names:
            return f"chain_name:{normalized_name}"
        normalized_domain = domain.casefold().removeprefix("www.").rstrip(".") if domain else None
        matched_domain = next(
            (
                registered
                for registered in self._domains
                if normalized_domain is not None
                and (
                    normalized_domain == registered or normalized_domain.endswith(f".{registered}")
                )
            ),
            None,
        )
        if matched_domain:
            return f"chain_domain:{matched_domain}"
        return None


class BusinessEligibilityPolicy:
    """Apply explicit negative rules in cheap-first order."""

    def __init__(self, chain_policy: LargeChainPolicy | None = None) -> None:
        self._chain_policy = chain_policy or LargeChainPolicy()

    def evaluate(
        self,
        candidate: Candidate,
        exclusions: list[str],
        business_types: list[str] | None = None,
    ) -> PolicyDecision:
        decision = self.evaluate_before_duplicate(candidate, exclusions, business_types)
        if not decision.eligible:
            return decision
        website_decision = self.evaluate_website(candidate)
        if not website_decision.eligible:
            return website_decision
        return decision

    def evaluate_before_duplicate(
        self,
        candidate: Candidate,
        exclusions: list[str],
        business_types: list[str] | None = None,
    ) -> PolicyDecision:
        policy_started = time.perf_counter()
        domain = candidate.domain.casefold().rstrip(".") if candidate.domain else ""
        if domain.endswith(".gov") or domain.endswith(".mil"):
            return PolicyDecision(
                RejectionReason.EXCLUDED_GOVERNMENT,
                f"domain:{domain}",
                cheap_policy_ms=(time.perf_counter() - policy_started) * 1_000,
            )

        searchable = tuple(
            normalize_text(value) for value in (candidate.business_name, candidate.category or "")
        )
        if any(_contains_normalized_phrase(value, "cpa") for value in searchable):
            return PolicyDecision(
                RejectionReason.EXCLUDED_ACCOUNTING,
                "phrase:cpa",
                cheap_policy_ms=(time.perf_counter() - policy_started) * 1_000,
            )
        for rule, normalized_rule in NORMALIZED_BUILT_IN_RULES:
            if any(normalized_rule in value for value in searchable):
                return PolicyDecision(
                    rule.reason,
                    f"phrase:{rule.phrase}",
                    cheap_policy_ms=(time.perf_counter() - policy_started) * 1_000,
                )

        for exclusion in exclusions:
            normalized_exclusion = normalize_text(exclusion)
            if any(
                _contains_normalized_phrase(value, normalized_exclusion) for value in searchable
            ):
                return PolicyDecision(
                    RejectionReason.USER_EXCLUSION,
                    f"user_exclusion:{normalized_exclusion}",
                    cheap_policy_ms=(time.perf_counter() - policy_started) * 1_000,
                )

        chain_match = self._chain_policy.match(
            business_name=candidate.business_name,
            domain=candidate.domain,
        )
        if chain_match:
            return PolicyDecision(
                RejectionReason.EXCLUDED_LARGE_CHAIN,
                chain_match,
                cheap_policy_ms=(time.perf_counter() - policy_started) * 1_000,
            )

        cheap_policy_ms = (time.perf_counter() - policy_started) * 1_000
        relevance_started = time.perf_counter()
        rel_result = evaluate_candidate_relevance(
            business_name=candidate.business_name,
            category=candidate.category,
            requested_types=business_types,
        )
        business_relevance_ms = (time.perf_counter() - relevance_started) * 1_000
        if (
            rel_result.decision is RelevanceDecision.REJECT_FAST
            and rel_result.detail.startswith("fast_conflict:")
        ):
            return PolicyDecision(
                RejectionReason.BUSINESS_TYPE_MISMATCH,
                f"relevance:{rel_result.method}:{rel_result.detail}",
                relevance_result=rel_result,
                cheap_policy_ms=cheap_policy_ms,
                business_relevance_ms=business_relevance_ms,
            )
        return PolicyDecision(
            relevance_result=rel_result,
            cheap_policy_ms=cheap_policy_ms,
            business_relevance_ms=business_relevance_ms,
        )

    @staticmethod
    def evaluate_website(candidate: Candidate) -> PolicyDecision:
        if not candidate.website or not candidate.domain:
            return PolicyDecision(RejectionReason.MISSING_WEBSITE, "website_required")
        return PolicyDecision()
