"""Strong, non-sending email verification components."""

from ecusa_lead_engine.verification.syntax import normalize_email_address
from ecusa_lead_engine.verification.verifier import (
    EmailVerificationPolicy,
    build_email_verification_policy,
)

__all__ = [
    "EmailVerificationPolicy",
    "build_email_verification_policy",
    "normalize_email_address",
]
