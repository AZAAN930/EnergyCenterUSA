"""Incremental, restart-safe business discovery coordination."""

import asyncio
import hashlib
import time
from collections.abc import Callable
from uuid import UUID

import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.db.models import Job
from ecusa_lead_engine.models.discovery import (
    BusinessDiscoveryProvider,
    DiscoveryOutcome,
    DiscoveryPage,
    DiscoveryRequest,
    ProviderRequestRecorder,
)
from ecusa_lead_engine.models.persistence import JobStatus, ZipProgress, ZipStatus
from ecusa_lead_engine.models.requests import ScrapeRequest, ZipCode
from ecusa_lead_engine.providers.errors import (
    DiscoveryProviderError,
    PermanentDiscoveryProviderError,
    TransientDiscoveryProviderError,
)
from ecusa_lead_engine.providers.zip_locations import ZipLocationBootstrap
from ecusa_lead_engine.repositories.candidates import CandidateRepository
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.business_normalization import to_candidate
from ecusa_lead_engine.services.query_planning import DiscoveryQuery, QueryPlanner

logger = structlog.get_logger(__name__)

JobRepositoryFactory = Callable[[AsyncSession], JobRepository]
CandidateRepositoryFactory = Callable[[AsyncSession], CandidateRepository]
RecorderFactory = Callable[[UUID], ProviderRequestRecorder]


class DiscoveryTransactionError(RuntimeError):
    """Carry safe transaction diagnostics without exposing SQL or parameter values."""

    def __init__(
        self,
        cause: Exception,
        session_in_transaction: bool | None,
        transaction_origin: str | None,
        discovery_committed: bool = False,
    ) -> None:
        super().__init__("discovery transaction failed")
        self.cause = cause
        self.session_in_transaction = session_in_transaction
        self.transaction_origin = transaction_origin
        self.discovery_committed = discovery_committed


class _StaleDiscoveryPageError(RuntimeError):
    """Signal that another transaction already advanced the same ZIP page."""


class DiscoveryService:
    """Own discovery read and persistence units of work around provider network calls."""

    def __init__(
        self,
        provider: BusinessDiscoveryProvider,
        session_factory: async_sessionmaker[AsyncSession],
        recorder_factory: RecorderFactory,
        *,
        max_page_depth: int,
        stale_page_threshold: int,
        fallback_provider: BusinessDiscoveryProvider | None = None,
        fallback_recorder_factory: RecorderFactory | None = None,
        fallback_max_pages_per_zip: int = 3,
        address_validation_recorder_factory: RecorderFactory | None = None,
        planner: QueryPlanner | None = None,
        zip_locations: ZipLocationBootstrap | None = None,
        job_repository_factory: JobRepositoryFactory = JobRepository,
        candidate_repository_factory: CandidateRepositoryFactory = CandidateRepository,
    ) -> None:
        if max_page_depth < 1 or stale_page_threshold < 1:
            raise ValueError("discovery page depth and stale threshold must be positive")
        if not 1 <= fallback_max_pages_per_zip <= 3:
            raise ValueError("Google Places fallback page limit must be between 1 and 3")
        self._provider = provider
        self._session_factory = session_factory
        self._recorder_factory = recorder_factory
        self._max_page_depth = max_page_depth
        self._stale_threshold = stale_page_threshold
        self._fallback_provider = fallback_provider
        self._fallback_recorder_factory = fallback_recorder_factory
        self._fallback_max_pages = fallback_max_pages_per_zip
        self._address_validation_recorder_factory = address_validation_recorder_factory
        self._planner = planner or QueryPlanner()
        self._zip_locations = zip_locations
        self._job_repository_factory = job_repository_factory
        self._candidate_repository_factory = candidate_repository_factory

    async def discover_next_page(self, job_id: UUID, zip_code: ZipCode) -> DiscoveryOutcome:
        started = time.perf_counter()
        _log_stage("DISCOVERY_STARTED", job_id, str(zip_code), 0, "started")
        try:
            job = await self._load_job(job_id)
            progress, query = self._next_work(job, zip_code)
            if JobStatus(job.status) is not JobStatus.RUNNING:
                raise RuntimeError("job is no longer eligible for discovery")
            try:
                page = await self._search_if_running(
                    job.id,
                    progress,
                    query,
                    status_checked=True,
                )
            except DiscoveryProviderError as exc:
                await self._record_error(job.id, progress, query, exc)
                raise
            if page is None:
                raise RuntimeError("job is no longer eligible for discovery")
            outcome = await self._persist_page(job.id, progress, query, page)
        except Exception:
            _log_stage(
                "DISCOVERY_COMPLETED",
                job_id,
                str(zip_code),
                (time.perf_counter() - started) * 1_000,
                "failed",
            )
            raise
        _log_stage(
            "DISCOVERY_COMPLETED",
            job_id,
            str(zip_code),
            (time.perf_counter() - started) * 1_000,
            "exhausted" if outcome.exhausted else "page_committed",
        )
        return outcome

    async def discover_page_wave(
        self,
        job_id: UUID,
        zip_codes: list[ZipCode],
    ) -> list[DiscoveryOutcome]:
        """Fetch one fair page per ZIP with no shared session across child tasks."""
        started = time.perf_counter()
        zip_label = ",".join(str(value) for value in zip_codes)
        _log_stage("DISCOVERY_STARTED", job_id, zip_label, 0, "started")
        try:
            job = await self._load_job(job_id)
            work: list[tuple[ZipProgress, DiscoveryQuery]] = []
            if JobStatus(job.status) is JobStatus.RUNNING:
                for zip_code in dict.fromkeys(zip_codes):
                    progress = job.zip_state.root[zip_code]
                    if not progress.discovery_exhausted:
                        work.append(self._next_work(job, zip_code))
        except Exception:
            _log_stage(
                "DISCOVERY_COMPLETED",
                job_id,
                zip_label,
                (time.perf_counter() - started) * 1_000,
                "failed",
            )
            raise

        pages = await asyncio.gather(
            *(
                self._search_if_running(
                    job.id,
                    progress,
                    query,
                    status_checked=True,
                )
                for progress, query in work
            ),
            return_exceptions=True,
        )
        successful_pages: list[tuple[ZipProgress, DiscoveryQuery, DiscoveryPage]] = []
        provider_errors: list[tuple[ZipProgress, DiscoveryQuery, DiscoveryProviderError]] = []
        unexpected_search_error: DiscoveryTransactionError | None = None
        for (progress, query), page in zip(work, pages, strict=True):
            if page is None:
                continue
            if isinstance(page, DiscoveryProviderError):
                provider_errors.append((progress, query, page))
                continue
            if isinstance(page, DiscoveryTransactionError):
                unexpected_search_error = unexpected_search_error or page
                continue
            if isinstance(page, Exception):
                unexpected_search_error = unexpected_search_error or DiscoveryTransactionError(
                    cause=page,
                    session_in_transaction=None,
                    transaction_origin=None,
                )
                continue
            if isinstance(page, BaseException):
                unexpected_search_error = unexpected_search_error or DiscoveryTransactionError(
                    cause=RuntimeError("discovery task terminated unexpectedly"),
                    session_in_transaction=None,
                    transaction_origin=None,
                )
                continue
            successful_pages.append((progress, query, page))

        outcomes: list[DiscoveryOutcome] = []
        committed_pages = 0
        persistence_error: DiscoveryTransactionError | None = None
        # Persist every successful paid response before handling failures from other ZIPs.
        for progress, query, page in successful_pages:
            try:
                outcome = await self._persist_page(job.id, progress, query, page)
            except DiscoveryTransactionError as exc:
                persistence_error = persistence_error or exc
                continue
            outcomes.append(outcome)
            committed_pages += 1

        for progress, query, error in provider_errors:
            try:
                await self._record_error(job.id, progress, query, error)
            except DiscoveryTransactionError as exc:
                persistence_error = persistence_error or exc

        if unexpected_search_error is not None:
            _log_stage(
                "DISCOVERY_COMPLETED",
                job_id,
                zip_label,
                (time.perf_counter() - started) * 1_000,
                "failed",
            )
            raise DiscoveryTransactionError(
                cause=unexpected_search_error.cause,
                session_in_transaction=unexpected_search_error.session_in_transaction,
                transaction_origin=unexpected_search_error.transaction_origin,
                discovery_committed=committed_pages > 0,
            ) from unexpected_search_error
        if persistence_error is not None:
            _log_stage(
                "DISCOVERY_COMPLETED",
                job_id,
                zip_label,
                (time.perf_counter() - started) * 1_000,
                "failed",
            )
            raise DiscoveryTransactionError(
                cause=persistence_error.cause,
                session_in_transaction=persistence_error.session_in_transaction,
                transaction_origin=persistence_error.transaction_origin,
                discovery_committed=committed_pages > 0,
            ) from persistence_error
        _log_stage(
            "DISCOVERY_COMPLETED",
            job_id,
            zip_label,
            (time.perf_counter() - started) * 1_000,
            "completed" if work else "no_work",
        )
        return outcomes

    async def _load_job(self, job_id: UUID) -> Job:
        """Read authoritative state in a session that closes before provider I/O."""
        async with self._session_factory() as session:
            return await self._job_repository_factory(session).require(job_id)

    async def _search_if_running(
        self,
        job_id: UUID,
        progress: ZipProgress,
        query: DiscoveryQuery,
        *,
        status_checked: bool = False,
    ) -> DiscoveryPage | None:
        if not status_checked:
            async with self._session_factory() as session:
                try:
                    running = await self._job_repository_factory(session).is_running(job_id)
                except Exception as exc:
                    in_transaction, origin = _transaction_diagnostics(session)
                    raise DiscoveryTransactionError(exc, in_transaction, origin) from exc
            if not running:
                return None
        location_bias = progress.discovery_location_bias
        if location_bias is None and self._zip_locations is not None:
            location = await self._zip_locations.resolve(progress.zip_code)
            location_bias = location.location_bias if location is not None else None
        provider, recorder_factory = self._provider_for(progress)
        _safe_log(
            "info",
            "ZIP_STARTED",
            job_id=str(job_id),
            zip_code=progress.zip_code,
            page=progress.discovery_next_page,
            provider=provider.name,
        )
        provider_started = time.perf_counter()
        try:
            discovery_request = DiscoveryRequest(
                query=query.text,
                zip_code=progress.zip_code,
                page=progress.discovery_next_page,
                location_bias=location_bias,
                page_token=progress.google_places_next_page_token,
            )
            if self._address_validation_recorder_factory is None:
                page = await provider.search(discovery_request, recorder_factory(job_id))
            else:
                page = await provider.search(
                    discovery_request,
                    recorder_factory(job_id),
                    self._address_validation_recorder_factory(job_id),
                )
        except TransientDiscoveryProviderError:
            self._log_provider_timing(
                provider.name, job_id, progress.zip_code, provider_started, "failed"
            )
            if (
                provider is self._provider
                and self._fallback_provider is not None
                and self._fallback_recorder_factory is not None
            ):
                _safe_log(
                    "warning",
                    "DISCOVERY_PROVIDER_FALLBACK",
                    job_id=str(job_id),
                    zip_code=progress.zip_code,
                    primary_provider=provider.name,
                    fallback_provider=self._fallback_provider.name,
                )
                provider = self._fallback_provider
                page = await provider.search(
                    discovery_request,
                    self._fallback_recorder_factory(job_id),
                )
            else:
                raise
        except Exception:
            self._log_provider_timing(
                provider.name, job_id, progress.zip_code, provider_started, "failed"
            )
            raise
        self._log_provider_timing(
            provider.name,
            job_id,
            progress.zip_code,
            provider_started,
            "empty" if not page.businesses else "results",
            result_count=len(page.businesses),
        )
        if page.location_bias is None and location_bias is not None:
            page = page.model_copy(update={"location_bias": location_bias})
        if self._zip_locations is not None:
            coordinates = _average_coordinates(page.businesses)
            if coordinates is not None:
                await self._zip_locations.remember_derived(
                    progress.zip_code,
                    coordinates[0],
                    coordinates[1],
                )
        return page

    def _provider_for(
        self, progress: ZipProgress
    ) -> tuple[BusinessDiscoveryProvider, RecorderFactory]:
        if progress.discovery_provider == self._provider.name:
            return self._provider, self._recorder_factory
        if (
            self._provider.name == "google_places"
            and progress.discovery_provider == "serper_maps"
            and progress.serper_pages_requested == 0
            and progress.google_places_pages_requested == 0
        ):
            return self._provider, self._recorder_factory
        if (
            self._fallback_provider is not None
            and self._fallback_recorder_factory is not None
            and progress.discovery_provider == self._fallback_provider.name
        ):
            return self._fallback_provider, self._fallback_recorder_factory
        raise RuntimeError(f"unsupported discovery provider {progress.discovery_provider}")

    def _provider_matches_page(self, progress: ZipProgress, provider_name: str) -> bool:
        if progress.discovery_provider == provider_name:
            return True
        if (
            self._fallback_provider is not None
            and provider_name == self._fallback_provider.name
            and progress.discovery_provider == self._provider.name
        ):
            return True
        return (
            self._provider.name == "google_places"
            and provider_name == self._provider.name
            and progress.discovery_provider == "serper_maps"
            and progress.serper_pages_requested == 0
            and progress.google_places_pages_requested == 0
        )

    @staticmethod
    def _log_provider_timing(
        provider: str,
        job_id: UUID,
        zip_code: str,
        started: float,
        outcome: str,
        **values: object,
    ) -> None:
        duration_ms = (time.perf_counter() - started) * 1_000
        if provider == "serper_maps":
            _log_stage("SERPER_TIMING", job_id, zip_code, duration_ms, outcome, **values)
        else:
            _log_stage("GOOGLE_PLACES_TIMING", job_id, zip_code, duration_ms, outcome, **values)

    def _next_work(self, job: Job, zip_code: ZipCode) -> tuple[ZipProgress, DiscoveryQuery]:
        progress = job.zip_state.root[zip_code]
        if progress.discovery_exhausted:
            raise ValueError(f"ZIP {zip_code} discovery is exhausted")
        queries = self._planner.plan(
            _job_request(job),
            zip_code,
            progress.discovery_query_terms,
        )
        if progress.discovery_query_index >= len(queries):
            raise ValueError(f"ZIP {zip_code} has no remaining discovery query")
        return progress, queries[progress.discovery_query_index]

    async def _persist_page(
        self,
        job_id: UUID,
        prepared_progress: ZipProgress,
        prepared_query: DiscoveryQuery,
        page: DiscoveryPage,
    ) -> DiscoveryOutcome:
        """Atomically insert candidates and advance only the still-current ZIP page."""
        try:
            async with self._session_factory() as session:
                commit_started = 0.0
                try:
                    async with session.begin():
                        (
                            outcome,
                            updated,
                            correlation_id,
                            serper_count,
                        ) = await self._persist_page_transaction(
                            session,
                            job_id,
                            prepared_progress,
                            prepared_query,
                            page,
                        )
                        commit_started = time.perf_counter()
                except _StaleDiscoveryPageError:
                    raise
                except Exception as exc:
                    if commit_started:
                        _log_stage(
                            "DISCOVERY_DB_COMMIT_TIMING",
                            job_id,
                            prepared_progress.zip_code,
                            (time.perf_counter() - commit_started) * 1_000,
                            "failed",
                        )
                    in_transaction, origin = _transaction_diagnostics(session)
                    raise DiscoveryTransactionError(exc, in_transaction, origin) from exc
                _safe_log(
                    "info",
                    "DISCOVERY_COMMIT_TIMING",
                    job_id=str(job_id),
                    zip_code=prepared_progress.zip_code,
                    duration_ms=(time.perf_counter() - commit_started) * 1_000,
                )
                _log_stage(
                    "DISCOVERY_DB_COMMIT_TIMING",
                    job_id,
                    prepared_progress.zip_code,
                    (time.perf_counter() - commit_started) * 1_000,
                    "committed",
                )
        except _StaleDiscoveryPageError:
            current = await self._load_job(job_id)
            progress = current.zip_state.root[prepared_progress.zip_code]
            _safe_log(
                "info",
                "discovery_page_replay_ignored",
                job_id=str(job_id),
                correlation_id=current.correlation_id,
                zip_code=prepared_progress.zip_code,
                provider=page.provider,
                query=prepared_query.text,
                page=page.page,
                next_page=progress.discovery_next_page,
                transaction_outcome="stale_page_ignored",
            )
            return DiscoveryOutcome(
                zip_code=prepared_progress.zip_code,
                query=prepared_query.text,
                page=page.page,
                results_received=len(page.businesses) + page.skipped_results,
                new_candidates=0,
                skipped_results=page.skipped_results,
                skip_reasons=page.skip_reasons,
                exhausted=progress.discovery_exhausted,
            )

        _safe_log(
            "info",
            "discovery_page_committed",
            job_id=str(job_id),
            correlation_id=correlation_id,
            zip_code=prepared_progress.zip_code,
            provider=page.provider,
            query=prepared_query.text,
            page=page.page,
            results_received=outcome.results_received,
            new_candidates=outcome.new_candidates,
            candidate_yield=(
                outcome.new_candidates / outcome.results_received
                if outcome.results_received
                else 0.0
            ),
            skipped_results=outcome.skipped_results,
            skip_reasons=outcome.skip_reasons,
            serper_request_count=serper_count,
            discovery_provider=page.provider,
            next_discovery_provider=updated.discovery_provider,
            next_page=updated.discovery_next_page,
            transaction_outcome="committed",
        )
        if outcome.exhausted:
            _safe_log(
                "info",
                "ZIP_COMPLETED",
                job_id=str(job_id),
                correlation_id=correlation_id,
                zip_code=prepared_progress.zip_code,
                serper_pages_requested=updated.serper_pages_requested,
                google_places_pages_requested=updated.google_places_pages_requested,
                candidates_discovered=updated.discovered_count,
            )
        return outcome

    async def _persist_page_transaction(
        self,
        session: AsyncSession,
        job_id: UUID,
        prepared_progress: ZipProgress,
        prepared_query: DiscoveryQuery,
        page: DiscoveryPage,
    ) -> tuple[DiscoveryOutcome, ZipProgress, str, int]:
        jobs = self._job_repository_factory(session)
        candidates = self._candidate_repository_factory(session)
        job = await jobs.require(job_id)
        progress = job.zip_state.root[prepared_progress.zip_code]
        if (
            progress.discovery_query_index != prepared_query.index
            or progress.discovery_next_page != page.page
            or not self._provider_matches_page(progress, page.provider)
        ):
            raise _StaleDiscoveryPageError

        unique = {business.provider_place_id: business for business in page.businesses}
        signature = _page_signature(set(unique))
        lookup_started = time.perf_counter()
        try:
            existing = await candidates.existing_provider_place_ids(
                job_id=job.id,
                discovery_provider=page.provider,
                provider_place_ids=set(unique),
            )
        except Exception:
            _log_stage(
                "DISCOVERY_DB_LOOKUP_TIMING",
                job.id,
                progress.zip_code,
                (time.perf_counter() - lookup_started) * 1_000,
                "failed",
                candidate_count=len(unique),
                sql_execute_count=1 if unique else 0,
            )
            raise
        _safe_log(
            "info",
            "DISCOVERY_EXISTING_LOOKUP_TIMING",
            job_id=str(job.id),
            zip_code=progress.zip_code,
            candidate_count=len(unique),
            duration_ms=(time.perf_counter() - lookup_started) * 1_000,
        )
        _log_stage(
            "DISCOVERY_DB_LOOKUP_TIMING",
            job.id,
            progress.zip_code,
            (time.perf_counter() - lookup_started) * 1_000,
            "completed",
            candidate_count=len(unique),
            sql_execute_count=1 if unique else 0,
        )
        candidate_values = []
        fresh_usable_identities = 0
        skipped = page.skipped_results
        skip_reasons = dict(page.skip_reasons)
        for identity, business in unique.items():
            if identity in existing:
                _increment(skip_reasons, "existing_provider_identity")
                continue
            try:
                values = to_candidate(
                    job_id=job.id,
                    provider=page.provider,
                    requested_zip=progress.zip_code,
                    business=business,
                )
            except ValidationError:
                _increment(skip_reasons, "candidate_validation_failed")
                skipped += 1
                continue
            if values is None:
                _increment(skip_reasons, "candidate_business_rule_filtered")
                skipped += 1
                continue
            candidate_values.append(
                values.model_copy(
                    update={"company_id": job.company_id, "owner_user_id": job.owner_user_id}
                )
            )
            fresh_usable_identities += 1

        insert_started = time.perf_counter()
        try:
            batch = await candidates.create_discovered_batch(candidate_values)
        except Exception:
            _log_stage(
                "DISCOVERY_DB_INSERT_TIMING",
                job.id,
                progress.zip_code,
                (time.perf_counter() - insert_started) * 1_000,
                "failed",
                attempted_count=len(candidate_values),
            )
            raise
        new_candidates = len(batch.candidates)
        for _ in batch.concurrent_duplicate_ids:
            _increment(skip_reasons, "concurrent_duplicate")
        _safe_log(
            "info",
            "DISCOVERY_BATCH_INSERT_TIMING",
            job_id=str(job.id),
            zip_code=progress.zip_code,
            attempted_count=len(candidate_values),
            inserted_count=new_candidates,
            duration_ms=(time.perf_counter() - insert_started) * 1_000,
            retry_count=batch.retry_count,
            sql_execute_count=(1 + (2 * batch.retry_count)) if candidate_values else 0,
            parameter_set_count=len(candidate_values),
            fast_executemany=True,
        )
        _log_stage(
            "DISCOVERY_DB_INSERT_TIMING",
            job.id,
            progress.zip_code,
            (time.perf_counter() - insert_started) * 1_000,
            "completed",
            attempted_count=len(candidate_values),
            inserted_count=new_candidates,
            retry_count=batch.retry_count,
            sql_execute_count=(1 + (2 * batch.retry_count)) if candidate_values else 0,
            parameter_set_count=len(candidate_values),
        )

        results_received = len(page.businesses) + page.skipped_results
        true_empty_page = results_received == 0
        stale = (
            progress.discovery_stale_pages + 1
            if not true_empty_page and not fresh_usable_identities
            else 0
        )
        location_bias = page.location_bias or progress.discovery_location_bias
        queries = self._planner.plan(_job_request(job), progress.zip_code)
        using_fallback = (
            self._fallback_provider is not None and page.provider == self._fallback_provider.name
        )
        using_primary_google = self._provider.name == "google_places" and page.provider == (
            self._provider.name
        )
        using_google = using_fallback or using_primary_google
        next_provider = page.provider
        next_token = None
        if using_primary_google:
            has_next_page = bool(page.next_page_token) and page.page < self._fallback_max_pages
            query_exhausted = not has_next_page
            final_query = prepared_query.index + 1 >= len(queries)
            exhausted = query_exhausted and final_query
            if has_next_page:
                next_query_index = prepared_query.index
                next_page = page.page + 1
                next_token = page.next_page_token
            elif not final_query:
                next_query_index = prepared_query.index + 1
                next_page = 1
                stale = 0
                signature = None
            else:
                next_query_index = prepared_query.index
                next_page = page.page
        elif using_fallback:
            has_next_page = bool(page.next_page_token) and page.page < self._fallback_max_pages
            exhausted = not has_next_page
            next_query_index = prepared_query.index
            next_page = page.page + 1 if has_next_page else page.page
            next_token = page.next_page_token if has_next_page else None
        else:
            query_exhausted = (
                true_empty_page
                or stale >= self._stale_threshold
                or page.page >= self._max_page_depth
            )
            final_query = prepared_query.index + 1 >= len(queries)
            serper_exhausted = query_exhausted and final_query
            switch_to_fallback = serper_exhausted and self._fallback_provider is not None
            exhausted = serper_exhausted and not switch_to_fallback
            if switch_to_fallback:
                next_provider = self._fallback_provider.name
                next_query_index = 0
                next_page = 1
                stale = 0
                signature = None
            elif query_exhausted and not final_query:
                next_query_index = prepared_query.index + 1
                next_page = 1
                stale = 0
                signature = None
            else:
                next_query_index = prepared_query.index
                next_page = page.page + 1

        updated = progress.model_copy(
            update={
                "status": ZipStatus.EXHAUSTED if exhausted else ZipStatus.RUNNING,
                "discovered_count": progress.discovered_count + new_candidates,
                "google_places_pages_requested": (
                    progress.google_places_pages_requested + (1 if using_google else 0)
                ),
                "serper_pages_requested": (
                    progress.serper_pages_requested + (0 if using_google else 1)
                ),
                "discovery_provider": next_provider,
                "google_places_next_page_token": next_token,
                "discovery_query_index": next_query_index,
                "discovery_next_page": next_page,
                "discovery_stale_pages": stale,
                "discovery_exhausted": exhausted,
                "discovery_location_bias": location_bias,
                "discovery_last_page_signature": signature,
                "discovery_last_error": None,
            }
        )
        zip_update_started = time.perf_counter()
        changed = await jobs.update_zip_progress(
            job.id,
            updated,
            expected_query_index=prepared_query.index,
            expected_next_page=page.page,
        )
        _safe_log(
            "info",
            "DISCOVERY_ZIP_STATE_UPDATE_TIMING",
            job_id=str(job.id),
            zip_code=progress.zip_code,
            duration_ms=(time.perf_counter() - zip_update_started) * 1_000,
        )
        if not changed:
            raise _StaleDiscoveryPageError
        outcome = DiscoveryOutcome(
            zip_code=progress.zip_code,
            query=prepared_query.text,
            page=page.page,
            results_received=results_received,
            new_candidates=new_candidates,
            skipped_results=skipped,
            skip_reasons=skip_reasons,
            exhausted=exhausted,
        )
        return outcome, updated, job.correlation_id, job.serper_request_count

    async def _record_error(
        self,
        job_id: UUID,
        prepared_progress: ZipProgress,
        prepared_query: DiscoveryQuery,
        error: DiscoveryProviderError,
    ) -> None:
        permanent = isinstance(error, PermanentDiscoveryProviderError)
        async with self._session_factory() as session:
            try:
                async with session.begin():
                    jobs = self._job_repository_factory(session)
                    job = await jobs.require(job_id)
                    progress = job.zip_state.root[prepared_progress.zip_code]
                    attempted_provider = self._provider_for(prepared_progress)[0].name
                    if (
                        progress.discovery_query_index != prepared_query.index
                        or progress.discovery_next_page != prepared_progress.discovery_next_page
                        or not self._provider_matches_page(progress, attempted_provider)
                    ):
                        return
                    updated = progress.model_copy(
                        update={
                            "status": ZipStatus.FAILED if permanent else ZipStatus.RUNNING,
                            "serper_pages_requested": progress.serper_pages_requested
                            + (1 if attempted_provider == "serper_maps" else 0),
                            "google_places_pages_requested": progress.google_places_pages_requested
                            + (1 if attempted_provider == "google_places" else 0),
                            "discovery_exhausted": permanent,
                            "discovery_last_error": type(error).__name__,
                            "failure_summary": str(error)[:500] if permanent else None,
                        }
                    )
                    changed = await jobs.update_zip_progress(
                        job.id,
                        updated,
                        expected_query_index=prepared_query.index,
                        expected_next_page=prepared_progress.discovery_next_page,
                    )
                    if not changed:
                        raise _StaleDiscoveryPageError
            except _StaleDiscoveryPageError:
                return
            except Exception as exc:
                in_transaction, origin = _transaction_diagnostics(session)
                raise DiscoveryTransactionError(exc, in_transaction, origin) from exc
        _safe_log(
            "warning",
            "discovery_provider_failed",
            job_id=str(job_id),
            correlation_id=job.correlation_id,
            zip_code=prepared_progress.zip_code,
            provider=attempted_provider,
            error_type=type(error).__name__,
        )


def _job_request(job: Job) -> ScrapeRequest:
    return ScrapeRequest(
        target_leads=job.requested_total,
        zip_codes=job.requested_zip_codes,
        business_types=job.business_types,
        exclusions=job.exclusions,
    )


def _page_signature(identities: set[str]) -> str | None:
    if not identities:
        return None
    joined = "\0".join(sorted(identities)).encode()
    return hashlib.sha256(joined).hexdigest()


def _increment(values: dict[str, int], reason: str) -> None:
    values[reason] = values.get(reason, 0) + 1


def _average_coordinates(
    businesses: list[object],
) -> tuple[float, float] | None:
    coordinates = [
        (business.latitude, business.longitude)
        for business in businesses
        if getattr(business, "latitude", None) is not None
        and getattr(business, "longitude", None) is not None
    ]
    if not coordinates:
        return None
    return (
        sum(value[0] for value in coordinates) / len(coordinates),
        sum(value[1] for value in coordinates) / len(coordinates),
    )


def _transaction_diagnostics(session: AsyncSession) -> tuple[bool, str | None]:
    """Read only safe SQLAlchemy state; never include SQL text or parameters."""
    in_transaction = session.in_transaction()
    transaction = session.get_transaction()
    sync_transaction = getattr(transaction, "sync_transaction", None)
    origin = getattr(sync_transaction, "origin", None)
    if origin is None:
        return in_transaction, None
    return in_transaction, getattr(origin, "name", str(origin))


def _safe_log(level: str, event: str, **values: object) -> None:
    """Keep post-commit logging failures from changing durable page semantics."""
    try:
        getattr(logger, level)(event, **values)
    except Exception:
        return


def _log_stage(
    event: str,
    job_id: UUID,
    zip_code: str,
    duration_ms: float,
    outcome: str,
    **values: object,
) -> None:
    _safe_log(
        "info",
        event,
        job_id=str(job_id),
        candidate_id=None,
        zip_code=zip_code,
        duration_ms=duration_ms,
        page=None,
        outcome=outcome,
        **values,
    )
