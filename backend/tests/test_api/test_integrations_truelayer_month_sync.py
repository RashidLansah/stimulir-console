from datetime import date, datetime

from app.api.v1 import integrations
from app.models.open_banking import OpenBankingConnection


def _open_banking_connection() -> OpenBankingConnection:
    row = OpenBankingConnection()
    row.metadata_json = {}
    return row


def test_coerce_truelayer_month_range_accepts_valid_month_key():
    assert integrations._coerce_truelayer_month_range("2026-02") == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )


def test_coerce_truelayer_month_range_rejects_invalid_month_key():
    assert integrations._coerce_truelayer_month_range("2026-2") is None
    assert integrations._coerce_truelayer_month_range("2026-13") is None
    assert integrations._coerce_truelayer_month_range("not-a-month") is None


def test_compute_truelayer_sync_windows_splits_month_window():
    open_banking = _open_banking_connection()
    windows = integrations._compute_truelayer_sync_windows(
        open_banking,
        now=datetime(2026, 3, 9, 12, 0, 0),
        since=date(2026, 2, 1),
        until=date(2026, 2, 28),
    )
    assert windows == [
        (date(2026, 2, 1), date(2026, 2, 7)),
        (date(2026, 2, 8), date(2026, 2, 14)),
        (date(2026, 2, 15), date(2026, 2, 21)),
        (date(2026, 2, 22), date(2026, 2, 28)),
    ]


def test_compute_truelayer_sync_windows_caps_until_at_today():
    open_banking = _open_banking_connection()
    windows = integrations._compute_truelayer_sync_windows(
        open_banking,
        now=datetime(2026, 3, 9, 12, 0, 0),
        since=date(2026, 3, 1),
        until=date(2026, 3, 31),
    )
    assert windows == [
        (date(2026, 3, 1), date(2026, 3, 7)),
        (date(2026, 3, 8), date(2026, 3, 9)),
    ]


def test_compute_truelayer_sync_windows_returns_empty_for_future_month():
    open_banking = _open_banking_connection()
    windows = integrations._compute_truelayer_sync_windows(
        open_banking,
        now=datetime(2026, 3, 9, 12, 0, 0),
        since=date(2026, 4, 1),
        until=date(2026, 4, 30),
    )
    assert windows == []

