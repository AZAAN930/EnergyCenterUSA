"""Process-local persistent async runtime for Celery worker children."""

import asyncio
import threading
from concurrent.futures import Future
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import structlog

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.crawling.crawler import WebsiteCrawler
from ecusa_lead_engine.crawling.robots import RobotsPolicy
from ecusa_lead_engine.crawling.scrapling_fetcher import ScraplingFetcherAdapter
from ecusa_lead_engine.crawling.sitemaps import SitemapDiscovery
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.delivery.auth import DotNetTokenProvider
from ecusa_lead_engine.delivery.client import DotNetProspectClient
from ecusa_lead_engine.delivery.duplicates import DotNetProspectDuplicateClient
from ecusa_lead_engine.delivery.mapping import ProspectPayloadMapper
from ecusa_lead_engine.delivery.progress import DotNetJobProgressClient, JobProgressEmitter
from ecusa_lead_engine.dispatch.publisher import JobPublisher
from ecusa_lead_engine.models.persistence import JobStatus
from ecusa_lead_engine.providers.serper import SerperMapsProvider
from ecusa_lead_engine.providers.zip_locations import (
    CensusZctaCentroids,
    LocalZipLocationCache,
    ZipLocationBootstrap,
)
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.repositories.telemetry import SerperRequestRecorder
from ecusa_lead_engine.services.coordinator import JobCoordinator
from ecusa_lead_engine.services.crawling import CandidateCrawlService
from ecusa_lead_engine.services.delivery import CandidateDeliveryService
from ecusa_lead_engine.services.discovery import DiscoveryService
from ecusa_lead_engine.services.filtering import CandidateFilteringService
from ecusa_lead_engine.services.target_controller import TargetDecision
from ecusa_lead_engine.services.verification import EmailVerificationService
from ecusa_lead_engine.verification.verifier import build_email_verification_policy
from ecusa_lead_engine.workers.delivery import DeliveryWorker

logger = structlog.get_logger(__name__)


class AsyncCeleryWorkerRuntime:
    """Own one event loop and all async resources in one Celery child process."""

    def __init__(self, settings: Settings, publisher: JobPublisher) -> None:
        self._settings = settings
        self._publisher = publisher
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="celery-async-runtime",
            daemon=True,
        )
        self._coordinator: JobCoordinator | None = None
        self._session_factory = None
        self._engine = None
        self._clients: list[object] = []
        self._owner = uuid4()

    def start(self) -> None:
        self._thread.start()
        self._submit(self._initialize()).result()

    def execute(
        self, job_id: UUID, company_id: UUID | None = None, owner_user_id: UUID | None = None
    ) -> str:
        return self._submit(self._execute(job_id, company_id, owner_user_id)).result()

    def fail_job(self, job_id: UUID) -> None:
        self._submit(self._fail_job(job_id)).result()

    def close(self) -> None:
        if not self._thread.is_alive():
            return
        with suppress(Exception):
            self._submit(self._close()).result()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coroutine) -> Future:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop)

    async def _initialize(self) -> None:
        settings = self._settings
        self._engine = create_engine(settings)
        self._session_factory = create_session_factory(self._engine)
        serper_http = httpx.AsyncClient()
        self._clients.append(serper_http)
        smarty_http = None
        smarty_auth_id = settings.smarty_auth_id
        smarty_auth_token = settings.smarty_auth_token
        if (
            settings.smarty_zip_lookup_enabled
            and smarty_auth_id is not None
            and smarty_auth_token is not None
        ):
            smarty_http = httpx.AsyncClient()
            self._clients.append(smarty_http)
        dotnet_http = None
        token_provider = None
        if (
            settings.delivery_enabled
            or settings.job_progress_enabled
            or settings.dotnet_duplicate_lookup_enabled
        ):
            dotnet_http = httpx.AsyncClient(
                base_url=settings.dotnet_base_url,
                timeout=settings.dotnet_request_timeout_seconds,
            )
            self._clients.append(dotnet_http)
            token_provider = DotNetTokenProvider(
                dotnet_http,
                login_endpoint=settings.dotnet_auth_login_endpoint,
                identifier=settings.dotnet_auth_identifier,
                password=settings.dotnet_auth_password.get_secret_value(),
                worker_key=(
                    settings.dotnet_auth_worker_key.get_secret_value()
                    if settings.dotnet_auth_worker_key is not None
                    else None
                ),
            )

        progress = None
        if settings.job_progress_enabled:
            progress = JobProgressEmitter(
                self._session_factory,
                DotNetJobProgressClient(dotnet_http, token_provider=token_provider),
            )

        delivery_worker = None
        if settings.delivery_enabled:
            delivery_service = CandidateDeliveryService(
                self._session_factory,
                DotNetProspectClient(
                    dotnet_http,
                    prospect_endpoint=settings.dotnet_prospect_endpoint,
                    token_provider=token_provider,
                ),
                ProspectPayloadMapper(),
                max_attempts=settings.delivery_max_attempts,
                backoff_base_seconds=settings.delivery_backoff_base_seconds,
                backoff_max_seconds=settings.delivery_backoff_max_seconds,
                jitter_ratio=settings.delivery_backoff_jitter_ratio,
                progress_emission=progress.emit if progress is not None else None,
            )
            delivery_worker = DeliveryWorker(
                self._session_factory,
                delivery_service,
                concurrency=settings.delivery_concurrency,
                batch_size=settings.delivery_batch_size,
                poll_interval_seconds=settings.delivery_poll_interval_seconds,
                stale_after_seconds=settings.delivery_stale_after_seconds,
                max_attempts=settings.delivery_max_attempts,
            )

        fetcher = ScraplingFetcherAdapter(
            user_agent=settings.crawler_user_agent,
            max_response_bytes=settings.crawler_max_response_bytes,
            max_redirects=settings.crawler_max_redirects,
            retry_attempts=settings.crawler_retry_attempts,
            retry_backoff_seconds=settings.crawler_retry_backoff_seconds,
            request_timeout_seconds=settings.crawler_read_timeout_seconds,
            browser_timeout_seconds=settings.scrapling_browser_timeout_seconds,
            browser_concurrency=settings.scrapling_browser_concurrency,
        )
        self._clients.append(fetcher)
        verification_policy = build_email_verification_policy(settings)
        crawler = WebsiteCrawler(
            fetcher,
            RobotsPolicy(fetcher, settings.crawler_user_agent),
            SitemapDiscovery(
                fetcher,
                max_files=settings.crawler_max_sitemap_files,
                max_urls=settings.crawler_max_sitemap_urls,
                max_depth=settings.crawler_max_sitemap_depth,
            ),
            max_pages=settings.crawl_max_selected_pages,
            page_concurrency=settings.crawler_page_concurrency,
            homepage_pages=settings.crawler_homepage_max_pages,
            early_verifier=verification_policy.verify,
            browser_renderer=fetcher,
            first_tier_pages=settings.crawl_fast_path_page_limit,
            second_tier_pages=settings.crawl_max_selected_pages,
            max_email_candidates=settings.email_verification_max_candidates,
            homepage_timeout_seconds=settings.crawler_homepage_timeout_seconds,
            fast_path_timeout_seconds=settings.crawl_fast_path_budget_seconds,
            site_timeout_seconds=settings.crawl_max_site_budget_seconds,
        )
        crawl_service = CandidateCrawlService(
            self._session_factory,
            crawler,
            candidate_concurrency=settings.crawler_candidate_concurrency,
        )
        provider = SerperMapsProvider(
            serper_http,
            api_key=settings.serper_api_key.get_secret_value(),
            base_url=settings.serper_base_url,
            max_concurrency=settings.serper_max_concurrency,
            timeout_seconds=settings.serper_timeout_seconds,
            retry_attempts=settings.serper_retry_attempts,
            retry_backoff_seconds=settings.serper_retry_backoff_seconds,
        )
        discovery = DiscoveryService(
            provider,
            self._session_factory,
            lambda job_id: SerperRequestRecorder(self._session_factory, job_id),
            max_page_depth=settings.serper_max_page_depth,
            stale_page_threshold=settings.serper_stale_page_threshold,
            zip_locations=ZipLocationBootstrap(
                LocalZipLocationCache(settings.zip_location_cache_file),
                CensusZctaCentroids(
                    settings.census_zcta_data_file or settings.conversation_postal_data_file
                ),
                smarty_http,
                smarty_enabled=settings.smarty_zip_lookup_enabled,
                smarty_auth_id=(
                    smarty_auth_id.get_secret_value() if smarty_auth_id is not None else None
                ),
                smarty_auth_token=(
                    smarty_auth_token.get_secret_value() if smarty_auth_token is not None else None
                ),
                smarty_base_url=settings.smarty_base_url,
                timeout_seconds=settings.smarty_timeout_seconds,
            ),
        )
        duplicate = None
        if settings.dotnet_duplicate_lookup_enabled:
            duplicate = DotNetProspectDuplicateClient(
                dotnet_http,
                endpoint=settings.dotnet_duplicate_lookup_endpoint,
                token_provider=token_provider,
                max_batch_size=settings.dotnet_duplicate_lookup_batch_size,
            )
        filtering = CandidateFilteringService(
            self._session_factory,
            lock_timeout_ms=settings.candidate_filter_lock_timeout_ms,
        )
        verification = EmailVerificationService(
            self._session_factory,
            verification_policy,
            duplicate_lookup=duplicate,
            max_candidates=settings.email_verification_max_candidates,
            lock_timeout_ms=settings.candidate_filter_lock_timeout_ms,
        )
        self._coordinator = JobCoordinator(
            self._session_factory,
            discovery.discover_page_wave,
            filtering,
            crawl_service,
            verification,
            delivery_enabled=settings.delivery_enabled,
            candidate_batch_size=settings.job_worker_candidate_batch_size,
            candidate_backlog=settings.job_worker_candidate_backlog,
            candidate_concurrency=settings.crawler_candidate_concurrency,
            delivery_progress=(delivery_worker.run_job_once if delivery_worker else None),
            candidate_delivery_progress=(
                delivery_worker.run_candidate_once if delivery_worker else None
            ),
            progress_emission=progress.emit if progress is not None else None,
            candidate_scheduler_enabled=settings.candidate_worker_enabled,
            candidate_wake=None,
        )

    async def _execute(
        self, job_id: UUID, company_id: UUID | None = None, owner_user_id: UUID | None = None
    ) -> str:
        assert self._session_factory is not None
        assert self._coordinator is not None
        started = asyncio.get_running_loop().time()
        logger.info("CELERY_JOB_CLAIM_STARTED", job_id=str(job_id))
        owner = getattr(self, "_owner", None)
        if owner is None:
            owner = self._owner = uuid4()
        async with self._session_factory.begin() as session:
            job = await JobRepository(session).claim_by_id(
                job_id,
                lease_owner=owner,
                now=datetime.now(UTC),
                lease_expires_at=datetime.now(UTC)
                + timedelta(seconds=self._settings.job_worker_stale_after_seconds),
                company_id=company_id,
                owner_user_id=owner_user_id,
            )
        if job is None:
            return "not_claimed"
        logger.info(
            "CELERY_JOB_CLAIMED",
            job_id=str(job.id),
            correlation_id=job.correlation_id,
            status=job.status,
        )
        stop = asyncio.Event()
        heartbeat = asyncio.create_task(self._heartbeat(job_id, stop))
        logger.info(
            "CELERY_COORDINATOR_PASS_STARTED",
            job_id=str(job.id),
            correlation_id=job.correlation_id,
        )
        try:
            result = await self._coordinator.run_pass(job_id)
        except Exception as exc:
            logger.error(
                "CELERY_COORDINATOR_PASS_FAILED",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                duration_ms=(asyncio.get_running_loop().time() - started) * 1_000,
                error_type=type(exc).__name__,
            )
            await self._release(job_id)
            raise
        finally:
            stop.set()
            await heartbeat
        logger.info(
            "CELERY_COORDINATOR_PASS_COMPLETED",
            job_id=str(job.id),
            correlation_id=job.correlation_id,
            duration_ms=(asyncio.get_running_loop().time() - started) * 1_000,
            status=result.disposition.value,
            terminal=result.terminal,
        )
        if result.terminal:
            return "terminal"
        waiting = result.target_decision in {
            TargetDecision.CONTINUE_DELIVERIES,
            TargetDecision.WAIT_FOR_INFLIGHT,
        }
        countdown = self._settings.target_recheck_delay_seconds if waiting else None
        await self._release(job_id, delay_seconds=countdown or 0)
        published = await self._publisher.publish(
            job_id,
            company_id=getattr(job, "company_id", None) or UUID(int=0),
            owner_user_id=getattr(job, "owner_user_id", None) or UUID(int=0),
            correlation_id=job.correlation_id,
            countdown=countdown,
        )
        logger.info(
            "TARGET_CONTROLLER_RECHECK_SCHEDULED",
            job_id=str(job.id),
            decision=(result.target_decision.value if result.target_decision is not None else None),
            countdown=countdown or 0,
            reason="waiting_for_async_work" if waiting else "immediate_work_available",
            published=published,
        )
        if published:
            logger.info(
                "CELERY_JOB_REQUEUED",
                job_id=str(job.id),
                correlation_id=job.correlation_id,
                status=result.disposition.value,
            )
            return "requeued"
        return "publish_failed"

    async def _release(self, job_id: UUID, *, delay_seconds: float = 0) -> None:
        available_at = datetime.now(UTC) + timedelta(seconds=delay_seconds)
        async with self._session_factory.begin() as session:
            await JobRepository(session).release_claim(
                job_id, lease_owner=self._owner, available_at=available_at
            )

    async def _fail_job(self, job_id: UUID) -> None:
        assert self._session_factory is not None
        async with self._session_factory.begin() as session:
            repository = JobRepository(session)
            job = await repository.require(job_id)
            if JobStatus(job.status) is JobStatus.RUNNING:
                await repository.update_state(
                    job_id,
                    JobStatus.FAILED,
                    failure_summary="Internal processing error",
                )

    async def _heartbeat(self, job_id: UUID, stop: asyncio.Event) -> None:
        interval = self._settings.job_worker_stale_after_seconds / 3
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                continue
            except TimeoutError:
                pass
            try:
                async with self._session_factory.begin() as session:
                    if not await JobRepository(session).touch_claim(
                        job_id,
                        lease_owner=self._owner,
                        lease_expires_at=datetime.now(UTC)
                        + timedelta(seconds=self._settings.job_worker_stale_after_seconds),
                    ):
                        return
            except Exception as exc:
                logger.warning(
                    "job_heartbeat_failed",
                    job_id=str(job_id),
                    error_type=type(exc).__name__,
                )

    async def _close(self) -> None:
        if self._clients:
            await asyncio.gather(
                *(client.aclose() for client in self._clients),
                return_exceptions=True,
            )
        if self._engine is not None:
            await self._engine.dispose(close=True)
        await asyncio.sleep(0)
