"""Tests for ``app.services.quota_guard``.

The guard is the gate that decides whether an inference request can
proceed; it sits in front of the proxy handler. Tests pin the policy
matrix from the module docstring:

1. No active License → enforce free_tier_daily_requests against today
2. Active License with no monthly quota → unlimited (no headers limit)
3. Active License with quota: three zones (under / overage / blocked)
4. Mode mismatch is a soft warning header — never blocks

The session is mocked with AsyncMock so we don't need a live Postgres;
``_load_active_license`` and ``_count_requests`` use ``db.execute(...)``
under the hood, so we configure the mock's return value per-call via a
side_effect list.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services import quota_guard


# ── Fixtures ──────────────────────────────────────────────────────────


def _mock_db_with_calls(*results):
    """Build an AsyncMock DB session whose ``execute`` returns each
    canned result in sequence.

    Each ``result`` should be a ``SimpleNamespace`` with the methods the
    real ``Result`` exposes: ``scalar_one_or_none`` or ``scalar_one``.
    """
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=list(results))
    return db


def _execute_result_scalar_one_or_none(value):
    """Mimic ``Result.scalar_one_or_none`` returning ``value``."""
    return SimpleNamespace(scalar_one_or_none=lambda: value)


def _execute_result_scalar(value):
    """Mimic ``Result.scalar_one_or_none`` returning a count int. The
    guard calls ``.scalar_one_or_none()`` on the count query too, so the
    same wrapper covers both reads.
    """
    return SimpleNamespace(scalar_one_or_none=lambda: value)


def _license(**overrides):
    """Build a License-shaped SimpleNamespace.

    The guard reads attribute-style, so SimpleNamespace is enough — we
    never instantiate the real SQLAlchemy model.
    """
    defaults = dict(
        id=uuid4(),
        monthly_request_quota=10_000,
        byok_overage_pct=5.0,
        free_tier_daily_requests=50,
        inference_mode="byo_keys",
        status="active",
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


# ── No license → free-tier policy ────────────────────────────────────


@pytest.mark.asyncio
async def test_no_license_under_free_tier_allows_request():
    """No active license + 0 requests today → allow + headers show 50
    daily limit + remaining=50."""
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(None),  # _load_active_license
        _execute_result_scalar(0),                  # _count_requests (today)
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert result.block_reason is None
    assert result.limit == 50
    assert result.mtd_requests == 0
    assert result.headers["X-RateLimit-Limit-Requests"] == "50"
    assert result.headers["X-RateLimit-Remaining-Requests"] == "50"
    assert result.headers["X-Hybrie-Mode"] == "byok"
    assert "X-Hybrie-Overage" not in result.headers


@pytest.mark.asyncio
async def test_no_license_at_free_tier_cap_blocks():
    """50 requests already today → next one blocked with
    ``free_tier_exhausted`` code + headers still populated for client UX."""
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(None),
        _execute_result_scalar(50),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is False
    assert result.block_reason == "free_tier_exhausted"
    assert "50 requests/day" in (result.message or "")
    assert result.limit == 50
    assert result.headers["X-RateLimit-Remaining-Requests"] == "0"


@pytest.mark.asyncio
async def test_no_license_over_cap_still_blocks():
    """If the count somehow exceeds the cap (race condition during a
    burst), the guard still blocks and clamps remaining to 0."""
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(None),
        _execute_result_scalar(75),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is False
    assert result.headers["X-RateLimit-Remaining-Requests"] == "0"


# ── License with no quota → unlimited path ───────────────────────────


@pytest.mark.asyncio
async def test_active_license_no_quota_allows_unbounded():
    """``monthly_request_quota=None`` means Pro/Enterprise unbounded.
    Headers should omit the rate-limit numbers (no cap to advertise)."""
    license = _license(monthly_request_quota=None)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(123_456),  # MTD requests are huge but doesn't matter
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert result.limit is None
    assert result.quota_used_pct is None
    assert "X-RateLimit-Limit-Requests" not in result.headers
    assert "X-RateLimit-Remaining-Requests" not in result.headers
    assert "X-Hybrie-Quota-Used-Pct" not in result.headers


@pytest.mark.asyncio
async def test_active_license_zero_quota_treated_as_unlimited():
    """``monthly_request_quota=0`` should NOT mean "block everything" —
    it's the same as None per the docstring (the column is nullable +
    we never want a foot-gun where a misconfigured row bricks billing).
    """
    license = _license(monthly_request_quota=0)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(5),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert result.limit is None


# ── License with quota: three zones ──────────────────────────────────


@pytest.mark.asyncio
async def test_within_quota_allows_and_reports_remaining():
    """3000/10000 used → allowed, remaining=7000, pct=30.0."""
    license = _license(monthly_request_quota=10_000, byok_overage_pct=5.0)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(3_000),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert result.limit == 10_000
    assert result.quota_used_pct == 30.0
    assert result.headers["X-RateLimit-Remaining-Requests"] == "7000"
    assert result.in_overage is False
    assert "X-Hybrie-Overage" not in result.headers


@pytest.mark.asyncio
async def test_at_quota_with_overage_allowance_allows_overage():
    """10_000 used with 5% overage → hard cap = 10_500. 10_200 is in the
    overage zone: allow but set X-Hybrie-Overage=true header."""
    license = _license(monthly_request_quota=10_000, byok_overage_pct=5.0)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(10_200),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert result.in_overage is True
    assert result.headers.get("X-Hybrie-Overage") == "true"
    # Remaining is clamped to 0 in the overage zone because the headers
    # advertise the *soft* limit; the overage flag tells clients they're
    # past it.
    assert result.headers["X-RateLimit-Remaining-Requests"] == "0"


@pytest.mark.asyncio
async def test_beyond_overage_cap_hard_blocks():
    """10_600 used with quota=10_000, overage=5% → hard cap is 10_500.
    Block with ``quota_exhausted`` code."""
    license = _license(monthly_request_quota=10_000, byok_overage_pct=5.0)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(10_600),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is False
    assert result.block_reason == "quota_exhausted"
    assert "10000" in (result.message or "")
    assert result.in_overage is True


@pytest.mark.asyncio
async def test_zero_overage_pct_blocks_at_quota_boundary():
    """With overage_pct=0, the soft cap == hard cap. Exactly-at-quota
    should block."""
    license = _license(monthly_request_quota=10_000, byok_overage_pct=0.0)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(10_000),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is False
    assert result.block_reason == "quota_exhausted"


# ── Mode mismatch handling ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_mode_mismatch_emits_header_but_allows():
    """License contracted for byo_keys but request says mi → allow,
    set X-Hybrie-Mode-Mismatch=true so the proxy can decide policy."""
    license = _license(inference_mode="byo_keys", monthly_request_quota=1_000)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(10),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="mi"
    )

    assert result.allowed is True
    assert result.headers.get("X-Hybrie-Mode-Mismatch") == "true"


@pytest.mark.asyncio
async def test_mode_alignment_omits_mismatch_header():
    """License byo_keys + request byok → aligned, no mismatch header."""
    license = _license(inference_mode="byo_keys", monthly_request_quota=1_000)
    db = _mock_db_with_calls(
        _execute_result_scalar_one_or_none(license),
        _execute_result_scalar(10),
    )

    result = await quota_guard.check_quota(
        db, business_profile_id=uuid4(), mode="byok"
    )

    assert result.allowed is True
    assert "X-Hybrie-Mode-Mismatch" not in result.headers


# ── License pass-through optimization ───────────────────────────────


@pytest.mark.asyncio
async def test_caller_provided_license_skips_db_lookup():
    """When the caller passes an already-loaded License, the guard
    should NOT issue the load query — only the count query."""
    license = _license(monthly_request_quota=1_000)
    # Only one DB call expected (count). If the guard tried to load the
    # license, it would consume a second slot and we'd run out.
    db = _mock_db_with_calls(_execute_result_scalar(42))

    result = await quota_guard.check_quota(
        db,
        business_profile_id=uuid4(),
        mode="byok",
        license=license,
    )

    assert result.allowed is True
    assert result.mtd_requests == 42
    assert db.execute.await_count == 1


# ── Helper-level coverage ───────────────────────────────────────────


def test_safe_int_handles_none_and_garbage():
    assert quota_guard._safe_int(None) == 0
    assert quota_guard._safe_int("nope") == 0
    assert quota_guard._safe_int(7) == 7
    assert quota_guard._safe_int("7") == 7


def test_quota_pct_zero_limit_is_zero_not_inf():
    assert quota_guard._quota_pct(used=5, limit=0) == 0.0
    assert quota_guard._quota_pct(used=5, limit=10) == 50.0
    assert quota_guard._quota_pct(used=0, limit=10) == 0.0


def test_today_utc_bounds_are_24h_apart():
    start, end = quota_guard._today_utc_bounds()
    assert (end - start).total_seconds() == 86400


def test_raise_if_blocked_is_noop_when_allowed():
    """Allowed result → no exception, returns None."""
    result = quota_guard.QuotaResult(
        allowed=True,
        mtd_requests=5,
        limit=50,
        quota_used_pct=10.0,
        headers={"X-RateLimit-Remaining-Requests": "45"},
    )

    # Should not raise.
    assert quota_guard.raise_if_blocked(result) is None


def test_raise_if_blocked_raises_429_with_headers_when_blocked_force_enforce():
    """Blocked result + force_enforce=True → HTTPException(429) with
    detail.error.code + headers preserved so the FastAPI handler emits
    them on the wire. ``force_enforce`` bypasses the env-gated mode so
    tests don't need to set HYBRIE_QUOTA_ENFORCEMENT_MODE."""
    from fastapi import HTTPException

    result = quota_guard.QuotaResult(
        allowed=False,
        mtd_requests=10_600,
        limit=10_000,
        quota_used_pct=106.0,
        headers={
            "X-RateLimit-Limit-Requests": "10000",
            "X-RateLimit-Remaining-Requests": "0",
            "X-Hybrie-Mode": "byok",
        },
        block_reason="quota_exhausted",
        message="Monthly quota exhausted",
    )

    with pytest.raises(HTTPException) as exc_info:
        quota_guard.raise_if_blocked(result, force_enforce=True)

    assert exc_info.value.status_code == 429
    assert exc_info.value.detail["error"]["code"] == "quota_exhausted"
    assert exc_info.value.detail["error"]["mtd_requests"] == 10_600
    assert exc_info.value.headers["X-Hybrie-Mode"] == "byok"
    assert exc_info.value.headers["X-RateLimit-Limit-Requests"] == "10000"


def test_raise_if_blocked_headers_only_mode_downgrades_to_warn(monkeypatch, caplog):
    """Default headers_only mode → blocked result becomes a warning log,
    no exception raised, so existing customers keep working while we
    observe quota state."""
    import logging

    monkeypatch.delenv("HYBRIE_QUOTA_ENFORCEMENT_MODE", raising=False)
    blocked = quota_guard.QuotaResult(
        allowed=False,
        mtd_requests=51,
        limit=50,
        quota_used_pct=102.0,
        headers={},
        block_reason="free_tier_exhausted",
        message="Free tier limit reached",
        license_id="lic-1",
    )

    with caplog.at_level(logging.WARNING):
        # Should NOT raise.
        assert quota_guard.raise_if_blocked(blocked) is None

    # Verify the warning was emitted.
    assert any("block downgraded to warn" in r.message for r in caplog.records)


def test_raise_if_blocked_enforce_mode_raises(monkeypatch):
    """HYBRIE_QUOTA_ENFORCEMENT_MODE=enforce → block path raises 429."""
    from fastapi import HTTPException

    monkeypatch.setenv("HYBRIE_QUOTA_ENFORCEMENT_MODE", "enforce")
    blocked = quota_guard.QuotaResult(
        allowed=False,
        mtd_requests=51,
        limit=50,
        quota_used_pct=102.0,
        headers={"X-Hybrie-Mode": "byok"},
        block_reason="free_tier_exhausted",
        message="Free tier limit reached",
    )

    with pytest.raises(HTTPException) as exc_info:
        quota_guard.raise_if_blocked(blocked)

    assert exc_info.value.status_code == 429


def test_raise_if_blocked_off_mode_is_silent_noop(monkeypatch, caplog):
    """HYBRIE_QUOTA_ENFORCEMENT_MODE=off → block path is fully silent,
    no warning log, no exception. Lets operators kill-switch the guard
    entirely if it misbehaves in production."""
    import logging

    monkeypatch.setenv("HYBRIE_QUOTA_ENFORCEMENT_MODE", "off")
    blocked = quota_guard.QuotaResult(
        allowed=False,
        mtd_requests=51,
        limit=50,
        quota_used_pct=102.0,
        headers={},
        block_reason="free_tier_exhausted",
    )

    with caplog.at_level(logging.WARNING):
        assert quota_guard.raise_if_blocked(blocked) is None

    # No warning emitted in off mode.
    assert not any("block downgraded" in r.message for r in caplog.records)


def test_enforcement_mode_invalid_value_falls_back_to_default(monkeypatch):
    """Garbage env var → fall back to ``headers_only`` so we never
    silently break enforcement based on a typo."""
    monkeypatch.setenv("HYBRIE_QUOTA_ENFORCEMENT_MODE", "garbage")
    assert quota_guard._enforcement_mode() == "headers_only"


def test_current_month_window_december_rollover():
    """Sanity: the year+month math is correct for December → January.

    We can't easily inject the clock, so instead we exercise the
    rollover indirectly by computing the window and asserting end.month
    is either start.month+1 or start.year is bumped.
    """
    start, end = quota_guard._current_month_window()
    if start.month == 12:
        assert end.month == 1
        assert end.year == start.year + 1
    else:
        assert end.month == start.month + 1
        assert end.year == start.year
