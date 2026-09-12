"""State-machine coverage for the authoritative target controller."""

from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.repositories.candidates import TargetStateCounts
from ecusa_lead_engine.services.target_controller import (
    TargetController,
    TargetDecision,
    TargetSnapshot,
)


def snapshot(**changes: object) -> TargetSnapshot:
    value = TargetSnapshot(
        job_id=uuid4(),
        job_status=JobStatus.RUNNING,
        requested_total=15,
        delivered_count=8,
        reserved_count=8,
        processable_candidates=0,
        active_candidates=0,
        active_reservations=0,
        pending_deliveries=0,
        retryable_deliveries=0,
        discovery_remaining=False,
        zip_next_pages=(),
        exhausted_zips=("43001",),
    )
    return replace(value, **changes)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"delivered_count": 15, "reserved_count": 15}, TargetDecision.TARGET_REACHED),
        ({"processable_candidates": 5}, TargetDecision.CONTINUE_CANDIDATES),
        ({"active_candidates": 1}, TargetDecision.WAIT_FOR_INFLIGHT),
        ({"active_reservations": 1}, TargetDecision.WAIT_FOR_INFLIGHT),
        ({"pending_deliveries": 1}, TargetDecision.CONTINUE_DELIVERIES),
        ({"retryable_deliveries": 1}, TargetDecision.CONTINUE_DELIVERIES),
        (
            {
                "discovery_remaining": True,
                "zip_next_pages": (("43001", 3),),
                "exhausted_zips": (),
            },
            TargetDecision.CONTINUE_DISCOVERY,
        ),
        ({}, TargetDecision.EXHAUSTED_PARTIAL),
        ({"job_status": JobStatus.CANCELLED}, TargetDecision.CANCELLED),
        ({"job_status": JobStatus.FAILED}, TargetDecision.FAILED),
    ],
)
def test_decision_precedence(changes: dict[str, object], expected: TargetDecision) -> None:
    assert TargetController.evaluate_snapshot(snapshot(**changes)).decision is expected


def test_one_exhausted_zip_does_not_override_another_remaining_path() -> None:
    value = snapshot(
        discovery_remaining=True,
        zip_next_pages=(("45001", 4),),
        exhausted_zips=("43001",),
    )

    assert TargetController.evaluate_snapshot(value).decision is TargetDecision.CONTINUE_DISCOVERY


@pytest.mark.parametrize("page_yield", ["zero_new", "all_rejected", "all_duplicates"])
def test_page_yield_does_not_exhaust_a_remaining_discovery_path(page_yield: str) -> None:
    value = snapshot(
        discovery_remaining=True,
        zip_next_pages=(("43001", 3),),
        exhausted_zips=(),
    )

    assert page_yield in {"zero_new", "all_rejected", "all_duplicates"}
    assert TargetController.evaluate_snapshot(value).decision is TargetDecision.CONTINUE_DISCOVERY


def test_delivery_precedes_other_work_and_target_precedes_delivery() -> None:
    value = snapshot(
        processable_candidates=2,
        active_candidates=1,
        active_reservations=1,
        pending_deliveries=1,
        retryable_deliveries=1,
        discovery_remaining=True,
    )
    assert TargetController.evaluate_snapshot(value).decision is TargetDecision.CONTINUE_DELIVERIES

    reached = replace(value, delivered_count=15, reserved_count=15)
    assert TargetController.evaluate_snapshot(reached).decision is TargetDecision.TARGET_REACHED


def test_eight_of_fifteen_reaches_page_three_then_stops_at_target() -> None:
    after_page_two = snapshot(
        delivered_count=8,
        reserved_count=8,
        discovery_remaining=True,
        zip_next_pages=(("43001", 3),),
        exhausted_zips=(),
    )
    evaluation = TargetController.evaluate_snapshot(after_page_two)
    assert evaluation.decision is TargetDecision.CONTINUE_DISCOVERY
    assert dict(evaluation.snapshot.zip_next_pages) == {"43001": 3}

    after_page_three = replace(
        after_page_two,
        delivered_count=15,
        reserved_count=15,
        discovery_remaining=True,
        zip_next_pages=(("43001", 4),),
    )
    assert (
        TargetController.evaluate_snapshot(after_page_three).decision
        is TargetDecision.TARGET_REACHED
    )


def test_eleven_of_fifteen_is_partial_only_after_every_path_and_work_item_ends() -> None:
    exhausted = snapshot(delivered_count=11, reserved_count=11)
    assert (
        TargetController.evaluate_snapshot(exhausted).decision is TargetDecision.EXHAUSTED_PARTIAL
    )

    not_exhausted = replace(
        exhausted,
        discovery_remaining=True,
        zip_next_pages=(("43001", 5),),
        exhausted_zips=(),
    )
    assert (
        TargetController.evaluate_snapshot(not_exhausted).decision
        is TargetDecision.CONTINUE_DISCOVERY
    )


@pytest.mark.asyncio
async def test_reached_target_skips_candidate_aggregate_query(monkeypatch) -> None:
    job = SimpleNamespace(
        id=uuid4(),
        status=JobStatus.RUNNING.value,
        requested_total=1,
        delivered_count=1,
        reserved_count=1,
        requested_zip_codes=["43085"],
        zip_state=SimpleNamespace(
            root={
                "43085": SimpleNamespace(
                    discovery_next_page=3,
                    discovery_exhausted=False,
                )
            }
        ),
    )
    aggregate_calls = 0

    class Transaction:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Factory:
        def begin(self):
            return Transaction()

    class Jobs:
        def __init__(self, session):
            del session

        async def require(self, job_id):
            assert job_id == job.id
            return job

    class Candidates:
        def __init__(self, session):
            del session

        async def target_state_counts(self, job_id, *, now):
            del job_id, now
            nonlocal aggregate_calls
            aggregate_calls += 1
            raise AssertionError("terminal target must not scan candidate states")

    monkeypatch.setattr("ecusa_lead_engine.services.target_controller.JobRepository", Jobs)
    monkeypatch.setattr(
        "ecusa_lead_engine.services.target_controller.CandidateRepository", Candidates
    )

    _, evaluation = await TargetController(Factory()).evaluate_with_job(job.id)  # type: ignore[arg-type]

    assert evaluation.decision is TargetDecision.TARGET_REACHED
    assert aggregate_calls == 0


@pytest.mark.asyncio
async def test_snapshot_commits_job_read_before_candidate_aggregate(monkeypatch) -> None:
    job = SimpleNamespace(
        id=uuid4(),
        status=JobStatus.RUNNING.value,
        requested_total=2,
        delivered_count=0,
        reserved_count=0,
        requested_zip_codes=["60601"],
        zip_state=SimpleNamespace(
            root={"60601": SimpleNamespace(discovery_next_page=2, discovery_exhausted=False)}
        ),
    )
    events: list[str] = []

    class Transaction:
        def __init__(self, number: int) -> None:
            self._number = number

        async def __aenter__(self):
            events.append(f"enter:{self._number}")
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            events.append(f"exit:{self._number}")
            return None

    class Factory:
        def __init__(self) -> None:
            self._number = 0

        def begin(self):
            self._number += 1
            return Transaction(self._number)

    class Jobs:
        def __init__(self, session):
            del session

        async def require(self, job_id):
            assert job_id == job.id
            events.append("job")
            return job

    class Candidates:
        def __init__(self, session):
            del session

        async def target_state_counts(self, job_id, *, now):
            del now
            assert job_id == job.id
            events.append("counts")
            return TargetStateCounts(0, 0, 0, 0, 0)

    monkeypatch.setattr("ecusa_lead_engine.services.target_controller.JobRepository", Jobs)
    monkeypatch.setattr(
        "ecusa_lead_engine.services.target_controller.CandidateRepository", Candidates
    )

    await TargetController(Factory()).evaluate_with_job(job.id)  # type: ignore[arg-type]

    assert events == ["enter:1", "job", "exit:1", "enter:2", "counts", "exit:2"]


@pytest.mark.asyncio
async def test_snapshot_retries_only_sql_server_deadlock(monkeypatch) -> None:
    job = SimpleNamespace(
        id=uuid4(),
        status=JobStatus.RUNNING.value,
        requested_total=2,
        delivered_count=0,
        reserved_count=0,
        requested_zip_codes=["60601"],
        zip_state=SimpleNamespace(
            root={"60601": SimpleNamespace(discovery_next_page=2, discovery_exhausted=False)}
        ),
    )
    sleeps: list[float] = []
    aggregate_calls = 0

    class Transaction:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Factory:
        def begin(self):
            return Transaction()

    class Jobs:
        def __init__(self, session):
            del session

        async def require(self, job_id):
            assert job_id == job.id
            return job

    class Candidates:
        def __init__(self, session):
            del session

        async def target_state_counts(self, job_id, *, now):
            del job_id, now
            nonlocal aggregate_calls
            aggregate_calls += 1
            if aggregate_calls == 1:
                raise DBAPIError(
                    "statement",
                    {},
                    Exception("40001", "deadlock victim (1205)"),
                    False,
                )
            return TargetStateCounts(0, 0, 0, 0, 0)

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("ecusa_lead_engine.services.target_controller.JobRepository", Jobs)
    monkeypatch.setattr(
        "ecusa_lead_engine.services.target_controller.CandidateRepository", Candidates
    )

    _, evaluation = await TargetController(Factory(), sleep=sleep).evaluate_with_job(  # type: ignore[arg-type]
        job.id
    )

    assert evaluation.decision is TargetDecision.CONTINUE_DISCOVERY
    assert aggregate_calls == 2
    assert sleeps == [0.05]
