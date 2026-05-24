"""Tests for ``app.services.platform_inference_resolver``.

Coverage:

- Cache hit returns the same instance without re-querying the DB.
- Cache miss queries the DB, decrypts the secret, populates the cache.
- TTL expiry triggers a fresh refresh.
- ``invalidate_cache`` forces a fresh fetch on the next call.
- No active row + env var set -> falls back to ``settings.HYBRIE_API_KEY``.
- No active row + no env var -> returns None.
- Concurrent callers during cache miss do exactly one DB query (asyncio.Lock).
"""

from __future__ import annotations

import asyncio
import base64
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
# Stable 32-byte key for ``integration_crypto`` so we can encrypt + decrypt
# in-test without touching real env vars.
os.environ.setdefault(
    "INTEGRATION_ENCRYPTION_KEY",
    base64.b64encode(b"\x00" * 32).decode("utf-8"),
)

from app.services import platform_inference_resolver  # noqa: E402
from app.services.integration_crypto import encrypt_secret  # noqa: E402
from app.services.platform_inference_resolver import (  # noqa: E402
    ResolvedCredential,
    get_managed_inference_credential,
    invalidate_cache,
)


# ---------------------------------------------------------------------------
# Fixtures + helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_resolver_cache():
    """Clear the resolver's in-process cache between every test."""
    invalidate_cache(None)
    platform_inference_resolver._env_fallback_warned.clear()
    platform_inference_resolver._provider_locks.clear()
    yield
    invalidate_cache(None)
    platform_inference_resolver._env_fallback_warned.clear()
    platform_inference_resolver._provider_locks.clear()


class _ScalarResult:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


def _fake_row(
    *,
    secret_plaintext: str = "nebius-real-secret-AAA",
    provider: str = "nebius",
    base_url: Optional[str] = None,
    status: str = "active",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        provider=provider,
        encrypted_secret=encrypt_secret(secret_plaintext).value,
        upstream_base_url=base_url,
        status=status,
        last_verified_at=datetime.now(timezone.utc),
    )


def _build_db(row: Optional[SimpleNamespace], *, raise_count: int = 0) -> AsyncMock:
    """Async DB stub that returns ``row`` for every SELECT.

    Tracks ``execute_count`` so tests can prove how many SQL queries fired.
    Setting ``raise_count`` makes the first N calls raise — handy for the
    "decrypt failure" or "DB failure" paths.
    """
    db = AsyncMock()
    db.execute_count = 0
    raised = {"remaining": raise_count}

    async def _execute(stmt):
        db.execute_count += 1
        if raised["remaining"] > 0:
            raised["remaining"] -= 1
            raise RuntimeError("synthetic DB failure")
        return _ScalarResult(row)

    db.execute = _execute
    return db


# ---------------------------------------------------------------------------
# Cache hit / miss
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_miss_queries_db_decrypts_and_populates_cache():
    row = _fake_row(secret_plaintext="rotated-secret-1")
    db = _build_db(row)
    cred = await get_managed_inference_credential(db, provider="nebius")
    assert cred is not None
    assert isinstance(cred, ResolvedCredential)
    assert cred.plaintext_secret == "rotated-secret-1"
    assert cred.provider == "nebius"
    assert cred.row_id == row.id
    assert cred.status == "active"
    # Cache is now populated for "nebius"
    assert "nebius" in platform_inference_resolver._cache


@pytest.mark.asyncio
async def test_cache_hit_returns_same_instance_without_db_query():
    row = _fake_row(secret_plaintext="cached-secret")
    db = _build_db(row)

    cred1 = await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1

    # Second call: same DB instance, but no further queries because the
    # cache is fresh.
    cred2 = await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1
    assert cred1 is cred2


@pytest.mark.asyncio
async def test_force_refresh_skips_cache():
    row = _fake_row(secret_plaintext="first-secret")
    db = _build_db(row)
    cred1 = await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1
    cred2 = await get_managed_inference_credential(
        db, provider="nebius", force_refresh=True
    )
    assert db.execute_count == 2
    # Same row -> same secret content, but the cache was missed.
    assert cred1.plaintext_secret == cred2.plaintext_secret


@pytest.mark.asyncio
async def test_ttl_expiry_triggers_fresh_refresh(monkeypatch):
    row = _fake_row(secret_plaintext="ttl-secret")
    db = _build_db(row)

    fake_clock = {"now": 1000.0}

    def _now() -> float:
        return fake_clock["now"]

    monkeypatch.setattr(platform_inference_resolver, "_now_monotonic", _now)

    await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1

    # Advance clock 30s — still inside TTL (60s), cache hit.
    fake_clock["now"] += 30
    await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1

    # Advance clock past TTL — refresh.
    fake_clock["now"] += 31  # total 61s
    await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 2


@pytest.mark.asyncio
async def test_invalidate_cache_forces_refetch_on_next_call():
    row = _fake_row(secret_plaintext="before-rotate")
    db = _build_db(row)
    await get_managed_inference_credential(db, provider="nebius")
    assert db.execute_count == 1

    invalidate_cache("nebius")

    # New "row" returned post-rotation by DB
    rotated_row = _fake_row(secret_plaintext="after-rotate")
    db2 = _build_db(rotated_row)
    cred = await get_managed_inference_credential(db2, provider="nebius")
    assert cred is not None
    assert cred.plaintext_secret == "after-rotate"


@pytest.mark.asyncio
async def test_invalidate_cache_all_providers_when_none_passed():
    db = _build_db(_fake_row(provider="nebius"))
    await get_managed_inference_credential(db, provider="nebius")
    assert "nebius" in platform_inference_resolver._cache
    invalidate_cache(None)
    assert "nebius" not in platform_inference_resolver._cache


# ---------------------------------------------------------------------------
# Fallback chain
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_active_row_falls_back_to_env_var(monkeypatch):
    """No DB row but settings.HYBRIE_API_KEY is set -> env-fallback returned."""
    db = _build_db(None)
    fake_settings = SimpleNamespace(
        HYBRIE_API_KEY="env-fallback-secret",
        HYBRIE_API_URL="http://fallback.example",
    )
    monkeypatch.setattr(platform_inference_resolver, "settings", fake_settings)

    cred = await get_managed_inference_credential(db, provider="nebius")
    assert cred is not None
    assert cred.plaintext_secret == "env-fallback-secret"
    assert cred.row_id is None
    assert cred.status == "env_fallback"
    assert cred.base_url == "http://fallback.example"


@pytest.mark.asyncio
async def test_no_active_row_and_no_env_var_returns_none(monkeypatch):
    db = _build_db(None)
    monkeypatch.setattr(
        platform_inference_resolver,
        "settings",
        SimpleNamespace(HYBRIE_API_KEY="", HYBRIE_API_URL=""),
    )
    cred = await get_managed_inference_credential(db, provider="nebius")
    assert cred is None


@pytest.mark.asyncio
async def test_db_error_treated_as_no_row(monkeypatch):
    """SQLAlchemy error during lookup -> None (with env-var fallback if set)."""
    from sqlalchemy.exc import OperationalError

    db = AsyncMock()
    db.execute_count = 0

    async def _bad_execute(stmt):
        db.execute_count += 1
        raise OperationalError("statement", {}, Exception("conn lost"))

    db.execute = _bad_execute
    monkeypatch.setattr(
        platform_inference_resolver,
        "settings",
        SimpleNamespace(HYBRIE_API_KEY="", HYBRIE_API_URL=""),
    )
    cred = await get_managed_inference_credential(db, provider="nebius")
    assert cred is None
    # Cache should NOT be populated with a None result.
    assert "nebius" not in platform_inference_resolver._cache


# ---------------------------------------------------------------------------
# Concurrency (asyncio.Lock)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_callers_during_refresh_share_one_db_query():
    """Stampede protection: N concurrent callers on a cold cache do ONE SELECT."""
    row = _fake_row(secret_plaintext="stampede-secret")

    db = AsyncMock()
    db.execute_count = 0

    # Slow DB so the second / third tasks definitely arrive while the
    # first is still mid-lookup.
    async def _slow_execute(stmt):
        db.execute_count += 1
        await asyncio.sleep(0.05)
        return _ScalarResult(row)

    db.execute = _slow_execute

    results = await asyncio.gather(
        get_managed_inference_credential(db, provider="nebius"),
        get_managed_inference_credential(db, provider="nebius"),
        get_managed_inference_credential(db, provider="nebius"),
        get_managed_inference_credential(db, provider="nebius"),
        get_managed_inference_credential(db, provider="nebius"),
    )
    assert all(r is not None for r in results)
    # Exactly one DB lookup despite five concurrent callers
    assert db.execute_count == 1
    # All callers got the same cached instance
    first = results[0]
    assert all(r is first for r in results[1:])


# ---------------------------------------------------------------------------
# Decrypt failure path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_decrypt_failure_returns_none_and_does_not_cache(monkeypatch):
    bad_row = SimpleNamespace(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        provider="nebius",
        encrypted_secret="not-base64-and-not-aes",  # forces decrypt to fail
        upstream_base_url=None,
        status="active",
        last_verified_at=None,
    )
    db = _build_db(bad_row)
    monkeypatch.setattr(
        platform_inference_resolver,
        "settings",
        SimpleNamespace(HYBRIE_API_KEY="", HYBRIE_API_URL=""),
    )
    cred = await get_managed_inference_credential(db, provider="nebius")
    assert cred is None
    assert "nebius" not in platform_inference_resolver._cache


# ---------------------------------------------------------------------------
# Per-provider cache isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_invalidate_only_affects_specified_provider():
    db_nebius = _build_db(_fake_row(provider="nebius", secret_plaintext="N"))
    db_bedrock = _build_db(_fake_row(provider="aws_bedrock", secret_plaintext="B"))
    await get_managed_inference_credential(db_nebius, provider="nebius")
    await get_managed_inference_credential(db_bedrock, provider="aws_bedrock")
    assert "nebius" in platform_inference_resolver._cache
    assert "aws_bedrock" in platform_inference_resolver._cache

    invalidate_cache("nebius")
    assert "nebius" not in platform_inference_resolver._cache
    assert "aws_bedrock" in platform_inference_resolver._cache
