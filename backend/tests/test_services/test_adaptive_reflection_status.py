from __future__ import annotations

import os
from datetime import datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import adaptive_reflection_status as status_service


def test_failed_job_retry_payload_marks_expired_jobs():
    created_at = datetime(2026, 4, 17, 6, 36, 21)
    latest_failed_job = SimpleNamespace(
        id="job-1",
        scope_type="skill_adaptation_pack",
        scope_key="signal_search",
        base_skill_id="signal_search",
        status="failed",
        trigger_kind="reflection",
        created_at=created_at,
        started_at=created_at + timedelta(minutes=1),
        completed_at=created_at + timedelta(minutes=5),
        error_message="boom",
    )

    payload = status_service._failed_job_retry_payload(
        latest_failed_job=latest_failed_job,
        failed_retryable_count=0,
        failed_expired_count=1,
        now=created_at + timedelta(hours=48),
    )

    assert payload["retry_expired"] is True
    assert payload["retryable_count"] == 0
    assert payload["expired_count"] == 1
    assert payload["hours_remaining"] == 0.0
    assert payload["retry_expires_at"] == (created_at + timedelta(hours=24)).isoformat()


def test_failed_job_retry_payload_marks_retryable_jobs():
    created_at = datetime(2026, 4, 24, 7, 0, 0)
    latest_failed_job = SimpleNamespace(
        id="job-2",
        scope_type="skill_adaptation_pack",
        scope_key="system:adaptive-loop-probe",
        base_skill_id="system:adaptive-loop-probe",
        status="failed",
        trigger_kind="reflection",
        created_at=created_at,
        started_at=created_at + timedelta(minutes=1),
        completed_at=created_at + timedelta(minutes=4),
        error_message="boom",
    )

    payload = status_service._failed_job_retry_payload(
        latest_failed_job=latest_failed_job,
        failed_retryable_count=1,
        failed_expired_count=0,
        now=created_at + timedelta(hours=2),
    )

    assert payload["retry_expired"] is False
    assert payload["retryable_count"] == 1
    assert payload["expired_count"] == 0
    assert payload["hours_remaining"] == 22.0
    assert payload["latest_failed"]["base_skill_id"] == "system:adaptive-loop-probe"


def test_hard_failure_blocker_surfaces_missing_native_checkpoint():
    job = SimpleNamespace(
        error_message="HybrIE POST /v1/d2l/internalize failed: native adapter checkpoint is not configured",
    )

    blocker = status_service._hard_failure_blocker(job)

    assert blocker == "Adaptive Compute peer is admitted, but its native adapter checkpoint is not configured."


def test_hard_failure_blocker_suppressed_while_active_job_present():
    job = SimpleNamespace(
        error_message="HybrIE POST /v1/d2l/internalize failed: native adapter checkpoint is not configured",
    )

    blocker = status_service._hard_failure_blocker(job, active_job_present=True)

    assert blocker is None


def test_peer_connectivity_blocker_surfaces_unreachable_admitted_peer():
    blocker = status_service._peer_connectivity_blocker(
        peer_selected=True,
        direct_peer_reachable=False,
    )

    assert blocker == "Adaptive Compute peer is admitted, but its HybrIE inference API is unreachable."


def test_peer_connectivity_blocker_suppressed_while_active_job_present():
    blocker = status_service._peer_connectivity_blocker(
        peer_selected=True,
        direct_peer_reachable=False,
        active_job_present=True,
    )

    assert blocker is None


def test_status_and_blocker_ready_message_mentions_adapter_sweep():
    status, blocker = status_service._status_and_blocker(
        dispatcher_enabled=True,
        adaptive_compute_ready=True,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        pending_reflections=0,
        pending_skill_executions=0,
        degraded_count=2,
        queued_jobs=0,
        running_jobs=0,
        total_signals=10,
    )

    assert status == "ready"
    assert blocker == "Degraded skills are detected; automatic retry is waiting for the next adapter sweep."
