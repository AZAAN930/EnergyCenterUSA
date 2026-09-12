"""Provider-neutral contracts for incremental business discovery."""

from typing import Annotated, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ecusa_lead_engine.models.requests import ZipCode

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DiscoveryRequest(BaseModel):
    """One explicitly authorized provider page request."""

    model_config = ConfigDict(extra="forbid")

    query: NonEmpty
    zip_code: ZipCode
    page: int = Field(ge=1)
    location_bias: str | None = None
    page_token: str | None = None


class ProviderBusiness(BaseModel):
    """Provider-neutral business fields useful to the current candidate schema."""

    model_config = ConfigDict(extra="forbid")

    provider_place_id: NonEmpty
    business_name: NonEmpty
    address: NonEmpty
    website: str | None = None
    phone: str | None = None
    category: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class DiscoveryPage(BaseModel):
    """Normalized result of one provider request."""

    model_config = ConfigDict(extra="forbid")

    provider: NonEmpty
    page: int = Field(ge=1)
    location_bias: str | None = None
    businesses: list[ProviderBusiness] = Field(default_factory=list)
    skipped_results: int = Field(default=0, ge=0)
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    next_page_token: str | None = None

    @property
    def has_useful_results(self) -> bool:
        return bool(self.businesses)


class ProviderRequestRecorder(Protocol):
    """Durably record one actual external provider request before it is sent."""

    async def record_request(self) -> int: ...


class BusinessDiscoveryProvider(Protocol):
    """Minimal provider boundary consumed by discovery coordination."""

    name: str

    async def search(
        self,
        request: DiscoveryRequest,
        recorder: ProviderRequestRecorder,
        address_validation_recorder: ProviderRequestRecorder | None = None,
    ) -> DiscoveryPage: ...


class DiscoveryOutcome(BaseModel):
    """Persisted outcome of one incremental query page."""

    model_config = ConfigDict(extra="forbid")

    zip_code: ZipCode
    query: NonEmpty
    page: int
    results_received: int
    new_candidates: int
    skipped_results: int
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    exhausted: bool
