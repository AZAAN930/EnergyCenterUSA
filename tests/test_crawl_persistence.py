"""Static Phase 7 persistence and schema safety checks."""

from pathlib import Path

from ecusa_lead_engine.db.base import Base


def test_crawl_claim_is_conditional_and_precedes_network_boundary() -> None:
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    service = Path("src/ecusa_lead_engine/services/crawling.py").read_text()
    assert "Candidate.processing_state == CandidateStatus.FILTERED.value" in repository
    assert "processing_state=CandidateStatus.CRAWLING.value" in repository
    assert service.index("claim_for_crawl") < service.index("self._crawler.crawl")
    assert service.index("self._crawler.crawl") < service.index("complete_crawl")
    assert "asyncio.Semaphore(candidate_concurrency)" in service


def test_email_json_is_written_once_at_crawl_completion() -> None:
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    assert "discovered_email_candidates=email_candidates or []" in repository
    assert "email_verification_evidence=verification_evidence or []" in repository
    assert "Candidate.processing_state == CandidateStatus.CRAWLING.value" in repository
    assert (
        "changed during crawl completion"
        in Path("src/ecusa_lead_engine/services/crawling.py").read_text()
    )


def test_strict_early_verification_evidence_reuses_existing_json_contract() -> None:
    service = Path("src/ecusa_lead_engine/services/crawling.py").read_text()
    verifier = Path("src/ecusa_lead_engine/services/verification.py").read_text()
    assert "verification_evidence=result.verification_evidence" in service
    assert "evidence = list(candidate.email_verification_evidence)" in verifier
    assert "if early_verified is not None" in verifier


def test_terminal_states_are_idempotently_unchanged_and_recovery_is_explicit() -> None:
    service = Path("src/ecusa_lead_engine/services/crawling.py").read_text()
    assert "state is CandidateStatus.CRAWLING and recover_crawling" in service
    assert "else:\n                return _unchanged" in service


def test_expected_forward_migrations_preserve_scraper_ownership() -> None:
    assert [path.name for path in sorted(Path("alembic/versions").glob("*.py"))] == [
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
    assert set(Base.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }


def test_browser_is_never_imported_or_executed() -> None:
    sources = "".join(
        path.read_text() for path in Path("src/ecusa_lead_engine/crawling").glob("*.py")
    )
    assert "playwright" not in sources.casefold()
    assert "selenium" not in sources.casefold()
