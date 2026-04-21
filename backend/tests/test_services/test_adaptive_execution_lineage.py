from datetime import datetime, timedelta
from uuid import uuid4

from app.services import adaptive_execution_lineage as lineage


def test_display_adapter_label_prefers_scope_key_for_skill_adapters():
    assert (
        lineage._display_adapter_label(
            "d2l-pack-8fff5968-98b4-460e-a357-e8c7ac1f9f07",
            scope_type="skill_adaptation_pack",
            scope_key="signal_search",
        )
        == "signal_search adapter"
    )


def test_display_adapter_label_uses_business_label_for_uuid_scopes():
    assert (
        lineage._display_adapter_label(
            "d2l-pack-8fff5968-98b4-460e-a357-e8c7ac1f9f07",
            scope_type="business_pattern_pack",
            scope_key=str(uuid4()),
        )
        == "Business pattern adapter"
    )


def test_display_adapter_label_hides_d2l_prefix_without_scope_context():
    assert (
        lineage._display_adapter_label("d2l-pack-8fff5968-98b4-460e-a357-e8c7ac1f9f07")
        == "adapter-8fff5968-98b4-460e-a357-e8c7ac1f9f07"
    )


def test_status_health_maps_success_warning_and_failure_states():
    assert lineage._status_health("active") == "ok"
    assert lineage._status_health("running") == "warn"
    assert lineage._status_health("failed") == "fail"
    assert lineage._status_health("unknown") == "neutral"


def test_duration_ms_returns_positive_elapsed_time():
    started_at = datetime(2026, 4, 18, 12, 0, 0)
    completed_at = started_at + timedelta(seconds=2, milliseconds=350)
    assert lineage._duration_ms(started_at, completed_at) == 2350


def test_duration_ms_requires_both_timestamps():
    started_at = datetime(2026, 4, 18, 12, 0, 0)
    assert lineage._duration_ms(started_at, None) is None
