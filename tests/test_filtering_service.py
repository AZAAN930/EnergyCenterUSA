"""Tests for Phase 6 atomic filtering orchestration."""

from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from uuid import UUID

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.models.filtering import (
    CandidateFilterResult,
    FilterDecision,
    FilteringSummary,
    RejectionReason,
)
from ecusa_lead_engine.models.persistence import CandidateStatus
from ecusa_lead_engine.repositories.candidates import DuplicateKind, DuplicateMatch
from ecusa_lead_engine.services.filtering import (
    CandidateFilteringService,
)
from ecusa_lead_engine.services.filtering import (
    logger as filtering_logger,
)

JOB_ID = UUID("00000000-0000-0000-0000-000000000001")
CANDIDATE_ID = UUID("00000000-0000-0000-0000-000000000002")
DUPLICATE_ID = UUID("00000000-0000-0000-0000-000000000003")


def make_candidate(state: CandidateStatus = CandidateStatus.DISCOVERED) -> SimpleNamespace:
    return SimpleNamespace(
        id=CANDIDATE_ID,
        job_id=JOB_ID,
        processing_state=state.value,
        business_name="Corner Bakery",
        category="Bakery",
        website="https://corner.example",
        domain="corner.example",
        normalized_phone="+16145550100",
        normalized_business_name="corner bakery",
        normalized_address="1 main st columbus oh 43001",
        zip_code="43001",
        created_at=datetime(2026, 9, 6, tzinfo=UTC),
    )


class Transaction(AbstractAsyncContextManager[object]):
    def __init__(self, session: object) -> None:
        self.session = session

    async def __aenter__(self) -> object:
        return self.session

    async def __aexit__(self, *args: object) -> None:
        return None


class SessionFactory:
    def __init__(self) -> None:
        self.session = object()
        self.transactions = 0

    def begin(self) -> Transaction:
        self.transactions += 1
        return Transaction(self.session)

    def __call__(self) -> Transaction:
        return Transaction(self.session)


class FakeCandidateRepository:
    candidate: ClassVar[SimpleNamespace] = make_candidate()
    duplicate: ClassVar[DuplicateMatch | None] = None
    discovered_ids: ClassVar[list[UUID]] = [CANDIDATE_ID]
    batch_calls: ClassVar[list[str]] = []

    def __init__(self, session: object) -> None:
        self.locked = False
        self.decisions: list[tuple[CandidateStatus, str | None]] = []

    async def require(self, candidate_id: UUID) -> SimpleNamespace:
        assert candidate_id == self.candidate.id
        return self.candidate

    async def acquire_filter_locks(self, candidate: object, *, lock_timeout_ms: int) -> None:
        assert lock_timeout_ms == 5_000
        self.locked = True

    async def find_filter_duplicate(self, candidate: object) -> DuplicateMatch | None:
        assert self.locked
        return self.duplicate

    async def record_filter_decision(
        self,
        candidate_id: UUID,
        *,
        target: CandidateStatus,
        rejection_reason: str | None = None,
    ) -> bool:
        assert self.locked
        self.decisions.append((target, rejection_reason))
        self.candidate.processing_state = target.value
        return True

    async def list_discovered_ids(self, job_id: UUID, *, limit: int) -> list[UUID]:
        assert job_id == JOB_ID
        assert limit > 0
        return self.discovered_ids[:limit]

    async def acquire_filter_batch_lock(self, job_id: UUID, *, lock_timeout_ms: int) -> None:
        assert job_id == JOB_ID
        assert lock_timeout_ms == 5_000
        self.batch_calls.append("lock")

    async def list_discovered(self, job_id: UUID, *, limit: int) -> list[SimpleNamespace]:
        assert job_id == JOB_ID
        assert limit > 0
        self.batch_calls.append("load")
        return [self.candidate] if self.discovered_ids else []

    async def find_filter_duplicates(
        self,
        candidates: list[SimpleNamespace],
    ) -> dict[UUID, DuplicateMatch]:
        self.batch_calls.append("duplicates")
        return {self.candidate.id: self.duplicate} if self.duplicate and candidates else {}

    async def record_filter_decisions_batch(
        self,
        decisions: dict[UUID, tuple[CandidateStatus, str | None]],
    ) -> set[UUID]:
        self.batch_calls.append("update")
        target, _ = decisions[self.candidate.id]
        self.candidate.processing_state = target.value
        return {self.candidate.id}


class FakeJobRepository:
    business_types: ClassVar[list[str]] = ["bakery"]

    def __init__(self, session: object) -> None:
        pass

    async def require(self, job_id: UUID) -> SimpleNamespace:
        assert job_id == JOB_ID
        return SimpleNamespace(
            business_types=self.business_types,
            exclusions=[],
            status="running",
            reserved_count=0,
            requested_total=1,
        )


def service(factory: SessionFactory) -> CandidateFilteringService:
    return CandidateFilteringService(
        factory,  # type: ignore[arg-type]
        candidate_repository_factory=FakeCandidateRepository,  # type: ignore[arg-type]
        job_repository_factory=FakeJobRepository,  # type: ignore[arg-type]
    )


@pytest.fixture(autouse=True)
def reset_repository() -> None:
    FakeCandidateRepository.candidate = make_candidate()
    FakeCandidateRepository.duplicate = None
    FakeCandidateRepository.discovered_ids = [CANDIDATE_ID]
    FakeCandidateRepository.batch_calls = []
    FakeJobRepository.business_types = ["bakery"]


@pytest.mark.asyncio
async def test_discovered_candidate_transitions_to_filtered_in_transaction() -> None:
    factory = SessionFactory()
    result = await service(factory).filter_candidate(CANDIDATE_ID)

    assert result.decision is FilterDecision.ELIGIBLE
    assert FakeCandidateRepository.candidate.processing_state == CandidateStatus.FILTERED.value
    assert factory.transactions == 1


@pytest.mark.asyncio
async def test_single_candidate_filter_emits_nonnegative_stage_timings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        filtering_logger,
        "info",
        lambda event, **values: events.append((event, values)),
    )

    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    assert result.decision is FilterDecision.ELIGIBLE
    timing = next(values for event, values in events if event == "FILTER_STAGE_TIMING")
    fields = {
        "candidate_load_ms",
        "job_load_ms",
        "lock_wait_ms",
        "cheap_policy_ms",
        "business_relevance_ms",
        "internal_duplicate_ms",
        "database_update_ms",
        "database_commit_ms",
        "total_db_ms",
        "total_filter_ms",
    }
    assert all(float(timing[field]) >= 0 for field in fields)
    assert float(timing["total_filter_ms"]) >= float(timing["total_db_ms"])
    assert timing["candidate_id"] == str(CANDIDATE_ID)
    assert timing["job_id"] == str(JOB_ID)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("duplicate", "duplicate_found", "matched_rule", "expected_decision"),
    [
        (None, False, None, FilterDecision.ELIGIBLE),
        (
            DuplicateMatch(DuplicateKind.PHONE, DUPLICATE_ID),
            True,
            DuplicateKind.PHONE.value,
            FilterDecision.REJECTED,
        ),
    ],
)
async def test_internal_duplicate_check_emits_isolated_timing_events(
    monkeypatch: pytest.MonkeyPatch,
    duplicate: DuplicateMatch | None,
    duplicate_found: bool,
    matched_rule: str | None,
    expected_decision: FilterDecision,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        filtering_logger,
        "info",
        lambda event, **values: events.append((event, values)),
    )
    FakeCandidateRepository.duplicate = duplicate

    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    assert result.decision is expected_decision
    started = next(
        values for event, values in events if event == "INTERNAL_DUPLICATE_CHECK_STARTED"
    )
    completed = next(
        values for event, values in events if event == "INTERNAL_DUPLICATE_CHECK_COMPLETED"
    )
    assert started == {
        "job_id": str(JOB_ID),
        "candidate_id": str(CANDIDATE_ID),
        "business_name": "Corner Bakery",
        "zip_code": "43001",
    }
    assert completed["duplicate_found"] is duplicate_found
    assert completed["matched_rule"] == matched_rule
    assert float(completed["internal_duplicate_ms"]) >= 0


@pytest.mark.asyncio
async def test_internal_duplicate_check_failure_is_logged_and_propagated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, dict[str, object]]] = []

    async def fail_duplicate(self, candidate):
        del self, candidate
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(FakeCandidateRepository, "find_filter_duplicate", fail_duplicate)
    monkeypatch.setattr(
        filtering_logger,
        "warning",
        lambda event, **values: events.append((event, values)),
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    failed = next(values for event, values in events if event == "INTERNAL_DUPLICATE_CHECK_FAILED")
    assert failed["job_id"] == str(JOB_ID)
    assert failed["candidate_id"] == str(CANDIDATE_ID)
    assert failed["error_type"] == "RuntimeError"
    assert float(failed["duration_ms"]) >= 0


@pytest.mark.asyncio
async def test_timing_log_failure_cannot_change_filter_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_info = filtering_logger.info

    def fail_timing_only(event: str, **values: object) -> None:
        if event == "FILTER_STAGE_TIMING":
            raise RuntimeError("telemetry unavailable")
        original_info(event, **values)

    monkeypatch.setattr(filtering_logger, "info", fail_timing_only)

    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    assert result.decision is FilterDecision.ELIGIBLE
    assert FakeCandidateRepository.candidate.processing_state == CandidateStatus.FILTERED.value


@pytest.mark.asyncio
async def test_policy_rejection_transitions_to_rejected() -> None:
    FakeCandidateRepository.candidate.website = None
    FakeCandidateRepository.candidate.domain = None

    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    assert result.decision is FilterDecision.REJECTED
    assert result.rejection_reason is RejectionReason.MISSING_WEBSITE
    assert FakeCandidateRepository.candidate.processing_state == CandidateStatus.REJECTED.value


@pytest.mark.parametrize("state", [CandidateStatus.FILTERED, CandidateStatus.REJECTED])
@pytest.mark.asyncio
async def test_refilter_terminal_phase_six_state_is_idempotent(state: CandidateStatus) -> None:
    FakeCandidateRepository.candidate = make_candidate(state)
    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)
    assert result.decision is FilterDecision.UNCHANGED


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        (DuplicateKind.PHONE, RejectionReason.DUPLICATE_PHONE),
        (DuplicateKind.BUSINESS_IDENTITY, RejectionReason.DUPLICATE_BUSINESS_IDENTITY),
    ],
)
@pytest.mark.asyncio
async def test_duplicate_is_rejected_with_stable_reason(
    kind: DuplicateKind,
    reason: RejectionReason,
) -> None:
    FakeCandidateRepository.duplicate = DuplicateMatch(kind, DUPLICATE_ID)
    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)

    assert result.rejection_reason is reason
    assert result.duplicate_candidate_id == DUPLICATE_ID
    assert result.is_duplicate


@pytest.mark.asyncio
async def test_duplicate_check_precedes_website_requirement_like_legacy_flow() -> None:
    FakeCandidateRepository.candidate.website = None
    FakeCandidateRepository.candidate.domain = None
    FakeCandidateRepository.duplicate = DuplicateMatch(DuplicateKind.PHONE, DUPLICATE_ID)
    result = await service(SessionFactory()).filter_candidate(CANDIDATE_ID)
    assert result.rejection_reason is RejectionReason.DUPLICATE_PHONE


@pytest.mark.asyncio
async def test_batch_summary_counts_decisions() -> None:
    factory = SessionFactory()
    summary = await service(factory).filter_next_batch(JOB_ID, limit=10)
    assert summary == FilteringSummary(
        evaluated_count=1,
        eligible_count=1,
        rejected_count=0,
        duplicate_count=0,
        unchanged_count=0,
        rejection_counts={},
    )
    assert factory.transactions == 1
    assert FakeCandidateRepository.batch_calls == ["lock", "load", "duplicates", "update"]


def test_rejection_reason_is_strongly_validated() -> None:
    with pytest.raises(ValidationError):
        CandidateFilterResult(
            candidate_id=CANDIDATE_ID,
            decision=FilterDecision.REJECTED,
            rejection_reason="made_up_reason",
        )

    with pytest.raises(ValidationError, match="require a rejection reason"):
        CandidateFilterResult(
            candidate_id=CANDIDATE_ID,
            decision=FilterDecision.REJECTED,
        )


def test_filtering_service_has_no_network_dependency() -> None:
    source = Path("src/ecusa_lead_engine/services/filtering.py").read_text()
    assert "httpx" not in source
    assert "Serper" not in source


@pytest.mark.asyncio
async def test_obvious_business_type_mismatch_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeJobRepository.business_types = ["plumbers"]
    FakeCandidateRepository.candidate.business_name = "Ohio Radon Mitigation"
    FakeCandidateRepository.candidate.category = "Radon mitigation service"

    logged_events: list[tuple[str, dict[str, object]]] = []

    def fake_info(event: str, **kwargs: object) -> None:
        logged_events.append((event, kwargs))

    monkeypatch.setattr(filtering_logger, "info", fake_info)

    factory = SessionFactory()
    result = await service(factory).filter_candidate(CANDIDATE_ID)

    assert result.decision is FilterDecision.REJECTED
    assert FakeCandidateRepository.candidate.processing_state == CandidateStatus.REJECTED.value
    assert [event for event, _ in logged_events if event == "BUSINESS_REJECTED"]


@pytest.mark.asyncio
async def test_batch_filtering_rejects_obvious_business_type_mismatch() -> None:
    FakeJobRepository.business_types = ["plumbers"]
    FakeCandidateRepository.candidate.business_name = "Ohio Radon Mitigation"
    FakeCandidateRepository.candidate.category = "Radon mitigation service"

    factory = SessionFactory()
    summary = await service(factory).filter_next_batch(JOB_ID, limit=10)

    assert summary == FilteringSummary(
        evaluated_count=1,
        eligible_count=0,
        rejected_count=1,
        duplicate_count=0,
        unchanged_count=0,
        rejection_counts={RejectionReason.BUSINESS_TYPE_MISMATCH: 1},
    )
    assert FakeCandidateRepository.candidate.processing_state == CandidateStatus.REJECTED.value
