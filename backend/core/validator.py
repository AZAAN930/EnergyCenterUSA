from core.email_extractor import _is_junk_email
from core.email_verifier import verify_email_free

_REQUIRED = ["business_name", "website", "email"]

_IP_BLOCK_SIGNALS = (
    "spamhaus",
    "blocked",
    "blocklisted",
    "blacklisted",
    "client host",
    "service unavailable",
    "temporarily rejected",
    "access denied",
    "policy rejection",
    "connection refused",
    "ip reputation",
)

def _verification_allows_keep(ok, reason: str) -> bool:
    if ok is True:
        return True

    if isinstance(ok, str) and ok.strip().lower() == "unknown":
        return True

    normalized_reason = (reason or "").strip().lower()
    if "unknown" in normalized_reason and any(signal in normalized_reason for signal in _IP_BLOCK_SIGNALS):
        return True

    return False

def validate_lead(lead: dict) -> tuple[bool, str]:
    missing = [f for f in _REQUIRED if not (lead.get(f) or "").strip()]
    if missing:
        return False, f"Missing: {', '.join(missing)}"

    email = lead.get("email", "").strip()
    if _is_junk_email(email):
        return False, f"Junk email: {email}"

    ok, reason = verify_email_free(email)
    if not _verification_allows_keep(ok, reason):
        return False, f"Email failed verification ({reason}): {email}"

    return True, ""