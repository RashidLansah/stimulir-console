from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.services.github_app import get_installation_token
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.sandbox_agent_service import sandbox_agent_service

logger = logging.getLogger(__name__)


def _clean_text(value: str) -> str:
    return (value or "").strip()


def _build_run_command_prompt(command: str, cwd: str, timeout_seconds: int) -> str:
    safe_timeout = max(5, min(int(timeout_seconds), 900))
    return (
        "<developer_worker_request>\n"
        "  <mode>run_command</mode>\n"
        "  <instruction>Execute exactly one shell command in the sandbox workspace.</instruction>\n"
        "  <command><![CDATA[" + command + "]]></command>\n"
        "  <cwd>" + cwd + "</cwd>\n"
        "  <timeout_seconds>" + str(safe_timeout) + "</timeout_seconds>\n"
        "  <rules>\n"
        "    <rule>Run only the provided command once and do not chain additional commands.</rule>\n"
        "    <rule>If the command is destructive or unsafe, refuse execution and explain in STATUS.</rule>\n"
        "    <rule>Return plain text only in the exact section order below.</rule>\n"
        "  </rules>\n"
        "  <response_format>\n"
        "COMMAND:\n"
        f"{command}\n"
        "EXIT_CODE:\n"
        "<integer_or_unknown>\n"
        "STDOUT:\n"
        "<captured stdout>\n"
        "STDERR:\n"
        "<captured stderr>\n"
        "STATUS:\n"
        "<single short line>\n"
        "  </response_format>\n"
        "</developer_worker_request>"
    )


async def bootstrap_engineering_ops_mcp_files(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    sandbox_session_id: str,
    owner_user_id: Optional[UUID] = None,
) -> None:
    """
    Write /workspace/.stimulir/mcp.json into a sandbox session, scoped to the enabled
    EngineeringIntegrationConfig rows for the given business profile.

    This is best-effort: failures should not break the parent workflow.
    """
    if not has_configured_key():
        logger.warning("Skipping MCP bootstrap: INTEGRATION_ENCRYPTION_KEY not configured")
        return

    query = select(EngineeringIntegrationConfig).where(
        EngineeringIntegrationConfig.business_profile_id == business_profile_id
    )
    if owner_user_id is not None:
        query = query.where(EngineeringIntegrationConfig.owner_user_id == owner_user_id)

    result = await db.execute(query)
    rows = result.scalars().all()
    enabled = []
    for r in rows:
        if not r.enabled:
            continue
        # GitHub can be configured via App installation id (no stored token required).
        if r.provider == "github_mcp" and isinstance(r.config, dict) and r.config.get("installation_id"):
            enabled.append(r)
            continue
        if r.token_encrypted:
            enabled.append(r)
    if not enabled:
        return

    servers: Dict[str, Any] = {}
    for row in enabled:
        token: Optional[str] = None

        # GitHub App path: derive a short-lived installation token from the app credentials.
        if row.provider == "github_mcp" and isinstance(row.config, dict) and row.config.get("installation_id"):
            try:
                tok = await get_installation_token(installation_id=str(row.config.get("installation_id")))
                token = str(tok.get("token") or "").strip() or None
            except Exception:
                token = None

        # Token path (PAT / Linear API key / Notion token).
        if not token:
            try:
                token = decrypt_secret(row.token_encrypted)
            except Exception:
                continue

        if row.provider == "github_mcp":
            servers["github"] = {
                "command": "npx",
                "args": ["-y", "github-mcp-server"],
                "env": {"GITHUB_TOKEN": token},
            }
        elif row.provider == "linear_mcp":
            servers["linear"] = {
                "command": "npx",
                "args": ["-y", "linear-mcp-server"],
                "env": {"LINEAR_API_KEY": token},
            }
        elif row.provider == "notion_mcp":
            servers["notion"] = {
                "command": "node",
                "args": ["notion-mcp-wrapper.js"],
                "env": {"NOTION_TOKEN": token, "NOTION_MCP_URL": getattr(settings, "NOTION_MCP_URL", "https://mcp.notion.com")},
            }

    if not servers:
        return

    mcp_json = json.dumps({"servers": servers}, indent=2, sort_keys=True)
    readme = (
        "Stimulir EngineeringOps MCP config\n"
        "\n"
        "This file is written by Stimulir Console to enable MCP tools for EngineeringOps.\n"
        "\n"
        "Config path: /workspace/.stimulir/mcp.json\n"
        "Only enabled integrations with configured tokens are included.\n"
        "\n"
        "If your agent/runtime supports MCP, load that config and expose tools accordingly.\n"
    )

    # Prefer filesystem API over "run python3" prompts.
    base_url = (getattr(settings, "SANDBOX_AGENT_BASE_URL", "") or "").strip().rstrip("/")
    token = (getattr(settings, "SANDBOX_AGENT_API_KEY", "") or "").strip()
    if not base_url:
        return
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        timeout = httpx.Timeout(10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            # Ensure directory exists
            await client.post(
                f"{base_url}/v1/fs/mkdir",
                params={"path": "/workspace/.stimulir"},
                headers=headers,
            )
            # Write files
            await client.put(
                f"{base_url}/v1/fs/file",
                params={"path": "/workspace/.stimulir/mcp.json"},
                content=mcp_json.encode("utf-8"),
                headers={**headers, "Content-Type": "text/plain"},
            )
            await client.put(
                f"{base_url}/v1/fs/file",
                params={"path": "/workspace/.stimulir/mcp.README.txt"},
                content=readme.encode("utf-8"),
                headers={**headers, "Content-Type": "text/plain"},
            )
    except Exception as exc:
        logger.warning("MCP bootstrap failed for session %s: %s", sandbox_session_id, exc)


async def get_repo_for_linear_team(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    linear_team_id: str,
    owner_user_id: Optional[UUID] = None,
) -> Optional[Dict[str, Any]]:
    """
    Return the matching repo entry from github_mcp config.repos for a Linear team.

    The config.repos list looks like:
        [{ "linear_team_id": "<uuid>", "owner": "org", "name": "repo", "clone_path": "/workspace/repo" }]
    """
    query = select(EngineeringIntegrationConfig).where(
        EngineeringIntegrationConfig.business_profile_id == business_profile_id,
        EngineeringIntegrationConfig.provider == "github_mcp",
        EngineeringIntegrationConfig.enabled.is_(True),
    )
    if owner_user_id is not None:
        query = query.where(EngineeringIntegrationConfig.owner_user_id == owner_user_id)

    result = await db.execute(query)
    row = result.scalar_one_or_none()
    if not row or not isinstance(row.config, dict):
        return None
    for entry in (row.config.get("repos") or []):
        if isinstance(entry, dict) and entry.get("linear_team_id") == str(linear_team_id).strip():
            return entry
    return None


def try_extract_business_profile_id_from_engineering_dev_chat_session_id(chat_session_id: str) -> Optional[UUID]:
    """
    Context Studio embeds Developer Worker with chatSessionId:
      engineering-dev:{userId}:{businessProfileId}:{taskId}
    """
    raw = (chat_session_id or "").strip()
    if not raw.startswith("engineering-dev:"):
        return None
    parts = raw.split(":")
    if len(parts) < 3:
        return None
    # parts[2] is business_profile_id in our convention.
    try:
        return UUID(parts[2])
    except Exception:
        return None
