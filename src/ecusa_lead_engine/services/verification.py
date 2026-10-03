"""Candidate ownership and persistence around network email verification."""

import time
from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.delivery.duplicates import (
    AuthoritativeEmailLookup,
    DuplicateLookupUnavailable,
)
from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    EmailClassification,
    EmailVerificationRecord,
)
from ecusa_lead_engine.models.verification import CandidateVerificationResult
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.errors import ConcurrentStateChangeError
from ecusa_lead_engine.verification.verifier import EmailVerificationPolicy

logger = structlog.get_logger(__name__)


class DuplicateLookup(Protocol):
    async def lookup_email_matches(
        self,
        emails: Sequence[str],
        *,
        job_id: UUID | None = None,
        candidate_id: UUID | None = None,
        zip_code: str = "",
        company_id: UUID | None = None,
    ) -> AuthoritativeEmailLookup: ...


class EmailVerificationService:
    """Claim and verify only the one address selected by the n8n-compatible crawl."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        verifier: EmailVerificationPolicy,
        *,
        duplicate_lookup: DuplicateLookup | None = None,
        max_candidates: int = 1,
        lock_timeout_ms: int = 5_000,
    ) -> None:
        self._session_factory = session_factory
        self._verifier = verifier
        self._duplicate_lookup = duplicate_lookup
        self._max_candidates = max_candidates
        self._lock_timeout_ms = lock_timeout_ms

    async def verify_candidate(
        self,
        candidate_id: UUID,
        *,
        recover_verifying: bool = False,
    ) -> CandidateVerificationResult:
        started = time.perf_counter()
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            candidate = await repository.require(candidate_id)
            state = CandidateStatus(candidate.processing_state)
            if state is CandidateStatus.EMAIL_FOUND:
                owned = await repository.claim_for_verification(candidate_id)
            elif state is CandidateStatus.VERIFYING and recover_verifying:
                owned = True
            else:
                return self._unchanged(
                    candidate_id,
                    state,
                    list(candidate.email_verification_evidence),
                    candidate.final_verified_email,
                    started,
                )
            ranked = list(candidate.discovered_email_candidates)
            evidence = list(candidate.email_verification_evidence)
            job_id = candidate.job_id
            zip_code = str(getattr(candidate, "zip_code", ""))
        if not owned:
            return self._unchanged(candidate_id, state, [], None, started)

        try:
            ranked_candidates = ranked[: self._max_candidates]
            ranked_addresses = {item.normalized_email for item in ranked_candidates}
            early_verified = next(
                (
                    item
                    for item in evidence
                    if item.normalized_email in ranked_addresses
                    and item.classification is EmailClassification.VERIFIED
                ),
                None,
            )
            if early_verified is not None:
                logger.info(
                    "EMAIL_VERIFIED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    zip_code=zip_code,
                    duration_ms=(time.perf_counter() - started) * 1_000,
                )
                finalized, authoritative_duplicate_checked = await self._finalize_verified(
                    candidate_id,
                    early_verified,
                    evidence,
                    job_id=job_id,
                    zip_code=zip_code,
                    started=started,
                )
                disposition = CandidateStatus.VERIFIED if finalized else CandidateStatus.REJECTED
                return self._summary(
                    candidate_id,
                    ranked,
                    evidence,
                    disposition,
                    started,
                    authoritative_duplicate_checked=authoritative_duplicate_checked,
                )

            checked = {item.normalized_email for item in evidence}
            unverified = [
                item for item in ranked_candidates if item.normalized_email not in checked
            ]
            for item in unverified:
                verification_started = time.perf_counter()
                result = await self._verifier.verify(item.email)
                evidence.append(result)
                verification_duration_ms = (time.perf_counter() - verification_started) * 1_000
                if result.dns_status is not None:
                    if result.dns_status.value in {"mx", "implicit_address_fallback"}:
                        logger.info(
                            "DNS_PASSED",
                            job_id=str(job_id),
                            candidate_id=str(candidate_id),
                            dns_status=result.dns_status.value,
                            duration_ms=verification_duration_ms,
                        )
                    else:
                        logger.info(
                            "DNS_FAILED",
                            job_id=str(job_id),
                            candidate_id=str(candidate_id),
                            dns_status=result.dns_status.value,
                            duration_ms=verification_duration_ms,
                        )
                if result.classification is EmailClassification.VERIFIED:
                    logger.info(
                        "EMAIL_VERIFIED",
                        job_id=str(job_id),
                        candidate_id=str(candidate_id),
                        zip_code=zip_code,
                        duration_ms=verification_duration_ms,
                    )
                    finalized, authoritative_duplicate_checked = await self._finalize_verified(
                        candidate_id,
                        result,
                        evidence,
                        job_id=job_id,
                        zip_code=zip_code,
                        started=started,
                    )
                    disposition = (
                        CandidateStatus.VERIFIED if finalized else CandidateStatus.REJECTED
                    )
                    return self._summary(
                        candidate_id,
                        ranked,
                        evidence,
                        disposition,
                        started,
                        authoritative_duplicate_checked=authoritative_duplicate_checked,
                    )
                logger.info(
                    "EMAIL_REJECTED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    classification=result.classification.value,
                    reason=",".join(result.reason_codes),
                )
        except DuplicateLookupUnavailable as exc:
            logger.warning(
                "authoritative_duplicate_lookup_unavailable",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                reason=str(exc),
            )
            return self._unchanged(
                candidate_id,
                CandidateStatus.VERIFYING,
                evidence,
                None,
                started,
            )
        except Exception:
            await self._finish(
                candidate_id,
                CandidateStatus.FAILED,
                evidence,
                EmailClassification.UNCERTAIN,
                "verification_subsystem_failure",
            )
            raise

        has_uncertain = any(
            item.normalized_email in ranked_addresses
            and item.classification is EmailClassification.UNCERTAIN
            for item in evidence
        )
        reason = "no_strongly_verified_email" if has_uncertain else "no_verified_email"
        classification = (
            EmailClassification.UNCERTAIN if has_uncertain else EmailClassification.REJECTED
        )
        await self._finish(
            candidate_id,
            CandidateStatus.REJECTED,
            evidence,
            classification,
            reason,
        )
        logger.info(
            "email_verification_completed",
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            classification=classification.value,
            emails_checked=len(evidence),
            duration=time.perf_counter() - started,
        )
        return self._summary(candidate_id, ranked, evidence, CandidateStatus.REJECTED, started)

    async def _finalize_verified(
        self,
        candidate_id: UUID,
        verified: EmailVerificationRecord,
        evidence: list[EmailVerificationRecord],
        *,
        job_id: UUID | None = None,
        zip_code: str = "",
        started: float | None = None,
    ) -> tuple[bool, bool]:
        accepted = False
        logger.info(
            "DUPLICATE_CHECK_STARTED",
            job_id=str(job_id) if job_id is not None else "",
            candidate_id=str(candidate_id),
            zip_code=zip_code,
            duration_ms=(time.perf_counter() - started) * 1_000 if started is not None else 0.0,
        )
        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            candidate = await repository.require(candidate_id)
            company_id = getattr(candidate, "company_id", None) or UUID(int=0)
            if job_id is None:
                job_id = candidate.job_id
            if not zip_code:
                zip_code = str(getattr(candidate, "zip_code", ""))
            duplicate = await repository.find_accepted_email_duplicate(
                candidate,
                verified.normalized_email,
            )
            if duplicate is not None:
                completed = await repository.complete_verification(
                    candidate_id,
                    target=CandidateStatus.REJECTED,
                    evidence=evidence,
                    classification=EmailClassification.REJECTED,
                    rejection_reason="duplicate_email",
                )
                if not completed:
                    raise ConcurrentStateChangeError(
                        f"candidate {candidate_id} changed during verification completion"
                    )
                logger.info(
                    "DUPLICATE_REJECTED",
                    job_id=str(job_id),
                    candidate_id=str(candidate_id),
                    zip_code=zip_code,
                    reason="duplicate_email",
                    duration_ms=(
                        (time.perf_counter() - started) * 1_000 if started is not None else 0.0
                    ),
                )
                return False, False

        authoritative_matches = AuthoritativeEmailLookup(frozenset(), frozenset())
        authoritative_duplicate_checked = False
        if self._duplicate_lookup is not None:
            authoritative_matches = await self._duplicate_lookup.lookup_email_matches(
                [verified.normalized_email],
                job_id=job_id,
                candidate_id=candidate_id,
                zip_code=zip_code,
                company_id=company_id,
            )
            authoritative_duplicate_checked = True
        existing_in_dotnet = verified.normalized_email in authoritative_matches.existing_emails
        suppressed_in_dotnet = verified.normalized_email in authoritative_matches.suppressed_emails
        rejection_reason = "duplicate_email"
        if existing_in_dotnet:
            rejection_reason = "duplicate_email_existing_prospect"
        if suppressed_in_dotnet:
            rejection_reason = "email_suppressed"

        async with self._session_factory.begin() as session:
            repository = CandidateRepository(session)
            candidate = await repository.require(candidate_id)
            if job_id is None:
                job_id = candidate.job_id
            if not zip_code:
                zip_code = str(getattr(candidate, "zip_code", ""))
            await repository.acquire_email_lock(
                verified.normalized_email,
                lock_timeout_ms=self._lock_timeout_ms,
            )
            await repository.reject_later_verified_email_duplicates(
                candidate,
                verified.normalized_email,
            )
            duplicate = await repository.find_accepted_email_duplicate(
                candidate, verified.normalized_email
            )
            if duplicate is not None or existing_in_dotnet or suppressed_in_dotnet:
                completed = await repository.complete_verification(
                    candidate_id,
                    target=CandidateStatus.REJECTED,
                    evidence=evidence,
                    classification=EmailClassification.REJECTED,
                    rejection_reason=rejection_reason,
                )
            else:
                completed = await repository.complete_verification(
                    candidate_id,
                    target=CandidateStatus.VERIFIED,
                    evidence=evidence,
                    classification=EmailClassification.VERIFIED,
                    final_verified_email=verified.normalized_email,
                    normalized_email=verified.normalized_email,
                )
                if completed:
                    await repository.increment_verified_count(candidate.job_id)
            if not completed:
                raise ConcurrentStateChangeError(
                    f"candidate {candidate_id} changed during verification completion"
                )
            accepted = duplicate is None and not existing_in_dotnet and not suppressed_in_dotnet
        completion_event = "email_verification_accepted"
        if not accepted:
            completion_event = (
                "email_verification_suppressed"
                if suppressed_in_dotnet
                else "email_verification_duplicate"
            )
        logger.info(
            completion_event,
            job_id=str(job_id),
            candidate_id=str(candidate_id),
            classification=(
                EmailClassification.VERIFIED.value
                if accepted
                else EmailClassification.REJECTED.value
            ),
        )
        if not accepted:
            logger.info(
                "DND_REJECTED" if suppressed_in_dotnet else "DUPLICATE_REJECTED",
                job_id=str(job_id),
                candidate_id=str(candidate_id),
                zip_code=zip_code,
                reason=rejection_reason,
                duration_ms=(
                    (time.perf_counter() - started) * 1_000 if started is not None else 0.0
                ),
            )
        return accepted, authoritative_duplicate_checked

    async def _finish(
        self,
        candidate_id: UUID,
        target: CandidateStatus,
        evidence: list[EmailVerificationRecord],
        classification: EmailClassification,
        reason: str,
    ) -> None:
        async with self._session_factory.begin() as session:
            completed = await CandidateRepository(session).complete_verification(
                candidate_id,
                target=target,
                evidence=evidence,
                classification=classification,
                rejection_reason=reason,
            )
            if not completed:
                raise ConcurrentStateChangeError(
                    f"candidate {candidate_id} changed during verification completion"
                )

    @staticmethod
    def _summary(
        candidate_id: UUID,
        ranked: list[object],
        evidence: list[EmailVerificationRecord],
        disposition: CandidateStatus,
        started: float,
        *,
        authoritative_duplicate_checked: bool = False,
    ) -> CandidateVerificationResult:
        verified = None
        if disposition is CandidateStatus.VERIFIED:
            verified = next(
                (
                    item.normalized_email
                    for item in evidence
                    if item.classification is EmailClassification.VERIFIED
                ),
                None,
            )
        return CandidateVerificationResult(
            candidate_id=candidate_id,
            emails_considered=len(ranked),
            emails_checked=len(evidence),
            verified_email=verified,
            verified=disposition is CandidateStatus.VERIFIED,
            authoritative_duplicate_checked=authoritative_duplicate_checked,
            rejected_count=sum(
                item.classification is EmailClassification.REJECTED for item in evidence
            ),
            uncertain_count=sum(
                item.classification is EmailClassification.UNCERTAIN for item in evidence
            ),
            dns_attempts=sum(item.dns_status is not None for item in evidence),
            smtp_attempts=sum(item.smtp_attempted for item in evidence),
            catch_all_checks=sum(item.catch_all_status.value != "not_checked" for item in evidence),
            final_disposition=disposition,
            evidence=evidence,
            duration=time.perf_counter() - started,
        )

    @staticmethod
    def _unchanged(
        candidate_id: UUID,
        state: CandidateStatus,
        evidence: list[EmailVerificationRecord],
        final_email: str | None,
        started: float,
    ) -> CandidateVerificationResult:
        return CandidateVerificationResult(
            candidate_id=candidate_id,
            emails_considered=len(evidence),
            emails_checked=len(evidence),
            verified_email=final_email,
            verified=state is CandidateStatus.VERIFIED,
            rejected_count=sum(
                item.classification is EmailClassification.REJECTED for item in evidence
            ),
            uncertain_count=sum(
                item.classification is EmailClassification.UNCERTAIN for item in evidence
            ),
            dns_attempts=sum(item.dns_status is not None for item in evidence),
            smtp_attempts=sum(item.smtp_attempted for item in evidence),
            catch_all_checks=sum(item.catch_all_status.value != "not_checked" for item in evidence),
            final_disposition=state,
            evidence=evidence,
            duration=time.perf_counter() - started,
        )
