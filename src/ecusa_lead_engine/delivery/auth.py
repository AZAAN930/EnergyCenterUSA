"""In-memory authentication for the ECUSA .NET API."""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field

logger = structlog.get_logger(__name__)


class TokenProvider(Protocol):
    async def access_token(self) -> str: ...

    async def invalidate(self, token: str) -> None: ...


class AuthenticationError(RuntimeError):
    """Sanitized authentication failure with retry classification."""

    def __init__(self, reason: str, *, retryable: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


class LoginResponse(BaseModel):
    """Fields needed from the backend login response."""

    model_config = ConfigDict(extra="ignore")

    access_token: str = Field(alias="accessToken", min_length=1)
    expires_at: datetime | None = Field(alias="expiresAt", default=None)


class DotNetTokenProvider:
    """Authenticate once, cache the JWT, and re-authenticate after invalidation."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        login_endpoint: str,
        identifier: str,
        password: str,
        worker_key: str | None = None,
        expiry_safety_seconds: float = 30.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client
        self._login_endpoint = login_endpoint
        self._identifier = identifier
        self._password = password
        self._worker_key = worker_key
        self._token: str | None = None
        self._expires_at: datetime | None = None
        self._refresh_reason: str | None = None
        self._expiry_safety = timedelta(seconds=expiry_safety_seconds)
        self._now = now or (lambda: datetime.now(UTC))
        self._lock = asyncio.Lock()

    async def access_token(self) -> str:
        reason = self._refresh_needed()
        if reason is None:
            logger.debug("DOTNET_AUTH_TOKEN_REUSED")
            assert self._token is not None
            return self._token
        async with self._lock:
            reason = self._refresh_needed()
            if reason is None:
                logger.debug("DOTNET_AUTH_TOKEN_REUSED")
                assert self._token is not None
                return self._token
            started = time.perf_counter()
            logger.info("DOTNET_AUTH_LOGIN_STARTED", reason=reason)
            response = await self._login()
            self._token = response.access_token
            self._expires_at = self._normalized_expiry(response.expires_at)
            self._refresh_reason = None
            duration_ms = (time.perf_counter() - started) * 1_000
            logger.info(
                "DOTNET_AUTH_LOGIN_SUCCESS",
                reason=reason,
                duration_ms=duration_ms,
            )
            if reason != "missing_token":
                logger.info(
                    "DOTNET_AUTH_TOKEN_REFRESHED",
                    reason=reason,
                    duration_ms=duration_ms,
                )
            return self._token

    async def invalidate(self, token: str) -> None:
        async with self._lock:
            if self._token == token:
                self._token = None
                self._expires_at = None
                self._refresh_reason = "unauthorized_401"

    def _refresh_needed(self) -> str | None:
        if self._token is None:
            return self._refresh_reason or "missing_token"
        if self._expires_at is None:
            return None
        now = self._now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        if now >= self._expires_at:
            return "expired"
        if now >= self._expires_at - self._expiry_safety:
            return "near_expiry"
        return None

    @staticmethod
    def _normalized_expiry(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    async def _login(self) -> LoginResponse:
        try:
            response = await self._client.post(
                self._login_endpoint,
                json={"identifier": self._identifier, "password": self._password},
                headers={"X-Worker-Key": self._worker_key} if self._worker_key else None,
            )
        except httpx.TransportError as exc:
            raise AuthenticationError(type(exc).__name__, retryable=True) from exc
        if response.status_code >= 500 or response.status_code in {408, 429}:
            raise AuthenticationError(f"login_http_{response.status_code}", retryable=True)
        if response.status_code >= 400:
            raise AuthenticationError(f"login_http_{response.status_code}", retryable=False)
        try:
            return LoginResponse.model_validate(response.json())
        except ValueError as exc:
            raise AuthenticationError("invalid_login_response", retryable=False) from exc
