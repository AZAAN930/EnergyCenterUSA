"""Normalized website-fetch contract shared by crawl orchestration and Scrapling."""

from enum import StrEnum
from typing import Protocol

from ecusa_lead_engine.models.crawling import FetchedPage

HTML_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "text/plain",
}
SITEMAP_TYPES = {
    *HTML_TYPES,
    "application/xml",
    "text/xml",
}
BROWSER_HEADERS = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}


class FetchResourceKind(StrEnum):
    HTML = "html"
    ROBOTS = "robots"
    SITEMAP = "sitemap"


class WebsiteFetchAdapter(Protocol):
    """Normalized fetch contract consumed by crawler orchestration and metadata loaders."""

    async def fetch(
        self,
        url: str,
        *,
        starting_url: str,
        metadata: bool = False,
        resource_kind: FetchResourceKind = FetchResourceKind.HTML,
    ) -> FetchedPage: ...

    async def aclose(self) -> None: ...


def _looks_textual(body: bytes, *, metadata: bool) -> bool:
    prefix = body[:256].lstrip().casefold()
    if metadata:
        return prefix.startswith((b"<?xml", b"<urlset", b"<sitemapindex"))
    return prefix.startswith((b"<!doctype html", b"<html"))
