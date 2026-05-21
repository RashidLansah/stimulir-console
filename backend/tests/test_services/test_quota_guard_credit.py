"""Unit tests for the per-API-key credit limit check (engcmpt003).

Covers:
- credit_limit_pence is None → allowed, no headers
- 5_000 used of 10_000 → allowed, remaining=5_000 header
- 10_001 used of 10_000 → blocked, key_credit_exhausted
- Daily / weekly / monthly window math (clock mocked).
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from app.services import quota_guard


TEST_BP_ID = UUID("22222222-2222-2222-2222-222222222222")


def _fake_api_key(
    *,
    api_key_id: UUID | None = None,
    credit_limit_pence: int | None = None,
    credit_limit_reset_period: str | None = None,
    credit_period_start: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=api_key_id or uuid4(),
        business_profile_id=TEST_BP_ID,
        credit_limit_pence=credit_limit_pence,
        credit_limit_reset_period=credit_limit_reset_period,
        credit_period_start=credit_period_start,
        revoked_at=None,
        expires_at=None,
    )


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _fake_db(spend_gbp: Decimal) -> AsyncMock:
    """Returns a DB stub whose execute() always yields a scalar equal to
    ``spend_gbp`` — mimics ``SUM(cost_gbp)``.
    """
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ScalarResult(spend_gbp))
    return db


# ---------------------------------------------------------------------------
# check_api_key_credit_limit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_credit_limit_returns_allowed_with_no_headers():
    api_key = _fake_api_key(credit_limit_pence=None)
    db = _fake_db(Decimal("0"))
    result = await quota_guard.check_api_key_credit_limit(db, api_key=api_key)
    assert result.allowed is True
    assert result.credit_limit_pence is None
    assert result.credit_used_pence == 0
    assert result.headers == {}
    # SUM was never queried — short-circuit before the DB call.
    db.execute.assert_not_called()


@pytest.mark.asyncio
async def test_credit_limit_under_budget_returns_allowed():
    api_key = _fake_api_key(
        credit_limit_pence=10_000,
        credit_limit_reset_period="monthly",
        credit_period_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    # 50 GBP = 5_000 pence used of 10_000.
    db = _fake_db(Decimal("50.00"))
    result = await quota_guard.check_api_key_credit_limit(db, api_key=api_key)
    assert result.allowed is True
    assert result.credit_limit_pence == 10_000
    assert result.credit_used_pence == 5_000
    assert result.headers["X-Hybrie-Key-Credit-Limit-Pence"] == "10000"
    assert result.headers["X-Hybrie-Key-Credit-Used-Pence"] == "5000"
    assert result.headers["X-Hybrie-Key-Credit-Remaining-Pence"] == "5000"
    # Monthly window — period-reset ISO is populated.
    assert result.headers["X-Hybrie-Key-Credit-Period-Reset"]


@pytest.mark.asyncio
async def test_credit_limit_at_or_below_limit_still_allowed():
    """Exactly at the limit — boundary case. Spec says block when used > limit."""
    api_key = _fake_api_key(
        credit_limit_pence=10_000,
        credit_limit_reset_period="monthly",
    )
    db = _fake_db(Decimal("100.00"))  # 10_000 pence
    result = await quota_guard.check_api_key_credit_limit(db, api_key=api_key)
    assert result.allowed is True
    assert result.credit_used_pence == 10_000
    assert result.headers["X-Hybrie-Key-Credit-Remaining-Pence"] == "0"


@pytest.mark.asyncio
async def test_credit_limit_over_budget_blocks():
    api_key = _fake_api_key(
        credit_limit_pence=10_000,
        credit_limit_reset_period="monthly",
    )
    db = _fake_db(Decimal("100.01"))  # 10_001 pence — one pence over.
    result = await quota_guard.check_api_key_credit_limit(db, api_key=api_key)
    assert result.allowed is False
    assert result.block_reason == "key_credit_exhausted"
    assert result.credit_used_pence == 10_001
    assert result.credit_limit_pence == 10_000
    assert "10001p of 10000p" in result.message
    # Headers still surfaced so the client can adapt.
    assert result.headers["X-Hybrie-Key-Credit-Limit-Pence"] == "10000"
    assert result.headers["X-Hybrie-Key-Credit-Remaining-Pence"] == "0"


@pytest.mark.asyncio
async def test_lifetime_budget_omits_period_reset():
    """reset_period is None → no upcoming boundary; header value is empty."""
    api_key = _fake_api_key(
        credit_limit_pence=10_000,
        credit_limit_reset_period=None,
        credit_period_start=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db = _fake_db(Decimal("0"))
    result = await quota_guard.check_api_key_credit_limit(db, api_key=api_key)
    assert result.allowed is True
    assert result.headers["X-Hybrie-Key-Credit-Period-Reset"] == ""


# ---------------------------------------------------------------------------
# credit_period_bounds — window math
# ---------------------------------------------------------------------------


def test_daily_window_starts_at_midnight_utc():
    now = datetime(2026, 5, 21, 13, 47, 0, tzinfo=timezone.utc)
    start, end = quota_guard.credit_period_bounds("daily", now=now)
    assert start == datetime(2026, 5, 21, 0, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 5, 22, 0, 0, 0, tzinfo=timezone.utc)


def test_weekly_window_starts_on_most_recent_monday():
    # 2026-05-21 is a Thursday (weekday() == 3). Monday is 2026-05-18.
    now = datetime(2026, 5, 21, 9, 12, 34, tzinfo=timezone.utc)
    assert now.weekday() == 3, "test calendar assumption changed"
    start, end = quota_guard.credit_period_bounds("weekly", now=now)
    assert start == datetime(2026, 5, 18, 0, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 5, 25, 0, 0, 0, tzinfo=timezone.utc)


def test_weekly_window_on_a_monday_anchors_at_that_day():
    # 2026-05-18 is a Monday.
    now = datetime(2026, 5, 18, 0, 30, 0, tzinfo=timezone.utc)
    assert now.weekday() == 0, "test calendar assumption changed"
    start, end = quota_guard.credit_period_bounds("weekly", now=now)
    assert start == datetime(2026, 5, 18, 0, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 5, 25, 0, 0, 0, tzinfo=timezone.utc)


def test_monthly_window_anchors_at_first_of_month():
    now = datetime(2026, 5, 21, 23, 59, 59, tzinfo=timezone.utc)
    start, end = quota_guard.credit_period_bounds("monthly", now=now)
    assert start == datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 6, 1, 0, 0, 0, tzinfo=timezone.utc)


def test_monthly_window_rolls_over_year():
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    start, end = quota_guard.credit_period_bounds("monthly", now=now)
    assert start == datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def test_lifetime_window_returns_anchor_and_none_end():
    anchor = datetime(2026, 1, 15, tzinfo=timezone.utc)
    start, end = quota_guard.credit_period_bounds(
        None,
        credit_period_start=anchor,
        now=datetime(2026, 5, 21, tzinfo=timezone.utc),
    )
    assert start == anchor
    assert end is None


def test_lifetime_window_without_anchor_starts_from_forever():
    start, end = quota_guard.credit_period_bounds(None, credit_period_start=None)
    assert start is None
    assert end is None


# ---------------------------------------------------------------------------
# check_workspace_and_key — chaining helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chaining_returns_workspace_block_first(monkeypatch):
    """If the workspace check blocks, the per-key check is never reached."""
    blocked_workspace = quota_guard.QuotaResult(
        allowed=False,
        mtd_requests=50,
        limit=50,
        quota_used_pct=100.0,
        headers={"X-Hybrie-Mode": "byok"},
        block_reason="free_tier_exhausted",
        message="block",
    )
    monkeypatch.setattr(quota_guard, "check_quota", AsyncMock(return_value=blocked_workspace))
    # Should never be called.
    key_check = AsyncMock()
    monkeypatch.setattr(quota_guard, "check_api_key_credit_limit", key_check)

    api_key = _fake_api_key()
    db = AsyncMock()
    result = await quota_guard.check_workspace_and_key(db, api_key=api_key, mode="byok")

    assert result is blocked_workspace
    key_check.assert_not_called()


@pytest.mark.asyncio
async def test_chaining_merges_headers_on_pass(monkeypatch):
    """Workspace passes + per-key passes → merged headers on workspace result."""
    workspace_pass = quota_guard.QuotaResult(
        allowed=True,
        mtd_requests=5,
        limit=50,
        quota_used_pct=10.0,
        headers={"X-Hybrie-Mode": "byok", "X-RateLimit-Limit-Requests": "50"},
    )
    monkeypatch.setattr(quota_guard, "check_quota", AsyncMock(return_value=workspace_pass))
    key_pass = quota_guard.CreditResult(
        allowed=True,
        credit_limit_pence=10_000,
        credit_used_pence=2_500,
        headers={
            "X-Hybrie-Key-Credit-Limit-Pence": "10000",
            "X-Hybrie-Key-Credit-Used-Pence": "2500",
        },
    )
    monkeypatch.setattr(quota_guard, "check_api_key_credit_limit", AsyncMock(return_value=key_pass))

    api_key = _fake_api_key(credit_limit_pence=10_000)
    db = AsyncMock()
    result = await quota_guard.check_workspace_and_key(db, api_key=api_key, mode="byok")

    assert result is workspace_pass
    assert result.allowed is True
    assert result.headers["X-Hybrie-Mode"] == "byok"
    assert result.headers["X-Hybrie-Key-Credit-Limit-Pence"] == "10000"
    assert result.headers["X-Hybrie-Key-Credit-Used-Pence"] == "2500"


@pytest.mark.asyncio
async def test_chaining_returns_credit_block_with_merged_headers(monkeypatch):
    """Workspace passes but per-key blocks → credit result wins, headers merged."""
    workspace_pass = quota_guard.QuotaResult(
        allowed=True,
        mtd_requests=5,
        limit=50,
        quota_used_pct=10.0,
        headers={"X-Hybrie-Mode": "byok"},
    )
    monkeypatch.setattr(quota_guard, "check_quota", AsyncMock(return_value=workspace_pass))
    key_block = quota_guard.CreditResult(
        allowed=False,
        credit_limit_pence=10_000,
        credit_used_pence=10_001,
        block_reason="key_credit_exhausted",
        message="over",
        headers={"X-Hybrie-Key-Credit-Limit-Pence": "10000"},
    )
    monkeypatch.setattr(quota_guard, "check_api_key_credit_limit", AsyncMock(return_value=key_block))

    api_key = _fake_api_key(credit_limit_pence=10_000)
    db = AsyncMock()
    result = await quota_guard.check_workspace_and_key(db, api_key=api_key, mode="byok")

    assert result is key_block
    assert result.allowed is False
    assert result.block_reason == "key_credit_exhausted"
    # Headers from both surfaces are present.
    assert result.headers["X-Hybrie-Mode"] == "byok"
    assert result.headers["X-Hybrie-Key-Credit-Limit-Pence"] == "10000"
