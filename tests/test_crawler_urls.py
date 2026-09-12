"""Tests for deterministic URL handling and SSRF rejection."""

import pytest

from ecusa_lead_engine.crawling.errors import HostResolutionError, UnsafeUrlError
from ecusa_lead_engine.crawling.urls import (
    is_crawlable_page_url,
    normalize_url,
    same_site,
    validate_public_url,
)


async def public_resolver(host: str) -> set[str]:
    return {"93.184.216.34"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fc00::1]/",
        "ftp://example.com/file",
        "https://user:secret@example.com/",
    ],
)
async def test_unsafe_targets_are_rejected(url: str) -> None:
    with pytest.raises(UnsafeUrlError):
        await validate_public_url(url, public_resolver)


@pytest.mark.asyncio
async def test_dns_resolved_private_address_is_rejected() -> None:
    async def private_resolver(host: str) -> set[str]:
        return {"192.168.1.2"}

    with pytest.raises(UnsafeUrlError):
        await validate_public_url("https://example.com", private_resolver)


@pytest.mark.asyncio
async def test_dns_lookup_failure_becomes_sanitized_crawl_failure() -> None:
    async def failed_resolver(host: str) -> set[str]:
        raise OSError("raw resolver detail must not escape")

    with pytest.raises(HostResolutionError, match="hostname could not be resolved") as caught:
        await validate_public_url("https://missing.example", failed_resolver)

    assert isinstance(caught.value.__cause__, OSError)
    assert "raw resolver detail" not in str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/attachment/logo",
        "https://example.com/category/news",
        "https://example.com/tag/heating",
        "https://example.com/author/editor",
        "https://example.com/feed/",
        "https://example.com/page/2",
        "https://example.com/logo-company",
        "https://example.com/reference-sources",
        "https://example.com/attachment-sitemap",
    ],
)
def test_obvious_selected_page_noise_is_not_crawlable(url: str) -> None:
    assert is_crawlable_page_url(url) is False


@pytest.mark.parametrize(
    "path",
    [
        "contact",
        "about",
        "team",
        "staff",
        "location",
        "locations",
        "quote",
        "estimate",
        "support",
        "customer-service",
        "company",
        "commercial-hvac",
    ],
)
def test_high_value_business_pages_remain_crawlable(path: str) -> None:
    assert is_crawlable_page_url(f"https://example.com/{path}") is True


def test_normalization_resolves_relative_deduplicates_fragments_and_tracking() -> None:
    assert normalize_url("/contact?utm_source=x#team", "https://Example.com/about") == (
        "https://example.com/contact"
    )


def test_normalization_deduplicates_safe_trailing_slash_variants() -> None:
    assert normalize_url("https://example.com/contact/") == "https://example.com/contact"


@pytest.mark.parametrize("extension", ["webp", "jpg", "pdf"])
def test_live_log_asset_extensions_are_not_crawlable(extension: str) -> None:
    assert not is_crawlable_page_url(f"https://example.com/gallery/item.{extension}")


@pytest.mark.parametrize(
    "path",
    ["/privacy", "/terms", "/wp-json/posts", "/cdn-cgi/challenge"],
)
def test_low_value_system_paths_are_not_crawlable(path: str) -> None:
    assert not is_crawlable_page_url(f"https://example.com{path}")


def test_www_is_same_site_but_external_host_is_not() -> None:
    assert same_site("https://www.example.com/contact", "https://example.com/")
    assert not same_site("https://booking.example.net/", "https://example.com/")
