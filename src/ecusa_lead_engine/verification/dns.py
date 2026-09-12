"""Bounded asynchronous SMTP routing discovery."""

import asyncio
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import dns.asyncresolver
import dns.exception
import dns.resolver

from ecusa_lead_engine.models.persistence import DnsMailStatus


@dataclass(frozen=True, slots=True)
class DnsMailResult:
    status: DnsMailStatus
    hosts: tuple[str, ...] = ()
    attempts: int = 0


class DnsMailResolver:
    def __init__(
        self,
        *,
        timeout: float,
        lifetime: float,
        concurrency: int,
        max_mx_hosts: int,
        mx_only: bool = False,
        resolver: Any | None = None,
        cache_ttl_seconds: float = 300.0,
        cache_max_entries: int = 2_000,
    ) -> None:
        if min(concurrency, max_mx_hosts, cache_max_entries) < 1:
            raise ValueError("DNS resolver bounds must be positive")
        if cache_ttl_seconds <= 0:
            raise ValueError("DNS cache TTL must be positive")
        self._resolver = resolver or dns.asyncresolver.Resolver()
        self._resolver.timeout = timeout
        self._resolver.lifetime = lifetime
        self._semaphore = asyncio.Semaphore(concurrency)
        self._max_mx_hosts = max_mx_hosts
        self._mx_only = mx_only
        self._cache_ttl = cache_ttl_seconds
        self._cache_max_entries = cache_max_entries
        self._cache: OrderedDict[str, tuple[float, DnsMailResult]] = OrderedDict()
        self._cache_locks = tuple(asyncio.Lock() for _ in range(min(16, concurrency)))

    async def resolve(self, domain: str) -> DnsMailResult:
        domain = domain.casefold().rstrip(".")
        if cached := self._cached(domain):
            return cached
        lock = self._cache_locks[hash(domain) % len(self._cache_locks)]
        async with lock:
            if cached := self._cached(domain):
                return cached
            async with self._semaphore:
                result = await self._resolve_uncached(domain)
            if result.status is not DnsMailStatus.TEMPORARY_FAILURE:
                self._cache[domain] = (time.monotonic() + self._cache_ttl, result)
                self._cache.move_to_end(domain)
                while len(self._cache) > self._cache_max_entries:
                    self._cache.popitem(last=False)
            return result

    def _cached(self, domain: str) -> DnsMailResult | None:
        cached = self._cache.get(domain)
        if cached is None:
            return None
        expires_at, result = cached
        if expires_at <= time.monotonic():
            self._cache.pop(domain, None)
            return None
        self._cache.move_to_end(domain)
        return result

    async def _resolve_uncached(self, domain: str) -> DnsMailResult:
        try:
            answers = await self._resolver.resolve(domain, "MX")
            ordered = sorted(
                (int(item.preference), str(item.exchange).rstrip(".").lower()) for item in answers
            )
            if any(not host for _, host in ordered):
                return DnsMailResult(DnsMailStatus.NULL_MX, attempts=1)
            hosts = tuple(host for _, host in ordered[: self._max_mx_hosts])
            return DnsMailResult(DnsMailStatus.MX, hosts, 1)
        except dns.resolver.NXDOMAIN:
            return DnsMailResult(DnsMailStatus.NXDOMAIN, attempts=1)
        except dns.resolver.NoAnswer:
            if self._mx_only:
                return DnsMailResult(DnsMailStatus.NO_ROUTE, attempts=1)
            return await self._implicit_fallback(domain)
        except (
            dns.exception.Timeout,
            dns.resolver.LifetimeTimeout,
            dns.resolver.NoNameservers,
        ):
            return DnsMailResult(DnsMailStatus.TEMPORARY_FAILURE, attempts=1)

    async def _implicit_fallback(self, domain: str) -> DnsMailResult:
        temporary = False
        attempts = 1
        for record_type in ("A", "AAAA"):
            attempts += 1
            try:
                await self._resolver.resolve(domain, record_type)
                return DnsMailResult(DnsMailStatus.IMPLICIT_ADDRESS_FALLBACK, (domain,), attempts)
            except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
                continue
            except (
                dns.exception.Timeout,
                dns.resolver.LifetimeTimeout,
                dns.resolver.NoNameservers,
            ):
                temporary = True
        status = DnsMailStatus.TEMPORARY_FAILURE if temporary else DnsMailStatus.NO_ROUTE
        return DnsMailResult(status, attempts=attempts)
