"""Validated mapping from durable scraper candidates to the .NET prospect DTO."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.services.business_normalization import extract_us_zip
from ecusa_lead_engine.services.business_relevance import normalize_requested_business_type

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]


class ProspectMappingError(ValueError):
    """A safe deterministic reason that a candidate cannot be delivered."""


class ProspectPayload(BaseModel):
    """Exact ECUSA CreateProspectRequest JSON contract."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    type: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=320)
    address: str | None = None
    website: str | None = Field(default=None, max_length=2048)
    zipcode: str | None = Field(default=None, max_length=10)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    status: str = "Queued"
    source_job_id: str = Field(serialization_alias="sourceJobId")

    @field_validator("phone", "email", "address", "website", "zipcode", mode="before")
    @classmethod
    def empty_optional_value_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ProspectPayloadMapper:
    """Build the approved DTO exclusively from persisted candidate fields."""

    def build(
        self,
        candidate: Candidate,
        *,
        business_types: list[str] | None = None,
    ) -> Mapping[str, JsonValue]:
        industry = _resolve_industry(candidate, business_types)
        if not industry:
            raise ProspectMappingError("missing_type")
        try:
            payload = ProspectPayload(
                name=candidate.normalized_business_name,
                type=industry,
                phone=candidate.phone or candidate.normalized_phone,
                email=candidate.final_verified_email,
                address=candidate.address or candidate.normalized_address,
                website=getattr(candidate, "website", None),
                zipcode=extract_us_zip(candidate.address or "") or candidate.zip_code,
                latitude=getattr(candidate, "latitude", None),
                longitude=getattr(candidate, "longitude", None),
                source_job_id=str(candidate.job_id),
            )
        except ValidationError as exc:
            field = str(exc.errors()[0]["loc"][0])
            error_type = str(exc.errors()[0]["type"])
            reason = "field_too_long" if error_type == "string_too_long" else "invalid_field"
            raise ProspectMappingError(f"{reason}:{field}") from exc
        return payload.model_dump(by_alias=True)


def _resolve_industry(candidate: Candidate, business_types: list[str] | None) -> str:
    """Choose an exact job niche without network I/O or semantic-model work."""
    niches = list(
        dict.fromkeys(
            normalized
            for value in business_types or []
            if (normalized := normalize_requested_business_type(value))
            and normalized != "businesses"
        )
    )
    if not niches:
        return (candidate.category or "").strip()
    if len(niches) == 1:
        return _display_industry(niches[0])

    haystack = " ".join(
        part
        for part in (
            getattr(candidate, "normalized_business_name", ""),
            getattr(candidate, "category", "") or "",
        )
        if part
    ).casefold()
    selected = max(
        niches,
        key=lambda niche: (
            sum(token in haystack for token in niche.casefold().split()),
            -niches.index(niche),
        ),
    )
    return _display_industry(selected)


def _display_industry(value: str) -> str:
    acronyms = {"hvac": "HVAC", "seo": "SEO", "saas": "SaaS"}
    return " ".join(acronyms.get(word, word.capitalize()) for word in value.split())
