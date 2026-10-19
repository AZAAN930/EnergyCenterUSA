"""Tests for SQL Server atomic target reservation semantics."""

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError

from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    JobStatus,
    ReservationStatus,
    ZipProgress,
)
from ecusa_lead_engine.repositories.candidates import (
    DELIVERY_ATTEMPT_CONTEXT_SQL,
    DELIVERY_SUCCESS_SQL,
    CandidateRepository,
    ReservationDenial,
    ReservationResult,
    classify_reservation_denial,
    is_reserved_email_unique_conflict,
)
from ecusa_lead_engine.repositories.jobs import (
    JobRepository,
    build_increment_address_validation_requests_statement,
    build_increment_google_places_requests_statement,
    build_increment_serper_requests_statement,
    build_reserve_slot_statement,
    build_zip_progress_statement,
)


def test_address_validation_usage_is_counted_by_one_guarded_update() -> None:
    statement = build_increment_address_validation_requests_statement(
        UUID("00000000-0000-0000-0000-000000000001")
    )
    sql = " ".join(
        str(statement.compile(dialect=mssql.dialect())).replace("\n", " ").split()
    ).lower()

    assert (
        "address_validation_request_count=(lead_scraper.jobs.address_validation_request_count +"
        in sql
    )
    assert "output inserted.address_validation_request_count" in sql
    assert "lead_scraper.jobs.status =" in sql


def test_google_places_usage_is_counted_by_one_guarded_update() -> None:
    statement = build_increment_google_places_requests_statement(
        UUID("00000000-0000-0000-0000-000000000001")
    )
    sql = " ".join(
        str(statement.compile(dialect=mssql.dialect())).replace("\n", " ").split()
    ).lower()

    assert "google_places_request_count=(lead_scraper.jobs.google_places_request_count +" in sql
    assert "output inserted.google_places_request_count" in sql
    assert "lead_scraper.jobs.status =" in sql


def test_reservation_is_one_conditional_update_with_output() -> None:
    statement = build_reserve_slot_statement(UUID("00000000-0000-0000-0000-000000000001"))
    sql = " ".join(
        str(statement.compile(dialect=mssql.dialect())).replace("\n", " ").split()
    ).lower()

    assert sql.startswith("update lead_scraper.jobs")
    assert "set reserved_count=(lead_scraper.jobs.reserved_count +" in sql
    assert "output inserted.reserved_count" in sql
    assert "lead_scraper.jobs.reserved_count < lead_scraper.jobs.requested_total" in sql
    assert "lead_scraper.jobs.status =" in sql
    assert "running" in str(statement.compile().params).lower()
    assert sql.count("update ") == 1


def test_delivery_success_is_one_atomic_server_batch() -> None:
    sql = " ".join(DELIVERY_SUCCESS_SQL.text.split()).lower()

    assert "declare @completed table" in sql
    assert "update candidate" in sql
    assert "from lead_scraper.candidates as candidate" in sql
    assert "processing_state = 'delivered'" in sql
    assert "delivery_state = 'delivered'" in sql
    assert "output inserted.job_id into @completed" in sql
    assert "update job" in sql
    assert "delivered_count = job.delivered_count + 1" in sql
    assert "job.delivered_count + 1 >= job.requested_total" in sql
    assert "then 'completed'" in sql
    assert "completed_at = case" in sql
    assert "output inserted.delivered_count" in sql
    assert "inner join @completed" in sql


def test_delivery_authorization_is_one_server_batch() -> None:
    sql = " ".join(DELIVERY_ATTEMPT_CONTEXT_SQL.text.split()).lower()

    assert "update candidate" in sql
    assert "last_delivery_error = 'job_not_running'" in sql
    assert "not exists" in sql
    assert "job.status = 'running'" in sql
    assert "select job.started_at" in sql


@pytest.mark.asyncio
async def test_delivery_authorization_uses_one_sql_execute() -> None:
    candidate_id = uuid4()
    started_at = object()
    calls: list[tuple[object, object]] = []

    class Result:
        def one_or_none(self):
            return (started_at, '["energy brokers"]')

    class Session:
        async def execute(self, statement, parameters):
            calls.append((statement, parameters))
            return Result()

    repository = CandidateRepository(Session())  # type: ignore[arg-type]
    active, returned_started_at, business_types = await repository.delivery_attempt_context(
        candidate_id
    )

    assert active is True
    assert returned_started_at is started_at
    assert business_types == ["energy brokers"]
    assert calls == [(DELIVERY_ATTEMPT_CONTEXT_SQL, {"candidate_id": candidate_id})]


@pytest.mark.asyncio
async def test_delivery_success_uses_one_sql_execute_and_returns_count() -> None:
    candidate_id = uuid4()
    calls: list[tuple[object, object]] = []

    class Result:
        def scalar_one_or_none(self):
            return 15

    class Session:
        async def execute(self, statement, parameters):
            calls.append((statement, parameters))
            return Result()

    repository = CandidateRepository(Session())  # type: ignore[arg-type]
    delivered = await repository.complete_delivery_success_with_count(candidate_id)

    assert delivered == 15
    assert calls == [(DELIVERY_SUCCESS_SQL, {"candidate_id": candidate_id})]


@pytest.mark.asyncio
async def test_simultaneous_target_one_reservation_race_cannot_overshoot() -> None:
    state = {"reserved": 0}
    lock = asyncio.Lock()

    class Result:
        def __init__(self, value):
            self._value = value

        def scalar_one_or_none(self):
            return self._value

    class Session:
        async def execute(self, statement):
            assert statement is not None
            async with lock:
                if state["reserved"] >= 1:
                    return Result(None)
                await asyncio.sleep(0)
                state["reserved"] += 1
                return Result(state["reserved"])

    job_id = uuid4()
    outcomes = await asyncio.gather(
        JobRepository(Session()).try_reserve_slot(job_id),  # type: ignore[arg-type]
        JobRepository(Session()).try_reserve_slot(job_id),  # type: ignore[arg-type]
    )

    assert sorted(outcome for outcome in outcomes if outcome is not None) == [1]
    assert state["reserved"] == 1


def test_failed_job_with_capacity_is_not_misclassified_as_target_full() -> None:
    job = SimpleNamespace(
        status=JobStatus.FAILED.value,
        reserved_count=0,
        requested_total=30,
    )

    assert classify_reservation_denial(job) is ReservationDenial.JOB_NOT_RUNNING


def test_reservation_denial_reports_target_full_only_from_counter_truth() -> None:
    job = SimpleNamespace(
        status=JobStatus.RUNNING.value,
        reserved_count=30,
        requested_total=30,
    )

    assert classify_reservation_denial(job) is ReservationDenial.TARGET_FULL


@pytest.mark.asyncio
async def test_failed_job_preserves_verified_candidate_for_recovery(monkeypatch) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    statements = []

    class Result:
        def scalar_one_or_none(self):
            return job_id

    class Session:
        def begin_nested(self):
            return Transaction()

        async def execute(self, statement):
            statements.append(statement)
            return Result()

    class Transaction:
        async def __aenter__(self):
            return None

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class Jobs:
        def __init__(self, session):
            del session

        async def try_reserve_slot(self, value):
            assert value == job_id
            return None

        async def require(self, value):
            assert value == job_id
            return SimpleNamespace(
                status=JobStatus.FAILED.value,
                reserved_count=0,
                requested_total=30,
            )

    monkeypatch.setattr("ecusa_lead_engine.repositories.candidates.JobRepository", Jobs)

    assert (
        await CandidateRepository(Session()).reserve(candidate_id)  # type: ignore[arg-type]
        is ReservationResult.JOB_NOT_RUNNING
    )
    deferred_values = statements[-1].compile().params
    assert ReservationStatus.NONE.value in deferred_values.values()
    assert CandidateStatus.REJECTED.value not in deferred_values.values()
    assert "global_target_full" not in deferred_values.values()


@pytest.mark.parametrize("number", [2601, 2627])
def test_reserved_email_conflict_requires_known_index_and_sql_error(number) -> None:
    error = IntegrityError(
        "statement",
        {},
        Exception(number, f"duplicate key on uq_candidates_reserved_email ({number})"),
    )

    assert is_reserved_email_unique_conflict(error)


@pytest.mark.parametrize(
    "message",
    [
        "2601 duplicate key on uq_candidates_reserved_phone",
        "2627 duplicate key on some_other_constraint",
        "50000 uq_candidates_reserved_email unrelated failure",
    ],
)
def test_unrelated_integrity_error_is_not_reserved_email_duplicate(message) -> None:
    error = IntegrityError("statement", {}, Exception(message))

    assert not is_reserved_email_unique_conflict(error)


@pytest.mark.asyncio
async def test_duplicate_email_savepoint_rolls_back_counter_and_rejects_candidate(
    monkeypatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    state = {"reserved": 0, "savepoint_reserved": 0}
    statements = []

    class Result:
        def __init__(self, value=None):
            self._value = value

        def scalar_one_or_none(self):
            return self._value

    class Savepoint:
        async def __aenter__(self):
            state["savepoint_reserved"] = state["reserved"]

        async def __aexit__(self, exc_type, exc, traceback):
            if exc_type is not None:
                state["reserved"] = state["savepoint_reserved"]
            return False

    class Session:
        def begin_nested(self):
            return Savepoint()

        async def execute(self, statement):
            statements.append(statement)
            if len(statements) == 1:
                return Result(job_id)
            if len(statements) == 2:
                raise IntegrityError(
                    "candidate update",
                    {},
                    Exception("2601 duplicate key uq_candidates_reserved_email"),
                )
            return Result()

    class Jobs:
        def __init__(self, session):
            del session

        async def try_reserve_slot(self, value):
            assert value == job_id
            state["reserved"] += 1
            return state["reserved"]

    monkeypatch.setattr("ecusa_lead_engine.repositories.candidates.JobRepository", Jobs)

    result = await CandidateRepository(Session()).reserve(candidate_id)  # type: ignore[arg-type]

    assert result is ReservationResult.DUPLICATE_EMAIL
    assert state["reserved"] == 0
    rejection_values = statements[-1].compile().params.values()
    assert CandidateStatus.REJECTED.value in rejection_values
    assert "duplicate_reserved_email" in rejection_values


@pytest.mark.asyncio
async def test_unknown_reservation_integrity_error_remains_fatal(monkeypatch) -> None:
    candidate_id = uuid4()

    class Savepoint:
        async def __aenter__(self):
            return None

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class Session:
        def begin_nested(self):
            return Savepoint()

    repository = CandidateRepository(Session())  # type: ignore[arg-type]

    async def fail(value):
        del value
        raise IntegrityError(
            "candidate update",
            {},
            Exception("2601 duplicate key uq_candidates_reserved_phone"),
        )

    monkeypatch.setattr(repository, "_reserve_in_savepoint", fail)

    with pytest.raises(IntegrityError):
        await repository.reserve(candidate_id)


@pytest.mark.asyncio
async def test_real_target_full_returns_typed_result(monkeypatch) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    statements = []

    class Result:
        def scalar_one_or_none(self):
            return job_id

    class Savepoint:
        async def __aenter__(self):
            return None

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class Session:
        def begin_nested(self):
            return Savepoint()

        async def execute(self, statement):
            statements.append(statement)
            return Result()

    class Jobs:
        def __init__(self, session):
            del session

        async def try_reserve_slot(self, value):
            assert value == job_id
            return None

        async def require(self, value):
            assert value == job_id
            return SimpleNamespace(
                status=JobStatus.RUNNING.value,
                reserved_count=1,
                requested_total=1,
            )

    monkeypatch.setattr("ecusa_lead_engine.repositories.candidates.JobRepository", Jobs)

    result = await CandidateRepository(Session()).reserve(candidate_id)  # type: ignore[arg-type]

    assert result is ReservationResult.TARGET_FULL
    target_full_values = statements[-1].compile().params.values()
    assert ReservationStatus.TARGET_FULL.value in target_full_values
    assert "global_target_full" in target_full_values


def test_zip_progress_uses_one_atomic_json_property_update() -> None:
    statement = build_zip_progress_statement(
        UUID("00000000-0000-0000-0000-000000000001"),
        ZipProgress(zip_code="01234", discovered_count=4),
    )
    sql = " ".join(
        str(statement.compile(dialect=mssql.dialect())).replace("\n", " ").split()
    ).lower()

    assert "json_modify(lead_scraper.jobs.zip_state" in sql
    assert "json_query(" in sql
    assert "json_value(lead_scraper.jobs.zip_state" in sql
    assert sql.count("update ") == 1


def test_discovery_zip_progress_compare_and_update_guards_page_replay() -> None:
    statement = build_zip_progress_statement(
        UUID("00000000-0000-0000-0000-000000000001"),
        ZipProgress(zip_code="01234", discovery_query_index=1, discovery_next_page=3),
        expected_query_index=0,
        expected_next_page=2,
    )
    compiled = statement.compile(dialect=mssql.dialect())
    sql = " ".join(str(compiled).replace("\n", " ").split()).lower()
    parameters = {str(value).lower() for value in compiled.params.values()}

    assert sql.count("json_value(lead_scraper.jobs.zip_state") == 3
    assert "0" in parameters
    assert "2" in parameters
    assert sql.count("update ") == 1


def test_serper_usage_is_one_atomic_persisted_increment() -> None:
    statement = build_increment_serper_requests_statement(
        UUID("00000000-0000-0000-0000-000000000001")
    )
    sql = " ".join(
        str(statement.compile(dialect=mssql.dialect())).replace("\n", " ").split()
    ).lower()

    assert sql.startswith("update lead_scraper.jobs")
    assert "serper_request_count=(lead_scraper.jobs.serper_request_count +" in sql
    assert "output inserted.serper_request_count" in sql
    assert "lead_scraper.jobs.status =" in sql
    assert "running" in str(statement.compile().params).lower()
    assert sql.count("update ") == 1
