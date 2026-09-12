"""Safe Scrapling fetch adapter behind the crawler's normalized fetch contract."""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

import structlog
from scrapling.fetchers import AsyncFetcher, DynamicFetcher

from ecusa_lead_engine.crawling.browser_policy import BrowserRequestPolicy
from ecusa_lead_engine.crawling.errors import (
    BrowserFallbackExhaustedError,
    HttpStatusFetchError,
    PermanentFetchError,
    ResponseTooLargeError,
    TlsCertificateFetchError,
    TransientFetchError,
)
from ecusa_lead_engine.crawling.fetcher import (
    BROWSER_HEADERS,
    HTML_TYPES,
    SITEMAP_TYPES,
    FetchResourceKind,
    _looks_textual,
)
from ecusa_lead_engine.crawling.urls import (
    Resolver,
    resolve_host,
    same_business_host,
    validate_public_url,
)
from ecusa_lead_engine.models.crawling import BrowserFallbackReason, FetchedPage

logger = structlog.get_logger(__name__)
Sleep = Callable[[float], Awaitable[None]]


class ScraplingResponse(Protocol):
    url: str
    status: int
    headers: Mapping[str, Any]
    body: bytes


FastGet = Callable[..., Awaitable[ScraplingResponse]]
BrowserGet = Callable[..., Awaitable[ScraplingResponse]]


class ScraplingFetcherAdapter:
    """Use Scrapling HTTP first and bounded DynamicFetcher only for browser-worthy failures."""

    def __init__(
        self,
        *,
        user_agent: str,
        max_response_bytes: int,
        max_redirects: int,
        retry_attempts: int,
        retry_backoff_seconds: float,
        request_timeout_seconds: float,
        browser_timeout_seconds: float,
        browser_concurrency: int,
        resolver: Resolver = resolve_host,
        fast_get: FastGet = AsyncFetcher.get,
        browser_get: BrowserGet = DynamicFetcher.async_fetch,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if min(max_response_bytes, retry_attempts, browser_concurrency) < 1:
            raise ValueError("Scrapling fetch limits must be positive")
        if min(request_timeout_seconds, browser_timeout_seconds) <= 0 or max_redirects < 0:
            raise ValueError("Scrapling timeouts and redirect limit must be bounded")
        self._user_agent = user_agent
        self._max_bytes = max_response_bytes
        self._max_redirects = max_redirects
        self._attempts = retry_attempts
        self._backoff = retry_backoff_seconds
        self._request_timeout = request_timeout_seconds
        self._browser_timeout = browser_timeout_seconds
        self._resolver = resolver
        self._fast_get = fast_get
        self._browser_get = browser_get
        self._sleep = sleep
        self._browser_semaphore = asyncio.Semaphore(browser_concurrency)
        self._closed = False

    async def fetch(
        self,
        url: str,
        *,
        starting_url: str,
        metadata: bool = False,
        resource_kind: FetchResourceKind = FetchResourceKind.HTML,
    ) -> FetchedPage:
        if self._closed:
            raise RuntimeError("Scrapling fetch adapter is closed")
        metadata = metadata or resource_kind is not FetchResourceKind.HTML
        requested = await validate_public_url(url, self._resolver, preserve_path=True)
        started = time.perf_counter()
        logger.debug("SCRAPLING_FETCH_STARTED", url=requested, mode="http")
        try:
            page = await self._fetch_http(requested, starting_url, metadata=metadata)
        except TlsCertificateFetchError:
            alternate = _alternate_www_url(requested)
            if alternate is None or not same_business_host(alternate, starting_url):
                raise
            alternate = await validate_public_url(
                alternate,
                self._resolver,
                preserve_path=True,
            )
            logger.info(
                "TLS_CANONICAL_HOST_RETRY",
                url=requested,
                alternate_url=alternate,
            )
            page = await self._fetch_http(alternate, starting_url, metadata=metadata)
        except HttpStatusFetchError as exc:
            if metadata or exc.status_code != 403:
                self._log_failed(requested, started, "http", str(exc))
                raise
            return await self._fetch_browser(
                requested, starting_url, started, BrowserFallbackReason.HTTP_FORBIDDEN
            )
        except TransientFetchError as exc:
            if metadata:
                self._log_failed(requested, started, "http", str(exc))
                raise
            return await self._fetch_browser(
                requested, starting_url, started, BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE
            )
        if not metadata and _browser_worthy_body(page.body):
            return await self._fetch_browser(
                requested,
                starting_url,
                started,
                _browser_body_reason(page.body),
            )
        logger.debug(
            "SCRAPLING_FETCH_COMPLETED",
            url=requested,
            duration_ms=(time.perf_counter() - started) * 1_000,
            mode="http",
            status_code=page.status_code,
        )
        return page

    async def _fetch_http(
        self,
        requested: str,
        starting_url: str,
        *,
        metadata: bool,
    ) -> FetchedPage:
        current = requested
        seen: set[str] = set()
        total_attempts = 0
        for redirect in range(self._max_redirects + 1):
            if current in seen:
                raise PermanentFetchError("redirect loop detected")
            seen.add(current)
            if not same_business_host(current, starting_url):
                raise PermanentFetchError("redirect left the approved website")
            response, attempts = await self._request(current, metadata=metadata)
            total_attempts += attempts
            status = int(response.status)
            if status in {301, 302, 303, 307, 308}:
                location = _header(response.headers, "location")
                if not location or redirect == self._max_redirects:
                    raise PermanentFetchError("redirect limit exceeded")
                current = await validate_public_url(
                    urljoin(str(response.url), location),
                    self._resolver,
                    preserve_path=True,
                )
                continue
            if status >= 400:
                raise HttpStatusFetchError(status)
            return self._normalize(response, current, total_attempts, metadata=metadata)
        raise PermanentFetchError("redirect limit exceeded")

    async def _request(
        self,
        url: str,
        *,
        metadata: bool,
    ) -> tuple[ScraplingResponse, int]:
        headers = {
            "User-Agent": self._user_agent,
            "Accept-Language": BROWSER_HEADERS["Accept-Language"],
            "Cache-Control": BROWSER_HEADERS["Cache-Control"],
            "Upgrade-Insecure-Requests": BROWSER_HEADERS["Upgrade-Insecure-Requests"],
            "Accept": (
                "application/xml,text/xml,text/plain" if metadata else BROWSER_HEADERS["Accept"]
            ),
        }
        for attempt in range(1, self._attempts + 1):
            try:
                async with asyncio.timeout(self._request_timeout):
                    response = await self._fast_get(
                        url,
                        headers=headers,
                        impersonate="chrome",
                        stealthy_headers=False,
                        timeout=self._request_timeout,
                        retries=1,
                        follow_redirects=False,
                        max_redirects=0,
                        verify=True,
                    )
            except Exception as exc:
                if _is_tls_certificate_error(exc):
                    raise TlsCertificateFetchError("tls_certificate_error") from exc
                if attempt == self._attempts:
                    raise TransientFetchError(
                        "Scrapling website request failed after bounded retries"
                    ) from exc
                await self._sleep(self._backoff * 2 ** (attempt - 1))
                continue
            status = int(response.status)
            if status == 429 or 500 <= status < 600:
                if attempt == self._attempts:
                    raise TransientFetchError(f"transient HTTP status {status}")
                await self._sleep(self._retry_delay(response, attempt))
                continue
            return response, attempt
        raise RuntimeError("unreachable Scrapling retry state")

    def _retry_delay(self, response: ScraplingResponse, attempt: int) -> float:
        value = _header(response.headers, "retry-after")
        if value:
            try:
                return min(60.0, max(0.0, float(value)))
            except ValueError:
                try:
                    parsed = parsedate_to_datetime(value)
                    return min(
                        60.0,
                        max(0.0, (parsed - datetime.now(UTC)).total_seconds()),
                    )
                except (TypeError, ValueError):
                    pass
        return min(60.0, self._backoff * 2 ** (attempt - 1))

    async def _fetch_browser(
        self,
        requested: str,
        starting_url: str,
        fetch_started: float,
        reason: BrowserFallbackReason,
    ) -> FetchedPage:
        browser_started = time.perf_counter()
        logger.info("SCRAPLING_BROWSER_FALLBACK", url=requested, mode="dynamic")
        policy = BrowserRequestPolicy(starting_url, self._resolver)

        async def page_setup(page: Any) -> None:
            await page.route("**/*", policy.handle)

        try:
            async with self._browser_semaphore, asyncio.timeout(self._browser_timeout):
                response = await self._browser_get(
                    requested,
                    headless=True,
                    disable_resources=True,
                    network_idle=False,
                    load_dom=True,
                    timeout=self._browser_timeout * 1_000,
                    wait=0,
                    retries=1,
                    useragent=self._user_agent,
                    google_search=False,
                    page_setup=page_setup,
                )
            final_url = await validate_public_url(
                str(response.url),
                self._resolver,
                preserve_path=True,
            )
            if not same_business_host(final_url, starting_url):
                raise PermanentFetchError("browser redirect left the approved website")
            page = self._normalize(response, final_url, 1, metadata=False)
        except PermanentFetchError:
            raise
        except Exception as exc:
            self._log_failed(requested, fetch_started, "dynamic", type(exc).__name__)
            raise BrowserFallbackExhaustedError(
                reason.value,
                (time.perf_counter() - browser_started) * 1_000,
            ) from exc
        duration_ms = (time.perf_counter() - browser_started) * 1_000
        page = page.model_copy(
            update={
                "browser_used": True,
                "browser_duration_ms": duration_ms,
                "browser_fallback_reason": reason,
            }
        )
        logger.info(
            "SCRAPLING_FETCH_COMPLETED",
            url=requested,
            duration_ms=(time.perf_counter() - fetch_started) * 1_000,
            mode="dynamic",
            status_code=page.status_code,
        )
        return page

    def _normalize(
        self,
        response: ScraplingResponse,
        final_url: str,
        attempts: int,
        *,
        metadata: bool,
    ) -> FetchedPage:
        body = bytes(response.body)
        status = int(response.status)
        if status >= 400:
            raise HttpStatusFetchError(status)
        if len(body) > self._max_bytes:
            raise ResponseTooLargeError("response exceeded configured byte limit")
        content_type = _header(response.headers, "content-type").split(";", 1)[0].casefold()
        allowed = SITEMAP_TYPES if metadata else HTML_TYPES
        if content_type and content_type not in allowed:
            raise PermanentFetchError("unsupported response content type")
        if not content_type and not _looks_textual(body, metadata=metadata):
            raise PermanentFetchError("missing content type on non-text response")
        return FetchedPage(
            url=final_url,
            status_code=status,
            content_type=content_type or None,
            body=body,
            attempts=attempts,
        )

    def _log_failed(self, url: str, started: float, mode: str, reason: str) -> None:
        logger.info(
            "SCRAPLING_FETCH_FAILED",
            url=url,
            duration_ms=(time.perf_counter() - started) * 1_000,
            mode=mode,
            status_code=None,
            failure_reason=reason,
        )

    async def aclose(self) -> None:
        """Prevent new work; Scrapling 0.4.15 closes each HTTP/browser session per call."""
        self._closed = True

    async def render(
        self,
        url: str,
        *,
        starting_url: str,
        business_key: str | None = None,
    ) -> bytes:
        """Satisfy the selected-page renderer seam without retaining candidate browser state."""
        del business_key
        page = await self._fetch_browser(
            url,
            starting_url,
            time.perf_counter(),
            BrowserFallbackReason.DIRECT_HTTP_UNAVAILABLE,
        )
        return page.body

    async def close_business(self, business_key: str) -> None:
        del business_key


def _header(headers: Mapping[str, Any], name: str) -> str:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value)
    return ""


def _browser_worthy_body(body: bytes) -> bool:
    lowered = body[:100_000].lower()
    markers = (b"enable javascript", b"cf-chl-", b"just a moment...")
    if any(marker in lowered for marker in markers):
        return True
    without_tags = re.sub(rb"<[^>]+>", b" ", lowered)
    return len(b" ".join(without_tags.split())) < 40 and b"href=" not in lowered


def _browser_body_reason(body: bytes) -> BrowserFallbackReason:
    lowered = body[:100_000].lower()
    if b"cf-chl-" in lowered or b"just a moment..." in lowered:
        return BrowserFallbackReason.ANTI_BOT_INTERSTITIAL
    if b"enable javascript" in lowered:
        return BrowserFallbackReason.JAVASCRIPT_REQUIRED
    return BrowserFallbackReason.EMPTY_HTML_SHELL


def _alternate_www_url(url: str) -> str | None:
    parsed = urlsplit(url)
    hostname = parsed.hostname
    if hostname is None or ":" in hostname:
        return None
    host = hostname.casefold().rstrip(".")
    alternate_host = host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"
    port = f":{parsed.port}" if parsed.port is not None else ""
    return urlunsplit((parsed.scheme, f"{alternate_host}{port}", parsed.path, parsed.query, ""))


def _is_tls_certificate_error(exc: BaseException) -> bool:
    current: BaseException | None = exc
    for _ in range(4):
        if current is None:
            break
        message = str(current).casefold()
        if any(
            marker in message
            for marker in (
                "certificate verify failed",
                "certificate subject name",
                "hostname mismatch",
                "ssl peer certificate",
                "ssl certificate problem",
                "cert_verify",
            )
        ):
            return True
        current = current.__cause__ or current.__context__
    return False
