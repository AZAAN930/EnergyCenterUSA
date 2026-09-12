"""Conservative SMTP RCPT probing that never transmits message content."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from aiosmtplib import SMTP, SMTPRecipientRefused

from ecusa_lead_engine.models.persistence import SmtpStatus


@dataclass(frozen=True, slots=True)
class SmtpProbeResult:
    status: SmtpStatus
    code: int | None = None
    message: str | None = None
    host: str | None = None
    attempts: int = 0


def response_text(message: str | bytes) -> str:
    return message.decode("utf-8", "replace") if isinstance(message, bytes) else message


def classify_response(code: int, message: str | bytes) -> SmtpStatus:
    normalized = response_text(message).casefold()
    if code in {250, 251}:
        return SmtpStatus.ACCEPTED
    if 400 <= code < 500:
        return SmtpStatus.TEMPORARY
    recipient_markers = (
        "5.1.1",
        "5.1.2",
        "5.1.3",
        "no such user",
        "user unknown",
        "mailbox unavailable",
        "mailbox does not exist",
        "recipient does not exist",
        "unknown recipient",
        "no such recipient",
        "recipient not found",
        "invalid recipient",
    )
    if 500 <= code < 600 and any(marker in normalized for marker in recipient_markers):
        return SmtpStatus.RECIPIENT_REJECTED
    if 500 <= code < 600:
        return SmtpStatus.POLICY_REJECTED
    return SmtpStatus.UNAVAILABLE


class SmtpRecipientVerifier:
    def __init__(
        self,
        *,
        sender: str,
        helo_hostname: str,
        connection_timeout: float,
        command_timeout: float,
        concurrency: int,
        smtp_factory: Callable[..., Any] = SMTP,
    ) -> None:
        self._sender = sender
        self._helo_hostname = helo_hostname
        self._connection_timeout = connection_timeout
        self._command_timeout = command_timeout
        self._semaphore = asyncio.Semaphore(concurrency)
        self._domain_locks: dict[str, asyncio.Lock] = {}
        self._factory = smtp_factory

    async def probe(self, email: str, domain: str, hosts: tuple[str, ...]) -> SmtpProbeResult:
        async with self._semaphore, self._domain_locks.setdefault(domain, asyncio.Lock()):
            last = SmtpProbeResult(SmtpStatus.UNAVAILABLE)
            for attempt, host in enumerate(hosts, 1):
                last = await self._probe_host(email, host, attempt)
                if last.status in {
                    SmtpStatus.ACCEPTED,
                    SmtpStatus.RECIPIENT_REJECTED,
                    SmtpStatus.POLICY_REJECTED,
                }:
                    return last
            return last

    async def _probe_host(self, email: str, host: str, attempt: int) -> SmtpProbeResult:
        smtp = self._factory(
            hostname=host,
            port=25,
            timeout=self._connection_timeout,
            local_hostname=self._helo_hostname,
            start_tls=False,
        )
        try:
            await smtp.connect(timeout=self._connection_timeout)
            await smtp.ehlo(timeout=self._command_timeout)
            if smtp.supports_extension("starttls"):
                await smtp.starttls(timeout=self._command_timeout)
                await smtp.ehlo(timeout=self._command_timeout)
            await smtp.mail(self._sender, timeout=self._command_timeout)
            code, message = await smtp.rcpt(email, timeout=self._command_timeout)
            await smtp.rset(timeout=self._command_timeout)
            return SmtpProbeResult(
                status=classify_response(code, message),
                code=code,
                message=response_text(message),
                host=host,
                attempts=attempt,
            )
        except SMTPRecipientRefused as exc:
            with suppress(Exception):
                await smtp.rset(timeout=self._command_timeout)
            return SmtpProbeResult(
                status=classify_response(exc.code, exc.message),
                code=exc.code,
                message=exc.message,
                host=host,
                attempts=attempt,
            )
        except (TimeoutError, OSError):
            return SmtpProbeResult(SmtpStatus.UNAVAILABLE, host=host, attempts=attempt)
        except Exception:
            return SmtpProbeResult(SmtpStatus.UNAVAILABLE, host=host, attempts=attempt)
        finally:
            try:
                await smtp.quit(timeout=self._command_timeout)
            except Exception:
                smtp.close()
