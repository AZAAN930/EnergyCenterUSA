"""Async SQLAlchemy engine and session factory construction."""

from collections.abc import AsyncIterator

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ecusa_lead_engine.core.config import Settings


def build_sql_server_url(settings: Settings) -> URL:
    """Build an aioodbc URL for the configured SQL Server without opening a connection."""
    if not settings.sql_server_configured:
        raise RuntimeError("complete ECUSA_SQL_SERVER_* settings are required for database access")

    password = settings.sql_server_password
    if password is None:
        raise RuntimeError("ECUSA_SQL_SERVER_PASSWORD is required for database access")
    return URL.create(
        drivername="mssql+aioodbc",
        username=settings.sql_server_username,
        password=password.get_secret_value(),
        host=settings.sql_server_host,
        port=settings.sql_server_port,
        database=settings.sql_server_database,
        query={
            "driver": settings.sql_server_driver,
            "Encrypt": "yes" if settings.sql_server_encrypt else "no",
            "TrustServerCertificate": (
                "yes" if settings.sql_server_trust_server_certificate else "no"
            ),
        },
    )


def create_engine(settings: Settings) -> AsyncEngine:
    """Create a bounded async SQL Server engine without opening a connection."""
    return create_async_engine(
        build_sql_server_url(settings),
        fast_executemany=True,
        pool_pre_ping=True,
        pool_size=settings.sql_server_pool_size,
        max_overflow=settings.sql_server_max_overflow,
        pool_timeout=settings.sql_server_pool_timeout_seconds,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the application async-session factory."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def session_scope(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Yield a transaction-scoped session and close it reliably."""
    async with session_factory.begin() as session:
        yield session
