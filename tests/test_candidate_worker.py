"""Behavioral tests for the bounded streaming Phase 3 candidate worker."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from ecusa_lead_engine.models.persistence import CandidateStatus
from ecusa_lead_engine.repositories.candidates import ReservationResult
from ecusa_lead_engine.workers.candidates import CandidateWorker, _integrity_details


def make_worker(**overrides) -> CandidateWorker:
    values = {
        "delivery": None,
        "progress_emission": None,
        "concurrency": 3,
        "per_user_concurrency": 2,
        "per_job_concurrency": 2,
        "per_zip_concurrency": 1,
        "poll_interval_seconds": 2,
        "lease_seconds": 30,
        "max_attempts": 3,
        "retry_base_seconds": 5,
        "retry_max_seconds": 60,
        "random_value": lambda: 0.0,
    }
    values.update(overrides)
    return CandidateWorker(object(), object(), object(), object(), **values)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_frontier_replenishes_as_each_candidate_finishes() -> None:
    worker = make_worker(concurrency=2)
    candidates = [SimpleNamespace(id=uuid4(), job_id=uuid4()) for _ in range(4)]
    active = 0
    maximum_active = 0
    first_finished = asyncio.Event()

    async def claim():
        return candidates.pop(0) if candidates else None

    async def advance(candidate):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        if not first_finished.is_set():
            first_finished.set()
        await asyncio.sleep(0)
        active -= 1

    worker._claim = claim
    worker._advance = advance

    assert await worker.run_once() == 4
    assert maximum_active == 2
    assert first_finished.is_set()


@pytest.mark.asyncio
async def test_five_businesses_from_same_zip_can_run_concurrently_once_each() -> None:
    worker = make_worker(
        concurrency=10,
        per_user_concurrency=10,
        per_job_concurrency=10,
        per_zip_concurrency=5,
    )
    job_id = uuid4()
    candidates = [SimpleNamespace(id=uuid4(), job_id=job_id) for _ in range(5)]
    remaining = list(candidates)
    active = 0
    maximum_active = 0
    started: list[object] = []
    all_started = asyncio.Event()

    async def claim():
        return remaining.pop(0) if remaining else None

    async def advance(candidate):
        nonlocal active, maximum_active
        started.append(candidate.id)
        active += 1
        maximum_active = max(maximum_active, active)
        if active == 5:
            all_started.set()
        await all_started.wait()
        active -= 1

    worker._claim = claim
    worker._advance = advance

    assert await worker.run_once() == 5
    assert maximum_active == 5
    assert set(started) == {candidate.id for candidate in candidates}
    assert len(set(started)) == 5


@pytest.mark.asyncio
async def test_target_one_reservation_begins_delivery_immediately(monkeypatch) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        processing_state=CandidateStatus.VERIFIED.value,
    )
    delivered: list[object] = []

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

        async def reserve(self, value):
            assert value == candidate_id
            candidate.processing_state = CandidateStatus.PENDING_DELIVERY.value
            return ReservationResult.RESERVED

    async def deliver(value):
        delivered.append(value)
        return 1

    worker = make_worker(delivery=deliver)
    worker._session_factory = Sessions()
    worker._claimed_candidate = lambda value: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda value: _async_value(True)  # type: ignore[method-assign]
    # Reservation fills a target-one job; delivery must check running state, not remaining slots.
    worker._job_running = lambda value: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance_stages(candidate_id, job_id)

    assert delivered == [candidate_id]


@pytest.mark.asyncio
async def test_cancelled_or_target_full_job_starts_no_candidate_stage() -> None:
    class Filtering:
        async def filter_candidate(self, candidate_id):
            raise AssertionError(f"filter unexpectedly started for {candidate_id}")

    worker = make_worker()
    worker._filtering = Filtering()
    candidate = SimpleNamespace(
        id=uuid4(),
        job_id=uuid4(),
        processing_state=CandidateStatus.DISCOVERED.value,
    )
    worker._claimed_candidate = lambda value: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda value: _async_value(False)  # type: ignore[method-assign]

    await worker._advance_stages(candidate.id, candidate.job_id)


@pytest.mark.asyncio
async def test_claim_recovers_exhausted_crash_work_before_selecting(monkeypatch) -> None:
    calls: list[str] = []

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

        async def fail_exhausted_work(self, **kwargs):
            assert kwargs["max_attempts"] == 3
            calls.append("recover")
            return 1

        async def claim_next_work(self, **kwargs):
            assert kwargs["per_user_limit"] == 2
            assert kwargs["per_job_limit"] == 2
            assert kwargs["per_zip_limit"] == 1
            assert kwargs["max_attempts"] == 3
            calls.append("claim")
            return None

    worker = make_worker()
    worker._session_factory = Sessions()
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    assert await worker._claim() is None
    assert calls == ["recover", "claim"]


@pytest.mark.asyncio
async def test_claim_passes_five_per_zip_and_ten_per_job_limits(monkeypatch) -> None:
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

        async def fail_exhausted_work(self, **kwargs):
            return 0

        async def claim_next_work(self, **kwargs):
            assert kwargs["per_job_limit"] == 10
            assert kwargs["per_zip_limit"] == 5
            return None

    worker = make_worker(
        concurrency=10,
        per_user_concurrency=10,
        per_job_concurrency=10,
        per_zip_concurrency=5,
    )
    worker._session_factory = Sessions()
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    assert await worker._claim() is None


@pytest.mark.asyncio
async def test_wake_arriving_during_empty_scan_is_not_lost() -> None:
    worker = make_worker()
    stop = asyncio.Event()
    calls = 0

    async def run_once():
        nonlocal calls
        calls += 1
        if calls == 1:
            worker.wake()
            return 0
        stop.set()
        return 0

    worker.run_once = run_once  # type: ignore[method-assign]

    await worker.run(stop)

    assert calls == 2


def test_retry_delay_is_bounded_exponential_backoff() -> None:
    worker = make_worker(random_value=lambda: 1.0)

    assert worker._retry_delay(1) == 6
    assert worker._retry_delay(2) == 12
    assert worker._retry_delay(99) == 60


def test_integrity_diagnostics_expose_only_error_number_and_database_object() -> None:
    error = IntegrityError(
        "statement containing secret@example.com",
        {"email": "secret@example.com"},
        RuntimeError("Violation of UNIQUE KEY constraint 'UX_candidates_email'. (2627)"),
    )

    assert _integrity_details(error) == (2627, "UX_candidates_email")


async def _async_value(value):
    return value
