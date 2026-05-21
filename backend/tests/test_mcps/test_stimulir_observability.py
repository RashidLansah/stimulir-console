"""Tests for the ``stimulir-observability`` MCP server.

Exercises the ``usage.summary`` pure handler with an ``AsyncMock`` DB session.
Covers:

- Bearer validation (invalid / revoked -> error payload).
- Window validation (rejects values outside ``day|week|month``).
- Group-by validation (rejects values outside ``provider|model|mode``).
- Successful aggregation with cost_pence rounding.
- UTC-bounded window math is honoured in the SQL.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.mcps import _windows
from app.mcps.stimulir_observability import server as observability_server


# ── fixtures ────────────────────────────────────────────────────────────


@pytest.fixture
def db_session():
    session = AsyncMock()
    session.execute = AsyncMock()
    return session


@pytest.fixture
def bearer_row():
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=uuid4(),
        prefix="hyb_act",
        revoked_at=None,
        is_active=True,
    )


def _patch_resolve(monkeypatch, return_value) -> None:
    fake = AsyncMock(return_value=return_value)
    monkeypatch.setattr(observability_server, "resolve_workspace", fake)


def _rows_result(rows: list[SimpleNamespace]) -> MagicMock:
    """Mimic ``execute().all() -> rows`` for the aggregate query."""
    result = MagicMock()
    result.all.return_value = rows
    return result


def _uuid_appears_in_sql(target: UUID, compiled_sql: str) -> bool:
    """SQLite's ``literal_binds`` emits UUIDs without dashes.

    Accept either dashed or 32-hex form so the test runs against either
    SQLite (CI default) or Postgres-compiled binds.
    """
    return str(target) in compiled_sql or target.hex in compiled_sql


# ── usage.summary — auth ───────────────────────────────────────────────


async def test_usage_summary_returns_error_for_invalid_bearer(db_session, monkeypatch):
    _patch_resolve(monkeypatch, None)

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_bogus",
    )

    assert payload == {"error": "invalid_api_key"}
    assert db_session.execute.await_count == 0


async def test_usage_summary_returns_error_for_revoked_bearer(db_session, monkeypatch):
    _patch_resolve(monkeypatch, None)

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_revoked",
    )

    assert payload == {"error": "invalid_api_key"}


# ── usage.summary — input validation ───────────────────────────────────


async def test_usage_summary_rejects_invalid_window(db_session, monkeypatch, bearer_row):
    """An unsupported window must surface a typed error before any DB hit."""
    _patch_resolve(monkeypatch, bearer_row)

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        window="year",
    )

    assert payload == {"error": "invalid_window", "supplied": "year"}
    assert db_session.execute.await_count == 0


async def test_usage_summary_rejects_invalid_group_by(db_session, monkeypatch, bearer_row):
    """An unsupported ``group_by`` must surface a typed error before any DB hit."""
    _patch_resolve(monkeypatch, bearer_row)

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        group_by="region",
    )

    assert payload == {"error": "invalid_group_by", "supplied": "region"}
    assert db_session.execute.await_count == 0


# ── usage.summary — aggregation ─────────────────────────────────────────


async def test_usage_summary_aggregates_rows_with_cost_pence_rounding(
    db_session, monkeypatch, bearer_row
):
    """Happy path: aggregated rows -> ``groups`` with pence-rounded cost."""
    _patch_resolve(monkeypatch, bearer_row)

    # cost_gbp -> cost_pence rounding: 1.235 GBP -> 124 pence (banker's-safe via round).
    rows = [
        SimpleNamespace(
            key="openai",
            requests=10,
            input_tokens=1_000,
            output_tokens=200,
            cost_gbp=Decimal("1.235"),
        ),
        SimpleNamespace(
            key="anthropic",
            requests=5,
            input_tokens=500,
            output_tokens=100,
            cost_gbp=Decimal("0.50"),
        ),
    ]
    db_session.execute.return_value = _rows_result(rows)

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        window="month",
        group_by="provider",
    )

    assert payload["window"] == "month"
    assert payload["group_by"] == "provider"
    assert payload["groups"] == [
        {
            "key": "openai",
            "requests": 10,
            "input_tokens": 1_000,
            "output_tokens": 200,
            "cost_pence": 124,  # 1.235 rounded up via round()
        },
        {
            "key": "anthropic",
            "requests": 5,
            "input_tokens": 500,
            "output_tokens": 100,
            "cost_pence": 50,
        },
    ]


async def test_usage_summary_returns_empty_groups_when_no_events(
    db_session, monkeypatch, bearer_row
):
    """Zero events -> ``groups: []`` (not an error)."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _rows_result([])

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    assert payload["groups"] == []


async def test_usage_summary_period_window_matches_resolver(
    db_session, monkeypatch, bearer_row
):
    """The returned ``period_start``/``period_end`` must match :func:`resolve_window`."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _rows_result([])

    payload = await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        window="month",
    )

    expected_start, expected_end = _windows.resolve_window("month")
    assert payload["period_start"] == expected_start.isoformat()
    assert payload["period_end"] == expected_end.isoformat()


async def test_usage_summary_scopes_query_to_bearer_business_profile(
    db_session, monkeypatch, bearer_row
):
    """The SELECT must filter on the bearer's ``business_profile_id``."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _rows_result([])

    await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
    )

    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert _uuid_appears_in_sql(bearer_row.business_profile_id, compiled)


async def test_usage_summary_groups_by_selected_column(
    db_session, monkeypatch, bearer_row
):
    """``group_by='model'`` must emit a GROUP BY on the model column, not provider."""
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _rows_result([])

    await observability_server.handle_usage_summary(
        db_session,
        stimulir_api_key="hyb_validkey99999",
        group_by="model",
    )

    compiled = str(
        db_session.execute.await_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "GROUP BY usage_events.model" in compiled
    assert "GROUP BY usage_events.provider" not in compiled


# ── window resolver (independent unit test) ────────────────────────────


def test_resolve_window_day_is_24h_at_utc_midnight():
    """``day`` -> [today midnight, tomorrow midnight) at UTC."""
    fixed = datetime(2026, 5, 21, 14, 30, tzinfo=timezone.utc)
    start, end = _windows.resolve_window("day", now=fixed)

    assert start == datetime(2026, 5, 21, tzinfo=timezone.utc)
    assert end == datetime(2026, 5, 22, tzinfo=timezone.utc)


def test_resolve_window_week_is_seven_days_back_from_today_midnight():
    fixed = datetime(2026, 5, 21, 14, 30, tzinfo=timezone.utc)
    start, end = _windows.resolve_window("week", now=fixed)

    assert end == datetime(2026, 5, 21, tzinfo=timezone.utc)
    assert start == datetime(2026, 5, 14, tzinfo=timezone.utc)


def test_resolve_window_month_spans_full_calendar_month():
    fixed = datetime(2026, 5, 21, 14, 30, tzinfo=timezone.utc)
    start, end = _windows.resolve_window("month", now=fixed)

    assert start == datetime(2026, 5, 1, tzinfo=timezone.utc)
    assert end == datetime(2026, 6, 1, tzinfo=timezone.utc)


def test_resolve_window_month_wraps_year_at_december():
    """December -> next month is January of next year."""
    fixed = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    start, end = _windows.resolve_window("month", now=fixed)

    assert start == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert end == datetime(2027, 1, 1, tzinfo=timezone.utc)


def test_resolve_window_rejects_unknown_key():
    with pytest.raises(ValueError):
        _windows.resolve_window("year")  # type: ignore[arg-type]


# ── tool definition + dispatch ─────────────────────────────────────────


def test_tool_definitions_register_usage_summary():
    tools = observability_server._tool_definitions()
    tool_names = {tool.name for tool in tools}
    assert tool_names == {observability_server.TOOL_USAGE_SUMMARY}


def test_usage_summary_tool_input_schema_constrains_window_and_group_by():
    [tool] = observability_server._tool_definitions()
    window_schema = tool.inputSchema["properties"]["window"]
    group_by_schema = tool.inputSchema["properties"]["group_by"]
    assert set(window_schema["enum"]) == {"day", "week", "month"}
    assert set(group_by_schema["enum"]) == {"provider", "model", "mode"}


async def test_dispatch_routes_usage_summary(db_session, monkeypatch, bearer_row):
    _patch_resolve(monkeypatch, bearer_row)
    db_session.execute.return_value = _rows_result([])

    payload = await observability_server._dispatch(
        db_session,
        name=observability_server.TOOL_USAGE_SUMMARY,
        arguments={"stimulir_api_key": "hyb_validkey99999"},
    )
    assert "groups" in payload


async def test_dispatch_returns_unknown_tool_error(db_session):
    payload = await observability_server._dispatch(
        db_session,
        name="not.a.tool",
        arguments={},
    )
    assert payload == {"error": "unknown_tool", "tool": "not.a.tool"}
