"""
db.py — PostgreSQL connection helper.
Reads DATABASE_URL from .env and provides a get_connection() function
that returns a psycopg2 connection.
"""
import os
from pathlib import Path
# pyrefly: ignore [untyped-import]
import psycopg2
# pyrefly: ignore [untyped-import]
import psycopg2.extras
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.local", override=True)

DATABASE_URL = os.getenv("DATABASE_URL", "")


def get_connection():
    """Return a new psycopg2 connection to the configured database."""
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not set. "
            "Add it to backend/.env as: DATABASE_URL=postgresql://user:pass@host:port/dbname"
        )
    return psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
