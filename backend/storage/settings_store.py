from typing import Optional
from storage.db import get_connection

def get_setting(key: str) -> Optional[str]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT setting_value FROM app_settings WHERE setting_key = %s", (key,))
            row = cur.fetchone()
            if row:
                return row["setting_value"]
            return None
    finally:
        conn.close()

def set_setting(key: str, value: str) -> None:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (setting_key) DO UPDATE
                SET setting_value = EXCLUDED.setting_value, updated_at = NOW()
                """,
                (key, value)
            )
            conn.commit()
    finally:
        conn.close()
