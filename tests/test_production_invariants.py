"""Phase 1 guards for production verification, identity, ownership, and contracts."""

from pathlib import Path

import pytest
from email_validator import EmailNotValidError
from pydantic import SecretStr, ValidationError

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.db.base import Base
from ecusa_lead_engine.verification.syntax import normalize_email_address


def test_shared_email_identity_is_case_insensitive_without_alias_rewriting() -> None:
    assert normalize_email_address(" Sales.Team+Ohio@EXAMPLE.com ") == (
        "sales.team+ohio@example.com"
    )


def test_shared_email_identity_rejects_invalid_input() -> None:
    with pytest.raises(EmailNotValidError):
        normalize_email_address("not-an-email")


def test_extraction_and_verification_use_the_shared_email_identity() -> None:
    extraction = Path("src/ecusa_lead_engine/crawling/extraction.py").read_text()
    syntax = Path("src/ecusa_lead_engine/verification/syntax.py").read_text()

    assert "normalize_email_address(candidate)" in extraction
    assert "normalized = normalize_email_address(email)" in syntax
    assert "casefold()" in syntax
    assert "removeprefix" not in syntax
    assert 'replace(".", "")' not in syntax


def test_production_allows_optional_smtp_without_a_record_verification() -> None:
    verifier = Path("src/ecusa_lead_engine/verification/verifier.py").read_text()
    config = Path("src/ecusa_lead_engine/core/config.py").read_text()

    assert "dns_routing_verified_benchmark" not in verifier
    assert "SMTP_MAILBOX_VERIFICATION_ENABLED" not in verifier
    assert '"mx_verified_smtp_disabled"' in verifier
    assert "routing.status is DnsMailStatus.MX" in verifier
    assert "production_worker and not self.smtp_verification_enabled" not in config
    assert config.count("and self.smtp_verification_enabled") == 3
    production = {
        "environment": "production",
        "sql_server_host": "db",
        "sql_server_database": "ECUSA",
        "sql_server_username": "worker",
        "sql_server_password": SecretStr("secret"),
        "serper_api_key": SecretStr("serper"),
        "dotnet_duplicate_lookup_enabled": True,
        "dotnet_base_url": "https://dotnet.internal",
        "dotnet_auth_identifier": "scraper",
        "dotnet_auth_password": SecretStr("secret"),
        "_env_file": None,
    }
    with pytest.raises(ValidationError, match="CANDIDATE_WORKER_ENABLED"):
        Settings(**production, job_worker_enabled=True)
    temporal = Settings(**production, temporal_dispatch_enabled=True)
    assert temporal.candidate_worker_enabled is False


def test_python_metadata_owns_only_lead_scraper_tables() -> None:
    assert set(Base.metadata.tables) == {
        "lead_scraper.jobs",
        "lead_scraper.candidates",
        "lead_scraper.schedules",
        "lead_scraper.conversations",
    }
    assert not any(
        name.startswith(("lead_management.", "auth.", "app_config."))
        for name in Base.metadata.tables
    )


def test_expected_forward_migrations_are_present() -> None:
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


def test_duplicate_contract_requires_lookup_atomic_uniqueness_and_idempotency() -> None:
    contract = Path("docs/dotnet_duplicate_contract.md").read_text().casefold()

    assert "duplicates:lookup" in contract
    assert "normalized-email uniqueness" in contract
    assert "idempotency-key" in contract
    assert "lookup alone is not" in contract
    assert "production rollout is blocked" in contract


def test_reservation_remains_one_conditional_atomic_update() -> None:
    jobs = Path("src/ecusa_lead_engine/repositories/jobs.py").read_text()
    candidates = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()

    assert "Job.reserved_count < Job.requested_total" in jobs
    assert "Job.reserved_count + 1" in jobs
    assert "try_reserve_slot(job_id)" in candidates
    assert "delivery_idempotency_key=uuid4()" in candidates
