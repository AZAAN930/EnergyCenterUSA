"""Isolated DNS-only Phase 9 smoke check; performs no SMTP connection."""

import asyncio
import sys

from ecusa_lead_engine.core.config import get_settings
from ecusa_lead_engine.verification.dns import DnsMailResolver


async def main() -> None:
    domain = sys.argv[1] if len(sys.argv) > 1 else "example.com"

    settings = get_settings()
    resolver = DnsMailResolver(
        timeout=settings.dns_timeout_seconds,
        lifetime=settings.dns_lifetime_seconds,
        concurrency=1,
        max_mx_hosts=settings.dns_max_mx_hosts,
    )

    result = await resolver.resolve(domain)
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
