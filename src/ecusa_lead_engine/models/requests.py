"""Core request contracts shared by all future input adapters."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

ZipCode = Annotated[str, StringConstraints(pattern=r"^\d{5}$", strict=True)]
RequestListItem = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
SearchQueryTerm = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=2, max_length=80),
]


def normalize_search_query_terms(values: list[str]) -> list[str]:
    """Normalize and deduplicate search terms while rejecting embedded locations."""
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        term = " ".join(value.split()).casefold()
        if any(character.isdigit() for character in term) or term in seen:
            continue
        seen.add(term)
        normalized.append(term)
    return normalized


class RequestSource(StrEnum):
    """Supported origins for a normalized scrape request."""

    STRUCTURED_API = "structured_api"
    BULK_UPLOAD = "bulk_upload"
    NATURAL_LANGUAGE = "natural_language"
    SCHEDULE = "schedule"


class ScrapeRequest(BaseModel):
    """Canonical request accepted by the future Job Coordinator."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    company_id: UUID | None = None
    zip_codes: list[ZipCode] = Field(min_length=1)
    target_leads: int = Field(gt=0)
    business_types: list[RequestListItem] = Field(default_factory=list)
    exclusions: list[RequestListItem] = Field(default_factory=list)
    search_query_terms: list[SearchQueryTerm] = Field(default_factory=list, max_length=4)
    user_id: UUID | None = None

    @field_validator("search_query_terms")
    @classmethod
    def normalize_search_query_terms(cls, values: list[str]) -> list[str]:
        """Keep bounded, location-free search terms; ZIPs are appended by Python."""
        return normalize_search_query_terms(values)

    @field_validator("zip_codes", mode="before")
    @classmethod
    def normalize_zip_codes(cls, zip_codes: object) -> object:
        """Trim and deduplicate string ZIPs while preserving their order and zeroes."""
        if not isinstance(zip_codes, list):
            return zip_codes
        normalized = [value.strip() if isinstance(value, str) else value for value in zip_codes]
        deduplicated: list[object] = []
        for value in normalized:
            if value not in deduplicated:
                deduplicated.append(value)
        return deduplicated
