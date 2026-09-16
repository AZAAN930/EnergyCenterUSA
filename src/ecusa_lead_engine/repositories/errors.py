"""Repository-specific consistency errors."""


class ConcurrentStateChangeError(RuntimeError):
    """Raised when persisted state changed after it was read."""


class RecordNotFoundError(LookupError):
    """Raised when a requested scraper-owned record does not exist."""


class JobCancellationConflictError(RuntimeError):
    """Raised when an already-terminal job cannot be rewritten as cancelled."""


class DailyProspectLimitExceededError(RuntimeError):
    """Raised before job creation when a user has no daily capacity left."""

    def __init__(self, *, limit: int, used: int, reserved: int, requested: int) -> None:
        self.limit = limit
        self.used = used
        self.reserved = reserved
        self.requested = requested
        self.remaining = max(0, limit - used - reserved)
        message = (
            f"Your daily prospect limit of {limit} has been reached. "
            "Try again after midnight UTC."
            if self.remaining == 0
            else f"You have {self.remaining} prospects remaining today. "
            f"Request {self.remaining} or fewer."
        )
        super().__init__(message)
