"""Sanitized website crawl failures."""


class CrawlError(RuntimeError):
    """Base failure that excludes response bodies and sensitive headers."""


class UnsafeUrlError(CrawlError):
    pass


class PermanentFetchError(CrawlError):
    pass


class HostResolutionError(CrawlError):
    """The hostname could not be resolved during the mandatory SSRF preflight."""


class HttpStatusFetchError(PermanentFetchError):
    """A final non-retryable HTTP response with no response-body exposure."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"non-retryable HTTP status {status_code}")
        self.status_code = status_code


class TransientFetchError(CrawlError):
    pass


class BrowserFallbackExhaustedError(TransientFetchError):
    """A bounded DynamicFetcher attempt already ran and must not be repeated."""

    def __init__(self, reason: str, duration_ms: float) -> None:
        super().__init__("bounded Scrapling browser fallback failed")
        self.reason = reason
        self.duration_ms = duration_ms


class TlsCertificateFetchError(PermanentFetchError):
    """Deterministic certificate verification failure; never eligible for browser fallback."""


class ResponseTooLargeError(PermanentFetchError):
    pass
