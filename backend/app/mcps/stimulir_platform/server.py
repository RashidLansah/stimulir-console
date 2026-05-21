"""Stimulir Platform MCP server entrypoint.

Two tools, both authenticated by a per-call ``stimulir_api_key`` argument:

- ``api_keys.list`` — list Stimulir API keys scoped to the bearer's workspace.
- ``byok.list``     — list BYOK vendor credentials scoped to the bearer's workspace.

Neither tool returns hash / encrypted-secret material under any circumstance.
On invalid or revoked bearer the tool returns a single TextContent containing
``{"error": "invalid_api_key"}``.

Run with::

    python -m app.mcps.stimulir_platform.server
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Final

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_async_session
from app.mcps._auth import resolve_workspace
from app.models.engineering_compute import ApiKey, ByokCredential

logger = logging.getLogger(__name__)

SERVER_NAME: Final[str] = "stimulir-platform"
TOOL_API_KEYS_LIST: Final[str] = "api_keys.list"
TOOL_BYOK_LIST: Final[str] = "byok.list"
ERROR_INVALID_API_KEY: Final[dict[str, str]] = {"error": "invalid_api_key"}


# ── pure handler functions ───────────────────────────────────────────────


async def handle_api_keys_list(
    db: AsyncSession,
    *,
    stimulir_api_key: str,
    include_revoked: bool = False,
) -> dict[str, Any]:
    """Return all API keys for the workspace the bearer belongs to.

    Output shape::

        {
            "api_keys": [
                {
                    "id": "uuid", "name": "...", "prefix": "...", "env": "prod",
                    "created_at": "iso", "last_used_at": "iso|null",
                    "revoked_at": "iso|null", "is_active": true
                }
            ]
        }
    """
    bearer = await resolve_workspace(db, stimulir_api_key=stimulir_api_key)
    if bearer is None:
        return dict(ERROR_INVALID_API_KEY)

    stmt = select(ApiKey).where(ApiKey.business_profile_id == bearer.business_profile_id)
    if not include_revoked:
        stmt = stmt.where(ApiKey.revoked_at.is_(None))
    stmt = stmt.order_by(ApiKey.created_at.desc())

    result = await db.execute(stmt)
    rows = result.scalars().all()

    return {"api_keys": [_serialize_api_key(row) for row in rows]}


async def handle_byok_list(
    db: AsyncSession,
    *,
    stimulir_api_key: str,
) -> dict[str, Any]:
    """Return active BYOK credentials for the workspace the bearer belongs to.

    Output shape::

        {
            "byok_credentials": [
                {
                    "id": "uuid", "provider": "openai", "label": "Prod",
                    "status": "active", "last_verified_at": "iso|null",
                    "created_at": "iso"
                }
            ]
        }
    """
    bearer = await resolve_workspace(db, stimulir_api_key=stimulir_api_key)
    if bearer is None:
        return dict(ERROR_INVALID_API_KEY)

    stmt = (
        select(ByokCredential)
        .where(ByokCredential.business_profile_id == bearer.business_profile_id)
        .where(ByokCredential.status == "active")
        .order_by(ByokCredential.created_at.desc())
    )

    result = await db.execute(stmt)
    rows = result.scalars().all()

    return {"byok_credentials": [_serialize_byok(row) for row in rows]}


# ── serializers (explicit allowlist, never reflective) ──────────────────


def _serialize_api_key(row: ApiKey) -> dict[str, Any]:
    """Serialise an ``ApiKey`` row with an explicit field allowlist.

    Never includes ``api_key_hash``, ``hash_algorithm``, or any other column
    that could be used to forge or replay the key.
    """
    return {
        "id": str(row.id),
        "name": row.name,
        "prefix": row.prefix,
        "env": row.env,
        "created_at": _isoformat(row.created_at),
        "last_used_at": _isoformat(row.last_used_at),
        "revoked_at": _isoformat(row.revoked_at),
        "is_active": row.is_active,
    }


def _serialize_byok(row: ByokCredential) -> dict[str, Any]:
    """Serialise a ``ByokCredential`` row with an explicit field allowlist.

    Never includes ``encrypted_secret`` or ``last_error`` (which can echo back
    raw vendor responses).
    """
    return {
        "id": str(row.id),
        "provider": row.provider,
        "label": row.label,
        "status": row.status,
        "last_verified_at": _isoformat(row.last_verified_at),
        "created_at": _isoformat(row.created_at),
    }


def _isoformat(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


# ── MCP tool definitions ────────────────────────────────────────────────


def _tool_definitions() -> list[types.Tool]:
    return [
        types.Tool(
            name=TOOL_API_KEYS_LIST,
            description=(
                "List Stimulir API keys for the workspace identified by the "
                "presented bearer. Set include_revoked=true to also return "
                "revoked keys (default: false)."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "stimulir_api_key": {
                        "type": "string",
                        "description": "Stimulir-issued bearer key (hyb_*).",
                    },
                    "include_revoked": {
                        "type": "boolean",
                        "default": False,
                    },
                },
                "required": ["stimulir_api_key"],
                "additionalProperties": False,
            },
        ),
        types.Tool(
            name=TOOL_BYOK_LIST,
            description=(
                "List active BYOK vendor credentials for the workspace "
                "identified by the presented bearer. Secrets are never returned."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "stimulir_api_key": {
                        "type": "string",
                        "description": "Stimulir-issued bearer key (hyb_*).",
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
    if name == TOOL_API_KEYS_LIST:
        return await handle_api_keys_list(
            db,
            stimulir_api_key=str(arguments.get("stimulir_api_key", "")),
            include_revoked=bool(arguments.get("include_revoked", False)),
        )
    if name == TOOL_BYOK_LIST:
        return await handle_byok_list(
            db,
            stimulir_api_key=str(arguments.get("stimulir_api_key", "")),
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
    """Synchronous entrypoint for ``python -m app.mcps.stimulir_platform.server``."""
    try:
        asyncio.run(_amain())
    except KeyboardInterrupt:
        logger.info("stimulir-platform MCP server stopped via SIGINT")


if __name__ == "__main__":
    main()


__all__ = [
    "SERVER_NAME",
    "TOOL_API_KEYS_LIST",
    "TOOL_BYOK_LIST",
    "ERROR_INVALID_API_KEY",
    "build_server",
    "handle_api_keys_list",
    "handle_byok_list",
    "main",
]
