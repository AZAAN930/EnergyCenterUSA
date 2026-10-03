"""Behavioral coverage for authoritative and same-execution email deduplication."""

from types import SimpleNamespace
from typing import ClassVar
from uuid import UUID, uuid4

import pytest

from ecusa_lead_engine.delivery.duplicates import (
    AuthoritativeEmailLookup,
    DuplicateLookupUnavailable,
)
from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
)
from ecusa_lead_engine.services.verification import EmailVerificationService


class Context:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class Sessions:
    def begin(self):
        return Context()


class Verifier:
    async def verify(self, email: str) -> EmailVerificationRecord:
        return verified(email)


class Lookup:
    def __init__(
        self,
        existing: frozenset[str] = frozenset(),
        unavailable: bool = False,
    ) -> None:
        self.existing = existing
        self.unavailable = unavailable
        self.calls: list[list[str]] = []

    async def lookup_email_matches(self, emails, **context):
        self.calls.append(list(emails))
        assert context == {
            "company_id": UUID(int=0),
            "job_id": Repository.candidate.job_id,
            "candidate_id": Repository.candidate.id,
            "zip_code": "",
        }
        if self.unavailable:
            raise DuplicateLookupUnavailable("lookup_unavailable")
        return AuthoritativeEmailLookup(self.existing, frozenset())


class Repository:
    candidate = None
    internal_duplicate = None
    completions: ClassVar[list[dict[str, object]]] = []
    verified_increments = 0

    def __init__(self, session):
        del session

    @classmethod
    def reset(cls) -> None:
        email = "sales@acme.example"
        cls.candidate = SimpleNamespace(
            id=uuid4(),
            job_id=uuid4(),
            processing_state=CandidateStatus.EMAIL_FOUND.value,
            discovered_email_candidates=[
                EmailCandidateRecord(
                    email=email,
                    normalized_email=email,
                    source_url="https://acme.example/contact",
                    source_type="visible_text",
                    same_domain=True,
                    score=100,
                    first_seen_order=0,
                    occurrences=1,
                )
            ],
            email_verification_evidence=[],
            final_verified_email=None,
        )
        cls.internal_duplicate = None
        cls.completions = []
        cls.verified_increments = 0

    async def require(self, candidate_id):
        assert candidate_id == self.candidate.id
        return self.candidate

    async def claim_for_verification(self, candidate_id):
        assert candidate_id == self.candidate.id
        self.candidate.processing_state = CandidateStatus.VERIFYING.value
        return True

    async def find_accepted_email_duplicate(self, candidate, email):
        assert candidate is self.candidate
        assert email == "sales@acme.example"
        return self.internal_duplicate

    async def complete_verification(self, candidate_id, **kwargs):
        assert candidate_id == self.candidate.id
        self.completions.append(kwargs)
        return True

    async def acquire_email_lock(self, email, **kwargs):
        assert email == "sales@acme.example"

    async def reject_later_verified_email_duplicates(self, candidate, email):
        assert candidate is self.candidate
        assert email == "sales@acme.example"

    async def increment_verified_count(self, job_id):
        assert job_id == self.candidate.job_id
        type(self).verified_increments += 1


def verified(email: str = "sales@acme.example") -> EmailVerificationRecord:
    return EmailVerificationRecord(
        email=email,
        normalized_email=email,
        classification=EmailClassification.VERIFIED,
        syntax_valid=True,
    )


def service(lookup: Lookup) -> EmailVerificationService:
    return EmailVerificationService(
        Sessions(),
        Verifier(),
        duplicate_lookup=lookup,  # type: ignore[arg-type]
    )


@pytest.fixture(autouse=True)
def repository(monkeypatch):
    Repository.reset()
    monkeypatch.setattr(
        "ecusa_lead_engine.services.verification.CandidateRepository",
        Repository,
    )


@pytest.mark.asyncio
async def test_existing_dotnet_email_is_rejected_as_duplicate() -> None:
    lookup = Lookup(frozenset({"sales@acme.example"}))
    result = await service(lookup).verify_candidate(Repository.candidate.id)
    assert not result.verified
    assert result.authoritative_duplicate_checked
    assert Repository.completions[-1]["rejection_reason"] == "duplicate_email_existing_prospect"


@pytest.mark.asyncio
async def test_new_dotnet_email_continues_to_verified() -> None:
    result = await service(Lookup()).verify_candidate(Repository.candidate.id)
    assert result.verified
    assert result.authoritative_duplicate_checked
    assert Repository.completions[-1]["target"] is CandidateStatus.VERIFIED
    assert Repository.verified_increments == 1


@pytest.mark.asyncio
async def test_suppressed_dotnet_email_is_rejected_before_reservation() -> None:
    class SuppressedLookup(Lookup):
        async def lookup_email_matches(self, emails, **context):
            await super().lookup_email_matches(emails, **context)
            return AuthoritativeEmailLookup(frozenset(), frozenset(emails))

    result = await service(SuppressedLookup()).verify_candidate(Repository.candidate.id)

    assert not result.verified
    assert result.authoritative_duplicate_checked
    assert Repository.completions[-1]["rejection_reason"] == "email_suppressed"
    assert Repository.verified_increments == 0


@pytest.mark.asyncio
async def test_duplicate_api_unavailable_is_recoverable_without_crashing() -> None:
    result = await service(Lookup(unavailable=True)).verify_candidate(Repository.candidate.id)
    assert not result.verified
    assert not result.authoritative_duplicate_checked
    assert result.final_disposition is CandidateStatus.VERIFYING
    assert Repository.completions == []


@pytest.mark.asyncio
async def test_same_execution_duplicate_rejects_before_dotnet_lookup() -> None:
    Repository.internal_duplicate = SimpleNamespace(candidate_id=uuid4())
    lookup = Lookup()
    result = await service(lookup).verify_candidate(Repository.candidate.id)
    assert not result.verified
    assert not result.authoritative_duplicate_checked
    assert lookup.calls == []
    assert Repository.completions[-1]["rejection_reason"] == "duplicate_email"
