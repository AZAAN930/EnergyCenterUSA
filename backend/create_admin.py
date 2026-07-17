"""Create or update an administrator account in the configured database."""

import argparse

from storage.auth import hash_password, verify_password
from storage.db import get_connection


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("password")
    args = parser.parse_args()

    password_hash = hash_password(args.password)
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (%s, %s, 'admin')
                ON CONFLICT (username) DO UPDATE
                SET password_hash = EXCLUDED.password_hash,
                    role = 'admin'
                RETURNING id, username, password_hash, role
                """,
                (args.username, password_hash),
            )
            user = cursor.fetchone()

    if not user or not verify_password(args.password, user["password_hash"]):
        raise RuntimeError("Administrator verification failed")

    print(
        f"Administrator ready: id={user['id']}, "
        f"username={user['username']}, role={user['role']}"
    )


if __name__ == "__main__":
    main()
