"""Tests for persistence contracts and lifecycle rules."""

from itertools import pairwise

import pytest
from pydantic import ValidationError

from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    JobCreate,
    JobStatus,
    ZipProgress,
    ZipState,
    validate_candidate_transition,
    validate_job_transition,
)
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest


def test_job_create_requires_zip_state_for_exact_requested_zips() -> None:
    with pytest.raises(ValidationError, match="exactly the requested ZIP codes"):
        JobCreate(
            correlation_id="correlation-1",
            request_source=RequestSource.STRUCTURED_API,
            requested_total=10,
            business_types=[],
            exclusions=[],
            requested_zip_codes=["01234"],
            zip_state=ZipState({}),
        )


def test_persisted_job_request_reconstructs_scrape_request() -> None:
    job = JobCreate(
        correlation_id="correlation-1",
        request_source=RequestSource.SCHEDULE,
        requested_total=10,
        business_types=["restaurant", "coffee shop"],
        exclusions=["large chains", "law firms"],
        requested_zip_codes=["01234"],
        zip_state=ZipState({"01234": ZipProgress(zip_code="01234")}),
    )

    reconstructed = ScrapeRequest(
        zip_codes=job.requested_zip_codes,
        target_leads=job.requested_total,
        business_types=job.business_types,
        exclusions=job.exclusions,
    )

    assert reconstructed == ScrapeRequest(
        zip_codes=["01234"],
        target_leads=10,
        business_types=["restaurant", "coffee shop"],
        exclusions=["large chains", "law firms"],
    )


def test_zip_state_requires_key_to_match_nested_zip() -> None:
    with pytest.raises(ValidationError, match="keys must match"):
        ZipState({"01234": ZipProgress(zip_code="56789")})


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobStatus.PENDING, JobStatus.RUNNING),
        (JobStatus.RUNNING, JobStatus.COMPLETED),
        (JobStatus.RUNNING, JobStatus.PARTIALLY_COMPLETED),
        (JobStatus.RUNNING, JobStatus.FAILED),
        (JobStatus.RUNNING, JobStatus.CANCELLED),
    ],
)
def test_valid_job_transitions(current: JobStatus, target: JobStatus) -> None:
    validate_job_transition(current, target)


def test_terminal_job_state_rejects_transition() -> None:
    with pytest.raises(ValueError, match="invalid job transition"):
        validate_job_transition(JobStatus.COMPLETED, JobStatus.RUNNING)


def test_candidate_happy_path_transitions_are_valid() -> None:
    path = [
        CandidateStatus.DISCOVERED,
        CandidateStatus.FILTERED,
        CandidateStatus.CRAWLING,
        CandidateStatus.EMAIL_FOUND,
        CandidateStatus.VERIFYING,
        CandidateStatus.VERIFIED,
        CandidateStatus.RESERVED,
        CandidateStatus.PENDING_DELIVERY,
        CandidateStatus.DELIVERING,
        CandidateStatus.DELIVERED,
    ]

    for current, target in pairwise(path):
        validate_candidate_transition(current, target)


def test_candidate_cannot_leave_terminal_state() -> None:
    with pytest.raises(ValueError, match="invalid candidate transition"):
        validate_candidate_transition(CandidateStatus.REJECTED, CandidateStatus.CRAWLING)


def test_phase_seven_completion_transitions_are_valid() -> None:
    validate_candidate_transition(CandidateStatus.FILTERED, CandidateStatus.CRAWLING)
    validate_candidate_transition(CandidateStatus.CRAWLING, CandidateStatus.EMAIL_FOUND)
    validate_candidate_transition(CandidateStatus.CRAWLING, CandidateStatus.REJECTED)
    validate_candidate_transition(CandidateStatus.CRAWLING, CandidateStatus.FAILED)
