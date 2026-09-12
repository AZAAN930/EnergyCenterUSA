"""Safety tests for the explicit one-candidate delivery smoke tool."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from scripts.delivery_smoke import (
    SMOKE_EMAIL_PREFIX,
    confirm_live_delivery,
    delivery_ineligibility_reasons,
    print_dry_run,
    sanitized_target_url,
    smoke_candidate_values,
    smoke_email,
    smoke_email_candidate,
    smoke_job_values,
    smoke_verification_evidence,
)

from ecusa_lead_engine.delivery.mapping import ProspectPayloadMapper
from ecusa_lead_engine.models.persistence import (
    CandidateCreate,
    EmailCandidateRecord,
    EmailVerificationRecord,
    JobCreate,
)

CANDIDATE_ID = UUID("00000000-0000-0000-0000-000000000456")
JOB_ID = UUID("00000000-0000-0000-0000-000000000789")
KEY = UUID("00000000-0000-0000-0000-000000000123")
NOW = datetime(2026, 9, 7, 12, 0, tzinfo=UTC)


def candidate(**overrides: object) -> SimpleNamespace:
    values = {
        "id": CANDIDATE_ID,
        "job_id": JOB_ID,
        "normalized_business_name": "acme heating",
        "category": "HVAC Contractor",
        "phone": "614-555-0100",
        "normalized_phone": "+16145550100",
        "final_verified_email": "Sales@example.com",
        "address": "1 Main St, Columbus, OH 43001",
        "normalized_address": "1 main st columbus oh 43001",
        "zip_code": "43001",
        "processing_state": "pending_delivery",
        "reservation_state": "reserved",
        "email_classification": "verified",
        "delivery_state": "pending",
        "delivery_idempotency_key": KEY,
        "next_delivery_attempt_at": None,
        "password": "must-not-print",
        "access_token": "must-not-print",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_dry_run_maps_without_authentication_or_network_and_hides_secrets() -> None:
    output: list[str] = []
    eligible, payload = print_dry_run(
        candidate(),
        ProspectPayloadMapper(),
        "https://backend.example/api/prospects",
        now=NOW,
        output=output.append,
    )
    rendered = "\n".join(output)
    assert eligible is True
    assert payload is not None
    assert "acme heating" in rendered
    assert "must-not-print" not in rendered
    assert "Authorization" not in rendered
    assert "access_token" not in rendered


def test_ineligible_candidate_is_refused() -> None:
    reasons = delivery_ineligibility_reasons(
        candidate(
            processing_state="rejected",
            reservation_state="none",
            email_classification="uncertain",
            delivery_state="not_ready",
            final_verified_email=None,
        ),
        NOW,
    )
    assert {
        "not_reserved",
        "email_not_verified",
        "missing_verified_email",
        "processing_state_not_deliverable",
        "delivery_state_not_deliverable",
    } <= set(reasons)


def test_retry_must_be_due() -> None:
    reasons = delivery_ineligibility_reasons(
        candidate(
            processing_state="retry",
            delivery_state="retry",
            next_delivery_attempt_at=(NOW + timedelta(minutes=1)).replace(tzinfo=None),
        ),
        NOW,
    )
    assert reasons == ["retry_not_due"]


def test_live_confirmation_requires_exact_deliver_word() -> None:
    assert confirm_live_delivery(lambda prompt: "DELIVER") is True
    assert confirm_live_delivery(lambda prompt: "deliver") is False
    assert confirm_live_delivery(lambda prompt: "yes") is False


def test_target_url_removes_accidental_user_information() -> None:
    assert (
        sanitized_target_url("https://user:password@backend.example.com", "/api/prospects")
        == "https://backend.example.com/api/prospects"
    )


def test_live_path_uses_exact_claim_service_and_persisted_key() -> None:
    source = Path("scripts/delivery_smoke.py").read_text()
    live_source = source[source.index("async def run_delivery") : source.index("def main")]
    assert "claim_delivery_by_id(candidate_id, now)" in live_source
    assert "CandidateDeliveryService(" in live_source
    assert "DeliveryWorker" not in live_source
    assert "claim_next_delivery" not in live_source
    assert "uuid4" not in live_source


def test_seed_values_use_the_real_typed_persistence_contracts() -> None:
    job = smoke_job_values()
    email = smoke_email(JOB_ID)
    candidate_values = smoke_candidate_values(JOB_ID, email)
    email_candidate = smoke_email_candidate(email)
    evidence = smoke_verification_evidence(email, NOW)
    assert isinstance(job, JobCreate)
    assert job.requested_total == 1
    assert isinstance(candidate_values, CandidateCreate)
    assert isinstance(email_candidate, EmailCandidateRecord)
    assert isinstance(evidence, EmailVerificationRecord)
    assert candidate_values.discovered_email_candidates == [email_candidate]
    assert evidence.email == email
    assert email.startswith(SMOKE_EMAIL_PREFIX)


def test_seed_mode_uses_repositories_and_never_contacts_authentication_or_raw_insert() -> None:
    source = Path("scripts/delivery_smoke.py").read_text()
    seed_source = source[
        source.index("async def create_test_candidate") : source.index(
            "async def delete_test_candidate"
        )
    ]
    assert "JobRepository(session).create" in seed_source
    assert "repository.create" in seed_source
    assert "repository.record_verified" in seed_source
    assert "repository.reserve" in seed_source
    assert "DotNetTokenProvider" not in seed_source
    assert "httpx.AsyncClient" not in seed_source
    assert "INSERT " not in seed_source.upper()
