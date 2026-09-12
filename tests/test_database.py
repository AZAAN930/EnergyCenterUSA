"""Tests for SQL Server configuration that do not open a database connection."""

import pytest

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.db.base import SCRAPER_SCHEMA, Base
from ecusa_lead_engine.db.session import build_sql_server_url, create_engine


@pytest.fixture
def sql_server_settings() -> Settings:
    return Settings(
        sql_server_host="sql.example.invalid",
        sql_server_database="ecusa_test",
        sql_server_username="scraper_test",
        sql_server_password="unit-test-placeholder",
        _env_file=None,
    )


def test_sql_server_url_uses_async_driver_and_secure_defaults(
    sql_server_settings: Settings,
) -> None:
    url = build_sql_server_url(sql_server_settings)

    assert url.drivername == "mssql+aioodbc"
    assert url.host == "sql.example.invalid"
    assert url.database == "ecusa_test"
    assert url.query["driver"] == "ODBC Driver 18 for SQL Server"
    assert url.query["Encrypt"] == "yes"
    assert url.query["TrustServerCertificate"] == "no"


def test_sql_server_url_does_not_reveal_password(sql_server_settings: Settings) -> None:
    url = build_sql_server_url(sql_server_settings)

    assert "unit-test-placeholder" not in str(url)


def test_sqlalchemy_metadata_defaults_to_scraper_schema() -> None:
    assert Base.metadata.schema == SCRAPER_SCHEMA == "lead_scraper"


def test_sql_server_engine_enables_fast_executemany(
    sql_server_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_create(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(
        "ecusa_lead_engine.db.session.create_async_engine",
        fake_create,
    )

    create_engine(sql_server_settings)

    assert captured["fast_executemany"] is True
