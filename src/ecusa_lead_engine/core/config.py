"""Environment-backed application configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import ClassVar, Literal

import pyodbc
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated settings loaded from environment variables or a local .env file."""

    provider_validation_deferred: ClassVar[bool] = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        env_prefix="ECUSA_",
        extra="ignore",
        case_sensitive=False,
        str_strip_whitespace=True,
    )

    app_name: str = "ECUSA Lead Engine"
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    metrics_enabled: bool = True
    bulk_upload_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)

    ollama_base_url: str = Field(default="http://127.0.0.1:11434", min_length=1)
    ollama_api_key: SecretStr | None = Field(default=None, min_length=1)
    ollama_model: str | None = Field(default=None, min_length=1)
    ollama_timeout_seconds: float = Field(default=30.0, gt=0)
    conversation_intent_provider: Literal["auto", "ollama", "groq", "gemini"] = "auto"
    conversation_fallback_provider: Literal["ollama", "groq", "gemini"] | None = None
    groq_api_key: SecretStr | None = Field(default=None, min_length=1)
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = Field(default="openai/gpt-oss-20b", min_length=1)
    groq_timeout_seconds: float = Field(default=15.0, gt=0)
    gemini_api_key: SecretStr | None = Field(default=None, min_length=1)
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = Field(default="gemini-2.5-flash-lite", min_length=1)
    gemini_timeout_seconds: float = Field(default=15.0, gt=0)

    conversation_postal_data_file: Path | None = None
    conversation_retention_days: int = Field(default=30, ge=1)
    conversation_history_limit: int = Field(default=12, ge=2, le=50)
    conversation_replay_limit: int = Field(default=20, ge=1, le=100)
    conversation_message_max_length: int = Field(default=4_000, ge=1, le=20_000)
    conversation_llm_context_max_chars: int = Field(default=12_000, ge=1, le=100_000)
    conversation_resolved_zip_limit: int = Field(default=25, ge=1, le=100)

    scheduler_enabled: bool = False
    scheduler_poll_interval_seconds: float = Field(default=30.0, gt=0)
    scheduler_max_occurrences_per_poll: int = Field(default=100, ge=1)

    job_worker_enabled: bool = False
    job_worker_poll_interval_seconds: float = Field(default=5.0, gt=0)
    job_worker_concurrency: int = Field(default=2, ge=1)
    job_worker_candidate_batch_size: int = Field(default=20, ge=1)
    job_worker_candidate_backlog: int = Field(default=50, ge=1)
    job_worker_stale_after_seconds: float = Field(default=3600.0, gt=0)
    job_worker_retry_max_attempts: int = Field(default=3, ge=1)
    job_worker_retry_initial_delay_seconds: float = Field(default=5.0, gt=0)
    job_worker_retry_max_delay_seconds: float = Field(default=60.0, gt=0)
    job_worker_retry_jitter_ratio: float = Field(default=0.2, ge=0, le=1)

    celery_dispatch_enabled: bool = False
    celery_broker_url: SecretStr | None = Field(default=None, min_length=1)
    celery_queue_name: str = Field(default="ecusa.jobs", min_length=1)
    job_reconciliation_interval_seconds: float = Field(default=60.0, ge=60.0)
    target_recheck_delay_seconds: float = Field(default=5.0, gt=0)

    temporal_dispatch_enabled: bool = False
    temporal_target_host: str = Field(default="127.0.0.1:7233", min_length=1)
    temporal_namespace: str = Field(default="default", min_length=1)
    temporal_task_queue: str = Field(default="ecusa-lead-jobs", min_length=1)

    candidate_worker_enabled: bool = False
    candidate_worker_concurrency: int = Field(default=10, ge=1)
    candidate_worker_per_user_concurrency: int = Field(default=10, ge=1)
    candidate_worker_per_job_concurrency: int = Field(default=10, ge=1)
    candidate_worker_per_zip_concurrency: int = Field(default=5, ge=1)
    candidate_worker_poll_interval_seconds: float = Field(default=2.0, gt=0)
    candidate_worker_lease_seconds: float = Field(default=120.0, gt=0)
    candidate_worker_max_attempts: int = Field(default=5, ge=1)
    candidate_worker_retry_base_seconds: float = Field(default=5.0, gt=0)
    candidate_worker_retry_max_seconds: float = Field(default=300.0, gt=0)

    discovery_provider_mode: Literal["serper_google", "google_only", "serper_only"] = (
        "serper_google"
    )
    serper_api_key: SecretStr | None = None
    serper_base_url: str = Field(default="https://google.serper.dev", min_length=1)
    serper_timeout_seconds: float = Field(default=20.0, gt=0)
    serper_max_concurrency: int = Field(default=4, ge=1)
    discovery_zip_wave_concurrency: int = Field(default=5, ge=1)
    serper_max_page_depth: int = Field(default=100, ge=1, le=100)
    serper_stale_page_threshold: int = Field(default=3, ge=1)
    serper_retry_attempts: int = Field(default=3, ge=1)
    serper_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    google_places_enabled: bool = False
    google_places_api_key: SecretStr | None = None
    google_places_base_url: str = Field(default="https://places.googleapis.com/v1", min_length=1)
    google_places_timeout_seconds: float = Field(default=20.0, gt=0)
    google_places_max_concurrency: int = Field(default=2, ge=1)
    google_places_max_pages_per_zip: int = Field(default=3, ge=1, le=3)
    google_places_retry_attempts: int = Field(default=3, ge=1)
    google_places_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    google_address_validation_enabled: bool = False
    google_address_validation_api_key: SecretStr | None = None
    google_address_validation_base_url: str = Field(
        default="https://addressvalidation.googleapis.com/v1", min_length=1
    )
    google_address_validation_timeout_seconds: float = Field(default=10.0, gt=0)
    google_address_validation_max_concurrency: int = Field(default=2, ge=1)
    google_address_validation_retry_attempts: int = Field(default=2, ge=1)
    google_address_validation_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    smarty_zip_lookup_enabled: bool = True
    smarty_auth_id: SecretStr | None = Field(default=None, min_length=1)
    smarty_auth_token: SecretStr | None = Field(default=None, min_length=1)
    smarty_base_url: str = Field(
        default="https://us-zipcode.api.smarty.com",
        min_length=1,
    )
    smarty_timeout_seconds: float = Field(default=10.0, gt=0)
    zip_location_cache_file: Path = Path(".cache/ecusa_zip_locations.json")
    census_zcta_data_file: Path | None = None

    candidate_filter_lock_timeout_ms: int = Field(default=5_000, ge=0)

    crawler_engine: Literal["scrapling"] = "scrapling"
    crawler_user_agent: str = Field(
        default=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/140.0.0.0 Safari/537.36"
        ),
        min_length=1,
    )
    crawler_read_timeout_seconds: float = Field(default=10.0, gt=0)
    crawler_candidate_concurrency: int = Field(default=4, ge=1)
    crawler_page_concurrency: int = Field(default=3, ge=1, le=3)
    crawl_fast_path_page_limit: int = Field(default=4, ge=1, le=8)
    crawl_fast_path_budget_seconds: float = Field(default=12.0, gt=0, le=30)
    crawl_max_selected_pages: int = Field(default=12, ge=1, le=25)
    crawl_max_site_budget_seconds: float = Field(default=25.0, gt=0, le=60)
    # Retained as compatibility ceilings for existing deployments. The adaptive
    # ECUSA_CRAWL_* settings above are the active production policy.
    crawler_max_pages_per_site: int = Field(default=25, ge=1, le=25)
    crawler_homepage_max_pages: int = Field(default=1, ge=1, le=1)
    crawler_first_tier_pages: int = Field(default=4, ge=1, le=25)
    crawler_second_tier_pages: int = Field(default=8, ge=1, le=25)
    crawler_max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=1024)
    crawler_max_redirects: int = Field(default=5, ge=0)
    crawler_retry_attempts: int = Field(default=3, ge=1)
    crawler_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    crawler_homepage_timeout_seconds: float = Field(default=8.0, gt=0)
    scrapling_browser_timeout_seconds: float = Field(default=12.0, gt=0, le=30)
    scrapling_browser_concurrency: int = Field(default=2, ge=1)
    scrapling_site_timeout_seconds: float = Field(default=25.0, gt=0, le=60)
    crawler_max_sitemap_files: int = Field(default=5, ge=1)
    crawler_max_sitemap_urls: int = Field(default=200, ge=1)
    crawler_max_sitemap_depth: int = Field(default=2, ge=0)

    email_verification_max_candidates: int = Field(default=5, ge=1)
    dns_timeout_seconds: float = Field(default=3.0, gt=0)
    dns_lifetime_seconds: float = Field(default=8.0, gt=0)
    dns_concurrency: int = Field(default=10, ge=1)
    dns_max_mx_hosts: int = Field(default=3, ge=1)
    dns_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    dns_cache_max_entries: int = Field(default=2_000, ge=1)
    smtp_verification_enabled: bool = False
    smtp_connection_timeout_seconds: float = Field(default=10.0, gt=0)
    smtp_command_timeout_seconds: float = Field(default=10.0, gt=0)
    smtp_concurrency: int = Field(default=5, ge=1)
    smtp_probe_from_email: str | None = Field(default=None, min_length=3)
    smtp_helo_hostname: str | None = Field(default=None, min_length=1)
    smtp_catch_all_enabled: bool = True
    smtp_catch_all_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    smtp_catch_all_cache_max_entries: int = Field(default=2_000, ge=1)

    delivery_enabled: bool = False
    job_progress_enabled: bool = False
    dotnet_base_url: str | None = Field(default=None, min_length=1)
    dotnet_prospect_endpoint: str = Field(default="/api/prospects", min_length=1)
    dotnet_duplicate_lookup_enabled: bool = False
    dotnet_duplicate_lookup_endpoint: str = Field(
        default="/api/internal/prospects/duplicates:lookup",
        min_length=1,
    )
    dotnet_duplicate_lookup_batch_size: int = Field(default=50, ge=1, le=500)
    dotnet_auth_login_endpoint: str = Field(default="/api/auth/worker-login", min_length=1)
    dotnet_auth_identifier: str | None = Field(default=None, min_length=1)
    dotnet_auth_password: SecretStr | None = Field(default=None, min_length=1)
    dotnet_auth_worker_key: SecretStr | None = Field(default=None, min_length=16)
    dotnet_request_timeout_seconds: float = Field(default=30.0, gt=0)
    delivery_concurrency: int = Field(default=5, ge=1)
    delivery_batch_size: int = Field(default=10, ge=1)
    delivery_poll_interval_seconds: float = Field(default=5.0, gt=0)
    delivery_max_attempts: int = Field(default=5, ge=1)
    delivery_backoff_base_seconds: float = Field(default=30.0, gt=0)
    delivery_backoff_max_seconds: float = Field(default=3600.0, gt=0)
    delivery_backoff_jitter_ratio: float = Field(default=0.2, ge=0, le=1)
    delivery_stale_after_seconds: float = Field(default=300.0, gt=0)

    sql_server_host: str | None = Field(default=None, min_length=1)
    sql_server_port: int = Field(default=1433, ge=1, le=65535)
    sql_server_database: str | None = Field(default=None, min_length=1)
    sql_server_username: str | None = Field(default=None, min_length=1)
    sql_server_password: SecretStr | None = Field(default=None, min_length=1)
    sql_server_driver: str = Field(
        default="ODBC Driver 18 for SQL Server",
        min_length=1,
    )
    sql_server_encrypt: bool = True
    sql_server_trust_server_certificate: bool = False
    sql_server_pool_size: int = Field(default=5, ge=1)
    sql_server_max_overflow: int = Field(default=5, ge=0)
    sql_server_pool_timeout_seconds: float = Field(default=30.0, gt=0)

    @model_validator(mode="after")
    def validate_configuration(self) -> Settings:
        """Validate cross-field database and delivery configuration."""
        identity = {
            "host": self.sql_server_host,
            "database": self.sql_server_database,
            "username": self.sql_server_username,
            "password": self.sql_server_password,
        }
        configured = [name for name, value in identity.items() if value is not None]
        missing = [name for name, value in identity.items() if value is None]
        if configured and missing:
            missing_names = ", ".join(f"ECUSA_SQL_SERVER_{name.upper()}" for name in missing)
            raise ValueError(f"incomplete SQL Server configuration; missing {missing_names}")
        if (
            not self.provider_validation_deferred
            and self.conversation_intent_provider == "groq"
            and self.groq_api_key is None
        ):
            raise ValueError("ECUSA_GROQ_API_KEY is required when Groq is selected")
        if (
            not self.provider_validation_deferred
            and self.conversation_fallback_provider == "groq"
            and self.groq_api_key is None
        ):
            raise ValueError("ECUSA_GROQ_API_KEY is required when Groq is selected as fallback")
        if (
            not self.provider_validation_deferred
            and self.conversation_fallback_provider == "gemini"
            and self.gemini_api_key is None
        ):
            raise ValueError("ECUSA_GEMINI_API_KEY is required when Gemini is selected as fallback")
        if (
            not self.provider_validation_deferred
            and self.conversation_intent_provider == "gemini"
            and self.gemini_api_key is None
        ):
            raise ValueError("ECUSA_GEMINI_API_KEY is required when Gemini is selected")
        if (
            not self.provider_validation_deferred
            and self.conversation_intent_provider == "ollama"
            and self.ollama_model is None
        ):
            raise ValueError("ECUSA_OLLAMA_MODEL is required when Ollama is selected")
        if (
            not self.provider_validation_deferred
            and self.conversation_fallback_provider == "ollama"
            and self.ollama_model is None
        ):
            raise ValueError("ECUSA_OLLAMA_MODEL is required when Ollama is selected as fallback")
        dotnet_enabled = (
            self.delivery_enabled
            or self.job_progress_enabled
            or self.dotnet_duplicate_lookup_enabled
        )
        if dotnet_enabled and self.dotnet_base_url is None:
            raise ValueError("ECUSA_DOTNET_BASE_URL is required for enabled .NET integration")
        if dotnet_enabled and self.dotnet_auth_identifier is None:
            raise ValueError(
                "ECUSA_DOTNET_AUTH_IDENTIFIER is required for enabled .NET integration"
            )
        if dotnet_enabled and self.dotnet_auth_password is None:
            raise ValueError("ECUSA_DOTNET_AUTH_PASSWORD is required for enabled .NET integration")
        if dotnet_enabled and self.dotnet_auth_worker_key is None:
            raise ValueError(
                "ECUSA_DOTNET_AUTH_WORKER_KEY is required for enabled .NET integration"
            )
        if dotnet_enabled and self.dotnet_auth_login_endpoint.rstrip("/") == "/api/auth/login":
            raise ValueError(
                "ECUSA_DOTNET_AUTH_LOGIN_ENDPOINT must use /api/auth/worker-login; "
                "interactive login would revoke the browser session"
            )
        if self.job_worker_enabled and not self.sql_server_configured:
            raise ValueError(
                "complete ECUSA_SQL_SERVER_* settings are required when job worker is enabled"
            )
        if (
            not self.provider_validation_deferred
            and self.job_worker_enabled
            and self.discovery_provider_mode != "google_only"
            and self.serper_api_key is None
        ):
            raise ValueError("ECUSA_SERPER_API_KEY is required when job worker is enabled")
        if self.celery_dispatch_enabled and self.celery_broker_url is None:
            raise ValueError("ECUSA_CELERY_BROKER_URL is required when Celery dispatch is enabled")
        if (
            self.celery_broker_url is not None
            and not self.celery_broker_url.get_secret_value().startswith(
                ("amqp://", "amqps://", "pyamqp://")
            )
        ):
            raise ValueError("ECUSA_CELERY_BROKER_URL must use RabbitMQ AMQP")
        if self.celery_dispatch_enabled and not self.sql_server_configured:
            raise ValueError("complete SQL Server settings are required for Celery dispatch")
        if (
            not self.provider_validation_deferred
            and self.celery_dispatch_enabled
            and self.discovery_provider_mode != "google_only"
            and self.serper_api_key is None
        ):
            raise ValueError("ECUSA_SERPER_API_KEY is required when Celery dispatch is enabled")
        if self.temporal_dispatch_enabled and (
            self.job_worker_enabled or self.celery_dispatch_enabled
        ):
            raise ValueError(
                "ECUSA_TEMPORAL_DISPATCH_ENABLED cannot be combined with "
                "ECUSA_JOB_WORKER_ENABLED or ECUSA_CELERY_DISPATCH_ENABLED"
            )
        if self.temporal_dispatch_enabled and not self.sql_server_configured:
            raise ValueError("complete SQL Server settings are required for Temporal dispatch")
        if (
            not self.provider_validation_deferred
            and self.temporal_dispatch_enabled
            and self.discovery_provider_mode != "google_only"
            and self.serper_api_key is None
        ):
            raise ValueError("ECUSA_SERPER_API_KEY is required when Temporal dispatch is enabled")
        google_discovery_enabled = self.discovery_provider_mode == "google_only" or (
            self.discovery_provider_mode == "serper_google" and self.google_places_enabled
        )
        if (
            not self.provider_validation_deferred
            and google_discovery_enabled
            and self.google_places_api_key is None
        ):
            raise ValueError(
                "ECUSA_GOOGLE_PLACES_API_KEY is required when Google Places is enabled"
            )
        if (
            not self.provider_validation_deferred
            and self.google_address_validation_enabled
            and self.google_address_validation_api_key is None
            and self.google_places_api_key is None
        ):
            raise ValueError(
                "ECUSA_GOOGLE_ADDRESS_VALIDATION_API_KEY or ECUSA_GOOGLE_PLACES_API_KEY "
                "is required when Google Address Validation is enabled"
            )
        production_worker = self.environment == "production" and (
            self.job_worker_enabled
            or self.celery_dispatch_enabled
            or self.temporal_dispatch_enabled
        )
        if (
            production_worker
            and not self.candidate_worker_enabled
            and not self.temporal_dispatch_enabled
        ):
            raise ValueError(
                "ECUSA_CANDIDATE_WORKER_ENABLED must be true for a production job worker"
            )
        if production_worker and not self.dotnet_duplicate_lookup_enabled:
            raise ValueError(
                "ECUSA_DOTNET_DUPLICATE_LOOKUP_ENABLED must be true for a production job worker"
            )
        if (
            production_worker
            and self.smtp_verification_enabled
            and self.smtp_probe_from_email is None
        ):
            raise ValueError("ECUSA_SMTP_PROBE_FROM_EMAIL is required for a production job worker")
        if production_worker and self.smtp_verification_enabled and self.smtp_helo_hostname is None:
            raise ValueError("ECUSA_SMTP_HELO_HOSTNAME is required for a production job worker")
        if production_worker and self.smtp_verification_enabled and not self.smtp_catch_all_enabled:
            raise ValueError(
                "ECUSA_SMTP_CATCH_ALL_ENABLED must be true for a production job worker"
            )
        if self.delivery_backoff_max_seconds < self.delivery_backoff_base_seconds:
            raise ValueError("ECUSA_DELIVERY_BACKOFF_MAX_SECONDS must be at least the base backoff")
        if self.job_worker_retry_max_delay_seconds < self.job_worker_retry_initial_delay_seconds:
            raise ValueError(
                "ECUSA_JOB_WORKER_RETRY_MAX_DELAY_SECONDS must be at least the initial delay"
            )
        if self.candidate_worker_retry_max_seconds < self.candidate_worker_retry_base_seconds:
            raise ValueError(
                "ECUSA_CANDIDATE_WORKER_RETRY_MAX_SECONDS must be at least the base delay"
            )
        if self.candidate_worker_per_job_concurrency > self.candidate_worker_concurrency:
            raise ValueError(
                "ECUSA_CANDIDATE_WORKER_PER_JOB_CONCURRENCY must not exceed global concurrency"
            )
        if self.candidate_worker_per_user_concurrency > self.candidate_worker_concurrency:
            raise ValueError(
                "ECUSA_CANDIDATE_WORKER_PER_USER_CONCURRENCY must not exceed global concurrency"
            )
        if self.candidate_worker_per_zip_concurrency > self.candidate_worker_per_job_concurrency:
            raise ValueError(
                "ECUSA_CANDIDATE_WORKER_PER_ZIP_CONCURRENCY must not exceed the per-job limit"
            )
        if self.crawler_first_tier_pages > self.crawler_second_tier_pages:
            raise ValueError("ECUSA_CRAWLER_FIRST_TIER_PAGES must not exceed the second tier")
        if self.crawler_second_tier_pages > self.crawler_max_pages_per_site:
            raise ValueError("ECUSA_CRAWLER_SECOND_TIER_PAGES must not exceed the per-site limit")
        if self.crawl_fast_path_page_limit > self.crawl_max_selected_pages:
            raise ValueError(
                "ECUSA_CRAWL_FAST_PATH_PAGE_LIMIT must not exceed the selected-page limit"
            )
        if self.crawl_fast_path_budget_seconds > self.crawl_max_site_budget_seconds:
            raise ValueError("ECUSA_CRAWL_FAST_PATH_BUDGET_SECONDS must not exceed the site budget")
        return self

    @property
    def sql_server_configured(self) -> bool:
        """Return whether a complete SQL Server identity is present."""
        return self.sql_server_host is not None


class _BootstrapSettings(Settings):
    """Load infrastructure settings before provider secrets are read from SQL Server."""

    provider_validation_deferred: ClassVar[bool] = True


@lru_cache
def get_settings() -> Settings:
    """Return one settings instance per process."""
    base = _BootstrapSettings()
    if not base.sql_server_configured:
        return Settings(**base.model_dump())
    password = base.sql_server_password.get_secret_value()
    connection_string = ";".join(
        (
            f"DRIVER={{{base.sql_server_driver}}}",
            f"SERVER={base.sql_server_host},{base.sql_server_port}",
            f"DATABASE={base.sql_server_database}",
            f"UID={base.sql_server_username}",
            f"PWD={password}",
            f"Encrypt={'yes' if base.sql_server_encrypt else 'no'}",
            f"TrustServerCertificate={'yes' if base.sql_server_trust_server_certificate else 'no'}",
        )
    )
    try:
        with pyodbc.connect(connection_string, timeout=5) as connection:
            row = (
                connection.cursor()
                .execute(
                    """
                    SELECT discovery_provider, google_places_api_key, serper_api_key,
                           intent_provider, primary_model, primary_api_key,
                           fallback_provider, fallback_model, fallback_api_key,
                           google_places_base_url, serper_base_url, ollama_base_url,
                           groq_base_url, gemini_base_url
                    FROM app_config.scraper_configuration
                    WHERE id = 1
                    """
                )
                .fetchone()
            )
    except pyodbc.Error as exc:
        raise RuntimeError(
            "Unable to load scraper provider configuration from SQL Server. "
            "Verify ECUSA_SQL_SERVER_HOST, port, database, credentials, and Coolify network access."
        ) from exc
    if row is None:
        raise RuntimeError(
            "Missing app_config.scraper_configuration row with id = 1 in SQL Server."
        )
    fallback_provider = row[6].strip() if row[6] else None
    updates: dict[str, object] = {
        "discovery_provider_mode": row[0],
        "google_places_enabled": row[0] != "serper_only",
        "google_places_api_key": row[1] or base.google_places_api_key,
        "serper_api_key": row[2] or base.serper_api_key,
        "conversation_intent_provider": row[3],
        "conversation_fallback_provider": fallback_provider,
        "google_places_base_url": row[9] or base.google_places_base_url,
        "serper_base_url": row[10] or base.serper_base_url,
        "ollama_base_url": row[11] or base.ollama_base_url,
        "groq_base_url": row[12] or base.groq_base_url,
        "gemini_base_url": row[13] or base.gemini_base_url,
    }
    providers = [(row[3], row[4], row[5]), (fallback_provider, row[7], row[8])]
    for provider, model, key in providers:
        if provider == "groq":
            updates.update(
                groq_model=model or base.groq_model, groq_api_key=key or base.groq_api_key
            )
        elif provider == "gemini":
            updates.update(
                gemini_model=model or base.gemini_model, gemini_api_key=key or base.gemini_api_key
            )
        elif provider == "ollama":
            updates.update(
                ollama_model=model or base.ollama_model, ollama_api_key=key or base.ollama_api_key
            )
    return Settings(**{**base.model_dump(), **updates})
