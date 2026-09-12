"""Repository-specific consistency errors."""


class ConcurrentStateChangeError(RuntimeError):
    """Raised when persisted state changed after it was read."""


class RecordNotFoundError(LookupError):
    """Raised when a requested scraper-owned record does not exist."""


class JobCancellationConflictError(RuntimeError):
    """Raised when an already-terminal job cannot be rewritten as cancelled."""
