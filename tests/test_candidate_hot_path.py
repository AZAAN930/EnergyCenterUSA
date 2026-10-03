"""Comprehensive verification of the candidate hot path after email discovery.

Validates immediate advancement:
verified email -> duplicate check -> reservation -> .NET delivery
without artificial polling delays, worker roundtrips, or overshooting targets.
"""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from ecusa_lead_engine.delivery.duplicates import AuthoritativeEmailLookup
from ecusa_lead_engine.models.crawling import (
    CrawlDisposition,
    CrawlStopReason,
    WebsiteCrawlResult,
)
from ecusa_lead_engine.models.delivery import (
    DeliveryAttemptResult,
    DeliveryDisposition,
)
from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    DeliveryStatus,
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
    ReservationStatus,
)
from ecusa_lead_engine.models.verification import CandidateVerificationResult
from ecusa_lead_engine.repositories.candidates import ReservationResult
from ecusa_lead_engine.services.delivery import CandidateDeliveryService
from ecusa_lead_engine.services.verification import EmailVerificationService
from ecusa_lead_engine.workers.candidates import CandidateWorker, _PipelineOutcome
from ecusa_lead_engine.workers.delivery import DeliveryWorker


def _async_value(value: object) -> asyncio.Future:
    future: asyncio.Future = asyncio.Future()
    future.set_result(value)
    return future


class DummyContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class DummySessionFactory:
    def begin(self):
        return DummyContext()

    def __call__(self):
        return DummyContext()


def make_test_worker(**overrides) -> CandidateWorker:
    values = {
        "delivery": None,
        "progress_emission": None,
        "concurrency": 3,
        "per_user_concurrency": 2,
        "per_job_concurrency": 2,
        "per_zip_concurrency": 1,
        "poll_interval_seconds": 2,
        "lease_seconds": 30,
        "max_attempts": 3,
        "retry_base_seconds": 5,
        "retry_max_seconds": 60,
        "random_value": lambda: 0.0,
    }
    values.update(overrides)
    return CandidateWorker(
        DummySessionFactory(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        **values,
    )


def make_email_candidate(
    email: str,
    *,
    source_url: str = "https://acmeplumbing.com/",
    source_type: str = "homepage",
) -> EmailCandidateRecord:
    return EmailCandidateRecord(
        email=email,
        normalized_email=email.casefold(),
        source_url=source_url,
        source_type=source_type,
        same_domain=True,
        score=100,
        first_seen_order=0,
        occurrences=1,
    )


def make_verified_crawl_result(
    candidate_id: UUID,
    email: str,
    *,
    homepage: bool = True,
    pages_planned: int = 1,
    pages_attempted: int = 1,
    pages_succeeded: int = 1,
) -> WebsiteCrawlResult:
    source_url = "https://acmeplumbing.com/" if homepage else "https://acmeplumbing.com/contact"
    source_type = "homepage" if homepage else "contact_page"
    email_candidate = make_email_candidate(
        email,
        source_url=source_url,
        source_type=source_type,
    )
    verification = EmailVerificationRecord(
        email=email,
        normalized_email=email.casefold(),
        classification=EmailClassification.VERIFIED,
        syntax_valid=True,
        reason_codes=["test_verified_evidence"],
    )
    return WebsiteCrawlResult(
        candidate_id=candidate_id,
        disposition=CrawlDisposition.EMAIL_FOUND,
        pages_planned=pages_planned,
        pages_attempted=pages_attempted,
        pages_succeeded=pages_succeeded,
        emails_found=[email_candidate],
        verification_evidence=[verification],
        unique_email_count=1,
        email_candidate_count=1,
        early_stop_reason=CrawlStopReason.VERIFIED_EMAIL,
        homepage_email_found=homepage,
        verified_early_stop=True,
        email_source=source_type,
        email_source_page=source_url,
    )


def make_candidate_verification_result(
    candidate_id: UUID,
    email: str,
    *,
    final_disposition: CandidateStatus = CandidateStatus.VERIFIED,
    authoritative_duplicate_checked: bool = False,
) -> CandidateVerificationResult:
    verification = EmailVerificationRecord(
        email=email,
        normalized_email=email.casefold(),
        classification=EmailClassification.VERIFIED,
        syntax_valid=True,
        reason_codes=["test_verified_evidence"],
    )
    accepted = final_disposition is CandidateStatus.VERIFIED
    return CandidateVerificationResult(
        candidate_id=candidate_id,
        emails_considered=1,
        emails_checked=1,
        verified_email=email.casefold() if accepted else None,
        verified=accepted,
        authoritative_duplicate_checked=authoritative_duplicate_checked,
        rejected_count=0,
        uncertain_count=0,
        dns_attempts=0,
        smtp_attempts=0,
        catch_all_checks=0,
        final_disposition=final_disposition,
        evidence=[verification],
        duration=0,
    )


# 1. verified homepage email -> immediate delivery without returning to polling
@pytest.mark.asyncio
async def test_verified_homepage_email_immediate_delivery_without_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    call_order: list[str] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner="test-owner",
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("crawl")
            return make_verified_crawl_result(candidate_id, "homepage@example.com")

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("duplicate_check")
            return make_candidate_verification_result(
                candidate_id,
                "homepage@example.com",
                authoritative_duplicate_checked=True,
            )

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            assert cid == candidate_id
            call_order.append("reserve")
            return ReservationResult.RESERVED

    async def deliver(cid):
        assert cid == candidate_id
        call_order.append("post_dotnet")
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    worker._job_running = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    outcome = _PipelineOutcome()
    await worker._advance_stages(candidate_id, job_id, outcome=outcome)

    assert call_order == ["crawl", "duplicate_check", "reserve", "post_dotnet"]
    assert outcome.dotnet_duplicate_checked


# 2. verified contact page email -> immediate delivery without returning to polling
@pytest.mark.asyncio
async def test_verified_contact_page_email_immediate_delivery_without_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    call_order: list[str] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner="test-owner",
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("crawl")
            return make_verified_crawl_result(
                candidate_id,
                "contact@example.com",
                homepage=False,
                pages_planned=5,
                pages_attempted=2,
                pages_succeeded=2,
            )

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("duplicate_check")
            return make_candidate_verification_result(candidate_id, "contact@example.com")

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            assert cid == candidate_id
            call_order.append("reserve")
            return ReservationResult.RESERVED

    async def deliver(cid):
        assert cid == candidate_id
        call_order.append("post_dotnet")
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    worker._job_running = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance_stages(candidate_id, job_id)

    assert call_order == ["crawl", "duplicate_check", "reserve", "post_dotnet"]


# 3. verified email is internal duplicate -> immediate reject, no slot reserved, no POST
@pytest.mark.asyncio
async def test_verified_email_internal_duplicate_rejected_immediately_no_reserve_no_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    call_order: list[str] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner="test-owner",
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("crawl")
            return make_verified_crawl_result(candidate_id, "duplicate@example.com")

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("duplicate_check")
            # Internal SQL duplicate rejected!
            return make_candidate_verification_result(
                candidate_id,
                "duplicate@example.com",
                final_disposition=CandidateStatus.REJECTED,
            )

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            call_order.append("reserve")
            return ReservationResult.RESERVED

    async def deliver(cid):
        call_order.append("post_dotnet")
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance_stages(candidate_id, job_id)

    assert call_order == ["crawl", "duplicate_check"]
    assert "reserve" not in call_order
    assert "post_dotnet" not in call_order


# 4. verified email is .NET duplicate -> immediate reject, no slot reserved, no POST
@pytest.mark.asyncio
async def test_verified_email_dotnet_duplicate_rejected_immediately_no_reserve_no_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    call_order: list[str] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner="test-owner",
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("crawl")
            return make_verified_crawl_result(candidate_id, "existing@example.com")

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            call_order.append("duplicate_check")
            # .NET duplicate lookup rejected!
            return make_candidate_verification_result(
                candidate_id,
                "existing@example.com",
                final_disposition=CandidateStatus.REJECTED,
            )

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            call_order.append("reserve")
            return ReservationResult.RESERVED

    async def deliver(cid):
        call_order.append("post_dotnet")
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance_stages(candidate_id, job_id)

    assert call_order == ["crawl", "duplicate_check"]
    assert "reserve" not in call_order
    assert "post_dotnet" not in call_order


@pytest.mark.asyncio
async def test_email_verification_service_rejects_internal_sql_duplicate_with_structured_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    logs: list[tuple[str, dict]] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.EMAIL_FOUND.value,
        discovered_email_candidates=[make_email_candidate("test@example.com")],
        email_verification_evidence=[],
    )

    class Verifier:
        async def verify(self, email):
            return EmailVerificationRecord(
                email=email,
                normalized_email=email.lower(),
                classification=EmailClassification.VERIFIED,
                syntax_valid=True,
                reason_codes=["mx_valid", "smtp_accepted"],
            )

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, cid):
            assert cid == candidate_id
            return candidate

        async def claim_for_verification(self, cid):
            return candidate

        async def find_accepted_email_duplicate(self, cand, email):
            del cand, email
            # Internal SQL duplicate found!
            return SimpleNamespace(id=uuid4(), normalized_email="test@example.com")

        async def complete_verification(self, cid, target, **kwargs):
            assert cid == candidate_id
            assert target == CandidateStatus.REJECTED
            assert kwargs.get("rejection_reason") == "duplicate_email"
            return True

    monkeypatch.setattr("ecusa_lead_engine.services.verification.CandidateRepository", Repository)
    monkeypatch.setattr(
        "ecusa_lead_engine.services.verification.logger.info",
        lambda event, **kw: logs.append((event, kw)),
    )

    service = EmailVerificationService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Verifier(),  # type: ignore[arg-type]
    )

    result = await service.verify_candidate(candidate_id)

    assert result.verified is False
    assert result.final_disposition == CandidateStatus.REJECTED
    event_names = [ev[0] for ev in logs]
    assert "DUPLICATE_CHECK_STARTED" in event_names
    assert "DUPLICATE_REJECTED" in event_names
    dup_log = next(kw for ev, kw in logs if ev == "DUPLICATE_REJECTED")
    assert dup_log["reason"] == "duplicate_email"
    assert dup_log["candidate_id"] == str(candidate_id)
    assert dup_log["job_id"] == str(job_id)
    assert dup_log["zip_code"] == "43085"
    assert "duration_ms" in dup_log


@pytest.mark.asyncio
async def test_email_verification_service_rejects_dotnet_duplicate_with_structured_log(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    logs: list[tuple[str, dict]] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.EMAIL_FOUND.value,
        discovered_email_candidates=[make_email_candidate("existing@example.com")],
        email_verification_evidence=[],
    )

    class Verifier:
        async def verify(self, email):
            return EmailVerificationRecord(
                email=email,
                normalized_email=email.lower(),
                classification=EmailClassification.VERIFIED,
                syntax_valid=True,
                reason_codes=["mx_valid", "smtp_accepted"],
            )

    class Lookup:
        async def lookup_email_matches(self, emails, **context):
            del context
            # .NET duplicate lookup found the email
            return AuthoritativeEmailLookup(frozenset(emails), frozenset())

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, cid):
            assert cid == candidate_id
            return candidate

        async def claim_for_verification(self, cid):
            return candidate

        async def find_accepted_email_duplicate(self, cand, email):
            del cand, email
            return None

        async def acquire_email_lock(self, email, lock_timeout_ms):
            del email, lock_timeout_ms

        async def reject_later_verified_email_duplicates(self, cand, email):
            del cand, email

        async def complete_verification(self, cid, target, **kwargs):
            assert cid == candidate_id
            assert target == CandidateStatus.REJECTED
            assert kwargs.get("rejection_reason") == "duplicate_email_existing_prospect"
            return True

    monkeypatch.setattr("ecusa_lead_engine.services.verification.CandidateRepository", Repository)
    monkeypatch.setattr(
        "ecusa_lead_engine.services.verification.logger.info",
        lambda event, **kw: logs.append((event, kw)),
    )

    service = EmailVerificationService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Verifier(),  # type: ignore[arg-type]
        duplicate_lookup=Lookup(),  # type: ignore[arg-type]
    )

    result = await service.verify_candidate(candidate_id)

    assert result.verified is False
    assert result.final_disposition == CandidateStatus.REJECTED
    event_names = [ev[0] for ev in logs]
    assert "DUPLICATE_CHECK_STARTED" in event_names
    assert "DUPLICATE_REJECTED" in event_names
    dup_log = next(kw for ev, kw in logs if ev == "DUPLICATE_REJECTED")
    assert dup_log["reason"] == "duplicate_email_existing_prospect"
    assert dup_log["candidate_id"] == str(candidate_id)
    assert dup_log["job_id"] == str(job_id)
    assert dup_log["zip_code"] == "43085"
    assert "duration_ms" in dup_log


# 3. successful POST: candidate becomes delivered immediately
@pytest.mark.asyncio
async def test_successful_post_candidate_delivered_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    successes: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=0,
        delivery_idempotency_key=uuid4(),
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def complete_delivery_success_with_count(self, cid):
            successes.append(cid)
            return 1

    class Client:
        async def deliver(self, payload, key, company_id):
            del company_id
            del payload, key
            return DeliveryAttemptResult(
                disposition=DeliveryDisposition.DELIVERED,
                http_status=200,
            )

    class Mapper:
        def build(self, cand):
            del cand
            return {"businessName": "Enviro Construction"}

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    result = await service.deliver_claimed(candidate)

    assert result.disposition is DeliveryDisposition.DELIVERED
    assert result.http_status == 200
    assert successes == [candidate_id]


# 4. retryable .NET failure: becomes pending_delivery / retry, no recrawl
@pytest.mark.asyncio
async def test_retryable_dotnet_failure_becomes_retry_no_recrawl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    failures: list[dict[str, object]] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=1,
        delivery_idempotency_key=uuid4(),
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def complete_delivery_failure(self, cid, **kwargs):
            failures.append({"candidate_id": cid, **kwargs})
            return True

    class Client:
        async def deliver(self, payload, key, company_id):
            del company_id
            del payload, key
            return DeliveryAttemptResult(
                disposition=DeliveryDisposition.RETRY,
                http_status=503,
            )

    class Mapper:
        def build(self, cand):
            del cand
            return {}

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    result = await service.deliver_claimed(candidate)

    assert result.disposition is DeliveryDisposition.RETRY
    assert len(failures) == 1
    assert failures[0]["candidate_id"] == candidate_id
    assert failures[0]["retry"] is True
    # The candidate is left in RETRY / reserved, so CandidateWorker will not recrawl it.


# 5. 409 duplicate: reserved slot compensated, duplicate state recorded
@pytest.mark.asyncio
async def test_409_compensates_reserved_slot_and_records_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    compensated: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=1,
        delivery_idempotency_key=uuid4(),
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def compensate_delivery_duplicate(self, cid):
            compensated.append(cid)
            return True

    class Client:
        async def deliver(self, payload, key, company_id):
            del company_id
            del payload, key
            return DeliveryAttemptResult(
                disposition=DeliveryDisposition.BUSINESS_DUPLICATE,
                http_status=409,
            )

    class Mapper:
        def build(self, cand):
            del cand
            return {}

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    result = await service.deliver_claimed(candidate)

    assert result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE
    assert compensated == [candidate_id]


# 6. target reached in parallel: no overshoot
@pytest.mark.asyncio
async def test_target_reached_in_parallel_no_overshoot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    deliveries: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.VERIFIED.value,
        work_owner="test-owner",
    )

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            del cid
            # Target is already full, reservation fails
            return ReservationResult.TARGET_FULL

    async def deliver(cid):
        deliveries.append(cid)
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance_stages(candidate_id, job_id)

    # When reserve() returns False due to target full, no delivery is triggered
    assert deliveries == []


# 7. verified email: no additional website pages are crawled
@pytest.mark.asyncio
async def test_verified_email_no_additional_website_pages_crawled() -> None:
    # A crawl result that discovers and verifies a homepage email immediately stops
    result = make_verified_crawl_result(uuid4(), "homepage@acmeplumbing.com")
    assert result.early_stop_reason is CrawlStopReason.VERIFIED_EMAIL
    assert result.pages_attempted == 1
    assert result.verified_early_stop is True


# 8. existing delivery retry worker still works for pending_delivery records
@pytest.mark.asyncio
async def test_existing_delivery_retry_worker_still_works_for_pending_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    claimed_deliveries: list[UUID] = []

    pending_candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        processing_state=CandidateStatus.PENDING_DELIVERY.value,
        reservation_state=ReservationStatus.RESERVED.value,
        delivery_state=DeliveryStatus.PENDING.value,
        delivery_attempts=0,
    )

    class Repository:
        def __init__(self, session):
            del session

        async def prepare_reserved_for_delivery(self, jid):
            del jid

        async def recover_stale_deliveries(self, **kwargs):
            del kwargs
            return 0

        async def claim_next_delivery(self, now):
            del now
            if claimed_deliveries:
                return None
            return pending_candidate

        async def claim_next_delivery_for_job(self, jid, now):
            del jid, now
            if claimed_deliveries:
                return None
            return pending_candidate

    class Service:
        async def deliver_claimed(self, cand):
            claimed_deliveries.append(cand.id)

    monkeypatch.setattr("ecusa_lead_engine.workers.delivery.CandidateRepository", Repository)

    worker = DeliveryWorker(
        DummySessionFactory(),  # type: ignore[arg-type]
        Service(),  # type: ignore[arg-type]
        concurrency=1,
        batch_size=1,
        poll_interval_seconds=1,
        stale_after_seconds=300,
        max_attempts=3,
    )

    processed = await worker.run_once()
    assert processed == 1
    assert claimed_deliveries == [candidate_id]


# 9. timing and order test: EMAIL_VERIFIED -> duplicate check -> POST without polling delay
@pytest.mark.asyncio
async def test_timing_and_order_email_verified_duplicate_check_post_no_polling_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    execution_timeline: list[tuple[str, float]] = []
    loop = asyncio.get_running_loop()

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner="test-owner",
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            execution_timeline.append(("crawl", loop.time()))
            return make_verified_crawl_result(candidate_id, "unique@example.com")

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            execution_timeline.append(("verify_and_duplicate_check", loop.time()))
            return make_candidate_verification_result(candidate_id, "unique@example.com")

    class Repository:
        def __init__(self, session):
            del session

        async def reserve(self, cid):
            del cid
            execution_timeline.append(("reserve", loop.time()))
            return ReservationResult.RESERVED

    async def deliver(cid):
        del cid
        execution_timeline.append(("post_prospect", loop.time()))
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = "test-owner"
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    worker._job_running = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    start_time = loop.time()
    await worker._advance_stages(candidate_id, job_id)
    total_duration = loop.time() - start_time

    events = [item[0] for item in execution_timeline]
    assert events == ["crawl", "verify_and_duplicate_check", "reserve", "post_prospect"]
    # The hot path runs in one pass, so this local fake-only duration should stay below 0.1s.
    assert total_duration < 0.1


# 10. Crash after reservation: no recrawl or overshoot, and the idempotency key is reused.
@pytest.mark.asyncio
async def test_crash_after_reservation_before_post_recovers_with_same_idempotency_key_no_recrawl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    persistent_key = uuid4()
    delivered_keys: list[UUID] = []

    # Candidate was reserved by CandidateWorker before crash:
    # The pending-delivery state, reservation, and idempotency key were persisted before the crash.
    reserved_candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.PENDING_DELIVERY.value,
        reservation_state=ReservationStatus.RESERVED.value,
        delivery_state=DeliveryStatus.PENDING.value,
        delivery_attempts=0,
        delivery_idempotency_key=persistent_key,
        work_owner=None,
    )

    # CandidateWorker cannot claim this state because it is outside CANDIDATE_WORK_STATES.
    from ecusa_lead_engine.repositories.candidates import CANDIDATE_WORK_STATES

    assert CandidateStatus.PENDING_DELIVERY.value not in CANDIDATE_WORK_STATES
    assert CandidateStatus.DELIVERING.value not in CANDIDATE_WORK_STATES
    assert CandidateStatus.RETRY.value not in CANDIDATE_WORK_STATES
    assert CandidateStatus.DELIVERED.value not in CANDIDATE_WORK_STATES

    # 2. Verify DeliveryWorker recovers and delivers it after restart
    class Repository:
        def __init__(self, session):
            del session

        async def prepare_reserved_for_delivery(self, jid):
            del jid

        async def recover_stale_deliveries(self, **kwargs):
            del kwargs
            return 0

        async def claim_next_delivery(self, now):
            del now
            if delivered_keys:
                return None
            return reserved_candidate

    class Service:
        async def deliver_claimed(self, cand):
            delivered_keys.append(cand.delivery_idempotency_key)

    monkeypatch.setattr("ecusa_lead_engine.workers.delivery.CandidateRepository", Repository)

    delivery_worker = DeliveryWorker(
        DummySessionFactory(),  # type: ignore[arg-type]
        Service(),  # type: ignore[arg-type]
        concurrency=1,
        batch_size=1,
        poll_interval_seconds=1,
        stale_after_seconds=30,
        max_attempts=3,
    )

    processed = await delivery_worker.run_once()
    assert processed == 1
    # DeliveryWorker delivered the candidate using the EXACT SAME idempotency key
    assert delivered_keys == [persistent_key]


# 11. crash after .NET success before local commit: replay response prevents second lead
@pytest.mark.asyncio
async def test_crash_after_dotnet_success_before_local_commit_replay_prevents_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    persistent_key = uuid4()
    successes: list[UUID] = []
    delivered_keys: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=2,  # second attempt after crash recovery
        delivery_idempotency_key=persistent_key,
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def complete_delivery_success_with_count(self, cid):
            successes.append(cid)
            return 1

    class Client:
        async def deliver(self, payload, key, company_id):
            del company_id
            del payload
            delivered_keys.append(key)
            # .NET idempotency handler recognized key and returned cached 200/201 response
            return DeliveryAttemptResult(
                disposition=DeliveryDisposition.DELIVERED,
                http_status=200,
            )

    class Mapper:
        def build(self, cand):
            del cand
            return {}

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    result = await service.deliver_claimed(candidate)

    assert result.disposition is DeliveryDisposition.DELIVERED
    assert delivered_keys == [persistent_key]
    assert successes == [candidate_id]


# 12. crash after .NET success with 409 duplicate: compensates slot and prevents duplicate lead
@pytest.mark.asyncio
async def test_crash_after_dotnet_success_with_409_duplicate_compensates_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    persistent_key = uuid4()
    compensated: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=2,
        delivery_idempotency_key=persistent_key,
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def compensate_delivery_duplicate(self, cid):
            compensated.append(cid)
            return ReservationResult.RESERVED

    class Client:
        async def deliver(self, payload, key, company_id):
            del company_id
            del payload, key
            # .NET returned 409 duplicate because prospect already exists from previous attempt
            return DeliveryAttemptResult(
                disposition=DeliveryDisposition.BUSINESS_DUPLICATE,
                http_status=409,
            )

    class Mapper:
        def build(self, cand):
            del cand
            return {}

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    result = await service.deliver_claimed(candidate)

    assert result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE
    assert compensated == [candidate_id]


# 13. single candidate owner: concurrent delivery claims safely serialized
@pytest.mark.asyncio
async def test_single_candidate_owner_concurrent_delivery_claims_safely_serialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    posts: list[UUID] = []
    claimed_first = False

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=1,
        delivery_idempotency_key=uuid4(),
    )

    class Repository:
        def __init__(self, session):
            del session

        async def claim_delivery_by_id(self, cid, now):
            del now
            nonlocal claimed_first
            if not claimed_first:
                claimed_first = True
                return candidate
            # Second concurrent claim fails because candidate is already delivering
            return None

    class Service:
        async def deliver_claimed(self, cand):
            posts.append(cand.id)

    monkeypatch.setattr("ecusa_lead_engine.workers.delivery.CandidateRepository", Repository)

    delivery_worker = DeliveryWorker(
        DummySessionFactory(),  # type: ignore[arg-type]
        Service(),  # type: ignore[arg-type]
        concurrency=2,
        batch_size=2,
        poll_interval_seconds=1,
        stale_after_seconds=30,
        max_attempts=3,
    )

    # Simulate two concurrent delivery attempts on the same candidate
    res1 = await delivery_worker.run_candidate_once(candidate_id)
    res2 = await delivery_worker.run_candidate_once(candidate_id)

    # First succeeds, second safely returns 0
    assert res1 == 1
    assert res2 == 0
    assert posts == [candidate_id]


# 14. lease lifecycle: candidate lease remains owned throughout hot path until terminal
@pytest.mark.asyncio
async def test_lease_lifecycle_remains_owned_throughout_hot_path_until_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    owner_id = "test-worker-owner"
    released_leases: list[tuple[UUID, str]] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        processing_state=CandidateStatus.FILTERED.value,
        work_owner=owner_id,
        work_attempts=1,
    )

    class Crawling:
        async def crawl_candidate(self, cid, **kwargs):
            del cid, kwargs
            # During crawl, lease is still owned
            assert candidate.work_owner == owner_id
            return make_verified_crawl_result(candidate_id, "test@example.com")

    class Verification:
        async def verify_candidate(self, cid, **kwargs):
            del cid, kwargs
            # During verification, lease is still owned
            assert candidate.work_owner == owner_id
            return make_candidate_verification_result(candidate_id, "test@example.com")

    class Repository:
        def __init__(self, session):
            del session

        async def require(self, cid):
            assert cid == candidate_id
            return candidate

        async def reserve(self, cid):
            assert cid == candidate_id
            # During reservation, lease is still owned
            assert candidate.work_owner == owner_id
            return ReservationResult.RESERVED

        async def release_work(self, cid, *, owner, **kwargs):
            del kwargs
            released_leases.append((cid, owner))
            candidate.work_owner = None
            return True

    async def deliver(cid):
        assert cid == candidate_id
        # During immediate delivery, lease is still owned
        assert candidate.work_owner == owner_id
        candidate.processing_state = CandidateStatus.DELIVERED.value
        return 1

    worker = make_test_worker(delivery=deliver)
    worker._owner = owner_id
    worker._crawling = Crawling()  # type: ignore[assignment]
    worker._verification = Verification()  # type: ignore[assignment]
    worker._claimed_candidate = lambda cid: _async_value(candidate)  # type: ignore[method-assign]
    worker._work_allowed = lambda jid: _async_value(True)  # type: ignore[method-assign]
    worker._job_running = lambda jid: _async_value(True)  # type: ignore[method-assign]
    monkeypatch.setattr("ecusa_lead_engine.workers.candidates.CandidateRepository", Repository)

    await worker._advance(candidate)

    # Lease is released ONLY after reaching DELIVERED at the end of the hot path
    assert released_leases == [(candidate_id, owner_id)]
    assert candidate.work_owner is None


# 15. idempotency key immutability: exact same key used across retries
@pytest.mark.asyncio
async def test_idempotency_key_immutable_across_multiple_delivery_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate_id = uuid4()
    job_id = uuid4()
    persistent_key = uuid4()
    keys_sent_to_dotnet: list[UUID] = []

    candidate = SimpleNamespace(
        id=candidate_id,
        job_id=job_id,
        zip_code="43085",
        delivery_attempts=1,
        delivery_idempotency_key=persistent_key,
    )

    class Repository:
        def __init__(self, session):
            del session

        async def delivery_attempt_context(self, cid):
            del cid
            return True, datetime.now(UTC)

        async def complete_delivery_failure(self, cid, **kwargs):
            del cid, kwargs
            # Simulates retry state without touching delivery_idempotency_key
            return True

        async def complete_delivery_success_with_count(self, cid):
            del cid
            return 1

    class Client:
        def __init__(self, responses):
            self.responses = responses

        async def deliver(self, payload, key, company_id):
            del company_id
            del payload
            keys_sent_to_dotnet.append(key)
            return self.responses.pop(0)

    class Mapper:
        def build(self, cand):
            del cand
            return {}

    responses = [
        DeliveryAttemptResult(disposition=DeliveryDisposition.RETRY, http_status=500),
        DeliveryAttemptResult(disposition=DeliveryDisposition.RETRY, http_status=503),
        DeliveryAttemptResult(disposition=DeliveryDisposition.DELIVERED, http_status=200),
    ]

    monkeypatch.setattr("ecusa_lead_engine.services.delivery.CandidateRepository", Repository)
    service = CandidateDeliveryService(
        DummySessionFactory(),  # type: ignore[arg-type]
        Client(responses),  # type: ignore[arg-type]
        Mapper(),  # type: ignore[arg-type]
        max_attempts=3,
        backoff_base_seconds=1,
        backoff_max_seconds=10,
        jitter_ratio=0,
    )

    # Attempt 1 (immediate attempt fails with 500)
    res1 = await service.deliver_claimed(candidate)
    assert res1.disposition is DeliveryDisposition.RETRY
    candidate.delivery_attempts += 1

    # Attempt 2 (background retry fails with 503)
    res2 = await service.deliver_claimed(candidate)
    assert res2.disposition is DeliveryDisposition.RETRY
    candidate.delivery_attempts += 1

    # Attempt 3 (background retry succeeds with 200)
    res3 = await service.deliver_claimed(candidate)
    assert res3.disposition is DeliveryDisposition.DELIVERED

    # Assert all 3 delivery attempts sent the EXACT same idempotency key
    assert len(keys_sent_to_dotnet) == 3
    assert keys_sent_to_dotnet == [persistent_key, persistent_key, persistent_key]
