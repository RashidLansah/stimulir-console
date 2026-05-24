"""Stimulir Observability MCP server entrypoint.

One tool, authenticated by a per-call ``stimulir_api_key`` argument:

- ``usage.summary`` — aggregate ``usage_events`` over a ``day`` / ``week`` /
  ``month`` window, grouped by ``provider`` / ``model`` / ``mode``.

Output mirrors ``app.api.v1.billing._get_hybrie_snapshot`` aggregation shape
but trimmed to what an external dashboard needs and converted from GBP to
pence (integers) so downstream tooling doesn't have to handle floats.

Run with::

    python -m app.mcps.stimulir_observability.server
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Final, Literal

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_async_session
from app.mcps._auth import resolve_workspace
from app.mcps._windows import WindowKey, resolve_window
from app.models.engineering_compute import UsageEvent

logger = logging.getLogger(__name__)

SERVER_NAME: Final[str] = "stimulir-observability"
TOOL_USAGE_SUMMARY: Final[str] = "usage.summary"
ERROR_INVALID_API_KEY: Final[dict[str, str]] = {"error": "invalid_api_key"}

GroupKey = Literal["provider", "model", "mode"]

_GROUP_COLUMN_MAP: Final[dict[str, Any]] = {
    "provider": UsageEvent.provider,
    "model": UsageEvent.model,
    "mode": UsageEvent.mode,
}

_VALID_WINDOWS: Final[set[str]] = {"day", "week", "month"}
_VALID_GROUP_BY: Final[set[str]] = set(_GROUP_COLUMN_MAP.keys())


# ── pure handler ────────────────────────────────────────────────────────


async def handle_usage_summary(
    db: AsyncSession,
    *,
    stimulir_api_key: str,
    window: str = "month",
    group_by: str = "provider",
) -> dict[str, Any]:
    """Aggregate ``usage_events`` for the bearer's workspace.

    Output shape::

        {
            "window": "month",
            "group_by": "provider",
            "period_start": "iso",
            "period_end": "iso",
            "groups": [
                {
                    "key": "openai",
                    "requests": 1234,
                    "input_tokens": 56000,
                    "output_tokens": 12000,
                    "cost_pence": 4520
                }
            ]
        }
    """
    if window not in _VALID_WINDOWS:
        return {"error": "invalid_window", "supplied": window}
    if group_by not in _VALID_GROUP_BY:
        return {"error": "invalid_group_by", "supplied": group_by}

    bearer = await resolve_workspace(db, stimulir_api_key=stimulir_api_key)
    if bearer is None:
        return dict(ERROR_INVALID_API_KEY)

    typed_window: WindowKey = window  # type: ignore[assignment]
    period_start, period_end = resolve_window(typed_window)

    group_column = _GROUP_COLUMN_MAP[group_by]

    stmt = (
        select(
            group_column.label("key"),
            func.count(UsageEvent.id).label("requests"),
            func.coalesce(func.sum(UsageEvent.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(UsageEvent.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(UsageEvent.cost_gbp), 0).label("cost_gbp"),
        )
        .where(UsageEvent.business_profile_id == bearer.business_profile_id)
        .where(UsageEvent.ts >= period_start)
        .where(UsageEvent.ts < period_end)
        .group_by(group_column)
        .order_by(func.coalesce(func.sum(UsageEvent.cost_gbp), 0).desc())
    )

    result = await db.execute(stmt)
    rows = result.all()

    groups: list[dict[str, Any]] = []
    for row in rows:
        cost_gbp = float(row.cost_gbp or 0)
        groups.append(
            {
                "key": row.key,
                "requests": int(row.requests or 0),
                "input_tokens": int(row.input_tokens or 0),
                "output_tokens": int(row.output_tokens or 0),
                "cost_pence": int(round(cost_gbp * 100)),
            }
        )

    return {
        "window": window,
        "group_by": group_by,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "groups": groups,
    }


# ── MCP tool definitions ────────────────────────────────────────────────


def _tool_definitions() -> list[types.Tool]:
    return [
        types.Tool(
            name=TOOL_USAGE_SUMMARY,
            description=(
                "Aggregate Stimulir Console usage_events for the workspace "
                "identified by the presented bearer. Returns request counts, "
                "input/output tokens and cost (in pence) grouped by the "
                "chosen field over the chosen UTC-bounded window."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "stimulir_api_key": {
                        "type": "string",
                        "description": "Stimulir-issued bearer key (hyb_*).",
                    },
                    "window": {
                        "type": "string",
                        "enum": ["day", "week", "month"],
                        "default": "month",
                    },
                    "group_by": {
                        "type": "string",
                        "enum": ["provider", "model", "mode"],
                        "default": "provider",
                    },
                },
                "required": ["stimulir_api_key"],
                "additionalProperties": False,
            },
        ),
    ]


# ── stdio entrypoint ────────────────────────────────────────────────────


def build_server() -> Server:
    """Build the configured MCP server instance.

    Factored out for test introspection — tests can verify tool registration
    without spawning stdio.
    """
    server: Server = Server(SERVER_NAME)

    @server.list_tools()
    async def _list_tools() -> list[types.Tool]:
        return _tool_definitions()

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict[str, Any]) -> list[types.TextContent]:
        async with get_async_session() as db:
            payload = await _dispatch(db, name=name, arguments=arguments or {})
        return [types.TextContent(type="text", text=json.dumps(payload, default=str))]

    return server


async def _dispatch(
    db: AsyncSession,
    *,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Route a validated MCP tool call to the matching pure handler."""
    if name == TOOL_USAGE_SUMMARY:
        return await handle_usage_summary(
            db,
            stimulir_api_key=str(arguments.get("stimulir_api_key", "")),
            window=str(arguments.get("window", "month")),
            group_by=str(arguments.get("group_by", "provider")),
        )
    return {"error": "unknown_tool", "tool": name}


async def _amain() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def main() -> None:
    """Synchronous entrypoint for ``python -m app.mcps.stimulir_observability.server``."""
    try:
        asyncio.run(_amain())
    except KeyboardInterrupt:
        logger.info("stimulir-observability MCP server stopped via SIGINT")


if __name__ == "__main__":
    main()


__all__ = [
    "SERVER_NAME",
    "TOOL_USAGE_SUMMARY",
    "ERROR_INVALID_API_KEY",
    "GroupKey",
    "build_server",
    "handle_usage_summary",
    "main",
]
