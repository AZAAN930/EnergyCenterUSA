"""Create the configured PostgreSQL database (if needed) and apply its schema."""

from pathlib import Path
import os

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.local", override=True)


def main() -> None:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is missing from backend/.env")

    config = parse_dsn(database_url)
    database_name = config.get("dbname")
    if not database_name:
        raise RuntimeError("DATABASE_URL must include a database name")

    admin_config = dict(config)
    admin_config["dbname"] = os.getenv("POSTGRES_ADMIN_DB", "postgres")

    admin_connection = psycopg2.connect(**admin_config)
    try:
        admin_connection.autocommit = True
        with admin_connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (database_name,)
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    sql.SQL("CREATE DATABASE {}").format(
                        sql.Identifier(database_name)
                    )
                )
                print(f"Created database: {database_name}")
            else:
                print(f"Database already exists: {database_name}")
    finally:
        admin_connection.close()

    schema_sql = (BASE_DIR / "migrations" / "init.sql").read_text(
        encoding="utf-8"
    )
    with psycopg2.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(schema_sql)

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name
                """
            )
            tables = [row[0] for row in cursor.fetchall()]

    print("Schema applied successfully.")
    print(f"Public tables: {', '.join(tables)}")


if __name__ == "__main__":
    main()
