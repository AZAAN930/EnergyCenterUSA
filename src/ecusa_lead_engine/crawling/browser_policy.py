"""Scrapling dynamic-fetch request interception and SSRF policy."""

from typing import Protocol

from ecusa_lead_engine.crawling.errors import UnsafeUrlError
from ecusa_lead_engine.crawling.urls import (
    Resolver,
    resolve_host,
    same_business_host,
    validate_public_url,
)

BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font"})


class BrowserRequest(Protocol):
    url: str
    resource_type: str

    def is_navigation_request(self) -> bool: ...


class BrowserRoute(Protocol):
    async def abort(self, *, error_code: str) -> None: ...

    async def continue_(self) -> None: ...


class BrowserWebSocketRoute(Protocol):
    async def close(self, *, code: int, reason: str) -> None: ...


class BrowserRequestPolicy:
    """Allow public rendering resources while constraining crawler navigation."""

    def __init__(self, starting_url: str, resolver: Resolver = resolve_host) -> None:
        self._starting_url = starting_url
        self._resolver = resolver
        self._dns_cache: dict[str, set[str]] = {}
        self.blocked_request_count = 0

    async def validate_top_level(self, url: str) -> str:
        validated = await validate_public_url(url, self._cached_resolver)
        if not same_business_host(validated, self._starting_url):
            raise UnsafeUrlError("browser navigation left the approved website")
        return validated

    async def handle(self, route: BrowserRoute, request: BrowserRequest) -> None:
        if request.resource_type in BLOCKED_RESOURCE_TYPES:
            await self._abort(route)
            return
        try:
            validated = await validate_public_url(request.url, self._cached_resolver)
            if request.is_navigation_request() and not same_business_host(
                validated, self._starting_url
            ):
                raise UnsafeUrlError("external browser navigation is forbidden")
        except UnsafeUrlError:
            await self._abort(route)
            return
        await route.continue_()

    async def block_websocket(self, route: BrowserWebSocketRoute) -> None:
        self.blocked_request_count += 1
        await route.close(code=1008, reason="WebSockets are disabled for browser fallback")

    async def _cached_resolver(self, hostname: str) -> set[str]:
        key = hostname.casefold().rstrip(".")
        if key not in self._dns_cache:
            try:
                self._dns_cache[key] = await self._resolver(key)
            except OSError as exc:
                raise UnsafeUrlError("browser hostname resolution failed") from exc
        return self._dns_cache[key]

    async def _abort(self, route: BrowserRoute) -> None:
        self.blocked_request_count += 1
        await route.abort(error_code="blockedbyclient")
