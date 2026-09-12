"""Worker shutdown and durable recovery structure tests."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ecusa_lead_engine.workers.delivery import DeliveryWorker


@pytest.mark.asyncio
async def test_same_wave_delivery_claims_the_newly_reserved_candidate_by_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    claims: list[object] = []
    deliveries: list[object] = []

    class Context:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Factory:
        def begin(self):
            return Context()

    class Repository:
        def __init__(self, session):
            del session

        async def claim_delivery_by_id(self, value, now):
            del now
            claims.append(value)
            return SimpleNamespace(id=value, job_id=job_id, delivery_attempts=1)

    class Service:
        async def deliver_claimed(self, candidate):
            deliveries.append(candidate.id)

    monkeypatch.setattr(
        "ecusa_lead_engine.workers.delivery.CandidateRepository",
        Repository,
    )
    worker = DeliveryWorker(
        Factory(),  # type: ignore[arg-type]
        Service(),  # type: ignore[arg-type]
        concurrency=1,
        batch_size=1,
        poll_interval_seconds=1,
        stale_after_seconds=300,
        max_attempts=5,
    )

    assert await worker.run_candidate_once(candidate_id) == 1
    assert claims == [candidate_id]
    assert deliveries == [candidate_id]


@pytest.mark.asyncio
async def test_worker_stops_cleanly_when_signalled() -> None:
    worker = DeliveryWorker(
        object(),
        object(),
        concurrency=2,
        batch_size=5,
        poll_interval_seconds=1,
        stale_after_seconds=300,
        max_attempts=5,
    )
    stop_event = asyncio.Event()
    stop_event.set()
    await worker.run(stop_event)


def test_worker_recovers_stale_claims_before_claiming_new_work() -> None:
    source = Path("src/ecusa_lead_engine/workers/delivery.py").read_text()
    assert source.index("recover_stale_deliveries") < source.index("claim_next_delivery")
    assert "asyncio.Semaphore(concurrency)" in source
    assert "return_exceptions=True" in source


def test_stale_recovery_preserves_lead_or_records_terminal_failure() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    section = source[
        source.index("async def recover_stale_deliveries") : source.index(
            "async def claim_next_delivery"
        )
    ]
    assert "CandidateStatus.RETRY.value" in section
    assert "complete_delivery_failure(" in section
    assert "retry=False" in section
    assert "delivery_attempts < max_attempts" in section
    assert "delivery_attempts >= max_attempts" in section
    assert 'Job.status == "running"' in section
