"""Tests for the ``stimulir-platform`` MCP server.

Each test exercises a **pure handler function** directly with an ``AsyncMock``
DB session — never the stdio loop. ``resolve_workspace`` is monkey-patched
per-test to simulate valid / invalid / revoked bearers without crafting full
ApiKey rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.mcps.stimulir_platform import server as platform_server


# ── fixtures ────────────────────────────────────────────────────────────


@pytest.fixture
def db_session():
    session = AsyncMock()
    session.execute = AsyncMock()
    return session


@pytest.fixture
def bearer_row():
    """Active workspace bearer with a stable business_profile_id."""
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=uuid4(),
        prefix="hyb_act",
        revoked_at=None,
        is_active=True,
    )


def _patch_resolve(monkeypatch, return_value) -> None:
    """Patch ``resolve_workspace`` on the platform server module."""
    fake = AsyncMock(return_value=return_value)
    monkeypatch.setattr(platform_server, "resolve_workspace", fake)


def _scalars_result(rows: list[object]) -> MagicMock:
    """Mimic ``execute().scalars().all() -> rows``."""
    scalars = MagicMock()
    scalars.all.return_value = rows
    result = MagicMock()
    result.scalars.return_value = scalars
    return result


def _uuid_appears_in_sql(target: UUID, compiled_sql: str) -> bool:
    """SQLite's ``literal_binds`` emits UUIDs without dashes.

    Accept either dashed or 32-hex form so the test runs against either
    SQLite (CI default) or Postgres-compiled binds.
    """
    return str(target) in compiled_sql or target.hex in compiled_sql


# ── api_keys.list ───────────────────────────────────────────────────────


async def test_api_keys_list_returns_error_for_invalid_bearer(db_session, monkeypatch):
    """Unknown key -> ``{"error": "invalid_api_key"}`` and no DB scan."""
    _patch_resolve(monkeypatch, None)

    payload = await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_bogus",
    )

    assert payload == {"error": "invalid_api_key"}
    assert db_session.execute.await_count == 0


async def test_api_keys_list_returns_error_for_revoked_bearer(db_session, monkeypatch):
    """A revoked bearer is indistinguishable from an unknown one — same shape."""
    _patch_resolve(monkeypatch, None)

    payload = await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_revoked",
    )

    assert payload == {"error": "invalid_api_key"}


async def test_api_keys_list_serialises_rows_through_allowlist(
    db_session, monkeypatch, bearer_row
):
    """Happy path: returns id/name/prefix/env/dates/is_active and **never** the hash."""
    _patch_resolve(monkeypatch, bearer_row)

    row_id = uuid4()
    row = SimpleNamespace(
        id=row_id,
        business_profile_id=bearer_row.business_profile_id,
        name="Production CI",
        prefix="hyb_prodci",
        env="prod",
        api_key_hash="DO_NOT_LEAK",
        hash_algorithm="blake3",
        created_at=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
        last_used_at=datetime(2026, 5, 20, 8, 14, 22, tzinfo=timezone.utc),
        revoked_at=None,
        is_active=True,
    )
    db_session.execute.return_value = _scalars_result([row])

    payload = await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    assert payload == {
        "api_keys": [
            {
                "id": str(row_id),
                "name": "Production CI",
                "prefix": "hyb_prodci",
                "env": "prod",
                "created_at": "2026-05-01T12:00:00+00:00",
                "last_used_at": "2026-05-20T08:14:22+00:00",
                "revoked_at": None,
                "is_active": True,
            }
        ]
    }
    # Critical: hash material must not leak.
    serialised_keys = set(payload["api_keys"][0].keys())
    assert "api_key_hash" not in serialised_keys
    assert "hash_algorithm" not in serialised_keys


async def test_api_keys_list_default_filters_out_revoked_keys(
    db_session, monkeypatch, bearer_row
):
    """Without ``include_revoked``, the SELECT must apply ``revoked_at IS NULL``."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        include_revoked=False,
    )

    assert db_session.execute.await_count == 1
    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    # The presence of the IS NULL predicate is the contract we're enforcing.
    assert "revoked_at IS NULL" in compiled


async def test_api_keys_list_include_revoked_skips_filter(
    db_session, monkeypatch, bearer_row
):
    """``include_revoked=True`` -> no ``revoked_at IS NULL`` clause in SQL."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        include_revoked=True,
    )

    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "revoked_at IS NULL" not in compiled


async def test_api_keys_list_scopes_query_to_bearer_business_profile(
    db_session, monkeypatch, bearer_row
):
    """The SELECT must filter on the bearer's ``business_profile_id`` only."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    await platform_server.handle_api_keys_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert _uuid_appears_in_sql(bearer_row.business_profile_id, compiled)


# ── byok.list ───────────────────────────────────────────────────────────


async def test_byok_list_returns_error_for_invalid_bearer(db_session, monkeypatch):
    """Unknown bearer -> ``{"error": "invalid_api_key"}``."""
    _patch_resolve(monkeypatch, None)

    payload = await platform_server.handle_byok_list(
        db_session,
        stimulir_api_key="hyb_bogus",
    )

    assert payload == {"error": "invalid_api_key"}
    assert db_session.execute.await_count == 0


async def test_byok_list_returns_error_for_revoked_bearer(db_session, monkeypatch):
    """Revoked bearer ≡ unknown bearer in the response shape."""
    _patch_resolve(monkeypatch, None)

    payload = await platform_server.handle_byok_list(
        db_session,
        stimulir_api_key="hyb_revoked",
    )

    assert payload == {"error": "invalid_api_key"}


async def test_byok_list_serialises_rows_through_allowlist(
    db_session, monkeypatch, bearer_row
):
    """Returns id/provider/label/status/dates and **never** the secret."""
    _patch_resolve(monkeypatch, bearer_row)

    row_id = uuid4()
    row = SimpleNamespace(
        id=row_id,
        business_profile_id=bearer_row.business_profile_id,
        provider="openai",
        label="Prod OpenAI",
        encrypted_secret="DO_NOT_LEAK",
        last_error="some 401 from upstream",
        status="active",
        last_verified_at=datetime(2026, 5, 20, 8, 14, 22, tzinfo=timezone.utc),
        created_at=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
    )
    db_session.execute.return_value = _scalars_result([row])

    payload = await platform_server.handle_byok_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    assert payload == {
        "byok_credentials": [
            {
                "id": str(row_id),
                "provider": "openai",
                "label": "Prod OpenAI",
                "status": "active",
                "last_verified_at": "2026-05-20T08:14:22+00:00",
                "created_at": "2026-05-01T12:00:00+00:00",
            }
        ]
    }
    keys = set(payload["byok_credentials"][0].keys())
    assert "encrypted_secret" not in keys
    assert "last_error" not in keys


async def test_byok_list_only_returns_active_credentials(
    db_session, monkeypatch, bearer_row
):
    """The query must filter to ``status='active'`` (disabled/invalid stay hidden)."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    await platform_server.handle_byok_list(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "byok_credentials.status = 'active'" in compiled


# ── tool definitions registered ────────────────────────────────────────


def test_tool_definitions_register_both_tools():
    """Sanity check that the server schema lists exactly the two declared tools."""
    tools = platform_server._tool_definitions()
    tool_names = {tool.name for tool in tools}
    assert tool_names == {
        platform_server.TOOL_API_KEYS_LIST,
        platform_server.TOOL_BYOK_LIST,
    }


def test_tool_schemas_require_stimulir_api_key():
    """Each tool input schema must require ``stimulir_api_key`` — auth is enforced
    by argument validation before the handler runs."""
    for tool in platform_server._tool_definitions():
        assert "stimulir_api_key" in tool.inputSchema["properties"]
        assert tool.inputSchema["required"] == ["stimulir_api_key"]


# ── dispatch routing ───────────────────────────────────────────────────


async def test_dispatch_routes_api_keys_list(db_session, monkeypatch, bearer_row):
    """The dispatcher hands ``api_keys.list`` calls to the matching handler."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    payload = await platform_server._dispatch(
        db_session,
        name=platform_server.TOOL_API_KEYS_LIST,
        arguments={"stimulir_api_key": "hyb_validkey99999"},
    )
    assert "api_keys" in payload


async def test_dispatch_routes_byok_list(db_session, monkeypatch, bearer_row):
    """The dispatcher hands ``byok.list`` calls to the matching handler."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _scalars_result([])

    payload = await platform_server._dispatch(
        db_session,
        name=platform_server.TOOL_BYOK_LIST,
        arguments={"stimulir_api_key": "hyb_validkey99999"},
    )
    assert "byok_credentials" in payload


async def test_dispatch_returns_unknown_tool_error(db_session):
    """Unknown tool name -> deterministic error payload, never an exception."""
    payload = await platform_server._dispatch(
        db_session,
        name="not.a.tool",
        arguments={},
    )
    assert payload == {"error": "unknown_tool", "tool": "not.a.tool"}
