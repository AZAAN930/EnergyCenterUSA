"""
db.py — PostgreSQL connection helper.
Reads DATABASE_URL from .env and provides a get_connection() function
that returns a psycopg2 connection.
"""
import os
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "")


def get_connection():
    """Return a new psycopg2 connection to the configured database."""
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not set. "
            "Add it to backend/.env as: DATABASE_URL=postgresql://user:pass@host:port/dbname"
        )
    return psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
