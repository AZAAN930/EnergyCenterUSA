"""Auditable fast-cascade business-type relevance filtering policies.

Three-stage relevance cascade:
1. Cheap deterministic check (exact keywords, primary aliases, conflicting verticals)
2. RapidFuzz lexical fuzzy matching
3. Local SentenceTransformer semantic fallback with caching and singleton lifecycle
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Final

import structlog

from ecusa_lead_engine.services.business_normalization import normalize_text

logger = structlog.get_logger(__name__)

try:
    from rapidfuzz import fuzz as rf_fuzz  # type: ignore[missing-import]
except ImportError:
    rf_fuzz = None


class RelevanceDecision(StrEnum):
    """Internal fine-grained relevance decision stages."""

    ACCEPT_FAST = "accept_fast"
    REJECT_FAST = "reject_fast"
    ACCEPT_FUZZY = "accept_fuzzy"
    REJECT_FUZZY = "reject_fuzzy"
    ACCEPT_SEMANTIC = "accept_semantic"
    REJECT_SEMANTIC = "reject_semantic"

    @property
    def is_accepted(self) -> bool:
        return self in {
            RelevanceDecision.ACCEPT_FAST,
            RelevanceDecision.ACCEPT_FUZZY,
            RelevanceDecision.ACCEPT_SEMANTIC,
        }

    @property
    def method(self) -> str:
        if self in {RelevanceDecision.ACCEPT_FAST, RelevanceDecision.REJECT_FAST}:
            return "deterministic"
        if self in {RelevanceDecision.ACCEPT_FUZZY, RelevanceDecision.REJECT_FUZZY}:
            return "fuzzy"
        return "semantic"


@dataclass(frozen=True, slots=True)
class RelevanceResult:
    decision: RelevanceDecision
    score: float | None = None
    detail: str | None = None

    @property
    def is_accepted(self) -> bool:
        return self.decision.is_accepted

    @property
    def method(self) -> str:
        return self.decision.method


@dataclass(frozen=True, slots=True)
class BusinessTypeSpec:
    canonical_name: str
    category_aliases: tuple[str, ...]
    name_keywords: tuple[str, ...]
    primary_fuzzy_terms: tuple[str, ...] = ()
    conditional_category_aliases: tuple[str, ...] = ()


GENERIC_ALL_TYPES: Final[frozenset[str]] = frozenset(
    {
        "all",
        "all type",
        "all types",
        "business",
        "businesses",
        "commercial business",
        "commercial businesses",
        "company",
        "companies",
        "local business",
        "local businesses",
        "small business",
        "small businesses",
        "smb",
        "smbs",
    }
)

REQUEST_TYPE_MAPPINGS: Final[dict[str, str]] = {
    # energy broker
    "energy broker": "energy broker",
    "energy brokers": "energy broker",
    "energy brokerage": "energy broker",
    "energy brokerages": "energy broker",
    "energy brokerage company": "energy broker",
    "energy brokerage companies": "energy broker",
    # plumber
    "plumber": "plumber",
    "plumbers": "plumber",
    "plumbing": "plumber",
    "plumbing company": "plumber",
    "plumbing companies": "plumber",
    "plumbing contractor": "plumber",
    "plumbing contractors": "plumber",
    "plumbing service": "plumber",
    "plumbing services": "plumber",
    "drain cleaning": "plumber",
    "drain cleaning company": "plumber",
    "drain cleaning companies": "plumber",
    "drain cleaner": "plumber",
    "drain cleaners": "plumber",
    "emergency plumber": "plumber",
    "emergency plumbers": "plumber",
    "rooter": "plumber",
    "rooters": "plumber",
    # electrician
    "electrician": "electrician",
    "electricians": "electrician",
    "electrical": "electrician",
    "electrical company": "electrician",
    "electrical companies": "electrician",
    "electrical contractor": "electrician",
    "electrical contractors": "electrician",
    "electrical service": "electrician",
    "electrical services": "electrician",
    # hvac
    "hvac": "hvac",
    "hvac company": "hvac",
    "hvac companies": "hvac",
    "hvac contractor": "hvac",
    "hvac contractors": "hvac",
    "hvac service": "hvac",
    "hvac services": "hvac",
    "air conditioning": "hvac",
    "air conditioning company": "hvac",
    "air conditioning companies": "hvac",
    "air conditioning contractor": "hvac",
    "air conditioning contractors": "hvac",
    "air conditioning service": "hvac",
    "air conditioning services": "hvac",
    "heating and cooling": "hvac",
    "heating cooling": "hvac",
    "heating and air conditioning": "hvac",
    # roofer
    "roofer": "roofer",
    "roofers": "roofer",
    "roofing": "roofer",
    "roofing company": "roofer",
    "roofing companies": "roofer",
    "roofing contractor": "roofer",
    "roofing contractors": "roofer",
    "roofing service": "roofer",
    "roofing services": "roofer",
    # restaurant
    "restaurant": "restaurant",
    "restaurants": "restaurant",
    "eatery": "restaurant",
    "eateries": "restaurant",
    "diner": "restaurant",
    "diners": "restaurant",
    "cafe": "restaurant",
    "cafes": "restaurant",
    "bistro": "restaurant",
    "bistros": "restaurant",
    # bakery
    "bakery": "bakery",
    "bakeries": "bakery",
    "bake shop": "bakery",
    "bakehouse": "bakery",
    # laundromat
    "laundromat": "laundromat",
    "laundromats": "laundromat",
    "laundry": "laundromat",
    "coin laundry": "laundromat",
    # grocery store
    "grocery store": "grocery store",
    "grocery stores": "grocery store",
    "grocer": "grocery store",
    "grocers": "grocery store",
    "supermarket": "grocery store",
    "supermarkets": "grocery store",
    "grocery": "grocery store",
}

KNOWN_BUSINESS_SPECS: Final[dict[str, BusinessTypeSpec]] = {
    "plumber": BusinessTypeSpec(
        canonical_name="plumber",
        category_aliases=(
            "plumber",
            "plumbing",
            "plumbing contractor",
            "plumbing service",
            "emergency plumber",
            "water heater installation",
            "water heater repair",
            "backflow testing service",
        ),
        name_keywords=(
            "plumber",
            "plumbers",
            "plumbing",
            "drain",
            "drains",
            "rooter",
            "rooters",
            "water heater",
        ),
        primary_fuzzy_terms=(
            "plumber",
            "plumbing",
        ),
        conditional_category_aliases=(
            "sewer service",
            "septic system service",
        ),
    ),
    "electrician": BusinessTypeSpec(
        canonical_name="electrician",
        category_aliases=(
            "electrician",
            "electrical engineer",
            "electrical installation service",
            "electrical installation",
            "electrical supply",
            "electrical contractor",
            "electrical service",
            "lighting contractor",
            "electrical repair",
        ),
        name_keywords=(
            "electric",
            "electrical",
            "electrician",
            "electricians",
            "lighting",
            "wiring",
        ),
        primary_fuzzy_terms=(
            "electrician",
            "electrical",
            "electric",
        ),
    ),
    "hvac": BusinessTypeSpec(
        canonical_name="hvac",
        category_aliases=(
            "hvac",
            "hvac contractor",
            "air conditioning contractor",
            "air conditioning repair service",
            "air conditioning repair",
            "air conditioning system supplier",
            "air conditioning",
            "heating contractor",
            "heating equipment supplier",
            "furnace repair service",
        ),
        name_keywords=(
            "hvac",
            "air conditioning",
            "heating",
            "cooling",
            "furnace",
            "climate control",
        ),
        primary_fuzzy_terms=(
            "hvac",
            "air conditioning",
            "heating",
            "cooling",
        ),
    ),
    "roofer": BusinessTypeSpec(
        canonical_name="roofer",
        category_aliases=(
            "roofer",
            "roofing",
            "roofing contractor",
            "roofing service",
            "gutters",
            "gutter cleaning service",
            "gutter service",
        ),
        name_keywords=(
            "roof",
            "roofs",
            "roofing",
            "roofer",
            "roofers",
            "gutter",
            "gutters",
        ),
        primary_fuzzy_terms=(
            "roofer",
            "roofing",
            "roof",
        ),
    ),
    "restaurant": BusinessTypeSpec(
        canonical_name="restaurant",
        category_aliases=(
            "restaurant",
            "diner",
            "cafe",
            "cafeteria",
            "bistro",
            "bar & grill",
            "bar and grill",
            "grill",
            "pizzeria",
            "steak house",
            "fast food",
            "fast food restaurant",
            "seafood restaurant",
            "mexican restaurant",
            "italian restaurant",
            "chinese restaurant",
            "asian restaurant",
            "american restaurant",
            "family restaurant",
            "hamburger restaurant",
            "sandwich shop",
        ),
        name_keywords=(
            "restaurant",
            "restaurants",
            "cafe",
            "cafes",
            "bistro",
            "bistros",
            "grill",
            "diner",
            "diners",
            "eatery",
            "pizzeria",
            "pizzas",
            "pizza",
        ),
        primary_fuzzy_terms=(
            "restaurant",
            "diner",
            "cafe",
            "bistro",
            "eatery",
        ),
    ),
    "bakery": BusinessTypeSpec(
        canonical_name="bakery",
        category_aliases=(
            "bakery",
            "pastry shop",
            "cake shop",
            "donut shop",
            "bagel shop",
        ),
        name_keywords=(
            "bakery",
            "bakeries",
            "baker",
            "bakers",
            "bake",
            "pastry",
            "pastries",
            "cake",
            "cakes",
            "donut",
            "donuts",
            "doughnut",
            "doughnuts",
        ),
        primary_fuzzy_terms=(
            "bakery",
            "bakehouse",
        ),
    ),
    "laundromat": BusinessTypeSpec(
        canonical_name="laundromat",
        category_aliases=(
            "laundromat",
            "laundry",
            "laundry service",
            "dry cleaner",
            "dry cleaners",
            "coin operated laundry",
        ),
        name_keywords=(
            "laundromat",
            "laundromats",
            "laundry",
            "dry cleaner",
            "dry cleaners",
            "coin laundry",
        ),
        primary_fuzzy_terms=(
            "laundromat",
            "laundry",
        ),
    ),
    "grocery store": BusinessTypeSpec(
        canonical_name="grocery store",
        category_aliases=(
            "grocery store",
            "supermarket",
            "produce market",
            "gourmet grocery store",
            "grocery",
        ),
        name_keywords=(
            "grocery",
            "groceries",
            "grocer",
            "grocers",
            "supermarket",
            "supermarkets",
            "food market",
        ),
        primary_fuzzy_terms=(
            "grocery",
            "supermarket",
        ),
    ),
}

AMBIGUOUS_CATEGORIES: Final[frozenset[str]] = frozenset(
    {
        "contractor",
        "contractors",
        "general contractor",
        "general contractors",
        "service establishment",
        "service establishments",
        "company",
        "companies",
        "consultant",
        "consultants",
        "business management consultant",
        "business management consultants",
        "commercial services",
        "corporate office",
        "corporate offices",
        "service",
        "services",
        "establishment",
        "establishments",
        "professional services",
    }
)

CONFLICTING_VERTICAL_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "radon": (
        "radon",
        "radon mitigation",
        "radon mitigation service",
        "radon testing",
        "radon mitigation company",
    ),
    "restoration": (
        "water damage restoration",
        "fire damage restoration",
        "mold remediation",
        "restoration service",
        "damage restoration service",
    ),
    "pest_control": (
        "pest control",
        "pest control service",
        "exterminator",
    ),
    "landscaping": (
        "landscaping",
        "landscaper",
        "lawn care",
        "lawn care service",
        "tree service",
    ),
    "painting": (
        "painter",
        "painting contractor",
    ),
    "flooring": (
        "flooring contractor",
        "carpet cleaning service",
    ),
    "locksmith": ("locksmith",),
    "automotive": (
        "auto repair",
        "auto repair shop",
        "car repair",
        "car dealer",
        "mechanic",
    ),
    "medical_dental": (
        "dentist",
        "dental clinic",
        "doctor",
        "chiropractor",
        "optometrist",
    ),
    "real_estate": (
        "real estate agency",
        "realtor",
    ),
    "salon": (
        "beauty salon",
        "hair salon",
        "nail salon",
        "barber shop",
    ),
}

FUZZY_ACCEPT_THRESHOLD: Final[float] = 75.0
SEMANTIC_ACCEPT_THRESHOLD: Final[float] = 0.65


def contains_phrase(value: str, phrase: str) -> bool:
    """Match normalized token sequences, never arbitrary substrings."""
    value_tokens = normalize_text(value).split()
    phrase_tokens = normalize_text(phrase).split()
    width = len(phrase_tokens)
    return bool(width) and any(
        value_tokens[index : index + width] == phrase_tokens
        for index in range(len(value_tokens) - width + 1)
    )


def normalize_requested_business_type(raw_type: str) -> str:
    """Normalize user-requested business types to canonical singular concepts."""
    normalized = normalize_text(raw_type)
    if not normalized:
        return ""
    if normalized in GENERIC_ALL_TYPES:
        return "businesses"
    if normalized in REQUEST_TYPE_MAPPINGS:
        return REQUEST_TYPE_MAPPINGS[normalized]

    suffixes = (
        " companies",
        " company",
        " contractors",
        " contractor",
        " services",
        " service",
    )
    for suffix in suffixes:
        if normalized.endswith(suffix):
            trimmed = normalized[: -len(suffix)].strip()
            if trimmed in REQUEST_TYPE_MAPPINGS:
                return REQUEST_TYPE_MAPPINGS[trimmed]
            normalized = trimmed
            break

    words = normalized.split()
    if words:
        last = words[-1]
        if last.endswith("ies") and len(last) > 4:
            words[-1] = last[:-3] + "y"
        elif last.endswith("es") and len(last) > 3 and last[-3] in {"s", "x", "z", "h"}:
            words[-1] = last[:-2]
        elif last.endswith("s") and not last.endswith(("ss", "us", "is", "as")):
            words[-1] = last[:-1]
        singular = " ".join(words)
        if singular in REQUEST_TYPE_MAPPINGS:
            return REQUEST_TYPE_MAPPINGS[singular]
        return singular

    return normalized


def _pure_python_fuzzy_score(s1: str, s2: str) -> float:
    """Fallback token similarity matcher when RapidFuzz is not installed."""
    import difflib

    t1 = normalize_text(s1).split()
    t2 = normalize_text(s2).split()
    if not t1 or not t2:
        return 0.0
    best = 0.0
    for w1 in t1:
        for w2 in t2:
            ratio = difflib.SequenceMatcher(None, w1, w2).ratio() * 100.0
            if ratio > best:
                best = ratio
    return best


def compute_fuzzy_score(s1: str, s2: str) -> float:
    """Compute local fuzzy lexical similarity score (0.0 - 100.0)."""
    if rf_fuzz is not None:
        score1 = float(rf_fuzz.token_set_ratio(s1, s2))
        score2 = float(rf_fuzz.partial_ratio(s1, s2))
        return max(score1, score2)
    return _pure_python_fuzzy_score(s1, s2)


def _cosine_similarity(u: list[float], v: list[float]) -> float:
    """Pure Python cosine similarity without numpy dependency."""
    dot = sum(a * b for a, b in zip(u, v, strict=False))
    norm_u = math.sqrt(sum(a * a for a in u))
    norm_v = math.sqrt(sum(b * b for b in v))
    if norm_u == 0.0 or norm_v == 0.0:
        return 0.0
    return dot / (norm_u * norm_v)


class SemanticRelevanceClassifier:
    """Lazy-loaded, process-singleton SentenceTransformer classifier with in-memory caching."""

    _instance: ClassVar[SemanticRelevanceClassifier | None] = None
    _unavailable_logged: ClassVar[bool] = False

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        *,
        accept_threshold: float = SEMANTIC_ACCEPT_THRESHOLD,
        cache_max_size: int = 2048,
    ) -> None:
        self.model_name = model_name
        self.accept_threshold = accept_threshold
        self._cache: dict[tuple[str, str], float] = {}
        self._cache_max_size = cache_max_size
        self._model = None
        self._model_loaded = False
        self._model_load_failed = False
        self.call_count = 0
        self.cache_hits = 0

    @classmethod
    def get_instance(cls) -> SemanticRelevanceClassifier:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton for isolated tests."""
        cls._instance = None
        cls._unavailable_logged = False

    def clear_cache(self) -> None:
        """Clear cached inference scores and reset counters."""
        self._cache.clear()
        self.call_count = 0
        self.cache_hits = 0

    def _load_model_safe(self) -> None:
        if self._model_loaded or self._model_load_failed:
            return
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[missing-import]

            self._model = SentenceTransformer(self.model_name)
            self._model_loaded = True
            logger.info("semantic_relevance_model_loaded", model_name=self.model_name)
        except Exception as exc:
            self._model_load_failed = True
            self._model = None
            if not SemanticRelevanceClassifier._unavailable_logged:
                SemanticRelevanceClassifier._unavailable_logged = True
                logger.info(
                    "semantic_relevance_unavailable",
                    model_name=self.model_name,
                    reason=str(exc),
                )

    def _encode_and_score(self, key: tuple[str, str]) -> float | None:
        self._load_model_safe()
        if self._model is None:
            return None
        try:
            embeddings = self._model.encode([key[0], key[1]])
            vec0 = embeddings[0] if isinstance(embeddings[0], list) else list(embeddings[0])
            vec1 = embeddings[1] if isinstance(embeddings[1], list) else list(embeddings[1])
            score = float(_cosine_similarity(vec0, vec1))
            if len(self._cache) >= self._cache_max_size:
                oldest = next(iter(self._cache))
                del self._cache[oldest]
            self._cache[key] = score
            return score
        except Exception as exc:
            if not SemanticRelevanceClassifier._unavailable_logged:
                SemanticRelevanceClassifier._unavailable_logged = True
                logger.info(
                    "semantic_relevance_unavailable",
                    model_name=self.model_name,
                    reason=str(exc),
                )
            return None

    def compute_similarity(self, query: str, target: str) -> float | None:
        """Compute cosine similarity synchronously, using cache first."""
        key = (normalize_text(query), normalize_text(target))
        if key in self._cache:
            self.cache_hits += 1
            return self._cache[key]
        self.call_count += 1
        return self._encode_and_score(key)

    async def compute_similarity_async(self, query: str, target: str) -> float | None:
        """Compute similarity asynchronously off the event loop."""
        key = (normalize_text(query), normalize_text(target))
        if key in self._cache:
            self.cache_hits += 1
            return self._cache[key]
        self.call_count += 1
        return await asyncio.to_thread(self._encode_and_score, key)


# ===========================================================================
# STAGE 1 — CHEAP DETERMINISTIC CHECK
# ===========================================================================


def _evaluate_stage1(
    *,
    req_type: str,
    business_name: str,
    category: str | None,
    spec: BusinessTypeSpec | None,
) -> RelevanceResult | None:
    # 1. Supporting name evidence
    if spec is not None:
        for kw in spec.name_keywords:
            if contains_phrase(business_name, kw):
                return RelevanceResult(
                    RelevanceDecision.ACCEPT_FAST,
                    score=1.0,
                    detail=f"fast_name:{kw}",
                )
    elif contains_phrase(business_name, req_type):
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST,
            score=1.0,
            detail=f"fast_name:{req_type}",
        )

    # 2. Missing category: not guessed as mismatch
    if not category or not category.strip():
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST,
            score=1.0,
            detail="missing_category",
        )

    # 3. Strong category match (primary aliases)
    if spec is not None:
        for alias in spec.category_aliases:
            if contains_phrase(category, alias):
                return RelevanceResult(
                    RelevanceDecision.ACCEPT_FAST,
                    score=1.0,
                    detail=f"fast_category:{alias}",
                )

        # 3b. Conditional categories (e.g. sewer service, septic system service)
        # require independent plumbing evidence in the business name.
        for cond_alias in spec.conditional_category_aliases:
            if contains_phrase(category, cond_alias):
                if any(contains_phrase(business_name, kw) for kw in spec.name_keywords):
                    return RelevanceResult(
                        RelevanceDecision.ACCEPT_FAST,
                        score=1.0,
                        detail=f"fast_conditional:{category}",
                    )
                return RelevanceResult(
                    RelevanceDecision.REJECT_FAST,
                    score=0.0,
                    detail=f"conditional_missing_evidence:{category}",
                )
    elif contains_phrase(category, req_type):
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST,
            score=1.0,
            detail=f"fast_category:{req_type}",
        )

    # 4. Clear conflicting vertical mismatch (obvious rejections)
    for other_name, other_spec in KNOWN_BUSINESS_SPECS.items():
        if other_name == req_type:
            continue
        for alias in other_spec.category_aliases:
            if contains_phrase(category, alias):
                return RelevanceResult(
                    RelevanceDecision.REJECT_FAST,
                    score=0.0,
                    detail=f"fast_conflict:{alias}",
                )

    for vert_name, vert_keywords in CONFLICTING_VERTICAL_KEYWORDS.items():
        for kw in vert_keywords:
            if contains_phrase(category, kw):
                return RelevanceResult(
                    RelevanceDecision.REJECT_FAST,
                    score=0.0,
                    detail=f"fast_conflict:{vert_name}:{kw}",
                )

    # Stage 1 cannot confidently decide
    return None


# ===========================================================================
# STAGE 2 — RAPIDFUZZ LEXICAL MATCHING
# ===========================================================================


def _evaluate_stage2(
    *,
    req_type: str,
    business_name: str,
    category: str,
    spec: BusinessTypeSpec | None,
) -> RelevanceResult | None:
    best_score = 0.0
    matched_term = ""

    # Compare primary terms against category and name
    primary_terms = spec.primary_fuzzy_terms if spec and spec.primary_fuzzy_terms else (req_type,)

    for term in primary_terms:
        score_cat = compute_fuzzy_score(term, category)
        if score_cat > best_score:
            best_score = score_cat
            matched_term = f"cat:{term}"

        score_name = compute_fuzzy_score(term, business_name)
        if score_name > best_score:
            best_score = score_name
            matched_term = f"name:{term}"

    if best_score >= FUZZY_ACCEPT_THRESHOLD:
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FUZZY,
            score=round(best_score / 100.0, 3),
            detail=f"fuzzy_match:{matched_term}:{best_score:.1f}",
        )

    # Stage 2 cannot accept; proceed to Stage 3 for ambiguous check
    return None


# ===========================================================================
# STAGE 3 — SEMANTIC FALLBACK
# ===========================================================================


def _evaluate_stage3(
    *,
    req_type: str,
    business_name: str,
    category: str,
    classifier: SemanticRelevanceClassifier,
) -> RelevanceResult:
    # Use category as primary target; combine with name if category is generic
    norm_cat = normalize_text(category)
    is_ambiguous = norm_cat in AMBIGUOUS_CATEGORIES
    target_text = f"{business_name} {category}" if is_ambiguous else category

    similarity = classifier.compute_similarity(req_type, target_text)

    # If semantic model is unavailable, fall back safely to deterministic logic
    if similarity is None:
        if is_ambiguous:
            return RelevanceResult(
                RelevanceDecision.REJECT_FAST,
                score=0.0,
                detail="semantic_unavailable:ambiguous_rejected",
            )
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST,
            score=1.0,
            detail="semantic_unavailable:fallback_accepted",
        )

    score = round(similarity, 3)
    if score >= classifier.accept_threshold:
        return RelevanceResult(
            RelevanceDecision.ACCEPT_SEMANTIC,
            score=score,
            detail=f"semantic_similarity:{score:.3f}",
        )

    return RelevanceResult(
        RelevanceDecision.REJECT_SEMANTIC,
        score=score,
        detail=f"semantic_mismatch:{score:.3f}",
    )


# ===========================================================================
# CASCADE CONTROLLER
# ===========================================================================


def evaluate_candidate_relevance(
    *,
    business_name: str,
    category: str | None,
    requested_types: list[str] | None,
    classifier: SemanticRelevanceClassifier | None = None,
) -> RelevanceResult:
    """Run the 3-stage relevance cascade (Stage 1 -> RapidFuzz -> Semantic)."""
    if not requested_types:
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST, score=1.0, detail="no_requested_types"
        )

    normalized_types = [
        normalize_requested_business_type(t) for t in requested_types if t and t.strip()
    ]
    if not normalized_types or all(t == "businesses" for t in normalized_types):
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST, score=1.0, detail="all_types_bypassed"
        )

    specific_types = [t for t in normalized_types if t != "businesses"]
    if not specific_types:
        return RelevanceResult(
            RelevanceDecision.ACCEPT_FAST, score=1.0, detail="all_types_bypassed"
        )

    active_classifier = classifier or SemanticRelevanceClassifier.get_instance()
    last_rejection: RelevanceResult | None = None

    for req_type in specific_types:
        spec = KNOWN_BUSINESS_SPECS.get(req_type)

        # STAGE 1: Cheap deterministic check
        res1 = _evaluate_stage1(
            req_type=req_type,
            business_name=business_name,
            category=category,
            spec=spec,
        )
        if res1 is not None:
            if res1.is_accepted:
                return res1
            last_rejection = res1
            continue

        # STAGE 2: RapidFuzz lexical matching
        assert category is not None  # Missing category handled in Stage 1
        res2 = _evaluate_stage2(
            req_type=req_type,
            business_name=business_name,
            category=category,
            spec=spec,
        )
        if res2 is not None:
            if res2.is_accepted:
                return res2
            last_rejection = res2
            continue

        # STAGE 3: Semantic Fallback for genuinely ambiguous categories
        res3 = _evaluate_stage3(
            req_type=req_type,
            business_name=business_name,
            category=category,
            classifier=active_classifier,
        )
        if res3.is_accepted:
            return res3
        last_rejection = res3

    return last_rejection or RelevanceResult(
        RelevanceDecision.REJECT_FAST,
        score=0.0,
        detail=f"business_type_mismatch:{specific_types[0]}",
    )
