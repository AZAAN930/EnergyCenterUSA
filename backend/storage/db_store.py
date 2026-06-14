"""
db_store.py — PostgreSQL-backed replacement for csv_store.py.

Provides the same public interface that the rest of the app uses
(load_valid_leads, append_leads, log_run, etc.) but persists data
in the EnergyCenterUSA PostgreSQL database instead of CSV files.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

import pandas as pd

from storage.db import get_connection


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _safe_int(val) -> Optional[int]:
    try:
        return int(float(str(val))) if val not in (None, "", "None") else None
    except (ValueError, TypeError):
        return None


def _safe_float(val) -> Optional[float]:
    try:
        return float(str(val)) if val not in (None, "", "None") else None
    except (ValueError, TypeError):
        return None


def _safe_str(val) -> str:
    return str(val).strip() if val is not None else ""


def _rows_to_df(rows) -> pd.DataFrame:
    """Convert a list of RealDictRow objects to a pandas DataFrame."""
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([dict(r) for r in rows])


# ─────────────────────────────────────────────────────────────────────────────
# scrape_runs — insert / query
# ─────────────────────────────────────────────────────────────────────────────

def insert_scrape_run(
    business_type: str,
    zip_code: str,
    requested_leads: int,
    valid_count: int,
    rejected_count: int,
    existing_count: int,
    pages_scraped: int,
) -> str:
    """
    Insert one row into scrape_runs and return the generated run_id.
    """
    run_id = str(uuid.uuid4())[:8].upper()
    sql = """
        INSERT INTO scrape_runs
            (run_id, business_type, zip_code, requested_leads,
             valid_leads_found, rejected_count, already_existing_count,
             pages_scraped, run_datetime)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (
                run_id, business_type, zip_code, requested_leads,
                valid_count, rejected_count, existing_count,
                pages_scraped, datetime.now(),
            ))
        conn.commit()
    return run_id


def load_run_logs() -> pd.DataFrame:
    """Return all scrape_runs rows as a DataFrame, newest first."""
    sql = "SELECT * FROM scrape_runs ORDER BY run_datetime DESC"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    return _rows_to_df(rows)


# ─────────────────────────────────────────────────────────────────────────────
# leads — insert / query / dedup
# ─────────────────────────────────────────────────────────────────────────────

def _insert_lead_row(cur, lead: dict, run_id: Optional[str] = None):
    sql = """
        INSERT INTO leads
            (business_name, phone, email, website, address,
             rating, reviews, business_type, zip_code, source_url,
             email_source, email_confidence, status, run_id, scraped_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """
    scraped_at_raw = lead.get("scraped_at")
    try:
        scraped_at = datetime.strptime(scraped_at_raw, "%Y-%m-%d %H:%M:%S") if scraped_at_raw else datetime.now()
    except (ValueError, TypeError):
        scraped_at = datetime.now()

    cur.execute(sql, (
        _safe_str(lead.get("business_name")),
        _safe_str(lead.get("phone")),
        _safe_str(lead.get("email")),
        _safe_str(lead.get("website")),
        _safe_str(lead.get("address")),
        _safe_float(lead.get("rating")),
        _safe_int(lead.get("reviews")),
        _safe_str(lead.get("business_type")),
        _safe_str(lead.get("zip_code")),
        _safe_str(lead.get("source_url")),
        _safe_str(lead.get("email_source")),
        _safe_int(lead.get("email_confidence")) or 0,
        lead.get("status", "new"),
        run_id,
        scraped_at,
    ))


def append_leads(leads: List[dict], run_id: Optional[str] = None) -> None:
    """Bulk-insert a list of valid lead dicts into the leads table."""
    if not leads:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            for lead in leads:
                _insert_lead_row(cur, lead, run_id)
        conn.commit()


def load_valid_leads() -> pd.DataFrame:
    """Return all leads as a DataFrame, newest scraped first."""
    sql = "SELECT * FROM leads ORDER BY scraped_at DESC"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    return _rows_to_df(rows)


def load_all_time_unique_leads() -> pd.DataFrame:
    """
    Return unique leads (deduplicated by business_name normalised),
    sorted newest first — same semantics as the old csv_store version.
    """
    sql = """
        SELECT DISTINCT ON (lower(regexp_replace(business_name, '[^a-z0-9]', '', 'gi')))
               *
        FROM leads
        ORDER BY lower(regexp_replace(business_name, '[^a-z0-9]', '', 'gi')),
                 scraped_at DESC
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    df = _rows_to_df(rows)
    if not df.empty and "scraped_at" in df.columns:
        df = df.sort_values("scraped_at", ascending=False).reset_index(drop=True)
    return df


def get_existing_leads_for_dedup() -> pd.DataFrame:
    """
    Return only the columns needed for duplicate detection
    (business_name, phone, email) — lightweight query.
    """
    sql = "SELECT business_name, phone, email FROM leads"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    return _rows_to_df(rows)


def update_lead_status(lead_id: int, new_status: str) -> bool:
    """Update the CRM status for a single lead. Returns True on success."""
    valid_statuses = {"new", "contacted", "qualified", "closed"}
    if new_status not in valid_statuses:
        return False
    sql = "UPDATE leads SET status = %s WHERE id = %s"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (new_status, lead_id))
        conn.commit()
    return True


# ─────────────────────────────────────────────────────────────────────────────
# rejected_leads — insert / query
# ─────────────────────────────────────────────────────────────────────────────

def append_rejected_leads(leads: List[dict], run_id: Optional[str] = None) -> None:
    """Bulk-insert a list of rejected lead dicts into the rejected_leads table."""
    if not leads:
        return
    sql = """
        INSERT INTO rejected_leads
            (business_name, phone, email, website, address,
             rating, reviews, business_type, zip_code, source_url,
             email_source, email_confidence, rejection_reason, run_id, scraped_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            for lead in leads:
                scraped_at_raw = lead.get("scraped_at")
                try:
                    scraped_at = datetime.strptime(scraped_at_raw, "%Y-%m-%d %H:%M:%S") if scraped_at_raw else datetime.now()
                except (ValueError, TypeError):
                    scraped_at = datetime.now()

                cur.execute(sql, (
                    _safe_str(lead.get("business_name")),
                    _safe_str(lead.get("phone")),
                    _safe_str(lead.get("email")),
                    _safe_str(lead.get("website")),
                    _safe_str(lead.get("address")),
                    _safe_float(lead.get("rating")),
                    _safe_int(lead.get("reviews")),
                    _safe_str(lead.get("business_type")),
                    _safe_str(lead.get("zip_code")),
                    _safe_str(lead.get("source_url")),
                    _safe_str(lead.get("email_source")),
                    _safe_int(lead.get("email_confidence")) or 0,
                    _safe_str(lead.get("rejection_reason")),
                    run_id,
                    scraped_at,
                ))
        conn.commit()


def load_rejected_leads() -> pd.DataFrame:
    """Return all rejected_leads rows as a DataFrame."""
    sql = "SELECT * FROM rejected_leads ORDER BY created_at DESC"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    return _rows_to_df(rows)


# ─────────────────────────────────────────────────────────────────────────────
# Maintenance
# ─────────────────────────────────────────────────────────────────────────────

def clear_all_data() -> None:
    """Truncate all three tables (cascades correctly via FK)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE leads, rejected_leads, scrape_runs RESTART IDENTITY CASCADE")
        conn.commit()
