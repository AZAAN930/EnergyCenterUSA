"""Safe Scrapling adapter and engine-selection contracts."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.api.app import _build_website_fetcher
from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.crawling.errors import (
    HostResolutionError,
    HttpStatusFetchError,
    TlsCertificateFetchError,
    TransientFetchError,
)
from ecusa_lead_engine.crawling.fetcher import FetchResourceKind
from ecusa_lead_engine.crawling.robots import RobotsPolicy
from ecusa_lead_engine.crawling.scrapling_fetcher import ScraplingFetcherAdapter
from ecusa_lead_engine.crawling.sitemaps import SitemapDiscovery


async def public_resolver(host: str) -> set[str]:
    return {"93.184.216.34"}


def response(
    *,
    url: str = "https://example.com/",
    status: int = 200,
    body: bytes = b"<html><body>Enough useful page content for the crawler.</body></html>",
    headers: dict[str, str] | None = None,
):
    return SimpleNamespace(
        url=url,
        status=status,
        body=body,
        headers=headers or {"Content-Type": "text/html"},
    )


def adapter(fast_get, browser_get=None) -> ScraplingFetcherAdapter:
    async def no_browser(url: str, **kwargs):
        raise AssertionError("browser must not be called")

    return ScraplingFetcherAdapter(
        user_agent="test-agent",
        max_response_bytes=1_024,
        max_redirects=3,
        retry_attempts=1,
        retry_backoff_seconds=0,
        request_timeout_seconds=1,
        browser_timeout_seconds=2,
        browser_concurrency=1,
        resolver=public_resolver,
        fast_get=fast_get,
        browser_get=browser_get or no_browser,
    )


@pytest.mark.asyncio
async def test_dns_preflight_failure_does_not_attempt_http_or_browser() -> None:
    async def failed_resolver(host: str) -> set[str]:
        raise OSError("dns unavailable")

    async def unexpected_fetch(url: str, **kwargs):
        raise AssertionError("network fetch must not run after failed DNS preflight")

    fetcher = ScraplingFetcherAdapter(
        user_agent="test-agent",
        max_response_bytes=1_024,
        max_redirects=3,
        retry_attempts=1,
        retry_backoff_seconds=0,
        request_timeout_seconds=1,
        browser_timeout_seconds=2,
        browser_concurrency=1,
        resolver=failed_resolver,
        fast_get=unexpected_fetch,
        browser_get=unexpected_fetch,
    )

    with pytest.raises(HostResolutionError, match="hostname could not be resolved"):
        await fetcher.fetch(
            "https://missing.example/",
            starting_url="https://missing.example/",
        )


def test_scrapling_is_the_only_production_crawler_engine() -> None:
    settings = Settings(_env_file=None)

    assert settings.crawler_engine == "scrapling"
    assert Settings(_env_file=None, crawler_engine="scrapling").crawler_engine == "scrapling"
    assert isinstance(_build_website_fetcher(settings), ScraplingFetcherAdapter)


def test_invalid_engine_fails_closed() -> None:
    with pytest.raises(ValidationError, match="crawler_engine"):
        Settings(_env_file=None, crawler_engine="current")


@pytest.mark.asyncio
async def test_scrapling_fast_http_success_preserves_normalized_page() -> None:
    calls = 0

    async def fast_get(url: str, **kwargs):
        nonlocal calls
        calls += 1
        assert kwargs["verify"] is True
        assert kwargs["retries"] == 1
        assert kwargs["follow_redirects"] is False
        return response(url=url)

    page = await adapter(fast_get).fetch(
        "https://example.com/", starting_url="https://example.com/"
    )
    assert calls == 1
    assert page.status_code == 200
    assert page.browser_used is False


@pytest.mark.asyncio
async def test_scrapling_redirects_are_manual_and_bounded() -> None:
    calls: list[str] = []

    async def fast_get(url: str, **kwargs):
        calls.append(url)
        if url == "https://example.com/":
            return response(status=301, headers={"Location": "/contact"})
        return response(url=url)

    page = await adapter(fast_get).fetch(
        "https://example.com/", starting_url="https://example.com/"
    )
    assert calls == ["https://example.com/", "https://example.com/contact"]
    assert page.url == "https://example.com/contact"


@pytest.mark.asyncio
async def test_http_failure_triggers_bounded_dynamic_fallback() -> None:
    async def fast_get(url: str, **kwargs):
        return response(url=url, status=403)

    async def browser_get(url: str, **kwargs):
        assert kwargs["timeout"] == 2_000
        assert kwargs["retries"] == 1
        return response(url=url)

    page = await adapter(fast_get, browser_get).fetch(
        "https://example.com/", starting_url="https://example.com/"
    )
    assert page.browser_used is True
    assert page.browser_duration_ms >= 0


@pytest.mark.asyncio
async def test_empty_http_shell_triggers_dynamic_fallback() -> None:
    async def fast_get(url: str, **kwargs):
        return response(url=url, body=b"<html></html>")

    async def browser_get(url: str, **kwargs):
        return response(url=url)

    page = await adapter(fast_get, browser_get).fetch(
        "https://example.com/", starting_url="https://example.com/"
    )
    assert page.browser_used is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("resource_kind", "url", "body", "content_type"),
    [
        (
            FetchResourceKind.ROBOTS,
            "https://example.com/robots.txt",
            b"User-agent: *",
            "text/plain",
        ),
        (
            FetchResourceKind.SITEMAP,
            "https://example.com/sitemap.xml",
            b"<urlset></urlset>",
            "application/xml",
        ),
    ],
)
async def test_metadata_success_never_triggers_dynamic_fallback(
    resource_kind: FetchResourceKind,
    url: str,
    body: bytes,
    content_type: str,
) -> None:
    browser_calls = 0

    async def fast_get(request_url: str, **kwargs):
        return response(url=request_url, body=body, headers={"Content-Type": content_type})

    async def browser_get(request_url: str, **kwargs):
        nonlocal browser_calls
        browser_calls += 1
        return response(url=request_url)

    page = await adapter(fast_get, browser_get).fetch(
        url,
        starting_url="https://example.com/",
        resource_kind=resource_kind,
    )

    assert page.body == body
    assert browser_calls == 0


@pytest.mark.asyncio
async def test_real_robots_and_sitemap_callers_never_trigger_dynamic_fallback() -> None:
    browser_calls = 0

    async def fast_get(url: str, **kwargs):
        if url.endswith("robots.txt"):
            return response(
                url=url,
                body=b"User-agent: *",
                headers={"Content-Type": "text/plain"},
            )
        return response(
            url=url,
            body=b"<urlset></urlset>",
            headers={"Content-Type": "application/xml"},
        )

    async def browser_get(url: str, **kwargs):
        nonlocal browser_calls
        browser_calls += 1
        return response(url=url)

    fetcher = adapter(fast_get, browser_get)
    await RobotsPolicy(fetcher, "test-agent").load("https://example.com/")
    await SitemapDiscovery(fetcher, max_files=2, max_urls=10, max_depth=1).discover(
        "https://example.com/",
        ("https://example.com/sitemap.xml",),
    )

    assert browser_calls == 0


@pytest.mark.asyncio
async def test_404_never_triggers_browser_fallback() -> None:
    browser_calls = 0

    async def fast_get(url: str, **kwargs):
        return response(url=url, status=404)

    async def browser_get(url: str, **kwargs):
        nonlocal browser_calls
        browser_calls += 1
        return response(url=url)

    with pytest.raises(HttpStatusFetchError):
        await adapter(fast_get, browser_get).fetch(
            "https://example.com/", starting_url="https://example.com/"
        )
    assert browser_calls == 0


@pytest.mark.asyncio
async def test_tls_certificate_error_is_terminal_without_retry_or_browser() -> None:
    fast_calls = browser_calls = 0

    async def fast_get(url: str, **kwargs):
        nonlocal fast_calls
        fast_calls += 1
        raise RuntimeError("SSL certificate problem: hostname mismatch")

    async def browser_get(url: str, **kwargs):
        nonlocal browser_calls
        browser_calls += 1
        return response(url=url)

    with pytest.raises(TlsCertificateFetchError, match="tls_certificate_error"):
        await adapter(fast_get, browser_get).fetch(
            "https://example.com/", starting_url="https://example.com/"
        )

    assert fast_calls == 2
    assert browser_calls == 0


@pytest.mark.asyncio
async def test_tls_hostname_mismatch_recovers_only_through_www_canonical_host() -> None:
    calls: list[str] = []

    async def fast_get(url: str, **kwargs):
        calls.append(url)
        if url == "https://www.example.com/":
            raise RuntimeError("SSL certificate problem: hostname mismatch")
        return response(url=url)

    async def browser_get(url: str, **kwargs):
        raise AssertionError("TLS recovery must not disable verification or use the browser")

    page = await adapter(fast_get, browser_get).fetch(
        "https://www.example.com/",
        starting_url="https://www.example.com/",
    )

    assert calls == ["https://www.example.com/", "https://example.com/"]
    assert page.url == "https://example.com/"


@pytest.mark.asyncio
async def test_adapter_cleanup_rejects_new_work() -> None:
    async def fast_get(url: str, **kwargs):
        return response(url=url)

    fetcher = adapter(fast_get)
    await fetcher.aclose()
    with pytest.raises(RuntimeError, match="closed"):
        await fetcher.fetch("https://example.com/", starting_url="https://example.com/")


@pytest.mark.asyncio
async def test_browser_timeout_is_bounded() -> None:
    async def fast_get(url: str, **kwargs):
        return response(url=url, status=403)

    async def browser_get(url: str, **kwargs):
        raise TimeoutError

    with pytest.raises(TransientFetchError, match="bounded"):
        await adapter(fast_get, browser_get).fetch(
            "https://example.com/", starting_url="https://example.com/"
        )
