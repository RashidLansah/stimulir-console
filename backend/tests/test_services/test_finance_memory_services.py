from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.models.autonomy import HeartbeatCheckStatus, HeartbeatRunStatus
from app.models.daily_memory import DailyNoteSeverity
from app.services.autonomy_heartbeat_service import (
    AutonomyHeartbeatService,
    FinanceHeartbeatSnapshot,
    build_finance_heartbeat_checks,
    build_finance_heartbeat_summary,
)
from app.services.daily_notes_service import (
    FinanceDailyNoteSnapshot,
    build_finance_daily_note_entries,
    build_finance_daily_note_summary,
)


def test_build_finance_daily_note_summary_and_entries_surface_blockers():
    snapshot = FinanceDailyNoteSnapshot(
        pending_approvals=3,
        stale_bookkeeping_tasks=1,
        needs_context_tasks=2,
        open_drift_items=1,
        posted_today=4,
        rejected_today=1,
        heartbeat_alerts=2,
    )

    summary = build_finance_daily_note_summary(snapshot)
    entries = build_finance_daily_note_entries(snapshot)

    assert "3 approvals pending" in summary
    assert any(entry.entry_type == "approval" for entry in entries)
    assert any(entry.severity == DailyNoteSeverity.ACTION_NEEDED.value for entry in entries)
    assert any(entry.entry_type == "heartbeat" for entry in entries)


def test_build_finance_heartbeat_checks_marks_close_blockers_and_warnings():
    snapshot = FinanceHeartbeatSnapshot(
        pending_approvals=2,
        stale_bookkeeping_tasks=1,
        needs_context_queue=0,
        stale_source_streams=1,
        open_drift_items=0,
        stale_knowledge_snapshots=1,
    )

    checks = build_finance_heartbeat_checks(snapshot)
    summary = build_finance_heartbeat_summary(checks)

    close_blocker = next(check for check in checks if check.check_type == "close_blockers")
    assert close_blocker.status == HeartbeatCheckStatus.ACTION_NEEDED.value
    assert "action-needed" in summary
    assert any(check.check_type == "source_freshness" and check.status == HeartbeatCheckStatus.WARN.value for check in checks)


@pytest.mark.asyncio
async def test_run_finance_heartbeat_creates_run_and_refreshes_daily_note(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()

    service = AutonomyHeartbeatService(db)
    snapshot = FinanceHeartbeatSnapshot(
        pending_approvals=1,
        stale_bookkeeping_tasks=0,
        needs_context_queue=1,
        stale_source_streams=0,
        open_drift_items=0,
        stale_knowledge_snapshots=0,
    )

    monkeypatch.setattr(service, "_load_snapshot", AsyncMock(return_value=snapshot))
    enqueue_mock = AsyncMock()
    monkeypatch.setattr("app.services.autonomy_heartbeat_service.enqueue_memory_projection", enqueue_mock)

    refresh_mock = AsyncMock()
    monkeypatch.setattr(
        "app.services.autonomy_heartbeat_service.DailyNotesService",
        lambda _db: SimpleNamespace(refresh_finance_daily_note=refresh_mock),
    )

    run = await service.run_finance_heartbeat(business_profile_id=uuid4(), reason="manual")

    assert run.status == HeartbeatRunStatus.COMPLETED.value
    assert run.summary is not None
    assert db.add.call_count >= 2
    assert enqueue_mock.await_count >= 2
    refresh_mock.assert_awaited_once()
