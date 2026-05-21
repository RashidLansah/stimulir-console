"""Tests for ``app.mcps._auth.resolve_workspace``.

Three failure-mode classes plus the happy path:

- Empty/short key                 -> ``None`` (no DB hit).
- Hash matches no row             -> ``None``.
- Hash matches a revoked row      -> ``None``.
- Hash matches an active row      -> the ``ApiKey`` row.

All tests mock the DB session entirely; no real database is touched.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.mcps import _auth
from app.services.api_key_factory import hash_api_key


def _scalar_result(row: object | None) -> MagicMock:
    """Build a mock that mimics ``execute().scalar_one_or_none() -> row``."""
    scalar = MagicMock()
    scalar.scalar_one_or_none.return_value = row
    return scalar


@pytest.fixture
def db_session():
    """Mock async session whose ``execute`` returns a programmable scalar result."""
    session = AsyncMock()
    session.execute = AsyncMock()
    return session


async def test_resolve_workspace_returns_none_for_non_string_key(db_session):
    """The helper must not crash on `None` or a non-string and must not hit the DB."""
    result = await _auth.resolve_workspace(db_session, stimulir_api_key=None)  # type: ignore[arg-type]
    assert result is None
    assert db_session.execute.await_count == 0


async def test_resolve_workspace_returns_none_for_short_key(db_session):
    """Anything shorter than the ``hyb_`` prefix is rejected without a DB hit."""
    result = await _auth.resolve_workspace(db_session, stimulir_api_key="abc")
    assert result is None
    assert db_session.execute.await_count == 0


async def test_resolve_workspace_returns_none_when_no_row_matches(db_session):
    """A presented key that hashes to nothing in `api_keys` resolves to None."""
    db_session.execute.return_value = _scalar_result(None)

    result = await _auth.resolve_workspace(
        db_session,
        stimulir_api_key="hyb_unknownkey1234567",
    )

    assert result is None
    assert db_session.execute.await_count == 1


async def test_resolve_workspace_returns_none_when_row_is_revoked(db_session):
    """A matching row with ``revoked_at != NULL`` must be treated as invalid."""
    revoked = SimpleNamespace(
        id=uuid4(),
        business_profile_id=uuid4(),
        prefix="hyb_abc",
        revoked_at=datetime(2026, 5, 20, tzinfo=timezone.utc),
        is_active=False,
    )
    db_session.execute.return_value = _scalar_result(revoked)

    result = await _auth.resolve_workspace(
        db_session,
        stimulir_api_key="hyb_revokedkey1234567",
    )

    assert result is None


async def test_resolve_workspace_returns_row_when_active(db_session):
    """Active row -> the helper returns it untouched."""
    active = SimpleNamespace(
        id=uuid4(),
        business_profile_id=uuid4(),
        prefix="hyb_abc",
        revoked_at=None,
        is_active=True,
    )
    db_session.execute.return_value = _scalar_result(active)

    result = await _auth.resolve_workspace(
        db_session,
        stimulir_api_key="hyb_activekey1234567",
    )

    assert result is active


async def test_resolve_workspace_hashes_with_blake3_then_compares(db_session, monkeypatch):
    """Verify the SELECT WHERE filter is `api_key_hash == hash_api_key(key)`."""
    captured_digest: list[str] = []

    async def fake_execute(stmt):
        captured_digest.append(str(stmt.compile(compile_kwargs={"literal_binds": True})))
        return _scalar_result(None)

    db_session.execute = fake_execute  # type: ignore[assignment]

    key = "hyb_capturedkey99999"
    expected_digest = hash_api_key(key)

    result = await _auth.resolve_workspace(db_session, stimulir_api_key=key)

    assert result is None
    assert captured_digest, "execute must be called at least once"
    assert expected_digest in captured_digest[0], (
        "the digest of the presented key must appear in the WHERE clause; "
        f"got SQL: {captured_digest[0]}"
    )


async def test_resolve_workspace_returns_none_on_db_failure(db_session):
    """DB driver errors are swallowed — the helper only returns row | None."""
    db_session.execute.side_effect = RuntimeError("connection lost")

    result = await _auth.resolve_workspace(
        db_session,
        stimulir_api_key="hyb_failingkey1234567",
    )

    assert result is None
