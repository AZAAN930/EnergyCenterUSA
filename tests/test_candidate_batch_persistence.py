"""Regression tests for set-oriented discovery candidate persistence."""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.models.persistence import CandidateCreate, CandidateStatus
from ecusa_lead_engine.repositories.candidates import CandidateRepository

JOB_ID = UUID("00000000-0000-0000-0000-000000000001")


class NestedTransaction:
    def __init__(self, session: BatchSession) -> None:
        self._session = session

    async def __aenter__(self) -> None:
        self._session.savepoints += 1

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None


class ScalarResult:
    def __init__(self, values: set[str]) -> None:
        self._values = values

    def all(self) -> list[str]:
        return list(self._values)


class BatchSession:
    def __init__(self, failures: list[IntegrityError] | None = None) -> None:
        self.failures = list(failures or [])
        self.savepoints = 0
        self.executes = 0
        self.batches: list[list[dict[str, object]]] = []
        self.existing: set[str] = set()

    def begin_nested(self) -> NestedTransaction:
        return NestedTransaction(self)

    async def execute(self, statement, parameters):
        del statement
        self.executes += 1
        self.batches.append(parameters)
        if self.failures:
            raise self.failures.pop(0)

    async def scalars(self, statement) -> ScalarResult:
        return ScalarResult(self.existing)


def candidate(identity: str) -> CandidateCreate:
    return CandidateCreate(
        job_id=JOB_ID,
        discovery_provider="serper_maps",
        provider_place_id=identity,
        business_name=f"Business {identity}",
        normalized_business_name=f"business {identity}",
        address="1 Main St, Columbus, OH 43001",
        normalized_address="1 main st columbus oh 43001",
        zip_code="43001",
    )


def integrity_error(index: str, number: int = 2601) -> IntegrityError:
    original = RuntimeError(f"({number}) Cannot insert duplicate key row in index '{index}'")
    return IntegrityError("INSERT", {}, original)


@pytest.mark.asyncio
async def test_twenty_candidates_use_one_savepoint_and_one_executemany() -> None:
    session = BatchSession()

    result = await CandidateRepository(session).create_discovered_batch(  # type: ignore[arg-type]
        [candidate(str(index)) for index in range(20)]
    )

    assert len(result.candidates) == 20
    assert result.retry_count == 0
    assert session.savepoints == 1
    assert session.executes == 1
    assert len(session.batches) == 1
    persisted = result.candidates[0]
    assert persisted.provider_place_id == "0"
    assert Candidate.__table__.c.processing_state.default.arg == CandidateStatus.DISCOVERED
    assert Candidate.__table__.c.discovered_email_candidates.default.arg({}) == []
    assert Candidate.__table__.c.email_verification_evidence.default.arg({}) == []


@pytest.mark.asyncio
async def test_known_concurrent_duplicate_is_rechecked_and_batch_retried_once() -> None:
    session = BatchSession([integrity_error("uq_candidates_job_provider_place")])
    session.existing = {"raced"}

    result = await CandidateRepository(session).create_discovered_batch(  # type: ignore[arg-type]
        [candidate("raced"), candidate("kept")]
    )

    assert len(result.candidates) == 1
    assert result.candidates[0].provider_place_id == "kept"
    assert result.concurrent_duplicate_ids == frozenset({"raced"})
    assert result.retry_count == 1
    assert session.savepoints == 2
    assert session.executes == 2
    assert [len(batch) for batch in session.batches] == [2, 1]


@pytest.mark.asyncio
async def test_unrelated_integrity_error_is_not_swallowed() -> None:
    failure = integrity_error("uq_candidates_reserved_email", number=2627)
    session = BatchSession([failure])

    with pytest.raises(IntegrityError) as captured:
        await CandidateRepository(session).create_discovered_batch(  # type: ignore[arg-type]
            [candidate("one")]
        )

    assert captured.value is failure
    assert session.savepoints == 1
    assert session.executes == 1


@pytest.mark.asyncio
async def test_five_candidate_discovery_batch_is_one_sql_execute() -> None:
    session = BatchSession()

    result = await CandidateRepository(session).create_discovered_batch(  # type: ignore[arg-type]
        [candidate(str(index)) for index in range(5)]
    )

    assert len(result.candidates) == 5
    assert session.savepoints == 1
    assert session.executes == 1
    assert len(session.batches) == 1
    assert len(session.batches[0]) == 5
