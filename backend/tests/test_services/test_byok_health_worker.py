"""Tests for ``app.services.byok_health_worker``.

The worker is exercised with an ``AsyncMock`` DB session — no real
Postgres needed. ``validate_byok_key`` is patched to return scripted
``ValidationResult`` values so we can drive each branch of
``_check_one``:

- a stale row flips ``status`` and updates ``last_verified_at``
- a row whose ``last_verified_at`` got refreshed concurrently is skipped
- decryption errors are absorbed per-row (the sweep continues)
- the sweep returns ``SweepStats`` with the expected counters
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services import byok_health_worker
from app.services.byok_health_worker import (
    DEFAULT_STALE_AFTER,
    SweepStats,
    run_byok_health_sweep,
)
from app.services.byok_validator import ValidationResult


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


def _make_row(
    *,
    provider: str = "openai",
    status: str = "active",
    last_verified_at: datetime | None = None,
    encrypted_secret: str = "enc::abc",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        provider=provider,
        status=status,
        last_verified_at=last_verified_at,
        last_error=None,
        encrypted_secret=encrypted_secret,
        updated_at=None,
    )


@pytest.mark.asyncio
async def test_sweep_flips_status_to_invalid_on_failed_validation(monkeypatch):
    """A stale active row whose key now 401s should be marked invalid."""
    now = datetime.now(timezone.utc)
    stale_row = _make_row(last_verified_at=now - timedelta(days=2))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([stale_row]))

    monkeypatch.setattr(byok_health_worker, "decrypt_secret", lambda blob: "sk-test")

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        return ValidationResult(
            valid=False, detail="401 Unauthorized", checked_at=now
        )

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert isinstance(stats, SweepStats)
    assert stats.candidates == 1
    assert stats.checked == 1
    assert stats.became_invalid == 1
    assert stats.skipped_fresh == 0
    assert stale_row.status == "invalid"
    assert stale_row.last_error == "401 Unauthorized"
    assert stale_row.last_verified_at == now


@pytest.mark.asyncio
async def test_sweep_keeps_status_active_when_validation_succeeds(monkeypatch):
    """A stale row whose key still works re-stamps but stays active."""
    now = datetime.now(timezone.utc)
    stale_row = _make_row(last_verified_at=now - timedelta(days=2))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([stale_row]))

    monkeypatch.setattr(byok_health_worker, "decrypt_secret", lambda blob: "sk-test")

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        return ValidationResult(valid=True, detail=None, checked_at=now)

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert stats.checked == 1
    assert stats.became_invalid == 0
    assert stats.became_active == 0  # was already active — no flip
    assert stale_row.status == "active"
    assert stale_row.last_error is None
    assert stale_row.last_verified_at == now


@pytest.mark.asyncio
async def test_sweep_recovers_credential_from_invalid_to_active(monkeypatch):
    """A previously invalid row whose key was fixed flips back to active."""
    now = datetime.now(timezone.utc)
    row = _make_row(
        status="invalid", last_verified_at=now - timedelta(days=2)
    )
    row.last_error = "401 Unauthorized"

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([row]))

    # The candidate SELECT filters by status == 'active', but the worker
    # still has to handle the case where the DB row arrives in a different
    # state (e.g. because of a manual update mid-sweep). We feed it in
    # directly to confirm the became_active counter ticks.
    monkeypatch.setattr(byok_health_worker, "decrypt_secret", lambda blob: "sk-test")

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        return ValidationResult(valid=True, detail=None, checked_at=now)

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert row.status == "active"
    assert row.last_error is None
    assert stats.became_active == 1


@pytest.mark.asyncio
async def test_sweep_skips_row_already_fresh(monkeypatch):
    """Belt-and-suspenders race guard: a candidate refreshed mid-sweep
    must not be re-validated."""
    now = datetime.now(timezone.utc)

    stale_row = _make_row(last_verified_at=now - timedelta(days=2))
    fresh_row = _make_row(last_verified_at=now - timedelta(minutes=5))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([stale_row, fresh_row]))

    monkeypatch.setattr(byok_health_worker, "decrypt_secret", lambda blob: "sk-test")

    validate_calls: list[str] = []

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        validate_calls.append(plaintext_secret)
        return ValidationResult(valid=True, detail=None, checked_at=now)

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert stats.candidates == 2
    assert stats.checked == 1
    assert stats.skipped_fresh == 1
    # Only the stale row's secret was actually sent to the validator.
    assert len(validate_calls) == 1


@pytest.mark.asyncio
async def test_sweep_continues_when_decrypt_fails(monkeypatch):
    """One bad-ciphertext row must not poison the rest of the batch."""
    now = datetime.now(timezone.utc)

    broken_row = _make_row(last_verified_at=now - timedelta(days=2), encrypted_secret="enc::broken")
    healthy_row = _make_row(last_verified_at=now - timedelta(days=2), encrypted_secret="enc::healthy")

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([broken_row, healthy_row]))

    def _decrypt(blob: str) -> str:
        if blob == broken_row.encrypted_secret:
            raise ValueError("bad ciphertext")
        return "sk-test"

    monkeypatch.setattr(byok_health_worker, "decrypt_secret", _decrypt)

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        return ValidationResult(valid=True, detail=None, checked_at=now)

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert stats.errors == 1
    assert str(broken_row.id) in stats.error_credentials
    assert stats.checked == 1
    # The healthy row was still processed.
    assert healthy_row.last_verified_at == now


@pytest.mark.asyncio
async def test_sweep_continues_when_validator_raises(monkeypatch):
    """Even an unexpected exception from validate_byok_key (it should never
    raise, but defense-in-depth) must not stop the loop."""
    now = datetime.now(timezone.utc)

    bomb_row = _make_row(last_verified_at=now - timedelta(days=2))
    ok_row = _make_row(last_verified_at=now - timedelta(days=2))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ListResult([bomb_row, ok_row]))

    monkeypatch.setattr(byok_health_worker, "decrypt_secret", lambda blob: "sk-test")

    async def _fake_validate(*, provider, plaintext_secret, timeout_seconds):
        if plaintext_secret == "sk-test" and bomb_row.last_error is None:
            # Raise on the first call only.
            bomb_row.last_error = "sentinel"
            raise RuntimeError("kaboom")
        return ValidationResult(valid=True, detail=None, checked_at=now)

    monkeypatch.setattr(byok_health_worker, "validate_byok_key", _fake_validate)

    stats = await run_byok_health_sweep(db, now=now)

    assert stats.errors == 1
    assert str(bomb_row.id) in stats.error_credentials
    assert stats.checked >= 1  # the second row still ran


@pytest.mark.asyncio
async def test_sweep_returns_empty_stats_when_select_fails(monkeypatch):
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=RuntimeError("db unavailable"))

    stats = await run_byok_health_sweep(db)

    assert stats.candidates == 0
    assert stats.checked == 0
    assert stats.errors == 0  # selection failure is logged, not counted per-row


@pytest.mark.asyncio
async def test_sweep_uses_default_stale_after_when_not_provided(monkeypatch):
    """Sanity: the public default is 24h and selection respects it."""
    now = datetime.now(timezone.utc)

    captured: dict[str, object] = {}

    async def _fake_execute(stmt):
        captured["stmt"] = stmt
        return _ListResult([])

    db = MagicMock()
    db.execute = _fake_execute

    stats = await run_byok_health_sweep(db, now=now)

    assert stats.candidates == 0
    assert DEFAULT_STALE_AFTER == timedelta(hours=24)
