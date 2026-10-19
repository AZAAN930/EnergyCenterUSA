"""Durable delivery service tests with no database or network access."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from ecusa_lead_engine.delivery.mapping import ProspectMappingError
from ecusa_lead_engine.models.delivery import DeliveryAttemptResult, DeliveryDisposition
from ecusa_lead_engine.services.delivery import CandidateDeliveryService

KEY = UUID("00000000-0000-0000-0000-000000000123")
CANDIDATE_ID = UUID("00000000-0000-0000-0000-000000000456")
JOB_ID = UUID("00000000-0000-0000-0000-000000000789")
COMPANY_ID = UUID("00000000-0000-0000-0000-000000000321")


class Transaction:
    def __init__(self, owner: SessionFactory) -> None:
        self.owner = owner

    async def __aenter__(self) -> object:
        self.owner.active = True
        return object()

    async def __aexit__(self, *args: object) -> None:
        self.owner.active = False


class SessionFactory:
    def __init__(self) -> None:
        self.active = False

    def begin(self) -> Transaction:
        return Transaction(self)


class Repository:
    def __init__(self) -> None:
        self.successes: list[UUID] = []
        self.failures: list[dict[str, object]] = []
        self.compensated: list[UUID] = []
        self.active = True

    async def delivery_attempt_context(
        self,
        candidate_id: UUID,
    ) -> tuple[bool, datetime]:
        del candidate_id
        return self.active, datetime(2026, 9, 7, tzinfo=UTC)

    async def complete_delivery_success_with_count(self, candidate_id: UUID) -> int:
        self.successes.append(candidate_id)
        return 1

    async def complete_delivery_failure(self, candidate_id: UUID, **values: object) -> bool:
        self.failures.append({"candidate_id": candidate_id, **values})
        return True

    async def compensate_delivery_duplicate(self, candidate_id: UUID) -> bool:
        self.compensated.append(candidate_id)
        return True

    async def compensate_delivery_suppression(self, candidate_id: UUID) -> bool:
        self.compensated.append(candidate_id)
        return True


class Mapper:
    def build(
        self, candidate: object, *, business_types: list[str] | None = None
    ) -> dict[str, str]:
        return {}


class FailingMapper:
    def build(
        self, candidate: object, *, business_types: list[str] | None = None
    ) -> dict[str, str]:
        raise ProspectMappingError("missing_type")


class Client:
    def __init__(
        self,
        factory: SessionFactory,
        results: list[DeliveryAttemptResult],
    ) -> None:
        self.factory = factory
        self.results = results
        self.keys: list[UUID] = []

    async def deliver(self, payload: object, key: UUID, company_id: UUID) -> DeliveryAttemptResult:
        assert not self.factory.active
        assert company_id == COMPANY_ID
        self.keys.append(key)
        return self.results.pop(0)


def candidate(attempts: int = 1):
    return SimpleNamespace(
        id=CANDIDATE_ID,
        job_id=JOB_ID,
        company_id=COMPANY_ID,
        delivery_attempts=attempts,
        delivery_idempotency_key=KEY,
    )


def service(factory: SessionFactory, client: Client) -> CandidateDeliveryService:
    return CandidateDeliveryService(
        factory,
        client,
        Mapper(),
        max_attempts=3,
        backoff_base_seconds=10,
        backoff_max_seconds=100,
        jitter_ratio=0,
        random_value=lambda: 0,
    )


@pytest.mark.asyncio
async def test_success_finalizes_and_network_is_outside_transaction(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [DeliveryAttemptResult(disposition=DeliveryDisposition.DELIVERED, http_status=201)],
    )
    await service(factory, client).deliver_claimed(candidate())
    assert repository.successes == [CANDIDATE_ID]
    assert repository.failures == []


@pytest.mark.asyncio
async def test_success_emits_progress_only_after_delivery_commit(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [DeliveryAttemptResult(disposition=DeliveryDisposition.DELIVERED, http_status=201)],
    )
    calls: list[UUID] = []

    async def emit(job_id: UUID) -> bool:
        assert factory.active is False
        calls.append(job_id)
        return True

    delivery = CandidateDeliveryService(
        factory,
        client,
        Mapper(),
        max_attempts=3,
        backoff_base_seconds=10,
        backoff_max_seconds=100,
        jitter_ratio=0,
        progress_emission=emit,
    )

    await delivery.deliver_claimed(candidate())

    assert calls == [JOB_ID]


@pytest.mark.asyncio
async def test_retry_survives_reload_with_same_idempotency_key(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [
            DeliveryAttemptResult(disposition=DeliveryDisposition.RETRY),
            DeliveryAttemptResult(disposition=DeliveryDisposition.RETRY),
        ],
    )
    delivery = service(factory, client)
    await delivery.deliver_claimed(candidate(1))
    await delivery.deliver_claimed(candidate(2))
    assert client.keys == [KEY, KEY]
    assert all(failure["retry"] is True for failure in repository.failures)


@pytest.mark.asyncio
async def test_max_attempt_exhaustion_is_terminal_and_durable(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [DeliveryAttemptResult(disposition=DeliveryDisposition.RETRY, http_status=503)],
    )
    await service(factory, client).deliver_claimed(candidate(3))
    assert repository.failures[0]["retry"] is False
    assert repository.failures[0]["next_attempt_at"] is None


@pytest.mark.asyncio
async def test_contract_conflict_is_terminal_not_delivered(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [DeliveryAttemptResult(disposition=DeliveryDisposition.CONFLICT, http_status=409)],
    )
    await service(factory, client).deliver_claimed(candidate())
    assert repository.successes == []
    assert repository.failures[0]["retry"] is False


@pytest.mark.asyncio
async def test_business_duplicate_compensates_instead_of_retrying_or_delivering(
    monkeypatch,
) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [
            DeliveryAttemptResult(
                disposition=DeliveryDisposition.BUSINESS_DUPLICATE,
                http_status=409,
            )
        ],
    )

    result = await service(factory, client).deliver_claimed(candidate())

    assert result.disposition is DeliveryDisposition.BUSINESS_DUPLICATE
    assert repository.compensated == [CANDIDATE_ID]
    assert repository.successes == []
    assert repository.failures == []


@pytest.mark.asyncio
async def test_email_suppression_compensates_instead_of_consuming_target_slot(
    monkeypatch,
) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(
        factory,
        [
            DeliveryAttemptResult(
                disposition=DeliveryDisposition.EMAIL_SUPPRESSED,
                http_status=409,
            )
        ],
    )

    result = await service(factory, client).deliver_claimed(candidate())

    assert result.disposition is DeliveryDisposition.EMAIL_SUPPRESSED
    assert repository.compensated == [CANDIDATE_ID]
    assert repository.successes == []
    assert repository.failures == []


@pytest.mark.asyncio
async def test_mapping_failure_is_terminal_before_http(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(factory, [])
    delivery = CandidateDeliveryService(
        factory,
        client,
        FailingMapper(),
        max_attempts=3,
        backoff_base_seconds=10,
        backoff_max_seconds=100,
        jitter_ratio=0,
    )
    result = await delivery.deliver_claimed(candidate())
    assert result.detail == "payload_mapping_failed:missing_type"
    assert client.keys == []
    assert repository.failures[0]["retry"] is False


@pytest.mark.asyncio
async def test_cancelled_job_never_starts_claimed_delivery(monkeypatch) -> None:
    factory = SessionFactory()
    repository = Repository()
    repository.active = False
    monkeypatch.setattr(
        "ecusa_lead_engine.services.delivery.CandidateRepository",
        lambda session: repository,
    )
    client = Client(factory, [])

    result = await service(factory, client).deliver_claimed(candidate())

    assert result.detail == "job_not_running"
    assert client.keys == []
    assert repository.successes == []
    assert repository.failures == []
