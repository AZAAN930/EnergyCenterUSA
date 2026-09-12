"""Regression checks for service-owned transactions and task-local sessions."""

from pathlib import Path


def test_discovery_composition_does_not_keep_one_session_around_the_page_wave() -> None:
    source = Path("src/ecusa_lead_engine/api/app.py").read_text()
    section = source[
        source.index("discovery_service = DiscoveryService(") : source.index(
            "coordinator = JobCoordinator("
        )
    ]

    assert "async with session_factory" not in section
    assert "JobRepository(session)" not in section
    assert "CandidateRepository(session)" not in section
    assert "session.commit()" not in section


def test_discovery_reuses_the_just_loaded_authoritative_status_snapshot() -> None:
    source = Path("src/ecusa_lead_engine/services/discovery.py").read_text()
    wave = source[
        source.index("async def discover_page_wave") : source.index("async def _load_job")
    ]
    fallback = source[source.index("async def _search_if_running") : source.index("def _next_work")]

    assert "JobStatus(job.status) is JobStatus.RUNNING" in wave
    assert "status_checked=True" in wave
    assert "if not status_checked:" in fallback
    assert "is_running(job_id)" in fallback


def test_discovery_persistence_has_one_explicit_service_owned_transaction() -> None:
    source = Path("src/ecusa_lead_engine/services/discovery.py").read_text()
    section = source[
        source.index("async def _persist_page(") : source.index(
            "async def _persist_page_transaction("
        )
    ]

    assert "async with self._session_factory() as session:" in section
    assert "async with session.begin():" in section
    assert section.index("async with session.begin():") < section.index(
        "_persist_page_transaction("
    )
    assert section.index("_persist_page_transaction(") < section.index('"discovery_page_committed"')


def test_repositories_do_not_own_outer_transactions() -> None:
    for path in (
        Path("src/ecusa_lead_engine/repositories/jobs.py"),
        Path("src/ecusa_lead_engine/repositories/candidates.py"),
    ):
        source = path.read_text()
        assert "session.begin()" not in source
        assert "_session.begin()" not in source

    candidates = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    assert "_session.begin_nested()" in candidates


def test_progress_snapshot_session_closes_before_dotnet_http() -> None:
    source = Path("src/ecusa_lead_engine/delivery/progress.py").read_text()
    emit = source[source.index("async def emit(") : source.index("@staticmethod")]
    snapshot = source[source.index("async def _snapshot(") : source.index("@staticmethod")]

    assert "async with self._session_factory() as session:" in snapshot
    assert emit.index("snapshot = await self._snapshot(job_id)") < emit.index(
        "result = await self._client.post(event)"
    )


def test_concurrent_candidate_services_own_sessions_per_candidate_call() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    crawling = Path("src/ecusa_lead_engine/services/crawling.py").read_text()
    verification = Path("src/ecusa_lead_engine/services/verification.py").read_text()

    assert "asyncio.create_task" in coordinator
    assert "self._crawling.crawl_candidate(" in coordinator
    assert "self._verification.verify_candidate(" in coordinator
    assert "async with self._session_factory.begin() as session:" in crawling
    assert "async with self._session_factory.begin() as session:" in verification


def test_filter_batch_uses_one_session_and_set_based_persistence() -> None:
    filtering = Path("src/ecusa_lead_engine/services/filtering.py").read_text()
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    section = filtering[
        filtering.index("async def filter_next_batch") : filtering.index("def _prepare_result")
    ]

    assert "async with self._session_factory.begin() as session:" in section
    assert "asyncio.gather" not in section
    assert "find_filter_duplicates(duplicate_candidates)" in section
    assert "await repository.find_filter_duplicate(" not in section
    assert "record_filter_decisions_batch(decisions)" in section
    assert ".returning(Candidate.id)" in repository


def test_target_checkpoint_reuses_one_aggregate_snapshot() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    section = coordinator[
        coordinator.index("async def _snapshot(") : coordinator.index("def _desired_backlog")
    ]

    assert "evaluate_with_job(job_id)" in section
    assert "count_for_states" not in section
    assert "count_processable_work" not in section
    assert "count_active_work" not in section

    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    aggregate = repository[
        repository.index("async def target_state_counts") : repository.index(
            "async def cancel_pending_deliveries"
        )
    ]
    assert aggregate.count("await self._session.execute(statement)") == 1
