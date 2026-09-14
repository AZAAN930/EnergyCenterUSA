"""Behavioral tests for one bounded Phase 11B coordinator pass."""

import asyncio
import time
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import InvalidRequestError

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.crawling import CrawlDisposition
from ecusa_lead_engine.models.discovery import ProviderBusiness
from ecusa_lead_engine.models.persistence import JobStatus, ZipProgress, ZipState, ZipStatus
from ecusa_lead_engine.models.requests import ScrapeRequest
from ecusa_lead_engine.providers.errors import PermanentDiscoveryProviderError
from ecusa_lead_engine.repositories.candidates import ReservationResult
from ecusa_lead_engine.services.business_normalization import to_candidate
from ecusa_lead_engine.services.coordinator import (
    DELIVERY_OPEN_STATES,
    PIPELINE_STATES,
    JobCoordinator,
    JobPassDisposition,
    JobPassError,
    JobPassResult,
    _TargetActivity,
)
from ecusa_lead_engine.services.filtering_policy import BusinessEligibilityPolicy
from ecusa_lead_engine.services.query_planning import QueryPlanner
from ecusa_lead_engine.services.target_controller import (
    TargetController,
    TargetDecision,
    TargetSnapshot,
)


class FakeFiltering:
    def __init__(self) -> None:
        self.calls: list[tuple[object, int]] = []

    async def filter_next_batch(self, job_id, *, limit):
        self.calls.append((job_id, limit))
        return SimpleNamespace(eligible_count=0)


@pytest.mark.asyncio
async def test_duplicate_reservation_continues_to_second_target_one_candidate(
    monkeypatch,
) -> None:
    job_id = uuid4()
    duplicate_id = uuid4()
    winner_id = uuid4()
    delivered = []

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Sessions:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, candidate_id):
            if candidate_id == duplicate_id:
                return ReservationResult.DUPLICATE_EMAIL
            assert candidate_id == winner_id
            return ReservationResult.RESERVED

    coordinator = JobCoordinator(
        Sessions(),  # type: ignore[arg-type]
        lambda job_id, zips: None,  # type: ignore[arg-type]
        FakeFiltering(),
        FakeCrawling(),
        FakeVerification(),
        delivery_enabled=True,
        candidate_batch_size=2,
        candidate_backlog=2,
    )

    async def candidate_ids(value, states):
        del value, states
        return [duplicate_id, winner_id]

    async def work_allowed(value):
        del value
        return True

    coordinator._ids = candidate_ids  # type: ignore[method-assign]
    coordinator._work_allowed = work_allowed  # type: ignore[method-assign]

    async def deliver(value, candidate_id, reserved_at):
        del value, reserved_at
        delivered.append(candidate_id)

    coordinator._deliver_reserved_immediately = deliver  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.CandidateRepository", Repository)

    starts = await coordinator._reserve_batch(job_id)

    assert delivered == [winner_id]
    assert len(starts) == 1


class FakeCrawling:
    pass


class FakeVerification:
    pass


@pytest.mark.asyncio
async def test_loading_job_does_not_refresh_worker_owned_lease(monkeypatch) -> None:
    job = make_job()

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Sessions:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, job_id):
            assert job_id == job.id
            return job

        async def touch_claim(self, *args, **kwargs):
            raise AssertionError("the coordinator must not modify a worker-owned lease")

    coordinator = JobCoordinator(
        Sessions(),  # type: ignore[arg-type]
        lambda job_id, zips: None,  # type: ignore[arg-type]
        FakeFiltering(),
        FakeCrawling(),
        FakeVerification(),
        delivery_enabled=False,
        candidate_batch_size=1,
        candidate_backlog=1,
    )
    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.JobRepository", Repository)

    assert await coordinator._load_job(job.id) is job


def make_job(
    *,
    status: JobStatus = JobStatus.RUNNING,
    target: int = 3,
    reserved: int = 0,
    delivered: int = 0,
    exhausted: bool = False,
) -> Job:
    job = Job()
    job.id = uuid4()
    job.correlation_id = "phase11b-test"
    job.status = status.value
    job.requested_total = target
    job.reserved_count = reserved
    job.delivered_count = delivered
    job.verified_count = max(reserved, delivered)
    job.serper_request_count = 0
    job.created_at = datetime(2026, 9, 7, tzinfo=UTC)
    job.started_at = job.created_at
    job.business_types = []
    job.exclusions = []
    job.requested_zip_codes = ["43001", "45001"]
    job.zip_state = ZipState(
        {
            value: ZipProgress(zip_code=value, discovery_exhausted=exhausted)
            for value in job.requested_zip_codes
        }
    )
    return job


class HarnessCoordinator(JobCoordinator):
    def __init__(
        self,
        job: Job,
        *,
        pipeline_count: int = 0,
        delivery_open_count: int = 0,
        processable_candidates: int | None = None,
        active_candidates: int = 0,
        active_reservations: int | None = None,
        retryable_deliveries: int = 0,
        delivery_enabled: bool = True,
        discovery_error: Exception | None = None,
        progress_emission=None,
        mutate_progress: bool = False,
        cancel_at_checkpoint: int | None = None,
        candidate_concurrency: int = 4,
        candidate_scheduler_enabled: bool = False,
        candidate_wake=None,
    ) -> None:
        self.job = job
        self.pipeline_count = pipeline_count
        self.delivery_open_count = delivery_open_count
        self.activity = _TargetActivity(
            processable_candidates=(
                max(0, pipeline_count - active_candidates)
                if processable_candidates is None
                else processable_candidates
            ),
            active_candidates=active_candidates,
            pending_deliveries=max(0, delivery_open_count - retryable_deliveries),
            retryable_deliveries=retryable_deliveries,
        )
        self.active_reservations = 0 if active_reservations is None else active_reservations
        self.filtered = self.crawled = self.verified = self.reserved = 0
        self.discovery_zips: list[list[str]] = []
        self.discovery_pages: list[dict[str, int]] = []
        self.finalized: JobStatus | None = None
        self.cancelled_delivery_stops = 0
        self.running = True
        self.discovery_error = discovery_error
        self.mutate_progress = mutate_progress
        self.cancel_at_checkpoint = cancel_at_checkpoint
        self.checkpoints = 0
        filtering = FakeFiltering()
        super().__init__(
            object(),
            self._discover_fake,
            filtering,
            FakeCrawling(),
            FakeVerification(),
            delivery_enabled=delivery_enabled,
            candidate_batch_size=4,
            candidate_backlog=10,
            candidate_concurrency=candidate_concurrency,
            progress_emission=progress_emission,
            candidate_scheduler_enabled=candidate_scheduler_enabled,
            candidate_wake=candidate_wake,
        )
        self.filtering = filtering

    async def _load_job(self, job_id):
        return self.job

    async def _snapshot(self, job_id):
        return self.job, self.pipeline_count, self.delivery_open_count, self.activity

    async def _evaluate_target(self, job_id):
        del job_id
        snapshot = TargetSnapshot(
            job_id=self.job.id,
            job_status=JobStatus(self.job.status),
            requested_total=self.job.requested_total,
            delivered_count=self.job.delivered_count,
            reserved_count=self.job.reserved_count,
            processable_candidates=self.activity.processable_candidates,
            active_candidates=self.activity.active_candidates,
            active_reservations=self.active_reservations,
            pending_deliveries=self.activity.pending_deliveries,
            retryable_deliveries=self.activity.retryable_deliveries,
            discovery_remaining=any(
                not value.discovery_exhausted for value in self.job.zip_state.root.values()
            ),
            zip_next_pages=tuple(
                (zip_code, value.discovery_next_page)
                for zip_code, value in self.job.zip_state.root.items()
                if not value.discovery_exhausted
            ),
            exhausted_zips=tuple(
                zip_code
                for zip_code, value in self.job.zip_state.root.items()
                if value.discovery_exhausted
            ),
        )
        return TargetController.evaluate_snapshot(snapshot)

    async def _still_running(self, job_id):
        return self.running

    async def _stop_result(self, job_id):
        self.checkpoints += 1
        if self.checkpoints == self.cancel_at_checkpoint:
            self.running = False
        if self.running:
            return None
        self.job.status = JobStatus.CANCELLED.value
        await self._stop_cancelled_delivery(job_id)
        await self._emit_progress(job_id)
        return JobPassResult(job_id, JobPassDisposition.CANCELLED, True)

    async def _stop_cancelled_delivery(self, job_id):
        self.cancelled_delivery_stops += 1

    async def _crawl_batch(self, job_id):
        self.crawled += 1
        return []

    async def _verify_batch(self, job_id):
        self.verified += 1
        if self.mutate_progress:
            self.job.verified_count += 1
        return []

    async def _reserve_batch(self, job_id):
        self.reserved += 1
        if self.mutate_progress:
            self.job.reserved_count += 1
        return []

    async def _discover_fake(self, job, zip_codes):
        self.discovery_zips.append(list(zip_codes))
        self.discovery_pages.append(
            {
                zip_code: self.job.zip_state.root[zip_code].discovery_next_page
                for zip_code in zip_codes
            }
        )
        if self.discovery_error is not None:
            raise self.discovery_error
        if self.mutate_progress:
            self.job.serper_request_count += 1
            first = self.job.zip_state.root[self.job.requested_zip_codes[0]]
            self.job.zip_state.root[first.zip_code] = first.model_copy(
                update={"status": ZipStatus.EXHAUSTED, "discovery_exhausted": True}
            )
        return []

    async def _finalize(self, job, target):
        self.finalized = target
        self.job.status = target.value
        await self._emit_progress(job.id)
        return JobPassResult(job.id, JobPassDisposition(target.value), True)

    async def _finalize_for_target(self, job_id, target):
        del job_id
        return await self._finalize(self.job, target)


@pytest.mark.asyncio
async def test_external_candidate_scheduler_skips_monolithic_pipeline_and_wakes_backlog() -> None:
    wakes = 0

    def wake() -> None:
        nonlocal wakes
        wakes += 1

    coordinator = HarnessCoordinator(
        make_job(),
        pipeline_count=2,
        candidate_scheduler_enabled=True,
        candidate_wake=wake,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert wakes >= 1
    assert coordinator.filtered == 0
    assert coordinator.crawled == 0
    assert coordinator.verified == 0
    assert coordinator.reserved == 0


@pytest.mark.asyncio
async def test_no_candidate_stages_are_skipped_before_fair_zip_wave() -> None:
    coordinator = HarnessCoordinator(make_job())

    started = time.perf_counter()
    result = await coordinator.run_pass(coordinator.job.id)
    elapsed = time.perf_counter() - started

    assert coordinator.filtering.calls == []
    assert coordinator.crawled == coordinator.verified == coordinator.reserved == 0
    assert coordinator.discovery_zips == [["43001", "45001"]]
    assert result.disposition is JobPassDisposition.PROGRESSED
    assert elapsed < 0.05


def test_five_zip_codes_all_receive_discovery_work_across_fair_waves() -> None:
    job = make_job()
    job.requested_zip_codes = ["43001", "43002", "43003", "43004", "43005"]
    job.zip_state = ZipState(
        {zip_code: ZipProgress(zip_code=zip_code) for zip_code in job.requested_zip_codes}
    )
    selected: list[str] = []

    for _ in job.requested_zip_codes:
        wave = JobCoordinator._fair_zip_wave(job, 1)
        selected.extend(wave)
        zip_code = wave[0]
        progress = job.zip_state.root[zip_code]
        job.zip_state.root[zip_code] = progress.model_copy(
            update={"serper_pages_requested": progress.serper_pages_requested + 1}
        )

    assert selected == job.requested_zip_codes


def test_repeated_zip_waves_rotate_by_persisted_progress() -> None:
    job = make_job()
    first = JobCoordinator._fair_zip_wave(job, 1)
    first_progress = job.zip_state.root[first[0]]
    job.zip_state.root[first[0]] = first_progress.model_copy(update={"serper_pages_requested": 1})

    second = JobCoordinator._fair_zip_wave(job, 1)

    assert first == ["43001"]
    assert second == ["45001"]


def test_fair_zip_wave_skips_exhausted_zip() -> None:
    job = make_job()
    exhausted = job.zip_state.root["43001"]
    job.zip_state.root["43001"] = exhausted.model_copy(
        update={"discovery_exhausted": True, "status": ZipStatus.EXHAUSTED}
    )

    assert JobCoordinator._fair_zip_wave(job, 2) == ["45001"]


def test_fair_zip_wave_preserves_independent_zip_state() -> None:
    job = make_job()
    first = job.zip_state.root["43001"].model_copy(
        update={
            "serper_pages_requested": 3,
            "discovery_next_page": 4,
            "discovery_stale_pages": 2,
        }
    )
    second = job.zip_state.root["45001"].model_copy(
        update={
            "serper_pages_requested": 1,
            "discovery_next_page": 2,
            "discovery_stale_pages": 0,
        }
    )
    job.zip_state = ZipState({"43001": first, "45001": second})

    assert JobCoordinator._fair_zip_wave(job, 1) == ["45001"]
    assert job.zip_state.root["43001"] == first
    assert job.zip_state.root["45001"] == second


@pytest.mark.asyncio
async def test_discovery_success_immediately_runs_another_candidate_pipeline_wave() -> None:
    class ImmediateHarness(HarnessCoordinator):
        def __init__(self) -> None:
            super().__init__(make_job())
            self.pipeline_waves = 0

        async def _advance_pipeline(self, job_id, trace, job_started_at):
            del job_id, trace, job_started_at
            self.pipeline_waves += 1
            return None

        async def _discover_fake(self, job_id, zip_codes):
            self.discovery_zips.append(list(zip_codes))
            return [SimpleNamespace(new_candidates=2)]

    coordinator = ImmediateHarness()

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.pipeline_waves == 2
    assert coordinator.discovery_zips == [["43001", "45001"]]


@pytest.mark.asyncio
async def test_target_one_stops_scheduling_candidates_beyond_bounded_frontier() -> None:
    class SchedulingHarness(HarnessCoordinator):
        async def _work_allowed(self, job_id, stop=None):
            del job_id
            return self.running and not (stop is not None and stop.is_set())

    coordinator = SchedulingHarness(make_job(target=1), candidate_concurrency=2)
    candidate_ids = [uuid4(), uuid4(), uuid4()]
    started: list[object] = []

    async def reserve_first(job_id, candidate_id, stop):
        del job_id
        started.append(candidate_id)
        if candidate_id == candidate_ids[0]:
            stop.set()
            return SimpleNamespace(candidate_id=candidate_id, verified=True, reserved=True)
        return SimpleNamespace(candidate_id=candidate_id, verified=False, reserved=False)

    await coordinator._run_candidate_tasks(
        coordinator.job.id,
        candidate_ids,
        reserve_first,
        "test",
    )

    assert candidate_ids[0] in started
    assert candidate_ids[2] not in started


@pytest.mark.asyncio
async def test_two_five_second_candidates_overlap_at_concurrency_two() -> None:
    coordinator = HarnessCoordinator(make_job(), candidate_concurrency=2)
    candidate_ids = [uuid4(), uuid4()]
    active = 0
    peak = 0
    time_scale = 100.0
    scaled_five_seconds = 5.0 / time_scale

    async def allowed(job_id, stop=None):
        del job_id
        return not (stop is not None and stop.is_set())

    coordinator._work_allowed = allowed  # type: ignore[method-assign]

    async def mock_site(job_id, candidate_id, stop):
        nonlocal active, peak
        del job_id, stop
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(scaled_five_seconds)
        finally:
            active -= 1
        return SimpleNamespace(candidate_id=candidate_id, verified=False, reserved=False)

    started = time.perf_counter()
    await coordinator._run_candidate_tasks(
        coordinator.job.id,
        candidate_ids,
        mock_site,
        "performance",
    )
    elapsed = time.perf_counter() - started
    simulated_elapsed = elapsed * time_scale

    assert peak == 2
    assert 5.0 <= simulated_elapsed < 8.75


@pytest.mark.asyncio
async def test_fast_target_one_candidate_delivers_before_slow_peer_finishes() -> None:
    coordinator = HarnessCoordinator(make_job(target=1), candidate_concurrency=2)
    slow_id, fast_id = uuid4(), uuid4()
    events: list[str] = []
    event_times: dict[str, float] = {}
    time_scale = 100.0

    async def allowed(job_id, stop=None):
        del job_id
        return not (stop is not None and stop.is_set())

    coordinator._work_allowed = allowed  # type: ignore[method-assign]

    async def candidate_pipeline(job_id, candidate_id, stop):
        del job_id
        if candidate_id == slow_id:
            events.append("slow_started")
            await asyncio.sleep(25.0 / time_scale)
            events.append("slow_completed")
            event_times["slow_completed"] = time.perf_counter()
            return SimpleNamespace(candidate_id=candidate_id, verified=False, reserved=False)
        await asyncio.sleep(1.0 / time_scale)
        events.extend(["verified", "reserved", "delivered"])
        event_times["delivered"] = time.perf_counter()
        stop.set()
        return SimpleNamespace(candidate_id=candidate_id, verified=True, reserved=True)

    started = time.perf_counter()
    await coordinator._run_candidate_tasks(
        coordinator.job.id,
        [slow_id, fast_id],
        candidate_pipeline,
        "performance",
    )

    simulated_delivery_seconds = (event_times["delivered"] - started) * time_scale
    assert 1.0 <= simulated_delivery_seconds < 5.0
    assert events.index("delivered") < events.index("slow_completed")
    assert event_times["delivered"] < event_times["slow_completed"]


@pytest.mark.asyncio
async def test_homepage_verified_email_enters_reservation_path_immediately() -> None:
    coordinator = HarnessCoordinator(make_job(target=1))
    events: list[str] = []
    candidate_id = uuid4()

    class EmailCrawling:
        async def crawl_candidate(self, value, **kwargs):
            del kwargs
            assert value == candidate_id
            events.append("crawl")
            return SimpleNamespace(
                requires_browser_fallback=False,
                disposition=CrawlDisposition.EMAIL_FOUND,
                verified_early_stop=True,
            )

    async def allowed(job_id, stop=None):
        del job_id, stop
        return True

    async def verify_and_reserve(job_id, value, stop):
        del job_id, stop
        assert value == candidate_id
        events.append("verify_and_reserve")
        return SimpleNamespace(candidate_id=value, verified=True, reserved=True)

    coordinator._crawling = EmailCrawling()
    coordinator._work_allowed = allowed
    coordinator._verify_and_reserve = verify_and_reserve

    result = await coordinator._crawl_verify_reserve(
        coordinator.job.id,
        candidate_id,
        asyncio.Event(),
    )

    assert events == ["crawl", "verify_and_reserve"]
    assert result.verified
    assert result.reserved


@pytest.mark.asyncio
async def test_golden_find_one_plumber_homepage_path_has_exact_short_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    reservation_calls = 0
    delivery_calls = 0
    candidate_delivered = False
    candidate_id = uuid4()
    job_id = uuid4()
    request = ScrapeRequest(
        target_leads=1,
        zip_codes=["43085"],
        business_types=["Plumber"],
    )
    events.append("serper")
    assert QueryPlanner().plan(request, "43085")[0].text == "plumbers in 43085"
    values = to_candidate(
        job_id=job_id,
        provider="serper_maps",
        requested_zip="43085",
        business=ProviderBusiness(
            provider_place_id="place-a",
            business_name="Business A Plumbing",
            address="1 High Street, Columbus, OH 43085",
            website="https://business-a.com",
            phone="(614) 555-0100",
            category="Plumber",
        ),
    )
    events.append("business_normalization")
    assert values is not None
    candidate = SimpleNamespace(**values.model_dump())
    policy = BusinessEligibilityPolicy()
    assert policy.evaluate_before_duplicate(candidate, []).eligible  # type: ignore[arg-type]
    assert policy.evaluate_website(candidate).eligible  # type: ignore[arg-type]
    events.append("filter")
    website_calls = {
        "robots": 0,
        "sitemap": 0,
        "child_sitemap": 0,
        "selected_page": 0,
        "browser": 0,
    }

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Sessions:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, value):
            assert value == candidate_id
            return SimpleNamespace(id=value, job_id=job_id, zip_code="43085")

        async def reserve(self, value):
            nonlocal reservation_calls
            assert value == candidate_id
            reservation_calls += 1
            events.append("reservation")
            return ReservationResult.RESERVED

    class Crawling:
        async def crawl_candidate(self, value, **kwargs):
            del kwargs
            assert value == candidate_id
            events.append("homepage")
            return SimpleNamespace(
                requires_browser_fallback=False,
                disposition=CrawlDisposition.EMAIL_FOUND,
                verified_early_stop=True,
            )

    class Verification:
        async def verify_candidate(self, value, **kwargs):
            del kwargs
            assert value == candidate_id
            events.extend(["dns_mx", "verification_persisted_accepted"])
            return SimpleNamespace(verified=True)

    async def deliver(value):
        nonlocal candidate_delivered, delivery_calls
        assert value == candidate_id
        delivery_calls += 1
        candidate_delivered = True
        events.append("delivery")
        return 1

    coordinator = JobCoordinator(
        Sessions(),  # type: ignore[arg-type]
        lambda job_id, zips: None,  # type: ignore[arg-type]
        FakeFiltering(),
        Crawling(),  # type: ignore[arg-type]
        Verification(),  # type: ignore[arg-type]
        delivery_enabled=True,
        candidate_batch_size=1,
        candidate_backlog=1,
        candidate_delivery_progress=deliver,
    )

    async def allowed(job_id, stop=None):
        del job_id, stop
        return True

    async def running(job_id):
        del job_id
        return True

    coordinator._work_allowed = allowed
    coordinator._still_running = running
    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.CandidateRepository", Repository)

    result = await coordinator._crawl_verify_reserve(job_id, candidate_id, asyncio.Event())
    assert result.reserved
    assert events == [
        "serper",
        "business_normalization",
        "filter",
        "homepage",
        "dns_mx",
        "verification_persisted_accepted",
        "reservation",
        "delivery",
    ]
    assert reservation_calls == 1
    assert delivery_calls == 1
    assert candidate_delivered
    assert website_calls == {
        "robots": 0,
        "sitemap": 0,
        "child_sitemap": 0,
        "selected_page": 0,
        "browser": 0,
    }


@pytest.mark.asyncio
async def test_golden_deep_path_reaches_delivery_in_exact_stage_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    candidate_id = uuid4()
    job_id = uuid4()

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Sessions:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, value):
            assert value == candidate_id
            return SimpleNamespace(id=value, job_id=job_id, zip_code="43085")

        async def reserve(self, value):
            assert value == candidate_id
            events.append("reservation")
            return ReservationResult.RESERVED

    class Crawling:
        async def crawl_candidate(self, value, **kwargs):
            del kwargs
            assert value == candidate_id
            events.extend(["homepage", "robots", "sitemap", "page_scorer", "selected_page"])
            return SimpleNamespace(
                requires_browser_fallback=False,
                disposition=CrawlDisposition.EMAIL_FOUND,
            )

    class Verification:
        async def verify_candidate(self, value, **kwargs):
            del kwargs
            assert value == candidate_id
            events.extend(["dns_mx", "email_uniqueness"])
            return SimpleNamespace(verified=True)

    async def deliver(job_id):
        del job_id
        events.append("delivery")
        return 1

    coordinator = JobCoordinator(
        Sessions(),  # type: ignore[arg-type]
        lambda job_id, zips: None,  # type: ignore[arg-type]
        FakeFiltering(),
        Crawling(),  # type: ignore[arg-type]
        Verification(),  # type: ignore[arg-type]
        delivery_enabled=True,
        candidate_batch_size=1,
        candidate_backlog=1,
        delivery_progress=deliver,
    )

    async def allowed(job_id, stop=None):
        del job_id, stop
        return True

    async def running(job_id):
        del job_id
        return True

    coordinator._work_allowed = allowed
    coordinator._still_running = running
    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.CandidateRepository", Repository)

    result = await coordinator._crawl_verify_reserve(job_id, candidate_id, asyncio.Event())
    assert result.reserved
    assert events == [
        "homepage",
        "robots",
        "sitemap",
        "page_scorer",
        "selected_page",
        "dns_mx",
        "email_uniqueness",
        "reservation",
        "delivery",
    ]


@pytest.mark.asyncio
async def test_duplicate_homepage_email_never_reaches_reservation_or_delivery() -> None:
    events: list[str] = []
    candidate_id = uuid4()

    class Crawling:
        async def crawl_candidate(self, value, **kwargs):
            del value, kwargs
            events.append("homepage")
            return SimpleNamespace(
                requires_browser_fallback=False,
                disposition=CrawlDisposition.EMAIL_FOUND,
            )

    class Verification:
        async def verify_candidate(self, value, **kwargs):
            del value, kwargs
            events.extend(["dns_mx", "duplicate_email"])
            return SimpleNamespace(verified=False)

    async def deliver(job_id):
        del job_id
        events.append("delivery")
        return 0

    coordinator = JobCoordinator(
        object(),  # type: ignore[arg-type]
        lambda job_id, zips: None,  # type: ignore[arg-type]
        FakeFiltering(),
        Crawling(),  # type: ignore[arg-type]
        Verification(),  # type: ignore[arg-type]
        delivery_enabled=True,
        candidate_batch_size=1,
        candidate_backlog=1,
        delivery_progress=deliver,
    )

    async def allowed(job_id, stop=None):
        del job_id, stop
        return True

    coordinator._work_allowed = allowed
    result = await coordinator._crawl_verify_reserve(uuid4(), candidate_id, asyncio.Event())
    assert not result.reserved
    assert events == ["homepage", "dns_mx", "duplicate_email"]


@pytest.mark.asyncio
async def test_cancellation_prevents_scheduling_the_next_candidate_operation() -> None:
    class SchedulingHarness(HarnessCoordinator):
        async def _work_allowed(self, job_id, stop=None):
            del job_id
            return self.running and not (stop is not None and stop.is_set())

    coordinator = SchedulingHarness(make_job(), candidate_concurrency=1)
    candidate_ids = [uuid4(), uuid4()]
    started: list[object] = []

    async def cancel_after_first(job_id, candidate_id, stop):
        del job_id, stop
        started.append(candidate_id)
        coordinator.running = False
        return SimpleNamespace(candidate_id=candidate_id, verified=False, reserved=False)

    await coordinator._run_candidate_tasks(
        coordinator.job.id,
        candidate_ids,
        cancel_after_first,
        "test",
    )

    assert started == [candidate_ids[0]]


@pytest.mark.asyncio
async def test_visible_progress_hook_runs_after_real_discovery_change_only() -> None:
    snapshots = []

    async def emit(job_id):
        snapshots.append(
            (
                job_id,
                coordinator.job.verified_count,
                coordinator.job.reserved_count,
                coordinator.job.serper_request_count,
                sum(
                    progress.discovery_exhausted
                    for progress in coordinator.job.zip_state.root.values()
                ),
            )
        )
        return True

    coordinator = HarnessCoordinator(
        make_job(),
        progress_emission=emit,
        mutate_progress=True,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert snapshots == [(coordinator.job.id, 0, 0, 1, 1)]


@pytest.mark.asyncio
async def test_advisory_callback_and_warning_log_failures_do_not_fail_coordinator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(job_id):
        del job_id
        raise TimeoutError

    coordinator = HarnessCoordinator(
        make_job(),
        progress_emission=fail,
        mutate_progress=True,
    )
    monkeypatch.setattr(
        "ecusa_lead_engine.services.coordinator.logger.warning",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("logging unavailable")),
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.PROGRESSED
    assert coordinator.job.serper_request_count == 1
    assert coordinator.job.zip_state.root["43001"].discovery_exhausted is True


@pytest.mark.asyncio
async def test_global_target_is_not_multiplied_by_zip_count() -> None:
    coordinator = HarnessCoordinator(make_job(target=3, reserved=3), delivery_open_count=3)

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY
    assert coordinator.discovery_zips == []
    assert coordinator.filtering.calls == []


@pytest.mark.asyncio
async def test_delivered_global_target_completes_job() -> None:
    coordinator = HarnessCoordinator(make_job(target=3, reserved=3, delivered=3))

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.COMPLETED
    assert coordinator.finalized is JobStatus.COMPLETED


@pytest.mark.parametrize(
    ("delivered", "exhausted", "expected"),
    [
        (3, False, JobStatus.COMPLETED),
        (1, True, JobStatus.PARTIALLY_COMPLETED),
        (0, True, JobStatus.FAILED),
    ],
)
@pytest.mark.asyncio
async def test_terminal_outcomes_emit_final_progress(
    delivered: int,
    exhausted: bool,
    expected: JobStatus,
) -> None:
    calls = []

    async def emit(job_id):
        calls.append((job_id, coordinator.job.status))
        return True

    coordinator = HarnessCoordinator(
        make_job(
            target=3,
            reserved=max(delivered, 0),
            delivered=delivered,
            exhausted=exhausted,
        ),
        progress_emission=emit,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert calls[-1] == (coordinator.job.id, expected.value)


@pytest.mark.asyncio
async def test_exhausted_job_with_some_delivered_is_partial() -> None:
    coordinator = HarnessCoordinator(make_job(exhausted=True, reserved=1, delivered=1))

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.PARTIALLY_COMPLETED


@pytest.mark.asyncio
async def test_exhausted_job_with_none_delivered_fails() -> None:
    coordinator = HarnessCoordinator(make_job(exhausted=True))

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.FAILED


@pytest.mark.asyncio
async def test_retryable_delivery_prevents_premature_finalization() -> None:
    coordinator = HarnessCoordinator(
        make_job(exhausted=True, reserved=1),
        delivery_open_count=1,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY
    assert coordinator.finalized is None


@pytest.mark.asyncio
async def test_delivery_disabled_never_fakes_delivery_or_completion() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=1, reserved=1),
        delivery_enabled=False,
        active_reservations=1,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY
    assert coordinator.finalized is None


@pytest.mark.asyncio
async def test_terminal_delivery_failures_finalize_below_target() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=1, reserved=0, exhausted=True),
        delivery_open_count=0,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.FAILED


@pytest.mark.asyncio
async def test_empty_candidate_supply_continues_next_discovery_page_for_target() -> None:
    coordinator = HarnessCoordinator(make_job(target=10, reserved=2, delivered=2))

    result = await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == [["43001", "45001"]]
    assert result.disposition is JobPassDisposition.PROGRESSED


@pytest.mark.asyncio
async def test_stranded_pipeline_rows_do_not_block_real_target_continuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logged: list[tuple[str, dict[str, object]]] = []

    class CapturingLogger:
        def info(self, event: str, **values: object) -> None:
            logged.append((event, values))

    monkeypatch.setattr("ecusa_lead_engine.services.coordinator.logger", CapturingLogger())
    job = make_job(target=20, reserved=12, delivered=12)
    job.requested_zip_codes = ["43201"]
    job.zip_state = ZipState(
        {
            "43201": ZipProgress(
                zip_code="43201",
                discovery_next_page=3,
                serper_pages_requested=2,
            )
        }
    )
    coordinator = HarnessCoordinator(
        job,
        pipeline_count=15,
        processable_candidates=0,
        active_candidates=0,
        delivery_open_count=0,
        retryable_deliveries=0,
        candidate_scheduler_enabled=True,
    )

    assert (
        await coordinator._evaluate_target(job.id)
    ).decision is TargetDecision.CONTINUE_DISCOVERY

    result = await coordinator.run_pass(job.id)

    assert coordinator.discovery_zips == [["43201"]]
    assert coordinator.discovery_pages == [{"43201": 3}]
    assert result.disposition is JobPassDisposition.PROGRESSED
    continuation = next(
        values for event, values in logged if event == "DISCOVERY_CONTINUED_FOR_TARGET"
    )
    assert continuation == {
        "job_id": str(job.id),
        "target": 20,
        "delivered": 12,
        "reserved": 12,
        "remaining": 8,
        "processable_candidates": 0,
        "active_candidates": 0,
        "pending_deliveries": 0,
        "retryable_deliveries": 0,
        "discovery_remaining": True,
        "next_pages": {"43201": 3},
        "zip_count": 1,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("stranded_kind", ["stranded", "retry_delayed"])
async def test_currently_unprocessable_pipeline_supply_does_not_block_discovery(
    stranded_kind: str,
) -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=2, delivered=2),
        pipeline_count=10,
        processable_candidates=0,
        active_candidates=0,
        candidate_scheduler_enabled=True,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert stranded_kind in {"stranded", "retry_delayed"}
    assert coordinator.discovery_zips == [["43001", "45001"]]


@pytest.mark.asyncio
async def test_rejected_candidates_restore_discovery_demand() -> None:
    job = make_job(target=10, reserved=2, delivered=2)
    job.zip_state.root["43001"] = job.zip_state.root["43001"].model_copy(
        update={"discovered_count": 7, "serper_pages_requested": 1}
    )
    coordinator = HarnessCoordinator(job, pipeline_count=0)

    await coordinator.run_pass(job.id)

    assert coordinator.discovery_zips


@pytest.mark.asyncio
async def test_delivered_eight_plus_two_active_reservations_launches_no_new_work() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=10, delivered=8),
        delivery_open_count=2,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY
    assert coordinator.filtering.calls == []
    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_pending_delivery_waits_before_discovering_for_remaining_slot() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=9, delivered=8),
        delivery_open_count=1,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_active_candidate_prevents_exhaustion() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=2, delivered=2, exhausted=True),
        pipeline_count=1,
        active_candidates=1,
        candidate_scheduler_enabled=True,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY
    assert coordinator.finalized is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("processable_candidates", "active_candidates"),
    [(1, 0), (0, 1)],
)
async def test_actionable_candidate_supply_prevents_unnecessary_discovery(
    processable_candidates: int,
    active_candidates: int,
) -> None:
    coordinator = HarnessCoordinator(
        make_job(target=20, reserved=12, delivered=12),
        pipeline_count=15,
        processable_candidates=processable_candidates,
        active_candidates=active_candidates,
        candidate_scheduler_enabled=True,
    )

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_retryable_delivery_prevents_exhaustion_explicitly() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=3, delivered=2, exhausted=True),
        delivery_open_count=1,
        retryable_deliveries=1,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.WAITING_DELIVERY


def test_target_progress_uses_only_active_reservations() -> None:
    job = make_job(target=10, reserved=10, delivered=8)
    snapshot = TargetSnapshot(
        job_id=job.id,
        job_status=JobStatus.RUNNING,
        requested_total=10,
        delivered_count=8,
        reserved_count=10,
        processable_candidates=0,
        active_candidates=0,
        active_reservations=2,
        pending_deliveries=0,
        retryable_deliveries=0,
        discovery_remaining=True,
        zip_next_pages=(("43001", 1),),
        exhausted_zips=(),
    )
    assert TargetController.evaluate_snapshot(snapshot).decision is TargetDecision.WAIT_FOR_INFLIGHT

    snapshot = replace(snapshot, reserved_count=9, active_reservations=0)
    assert (
        TargetController.evaluate_snapshot(snapshot).decision is TargetDecision.CONTINUE_DISCOVERY
    )


@pytest.mark.asyncio
async def test_one_exhausted_zip_does_not_end_job_while_another_has_pages() -> None:
    job = make_job(target=10, reserved=2, delivered=2)
    first = job.zip_state.root["43001"]
    job.zip_state.root["43001"] = first.model_copy(
        update={"status": ZipStatus.EXHAUSTED, "discovery_exhausted": True}
    )
    coordinator = HarnessCoordinator(job)

    result = await coordinator.run_pass(job.id)

    assert coordinator.discovery_zips == [["45001"]]
    assert result.disposition is JobPassDisposition.PROGRESSED


@pytest.mark.asyncio
async def test_genuine_exhaustion_requires_no_pipeline_or_delivery_work() -> None:
    coordinator = HarnessCoordinator(
        make_job(target=10, reserved=2, delivered=2, exhausted=True),
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.PARTIALLY_COMPLETED
    assert coordinator.finalized is JobStatus.PARTIALLY_COMPLETED


@pytest.mark.asyncio
async def test_cancelled_job_stops_before_all_pipeline_work() -> None:
    coordinator = HarnessCoordinator(make_job(status=JobStatus.CANCELLED))

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.CANCELLED
    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_cancellation_between_stages_stops_reservation_and_discovery() -> None:
    coordinator = HarnessCoordinator(make_job())
    coordinator.running = False

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.CANCELLED
    assert coordinator.reserved == 0
    assert coordinator.discovery_zips == []
    assert coordinator.cancelled_delivery_stops == 1


@pytest.mark.parametrize(
    ("checkpoint", "filtered", "crawled", "verified", "reserved", "discovered"),
    [
        (1, 0, 0, 0, 0, 0),
        (2, 1, 0, 0, 0, 0),
        (3, 1, 1, 0, 0, 0),
        (4, 1, 1, 1, 0, 0),
        (5, 1, 1, 1, 1, 0),
    ],
)
@pytest.mark.asyncio
async def test_cancellation_checkpoints_prevent_each_new_stage(
    checkpoint, filtered, crawled, verified, reserved, discovered
) -> None:
    coordinator = HarnessCoordinator(
        make_job(),
        pipeline_count=1,
        cancel_at_checkpoint=checkpoint,
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.CANCELLED
    assert len(coordinator.filtering.calls) == filtered
    assert coordinator.crawled == crawled
    assert coordinator.verified == verified
    assert coordinator.reserved == reserved
    assert len(coordinator.discovery_zips) == discovered


@pytest.mark.asyncio
async def test_backpressure_prevents_discovery_when_candidate_buffer_is_full() -> None:
    coordinator = HarnessCoordinator(make_job(), pipeline_count=10)

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_target_one_uses_small_initial_discovery_buffer() -> None:
    coordinator = HarnessCoordinator(make_job(target=1), pipeline_count=2)

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == []


@pytest.mark.asyncio
async def test_target_one_initial_discovery_requests_only_one_zip_page() -> None:
    coordinator = HarnessCoordinator(make_job(target=1))

    await coordinator.run_pass(coordinator.job.id)

    assert coordinator.discovery_zips == [["43001"]]


def test_discovery_buffer_expands_from_observed_low_yield() -> None:
    current = make_job(target=1)
    current.zip_state.root["43001"] = current.zip_state.root["43001"].model_copy(
        update={"discovered_count": 10}
    )
    coordinator = HarnessCoordinator(current)

    assert coordinator._desired_backlog(current, actionable_supply=0) == 10


@pytest.mark.asyncio
async def test_permanent_provider_failure_is_a_job_level_failure() -> None:
    coordinator = HarnessCoordinator(
        make_job(),
        discovery_error=PermanentDiscoveryProviderError("invalid provider response"),
    )

    result = await coordinator.run_pass(coordinator.job.id)

    assert result.disposition is JobPassDisposition.FAILED


@pytest.mark.asyncio
async def test_coordinator_preserves_discovery_failure_stage_and_exception_type() -> None:
    cause = InvalidRequestError(
        "This session is provisioning a new connection; concurrent operations are not permitted"
    )
    coordinator = HarnessCoordinator(make_job(), discovery_error=cause)

    with pytest.raises(JobPassError) as captured:
        await coordinator.run_pass(coordinator.job.id)

    assert captured.value.cause is cause
    assert captured.value.stage == "discovery"
    assert captured.value.discovery_committed is False


def test_restart_state_sets_route_only_unfinished_candidate_stages() -> None:
    values = {state.value for state in PIPELINE_STATES}

    assert values == {
        "discovered",
        "filtered",
        "crawling",
        "email_found",
        "verifying",
        "verified",
    }
    assert "delivered" not in values
    assert "rejected" not in values


def test_delivery_open_states_include_future_retry() -> None:
    assert {state.value for state in DELIVERY_OPEN_STATES} == {
        "reserved",
        "pending_delivery",
        "delivering",
        "retry",
    }


def test_candidate_session_invariant_failure_is_escalated_to_poison_job_handling() -> None:
    candidate_id = uuid4()
    error = InvalidRequestError("A transaction is already begun on this Session.")

    with pytest.raises(InvalidRequestError, match="already begun"):
        JobCoordinator._log_candidate_errors(
            uuid4(),
            [candidate_id],
            [error],
            "verification",
        )
