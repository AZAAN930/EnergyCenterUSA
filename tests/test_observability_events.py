"""Contract tests for concise, secret-safe scraper lifecycle events."""

import ast
from pathlib import Path

SOURCE_ROOT = Path("src/ecusa_lead_engine")
EXPECTED_EVENTS = {
    "JOB_PASS_STARTED",
    "JOB_PASS_COMPLETED",
    "TARGET_SNAPSHOT_TIMING",
    "DISCOVERY_STARTED",
    "DISCOVERY_COMPLETED",
    "SERPER_TIMING",
    "DISCOVERY_DB_LOOKUP_TIMING",
    "DISCOVERY_DB_INSERT_TIMING",
    "DISCOVERY_DB_COMMIT_TIMING",
    "FILTER_TIMING",
    "DUPLICATE_LOOKUP_TIMING",
    "CANDIDATE_CRAWL_STARTED",
    "CANDIDATE_CRAWL_COMPLETED",
    "PAGE_FETCH_STARTED",
    "PAGE_FETCH_COMPLETED",
    "EMAIL_FOUND_ON_PAGE",
    "DOTNET_DUPLICATE_TIMING",
    "RESERVATION_TIMING",
    "DELIVERY_TIMING",
    "NOOP_STAGE_TIMING",
    "PROGRESS_EMISSION_TIMING",
    "ZIP_STARTED",
    "SERPER_PAGE",
    "BUSINESS_STARTED",
    "BUSINESS_REJECTED",
    "CANDIDATE_PIPELINE_OUTCOME",
    "HOMEPAGE_FETCH",
    "HOMEPAGE_EMAILS_FOUND",
    "SITEMAPS_FOUND",
    "SELECTED_PAGES_COUNT",
    "EMAIL_FOUND",
    "EMAIL_REJECTED",
    "DUPLICATE_REJECTED",
    "DNS_PASSED",
    "DNS_FAILED",
    "BROWSER_FALLBACK",
    "BROWSER_FALLBACK_STARTED",
    "BROWSER_FALLBACK_COMPLETED",
    "BROWSER_FALLBACK_FAILED",
    "EMAIL_EXTRACTION_RESULT",
    "EMAIL_VERIFICATION_STARTED",
    "EMAIL_VERIFICATION_COMPLETED",
    "EMAIL_VERIFICATION_SKIPPED",
    "PROSPECT_POST_SUCCESS",
    "PROSPECT_POST_FAILED",
    "ZIP_COMPLETED",
    "TARGET_CONTROLLER_SNAPSHOT",
    "TARGET_CONTROLLER_DECISION",
    "TARGET_CONTROLLER_RECHECK_SCHEDULED",
    "TARGET_CONTROLLER_TERMINAL",
    "DISCOVERY_CONTINUED_FOR_TARGET",
}
FORBIDDEN_LOG_FIELDS = {"api_key", "token", "password", "full_html", "html"}


def _logger_calls() -> list[ast.Call]:
    calls: list[ast.Call] = []
    for path in SOURCE_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (
                (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"debug", "info", "warning", "error", "exception"}
                )
                or (isinstance(node.func, ast.Name) and node.func.id in {"_safe_log", "_log_stage"})
            ):
                calls.append(node)
    return calls


def test_required_scraper_lifecycle_events_are_structured_logs() -> None:
    events: set[str] = set()
    for call in _logger_calls():
        if not call.args:
            continue
        index = 0
        if isinstance(call.func, ast.Name) and call.func.id == "_safe_log":
            index = 1
        if len(call.args) > index and isinstance(call.args[index], ast.Constant):
            events.add(call.args[index].value)

    assert events >= EXPECTED_EVENTS


def test_structured_logs_do_not_include_secret_or_html_fields() -> None:
    fields = {keyword.arg for call in _logger_calls() for keyword in call.keywords}

    assert FORBIDDEN_LOG_FIELDS.isdisjoint(fields)
