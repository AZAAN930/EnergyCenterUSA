"""Safety contract for the one-time active-job cancellation utility."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from scripts.cancel_jobs import CONFIRMATION, confirm_all, print_active

from ecusa_lead_engine.models.persistence import JobStatus


def test_all_active_requires_exact_confirmation() -> None:
    assert confirm_all(lambda prompt: CONFIRMATION) is True
    assert confirm_all(lambda prompt: "yes") is False


def test_preview_prints_counts_and_every_job_id(capsys) -> None:
    pending = SimpleNamespace(id=uuid4(), status=JobStatus.PENDING.value)
    running = SimpleNamespace(id=uuid4(), status=JobStatus.RUNNING.value)

    print_active([pending, running])

    output = capsys.readouterr().out
    assert "pending_jobs=1" in output
    assert "running_jobs=1" in output
    assert str(pending.id) in output
    assert str(running.id) in output


def test_script_reuses_service_and_has_no_delete_or_raw_sql() -> None:
    source = Path("scripts/cancel_jobs.py").read_text()
    assert "JobCancellationService" in source
    assert ".cancel(" in source
    assert "DELETE " not in source.upper()
    assert "text(" not in source
    assert "JobStatus.COMPLETED" not in source
    assert "JobStatus.PARTIALLY_COMPLETED" not in source
    assert "JobStatus.FAILED" not in source
