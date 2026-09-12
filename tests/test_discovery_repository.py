"""Static safety checks for concurrent discovery persistence semantics."""

from pathlib import Path


def test_candidate_discovery_uses_one_batch_savepoint_and_database_unique_index() -> None:
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    models = Path("src/ecusa_lead_engine/db/models.py").read_text()

    assert "async with self._session.begin_nested():" in repository
    assert "except IntegrityError as exc:" in repository
    assert '"uq_candidates_job_provider_place"' in models
    assert 'mssql_where=text("provider_place_id IS NOT NULL")' in models
    batch = repository[
        repository.index("async def create_discovered_batch") : repository.index(
            "async def existing_provider_place_ids"
        )
    ]
    assert "insert(Candidate.__table__)" in batch
    assert "await self._session.execute(" in batch
    assert "self._session.add_all" not in batch
    assert "self._session.flush()" not in batch


def test_request_telemetry_commits_in_an_independent_short_transaction() -> None:
    recorder = Path("src/ecusa_lead_engine/repositories/telemetry.py").read_text()

    assert "async with self._session_factory.begin() as session:" in recorder
    assert "increment_serper_request_count" in recorder
