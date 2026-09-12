"""Email syntax, canonicalization, and deterministic disposable-domain policy."""

from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email

DISPOSABLE_DOMAINS = frozenset(
    {
        "10minutemail.com",
        "guerrillamail.com",
        "mailinator.com",
        "tempmail.com",
        "yopmail.com",
    }
)


@dataclass(frozen=True, slots=True)
class SyntaxResult:
    valid: bool
    normalized_email: str | None
    domain: str | None
    disposable: bool = False


class EmailSyntaxVerifier:
    """Apply the shared case-insensitive ECUSA email identity contract."""

    def validate(self, email: str) -> SyntaxResult:
        try:
            normalized = normalize_email_address(email)
        except EmailNotValidError:
            return SyntaxResult(False, None, None)
        _, domain = normalized.rsplit("@", 1)
        return SyntaxResult(True, normalized, domain, domain in DISPOSABLE_DOMAINS)


def normalize_email_address(email: str) -> str:
    """Return one canonical identity for extraction, verification, and duplicate checks.

    ECUSA compares mailbox identities case-insensitively. Provider-specific transformations such
    as removing dots or plus tags are deliberately not applied.
    """
    result = validate_email(email.strip(), check_deliverability=False)
    local_part, _ = result.normalized.rsplit("@", 1)
    return f"{local_part.casefold()}@{result.ascii_domain.casefold()}"
