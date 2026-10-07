"""FastAPI application factory and default application instance."""

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from functools import partial

import httpx
import structlog
from fastapi import FastAPI

from ecusa_lead_engine.adapters.intents import (
    FallbackIntentParser,
    GeminiIntentParser,
    GroqIntentParser,
    IntentParser,
    IntentParserError,
    OllamaIntentParser,
    ParsedIntent,
)
from ecusa_lead_engine.api.conversation_routes import router as conversation_router
from ecusa_lead_engine.api.job_routes import router as job_router
from ecusa_lead_engine.api.routes import metrics_router, router
from ecusa_lead_engine.api.schedule_routes import router as schedule_router
from ecusa_lead_engine.core.config import Settings, get_settings
from ecusa_lead_engine.core.logging import configure_logging
from ecusa_lead_engine.core.metrics import APP_INFO
from ecusa_lead_engine.crawling.crawler import WebsiteCrawler
from ecusa_lead_engine.crawling.robots import RobotsPolicy
from ecusa_lead_engine.crawling.scrapling_fetcher import ScraplingFetcherAdapter
from ecusa_lead_engine.crawling.sitemaps import SitemapDiscovery
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.delivery.auth import AuthenticationError, DotNetTokenProvider
from ecusa_lead_engine.delivery.client import DotNetProspectClient
from ecusa_lead_engine.delivery.duplicates import DotNetProspectDuplicateClient
from ecusa_lead_engine.delivery.mapping import ProspectPayloadMapper
from ecusa_lead_engine.delivery.progress import DotNetJobProgressClient, JobProgressEmitter
from ecusa_lead_engine.dispatch.publisher import CeleryJobPublisher, TemporalJobPublisher
from ecusa_lead_engine.locations import GeoNamesPostalResolver
from ecusa_lead_engine.models.conversations import ConversationMessage, IntentPatch
from ecusa_lead_engine.providers.google_places import GooglePlacesProvider
from ecusa_lead_engine.providers.serper import SerperMapsProvider
from ecusa_lead_engine.providers.zip_locations import (
    CensusZctaCentroids,
    LocalZipLocationCache,
    ZipLocationBootstrap,
)
from ecusa_lead_engine.repositories.telemetry import (
    GooglePlacesRequestRecorder,
    SerperRequestRecorder,
)
from ecusa_lead_engine.services.coordinator import JobCoordinator
from ecusa_lead_engine.services.crawling import CandidateCrawlService
from ecusa_lead_engine.services.delivery import CandidateDeliveryService
from ecusa_lead_engine.services.discovery import DiscoveryService
from ecusa_lead_engine.services.filtering import CandidateFilteringService
from ecusa_lead_engine.services.verification import EmailVerificationService
from ecusa_lead_engine.verification.verifier import build_email_verification_policy
from ecusa_lead_engine.workers.candidates import CandidateWorker
from ecusa_lead_engine.workers.delivery import DeliveryWorker
from ecusa_lead_engine.workers.jobs import JobWorker
from ecusa_lead_engine.workers.reconciliation import JobReconciliationWorker


class ReloadingIntentParser:
    """Build an intent parser from the latest SQL-backed settings for every AI request."""

    def __init__(
        self,
        settings_loader: Callable[[], Settings],
        parser_factory: Callable[[Settings], IntentParser | None],
    ) -> None:
        self._settings_loader = settings_loader
        self._parser_factory = parser_factory

    async def _current(self) -> IntentParser:
        settings = await asyncio.to_thread(self._settings_loader)
        parser = self._parser_factory(settings)
        if parser is None:
            raise IntentParserError("intent parser is not configured")
        return parser

    async def parse(self, text: str) -> ParsedIntent:
        return await (await self._current()).parse(text)

    async def parse_patch(
        self,
        message: str,
        history: list[ConversationMessage],
    ) -> IntentPatch:
        parser = await self._current()
        if not hasattr(parser, "parse_patch"):
            raise IntentParserError("conversation intent parser is not configured")
        return await parser.parse_patch(message, history)


def _reload_settings() -> Settings:
    """Discard the process cache so SQL provider changes are visible immediately."""
    get_settings.cache_clear()
    return get_settings()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Configure process-wide foundations when the application starts."""
    settings: Settings = application.state.settings
    configure_logging(settings.log_level, settings.environment)
    APP_INFO.info({"version": "0.1.0", "environment": settings.environment})
    if getattr(application.state, "dotnet_token_provider", None) is not None:
        try:
            await application.state.dotnet_token_provider.access_token()
        except AuthenticationError as exc:
            structlog.get_logger(__name__).warning(
                "dotnet_auth_startup_unavailable",
                reason=exc.reason,
                retryable=exc.retryable,
            )
    if application.state.delivery_worker is not None and not settings.temporal_dispatch_enabled:
        application.state.delivery_task = asyncio.create_task(
            application.state.delivery_worker.run(application.state.delivery_stop_event),
            name="prospect-delivery-worker",
        )
    if application.state.candidate_worker is not None:
        application.state.candidate_task = asyncio.create_task(
            application.state.candidate_worker.run(application.state.candidate_stop_event),
            name="candidate-pipeline-worker",
        )
    if application.state.job_worker is not None:
        application.state.job_task = asyncio.create_task(
            application.state.job_worker.run(application.state.job_stop_event),
            name="lead-pipeline-worker",
        )
    if application.state.job_reconciliation_worker is not None:
        application.state.job_reconciliation_task = asyncio.create_task(
            application.state.job_reconciliation_worker.run(
                application.state.job_reconciliation_stop_event
            ),
            name="job-reconciliation-worker",
        )
    structlog.get_logger(__name__).info("application_started")
    try:
        yield
    finally:
        await _shutdown_application(application)


async def _shutdown_application(application: FastAPI) -> None:
    """Best-effort, repeat-safe cleanup that always reaches connection disposal."""
    worker_tasks: list[asyncio.Task[object]] = []
    if application.state.job_task is not None:
        application.state.job_stop_event.set()
        worker_tasks.append(application.state.job_task)
    if getattr(application.state, "job_reconciliation_task", None) is not None:
        application.state.job_reconciliation_stop_event.set()
        worker_tasks.append(application.state.job_reconciliation_task)
    if application.state.candidate_task is not None:
        application.state.candidate_stop_event.set()
        application.state.candidate_worker.wake()
        worker_tasks.append(application.state.candidate_task)
    if application.state.delivery_task is not None:
        application.state.delivery_stop_event.set()
        worker_tasks.append(application.state.delivery_task)
    if worker_tasks:
        await asyncio.gather(*worker_tasks, return_exceptions=True)

    clients = [
        client
        for client in (
            application.state.delivery_http_client,
            application.state.serper_http_client,
            getattr(application.state, "google_places_http_client", None),
            getattr(application.state, "address_validation_http_client", None),
            application.state.smarty_http_client,
            getattr(application.state, "crawler_fetch_adapter", None),
        )
        if client is not None
    ]
    if clients:
        await asyncio.gather(
            *(client.aclose() for client in clients),
            return_exceptions=True,
        )

    if application.state.engine is not None:
        with suppress(Exception):
            await application.state.engine.dispose(close=True)
    # Let aioodbc deliver completion callbacks before loop teardown.
    await asyncio.sleep(0)
    with suppress(Exception):
        structlog.get_logger(__name__).info("application_stopped")


def _build_website_fetcher(settings: Settings) -> ScraplingFetcherAdapter:
    """Build the sole production website-fetch implementation."""
    if sys.version_info >= (3, 14):
        raise RuntimeError(
            "Scrapling crawling requires Python 3.13 or earlier; Python 3.14 is unsupported"
        )
    return ScraplingFetcherAdapter(
        user_agent=settings.crawler_user_agent,
        max_response_bytes=settings.crawler_max_response_bytes,
        max_redirects=settings.crawler_max_redirects,
        retry_attempts=settings.crawler_retry_attempts,
        retry_backoff_seconds=settings.crawler_retry_backoff_seconds,
        request_timeout_seconds=settings.crawler_read_timeout_seconds,
        browser_timeout_seconds=settings.scrapling_browser_timeout_seconds,
        browser_concurrency=settings.scrapling_browser_concurrency,
    )


def create_app(
    settings: Settings | None = None,
    intent_parser: IntentParser | None = None,
    prospect_payload_mapper: ProspectPayloadMapper | None = None,
    idempotent_conflict: Callable[[httpx.Response], bool] | None = None,
) -> FastAPI:
    """Create an application instance without connecting to external services."""
    resolved_settings = settings or get_settings()
    application = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.engine = None
    application.state.session_factory = None
    application.state.delivery_worker = None
    application.state.delivery_task = None
    application.state.delivery_stop_event = asyncio.Event()
    application.state.delivery_http_client = None
    application.state.dotnet_token_provider = None
    application.state.job_progress_emitter = None
    application.state.job_worker = None
    application.state.job_coordinator = None
    application.state.job_task = None
    application.state.job_stop_event = asyncio.Event()
    application.state.job_publisher = None
    application.state.job_reconciliation_worker = None
    application.state.job_reconciliation_task = None
    application.state.job_reconciliation_stop_event = asyncio.Event()
    application.state.candidate_worker = None
    application.state.candidate_task = None
    application.state.candidate_stop_event = asyncio.Event()
    application.state.serper_http_client = None
    application.state.google_places_http_client = None
    application.state.address_validation_http_client = None
    application.state.smarty_http_client = None
    application.state.crawler_fetch_adapter = None
    application.state.location_resolver = None
    if resolved_settings.conversation_postal_data_file is not None:
        application.state.location_resolver = GeoNamesPostalResolver(
            resolved_settings.conversation_postal_data_file
        )
    if resolved_settings.sql_server_configured:
        application.state.engine = create_engine(resolved_settings)
        application.state.session_factory = create_session_factory(application.state.engine)
    token_provider = None
    if (
        resolved_settings.delivery_enabled
        or resolved_settings.job_progress_enabled
        or resolved_settings.dotnet_duplicate_lookup_enabled
    ):
        if application.state.session_factory is None:
            raise RuntimeError(".NET integration requires complete ECUSA_SQL_SERVER_* settings")
        application.state.delivery_http_client = httpx.AsyncClient(
            base_url=resolved_settings.dotnet_base_url,
            timeout=resolved_settings.dotnet_request_timeout_seconds,
        )
        token_provider = DotNetTokenProvider(
            application.state.delivery_http_client,
            login_endpoint=resolved_settings.dotnet_auth_login_endpoint,
            identifier=resolved_settings.dotnet_auth_identifier,
            password=resolved_settings.dotnet_auth_password.get_secret_value(),
        )
        application.state.dotnet_token_provider = token_provider
    if resolved_settings.job_progress_enabled:
        application.state.job_progress_emitter = JobProgressEmitter(
            application.state.session_factory,
            DotNetJobProgressClient(
                application.state.delivery_http_client,
                token_provider=token_provider,
            ),
        )
    if resolved_settings.delivery_enabled:
        delivery_client = DotNetProspectClient(
            application.state.delivery_http_client,
            prospect_endpoint=resolved_settings.dotnet_prospect_endpoint,
            token_provider=token_provider,
            idempotent_conflict=idempotent_conflict,
        )
        delivery_service = CandidateDeliveryService(
            application.state.session_factory,
            delivery_client,
            prospect_payload_mapper or ProspectPayloadMapper(),
            max_attempts=resolved_settings.delivery_max_attempts,
            backoff_base_seconds=resolved_settings.delivery_backoff_base_seconds,
            backoff_max_seconds=resolved_settings.delivery_backoff_max_seconds,
            jitter_ratio=resolved_settings.delivery_backoff_jitter_ratio,
            progress_emission=(
                application.state.job_progress_emitter.emit
                if application.state.job_progress_emitter is not None
                else None
            ),
        )
        application.state.delivery_worker = DeliveryWorker(
            application.state.session_factory,
            delivery_service,
            concurrency=resolved_settings.delivery_concurrency,
            batch_size=resolved_settings.delivery_batch_size,
            poll_interval_seconds=resolved_settings.delivery_poll_interval_seconds,
            stale_after_seconds=resolved_settings.delivery_stale_after_seconds,
            max_attempts=resolved_settings.delivery_max_attempts,
        )
    if resolved_settings.celery_dispatch_enabled:
        from ecusa_lead_engine.celery_app import celery_app

        application.state.job_publisher = CeleryJobPublisher(
            celery_app,
            queue=resolved_settings.celery_queue_name,
        )
        structlog.get_logger(__name__).info(
            "CELERY_DISPATCH_ENABLED",
            queue=resolved_settings.celery_queue_name,
        )
    elif resolved_settings.temporal_dispatch_enabled:
        application.state.job_publisher = TemporalJobPublisher(
            target_host=resolved_settings.temporal_target_host,
            namespace=resolved_settings.temporal_namespace,
            task_queue=resolved_settings.temporal_task_queue,
        )
        if application.state.session_factory is None:
            raise RuntimeError("Temporal dispatch requires complete ECUSA_SQL_SERVER_* settings")
        application.state.job_reconciliation_worker = JobReconciliationWorker(
            application.state.session_factory,
            application.state.job_publisher,
            interval_seconds=resolved_settings.job_reconciliation_interval_seconds,
            stale_after_seconds=resolved_settings.job_worker_stale_after_seconds,
        )
        structlog.get_logger(__name__).info(
            "TEMPORAL_DISPATCH_ENABLED",
            namespace=resolved_settings.temporal_namespace,
            task_queue=resolved_settings.temporal_task_queue,
        )
    if resolved_settings.job_worker_enabled or resolved_settings.celery_dispatch_enabled:
        session_factory = application.state.session_factory
        if session_factory is None:
            raise RuntimeError("job worker requires complete ECUSA_SQL_SERVER_* settings")
        smarty_auth_id = resolved_settings.smarty_auth_id
        smarty_auth_token = resolved_settings.smarty_auth_token
        if (
            resolved_settings.smarty_zip_lookup_enabled
            and smarty_auth_id is not None
            and smarty_auth_token is not None
        ):
            application.state.smarty_http_client = httpx.AsyncClient()
        zip_locations = ZipLocationBootstrap(
            LocalZipLocationCache(resolved_settings.zip_location_cache_file),
            CensusZctaCentroids(
                resolved_settings.census_zcta_data_file
                or resolved_settings.conversation_postal_data_file
            ),
            application.state.smarty_http_client,
            smarty_enabled=resolved_settings.smarty_zip_lookup_enabled,
            smarty_auth_id=(
                smarty_auth_id.get_secret_value() if smarty_auth_id is not None else None
            ),
            smarty_auth_token=(
                smarty_auth_token.get_secret_value() if smarty_auth_token is not None else None
            ),
            smarty_base_url=resolved_settings.smarty_base_url,
            timeout_seconds=resolved_settings.smarty_timeout_seconds,
        )
        address_validation_recorder_factory = None
        mode = resolved_settings.discovery_provider_mode
        provider = None
        recorder_factory = None
        fallback_provider = None
        fallback_recorder_factory = None
        use_google = mode == "google_only" or (
            mode == "serper_google" and resolved_settings.google_places_enabled
        )
        google_provider = None
        serper_provider = None
        if use_google:
            google_api_key = resolved_settings.google_places_api_key
            if google_api_key is None:
                raise RuntimeError("Google Places requires ECUSA_GOOGLE_PLACES_API_KEY")
            application.state.google_places_http_client = httpx.AsyncClient()
            google_provider = GooglePlacesProvider(
                application.state.google_places_http_client,
                api_key=google_api_key.get_secret_value(),
                base_url=resolved_settings.google_places_base_url,
                max_concurrency=resolved_settings.google_places_max_concurrency,
                timeout_seconds=resolved_settings.google_places_timeout_seconds,
                retry_attempts=resolved_settings.google_places_retry_attempts,
                retry_backoff_seconds=resolved_settings.google_places_retry_backoff_seconds,
            )
        if mode == "google_only":
            if google_provider is None:
                raise RuntimeError("google_only discovery requires Google Places")
            provider = google_provider
            recorder_factory = partial(GooglePlacesRequestRecorder, session_factory)
        else:
            serper_api_key = resolved_settings.serper_api_key
            if serper_api_key is None:
                raise RuntimeError("Serper discovery requires ECUSA_SERPER_API_KEY")
            application.state.serper_http_client = httpx.AsyncClient()
            serper_provider = SerperMapsProvider(
                application.state.serper_http_client,
                api_key=serper_api_key.get_secret_value(),
                base_url=resolved_settings.serper_base_url,
                max_concurrency=resolved_settings.serper_max_concurrency,
                timeout_seconds=resolved_settings.serper_timeout_seconds,
                retry_attempts=resolved_settings.serper_retry_attempts,
                retry_backoff_seconds=resolved_settings.serper_retry_backoff_seconds,
            )
            provider = serper_provider
            recorder_factory = partial(SerperRequestRecorder, session_factory)
            if mode == "serper_google" and google_provider is not None:
                fallback_provider = google_provider
                fallback_recorder_factory = partial(GooglePlacesRequestRecorder, session_factory)
        if provider is None or recorder_factory is None:
            raise RuntimeError("discovery provider composition is incomplete")

        async def refresh_discovery_credentials() -> None:
            def load_current_settings() -> Settings:
                get_settings.cache_clear()
                return get_settings()

            current = await asyncio.to_thread(load_current_settings)
            if google_provider is not None and current.google_places_api_key is not None:
                google_provider.update_api_key(
                    current.google_places_api_key.get_secret_value()
                )
            if serper_provider is not None and current.serper_api_key is not None:
                serper_provider.update_api_key(current.serper_api_key.get_secret_value())
        structlog.get_logger(__name__).info(
            "DISCOVERY_PROVIDER_MODE",
            mode=mode,
            primary_provider=provider.name,
            fallback_provider=(fallback_provider.name if fallback_provider else None),
        )
        fetcher = _build_website_fetcher(resolved_settings)
        application.state.crawler_fetch_adapter = fetcher
        robots = RobotsPolicy(fetcher, resolved_settings.crawler_user_agent)
        verification_policy = build_email_verification_policy(resolved_settings)
        direct_crawler = WebsiteCrawler(
            fetcher,
            robots,
            SitemapDiscovery(
                fetcher,
                max_files=resolved_settings.crawler_max_sitemap_files,
                max_urls=resolved_settings.crawler_max_sitemap_urls,
                max_depth=resolved_settings.crawler_max_sitemap_depth,
            ),
            max_pages=resolved_settings.crawl_max_selected_pages,
            page_concurrency=resolved_settings.crawler_page_concurrency,
            homepage_pages=resolved_settings.crawler_homepage_max_pages,
            early_verifier=verification_policy.verify,
            browser_renderer=fetcher,
            first_tier_pages=resolved_settings.crawl_fast_path_page_limit,
            second_tier_pages=resolved_settings.crawl_max_selected_pages,
            max_email_candidates=resolved_settings.email_verification_max_candidates,
            homepage_timeout_seconds=resolved_settings.crawler_homepage_timeout_seconds,
            fast_path_timeout_seconds=resolved_settings.crawl_fast_path_budget_seconds,
            site_timeout_seconds=resolved_settings.crawl_max_site_budget_seconds,
        )
        crawl_service = CandidateCrawlService(
            session_factory,
            direct_crawler,
            candidate_concurrency=resolved_settings.crawler_candidate_concurrency,
        )
        discovery_service = DiscoveryService(
            provider,
            session_factory,
            recorder_factory,
            max_page_depth=resolved_settings.serper_max_page_depth,
            stale_page_threshold=resolved_settings.serper_stale_page_threshold,
            fallback_provider=fallback_provider,
            fallback_recorder_factory=fallback_recorder_factory,
            fallback_max_pages_per_zip=(resolved_settings.google_places_max_pages_per_zip),
            address_validation_recorder_factory=address_validation_recorder_factory,
            zip_locations=zip_locations,
        )

        duplicate_client = None
        if resolved_settings.dotnet_duplicate_lookup_enabled:
            duplicate_client = DotNetProspectDuplicateClient(
                application.state.delivery_http_client,
                endpoint=resolved_settings.dotnet_duplicate_lookup_endpoint,
                token_provider=token_provider,
                max_batch_size=resolved_settings.dotnet_duplicate_lookup_batch_size,
            )

        filtering_service = CandidateFilteringService(
            session_factory,
            lock_timeout_ms=resolved_settings.candidate_filter_lock_timeout_ms,
        )
        verification_service = EmailVerificationService(
            session_factory,
            verification_policy,
            duplicate_lookup=duplicate_client,
            max_candidates=resolved_settings.email_verification_max_candidates,
            lock_timeout_ms=resolved_settings.candidate_filter_lock_timeout_ms,
        )
        if resolved_settings.candidate_worker_enabled:
            application.state.candidate_worker = CandidateWorker(
                session_factory,
                filtering_service,
                crawl_service,
                verification_service,
                delivery=(
                    application.state.delivery_worker.run_candidate_once
                    if application.state.delivery_worker is not None
                    else None
                ),
                progress_emission=(
                    application.state.job_progress_emitter.emit
                    if application.state.job_progress_emitter is not None
                    else None
                ),
                concurrency=resolved_settings.candidate_worker_concurrency,
                per_user_concurrency=resolved_settings.candidate_worker_per_user_concurrency,
                per_job_concurrency=resolved_settings.candidate_worker_per_job_concurrency,
                per_zip_concurrency=resolved_settings.candidate_worker_per_zip_concurrency,
                poll_interval_seconds=resolved_settings.candidate_worker_poll_interval_seconds,
                lease_seconds=resolved_settings.candidate_worker_lease_seconds,
                max_attempts=resolved_settings.candidate_worker_max_attempts,
                retry_base_seconds=resolved_settings.candidate_worker_retry_base_seconds,
                retry_max_seconds=resolved_settings.candidate_worker_retry_max_seconds,
            )

        coordinator = JobCoordinator(
            session_factory,
            discovery_service.discover_page_wave,
            filtering_service,
            crawl_service,
            verification_service,
            delivery_enabled=resolved_settings.delivery_enabled,
            candidate_batch_size=resolved_settings.job_worker_candidate_batch_size,
            candidate_backlog=resolved_settings.job_worker_candidate_backlog,
            candidate_concurrency=resolved_settings.crawler_candidate_concurrency,
            discovery_zip_wave_concurrency=resolved_settings.discovery_zip_wave_concurrency,
            delivery_progress=(
                application.state.delivery_worker.run_job_once
                if application.state.delivery_worker is not None
                else None
            ),
            candidate_delivery_progress=(
                application.state.delivery_worker.run_candidate_once
                if application.state.delivery_worker is not None
                else None
            ),
            progress_emission=(
                application.state.job_progress_emitter.emit
                if application.state.job_progress_emitter is not None
                else None
            ),
            candidate_scheduler_enabled=resolved_settings.candidate_worker_enabled,
            candidate_wake=(
                application.state.candidate_worker.wake
                if application.state.candidate_worker is not None
                else None
            ),
        )
        application.state.job_coordinator = coordinator
        if resolved_settings.celery_dispatch_enabled:
            application.state.job_reconciliation_worker = JobReconciliationWorker(
                session_factory,
                application.state.job_publisher,
                interval_seconds=resolved_settings.job_reconciliation_interval_seconds,
                stale_after_seconds=resolved_settings.job_worker_stale_after_seconds,
            )
            structlog.get_logger(__name__).info(
                "JOB_RECONCILIATION_ENABLED",
                interval_seconds=resolved_settings.job_reconciliation_interval_seconds,
            )
        elif resolved_settings.job_worker_enabled:
            application.state.job_worker = JobWorker(
                session_factory,
                coordinator,
                concurrency=resolved_settings.job_worker_concurrency,
                poll_interval_seconds=resolved_settings.job_worker_poll_interval_seconds,
                stale_after_seconds=resolved_settings.job_worker_stale_after_seconds,
                retry_max_attempts=resolved_settings.job_worker_retry_max_attempts,
                retry_initial_delay_seconds=(
                    resolved_settings.job_worker_retry_initial_delay_seconds
                ),
                retry_max_delay_seconds=resolved_settings.job_worker_retry_max_delay_seconds,
                retry_jitter_ratio=resolved_settings.job_worker_retry_jitter_ratio,
                before_job_pass=refresh_discovery_credentials,
            )
    if intent_parser is not None:
        application.state.intent_parser = intent_parser
    elif settings is None and resolved_settings.sql_server_configured:
        application.state.intent_parser = ReloadingIntentParser(
            _reload_settings,
            _configured_intent_parser,
        )
    else:
        application.state.intent_parser = _configured_intent_parser(resolved_settings)
    application.include_router(router)
    application.include_router(conversation_router)
    application.include_router(job_router)
    application.include_router(schedule_router)
    if resolved_settings.metrics_enabled:
        application.include_router(metrics_router)
    return application


def _configured_intent_parser(settings: Settings) -> IntentParser | None:
    """Select one configured cloud parser without exposing provider secrets."""
    provider = settings.conversation_intent_provider

    def build(name: str | None) -> IntentParser | None:
        if name == "groq" and settings.groq_api_key is not None:
            return GroqIntentParser(
                settings.groq_model,
                settings.groq_timeout_seconds,
                settings.groq_api_key,
                settings.groq_base_url,
            )
        if name == "gemini" and settings.gemini_api_key is not None:
            return GeminiIntentParser(
                settings.gemini_model,
                settings.gemini_timeout_seconds,
                settings.gemini_api_key,
                settings.gemini_base_url,
            )
        if name == "ollama" and settings.ollama_model is not None:
            return OllamaIntentParser(
                base_url=settings.ollama_base_url,
                model=settings.ollama_model,
                timeout_seconds=settings.ollama_timeout_seconds,
                api_key=settings.ollama_api_key,
            )
        return None

    if provider != "auto":
        primary = build(provider)
        fallback = build(settings.conversation_fallback_provider)
        return FallbackIntentParser(primary, fallback) if primary and fallback else primary
    if (
        provider in {"auto", "groq"}
        and settings.groq_api_key is not None
        and settings.gemini_api_key is not None
    ):
        return FallbackIntentParser(
            GroqIntentParser(
                model=settings.groq_model,
                timeout_seconds=settings.groq_timeout_seconds,
                api_key=settings.groq_api_key,
                base_url=settings.groq_base_url,
            ),
            GeminiIntentParser(
                model=settings.gemini_model,
                timeout_seconds=settings.gemini_timeout_seconds,
                api_key=settings.gemini_api_key,
                base_url=settings.gemini_base_url,
            ),
        )
    if provider in {"auto", "gemini"} and settings.gemini_api_key is not None:
        return GeminiIntentParser(
            model=settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            api_key=settings.gemini_api_key,
            base_url=settings.gemini_base_url,
        )
    if provider in {"auto", "ollama"} and settings.ollama_model is not None:
        return OllamaIntentParser(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            timeout_seconds=settings.ollama_timeout_seconds,
            api_key=settings.ollama_api_key,
        )
    return None


app = create_app()
