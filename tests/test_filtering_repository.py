"""Static and compiled checks for race-safe Phase 6 persistence semantics."""

from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.repositories.candidates import (
    FILTER_ACCEPTED_STATES,
    FILTER_LOCK_SQL,
    CandidateRepository,
    DuplicateKind,
    filtering_lock_resources,
)


def test_filter_lock_uses_transaction_owned_sql_server_application_lock() -> None:
    sql = " ".join(str(FILTER_LOCK_SQL).split()).lower()
    assert "sys.sp_getapplock" in sql
    assert "@lockmode = 'exclusive'" in sql
    assert "@lockowner = 'transaction'" in sql
    assert "@locktimeout = :lock_timeout_ms" in sql


def test_job_filter_lock_resource_is_stable_and_bounded() -> None:
    candidate = SimpleNamespace(
        job_id=UUID("00000000-0000-0000-0000-000000000001"),
        normalized_phone="+16145550100",
        normalized_business_name="corner bakery",
        normalized_address="1 main st columbus oh 43001",
    )
    first = filtering_lock_resources(candidate)
    second = filtering_lock_resources(candidate)

    assert first == second
    assert len(first) == 1
    assert first[0] == "lead_scraper:filter:job:00000000-0000-0000-0000-000000000001"
    assert all(len(value) < 255 for value in first)


def test_previous_accepted_definition_excludes_rejected_and_failed() -> None:
    assert "rejected" not in FILTER_ACCEPTED_STATES
    assert "failed" not in FILTER_ACCEPTED_STATES
    assert {"verified", "reserved", "pending_delivery", "delivering", "delivered", "retry"} == set(
        FILTER_ACCEPTED_STATES
    )


def test_candidate_schema_still_has_no_unique_domain_constraint() -> None:
    assert not any(
        index.unique and [column.name for column in index.columns] == ["domain"]
        for index in Candidate.__table__.indexes
    )


def test_filter_repository_queries_only_scraper_candidate_model() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    assert "lead_management" not in source
    assert "app_config" not in source
    assert '"auth"' not in source
    assert ".order_by(Candidate.created_at, Candidate.id)" in source


def test_expected_forward_migrations_preserve_scraper_ownership() -> None:
    revisions = sorted(Path("alembic/versions").glob("*.py"))
    assert [path.name for path in revisions] == [
        "20260906_0001_create_scraper_persistence.py",
        "20260906_0002_create_schedules.py",
        "20260907_0003_create_conversations.py",
        "20260908_0004_add_candidate_work_leases.py",
        "20260909_0005_add_google_places_usage.py",
        "20260909_0006_add_address_validation_usage.py",
        "20260914_0007_add_job_leases.py",
        "20261003_0008_tenant_scope_scraper_data.py",
        "20261003_0009_enforce_scraper_tenant_identity.py",
        "20261004_0010_add_candidate_coordinates.py",
        "20261004_0011_release_stale_reservations.py",
        "20261004_0012_requeue_stale_duplicate_rejections.py",
    ]
    assert set(Candidate.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }


@pytest.mark.asyncio
async def test_set_based_duplicate_resolution_preserves_phone_precedence() -> None:
    job_id = uuid4()
    earlier_id = UUID("00000000-0000-0000-0000-000000000001")
    candidate_id = UUID("00000000-0000-0000-0000-000000000002")
    earlier = SimpleNamespace(
        id=earlier_id,
        job_id=job_id,
        created_at=1,
        processing_state="rejected",
        normalized_phone="+16145550100",
        normalized_business_name="different",
        normalized_address="different",
        zip_code="43085",
    )
    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        created_at=2,
        processing_state="discovered",
        normalized_phone="+16145550100",
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43085",
    )

    class Values:
        def all(self):
            return [earlier, candidate]

    class Session:
        async def scalars(self, statement):
            del statement
            return Values()

    matches = await CandidateRepository(Session()).find_filter_duplicates([candidate])

    assert matches[candidate_id].kind is DuplicateKind.PHONE
    assert matches[candidate_id].candidate_id == earlier_id


@pytest.mark.asyncio
async def test_set_based_identity_duplicate_keeps_cross_job_accepted_scope() -> None:
    job_id = uuid4()
    candidate_id = UUID("00000000-0000-0000-0000-000000000003")
    rejected_id = UUID("00000000-0000-0000-0000-000000000001")
    accepted_id = UUID("00000000-0000-0000-0000-000000000002")
    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        created_at=3,
        processing_state="discovered",
        normalized_phone=None,
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43085",
    )
    rejected = SimpleNamespace(
        id=rejected_id,
        job_id=uuid4(),
        created_at=1,
        processing_state="rejected",
        normalized_phone=None,
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43085",
    )
    accepted = SimpleNamespace(
        id=accepted_id,
        job_id=uuid4(),
        created_at=2,
        processing_state="verified",
        normalized_phone=None,
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43085",
    )

    class Values:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class Session:
        def __init__(self, rows):
            self.rows = rows

        async def scalars(self, statement):
            del statement
            return Values(self.rows)

    rejected_repository = CandidateRepository(Session([rejected, candidate]))
    rejected_only = await rejected_repository.find_filter_duplicates([candidate])
    with_accepted = await CandidateRepository(
        Session([rejected, accepted, candidate])
    ).find_filter_duplicates([candidate])

    assert rejected_only == {}
    assert with_accepted[candidate_id].kind is DuplicateKind.BUSINESS_IDENTITY
    assert with_accepted[candidate_id].candidate_id == accepted_id


@pytest.mark.asyncio
async def test_set_based_identity_duplicate_requires_the_same_zip() -> None:
    candidate_id = UUID("00000000-0000-0000-0000-000000000002")
    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=uuid4(),
        created_at=2,
        processing_state="discovered",
        normalized_phone=None,
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43085",
    )
    accepted_other_zip = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        job_id=uuid4(),
        created_at=1,
        processing_state="verified",
        normalized_phone=None,
        normalized_business_name="corner bakery",
        normalized_address="1 main st",
        zip_code="43086",
    )

    class Values:
        def all(self):
            return [accepted_other_zip, candidate]

    class Session:
        async def scalars(self, statement):
            del statement
            return Values()

    matches = await CandidateRepository(Session()).find_filter_duplicates([candidate])

    assert matches == {}


def test_batch_filter_update_keeps_running_job_and_discovered_state_guards() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    start = source.index("async def record_filter_decisions_batch")
    section = source[start : source.index("\n    async def record_filter_decision(", start)]

    assert "Candidate.processing_state == CandidateStatus.DISCOVERED.value" in section
    assert 'Job.status == "running"' in section
    assert ".returning(Candidate.id)" in section
