"""Legacy-n8n-compatible homepage, selected-page, and URL scoring rules."""

import html
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from lxml import html as lxml_html

from ecusa_lead_engine.crawling.errors import UnsafeUrlError
from ecusa_lead_engine.crawling.urls import (
    is_crawlable_page_url,
    normalize_url,
    same_business_host,
    site_host,
)
from ecusa_lead_engine.models.persistence import EmailCandidateRecord
from ecusa_lead_engine.verification.syntax import normalize_email_address

EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+\x2D]+@[A-Z0-9.\x2D]+\.[A-Z]{2,}", re.I)
PLACEHOLDER_EMAILS = {
    "admin@example.com",
    "email@example.com",
    "example@mysite.com",
    "name@example.com",
    "sample@mail.com",
    "test@example.com",
    "test@test.com",
    "user@domain.com",
    "you@yourcompany.com",
    "your@email.com",
}
DISALLOWED_LOCALS = {
    "example",
    "jane.doe",
    "john.doe",
    "my.email",
    "name",
    "sample",
    "test",
    "user",
}
DISALLOWED_DOMAINS = {
    "domain.com",
    "example.com",
    "example.net",
    "example.org",
    "mysite.com",
    "sentry.io",
    "wixpress.com",
}
ASSET_TLDS = {"gif", "jpeg", "jpg", "png", "svg", "webp"}
HTML_ESCAPE_ARTIFACTS = ("u0022", "u0026", "u0027", "u003c", "u003e")
OBFUSCATED_PATTERN = re.compile(
    r"\b([a-z0-9._%+-]+)\s*(?:\[at\]|\(at\))\s*"
    r"([a-z0-9.-]+?)\s*(?:\[dot\]|\(dot\)|\.)\s*([a-z]{2,63})\b",
    re.I,
)

VERY_HIGH_TERMS = (
    "contact",
    "contact us",
    "get in touch",
    "get-in-touch",
    "about",
    "about us",
    "about-us",
    "team",
    "staff",
    "leadership",
    "company",
    "location",
    "locations",
    "support",
    "help",
    "sales",
    "request quote",
    "request-quote",
    "estimate",
    "reservation",
    "reservations",
    "book",
    "booking",
    "events",
)
CONTACT_TERMS = (
    "contact",
    "contact us",
    "contact-us",
    "get in touch",
    "get-in-touch",
)
ABOUT_TERMS = (
    "about",
    "about us",
    "about-us",
)
PEOPLE_TERMS = (
    "team",
    "staff",
)
LOCATION_TERMS = (
    "location",
    "locations",
)
EXPANSION_EMAIL_TERMS = (
    "leadership",
    "company",
    "support",
    "help",
    "sales",
    "request quote",
    "request-quote",
    "estimate",
    "reservation",
    "reservations",
    "book",
    "booking",
    "events",
)
MEDIUM_TERMS = (
    "service",
    "services",
    "solution",
    "solutions",
    "partner",
    "partners",
    "career",
    "careers",
    "press",
    "media",
    "catering",
)
LOW_TERMS = (
    "blog",
    "news",
    "article",
    "product",
    "products",
    "menu",
    "gallery",
    "project",
    "projects",
    "portfolio",
)
BLOCKED_SCORE_PATHS = (
    "/privacy",
    "/terms",
    "/cookie",
    "/cart",
    "/checkout",
    "/login",
    "/register",
    "/account",
    "/feed",
    "/tag/",
    "/author/",
    "/wp-json",
    "/wp-admin",
    "/wp-content",
    "/wp-includes",
    "/cdn-cgi",
    # Content archives are extremely unlikely to contain a business contact
    # address and can expose hundreds of crawlable pages.
    "/blog/",
    "/blogs/",
    "/news/",
    "/article/",
    "/articles/",
    "/knowledge-center/",
    "/category/",
    "/product/",
    "/products/",
    "/portfolio/",
    "/projects/",
)


@dataclass(frozen=True, slots=True)
class CrawlUrlCandidate:
    url: str
    anchor_text: str = ""
    source: str = "sitemap"


def extract_homepage(
    body: bytes,
    url: str,
    starting_url: str,
) -> tuple[list[EmailCandidateRecord], list[CrawlUrlCandidate], int]:
    """Extract raw-HTML emails and the reusable homepage link pool in one parse."""
    raw_html = body.decode("utf-8", errors="replace")
    emails = _ordered_email_records(
        _extract_email_values(raw_html), url, starting_url, "homepage", 1000
    )
    document = lxml_html.fromstring(body, base_url=url)
    visible = " ".join(document.xpath("//text()[not(ancestor::script) and not(ancestor::style)]"))
    links: dict[str, CrawlUrlCandidate] = {}
    for anchor in document.xpath("//a[@href]"):
        href = (anchor.get("href") or "").strip()
        if href.casefold().startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
            continue
        try:
            normalized = normalize_url(href, url)
        except UnsafeUrlError:
            continue
        if not same_business_host(normalized, starting_url) or not is_crawlable_page_url(
            normalized
        ):
            continue
        links.setdefault(
            normalized,
            CrawlUrlCandidate(
                url=normalized,
                anchor_text=" ".join(" ".join(anchor.itertext()).split()),
                source="homepage",
            ),
        )
    return emails, list(links.values()), len(" ".join(visible.split()))


def extract_selected_page_email(
    body: bytes,
    url: str,
    starting_url: str,
    score: int,
) -> EmailCandidateRecord | None:
    """Return the highest-ranked email collected from all selected-page sources."""
    candidates = extract_selected_page_emails(body, url, starting_url, score)
    return candidates[0] if candidates else None


def extract_selected_page_emails(
    body: bytes,
    url: str,
    starting_url: str,
    score: int,
) -> list[EmailCandidateRecord]:
    """Merge acceptable mailto, visible-text, and raw-HTML addresses."""
    raw_html = body.decode("utf-8", errors="replace")
    document = lxml_html.fromstring(body, base_url=url)
    mailto_values: list[str] = []
    for href in document.xpath("//a[@href]/@href"):
        if href.casefold().startswith("mailto:"):
            without_query = href[7:].split("?", 1)[0]
            mailto_values.extend(re.split(r"[;,]", without_query))
    visible = " ".join(
        document.xpath("//body//text()[not(ancestor::script) and not(ancestor::style)]")
    )
    records = [
        *_ordered_email_records(
            _extract_email_values(" ".join(mailto_values)),
            url,
            starting_url,
            "mailto",
            score,
        ),
        *_ordered_email_records(
            _extract_email_values(visible),
            url,
            starting_url,
            "visible_text",
            score,
        ),
        *_ordered_email_records(
            _extract_email_values(raw_html),
            url,
            starting_url,
            "raw_html",
            score,
        ),
    ]
    candidates: list[EmailCandidateRecord] = []
    seen: set[str] = set()
    for record in records:
        if record.normalized_email in seen:
            continue
        seen.add(record.normalized_email)
        candidates.append(record.model_copy(update={"first_seen_order": len(candidates)}))
    return sorted(candidates, key=lambda item: (not item.same_domain, item.first_seen_order))


def extract_page(
    body: bytes,
    url: str,
    starting_url: str,
    priority: int,
) -> tuple[list[EmailCandidateRecord], list[str], int]:
    """Compatibility helper for the retained standalone browser crawler."""
    document = lxml_html.fromstring(body, base_url=url)
    mailto_values: list[str] = []
    for href in document.xpath("//a[@href]/@href"):
        if href.casefold().startswith("mailto:"):
            mailto_values.extend(re.split(r"[;,]", href[7:].split("?", 1)[0]))
    visible = " ".join(document.xpath("//text()[not(ancestor::script) and not(ancestor::style)]"))
    json_ld = " ".join(document.xpath("//script[@type='application/ld+json']/text()"))
    decoded = html.unescape(f"{visible} {json_ld}").replace(r"\@", "@")
    obfuscated = [
        f"{local}@{domain}.{suffix}"
        for local, domain, suffix in OBFUSCATED_PATTERN.findall(decoded)
    ]
    records = [
        *_ordered_email_records(
            _extract_email_values(" ".join(mailto_values)),
            url,
            starting_url,
            "mailto",
            priority + 30,
        ),
        *_ordered_email_records(
            EMAIL_PATTERN.findall(decoded),
            url,
            starting_url,
            "visible_text",
            priority + 20,
        ),
        *_ordered_email_records(
            obfuscated,
            url,
            starting_url,
            "obfuscated_text",
            priority + 20,
        ),
    ]
    _, links, text_length = extract_homepage(body, url, starting_url)
    return records, [item.url for item in links], text_length


def _extract_email_values(value: str) -> list[str]:
    """Extract literal and narrowly encoded addresses without guessing missing parts."""
    decoded = html.unescape(value).replace(r"\@", "@")
    obfuscated = [
        f"{local}@{domain}.{suffix}"
        for local, domain, suffix in OBFUSCATED_PATTERN.findall(decoded)
    ]
    return [*EMAIL_PATTERN.findall(decoded), *obfuscated]


def _ordered_email_records(
    values: list[str],
    url: str,
    starting_url: str,
    source_type: str,
    score: int,
) -> list[EmailCandidateRecord]:
    records: list[EmailCandidateRecord] = []
    seen: set[str] = set()
    for value in values:
        normalized = _clean_email(value)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        domain = normalized.rsplit("@", 1)[1]
        records.append(
            EmailCandidateRecord(
                email=normalized,
                normalized_email=normalized,
                source_url=url,
                source_type=source_type,
                same_domain=_domains_equivalent(
                    domain,
                    urlsplit(starting_url).hostname or "",
                ),
                score=score,
                first_seen_order=len(records),
                occurrences=1,
            )
        )
    return sorted(records, key=lambda item: (not item.same_domain, item.first_seen_order))


def _clean_email(value: str) -> str | None:
    candidate = value.strip().casefold()
    if not candidate or "%20" in candidate or candidate in PLACEHOLDER_EMAILS:
        return None
    try:
        normalized = normalize_email_address(candidate)
    except ValueError:
        return None
    local, domain = normalized.rsplit("@", 1)
    if any(artifact in local or artifact in domain for artifact in HTML_ESCAPE_ARTIFACTS):
        return None
    if local in DISALLOWED_LOCALS or any(
        marker in local for marker in ("no-reply", "noreply", "donotreply")
    ):
        return None
    if domain.endswith((".gov", ".mil")):
        return None
    if any(domain == blocked or domain.endswith(f".{blocked}") for blocked in DISALLOWED_DOMAINS):
        return None
    if domain.rsplit(".", 1)[-1] in ASSET_TLDS:
        return None
    return normalized


def _domains_equivalent(first: str, second: str) -> bool:
    left = site_host(first)
    right = site_host(second)
    return left == right or left.endswith(f".{right}") or right.endswith(f".{left}")


def link_priority(url: str, anchor_text: str = "", *, homepage_derived: bool = False) -> int:
    """Return the exact additive n8n selected-page score, or -1 when blocked."""
    path = urlsplit(url).path.casefold()
    if any(value in path for value in BLOCKED_SCORE_PATHS):
        return -1
    scoring_text = f"{path} {anchor_text.casefold()}"
    score = 10
    score += sum(100 for term in VERY_HIGH_TERMS if _term_matches(scoring_text, term))
    score += sum(50 for term in MEDIUM_TERMS if _term_matches(scoring_text, term))
    score += sum(10 for term in LOW_TERMS if _term_matches(scoring_text, term))
    if homepage_derived:
        score += 20
    depth = len([part for part in path.split("/") if part])
    if depth == 1:
        score += 15
    elif depth == 2:
        score += 8
    elif depth >= 4:
        score -= 10
    return score


def email_page_tier(url: str, anchor_text: str = "") -> int:
    """Classify likely email pages before applying the legacy additive score."""
    value = f"{urlsplit(url).path.casefold()} {anchor_text.casefold()}"
    if any(_term_matches(value, term) for term in CONTACT_TERMS):
        return 0
    if any(_term_matches(value, term) for term in ABOUT_TERMS):
        return 1
    if any(_term_matches(value, term) for term in PEOPLE_TERMS):
        return 2
    if any(_term_matches(value, term) for term in LOCATION_TERMS):
        return 3
    if any(_term_matches(value, term) for term in EXPANSION_EMAIL_TERMS):
        return 4
    if any(_term_matches(value, term) for term in MEDIUM_TERMS):
        return 5
    return 6


def _term_matches(value: str, term: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", value) is not None


def score_crawl_pages(
    values: list[CrawlUrlCandidate],
    *,
    max_pages: int = 25,
    max_tier: int | None = None,
) -> list[CrawlUrlCandidate]:
    """Canonicalize, keep the highest-scored duplicate, and select at most 25 pages."""
    selected: dict[str, tuple[int, int, int, CrawlUrlCandidate]] = {}
    for order, value in enumerate(values):
        tier = email_page_tier(value.url, value.anchor_text)
        if max_tier is not None and tier > max_tier:
            continue
        score = link_priority(
            value.url,
            value.anchor_text,
            homepage_derived=value.source == "homepage",
        )
        if score < 0:
            continue
        current = selected.get(value.url)
        if current is None or (tier, -score) < (current[0], -current[1]):
            selected[value.url] = (tier, score, order, value)
    ranked = sorted(selected.values(), key=lambda item: (item[0], -item[1], item[2]))
    return [item[3] for item in ranked[: min(25, max_pages)]]


def rank_emails(records: list[EmailCandidateRecord]) -> list[EmailCandidateRecord]:
    """Retained compatibility helper for the standalone browser component."""
    grouped: dict[str, EmailCandidateRecord] = {}
    for record in records:
        current = grouped.get(record.normalized_email)
        if current is None:
            grouped[record.normalized_email] = record
            continue
        strongest = record if record.score > current.score else current
        grouped[record.normalized_email] = strongest.model_copy(
            update={
                "occurrences": current.occurrences + record.occurrences,
                "score": max(current.score, record.score) + 5,
                "same_domain": current.same_domain or record.same_domain,
                "first_seen_order": min(current.first_seen_order, record.first_seen_order),
            }
        )
    return sorted(
        grouped.values(),
        key=lambda item: (-item.score, item.first_seen_order, item.normalized_email),
    )
