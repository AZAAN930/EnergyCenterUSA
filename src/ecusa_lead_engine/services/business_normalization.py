"""Discovery-time normalization without Phase 6 eligibility filtering."""

import re
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from ecusa_lead_engine.models.discovery import ProviderBusiness
from ecusa_lead_engine.models.persistence import CandidateCreate
from ecusa_lead_engine.models.requests import ZipCode

ZIP_PATTERN = re.compile(
    r"(?<!\d)(\d{5})(?:-\d{4})?(?:\s*,?\s*(?:USA|US|United States))?\s*$",
    re.IGNORECASE,
)
NON_ALPHANUMERIC = re.compile(r"[^\w]+", re.UNICODE)


def extract_us_zip(address: str) -> ZipCode | None:
    """Return the final confidently parsed five-digit US ZIP component."""
    match = ZIP_PATTERN.search(address)
    return match.group(1) if match else None


def normalize_text(value: str) -> str:
    return " ".join(NON_ALPHANUMERIC.sub(" ", value.casefold()).split())


def normalize_phone(value: str | None) -> str | None:
    if value is None:
        return None
    digits = "".join(character for character in value if character.isdigit())
    if len(digits) >= 10:
        return digits[-10:]
    return digits or None


def normalize_website(value: str | None) -> tuple[str | None, str | None]:
    if value is None or not value.strip():
        return None, None
    candidate = value.strip()
    try:
        parsed = urlsplit(candidate if "://" in candidate else f"https://{candidate}")
        hostname = parsed.hostname
    except ValueError:
        return None, None
    if parsed.scheme.casefold() not in {"http", "https"} or not hostname:
        return None, None
    host = hostname.casefold().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    normalized = urlunsplit(
        (parsed.scheme.casefold(), parsed.netloc.casefold(), parsed.path or "", parsed.query, "")
    )
    return normalized, host


def to_candidate(
    *,
    job_id: UUID,
    provider: str,
    requested_zip: ZipCode,
    business: ProviderBusiness,
) -> CandidateCreate | None:
    """Map a provider business while preserving the requested ZIP as provenance."""
    website, domain = normalize_website(business.website)
    phone = business.phone.strip() if business.phone and business.phone.strip() else None
    category = (
        business.category.strip() if business.category and business.category.strip() else None
    )
    return CandidateCreate(
        job_id=job_id,
        discovery_provider=provider,
        provider_place_id=business.provider_place_id,
        business_name=business.business_name,
        normalized_business_name=normalize_text(business.business_name),
        address=business.address,
        normalized_address=normalize_text(business.address),
        zip_code=requested_zip,
        phone=phone,
        normalized_phone=normalize_phone(phone),
        website=website,
        domain=domain,
        category=category,
        latitude=business.latitude,
        longitude=business.longitude,
    )
