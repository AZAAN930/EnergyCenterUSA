"""Safety contract for the controlled Phase 11B one-job smoke tool."""

from pathlib import Path
from uuid import UUID

from scripts.job_smoke import build_parser, confirm_live

JOB_ID = "00000000-0000-0000-0000-000000000011"


def test_smoke_defaults_to_dry_run() -> None:
    arguments = build_parser().parse_args(["--job-id", JOB_ID])

    assert arguments.job_id == UUID(JOB_ID)
    assert arguments.live is False


def test_live_smoke_requires_exact_confirmation() -> None:
    assert confirm_live(lambda prompt: "RUN JOB") is True
    assert confirm_live(lambda prompt: "run job") is False
    assert confirm_live(lambda prompt: "yes") is False


def test_live_smoke_claims_only_the_requested_job() -> None:
    source = Path("scripts/job_smoke.py").read_text()

    assert "claim_by_id(" in source
    assert "claim_next(" not in source
    assert "--job-id" in source


def test_live_smoke_reuses_production_coordinator() -> None:
    source = Path("scripts/job_smoke.py").read_text()

    assert "application.state.job_coordinator" in source
    assert "coordinator.run_pass(job_id)" in source
    assert "SerperMapsProvider(" not in source


def test_smoke_never_starts_a_background_worker() -> None:
    source = Path("scripts/job_smoke.py").read_text()

    assert ".job_worker.run(" not in source
    assert ".delivery_worker.run(" not in source
