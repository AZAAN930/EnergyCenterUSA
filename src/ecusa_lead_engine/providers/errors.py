"""Sanitized discovery-provider failures."""


class DiscoveryProviderError(RuntimeError):
    """Base error that never includes provider credentials or request headers."""


class TransientDiscoveryProviderError(DiscoveryProviderError):
    """A provider failure that remained transient after bounded retries."""


class PermanentDiscoveryProviderError(DiscoveryProviderError):
    """A provider failure that must not be retried blindly."""
