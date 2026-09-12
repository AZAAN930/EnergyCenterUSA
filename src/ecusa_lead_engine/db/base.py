"""Declarative base restricted to Python-owned SQL Server objects."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

SCRAPER_SCHEMA = "lead_scraper"

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for operational tables in the Python-owned scraper schema."""

    metadata = MetaData(schema=SCRAPER_SCHEMA, naming_convention=NAMING_CONVENTION)
