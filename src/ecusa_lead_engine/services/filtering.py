"""Incremental, transaction-safe candidate eligibility filtering."""

import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.core.metrics import DISCOVERY_TO_FILTER_MS, FILTER_DURATION_MS
from ecusa_lead_engine.db.models import Candidate
from ecusa_lead_engine.models.filtering import (
    CandidateFilterResult,
    FilterDecision,
    FilteringSummary,
    RejectionReason,
)
from ecusa_lead_engine.models.persistence import CandidateStatus, JobStatus
from ecusa_lead_engine.repositories.candidates import (
    CandidateRepository,
    DuplicateKind,
    DuplicateMatch,
)
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.business_relevance import normalize_requested_business_type
from ecusa_lead_engine.services.filtering_policy import BusinessEligibilityPolicy

logger = structlog.get_logger(__name__)

CandidateRepositoryFactory = Callable[[AsyncSession], CandidateRepository]
JobRepositoryFactory = Callable[[AsyncSession], JobRepository]


class CandidateFilteringService:
    """Own short filter transactions; never perform network work."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        policy: BusinessEligibilityPolicy | None = None,
        lock_timeout_ms: int = 5_000,
        candidate_repository_factory: CandidateRepositoryFactory = CandidateRepository,
        job_repository_factory: JobRepositoryFactory = JobRepository,
    ) -> None:
        if lock_timeout_ms < 0:
            raise ValueError("filter lock timeout must not be negative")
        self._session_factory = session_factory
        self._policy = policy or BusinessEligibilityPolicy()
        self._lock_timeout_ms = lock_timeout_ms
        self._candidate_repository_factory = candidate_repository_factory
        self._job_repository_factory = job_repository_factory

    async def filter_candidate(self, candidate_id: UUID) -> CandidateFilterResult:
        started = time.perf_counter()
        timings = {
            "candidate_load_ms": 0.0,
            "job_load_ms": 0.0,
            "lock_wait_ms": 0.0,
            "cheap_policy_ms": 0.0,
            "business_relevance_ms": 0.0,
            "internal_duplicate_ms": 0.0,
            "database_update_ms": 0.0,
            "database_commit_ms": 0.0,
        }
        transaction_started = time.perf_counter()
        async with self._session_factory.begin() as session:
            candidates = self._candidate_repository_factory(session)
            operation_started = time.perf_counter()
            candidate = await candidates.require(candidate_id)
            timings["candidate_load_ms"] += (time.perf_counter() - operation_started) * 1_000
            if CandidateStatus(candidate.processing_state) is not CandidateStatus.DISCOVERED:
                result = CandidateFilterResult(
                    candidate_id=candidate.id,
                    decision=FilterDecision.UNCHANGED,
                )
            else:
                operation_started = time.perf_counter()
                await candidates.acquire_filter_locks(
                    candidate,
                    lock_timeout_ms=self._lock_timeout_ms,
                )
                timings["lock_wait_ms"] = (time.perf_counter() - operation_started) * 1_000
                operation_started = time.perf_counter()
                candidate = await candidates.require(candidate_id)
                timings["candidate_load_ms"] += (time.perf_counter() - operation_started) * 1_000
                if CandidateStatus(candidate.processing_state) is not CandidateStatus.DISCOVERED:
                    result = CandidateFilterResult(
                        candidate_id=candidate.id,
                        decision=FilterDecision.UNCHANGED,
                    )
                else:
                    operation_started = time.perf_counter()
                    job = await self._job_repository_factory(session).require(candidate.job_id)
                    timings["job_load_ms"] = (time.perf_counter() - operation_started) * 1_000
                    policy_decision = self._policy.evaluate_before_duplicate(
                        candidate,
                        job.exclusions,
                        job.business_types,
                    )
                    timings["cheap_policy_ms"] = policy_decision.cheap_policy_ms
                    timings["business_relevance_ms"] = policy_decision.business_relevance_ms
                    if not policy_decision.eligible:
                        operation_started = time.perf_counter()
                        result = await self._reject(
                            candidates,
                            candidate.id,
                            policy_decision.rejection_reason,
                            matched_rule=policy_decision.matched_rule,
                        )
                        timings["database_update_ms"] = (
                            time.perf_counter() - operation_started
                        ) * 1_000
                    else:
                        operation_started = time.perf_counter()
                        self._log_internal_duplicate_started(candidate)
                        try:
                            duplicate = await candidates.find_filter_duplicate(candidate)
                        except Exception as exc:
                            self._log_internal_duplicate_failed(
                                candidate,
                                exc,
                                operation_started,
                            )
                            raise
                        timings["internal_duplicate_ms"] = (
                            time.perf_counter() - operation_started
                        ) * 1_000
                        self._log_internal_duplicate_completed(
                            candidate,
                            duplicate,
                            timings["internal_duplicate_ms"],
                        )
                        if duplicate is not None:
                            reason = (
                                RejectionReason.DUPLICATE_PHONE
                                if duplicate.kind is DuplicateKind.PHONE
                                else RejectionReason.DUPLICATE_BUSINESS_IDENTITY
                            )
                            operation_started = time.perf_counter()
                            result = await self._reject(
                                candidates,
                                candidate.id,
                                reason,
                                matched_rule=duplicate.kind.value,
                                duplicate_candidate_id=duplicate.candidate_id,
                            )
                            timings["database_update_ms"] = (
                                time.perf_counter() - operation_started
                            ) * 1_000
                        else:
                            website_decision = self._policy.evaluate_website(candidate)
                            if not website_decision.eligible:
                                operation_started = time.perf_counter()
                                result = await self._reject(
                                    candidates,
                                    candidate.id,
                                    website_decision.rejection_reason,
                                    matched_rule=website_decision.matched_rule,
                                )
                                timings["database_update_ms"] = (
                                    time.perf_counter() - operation_started
                                ) * 1_000
                            else:
                                operation_started = time.perf_counter()
                                changed = await candidates.record_filter_decision(
                                    candidate.id,
                                    target=CandidateStatus.FILTERED,
                                )
                                timings["database_update_ms"] = (
                                    time.perf_counter() - operation_started
                                ) * 1_000
                                result = CandidateFilterResult(
                                    candidate_id=candidate.id,
                                    decision=(
                                        FilterDecision.ELIGIBLE
                                        if changed
                                        else FilterDecision.UNCHANGED
                                    ),
                                )
            commit_started = time.perf_counter()
        timings["database_commit_ms"] = (time.perf_counter() - commit_started) * 1_000
        total_filter_ms = (time.perf_counter() - started) * 1_000
        total_db_ms = (time.perf_counter() - transaction_started) * 1_000
        self._log_result(result, candidate, time.perf_counter() - started)
        try:
            logger.info(
                "FILTER_STAGE_TIMING",
                candidate_id=str(candidate_id),
                job_id=str(candidate.job_id),
                zip_code=candidate.zip_code,
                business_name=candidate.business_name,
                decision=result.decision.value,
                rejection_reason=(
                    result.rejection_reason.value if result.rejection_reason else None
                ),
                matched_rule=result.matched_rule,
                **timings,
                total_db_ms=total_db_ms,
                total_filter_ms=total_filter_ms,
            )
        except Exception:
            logger.warning("filter_stage_timing_log_failed", candidate_id=str(candidate_id))
        return result

    async def filter_next_batch(self, job_id: UUID, *, limit: int = 100) -> FilteringSummary:
        """Filter a deterministic batch with one lock and bounded set-based SQL."""
        started = time.perf_counter()
        candidates: list[Candidate] = []
        results: list[CandidateFilterResult] = []
        duplicate_ms = 0.0
        duplicate_candidate_count = 0
        async with self._session_factory.begin() as session:
            repository = self._candidate_repository_factory(session)
            await repository.acquire_filter_batch_lock(
                job_id,
                lock_timeout_ms=self._lock_timeout_ms,
            )
            candidates = await repository.list_discovered(job_id, limit=limit)
            if candidates:
                job = await self._job_repository_factory(session).require(job_id)
                accepting = (
                    JobStatus(job.status) is JobStatus.RUNNING
                    and job.reserved_count < job.requested_total
                )
                if accepting:
                    duplicate_candidates = [
                        candidate
                        for candidate in candidates
                        if self._policy.evaluate_before_duplicate(
                            candidate,
                            job.exclusions,
                            job.business_types,
                        ).eligible
                    ]
                    duplicate_candidate_count = len(duplicate_candidates)
                    duplicate_started = time.perf_counter()
                    for candidate in duplicate_candidates:
                        self._log_internal_duplicate_started(candidate)
                    try:
                        duplicates = await repository.find_filter_duplicates(duplicate_candidates)
                    except Exception as exc:
                        for candidate in duplicate_candidates:
                            self._log_internal_duplicate_failed(
                                candidate,
                                exc,
                                duplicate_started,
                            )
                        raise
                    duplicate_ms = (time.perf_counter() - duplicate_started) * 1_000
                    for candidate in duplicate_candidates:
                        self._log_internal_duplicate_completed(
                            candidate,
                            duplicates.get(candidate.id),
                            duplicate_ms,
                        )
                    prepared = [
                        self._prepare_result(
                            candidate,
                            job.exclusions,
                            job.business_types,
                            duplicates.get(candidate.id),
                        )
                        for candidate in candidates
                    ]
                    decisions = {
                        result.candidate_id: (
                            CandidateStatus.FILTERED
                            if result.decision is FilterDecision.ELIGIBLE
                            else CandidateStatus.REJECTED,
                            result.rejection_reason.value if result.rejection_reason else None,
                        )
                        for result in prepared
                    }
                    updated = await repository.record_filter_decisions_batch(decisions)
                    results = [
                        result
                        if result.candidate_id in updated
                        else CandidateFilterResult(
                            candidate_id=result.candidate_id,
                            decision=FilterDecision.UNCHANGED,
                        )
                        for result in prepared
                    ]
                else:
                    results = [
                        CandidateFilterResult(
                            candidate_id=candidate.id,
                            decision=FilterDecision.UNCHANGED,
                        )
                        for candidate in candidates
                    ]
        duration = time.perf_counter() - started
        FILTER_DURATION_MS.observe(duration * 1_000)
        for result, candidate in zip(results, candidates, strict=True):
            DISCOVERY_TO_FILTER_MS.observe(_elapsed_ms(candidate.created_at))
            self._log_result(result, candidate, duration)
        summary = FilteringSummary.from_results(results)
        zip_code = ",".join(dict.fromkeys(candidate.zip_code for candidate in candidates))
        logger.info(
            "DUPLICATE_LOOKUP_TIMING",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=zip_code,
            duration_ms=duplicate_ms,
            page=None,
            outcome="completed" if duplicate_candidate_count else "no_work",
            candidate_count=duplicate_candidate_count,
            duplicate_count=summary.duplicate_count,
            sql_execute_count=1 if duplicate_candidate_count else 0,
        )
        logger.info(
            "FILTER_TIMING",
            job_id=str(job_id),
            candidate_id=None,
            zip_code=zip_code,
            duration_ms=duration * 1_000,
            page=None,
            outcome="completed" if candidates else "no_work",
            evaluated_count=summary.evaluated_count,
            eligible_count=summary.eligible_count,
            rejected_count=summary.rejected_count,
        )
        return summary

    def _prepare_result(
        self,
        candidate: Candidate,
        exclusions: list[str],
        business_types: list[str],
        duplicate: DuplicateMatch | None,
    ) -> CandidateFilterResult:
        policy_decision = self._policy.evaluate_before_duplicate(
            candidate,
            exclusions,
            business_types,
        )
        if not policy_decision.eligible:
            if policy_decision.rejection_reason is None:
                raise ValueError("a rejected policy decision requires a reason")
            return CandidateFilterResult(
                candidate_id=candidate.id,
                decision=FilterDecision.REJECTED,
                rejection_reason=policy_decision.rejection_reason,
                matched_rule=policy_decision.matched_rule,
            )
        if duplicate is not None:
            reason = (
                RejectionReason.DUPLICATE_PHONE
                if duplicate.kind is DuplicateKind.PHONE
                else RejectionReason.DUPLICATE_BUSINESS_IDENTITY
            )
            return CandidateFilterResult(
                candidate_id=candidate.id,
                decision=FilterDecision.REJECTED,
                rejection_reason=reason,
                matched_rule=duplicate.kind.value,
                duplicate_candidate_id=duplicate.candidate_id,
            )
        website_decision = self._policy.evaluate_website(candidate)
        if not website_decision.eligible:
            if website_decision.rejection_reason is None:
                raise ValueError("a rejected website decision requires a reason")
            return CandidateFilterResult(
                candidate_id=candidate.id,
                decision=FilterDecision.REJECTED,
                rejection_reason=website_decision.rejection_reason,
                matched_rule=website_decision.matched_rule,
            )
        return CandidateFilterResult(
            candidate_id=candidate.id,
            decision=FilterDecision.ELIGIBLE,
        )

    @staticmethod
    async def _reject(
        candidates: CandidateRepository,
        candidate_id: UUID,
        reason: RejectionReason | None,
        *,
        matched_rule: str | None,
        duplicate_candidate_id: UUID | None = None,
    ) -> CandidateFilterResult:
        if reason is None:
            raise ValueError("a rejected policy decision requires a reason")
        changed = await candidates.record_filter_decision(
            candidate_id,
            target=CandidateStatus.REJECTED,
            rejection_reason=reason.value,
        )
        return CandidateFilterResult(
            candidate_id=candidate_id,
            decision=FilterDecision.REJECTED if changed else FilterDecision.UNCHANGED,
            rejection_reason=reason if changed else None,
            matched_rule=matched_rule if changed else None,
            duplicate_candidate_id=duplicate_candidate_id if changed else None,
        )

    @staticmethod
    def _log_result(result: CandidateFilterResult, candidate: object, duration: float) -> None:
        logger.info(
            "candidate_filter_decided",
            job_id=str(candidate.job_id),
            candidate_id=str(result.candidate_id),
            zip_code=candidate.zip_code,
            business_name=candidate.business_name,
            decision=result.decision.value,
            rejection_reason=(result.rejection_reason.value if result.rejection_reason else None),
            matched_rule=result.matched_rule,
            duplicate_candidate_id=(
                str(result.duplicate_candidate_id) if result.duplicate_candidate_id else None
            ),
            duration=duration,
            filter_duration_ms=duration * 1_000,
        )
        if result.decision is FilterDecision.REJECTED:
            log_kwargs: dict[str, object] = {
                "job_id": str(getattr(candidate, "job_id", "")),
                "candidate_id": str(result.candidate_id),
                "zip_code": getattr(candidate, "zip_code", None),
                "reason": (result.rejection_reason.value if result.rejection_reason else "unknown"),
                "duration_ms": duration * 1_000,
            }
            if result.rejection_reason is RejectionReason.BUSINESS_TYPE_MISMATCH:
                rule_str = result.matched_rule or ""
                parts = rule_str.split(":", 3)
                decision_val = parts[0] if parts and parts[0] else "reject_fast"
                raw_type = parts[1] if len(parts) > 1 and parts[1] else "unknown"
                requested_type = normalize_requested_business_type(raw_type) or raw_type
                try:
                    relevance_score = float(parts[2]) if len(parts) > 2 else 0.0
                except ValueError:
                    relevance_score = 0.0

                if "fuzzy" in decision_val:
                    method = "fuzzy"
                elif "semantic" in decision_val:
                    method = "semantic"
                else:
                    method = "deterministic"

                log_kwargs["requested_type"] = requested_type
                log_kwargs["business_category"] = getattr(candidate, "category", None)
                log_kwargs["business_name"] = getattr(candidate, "business_name", None)
                log_kwargs["relevance_method"] = method
                log_kwargs["relevance_score"] = relevance_score
                log_kwargs["decision"] = decision_val
            logger.info(
                "BUSINESS_REJECTED",
                **log_kwargs,
            )
            if result.duplicate_candidate_id is not None:
                logger.info(
                    "DUPLICATE_REJECTED",
                    job_id=str(candidate.job_id),
                    candidate_id=str(result.candidate_id),
                    zip_code=str(getattr(candidate, "zip_code", "")),
                    reason=(
                        result.rejection_reason.value if result.rejection_reason else "unknown"
                    ),
                    duration_ms=duration * 1_000,
                )

    @staticmethod
    def _log_internal_duplicate_started(candidate: object) -> None:
        with suppress(Exception):
            logger.info(
                "INTERNAL_DUPLICATE_CHECK_STARTED",
                job_id=str(getattr(candidate, "job_id", "")),
                candidate_id=str(getattr(candidate, "id", "")),
                business_name=getattr(candidate, "business_name", None),
                zip_code=str(getattr(candidate, "zip_code", "")),
            )

    @staticmethod
    def _log_internal_duplicate_completed(
        candidate: object,
        duplicate: DuplicateMatch | None,
        duration_ms: float,
    ) -> None:
        with suppress(Exception):
            logger.info(
                "INTERNAL_DUPLICATE_CHECK_COMPLETED",
                job_id=str(getattr(candidate, "job_id", "")),
                candidate_id=str(getattr(candidate, "id", "")),
                business_name=getattr(candidate, "business_name", None),
                zip_code=str(getattr(candidate, "zip_code", "")),
                duplicate_found=duplicate is not None,
                matched_rule=duplicate.kind.value if duplicate is not None else None,
                internal_duplicate_ms=duration_ms,
            )

    @staticmethod
    def _log_internal_duplicate_failed(
        candidate: object,
        error: Exception,
        started: float,
    ) -> None:
        with suppress(Exception):
            logger.warning(
                "INTERNAL_DUPLICATE_CHECK_FAILED",
                job_id=str(getattr(candidate, "job_id", "")),
                candidate_id=str(getattr(candidate, "id", "")),
                error_type=type(error).__name__,
                duration_ms=(time.perf_counter() - started) * 1_000,
            )


def _elapsed_ms(value: datetime) -> float:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return max(0.0, (datetime.now(UTC) - normalized).total_seconds() * 1_000)
