"""Tests for environment-backed settings."""

from pathlib import Path

import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch

from ecusa_lead_engine.core.config import Settings, _BootstrapSettings


def test_settings_read_dotenv_from_working_directory(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ECUSA_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("ECUSA_OLLAMA_API_KEY", raising=False)
    (tmp_path / ".env").write_text(
        "ECUSA_OLLAMA_MODEL=dotenv-model\nECUSA_OLLAMA_API_KEY=dotenv-secret\n",
        encoding="utf-8",
    )

    settings = Settings()

    assert settings.ollama_model == "dotenv-model"
    assert settings.ollama_api_key is not None
    assert settings.ollama_api_key.get_secret_value() == "dotenv-secret"


def test_operating_system_environment_overrides_dotenv(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "ECUSA_OLLAMA_MODEL=dotenv-model\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ECUSA_OLLAMA_MODEL", "environment-model")

    settings = Settings()

    assert settings.ollama_model == "environment-model"


def test_explicitly_disabled_dotenv_is_ignored(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ECUSA_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("ECUSA_OLLAMA_API_KEY", raising=False)
    (tmp_path / ".env").write_text(
        "ECUSA_OLLAMA_MODEL=must-not-load\nECUSA_OLLAMA_API_KEY=must-not-load\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=None)

    assert settings.ollama_model is None
    assert settings.ollama_api_key is None


def test_settings_read_prefixed_environment(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("ECUSA_ENVIRONMENT", "test")
    monkeypatch.setenv("ECUSA_METRICS_ENABLED", "false")
    monkeypatch.setenv("ECUSA_OLLAMA_API_KEY", "cloud-test-key")

    settings = Settings(_env_file=None)

    assert settings.environment == "test"
    assert settings.metrics_enabled is False
    assert settings.ollama_api_key is not None
    assert settings.ollama_api_key.get_secret_value() == "cloud-test-key"


def test_settings_allow_no_database_configuration() -> None:
    settings = Settings(_env_file=None)

    assert settings.sql_server_configured is False
    assert settings.bulk_upload_max_bytes == 5 * 1024 * 1024
    assert settings.ollama_api_key is None
    assert settings.ollama_model is None
    assert settings.conversation_intent_provider == "auto"
    assert settings.groq_api_key is None
    assert settings.groq_model == "openai/gpt-oss-20b"
    assert settings.groq_timeout_seconds == 15.0
    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-2.5-flash-lite"
    assert settings.gemini_timeout_seconds == 15.0
    assert settings.conversation_postal_data_file is None
    assert settings.conversation_retention_days == 30
    assert settings.conversation_history_limit == 12
    assert settings.conversation_replay_limit == 20
    assert settings.conversation_message_max_length == 4_000
    assert settings.conversation_llm_context_max_chars == 12_000
    assert settings.conversation_resolved_zip_limit == 25
    assert settings.scheduler_enabled is False
    assert settings.scheduler_poll_interval_seconds == 30.0
    assert settings.scheduler_max_occurrences_per_poll == 100
    assert settings.job_worker_enabled is False
    assert settings.job_worker_poll_interval_seconds == 5.0
    assert settings.job_worker_concurrency == 2
    assert settings.job_worker_candidate_batch_size == 20
    assert settings.job_worker_candidate_backlog == 50
    assert settings.job_worker_stale_after_seconds == 3600.0
    assert settings.job_worker_retry_max_attempts == 3
    assert settings.job_worker_retry_initial_delay_seconds == 5.0
    assert settings.job_worker_retry_max_delay_seconds == 60.0
    assert settings.job_worker_retry_jitter_ratio == 0.2
    assert settings.celery_dispatch_enabled is False
    assert settings.celery_broker_url is None
    assert settings.celery_queue_name == "ecusa.jobs"
    assert settings.job_reconciliation_interval_seconds == 60.0
    assert settings.target_recheck_delay_seconds == 5.0
    assert settings.candidate_worker_enabled is False
    assert settings.candidate_worker_concurrency == 10
    assert settings.candidate_worker_per_user_concurrency == 10
    assert settings.candidate_worker_per_job_concurrency == 10
    assert settings.candidate_worker_per_zip_concurrency == 5
    assert settings.candidate_worker_poll_interval_seconds == 2.0
    assert settings.candidate_worker_lease_seconds == 120.0
    assert settings.candidate_worker_max_attempts == 5
    assert settings.candidate_worker_retry_base_seconds == 5.0
    assert settings.candidate_worker_retry_max_seconds == 300.0
    assert settings.serper_api_key is None
    assert settings.discovery_provider_mode == "serper_google"
    assert settings.serper_base_url == "https://google.serper.dev"
    assert settings.serper_timeout_seconds == 20.0
    assert settings.serper_max_concurrency == 4
    assert settings.discovery_zip_wave_concurrency == 5
    assert settings.serper_max_page_depth == 100
    assert settings.serper_stale_page_threshold == 3
    assert settings.serper_retry_attempts == 3
    assert settings.serper_retry_backoff_seconds == 0.5
    assert settings.smarty_zip_lookup_enabled is True
    assert settings.smarty_auth_id is None
    assert settings.smarty_auth_token is None
    assert settings.smarty_base_url == "https://us-zipcode.api.smarty.com"
    assert settings.smarty_timeout_seconds == 10.0
    assert settings.zip_location_cache_file == Path(".cache/ecusa_zip_locations.json")
    assert settings.census_zcta_data_file is None
    assert settings.candidate_filter_lock_timeout_ms == 5_000
    assert settings.crawler_engine == "scrapling"
    assert settings.crawler_user_agent == (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/140.0.0.0 Safari/537.36"
    )
    assert settings.crawler_candidate_concurrency == 4
    assert settings.crawler_page_concurrency == 3
    assert settings.crawl_fast_path_page_limit == 4
    assert settings.crawl_fast_path_budget_seconds == 12.0
    assert settings.crawl_max_selected_pages == 12
    assert settings.crawl_max_site_budget_seconds == 25.0
    assert settings.crawler_max_pages_per_site == 25
    assert settings.crawler_homepage_max_pages == 1
    assert settings.crawler_first_tier_pages == 4
    assert settings.crawler_second_tier_pages == 8
    assert settings.crawler_max_response_bytes == 2 * 1024 * 1024
    assert settings.crawler_max_redirects == 5
    assert settings.crawler_retry_attempts == 3
    assert settings.crawler_homepage_timeout_seconds == 8.0
    assert settings.scrapling_browser_timeout_seconds == 12.0
    assert settings.scrapling_browser_concurrency == 2
    assert settings.scrapling_site_timeout_seconds == 25.0
    assert settings.crawler_max_sitemap_files == 5
    assert settings.crawler_max_sitemap_urls == 200
    assert settings.crawler_max_sitemap_depth == 2
    assert settings.dns_cache_ttl_seconds == 300.0
    assert settings.dns_cache_max_entries == 2_000
    assert settings.smtp_catch_all_cache_ttl_seconds == 300.0
    assert settings.smtp_catch_all_cache_max_entries == 2_000
    assert settings.delivery_enabled is False
    assert settings.job_progress_enabled is False
    assert settings.dotnet_base_url is None
    assert settings.dotnet_prospect_endpoint == "/api/prospects"
    assert settings.dotnet_duplicate_lookup_enabled is False
    assert settings.dotnet_duplicate_lookup_endpoint == "/api/internal/prospects/duplicates:lookup"
    assert settings.dotnet_duplicate_lookup_batch_size == 50
    assert settings.dotnet_auth_login_endpoint == "/api/auth/worker-login"
    assert settings.dotnet_auth_identifier is None
    assert settings.dotnet_auth_password is None
    assert settings.dotnet_auth_worker_key is None
    assert settings.dotnet_request_timeout_seconds == 30.0
    assert settings.delivery_concurrency == 5
    assert settings.delivery_batch_size == 10
    assert settings.delivery_poll_interval_seconds == 5.0
    assert settings.delivery_max_attempts == 5
    assert settings.delivery_backoff_base_seconds == 30.0
    assert settings.delivery_backoff_max_seconds == 3600.0
    assert settings.delivery_backoff_jitter_ratio == 0.2
    assert settings.delivery_stale_after_seconds == 300.0


def test_settings_reject_partial_sql_server_configuration() -> None:
    with pytest.raises(ValidationError, match="incomplete SQL Server configuration"):
        Settings(sql_server_host="sql.example.invalid", _env_file=None)


def test_delivery_requires_backend_url_when_enabled() -> None:
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_BASE_URL"):
        Settings(delivery_enabled=True, _env_file=None)


def test_production_worker_requires_authoritative_duplicate_lookup() -> None:
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_DUPLICATE_LOOKUP_ENABLED"):
        Settings(
            environment="production",
            job_worker_enabled=True,
            candidate_worker_enabled=True,
            sql_server_host="sql.example.invalid",
            sql_server_database="ECUSA",
            sql_server_username="scraper",
            sql_server_password="secret",
            serper_api_key="serper-secret",
            smtp_verification_enabled=True,
            smtp_probe_from_email="probe@example.com",
            smtp_helo_hostname="scraper.example.com",
            _env_file=None,
        )


def test_duplicate_lookup_requires_backend_credentials_when_enabled() -> None:
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_BASE_URL"):
        Settings(dotnet_duplicate_lookup_enabled=True, _env_file=None)


def test_example_configuration_enables_authoritative_duplicate_lookup() -> None:
    example = Path(".env.example").read_text(encoding="utf-8")
    assert "ECUSA_DOTNET_DUPLICATE_LOOKUP_ENABLED=true" in example.splitlines()


def test_delivery_requires_backend_credentials_when_enabled() -> None:
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_AUTH_IDENTIFIER"):
        Settings(
            delivery_enabled=True,
            dotnet_base_url="http://localhost:5080",
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_AUTH_PASSWORD"):
        Settings(
            delivery_enabled=True,
            dotnet_base_url="http://localhost:5080",
            dotnet_auth_identifier="service-user",
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_AUTH_WORKER_KEY"):
        Settings(
            delivery_enabled=True,
            dotnet_base_url="http://localhost:5080",
            dotnet_auth_identifier="service-user",
            dotnet_auth_password="service-password",
            _env_file=None,
        )


def test_job_progress_reuses_required_backend_credentials() -> None:
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_BASE_URL"):
        Settings(job_progress_enabled=True, _env_file=None)
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_AUTH_IDENTIFIER"):
        Settings(
            job_progress_enabled=True,
            dotnet_base_url="http://localhost:5080",
            _env_file=None,
        )


def test_worker_integration_rejects_the_interactive_login_endpoint() -> None:
    with pytest.raises(ValidationError, match="must use /api/auth/worker-login"):
        Settings(
            delivery_enabled=True,
            dotnet_base_url="http://localhost:5080",
            dotnet_auth_login_endpoint="/api/auth/login",
            dotnet_auth_identifier="service-user",
            dotnet_auth_password="service-password",
            dotnet_auth_worker_key="worker-key-value",
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="ECUSA_DOTNET_AUTH_PASSWORD"):
        Settings(
            job_progress_enabled=True,
            dotnet_base_url="http://localhost:5080",
            dotnet_auth_identifier="service-user",
            _env_file=None,
        )


def test_delivery_rejects_backoff_max_below_base() -> None:
    with pytest.raises(ValidationError, match="must be at least"):
        Settings(
            delivery_backoff_base_seconds=60,
            delivery_backoff_max_seconds=30,
            _env_file=None,
        )


def test_job_worker_rejects_retry_max_below_initial_delay() -> None:
    with pytest.raises(ValidationError, match="must be at least"):
        Settings(
            job_worker_retry_initial_delay_seconds=60,
            job_worker_retry_max_delay_seconds=30,
            _env_file=None,
        )


def test_candidate_worker_rejects_retry_max_below_base() -> None:
    with pytest.raises(ValidationError, match="must be at least"):
        Settings(
            candidate_worker_retry_base_seconds=60,
            candidate_worker_retry_max_seconds=30,
            _env_file=None,
        )


def test_candidate_worker_per_job_limit_cannot_exceed_global_limit() -> None:
    with pytest.raises(ValidationError, match="must not exceed"):
        Settings(
            candidate_worker_concurrency=2,
            candidate_worker_per_job_concurrency=3,
            _env_file=None,
        )


def test_candidate_worker_per_user_limit_cannot_exceed_global_limit() -> None:
    with pytest.raises(ValidationError, match="must not exceed"):
        Settings(
            candidate_worker_concurrency=2,
            candidate_worker_per_user_concurrency=3,
            _env_file=None,
        )


def test_candidate_worker_per_zip_limit_cannot_exceed_job_limit() -> None:
    with pytest.raises(ValidationError, match="must not exceed"):
        Settings(
            candidate_worker_per_job_concurrency=1,
            candidate_worker_per_zip_concurrency=2,
            _env_file=None,
        )


def test_crawler_tiers_must_be_ordered_and_within_site_limit() -> None:
    with pytest.raises(ValueError, match="FIRST_TIER_PAGES"):
        Settings(
            crawler_first_tier_pages=9,
            crawler_second_tier_pages=8,
            _env_file=None,
        )
    with pytest.raises(ValueError, match="SECOND_TIER_PAGES"):
        Settings(
            crawler_max_pages_per_site=4,
            crawler_first_tier_pages=2,
            crawler_second_tier_pages=5,
            _env_file=None,
        )


def test_production_job_worker_requires_candidate_worker() -> None:
    with pytest.raises(ValidationError, match="ECUSA_CANDIDATE_WORKER_ENABLED"):
        Settings(
            environment="production",
            job_worker_enabled=True,
            sql_server_host="sql.example.invalid",
            sql_server_database="ECUSA",
            sql_server_username="scraper",
            sql_server_password="secret",
            serper_api_key="serper-secret",
            _env_file=None,
        )


def test_crawler_selected_page_limit_cannot_exceed_legacy_maximum() -> None:
    with pytest.raises(ValidationError):
        Settings(crawler_max_pages_per_site=26, _env_file=None)


def test_crawler_page_concurrency_remains_bounded() -> None:
    with pytest.raises(ValidationError):
        Settings(crawler_page_concurrency=4, _env_file=None)


@pytest.mark.parametrize(
    ("provider", "expected_key"),
    [("groq", "ECUSA_GROQ_API_KEY"), ("gemini", "ECUSA_GEMINI_API_KEY")],
)
def test_selected_cloud_intent_provider_requires_its_api_key(
    provider: str,
    expected_key: str,
) -> None:
    with pytest.raises(ValidationError, match=expected_key):
        Settings(conversation_intent_provider=provider, _env_file=None)


def test_selected_gemini_fallback_requires_gemini_key() -> None:
    with pytest.raises(ValidationError, match="ECUSA_GEMINI_API_KEY"):
        Settings(
            conversation_intent_provider="groq",
            conversation_fallback_provider="gemini",
            groq_api_key="groq-key",
            _env_file=None,
        )


def test_selected_groq_provider_allows_ollama_fallback() -> None:
    settings = Settings(
        conversation_intent_provider="groq",
        conversation_fallback_provider="ollama",
        groq_api_key="groq-key",
        ollama_model="qwen3",
        _env_file=None,
    )

    assert settings.conversation_fallback_provider == "ollama"


def test_adaptive_crawl_limits_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="FAST_PATH_PAGE_LIMIT"):
        Settings(
            crawl_fast_path_page_limit=5,
            crawl_max_selected_pages=4,
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="FAST_PATH_BUDGET_SECONDS"):
        Settings(
            crawl_fast_path_budget_seconds=15,
            crawl_max_site_budget_seconds=10,
            _env_file=None,
        )


def test_job_worker_requires_database_and_serper_configuration() -> None:
    with pytest.raises(ValidationError, match="SQL_SERVER"):
        Settings(job_worker_enabled=True, serper_api_key="test-key", _env_file=None)

    with pytest.raises(ValidationError, match="SERPER_API_KEY"):
        Settings(
            job_worker_enabled=True,
            sql_server_host="sql.example.invalid",
            sql_server_database="ECUSA",
            sql_server_username="restricted",
            sql_server_password="test-password",
            _env_file=None,
        )


def test_bootstrap_defers_provider_keys_until_database_configuration_is_loaded() -> None:
    settings = _BootstrapSettings(
        environment="production",
        job_worker_enabled=True,
        candidate_worker_enabled=True,
        sql_server_host="sql.example.invalid",
        sql_server_database="ECUSA",
        sql_server_username="restricted",
        sql_server_password="test-password",
        dotnet_duplicate_lookup_enabled=True,
        dotnet_base_url="https://backend.example",
        dotnet_auth_identifier="service-user",
        dotnet_auth_password="service-password",
        dotnet_auth_worker_key="worker-key-value",
        _env_file=None,
    )

    assert settings.serper_api_key is None


def test_google_only_worker_requires_google_but_not_serper_key() -> None:
    database = {
        "sql_server_host": "sql.example.invalid",
        "sql_server_database": "ECUSA",
        "sql_server_username": "restricted",
        "sql_server_password": "test-password",
    }
    with pytest.raises(ValidationError, match="GOOGLE_PLACES_API_KEY"):
        Settings(
            job_worker_enabled=True,
            discovery_provider_mode="google_only",
            _env_file=None,
            **database,
        )

    settings = Settings(
        job_worker_enabled=True,
        discovery_provider_mode="google_only",
        google_places_api_key="google-key",
        _env_file=None,
        **database,
    )

    assert settings.serper_api_key is None
    assert settings.discovery_provider_mode == "google_only"


def test_celery_dispatch_requires_rabbitmq_and_pipeline_configuration() -> None:
    with pytest.raises(ValidationError, match="CELERY_BROKER_URL"):
        Settings(celery_dispatch_enabled=True, _env_file=None)
    with pytest.raises(ValidationError, match="SQL Server"):
        Settings(
            celery_dispatch_enabled=True,
            celery_broker_url="amqp://guest:guest@localhost:5672//",
            _env_file=None,
        )
    with pytest.raises(ValidationError, match="SERPER_API_KEY"):
        Settings(
            celery_dispatch_enabled=True,
            celery_broker_url="amqp://guest:guest@localhost:5672//",
            sql_server_host="sql.example.invalid",
            sql_server_database="ECUSA",
            sql_server_username="restricted",
            sql_server_password="test-password",
            _env_file=None,
        )


def test_reconciliation_interval_cannot_restore_five_second_polling() -> None:
    with pytest.raises(ValidationError):
        Settings(job_reconciliation_interval_seconds=5, _env_file=None)


def test_celery_broker_rejects_non_rabbitmq_transport() -> None:
    with pytest.raises(ValidationError, match="RabbitMQ AMQP"):
        Settings(celery_broker_url="redis://localhost:6379/0", _env_file=None)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"smtp_verification_enabled": True}, "ECUSA_SMTP_PROBE_FROM_EMAIL"),
        (
            {
                "smtp_verification_enabled": True,
                "smtp_probe_from_email": "probe@example.com",
            },
            "ECUSA_SMTP_HELO_HOSTNAME",
        ),
        (
            {
                "smtp_verification_enabled": True,
                "smtp_probe_from_email": "probe@example.com",
                "smtp_helo_hostname": "scraper.example.com",
                "smtp_catch_all_enabled": False,
            },
            "ECUSA_SMTP_CATCH_ALL_ENABLED",
        ),
    ],
)
def test_production_job_worker_requires_strict_smtp_configuration(
    overrides: dict[str, object], message: str
) -> None:
    values: dict[str, object] = {
        "environment": "production",
        "job_worker_enabled": True,
        "candidate_worker_enabled": True,
        "serper_api_key": "test-key",
        "sql_server_host": "sql.example.invalid",
        "sql_server_database": "ECUSA",
        "sql_server_username": "restricted",
        "sql_server_password": "test-password",
        "dotnet_duplicate_lookup_enabled": True,
        "dotnet_base_url": "https://backend.example",
        "dotnet_auth_identifier": "service-user",
        "dotnet_auth_password": "service-password",
        "dotnet_auth_worker_key": "worker-key-value",
        "_env_file": None,
    }
    values.update(overrides)
    with pytest.raises(ValidationError, match=message):
        Settings(**values)


def test_production_job_worker_allows_smtp_to_be_disabled() -> None:
    settings = Settings(
        environment="production",
        job_worker_enabled=True,
        candidate_worker_enabled=True,
        serper_api_key="test-key",
        sql_server_host="sql.example.invalid",
        sql_server_database="ECUSA",
        sql_server_username="restricted",
        sql_server_password="test-password",
        dotnet_duplicate_lookup_enabled=True,
        dotnet_base_url="https://backend.example",
        dotnet_auth_identifier="service-user",
        dotnet_auth_password="service-password",
        dotnet_auth_worker_key="worker-key-value",
        smtp_verification_enabled=False,
        _env_file=None,
    )

    assert settings.smtp_verification_enabled is False


def test_production_job_worker_accepts_complete_strict_smtp_configuration() -> None:
    settings = Settings(
        environment="production",
        job_worker_enabled=True,
        candidate_worker_enabled=True,
        serper_api_key="test-key",
        sql_server_host="sql.example.invalid",
        sql_server_database="ECUSA",
        sql_server_username="restricted",
        sql_server_password="test-password",
        dotnet_duplicate_lookup_enabled=True,
        dotnet_base_url="https://backend.example",
        dotnet_auth_identifier="service-user",
        dotnet_auth_password="service-password",
        dotnet_auth_worker_key="worker-key-value",
        smtp_verification_enabled=True,
        smtp_probe_from_email="probe@example.com",
        smtp_helo_hostname="scraper.example.com",
        smtp_catch_all_enabled=True,
        _env_file=None,
    )

    assert settings.smtp_verification_enabled is True


def test_empty_dotenv_values_keep_safe_defaults(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "ECUSA_JOB_WORKER_ENABLED=\nECUSA_JOB_WORKER_CONCURRENCY=\n",
        encoding="utf-8",
    )

    settings = Settings()

    assert settings.job_worker_enabled is False
    assert settings.job_worker_concurrency == 2


def test_address_validation_requires_a_google_key_when_enabled() -> None:
    with pytest.raises(ValidationError, match="GOOGLE_ADDRESS_VALIDATION_API_KEY"):
        Settings(google_address_validation_enabled=True, _env_file=None)


def test_address_validation_can_reuse_google_places_key() -> None:
    settings = Settings(
        google_address_validation_enabled=True,
        google_places_api_key="shared-key",
        _env_file=None,
    )

    assert settings.google_address_validation_enabled is True
