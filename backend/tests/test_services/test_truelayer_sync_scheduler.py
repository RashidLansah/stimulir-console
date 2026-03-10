from __future__ import annotations

from datetime import datetime, timedelta

from app.services.truelayer_sync_scheduler import _is_due_for_sync, _sync_interval_for_frequency


def test_sync_interval_for_frequency_normalizes_manual_and_known_values():
    assert _sync_interval_for_frequency(None) is None
    assert _sync_interval_for_frequency("manual") is None
    assert _sync_interval_for_frequency(" weekly ") == timedelta(days=7)
    assert _sync_interval_for_frequency("twice_weekly") == timedelta(days=3, hours=12)


def test_is_due_for_sync_requires_non_manual_frequency():
    now = datetime(2026, 3, 9, 12, 0, 0)

    assert _is_due_for_sync("manual", last_sync_at=None, now=now) is False
    assert _is_due_for_sync(None, last_sync_at=None, now=now) is False


def test_is_due_for_sync_respects_last_sync_timestamp():
    now = datetime(2026, 3, 9, 12, 0, 0)

    assert _is_due_for_sync("weekly", last_sync_at=None, now=now) is True
    assert _is_due_for_sync("weekly", last_sync_at=now - timedelta(days=8), now=now) is True
    assert _is_due_for_sync("weekly", last_sync_at=now - timedelta(days=6), now=now) is False
    assert _is_due_for_sync("twice_weekly", last_sync_at=now - timedelta(days=4), now=now) is True
    assert _is_due_for_sync("twice_weekly", last_sync_at=now - timedelta(days=2), now=now) is False
