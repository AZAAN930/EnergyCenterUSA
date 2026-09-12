"""DNS resolver behavior with an in-memory async resolver."""

from dataclasses import dataclass

import dns.exception
import dns.resolver
import pytest

from ecusa_lead_engine.models.persistence import DnsMailStatus
from ecusa_lead_engine.verification.dns import DnsMailResolver


@dataclass
class Mx:
    preference: int
    exchange: str


class FakeResolver:
    timeout = 0.0
    lifetime = 0.0

    def __init__(self, answers: dict[str, object]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    async def resolve(self, domain: str, record_type: str) -> object:
        self.calls.append(record_type)
        answer = self.answers[record_type]
        if isinstance(answer, Exception):
            raise answer
        return answer


def build(fake: FakeResolver, max_hosts: int = 3) -> DnsMailResolver:
    return DnsMailResolver(
        timeout=1,
        lifetime=2,
        concurrency=1,
        max_mx_hosts=max_hosts,
        resolver=fake,
    )


@pytest.mark.asyncio
async def test_mx_hosts_are_ordered_and_bounded() -> None:
    fake = FakeResolver({"MX": [Mx(20, "b.example."), Mx(10, "a.example.")]})
    result = await build(fake, max_hosts=1).resolve("example.com")
    assert result.status is DnsMailStatus.MX
    assert result.hosts == ("a.example",)


@pytest.mark.asyncio
async def test_null_mx_is_explicit_rejection_route() -> None:
    result = await build(FakeResolver({"MX": [Mx(0, ".")]})).resolve("example.com")
    assert result.status is DnsMailStatus.NULL_MX


@pytest.mark.asyncio
async def test_missing_mx_uses_implicit_address_fallback() -> None:
    fake = FakeResolver({"MX": dns.resolver.NoAnswer(), "A": ["192.0.2.1"], "AAAA": []})
    result = await build(fake).resolve("example.com")
    assert result.status is DnsMailStatus.IMPLICIT_ADDRESS_FALLBACK
    assert result.hosts == ("example.com",)


@pytest.mark.asyncio
async def test_mx_only_parity_mode_does_not_query_address_records() -> None:
    fake = FakeResolver({"MX": dns.resolver.NoAnswer()})
    resolver = DnsMailResolver(
        timeout=1,
        lifetime=2,
        concurrency=1,
        max_mx_hosts=3,
        mx_only=True,
        resolver=fake,
    )
    result = await resolver.resolve("example.com")
    assert result.status is DnsMailStatus.NO_ROUTE
    assert fake.calls == ["MX"]


@pytest.mark.asyncio
async def test_nxdomain_is_not_temporary() -> None:
    result = await build(FakeResolver({"MX": dns.resolver.NXDOMAIN()})).resolve("missing.example")
    assert result.status is DnsMailStatus.NXDOMAIN


@pytest.mark.asyncio
async def test_temporary_dns_failure_is_not_cached() -> None:
    fake = FakeResolver({"MX": dns.exception.Timeout()})
    resolver = build(fake)

    await resolver.resolve("example.com")
    await resolver.resolve("example.com")

    assert fake.calls == ["MX", "MX"]
