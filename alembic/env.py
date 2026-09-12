"""Alembic environment restricted to the Python-owned SQL Server schema."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, pool, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine

from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.db.base import SCRAPER_SCHEMA, Base
from ecusa_lead_engine.db.models import Candidate, Conversation, Job, Schedule
from ecusa_lead_engine.db.session import build_sql_server_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata
EXPECTED_TABLES = {
    Job.__table__.fullname,
    Candidate.__table__.fullname,
    Schedule.__table__.fullname,
    Conversation.__table__.fullname,
}
SCHEMA_BOOTSTRAP_SQL = (
    "IF SCHEMA_ID(N'lead_scraper') IS NULL EXEC(N'CREATE SCHEMA lead_scraper AUTHORIZATION dbo')"
)
if set(target_metadata.tables) != EXPECTED_TABLES:
    raise RuntimeError(
        "Alembic metadata must contain only lead_scraper jobs, candidates, schedules, and "
        "conversations"
    )


def offline_database_url() -> URL:
    """Select the SQL Server dialect without supplying connection credentials."""
    return URL.create("mssql+aioodbc")


def online_database_url() -> URL:
    """Build the configured SQL Server URL without exposing its password."""
    return build_sql_server_url(get_settings())


def include_name(
    name: str | None,
    type_: str,
    parent_names: dict[str, str | None],
) -> bool:
    """Exclude every schema and table not owned by the Python scraper."""
    if type_ == "schema":
        return name == SCRAPER_SCHEMA
    if type_ == "table":
        return parent_names.get("schema_name") == SCRAPER_SCHEMA
    return True


def configure_context(**kwargs: object) -> None:
    """Apply the ownership boundary shared by online and offline migrations."""
    context.configure(
        target_metadata=target_metadata,
        include_schemas=True,
        include_name=include_name,
        version_table_schema=SCRAPER_SCHEMA,
        compare_type=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    """Run migrations without creating a database connection."""
    configure_context(
        url=offline_database_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    context.execute(text(SCHEMA_BOOTSTRAP_SQL))
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    configure_context(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(online_database_url(), poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.execute(text(SCHEMA_BOOTSTRAP_SQL))
        await connection.commit()
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations through SQLAlchemy's async aioodbc SQL Server dialect."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
