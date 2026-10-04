"""Cross-phase safety assertions retained by Phase 11B orchestration."""

from pathlib import Path

from ecusa_lead_engine.models.persistence import CandidateStatus
from ecusa_lead_engine.models.requests import ScrapeRequest
from ecusa_lead_engine.repositories.jobs import build_reserve_slot_statement
from ecusa_lead_engine.services.query_planning import QueryPlanner


def test_coordinator_delegates_instead_of_importing_dotnet_client() -> None:
    source = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()

    assert "DotNetProspectClient" not in source
    assert "httpx" not in source
    assert "CandidateRepository(session).reserve" in source


def test_cancellation_releases_all_undelivered_reservations() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    section = source[
        source.index("async def cancel_pending_deliveries") : source.index(
            "async def acquire_filter_locks"
        )
    ]

    assert "Candidate.reservation_state == ReservationStatus.RESERVED.value" in section
    assert "Candidate.delivery_state != DeliveryStatus.DELIVERED.value" in section
    assert "reservation_state=ReservationStatus.NONE.value" in section


def test_production_composition_uses_only_scrapling_for_website_fetching() -> None:
    source = Path("src/ecusa_lead_engine/api/app.py").read_text()

    assert "_build_website_fetcher(resolved_settings)" in source
    assert "PageFetcher(" not in source
    assert "BrowserFallbackCrawler(" not in source


def test_restart_routing_does_not_refilter_or_recrawl_completed_stages() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    filtering = Path("src/ecusa_lead_engine/services/filtering.py").read_text()

    assert "list_discovered(job_id, limit=limit)" in filtering
    assert "{CandidateStatus.FILTERED, CandidateStatus.CRAWLING}" in coordinator
    assert "CandidateStatus.EMAIL_FOUND, CandidateStatus.CRAWLING" not in coordinator


def test_startup_recovery_is_limited_to_verified_unreserved_internal_failures() -> None:
    jobs = Path("src/ecusa_lead_engine/repositories/jobs.py").read_text()
    worker = Path("src/ecusa_lead_engine/workers/jobs.py").read_text()

    for guard in (
        "SET status = 'pending'",
        "job.status = 'failed'",
        "job.failure_summary = 'Internal processing error'",
        "job.reserved_count < job.requested_total",
        "candidate.processing_state = 'verified'",
        "candidate.email_classification = 'verified'",
        "candidate.reservation_state = 'none'",
        "candidate.delivery_state = 'not_ready'",
        "candidate.delivery_idempotency_key IS NULL",
    ):
        assert guard in jobs
    assert "self._startup_recovery_complete" in worker
    assert "verified_candidate_recovered" in worker


def test_empty_business_types_preserve_autonomous_commercial_discovery() -> None:
    request = ScrapeRequest(target_leads=3, zip_codes=["43001"], business_types=[])

    queries = QueryPlanner().plan(request, "43001")

    assert [query.text for query in queries] == ["businesses in 43001"]


def test_delivery_idempotency_generation_remains_in_reservation_repository() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    candidates = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()

    assert "delivery_idempotency_key=uuid4()" in candidates
    assert "uuid4" not in coordinator


def test_only_verified_candidates_are_routed_to_atomic_reservation() -> None:
    source = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    reserve_section = source[
        source.index("async def _reserve_batch") : source.index("async def _snapshot")
    ]

    assert "{CandidateStatus.VERIFIED}" in reserve_section
    assert CandidateStatus.REJECTED.value not in reserve_section
    assert "uncertain" not in reserve_section


def test_concurrent_final_slot_uses_global_conditional_counter_gate() -> None:
    sql = str(build_reserve_slot_statement.__doc__)
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()

    assert "single conditional UPDATE" in sql
    assert "try_reserve_slot(job_id)" in repository
    assert 'rejection_reason="global_target_full"' in repository


def test_serper_count_is_owned_only_by_existing_request_recorder() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    app = Path("src/ecusa_lead_engine/api/app.py").read_text()

    assert "increment_serper_request_count" not in coordinator
    assert "SerperRequestRecorder" in app


def test_candidate_batches_use_a_bounded_task_frontier() -> None:
    source = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()

    assert ".list_ids_for_states(" in source
    assert "limit=self._batch_size" in source
    assert "len(active) < self._candidate_concurrency" in source
    assert "asyncio.create_task" in source
    assert "asyncio.wait" in source


def test_delivery_remains_owned_by_existing_phase_ten_worker() -> None:
    coordinator = Path("src/ecusa_lead_engine/services/coordinator.py").read_text()
    application = Path("src/ecusa_lead_engine/api/app.py").read_text()

    assert "CandidateDeliveryService" not in coordinator
    assert "DeliveryWorker(" in application
    assert "delivery_worker.run" in application
    assert "delivery_worker.run_job_once" in application
    assert "delivery_worker.run_candidate_once" in application


def test_live_homepage_happy_path_has_structured_boundary_events() -> None:
    sources = "".join(
        Path(path).read_text()
        for path in (
            "src/ecusa_lead_engine/services/crawling.py",
            "src/ecusa_lead_engine/services/verification.py",
            "src/ecusa_lead_engine/services/coordinator.py",
            "src/ecusa_lead_engine/workers/delivery.py",
            "src/ecusa_lead_engine/delivery/client.py",
            "src/ecusa_lead_engine/services/delivery.py",
        )
    )

    for event in (
        "homepage_email_verified",
        "email_verification_accepted",
        "candidate_reserved",
        "delivery_started",
        "prospect_api_response",
        "candidate_delivered",
    ):
        assert event in sources


def test_job_worker_lifecycle_is_configuration_controlled() -> None:
    application = Path("src/ecusa_lead_engine/api/app.py").read_text()

    assert "elif resolved_settings.job_worker_enabled:" in application
    assert "job_worker.run(application.state.job_stop_event)" in application
    assert "application.state.job_stop_event.set()" in application
    assert "JobReconciliationWorker(" in application


def test_candidate_scheduling_adds_no_orchestration_table() -> None:
    models = Path("src/ecusa_lead_engine/db/models.py").read_text()
    migration_files = list(Path("alembic/versions").glob("*.py"))

    assert "class Orchestration" not in models
    assert len(migration_files) == 12


def test_no_direct_dotnet_owned_schema_writes_in_phase11b_files() -> None:
    files = [
        Path("src/ecusa_lead_engine/services/coordinator.py"),
        Path("src/ecusa_lead_engine/workers/jobs.py"),
        Path("scripts/job_smoke.py"),
    ]

    for file in files:
        source = file.read_text()
        assert "lead_management" not in source
        assert "app_config" not in source
        assert "auth." not in source
