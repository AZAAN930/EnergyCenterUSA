"""Static coverage for required first-lead latency metrics."""

from pathlib import Path


def test_all_required_critical_path_timing_metrics_are_declared() -> None:
    source = Path("src/ecusa_lead_engine/core/metrics.py").read_text()
    names = {
        "discovery_to_filter_ms",
        "filter_duration_ms",
        "filter_to_homepage_ms",
        "homepage_fetch_ms",
        "homepage_to_verification_ms",
        "verification_ms",
        "verified_to_reservation_ms",
        "reservation_to_delivery_ms",
        "time_to_first_verified_ms",
        "time_to_first_delivered_ms",
    }

    for name in names:
        assert f'"ecusa_lead_engine_{name}"' in source


def test_stage_metrics_are_observed_at_their_own_boundaries() -> None:
    sources = "".join(
        Path(path).read_text()
        for path in (
            "src/ecusa_lead_engine/services/filtering.py",
            "src/ecusa_lead_engine/services/crawling.py",
            "src/ecusa_lead_engine/verification/verifier.py",
            "src/ecusa_lead_engine/services/coordinator.py",
            "src/ecusa_lead_engine/services/delivery.py",
        )
    )

    for metric in (
        "DISCOVERY_TO_FILTER_MS.observe",
        "FILTER_DURATION_MS.observe",
        "FILTER_TO_HOMEPAGE_MS.observe",
        "HOMEPAGE_FETCH_MS.observe",
        "HOMEPAGE_TO_VERIFICATION_MS.observe",
        "VERIFICATION_MS.observe",
        "VERIFIED_TO_RESERVATION_MS.observe",
        "RESERVATION_TO_DELIVERY_MS.observe",
        "TIME_TO_FIRST_VERIFIED_MS.observe",
        "TIME_TO_FIRST_DELIVERED_MS.observe",
    ):
        assert metric in sources
