"""Classification policy composing syntax, DNS, SMTP, and catch-all checks."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from secrets import token_hex

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.core.metrics import VERIFICATION_MS
from ecusa_lead_engine.models.persistence import (
    CatchAllStatus,
    DnsMailStatus,
    EmailClassification,
    EmailVerificationRecord,
    SmtpStatus,
)
from ecusa_lead_engine.verification.dns import DnsMailResolver
from ecusa_lead_engine.verification.smtp import SmtpRecipientVerifier
from ecusa_lead_engine.verification.syntax import EmailSyntaxVerifier

REJECTED_DNS = {DnsMailStatus.NULL_MX, DnsMailStatus.NXDOMAIN, DnsMailStatus.NO_ROUTE}


def build_email_verification_policy(settings: Settings) -> EmailVerificationPolicy:
    """Build policy while refusing to invent an SMTP identity when configuration is incomplete."""
    dns = DnsMailResolver(
        timeout=settings.dns_timeout_seconds,
        lifetime=settings.dns_lifetime_seconds,
        concurrency=settings.dns_concurrency,
        max_mx_hosts=settings.dns_max_mx_hosts,
        cache_ttl_seconds=settings.dns_cache_ttl_seconds,
        cache_max_entries=settings.dns_cache_max_entries,
        mx_only=False,
    )
    smtp = None
    if (
        settings.smtp_verification_enabled
        and settings.smtp_probe_from_email
        and settings.smtp_helo_hostname
    ):
        smtp = SmtpRecipientVerifier(
            sender=settings.smtp_probe_from_email,
            helo_hostname=settings.smtp_helo_hostname,
            connection_timeout=settings.smtp_connection_timeout_seconds,
            command_timeout=settings.smtp_command_timeout_seconds,
            concurrency=settings.smtp_concurrency,
        )
    return EmailVerificationPolicy(
        dns,
        smtp,
        catch_all_enabled=settings.smtp_catch_all_enabled,
        catch_all_cache_ttl_seconds=settings.smtp_catch_all_cache_ttl_seconds,
        catch_all_cache_max_entries=settings.smtp_catch_all_cache_max_entries,
    )


class EmailVerificationPolicy:
    """Verify by explicit MX when SMTP is disabled, otherwise apply strict SMTP checks."""

    def __init__(
        self,
        dns: DnsMailResolver,
        smtp: SmtpRecipientVerifier | None,
        *,
        catch_all_enabled: bool = True,
        token_factory: Callable[[int], str] = token_hex,
        catch_all_cache_ttl_seconds: float = 300.0,
        catch_all_cache_max_entries: int = 2_000,
    ) -> None:
        if catch_all_cache_ttl_seconds <= 0 or catch_all_cache_max_entries < 1:
            raise ValueError("catch-all cache bounds must be positive")
        self._syntax = EmailSyntaxVerifier()
        self._dns = dns
        self._smtp = smtp
        self._catch_all_enabled = catch_all_enabled
        self._token_factory = token_factory
        self._catch_all_cache_ttl = catch_all_cache_ttl_seconds
        self._catch_all_cache_max_entries = catch_all_cache_max_entries
        self._catch_all_cache: dict[str, tuple[float, CatchAllStatus, SmtpStatus, int | None]] = {}
        self._catch_all_locks = tuple(asyncio.Lock() for _ in range(16))

    async def verify(self, email: str) -> EmailVerificationRecord:
        started = time.perf_counter()
        try:
            return await self._verify(email)
        finally:
            VERIFICATION_MS.observe((time.perf_counter() - started) * 1_000)

    async def _verify(self, email: str) -> EmailVerificationRecord:
        checked_at = datetime.now(UTC)
        syntax = self._syntax.validate(email)
        if not syntax.valid:
            return self._record(
                email,
                None,
                EmailClassification.REJECTED,
                False,
                reason="invalid_syntax",
                checked_at=checked_at,
            )
        assert syntax.normalized_email is not None and syntax.domain is not None
        if syntax.disposable:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.REJECTED,
                True,
                disposable=True,
                reason="disposable_domain",
                checked_at=checked_at,
            )

        routing = await self._dns.resolve(syntax.domain)
        if routing.status in REJECTED_DNS:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.REJECTED,
                True,
                dns_status=routing.status,
                reason=routing.status.value,
                checked_at=checked_at,
            )
        if routing.status is DnsMailStatus.TEMPORARY_FAILURE:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.UNCERTAIN,
                True,
                dns_status=routing.status,
                reason="temporary_dns_failure",
                checked_at=checked_at,
            )
        if self._smtp is None:
            classification = (
                EmailClassification.VERIFIED
                if routing.status is DnsMailStatus.MX
                else EmailClassification.UNCERTAIN
            )
            return self._record(
                email,
                syntax.normalized_email,
                classification,
                True,
                dns_status=routing.status,
                hosts=list(routing.hosts),
                reason=(
                    "mx_verified_smtp_disabled"
                    if classification is EmailClassification.VERIFIED
                    else "smtp_unavailable"
                ),
                checked_at=checked_at,
            )

        recipient = await self._smtp.probe(syntax.normalized_email, syntax.domain, routing.hosts)
        if recipient.status is SmtpStatus.RECIPIENT_REJECTED:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.REJECTED,
                True,
                dns_status=routing.status,
                hosts=list(routing.hosts),
                smtp_status=recipient.status,
                smtp_code=recipient.code,
                reason="recipient_rejected",
                checked_at=checked_at,
            )
        if recipient.status is not SmtpStatus.ACCEPTED:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.UNCERTAIN,
                True,
                dns_status=routing.status,
                hosts=list(routing.hosts),
                smtp_status=recipient.status,
                smtp_code=recipient.code,
                reason="smtp_inconclusive",
                checked_at=checked_at,
            )
        if not self._catch_all_enabled:
            return self._record(
                email,
                syntax.normalized_email,
                EmailClassification.UNCERTAIN,
                True,
                dns_status=routing.status,
                hosts=list(routing.hosts),
                smtp_status=recipient.status,
                smtp_code=recipient.code,
                reason="catch_all_not_checked",
                checked_at=checked_at,
            )

        cached = self._cached_catch_all(syntax.domain)
        if cached is None:
            lock = self._catch_all_locks[hash(syntax.domain) % len(self._catch_all_locks)]
            async with lock:
                cached = self._cached_catch_all(syntax.domain)
                if cached is None:
                    synthetic = f"ecusa-probe-{self._token_factory(16)}@{syntax.domain}"
                    probe = await self._smtp.probe(synthetic, syntax.domain, routing.hosts)
                    catch_all = self._catch_all_status(probe.status)
                    cached = (catch_all, probe.status, probe.code)
                    if catch_all is not CatchAllStatus.INCONCLUSIVE:
                        if len(self._catch_all_cache) >= self._catch_all_cache_max_entries:
                            oldest = min(
                                self._catch_all_cache,
                                key=lambda key: self._catch_all_cache[key][0],
                            )
                            self._catch_all_cache.pop(oldest, None)
                        self._catch_all_cache[syntax.domain] = (
                            time.monotonic() + self._catch_all_cache_ttl,
                            *cached,
                        )
        catch_all, _, _ = cached
        classification = (
            EmailClassification.VERIFIED
            if catch_all is CatchAllStatus.NOT_CATCH_ALL
            else EmailClassification.UNCERTAIN
        )
        reason = (
            "strong_verification"
            if classification is EmailClassification.VERIFIED
            else "catch_all_or_inconclusive"
        )
        return self._record(
            email,
            syntax.normalized_email,
            classification,
            True,
            dns_status=routing.status,
            hosts=list(routing.hosts),
            smtp_status=recipient.status,
            smtp_code=recipient.code,
            catch_all=catch_all,
            reason=reason,
            checked_at=checked_at,
        )

    def _cached_catch_all(
        self,
        domain: str,
    ) -> tuple[CatchAllStatus, SmtpStatus, int | None] | None:
        cached = self._catch_all_cache.get(domain)
        if cached is None:
            return None
        expires_at, catch_all, smtp_status, smtp_code = cached
        if expires_at <= time.monotonic():
            self._catch_all_cache.pop(domain, None)
            return None
        return catch_all, smtp_status, smtp_code

    @staticmethod
    def _catch_all_status(status: SmtpStatus) -> CatchAllStatus:
        if status is SmtpStatus.ACCEPTED:
            return CatchAllStatus.CATCH_ALL
        if status is SmtpStatus.RECIPIENT_REJECTED:
            return CatchAllStatus.NOT_CATCH_ALL
        return CatchAllStatus.INCONCLUSIVE

    @staticmethod
    def _record(
        email: str,
        normalized: str | None,
        classification: EmailClassification,
        syntax_valid: bool,
        *,
        disposable: bool = False,
        dns_status: DnsMailStatus | None = None,
        hosts: list[str] | None = None,
        smtp_status: SmtpStatus = SmtpStatus.NOT_ATTEMPTED,
        smtp_code: int | None = None,
        catch_all: CatchAllStatus = CatchAllStatus.NOT_CHECKED,
        reason: str,
        checked_at: datetime,
    ) -> EmailVerificationRecord:
        return EmailVerificationRecord(
            email=email,
            normalized_email=normalized or email.strip(),
            classification=classification,
            syntax_valid=syntax_valid,
            disposable=disposable,
            dns_status=dns_status,
            mx_hosts_checked=hosts or [],
            smtp_attempted=smtp_status is not SmtpStatus.NOT_ATTEMPTED,
            smtp_status=smtp_status,
            smtp_code=smtp_code,
            catch_all_status=catch_all,
            reason_codes=[reason],
            verified_at=checked_at,
        )
