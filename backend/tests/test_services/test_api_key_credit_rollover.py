"""Tests for ``app.services.api_key_credit_rollover``.

The rollover is cosmetic — the on-the-fly SUM in
``quota_guard.check_api_key_credit_limit`` is the source of truth — so
the only contract to verify is:
- Keys whose ``credit_period_start`` is older than the latest period
  boundary get advanced.
- Keys already inside the current period are left alone.
- Revoked keys and unlimited keys are not scanned at all (handled by the
  SELECT WHERE clause).
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.api_key_credit_rollover import rollover_credit_periods


class _ListScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _ListResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return _ListScalars(self._rows)


def _fake_db_returning(rows):
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult(rows))
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    return db


def _fake_key(*, reset_period: str, credit_period_start: datetime | None):
    return SimpleNamespace(
        id=uuid4(),
        credit_limit_pence=10_000,
        credit_limit_reset_period=reset_period,
        credit_period_start=credit_period_start,
        revoked_at=None,
    )


@pytest.mark.asyncio
async def test_rollover_advances_stale_monthly_key():
    # Last month's start → stale; rollover should bump to this month's start.
    last_month_start = datetime(2026, 4, 1, tzinfo=timezone.utc)
    key = _fake_key(reset_period="monthly", credit_period_start=last_month_start)
    db = _fake_db_returning([key])

    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    result = await rollover_credit_periods(db, now=now)

    assert result.scanned == 1
    assert result.advanced == 1
    assert key.credit_period_start == datetime(2026, 5, 1, tzinfo=timezone.utc)
    db.commit.assert_awaited()


@pytest.mark.asyncio
async def test_rollover_skips_fresh_key():
    # credit_period_start is already at this month's boundary → no change.
    this_month_start = datetime(2026, 5, 1, tzinfo=timezone.utc)
    key = _fake_key(reset_period="monthly", credit_period_start=this_month_start)
    db = _fake_db_returning([key])

    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    result = await rollover_credit_periods(db, now=now)

    assert result.scanned == 1
    assert result.advanced == 0
    assert result.skipped == 1
    assert key.credit_period_start == this_month_start
    # No commits when nothing changed.
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_rollover_advances_weekly_key():
    # 2026-05-04 was a Monday; 2026-05-21 is a Thursday → most-recent
    # Monday is 2026-05-18.
    two_weeks_ago = datetime(2026, 5, 4, tzinfo=timezone.utc)
    key = _fake_key(reset_period="weekly", credit_period_start=two_weeks_ago)
    db = _fake_db_returning([key])

    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    result = await rollover_credit_periods(db, now=now)

    assert result.advanced == 1
    assert key.credit_period_start == datetime(2026, 5, 18, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_rollover_advances_daily_key():
    yesterday = datetime(2026, 5, 20, 0, 0, 0, tzinfo=timezone.utc)
    key = _fake_key(reset_period="daily", credit_period_start=yesterday)
    db = _fake_db_returning([key])

    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    result = await rollover_credit_periods(db, now=now)

    assert result.advanced == 1
    assert key.credit_period_start == datetime(2026, 5, 21, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_rollover_handles_null_period_start():
    """If credit_period_start is NULL (e.g., set via direct DB tooling),
    rollover should populate it with the current period's boundary."""
    key = _fake_key(reset_period="monthly", credit_period_start=None)
    db = _fake_db_returning([key])

    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=timezone.utc)
    result = await rollover_credit_periods(db, now=now)

    assert result.advanced == 1
    assert key.credit_period_start == datetime(2026, 5, 1, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_rollover_with_no_rows_is_noop():
    db = _fake_db_returning([])
    result = await rollover_credit_periods(db)

    assert result.scanned == 0
    assert result.advanced == 0
    assert result.skipped == 0
    db.commit.assert_not_called()
