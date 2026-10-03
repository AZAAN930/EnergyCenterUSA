"""Authenticated, fail-closed .NET prospect duplicate lookup."""

import hashlib
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from uuid import UUID

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field

from ecusa_lead_engine.delivery.auth import AuthenticationError, TokenProvider

logger = structlog.get_logger(__name__)


class DuplicateLookupUnavailable(RuntimeError):
    """Report a safe reason when authoritative uniqueness is unknown."""


class AuthoritativeEmailMatchType(StrEnum):
    """Safe match classifications returned by the combined .NET lookup."""

    EXISTING_PROSPECT = "existing_prospect"
    EMAIL_SUPPRESSED = "email_suppressed"


@dataclass(frozen=True, slots=True)
class AuthoritativeEmailLookup:
    """Classified matches from one bounded .NET request."""

    existing_emails: frozenset[str]
    suppressed_emails: frozenset[str]


class DuplicateLookupMatch(BaseModel):
    """One exact result from the bounded .NET lookup contract."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    normalized_email: str = Field(alias="normalizedEmail", min_length=3, max_length=320)
    exists: bool
    matched_rule: Literal["normalized_email"] | None = Field(
        alias="matchedRule",
        default=None,
    )
    match_types: list[AuthoritativeEmailMatchType] = Field(
        alias="matchTypes",
        default_factory=list,
    )


class DuplicateLookupResponse(BaseModel):
    """Strict response envelope returned by the .NET duplicate endpoint."""

    model_config = ConfigDict(extra="forbid")

    matches: list[DuplicateLookupMatch]


class DotNetProspectDuplicateClient:
    """Look up normalized emails without exposing prospect records."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        endpoint: str,
        token_provider: TokenProvider,
        max_batch_size: int,
    ) -> None:
        self._client = client
        self._endpoint = endpoint
        self._token_provider = token_provider
        self._max_batch_size = max_batch_size

    async def existing_emails(
        self,
        emails: Sequence[str],
        *,
        job_id: UUID | None = None,
        candidate_id: UUID | None = None,
        zip_code: str = "",
        company_id: UUID | None = None,
    ) -> frozenset[str]:
        """Retain the original safe API while treating either block as existing."""
        matches = await self.lookup_email_matches(
            emails,
            job_id=job_id,
            candidate_id=candidate_id,
            zip_code=zip_code,
            company_id=company_id,
        )
        return matches.existing_emails | matches.suppressed_emails

    async def lookup_email_matches(
        self,
        emails: Sequence[str],
        *,
        job_id: UUID | None = None,
        candidate_id: UUID | None = None,
        zip_code: str = "",
        company_id: UUID | None = None,
    ) -> AuthoritativeEmailLookup:
        requested = tuple(dict.fromkeys(emails))
        if not requested:
            return AuthoritativeEmailLookup(frozenset(), frozenset())
        if len(requested) > self._max_batch_size:
            raise ValueError("duplicate lookup batch exceeds configured maximum")

        started = time.perf_counter()
        self._log_started(job_id, candidate_id, zip_code)
        try:
            token = await self._token_provider.access_token()
        except AuthenticationError as exc:
            self._log_failed(job_id, candidate_id, zip_code, exc, started)
            raise DuplicateLookupUnavailable(exc.reason) from exc

        response: httpx.Response | None = None
        try:
            for auth_attempt in range(2):
                self._log_request(job_id, candidate_id, requested)
                response = await self._client.post(
                    self._endpoint,
                    json={"emails": list(requested)},
                    headers={
                        "Authorization": f"Bearer {token}",
                        **({"X-Company-Id": str(company_id)} if company_id is not None else {}),
                    },
                )
                if response.status_code != 401 or auth_attempt == 1:
                    break
                await self._token_provider.invalidate(token)
                token = await self._token_provider.access_token()

            assert response is not None
            if response.status_code != 200:
                raise DuplicateLookupUnavailable(f"lookup_http_{response.status_code}")
            parsed = DuplicateLookupResponse.model_validate(response.json())

            by_email = {item.normalized_email: item for item in parsed.matches}
            if len(by_email) != len(parsed.matches) or set(by_email) != set(requested):
                raise DuplicateLookupUnavailable("incomplete_lookup_response")
            if any(
                item.exists and item.matched_rule != "normalized_email" for item in parsed.matches
            ):
                raise DuplicateLookupUnavailable("invalid_lookup_match_rule")
            for item in parsed.matches:
                if item.match_types and item.exists != bool(item.match_types):
                    raise DuplicateLookupUnavailable("inconsistent_lookup_match_types")
            existing = frozenset(
                item.normalized_email
                for item in parsed.matches
                if AuthoritativeEmailMatchType.EXISTING_PROSPECT in item.match_types
                or (item.exists and not item.match_types)
            )
            suppressed = frozenset(
                item.normalized_email
                for item in parsed.matches
                if AuthoritativeEmailMatchType.EMAIL_SUPPRESSED in item.match_types
            )
        except AuthenticationError as exc:
            self._log_failed(job_id, candidate_id, zip_code, exc, started)
            raise DuplicateLookupUnavailable(exc.reason) from exc
        except httpx.TransportError as exc:
            self._log_failed(job_id, candidate_id, zip_code, exc, started)
            raise DuplicateLookupUnavailable(type(exc).__name__) from exc
        except ValueError as exc:
            self._log_failed(job_id, candidate_id, zip_code, exc, started)
            raise DuplicateLookupUnavailable("invalid_lookup_response") from exc
        except Exception as exc:
            self._log_failed(job_id, candidate_id, zip_code, exc, started)
            raise
        self._log_completed(
            job_id,
            candidate_id,
            zip_code,
            duplicate_found=bool(existing or suppressed),
            http_status=response.status_code,
            duration_ms=(time.perf_counter() - started) * 1_000,
        )
        return AuthoritativeEmailLookup(existing, suppressed)

    @staticmethod
    def _log_request(
        job_id: UUID | None,
        candidate_id: UUID | None,
        requested: tuple[str, ...],
    ) -> None:
        with suppress(Exception):
            logger.info(
                "DOTNET_DUPLICATE_REQUEST",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                email_count=len(requested),
                emails=[
                    f"sha256:{hashlib.sha256(email.strip().casefold().encode()).hexdigest()[:12]}"
                    for email in requested
                ],
                batch_mode=len(requested) > 1,
            )

    @staticmethod
    def _log_started(
        job_id: UUID | None,
        candidate_id: UUID | None,
        zip_code: str,
    ) -> None:
        with suppress(Exception):
            logger.info(
                "DOTNET_DUPLICATE_CHECK_STARTED",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                zip_code=zip_code,
            )

    @staticmethod
    def _log_completed(
        job_id: UUID | None,
        candidate_id: UUID | None,
        zip_code: str,
        *,
        duplicate_found: bool,
        http_status: int,
        duration_ms: float,
    ) -> None:
        with suppress(Exception):
            logger.info(
                "DOTNET_DUPLICATE_CHECK_COMPLETED",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                zip_code=zip_code,
                duplicate_found=duplicate_found,
                http_status=http_status,
                dotnet_duplicate_ms=duration_ms,
            )
            logger.info(
                "DOTNET_DUPLICATE_TIMING",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                zip_code=zip_code,
                duration_ms=duration_ms,
                page=None,
                outcome="duplicate" if duplicate_found else "unique",
                http_status=http_status,
            )

    @staticmethod
    def _log_failed(
        job_id: UUID | None,
        candidate_id: UUID | None,
        zip_code: str,
        error: Exception,
        started: float,
    ) -> None:
        with suppress(Exception):
            logger.warning(
                "DOTNET_DUPLICATE_CHECK_FAILED",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                error_type=type(error).__name__,
                duration_ms=(time.perf_counter() - started) * 1_000,
            )
            logger.info(
                "DOTNET_DUPLICATE_TIMING",
                job_id=str(job_id) if job_id is not None else "",
                candidate_id=str(candidate_id) if candidate_id is not None else "",
                zip_code=zip_code,
                duration_ms=(time.perf_counter() - started) * 1_000,
                page=None,
                outcome=f"failed:{type(error).__name__}",
            )
