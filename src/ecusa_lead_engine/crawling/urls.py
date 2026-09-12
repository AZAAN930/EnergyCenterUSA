"""URL normalization, same-site enforcement, and SSRF protection."""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from ecusa_lead_engine.crawling.errors import HostResolutionError, UnsafeUrlError

Resolver = Callable[[str], Awaitable[set[str]]]
TRACKING_PARAMETERS = {"fbclid", "gclid", "mc_cid", "mc_eid"}
NON_HTML_EXTENSIONS = frozenset(
    {
        ".avi",
        ".css",
        ".doc",
        ".docx",
        ".eot",
        ".gif",
        ".ico",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".mjs",
        ".mov",
        ".mp3",
        ".mp4",
        ".pdf",
        ".png",
        ".ppt",
        ".pptx",
        ".rar",
        ".svg",
        ".ttf",
        ".webm",
        ".webp",
        ".woff",
        ".woff2",
        ".xls",
        ".xlsx",
        ".xml",
        ".zip",
    }
)
BLOCKED_PATH_PARTS = frozenset(
    {
        "account",
        "cart",
        "category",
        "cdn-cgi",
        "checkout",
        "cookie",
        "feed",
        "feeds",
        "login",
        "page",
        "privacy",
        "register",
        "tag",
        "terms",
        "wp-admin",
        "wp-content",
        "wp-includes",
        "wp-json",
        "author",
        "attachment",
    }
)
NOISY_LEAF_MARKERS = (
    "attachment-sitemap",
    "author-sitemap",
    "category-sitemap",
    "image-sitemap",
    "post_tag-sitemap",
    "sitemap_index",
    "sitemap-index",
    "source",
    "sources",
    "references",
)


async def resolve_host(hostname: str) -> set[str]:
    records = await asyncio.get_running_loop().getaddrinfo(
        hostname,
        None,
        family=socket.AF_UNSPEC,
        type=socket.SOCK_STREAM,
    )
    return {record[4][0] for record in records}


def is_public_address(value: str) -> bool:
    address = ipaddress.ip_address(value)
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


async def validate_public_url(
    url: str,
    resolver: Resolver = resolve_host,
    *,
    preserve_path: bool = False,
) -> str:
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError("invalid website URL") from exc
    if parsed.scheme.casefold() not in {"http", "https"} or not hostname:
        raise UnsafeUrlError("only absolute HTTP URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("website URL credentials are forbidden")
    if hostname.casefold().rstrip(".") == "localhost":
        raise UnsafeUrlError("localhost is forbidden")
    try:
        addresses = {hostname} if ipaddress.ip_address(hostname) else set()
    except ValueError:
        try:
            addresses = await resolver(hostname)
        except (OSError, TimeoutError) as exc:
            raise HostResolutionError("website hostname could not be resolved") from exc
    if not addresses or any(not is_public_address(value) for value in addresses):
        raise UnsafeUrlError("website hostname did not resolve exclusively to public addresses")
    netloc = hostname.casefold().rstrip(".")
    if ":" in netloc:
        netloc = f"[{netloc}]"
    if port is not None:
        netloc = f"{netloc}:{port}"
    normalized = normalize_url(
        urlunsplit((parsed.scheme.casefold(), netloc, parsed.path, parsed.query, ""))
    )
    if preserve_path and parsed.path.endswith("/") and parsed.path != "/":
        normalized_parts = urlsplit(normalized)
        normalized = urlunsplit(
            (
                normalized_parts.scheme,
                normalized_parts.netloc,
                f"{normalized_parts.path}/",
                normalized_parts.query,
                "",
            )
        )
    return normalized


def normalize_url(url: str, base_url: str | None = None) -> str:
    try:
        parsed = urlsplit(urljoin(base_url, url) if base_url else url)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError("invalid URL") from exc
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        raise UnsafeUrlError("non-HTTP link")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("URL credentials are forbidden")
    host = parsed.hostname.casefold().rstrip(".")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key.casefold() not in TRACKING_PARAMETERS and not key.casefold().startswith("utm_")
        ],
        doseq=True,
    )
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.casefold(), netloc, path, query, ""))


def is_crawlable_page_url(url: str) -> bool:
    """Reject obvious assets and low-value system paths before network I/O."""
    parsed = urlsplit(url)
    path = parsed.path.casefold()
    leaf = path.rsplit("/", 1)[-1]
    if any(leaf.endswith(extension) for extension in NON_HTML_EXTENSIONS):
        return False
    if any(marker in leaf for marker in NOISY_LEAF_MARKERS):
        return False
    if leaf.startswith(("logo-", "image-", "img-")):
        return False
    if leaf.isdigit():
        return False
    path_parts = {part for part in path.split("/") if part}
    return not bool(path_parts & BLOCKED_PATH_PARTS)


def site_host(hostname: str) -> str:
    return hostname.casefold().rstrip(".").removeprefix("www.")


def same_site(url: str, starting_url: str) -> bool:
    target = urlsplit(url).hostname
    origin = urlsplit(starting_url).hostname
    return bool(target and origin and site_host(target) == site_host(origin))


def same_business_host(url: str, starting_url: str) -> bool:
    """Match the n8n host/subdomain-equivalence rule used for crawl candidates."""
    target = urlsplit(url).hostname
    origin = urlsplit(starting_url).hostname
    if not target or not origin:
        return False
    left = site_host(target)
    right = site_host(origin)
    return left == right or left.endswith(f".{right}") or right.endswith(f".{left}")
