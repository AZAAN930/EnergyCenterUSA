"""Static SQL Server delivery queue and ownership guards."""

import ast
from pathlib import Path

from ecusa_lead_engine.db.base import Base
from ecusa_lead_engine.repositories.candidates import (
    DELIVERY_CLAIM_BY_ID_SQL,
    DELIVERY_CLAIM_FOR_JOB_SQL,
    DELIVERY_CLAIM_SQL,
)


def test_delivery_claim_is_one_atomic_skip_locked_update() -> None:
    sql = " ".join(str(DELIVERY_CLAIM_SQL).split()).lower()
    assert "top (1)" in sql
    assert "with (updlock, readpast, rowlock)" in sql
    assert "output inserted.id" in sql
    assert "reservation_state = 'reserved'" in sql
    assert "email_classification = 'verified'" in sql
    assert "processing_state in ('pending_delivery', 'retry')" in sql
    assert "delivery_state in ('pending', 'retry')" in sql
    assert "delivery_attempts = delivery_attempts + 1" in sql
    assert "job.status = 'running'" in sql
    assert sql.count("update ") == 1


def test_smoke_claim_can_touch_only_the_requested_candidate() -> None:
    sql = " ".join(str(DELIVERY_CLAIM_BY_ID_SQL).split()).lower()
    assert "candidate.id = :candidate_id" in sql
    assert "reservation_state = 'reserved'" in sql
    assert "email_classification = 'verified'" in sql
    assert "delivery_idempotency_key is not null" in sql
    assert "processing_state in ('pending_delivery', 'retry')" in sql
    assert "delivery_state in ('pending', 'retry')" in sql
    assert "job.status = 'running'" in sql
    assert sql.count("update ") == 1


def test_coordinator_delivery_claim_can_touch_only_the_owned_job() -> None:
    sql = " ".join(str(DELIVERY_CLAIM_FOR_JOB_SQL).split()).lower()

    assert "job_id = :job_id" in sql
    assert "with (updlock, readpast, rowlock)" in sql
    assert "delivery_idempotency_key is not null" in sql
    assert "job.status = 'running'" in sql
    assert sql.count("update ") == 1


def test_delivery_updates_do_not_reserve_again_or_use_domain_dedup() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    delivery_source = source[
        source.index("async def prepare_reserved_for_delivery") : source.index(
            "async def compensate_delivery_duplicate"
        )
    ]
    assert "try_reserve_slot" not in delivery_source
    assert "Candidate.domain" not in delivery_source
    assert "reserved_count=Job.reserved_count + 1" not in delivery_source


def test_duplicate_compensation_is_atomic_idempotent_and_never_decrements_delivery() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text().casefold()
    method = source[source.index("async def compensate_delivery_duplicate") :]

    assert "candidate.processing_state == candidatestatus.delivering.value" in method
    assert "candidate.reservation_state == reservationstatus.reserved.value" in method
    assert "candidate.delivery_state == deliverystatus.delivering.value" in method
    assert "reservation_state=reservationstatus.none.value" in method
    assert "reserved_count=job.reserved_count - 1" in method
    assert "job.reserved_count > job.delivered_count" in method
    assert "delivered_count=job.delivered_count - 1" not in method


def test_suppression_compensation_releases_one_slot_without_decrementing_delivery() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text().casefold()
    method = source[source.index("async def compensate_delivery_suppression") :]

    assert 'rejection_reason="email_suppressed"' in method
    assert "candidate.processing_state == candidatestatus.delivering.value" in method
    assert "candidate.reservation_state == reservationstatus.reserved.value" in method
    assert "candidate.delivery_state == deliverystatus.delivering.value" in method
    assert "reserved_count=job.reserved_count - 1" in method
    assert "job.reserved_count > job.delivered_count" in method
    assert "delivered_count=job.delivered_count - 1" not in method


def test_terminal_delivery_failure_releases_reservation_for_replacement_demand() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text().casefold()
    method = source[
        source.index("async def complete_delivery_failure") : source.index(
            "async def compensate_delivery_duplicate"
        )
    ]

    assert "if not retry:" in method
    assert 'values["reservation_state"] = reservationstatus.none.value' in method
    assert "reserved_count=job.reserved_count - 1" in method
    assert "job.reserved_count > job.delivered_count" in method


def test_job_cancellation_releases_every_undelivered_reservation() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text().casefold()
    method = source[
        source.index("async def cancel_pending_deliveries") : source.index(
            "async def acquire_filter_locks"
        )
    ]

    assert "candidate.reservation_state == reservationstatus.reserved.value" in method
    assert "candidate.delivery_state != deliverystatus.delivered.value" in method
    assert "reservation_state=reservationstatus.none.value" in method
    assert "reserved_count=job.delivered_count" in method


def test_stale_delivery_attempt_exhaustion_uses_the_same_slot_release_path() -> None:
    source = Path("src/ecusa_lead_engine/repositories/candidates.py").read_text()
    method = source[
        source.index("async def recover_stale_deliveries") : source.index(
            "async def claim_next_delivery"
        )
    ]

    assert "complete_delivery_failure(" in method
    assert "retry=False" in method


def test_network_call_is_outside_database_transaction() -> None:
    service = Path("src/ecusa_lead_engine/services/delivery.py").read_text()
    network = service.index("self._client.deliver")
    first_transaction = service.index("async with self._session_factory.begin()")
    finalization_transaction = service.index(
        "async with self._session_factory.begin()", first_transaction + 1
    )
    assert first_transaction < network < finalization_transaction


def test_delivery_logs_do_not_include_headers_tokens_or_response_bodies() -> None:
    tree = ast.parse(Path("src/ecusa_lead_engine/services/delivery.py").read_text())
    completion_logs = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "info"
        and (
            any(
                isinstance(argument, ast.Constant)
                and argument.value == "prospect_delivery_completed"
                for argument in node.args
            )
            or any(
                keyword.arg == "event"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == "prospect_delivery_completed"
                for keyword in node.keywords
            )
        )
    ]
    assert len(completion_logs) == 1
    logged_fields = {keyword.arg for keyword in completion_logs[0].keywords}
    assert {"job_id", "candidate_id", "attempt", "http_status", "disposition"} <= logged_fields
    assert not {"authorization", "headers", "token", "response_body"} & logged_fields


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
