from __future__ import annotations

from datetime import datetime, timedelta

from app.services import truelayer_consent_scheduler


def test_matching_reminder_key_prioritizes_nearest_trigger():
    now = datetime(2026, 3, 9, 12, 0, 0)

    assert truelayer_consent_scheduler._matching_reminder_key(now - timedelta(minutes=1), now=now) == "expired"
    assert truelayer_consent_scheduler._matching_reminder_key(now + timedelta(hours=20), now=now) == "1_day"
    assert truelayer_consent_scheduler._matching_reminder_key(now + timedelta(days=2, hours=20), now=now) == "3_day"
    assert truelayer_consent_scheduler._matching_reminder_key(now + timedelta(days=13, hours=20), now=now) == "14_day"
    assert truelayer_consent_scheduler._matching_reminder_key(now + timedelta(days=20), now=now) is None


def test_reminder_thresholds_parse_and_sort(monkeypatch):
    monkeypatch.setattr(truelayer_consent_scheduler.settings, "TRUELAYER_CONSENT_REMINDER_DAYS", "3, 14 1 junk 7", raising=False)
    assert truelayer_consent_scheduler._reminder_thresholds() == [14, 7, 3, 1]
