"""Explicit one-candidate Phase 10 delivery smoke tool; dry-run is the default."""

import argparse
import asyncio
import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
from sqlalchemy import select

from ecusa_lead_engine.core.config import Settings, get_settings
from ecusa_lead_engine.db.models import Candidate, Job
from ecusa_lead_engine.db.session import create_engine, create_session_factory
from ecusa_lead_engine.delivery.auth import DotNetTokenProvider
from ecusa_lead_engine.delivery.client import DotNetProspectClient
from ecusa_lead_engine.delivery.mapping import (
    JsonValue,
    ProspectMappingError,
    ProspectPayloadMapper,
)
from ecusa_lead_engine.models.persistence import (
    CandidateCreate,
    CandidateStatus,
    CatchAllStatus,
    DeliveryStatus,
    DnsMailStatus,
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
    JobCreate,
    JobStatus,
    ReservationStatus,
    SmtpStatus,
    ZipProgress,
    ZipState,
)
from ecusa_lead_engine.models.requests import RequestSource
from ecusa_lead_engine.repositories.candidates import (
    CandidateRepository,
    delivery_database_datetime,
)
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.services.delivery import CandidateDeliveryService


class Output(Protocol):
    def __call__(self, value: str) -> object: ...


SMOKE_EMAIL_PREFIX = "phase10-delivery-smoke+"
SMOKE_ZIP = "43001"
SMOKE_JOB_PREFIX = "phase10-delivery-smoke-"
SMOKE_PROVIDER = "phase10_delivery_smoke"
ZERO_UUID = UUID(int=0)


def smoke_email(job_id: UUID) -> str:
    return f"{SMOKE_EMAIL_PREFIX}{job_id.hex}@example.com"


def smoke_email_candidate(email: str) -> EmailCandidateRecord:
    return EmailCandidateRecord(
        email=email,
        normalized_email=email,
        source_url="https://example.com/contact",
        source_type="controlled_smoke_seed",
        same_domain=True,
        score=100,
        first_seen_order=0,
        occurrences=1,
    )


def smoke_verification_evidence(email: str, now: datetime) -> EmailVerificationRecord:
    return EmailVerificationRecord(
        email=email,
        normalized_email=email,
        classification=EmailClassification.VERIFIED,
        syntax_valid=True,
        dns_status=DnsMailStatus.MX,
        mx_hosts_checked=["controlled-smoke.invalid"],
        smtp_attempted=True,
        smtp_status=SmtpStatus.ACCEPTED,
        smtp_code=250,
        catch_all_status=CatchAllStatus.NOT_CATCH_ALL,
        reason_codes=["controlled_smoke_seed"],
        verified_at=now,
    )


def smoke_job_values(
    company_id: UUID = ZERO_UUID,
    owner_user_id: UUID = ZERO_UUID,
) -> JobCreate:
    return JobCreate(
        company_id=company_id,
        correlation_id=f"{SMOKE_JOB_PREFIX}{uuid4()}",
        owner_user_id=owner_user_id,
        request_source=RequestSource.STRUCTURED_API,
        requested_total=1,
        business_types=["Phase 10 Delivery Smoke Business"],
        exclusions=[],
        requested_zip_codes=[SMOKE_ZIP],
        zip_state=ZipState({SMOKE_ZIP: ZipProgress(zip_code=SMOKE_ZIP)}),
    )


def smoke_candidate_values(
    job_id: UUID,
    email: str,
    company_id: UUID = ZERO_UUID,
    owner_user_id: UUID = ZERO_UUID,
) -> CandidateCreate:
    marker = job_id.hex[:8]
    return CandidateCreate(
        company_id=company_id,
        owner_user_id=owner_user_id,
        job_id=job_id,
        discovery_provider=SMOKE_PROVIDER,
        provider_place_id=f"{SMOKE_PROVIDER}-{uuid4()}",
        business_name=f"ECUSA Phase 10 Delivery Smoke Test {marker}",
        normalized_business_name=f"ecusa phase 10 delivery smoke test {marker}",
        address=f"1 Controlled Smoke Test Way Unit {marker}, Columbus, OH 43001",
        normalized_address=f"1 controlled smoke test way unit {marker} columbus oh 43001",
        zip_code=SMOKE_ZIP,
        website="https://example.com",
        domain="example.com",
        category="Phase 10 Delivery Smoke Test",
        discovered_email_candidates=[smoke_email_candidate(email)],
        email_verification_evidence=[],
    )


def delivery_ineligibility_reasons(candidate: Candidate, now: datetime) -> list[str]:
    """Apply the production claim prerequisites without changing candidate state."""
    reasons: list[str] = []
    if candidate.reservation_state != ReservationStatus.RESERVED.value:
        reasons.append("not_reserved")
    if candidate.email_classification != EmailClassification.VERIFIED.value:
        reasons.append("email_not_verified")
    if not candidate.final_verified_email:
        reasons.append("missing_verified_email")
    if candidate.delivery_idempotency_key is None:
        reasons.append("missing_delivery_idempotency_key")
    if candidate.processing_state not in {
        CandidateStatus.PENDING_DELIVERY.value,
        CandidateStatus.RETRY.value,
    }:
        reasons.append("processing_state_not_deliverable")
    if candidate.delivery_state not in {
        DeliveryStatus.PENDING.value,
        DeliveryStatus.RETRY.value,
    }:
        reasons.append("delivery_state_not_deliverable")
    due_at = candidate.next_delivery_attempt_at
    if due_at is not None and due_at > delivery_database_datetime(now):
        reasons.append("retry_not_due")
    return reasons


def sanitized_target_url(base_url: str, endpoint: str) -> str:
    """Join the configured endpoint while removing any accidental URL user information."""
    target = urlsplit(urljoin(f"{base_url.rstrip('/')}/", endpoint.lstrip("/")))
    hostname = target.hostname or ""
    port = f":{target.port}" if target.port is not None else ""
    return urlunsplit((target.scheme, f"{hostname}{port}", target.path, target.query, ""))


def print_dry_run(
    candidate: Candidate,
    mapper: ProspectPayloadMapper,
    target_url: str,
    *,
    now: datetime,
    output: Output = print,
) -> tuple[bool, Mapping[str, JsonValue] | None]:
    """Inspect and map one candidate without constructing auth or HTTP clients."""
    reasons = delivery_ineligibility_reasons(candidate, now)
    payload: Mapping[str, JsonValue] | None = None
    try:
        payload = mapper.build(candidate)
    except ProspectMappingError as exc:
        reasons.append(str(exc))
    eligible = not reasons
    output(f"candidate_id={candidate.id}")
    output(f"job_id={candidate.job_id}")
    output(f"delivery_state={candidate.delivery_state}")
    output(f"eligible={'yes' if eligible else 'no'}")
    if reasons:
        output(f"ineligible_reasons={','.join(reasons)}")
    output(f"target_url={target_url}")
    if payload is not None:
        output(f"prospect_dto={json.dumps(payload, sort_keys=True)}")
    return eligible, payload


def confirm_live_delivery(reader: Callable[[str], str] = input) -> bool:
    answer = reader("This will create a real prospect in .NET. Type DELIVER to continue: ")
    return answer == "DELIVER"


def require_configuration(settings: Settings, *, live: bool) -> None:
    if not settings.sql_server_configured:
        raise RuntimeError("complete ECUSA_SQL_SERVER_* settings are required")
    if settings.dotnet_base_url is None:
        raise RuntimeError("ECUSA_DOTNET_BASE_URL is required")
    if live and not settings.delivery_enabled:
        raise RuntimeError("live smoke requires ECUSA_DELIVERY_ENABLED=true")
    if live and settings.dotnet_auth_identifier is None:
        raise RuntimeError("live smoke requires ECUSA_DOTNET_AUTH_IDENTIFIER")
    if live and settings.dotnet_auth_password is None:
        raise RuntimeError("live smoke requires ECUSA_DOTNET_AUTH_PASSWORD")


def require_database_configuration(settings: Settings) -> None:
    if not settings.sql_server_configured:
        raise RuntimeError("complete ECUSA_SQL_SERVER_* settings are required")


def print_seed_identity(candidate: Candidate, *, output: Output = print) -> None:
    output(f"candidate_id={candidate.id}")
    output(f"job_id={candidate.job_id}")
    output(f"test_email={candidate.final_verified_email}")


async def create_test_candidate() -> int:
    """Create one typed smoke job and advance one typed candidate through reservation."""
    settings = get_settings()
    require_database_configuration(settings)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    now = datetime.now(UTC)
    try:
        async with session_factory.begin() as session:
            identity = (
                await session.execute(
                    select(Job.company_id, Job.owner_user_id)
                    .where(Job.company_id != UUID(int=0))
                    .order_by(Job.created_at.desc())
                    .limit(1)
                )
            ).one_or_none()
            if identity is None:
                raise RuntimeError("a valid tenant job is required to seed delivery smoke data")
            job = await JobRepository(session).create(smoke_job_values(*identity))
            await JobRepository(session).update_state(job.id, JobStatus.RUNNING)
            repository = CandidateRepository(session)
            test_email = smoke_email(job.id)
            candidate = await repository.create(
                smoke_candidate_values(job.id, test_email, *identity)
            )
            if not await repository.record_filter_decision(
                candidate.id,
                target=CandidateStatus.FILTERED,
            ):
                raise RuntimeError("smoke candidate filter transition failed")
            if not await repository.claim_for_crawl(candidate.id):
                raise RuntimeError("smoke candidate crawl claim failed")
            email_candidate = smoke_email_candidate(test_email)
            if not await repository.complete_crawl(
                candidate.id,
                target=CandidateStatus.EMAIL_FOUND,
                email_candidates=[email_candidate],
            ):
                raise RuntimeError("smoke candidate crawl completion failed")
            if not await repository.claim_for_verification(candidate.id):
                raise RuntimeError("smoke candidate verification claim failed")
            await repository.record_verified(
                candidate.id,
                final_verified_email=test_email,
                normalized_email=test_email,
                evidence=[smoke_verification_evidence(test_email, now)],
            )
            if not await repository.reserve(candidate.id):
                raise RuntimeError("smoke candidate reservation failed")
            seeded = await repository.require(candidate.id)
            seeded_job = await JobRepository(session).require(job.id)
            if (
                seeded.processing_state != CandidateStatus.PENDING_DELIVERY.value
                or seeded.email_classification != EmailClassification.VERIFIED.value
                or seeded.reservation_state != ReservationStatus.RESERVED.value
                or seeded.delivery_state != DeliveryStatus.PENDING.value
                or seeded.delivery_idempotency_key is None
                or seeded_job.requested_total != 1
                or seeded_job.verified_count != 1
                or seeded_job.reserved_count != 1
            ):
                raise RuntimeError("smoke seed did not reach the required durable state")
        print_seed_identity(seeded)
        return 0
    finally:
        await engine.dispose()


async def delete_test_candidate(candidate_id: UUID) -> int:
    """Delete only a candidate and job carrying the controlled smoke markers."""
    settings = get_settings()
    require_database_configuration(settings)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory.begin() as session:
            candidate = await CandidateRepository(session).require(candidate_id)
            job = await JobRepository(session).require(candidate.job_id)
            if (
                candidate.discovery_provider != SMOKE_PROVIDER
                or not job.correlation_id.startswith(SMOKE_JOB_PREFIX)
                or candidate.final_verified_email is None
                or not candidate.final_verified_email.startswith(SMOKE_EMAIL_PREFIX)
                or not candidate.final_verified_email.endswith("@example.com")
            ):
                raise RuntimeError("refusing to delete a candidate not created by this smoke tool")
            await session.delete(candidate)
            await session.flush()
            await session.delete(job)
        print_seed_identity(candidate)
        return 0
    finally:
        await engine.dispose()


async def run_delivery(candidate_id: UUID, *, live: bool) -> int:
    settings = get_settings()
    require_configuration(settings, live=live)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    mapper = ProspectPayloadMapper()
    now = datetime.now(UTC)
    try:
        async with session_factory() as begin_session:
            candidate = await CandidateRepository(begin_session).require(candidate_id)
        eligible, _ = print_dry_run(
            candidate,
            mapper,
            sanitized_target_url(
                settings.dotnet_base_url,
                settings.dotnet_prospect_endpoint,
            ),
            now=now,
        )
        if not live:
            print("mode=dry-run; no login or prospect request was performed")
            return 0 if eligible else 2
        if not eligible:
            print("live delivery refused: candidate is not eligible")
            return 2
        if not confirm_live_delivery():
            print("live delivery aborted")
            return 3

        async with session_factory.begin() as session:
            claimed = await CandidateRepository(session).claim_delivery_by_id(candidate_id, now)
        if claimed is None:
            print("live delivery refused: candidate eligibility changed before claim")
            return 2

        async with httpx.AsyncClient(
            base_url=settings.dotnet_base_url,
            timeout=settings.dotnet_request_timeout_seconds,
        ) as http_client:
            token_provider = DotNetTokenProvider(
                http_client,
                login_endpoint=settings.dotnet_auth_login_endpoint,
                identifier=settings.dotnet_auth_identifier,
                password=settings.dotnet_auth_password.get_secret_value(),
            )
            client = DotNetProspectClient(
                http_client,
                prospect_endpoint=settings.dotnet_prospect_endpoint,
                token_provider=token_provider,
            )
            service = CandidateDeliveryService(
                session_factory,
                client,
                mapper,
                max_attempts=settings.delivery_max_attempts,
                backoff_base_seconds=settings.delivery_backoff_base_seconds,
                backoff_max_seconds=settings.delivery_backoff_max_seconds,
                jitter_ratio=settings.delivery_backoff_jitter_ratio,
            )
            result = await service.deliver_claimed(claimed)

        async with session_factory() as session:
            final_candidate = await CandidateRepository(session).require(candidate_id)
        print(f"http_disposition={result.disposition.value}")
        print(f"http_status={result.http_status}")
        print(f"final_delivery_state={final_candidate.delivery_state}")
        print("prospect_id=not_returned_by_delivery_result")
        print("prospect_display_id=not_returned_by_delivery_result")
        return 0 if result.http_status is not None and 200 <= result.http_status < 300 else 1
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--candidate-id", type=UUID)
    operation.add_argument("--create-test-candidate", action="store_true")
    operation.add_argument("--delete-test-candidate", type=UUID)
    parser.add_argument("--live", action="store_true")
    arguments = parser.parse_args()
    if arguments.live and arguments.candidate_id is None:
        parser.error("--live requires --candidate-id")
    if arguments.create_test_candidate:
        result = asyncio.run(create_test_candidate())
    elif arguments.delete_test_candidate is not None:
        result = asyncio.run(delete_test_candidate(arguments.delete_test_candidate))
    else:
        assert arguments.candidate_id is not None
        result = asyncio.run(run_delivery(arguments.candidate_id, live=arguments.live))
    raise SystemExit(result)


if __name__ == "__main__":
    main()
