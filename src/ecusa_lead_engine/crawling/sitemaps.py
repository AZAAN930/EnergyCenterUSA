"""Legacy-n8n-compatible top and one-level child sitemap discovery."""

import asyncio
import html
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from lxml import etree

from ecusa_lead_engine.crawling.errors import UnsafeUrlError
from ecusa_lead_engine.crawling.fetcher import WebsiteFetchAdapter
from ecusa_lead_engine.crawling.urls import (
    is_crawlable_page_url,
    normalize_url,
    same_business_host,
)

LOC_PATTERN = re.compile(
    r"<(?:[A-Za-z0-9_.-]+:)?loc\b[^>]*>(.*?)</(?:[A-Za-z0-9_.-]+:)?loc\s*>",
    re.I | re.S,
)


@dataclass(frozen=True, slots=True)
class SitemapResult:
    sitemap_pages: tuple[str, ...] = ()
    child_pages: tuple[str, ...] = ()

    @property
    def pages(self) -> list[str]:
        return list(dict.fromkeys((*self.sitemap_pages, *self.child_pages)))


class SitemapDiscovery:
    def __init__(
        self,
        fetcher: WebsiteFetchAdapter,
        *,
        max_files: int,
        max_urls: int,
        max_depth: int,
    ) -> None:
        self._fetcher = fetcher
        self._max_files = max_files
        self._max_urls = max_urls
        self._max_depth = max_depth

    async def discover(self, starting_url: str, declared: tuple[str, ...]) -> list[str]:
        """Compatibility result preserving top-page then child-page insertion order."""
        return (await self.discover_parts(starting_url, declared)).pages

    async def discover_parts(
        self,
        starting_url: str,
        declared: tuple[str, ...],
    ) -> SitemapResult:
        parsed = urlsplit(starting_url)
        fallbacks = (
            urlunsplit((parsed.scheme, parsed.netloc, "/sitemap.xml", "", "")),
            urlunsplit((parsed.scheme, parsed.netloc, "/sitemap_index.xml", "", "")),
        )
        top_urls = list(dict.fromkeys(declared))[: self._max_files] if declared else list(fallbacks)
        top_documents = await self._fetch_batch(top_urls, starting_url)
        sitemap_pages: list[str] = []
        child_sitemaps: list[str] = []
        for _, body in top_documents:
            kind, locations = _parse_sitemap(body)
            target = sitemap_pages if kind == "urlset" else child_sitemaps
            if kind in {"urlset", "sitemapindex"}:
                target.extend(locations)

        remaining_files = max(0, self._max_files - len(top_documents))
        child_urls = _valid_urls(
            child_sitemaps,
            starting_url,
            crawlable=False,
            limit=remaining_files,
        )
        child_documents = await self._fetch_batch(child_urls, starting_url)
        child_pages: list[str] = []
        for _, body in child_documents:
            kind, locations = _parse_sitemap(body)
            if kind == "urlset":
                child_pages.extend(locations)

        top = _valid_urls(
            sitemap_pages,
            starting_url,
            crawlable=True,
            limit=self._max_urls,
        )
        remaining_urls = max(0, self._max_urls - len(top))
        children = _valid_urls(
            child_pages,
            starting_url,
            crawlable=True,
            limit=remaining_urls,
        )
        return SitemapResult(tuple(top), tuple(children))

    async def _fetch_batch(
        self,
        urls: list[str],
        starting_url: str,
    ) -> list[tuple[str, bytes]]:
        results: list[tuple[str, bytes]] = []
        for offset in range(0, len(urls), 3):
            batch = urls[offset : offset + 3]
            fetched = await asyncio.gather(
                *(
                    self._fetcher.fetch(
                        url,
                        starting_url=starting_url,
                        metadata=True,
                    )
                    for url in batch
                ),
                return_exceptions=True,
            )
            for url, page in zip(batch, fetched, strict=True):
                if isinstance(page, BaseException):
                    continue
                results.append((url, page.body))
        return results


def _parse_sitemap(body: bytes) -> tuple[str | None, list[str]]:
    decoded = html.unescape(body.decode("utf-8", errors="replace"))
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        root = etree.fromstring(decoded.encode(), parser=parser)
        kind = root.tag.rsplit("}", 1)[-1].casefold()
        locations = [
            value.strip() for value in root.xpath("//*[local-name()='loc']/text()") if value.strip()
        ]
    except etree.XMLSyntaxError:
        lowered = decoded.casefold()
        if "<urlset" in lowered:
            kind = "urlset"
        elif "<sitemapindex" in lowered:
            kind = "sitemapindex"
        else:
            return None, []
        locations = [html.unescape(value).strip() for value in LOC_PATTERN.findall(decoded)]
    return kind, locations


def _valid_urls(
    values: list[str],
    starting_url: str,
    *,
    crawlable: bool,
    limit: int,
) -> list[str]:
    if limit <= 0:
        return []
    urls: list[str] = []
    for value in values:
        try:
            normalized = normalize_url(value, starting_url)
        except UnsafeUrlError:
            continue
        if not same_business_host(normalized, starting_url):
            continue
        if crawlable and not is_crawlable_page_url(normalized):
            continue
        if normalized not in urls:
            urls.append(normalized)
            if len(urls) >= limit:
                break
    return urls
