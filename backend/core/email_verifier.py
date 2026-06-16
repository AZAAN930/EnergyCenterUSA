import re
import dns.resolver
from functools import lru_cache

_SYNTAX_RE = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")

# Common disposable/temp email domains — extend freely
_DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com",
    "tempmail.com", "throwaway.email", "yopmail.com",
    "trashmail.com", "getnada.com", "temp-mail.org",
    "fakeinbox.com", "sharklasers.com", "maildrop.cc",
}

@lru_cache(maxsize=2048)
def _domain_has_mx(domain: str) -> bool:
    """Return True if domain has valid MX records (can receive mail). Cached."""
    try:
        records = dns.resolver.resolve(domain, "MX", lifetime=5)
        return len(records) > 0
    except Exception:
        # Fallback: some domains accept mail on A record
        try:
            dns.resolver.resolve(domain, "A", lifetime=5)
            return True
        except Exception:
            return False

def verify_email_free(email: str) -> tuple[bool | str, str]:
    import smtplib
    import socket

    import dns.resolver

    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return False, "invalid email format"

    local_part, domain = email.rsplit("@", 1)
    if not local_part or not domain or "." not in domain:
        return False, "invalid email format"

    disposable_domains = {
        "mailinator.com",
        "yopmail.com",
        "tempmail.com",
        "10minutemail.com",
        "guerrillamail.com",
        "throwawaymail.com",
        "trashmail.com",
        "fakeinbox.com",
        "getnada.com",
        "dispostable.com",
    }
    if domain in disposable_domains:
        return False, "disposable email domain"

    try:
        mx_answers = dns.resolver.resolve(domain, "MX")
        mx_hosts = sorted(
            [(int(record.preference), str(record.exchange).rstrip(".")) for record in mx_answers],
            key=lambda item: item[0],
        )
    except Exception as exc:
        return False, f"no MX record: {exc}"

    if not mx_hosts:
        return False, "no MX record"

    ip_block_signals = (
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

    mailbox_dead_signals = (
        "user unknown",
        "unknown user",
        "no such user",
        "mailbox unavailable",
        "mailbox not found",
        "recipient address rejected",
        "recipient not found",
        "does not exist",
        "invalid recipient",
        "account disabled",
        "account does not exist",
    )

    def contains_any(text: str, signals: tuple[str, ...]) -> bool:
        normalized = (text or "").lower()
        return any(signal in normalized for signal in signals)

    last_unknown_reason = "smtp verification inconclusive"

    for _, mx_host in mx_hosts[:3]:
        server = None
        try:
            server = smtplib.SMTP(mx_host, 25, timeout=10)
            server.ehlo_or_helo_if_needed()
            server.mail("verify@energycenterusa.com")
            code, response = server.rcpt(email)
            response_text = response.decode(errors="ignore") if isinstance(response, bytes) else str(response)

            if 200 <= code < 300:
                return True, "smtp accepted recipient"

            if code == 251:
                return True, "smtp accepted recipient forwarding"

            if contains_any(response_text, ip_block_signals):
                return "unknown", f"smtp probe blocked by receiver or reputation filter: {code} {response_text}"

            if code == 550 and contains_any(response_text, mailbox_dead_signals):
                return False, f"smtp mailbox rejected: {code} {response_text}"

            if code in (421, 450, 451, 452, 454, 471, 550, 551, 552, 553, 554):
                last_unknown_reason = f"smtp inconclusive: {code} {response_text}"
                continue

            last_unknown_reason = f"smtp inconclusive: {code} {response_text}"

        except (socket.timeout, smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected, smtplib.SMTPResponseException) as exc:
            error_text = str(exc)
            if contains_any(error_text, ip_block_signals):
                return "unknown", f"smtp probe blocked by receiver or reputation filter: {error_text}"
            last_unknown_reason = f"smtp connection inconclusive: {error_text}"
            continue

        except Exception as exc:
            error_text = str(exc)
            if contains_any(error_text, ip_block_signals):
                return "unknown", f"smtp probe blocked by receiver or reputation filter: {error_text}"
            last_unknown_reason = f"smtp verification error: {error_text}"
            continue

        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass

    return "unknown", last_unknown_reason