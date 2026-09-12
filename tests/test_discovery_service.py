"""Tests for incremental persistence, pagination, fairness, and restart state."""

import asyncio
from collections.abc import Iterable
from uuid import UUID

import pytest
from sqlalchemy.exc import InvalidRequestError

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.discovery import (
    DiscoveryPage,
    DiscoveryRequest,
    ProviderBusiness,
    ProviderRequestRecorder,
)
from ecusa_lead_engine.models.persistence import CandidateCreate, JobStatus, ZipProgress, ZipState
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.providers.errors import TransientDiscoveryProviderError
from ecusa_lead_engine.providers.zip_locations import ZipLocation
from ecusa_lead_engine.repositories.candidates import CandidateBatchCreateResult
from ecusa_lead_engine.services.discovery import DiscoveryService, DiscoveryTransactionError

JOB_ID = UUID("00000000-0000-0000-0000-000000000001")
JOBS: dict[UUID, Job] = {}


def place(identity: str, zip_code: str = "43001") -> ProviderBusiness:
    return ProviderBusiness(
        provider_place_id=identity,
        business_name=f"Business {identity}",
        address=f"1 Main St, Columbus, OH {zip_code}",
        website="https://example.com",
        phone="614-555-0100",
        category="Business",
    )


def job(*, business_types: list[str] | None = None, pages: int = 0) -> Job:
    zip_codes = ["43001", "45001"]
    value = Job(
        id=JOB_ID,
        correlation_id="job-correlation",
        request_source=RequestSource.STRUCTURED_API.value,
        requested_total=1,
        business_types=business_types or [],
        exclusions=[],
        requested_zip_codes=zip_codes,
        zip_state=ZipState(
            {
                value: ZipProgress(zip_code=value, serper_pages_requested=pages)
                for value in zip_codes
            }
        ),
        status=JobStatus.RUNNING.value,
    )
    JOBS[value.id] = value
    return value


class SessionContext:
    def __init__(self, session: object) -> None:
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class FakeSession:
    def __init__(self, factory) -> None:
        self.factory = factory

    def begin(self):
        return TransactionContext(self)

    def in_transaction(self) -> bool:
        return False

    def get_transaction(self):
        return None


class SessionFactory:
    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []
        self.commits = 0
        self.rollbacks = 0

    def __call__(self):
        session = FakeSession(self)
        self.sessions.append(session)
        return SessionContext(session)


class TransactionContext(SessionContext):
    async def __aexit__(self, exc_type, exc, traceback):
        if exc_type is None:
            self.session.factory.commits += 1
        else:
            self.session.factory.rollbacks += 1
        return None


class NoopRecorder:
    async def record_request(self) -> int:
        return 1


class FakeProvider:
    name = "serper_maps"

    def __init__(self, pages: Iterable[DiscoveryPage]) -> None:
        self.pages = iter(pages)
        self.requests: list[DiscoveryRequest] = []

    async def search(
        self,
        request: DiscoveryRequest,
        recorder: ProviderRequestRecorder,
    ) -> DiscoveryPage:
        await recorder.record_request()
        self.requests.append(request)
        return next(self.pages)


class FakeGoogleProvider(FakeProvider):
    name = "google_places"


class FakeZipLocations:
    def __init__(self, locations: dict[str, ZipLocation]) -> None:
        self.locations = locations
        self.resolve_calls: list[str] = []
        self.derived: list[tuple[str, float, float]] = []

    async def resolve(self, zip_code: str) -> ZipLocation | None:
        self.resolve_calls.append(zip_code)
        return self.locations.get(zip_code)

    async def remember_derived(
        self,
        zip_code: str,
        latitude: float,
        longitude: float,
    ) -> None:
        self.derived.append((zip_code, latitude, longitude))


class FakeJobs:
    def __init__(self) -> None:
        self.updates: list[ZipProgress] = []
        self.running = True

    async def is_running(self, job_id: UUID) -> bool:
        assert job_id == JOB_ID
        return self.running

    async def require(self, job_id: UUID) -> Job:
        return JOBS[job_id]

    async def update_zip_progress(
        self,
        job_id: UUID,
        progress: ZipProgress,
        *,
        expected_query_index: int | None = None,
        expected_next_page: int | None = None,
    ) -> bool:
        assert job_id == JOB_ID
        current = JOBS[job_id].zip_state.root[progress.zip_code]
        if expected_query_index is not None and (
            current.discovery_query_index != expected_query_index
        ):
            return False
        if expected_next_page is not None and current.discovery_next_page != expected_next_page:
            return False
        self.updates.append(progress)
        JOBS[job_id].zip_state.root[progress.zip_code] = progress
        return True


class FakeCandidates:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.existing = existing or set()
        self.created: list[CandidateCreate] = []
        self.batch_calls = 0

    async def existing_provider_place_ids(
        self,
        *,
        job_id: UUID,
        discovery_provider: str,
        provider_place_ids: set[str],
    ) -> set[str]:
        assert job_id == JOB_ID
        assert discovery_provider in {"serper_maps", "google_places"}
        return self.existing & provider_place_ids

    async def create_discovered_batch(
        self, values: list[CandidateCreate]
    ) -> CandidateBatchCreateResult:
        self.batch_calls += 1
        inserted = []
        duplicates = set()
        for value in values:
            identity = value.provider_place_id or ""
            if identity in self.existing:
                duplicates.add(identity)
                continue
            self.existing.add(identity)
            self.created.append(value)
            inserted.append(object())
        return CandidateBatchCreateResult(  # type: ignore[arg-type]
            inserted,
            frozenset(duplicates),
            int(bool(duplicates)),
        )


class RaceCandidates(FakeCandidates):
    async def existing_provider_place_ids(
        self,
        *,
        job_id: UUID,
        discovery_provider: str,
        provider_place_ids: set[str],
    ) -> set[str]:
        return set()

    async def create_discovered_batch(
        self, values: list[CandidateCreate]
    ) -> CandidateBatchCreateResult:
        return CandidateBatchCreateResult(
            [],
            frozenset(value.provider_place_id or "" for value in values),
            1,
        )


def service(
    provider: FakeProvider,
    jobs: FakeJobs,
    candidates: FakeCandidates,
    *,
    max_page_depth: int = 10,
    stale_threshold: int = 3,
    zip_locations: FakeZipLocations | None = None,
    fallback_provider: FakeGoogleProvider | None = None,
    fallback_max_pages: int = 3,
) -> DiscoveryService:
    return DiscoveryService(
        provider,
        SessionFactory(),  # type: ignore[arg-type]
        lambda job_id: NoopRecorder(),
        max_page_depth=max_page_depth,
        stale_page_threshold=stale_threshold,
        fallback_provider=fallback_provider,
        fallback_recorder_factory=(
            (lambda job_id: NoopRecorder()) if fallback_provider is not None else None
        ),
        fallback_max_pages_per_zip=fallback_max_pages,
        zip_locations=zip_locations,  # type: ignore[arg-type]
        job_repository_factory=lambda session: jobs,  # type: ignore[arg-type]
        candidate_repository_factory=lambda session: candidates,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_serper_exhaustion_switches_to_bounded_google_fallback() -> None:
    current_job = job()
    serper = FakeProvider([DiscoveryPage(provider="serper_maps", page=1)])
    google = FakeGoogleProvider(
        [
            DiscoveryPage(
                provider="google_places",
                page=1,
                businesses=[place("google-one")],
                next_page_token="page-two-token",
            ),
            DiscoveryPage(provider="google_places", page=2),
        ]
    )
    discovery = service(
        serper,
        FakeJobs(),
        FakeCandidates(),
        max_page_depth=1,
        fallback_provider=google,
    )

    serper_outcome = await discovery.discover_next_page(current_job.id, "43001")
    progress = current_job.zip_state.root["43001"]
    assert not serper_outcome.exhausted
    assert progress.discovery_provider == "google_places"
    assert progress.discovery_next_page == 1

    google_outcome = await discovery.discover_next_page(current_job.id, "43001")
    progress = current_job.zip_state.root["43001"]
    assert not google_outcome.exhausted
    assert google.requests[0].page_token is None
    assert progress.google_places_next_page_token == "page-two-token"

    final_outcome = await discovery.discover_next_page(current_job.id, "43001")
    assert final_outcome.exhausted
    assert current_job.zip_state.root["43001"].google_places_pages_requested == 2


@pytest.mark.asyncio
async def test_transient_serper_failure_uses_google_for_the_same_page() -> None:
    class RateLimitedSerper(FakeProvider):
        async def search(
            self,
            request: DiscoveryRequest,
            recorder: ProviderRequestRecorder,
        ) -> DiscoveryPage:
            await recorder.record_request()
            self.requests.append(request)
            raise TransientDiscoveryProviderError("Serper rate limit reached")

    current_job = job()
    serper = RateLimitedSerper([])
    google = FakeGoogleProvider(
        [DiscoveryPage(provider="google_places", page=1, businesses=[place("google-one")])]
    )
    discovery = service(
        serper,
        FakeJobs(),
        FakeCandidates(),
        fallback_provider=google,
    )

    outcome = await discovery.discover_next_page(current_job.id, "43001")

    assert outcome.new_candidates == 1
    assert len(serper.requests) == 1
    assert len(google.requests) == 1
    assert google.requests[0].page == serper.requests[0].page == 1
    assert current_job.zip_state.root["43001"].discovery_provider == "google_places"


@pytest.mark.asyncio
async def test_google_primary_skips_serper_and_advances_google_query_state() -> None:
    current_job = job(business_types=["commercial cleaning companies"])
    google = FakeGoogleProvider(
        [
            DiscoveryPage(provider="google_places", page=1),
            DiscoveryPage(provider="google_places", page=1),
        ]
    )
    discovery = service(google, FakeJobs(), FakeCandidates())

    first = await discovery.discover_next_page(current_job.id, "43001")
    progress = current_job.zip_state.root["43001"]

    assert not first.exhausted
    assert progress.discovery_provider == "google_places"
    assert progress.discovery_query_index == 1
    assert progress.serper_pages_requested == 0
    assert progress.google_places_pages_requested == 1

    await discovery.discover_next_page(current_job.id, "43001")
    assert len(google.requests) == 2


def zip_location(
    zip_code: str,
    latitude: float = 40.0887,
    longitude: float = -82.6129,
) -> ZipLocation:
    return ZipLocation(
        zip_code=zip_code,
        latitude=latitude,
        longitude=longitude,
        source="smarty",
        updated_at="2026-09-08T00:00:00+00:00",
    )


async def test_page_persists_provider_candidates_and_requested_zip_provenance() -> None:
    current_job = job()
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                location_bias="@40,-82,14z",
                businesses=[place("one"), place("one"), place("wrong", "43002")],
            )
        ]
    )
    jobs = FakeJobs()
    candidates = FakeCandidates()

    outcome = await service(provider, jobs, candidates).discover_next_page(current_job.id, "43001")

    assert outcome.new_candidates == 2
    assert outcome.skipped_results == 0
    assert outcome.skip_reasons == {}
    assert [value.provider_place_id for value in candidates.created] == ["one", "wrong"]
    assert {value.zip_code for value in candidates.created} == {"43001"}
    progress = current_job.zip_state.root["43001"]
    assert progress.discovery_next_page == 2
    assert progress.discovery_location_bias == "@40,-82,14z"
    assert progress.serper_pages_requested == 1
    assert progress.discovered_count == 2
    assert current_job.status == JobStatus.RUNNING.value


async def test_twenty_page_candidates_use_one_repository_batch_call() -> None:
    current_job = job()
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place(str(index)) for index in range(20)],
            )
        ]
    )
    candidates = FakeCandidates()

    outcome = await service(provider, FakeJobs(), candidates).discover_next_page(
        current_job.id, "43001"
    )

    assert outcome.new_candidates == 20
    assert candidates.batch_calls == 1
    assert len(candidates.created) == 20


async def test_empty_page_exhausts_final_query_without_completing_job() -> None:
    current_job = job()
    provider = FakeProvider([DiscoveryPage(provider="serper_maps", page=1)])

    outcome = await service(provider, FakeJobs(), FakeCandidates()).discover_next_page(
        current_job.id, "43001"
    )

    assert outcome.exhausted is True
    assert current_job.zip_state.root["43001"].discovery_exhausted is True
    assert current_job.status == JobStatus.RUNNING.value


async def test_zero_exact_zip_results_on_page_one_keeps_centroid_and_allows_page_two() -> None:
    current_job = job()
    provider = FakeProvider(
        [
            DiscoveryPage(provider="serper_maps", page=1, skipped_results=20),
            DiscoveryPage(provider="serper_maps", page=2),
        ]
    )
    locations = FakeZipLocations({"43001": zip_location("43001")})
    discovery = service(provider, FakeJobs(), FakeCandidates(), zip_locations=locations)

    first = await discovery.discover_next_page(current_job.id, "43001")

    assert first.exhausted is False
    assert first.results_received == 20
    assert provider.requests[0].location_bias == "@40.0887,-82.6129,14z"
    progress = current_job.zip_state.root["43001"]
    assert progress.discovery_next_page == 2
    assert progress.discovery_stale_pages == 1
    assert progress.discovery_location_bias == "@40.0887,-82.6129,14z"

    second = await discovery.discover_next_page(current_job.id, "43001")
    assert provider.requests[1].location_bias == "@40.0887,-82.6129,14z"
    assert second.exhausted is True


async def test_no_smarty_or_census_coordinates_still_runs_serper_without_ll() -> None:
    current_job = job()
    provider = FakeProvider([DiscoveryPage(provider="serper_maps", page=1, skipped_results=20)])
    no_location = ZipLocation(
        zip_code="43001",
        latitude=None,
        longitude=None,
        source="none",
        updated_at="2026-09-08T00:00:00+00:00",
    )

    outcome = await service(
        provider,
        FakeJobs(),
        FakeCandidates(),
        zip_locations=FakeZipLocations({"43001": no_location}),
    ).discover_next_page(current_job.id, "43001")

    assert provider.requests[0].location_bias is None
    assert outcome.exhausted is False
    assert current_job.zip_state.root["43001"].discovery_next_page == 2


async def test_zero_exact_zip_pages_reach_stale_threshold_before_exhaustion() -> None:
    current_job = job()
    provider = FakeProvider(
        [DiscoveryPage(provider="serper_maps", page=page, skipped_results=20) for page in (1, 2, 3)]
    )
    discovery = service(provider, FakeJobs(), FakeCandidates(), stale_threshold=3)

    outcomes = [await discovery.discover_next_page(current_job.id, "43001") for _ in range(3)]

    assert [outcome.exhausted for outcome in outcomes] == [False, False, True]
    assert [request.page for request in provider.requests] == [1, 2, 3]


async def test_legacy_zip_mismatch_reason_does_not_force_query_switch() -> None:
    current_job = job(business_types=["electricians"])
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                skipped_results=4,
                skip_reasons={"zip_mismatch": 4},
            ),
            DiscoveryPage(provider="serper_maps", page=1),
        ]
    )
    discovery = service(provider, FakeJobs(), FakeCandidates())

    first = await discovery.discover_next_page(current_job.id, "43001")

    assert not first.exhausted
    progress = current_job.zip_state.root["43001"]
    assert progress.discovery_query_index == 0
    assert progress.discovery_next_page == 2

    await discovery.discover_next_page(current_job.id, "43001")
    assert [request.query for request in provider.requests] == [
        "electricians in 43001",
        "electricians in 43001",
    ]


async def test_exact_zip_coordinates_refine_only_that_zip_location_bias() -> None:
    current_job = job()
    exact = place("one").model_copy(update={"latitude": 40.2, "longitude": -82.8})
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                location_bias="@40.2,-82.8,14z",
                businesses=[exact],
            )
        ]
    )
    locations = FakeZipLocations({"43001": zip_location("43001")})

    await service(
        provider,
        FakeJobs(),
        FakeCandidates(),
        zip_locations=locations,
    ).discover_next_page(current_job.id, "43001")

    assert locations.derived == [("43001", 40.2, -82.8)]
    assert current_job.zip_state.root["43001"].discovery_location_bias == ("@40.2,-82.8,14z")
    assert current_job.zip_state.root["45001"].discovery_location_bias is None


async def test_true_empty_page_exhausts_even_with_existing_location_bias() -> None:
    current_job = job()
    current_job.zip_state.root["43001"] = ZipProgress(
        zip_code="43001",
        discovery_location_bias="@40,-82,14z",
    )
    provider = FakeProvider([DiscoveryPage(provider="serper_maps", page=1)])

    outcome = await service(provider, FakeJobs(), FakeCandidates()).discover_next_page(
        current_job.id, "43001"
    )

    assert outcome.results_received == 0
    assert outcome.exhausted is True
    assert current_job.zip_state.root["43001"].discovery_next_page == 2


async def test_one_repeated_page_advances_until_stale_threshold() -> None:
    repeated_job = job()
    repeated_job.zip_state.root["43001"] = ZipProgress(
        zip_code="43001",
        discovery_next_page=2,
        discovery_last_page_signature=(
            "7692c3ad3540bb803c020b3aee66cd8887123234ea0c6e7143c0add73ff431ed"
        ),
    )
    repeated = FakeProvider(
        [DiscoveryPage(provider="serper_maps", page=2, businesses=[place("one")])]
    )
    await service(repeated, FakeJobs(), FakeCandidates({"one"})).discover_next_page(
        repeated_job.id, "43001"
    )
    progress = repeated_job.zip_state.root["43001"]
    assert progress.discovery_exhausted is False
    assert progress.discovery_stale_pages == 1
    assert progress.discovery_next_page == 3


async def test_maximum_page_depth_exhausts_immediately() -> None:
    depth_job = job()
    depth = FakeProvider([DiscoveryPage(provider="serper_maps", page=1, businesses=[place("two")])])
    await service(depth, FakeJobs(), FakeCandidates(), max_page_depth=1).discover_next_page(
        depth_job.id, "43001"
    )
    assert depth_job.zip_state.root["43001"].discovery_exhausted is True


async def test_stale_pages_advance_to_next_query_then_exhaust() -> None:
    current_job = job(business_types=["custom alpha", "custom beta"])
    candidates = FakeCandidates({"one"})
    pages = FakeProvider(
        [
            DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")]),
            DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")]),
        ]
    )
    discovery = service(pages, FakeJobs(), candidates, stale_threshold=1)

    first = await discovery.discover_next_page(current_job.id, "43001")
    second = await discovery.discover_next_page(current_job.id, "43001")

    assert first.exhausted is False
    assert pages.requests[1].query == "custom beta in 43001"
    assert pages.requests[1].page == 1
    assert second.exhausted is True


async def test_three_stale_pages_stop_only_after_third_when_ll_exists() -> None:
    current_job = job()
    current_job.zip_state.root["43001"] = ZipProgress(
        zip_code="43001",
        discovery_location_bias="@40,-82,14z",
    )
    candidates = FakeCandidates({"one"})
    pages = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=page_number,
                location_bias="@40,-82,14z",
                businesses=[place("one")],
            )
            for page_number in (1, 2, 3)
        ]
    )
    discovery = service(pages, FakeJobs(), candidates, stale_threshold=3)
    outcomes = [await discovery.discover_next_page(current_job.id, "43001") for _ in range(3)]
    assert [outcome.exhausted for outcome in outcomes] == [False, False, True]
    assert [request.page for request in pages.requests] == [1, 2, 3]


async def test_page_wave_requests_one_page_per_zip_in_fair_order() -> None:
    current_job = job()
    provider = FakeProvider(
        [
            DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")]),
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place("two", "45001")],
            ),
        ]
    )

    outcomes = await service(provider, FakeJobs(), FakeCandidates()).discover_page_wave(
        current_job.id, ["43001", "45001", "43001"]
    )

    assert [value.zip_code for value in provider.requests] == ["43001", "45001"]
    assert [value.new_candidates for value in outcomes] == [1, 1]


async def test_restart_continues_persisted_page_and_location_bias() -> None:
    current_job = job()
    current_job.zip_state.root["43001"] = ZipProgress(
        zip_code="43001",
        discovery_next_page=4,
        discovery_location_bias="@40,-82,14z",
    )
    provider = FakeProvider(
        [DiscoveryPage(provider="serper_maps", page=4, businesses=[place("four")])]
    )

    await service(provider, FakeJobs(), FakeCandidates()).discover_next_page(
        current_job.id, "43001"
    )

    assert provider.requests[0].page == 4
    assert provider.requests[0].location_bias == "@40,-82,14z"


async def test_concurrent_database_duplicate_is_not_counted_as_new() -> None:
    current_job = job()
    provider = FakeProvider(
        [DiscoveryPage(provider="serper_maps", page=1, businesses=[place("raced")])]
    )

    outcome = await service(provider, FakeJobs(), RaceCandidates()).discover_next_page(
        current_job.id, "43001"
    )

    assert outcome.new_candidates == 0
    assert current_job.zip_state.root["43001"].discovery_stale_pages == 0


async def test_page_wave_isolates_provider_failure_to_its_zip() -> None:
    class PartiallyFailingProvider(FakeProvider):
        async def search(
            self,
            request: DiscoveryRequest,
            recorder: ProviderRequestRecorder,
        ) -> DiscoveryPage:
            if request.zip_code == "43001":
                raise TransientDiscoveryProviderError("temporary")
            return await super().search(request, recorder)

    current_job = job()
    provider = PartiallyFailingProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place("two", "45001")],
            )
        ]
    )

    outcomes = await service(provider, FakeJobs(), FakeCandidates()).discover_page_wave(
        current_job.id, ["43001", "45001"]
    )

    assert [value.zip_code for value in outcomes] == ["45001"]
    assert current_job.zip_state.root["43001"].discovery_last_error == (
        "TransientDiscoveryProviderError"
    )
    assert current_job.zip_state.root["45001"].discovered_count == 1


@pytest.mark.asyncio
async def test_page_wave_commits_paid_success_before_error_recording_failure() -> None:
    class PartiallyFailingProvider(FakeProvider):
        async def search(
            self,
            request: DiscoveryRequest,
            recorder: ProviderRequestRecorder,
        ) -> DiscoveryPage:
            if request.zip_code == "43001":
                raise TransientDiscoveryProviderError("temporary")
            return await super().search(request, recorder)

    class ErrorRecordingFailsJobs(FakeJobs):
        async def update_zip_progress(
            self,
            job_id: UUID,
            progress: ZipProgress,
            **expected,
        ) -> bool:
            if progress.zip_code == "43001" and progress.discovery_last_error is not None:
                raise TimeoutError("database unavailable")
            return await super().update_zip_progress(job_id, progress, **expected)

    current_job = job()
    provider = PartiallyFailingProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place("two", "45001")],
            )
        ]
    )
    candidates = FakeCandidates()

    with pytest.raises(DiscoveryTransactionError) as captured:
        await service(
            provider,
            ErrorRecordingFailsJobs(),
            candidates,
        ).discover_page_wave(current_job.id, ["43001", "45001"])

    assert captured.value.discovery_committed is True
    assert [value.provider_place_id for value in candidates.created] == ["two"]
    assert current_job.zip_state.root["45001"].discovery_next_page == 2


async def test_cancelled_job_starts_no_additional_serper_request() -> None:
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place("one")],
            )
        ]
    )
    jobs = FakeJobs()
    jobs.running = False

    current_job = job()
    current_job.status = JobStatus.CANCELLED.value
    outcomes = await service(provider, jobs, FakeCandidates()).discover_page_wave(
        current_job.id, ["43001"]
    )

    assert outcomes == []
    assert provider.requests == []


@pytest.mark.asyncio
async def test_legacy_shared_session_failure_message_is_reproduced_deterministically() -> None:
    class SharedSessionGate:
        active = False

        async def scalar(self) -> bool:
            if self.active:
                raise InvalidRequestError(
                    "This session is provisioning a new connection; concurrent operations "
                    "are not permitted"
                )
            self.active = True
            await asyncio.sleep(0)
            self.active = False
            return True

    shared = SharedSessionGate()
    results = await asyncio.gather(shared.scalar(), shared.scalar(), return_exceptions=True)

    failure = next(value for value in results if isinstance(value, InvalidRequestError))
    assert str(failure) == (
        "This session is provisioning a new connection; concurrent operations are not permitted"
    )


@pytest.mark.asyncio
async def test_page_wave_does_not_repeat_the_just_loaded_job_status_read() -> None:
    current_job = job()
    provider = FakeProvider(
        [
            DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")]),
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                businesses=[place("two", "45001")],
            ),
        ]
    )
    jobs = FakeJobs()
    candidates = FakeCandidates()
    factory = SessionFactory()
    read_session_ids: list[int] = []

    class BoundJobs:
        def __init__(self, session: FakeSession) -> None:
            self.session = session

        async def require(self, job_id: UUID) -> Job:
            return await jobs.require(job_id)

        async def is_running(self, job_id: UUID) -> bool:
            read_session_ids.append(id(self.session))
            await asyncio.sleep(0)
            return await jobs.is_running(job_id)

        async def update_zip_progress(self, job_id, progress, **expected):
            return await jobs.update_zip_progress(job_id, progress, **expected)

    discovery = DiscoveryService(
        provider,
        factory,  # type: ignore[arg-type]
        lambda job_id: NoopRecorder(),
        max_page_depth=10,
        stale_page_threshold=3,
        job_repository_factory=BoundJobs,  # type: ignore[arg-type]
        candidate_repository_factory=lambda session: candidates,  # type: ignore[arg-type]
    )

    await discovery.discover_page_wave(current_job.id, ["43001", "45001"])

    assert read_session_ids == []


@pytest.mark.asyncio
async def test_one_zip_page_commit_survives_post_commit_logging_and_advances_to_page_two(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current_job = Job(
        id=JOB_ID,
        correlation_id="production-regression",
        request_source=RequestSource.STRUCTURED_API.value,
        requested_total=1,
        business_types=[],
        exclusions=[],
        requested_zip_codes=["43085"],
        zip_state=ZipState({"43085": ZipProgress(zip_code="43085")}),
        status=JobStatus.RUNNING.value,
        serper_request_count=1,
    )
    JOBS[current_job.id] = current_job
    page_one_businesses = [
        place("one", "43085").model_copy(update={"latitude": 40.10, "longitude": -83.02}),
        place("two", "43085").model_copy(update={"latitude": 40.12, "longitude": -83.00}),
    ]
    page_one_businesses.extend(place(f"wrong-{index}", "43001") for index in range(18))
    provider = FakeProvider(
        [
            DiscoveryPage(
                provider="serper_maps",
                page=1,
                location_bias="@40.11,-83.01,14z",
                businesses=page_one_businesses,
            ),
            DiscoveryPage(provider="serper_maps", page=2),
        ]
    )
    jobs = FakeJobs()
    candidates = FakeCandidates()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.discovery.logger.info",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("logging unavailable")),
    )
    discovery = service(provider, jobs, candidates)

    first = await discovery.discover_next_page(current_job.id, "43085")
    second = await discovery.discover_next_page(current_job.id, "43085")

    assert first.results_received == 20
    assert first.new_candidates == 20
    assert second.page == 2
    assert [request.page for request in provider.requests] == [1, 2]
    assert len(candidates.created) == 20
    assert {candidate.zip_code for candidate in candidates.created} == {"43085"}
    assert current_job.zip_state.root["43085"].discovery_next_page == 3
    assert current_job.zip_state.root["43085"].serper_pages_requested == 2
    assert current_job.status == JobStatus.RUNNING.value


@pytest.mark.asyncio
async def test_same_page_persistence_is_idempotent_after_commit() -> None:
    current_job = job()
    page = DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")])
    provider = FakeProvider([page])
    jobs = FakeJobs()
    candidates = FakeCandidates()
    discovery = service(provider, jobs, candidates)
    prepared = current_job.zip_state.root["43001"]

    await discovery.discover_next_page(current_job.id, "43001")
    await discovery._persist_page(
        current_job.id,
        prepared,
        discovery._planner.plan(
            ScrapeRequest(target_leads=1, zip_codes=["43001", "45001"]),
            "43001",
        )[0],
        page,
    )

    progress = current_job.zip_state.root["43001"]
    assert len(candidates.created) == 1
    assert progress.discovery_next_page == 2
    assert progress.serper_pages_requested == 1


@pytest.mark.asyncio
async def test_persistence_failure_rolls_back_before_zip_progress_advances() -> None:
    current_job = job()
    provider = FakeProvider(
        [DiscoveryPage(provider="serper_maps", page=1, businesses=[place("one")])]
    )
    jobs = FakeJobs()
    factory = SessionFactory()

    class FailingCandidates(FakeCandidates):
        async def create_discovered_batch(
            self, values: list[CandidateCreate]
        ) -> CandidateBatchCreateResult:
            raise TimeoutError("database unavailable")

    discovery = DiscoveryService(
        provider,
        factory,  # type: ignore[arg-type]
        lambda job_id: NoopRecorder(),
        max_page_depth=10,
        stale_page_threshold=3,
        job_repository_factory=lambda session: jobs,  # type: ignore[arg-type]
        candidate_repository_factory=lambda session: FailingCandidates(),  # type: ignore[arg-type]
    )

    with pytest.raises(DiscoveryTransactionError, match="discovery transaction failed") as captured:
        await discovery.discover_next_page(current_job.id, "43001")

    assert isinstance(captured.value.cause, TimeoutError)
    assert factory.rollbacks == 1
    assert current_job.zip_state.root["43001"].discovery_next_page == 1
    assert jobs.updates == []
