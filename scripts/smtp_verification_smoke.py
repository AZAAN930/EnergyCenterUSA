"""Optional SMTP RCPT smoke check that never issues DATA or sends a message."""

import argparse
import asyncio

from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.verification.dns import DnsMailResolver
from ecusa_lead_engine.verification.smtp import SmtpRecipientVerifier
from ecusa_lead_engine.verification.syntax import EmailSyntaxVerifier


async def main(address: str) -> None:
    settings = get_settings()
    if not settings.smtp_probe_from_email or not settings.smtp_helo_hostname:
        raise SystemExit("configure ECUSA_SMTP_PROBE_FROM_EMAIL and ECUSA_SMTP_HELO_HOSTNAME")
    syntax = EmailSyntaxVerifier().validate(address)
    if not syntax.valid or syntax.domain is None or syntax.normalized_email is None:
        raise SystemExit("target address is invalid")
    resolver = DnsMailResolver(
        timeout=settings.dns_timeout_seconds,
        lifetime=settings.dns_lifetime_seconds,
        concurrency=1,
        max_mx_hosts=settings.dns_max_mx_hosts,
    )
    routing = await resolver.resolve(syntax.domain)
    verifier = SmtpRecipientVerifier(
        sender=settings.smtp_probe_from_email,
        helo_hostname=settings.smtp_helo_hostname,
        connection_timeout=settings.smtp_connection_timeout_seconds,
        command_timeout=settings.smtp_command_timeout_seconds,
        concurrency=1,
    )
    result = await verifier.probe(syntax.normalized_email, syntax.domain, routing.hosts)
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", help="mailbox controlled by the operator")
    args = parser.parse_args()
    asyncio.run(main(args.address))
