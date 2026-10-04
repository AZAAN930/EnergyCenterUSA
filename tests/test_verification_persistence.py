"""Static guards for Phase 9 ownership, schema, and no-send boundaries."""

from pathlib import Path

from ecusa_lead_engine.db.base import Base


def test_claim_precedes_network_and_completion_follows_it() -> None:
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    service = Path("src/ecusa_lead_engine/services/verification.py").read_text()
    assert "Candidate.processing_state == CandidateStatus.EMAIL_FOUND.value" in repository
    assert "processing_state=CandidateStatus.VERIFYING.value" in repository
    assert service.index("claim_for_verification") < service.index("self._verifier.verify")
    assert "candidate.email_verification_evidence" in service
    assert "if early_verified is not None" in service
    assert "ranked_candidates = ranked[: self._max_candidates]" in service
    assert "item.normalized_email not in checked" in service
    assert "_finalize_verified" in service


def test_completion_is_conditional_and_email_lock_is_transaction_owned() -> None:
    repository = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    assert "Candidate.processing_state == CandidateStatus.VERIFYING.value" in repository
    assert "@LockOwner = 'Transaction'" in repository
    assert "lead_scraper:email:" in repository
    assert "Candidate.processing_state.in_(FILTER_ACCEPTED_STATES)" in repository


def test_dotnet_lookup_is_between_scraper_precheck_and_transactional_recheck() -> None:
    service = Path("src/ecusa_lead_engine/services/verification.py").read_text()
    method = service[
        service.index("async def _finalize_verified") : service.index("async def _finish")
    ]

    first_check = method.index("find_accepted_email_duplicate")
    lookup = method.index("self._duplicate_lookup.lookup_email_matches")
    second_check = method.index("find_accepted_email_duplicate", first_check + 1)
    assert first_check < lookup < second_check
    assert "duplicate_email_existing_prospect" in method


def test_unknown_dotnet_uniqueness_stays_unreserved_and_recoverable() -> None:
    service = Path("src/ecusa_lead_engine/services/verification.py").read_text()

    assert "except DuplicateLookupUnavailable" in service
    assert '"authoritative_duplicate_lookup_unavailable"' in service
    assert "CandidateStatus.VERIFYING" in service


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


def test_smtp_adapter_has_no_sending_or_legacy_verification_commands() -> None:
    smtp = Path("src/ecusa_lead_engine/verification/smtp.py").read_text().casefold()
    assert ".data(" not in smtp
    assert ".sendmail(" not in smtp
    assert ".vrfy(" not in smtp
    assert ".expn(" not in smtp


def test_smtp_disabled_policy_verifies_only_explicit_mx() -> None:
    verifier = Path("src/ecusa_lead_engine/verification/verifier.py").read_text()

    assert "SMTP_MAILBOX_VERIFICATION_ENABLED" not in verifier
    assert "dns_routing_verified_benchmark" not in verifier
    assert "routing.status is DnsMailStatus.MX" in verifier
    assert '"mx_verified_smtp_disabled"' in verifier
    assert "recipient = await self._smtp.probe" in verifier
    assert 'synthetic = f"ecusa-probe-' in verifier
    assert verifier.count("await self._smtp.probe") == 2
