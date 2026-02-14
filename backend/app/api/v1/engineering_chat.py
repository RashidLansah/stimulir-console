from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps, rbac
from app.core.database import get_db
from app.models.engineering_ops import EngineeringIntegrationConfig, EngineeringSandboxSession
from app.models.task import BusinessProfile
from app.models.user import ProfileMember
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.sandbox_agent_service import sandbox_agent_service
from app.services.github_app import get_installation_token

logger = logging.getLogger(__name__)
router = APIRouter()


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    mode: str = Field("chat")
    context: Optional[Dict[str, Any]] = None


class ChatResponse(BaseModel):
    success: bool
    content: Optional[str] = None
    error: Optional[str] = None


def _clean_text(value: str) -> str:
    return (value or "").strip()


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    if not messages:
        return ""
    tail = messages[-20:]
    role_labels = {"system": "System", "user": "User", "assistant": "Assistant"}
    parts: List[str] = []
    for msg in tail:
        role = (msg.role or "").lower().strip()
        if role not in role_labels:
            continue
        content = _clean_text(msg.content)
        if not content:
            continue
        # Avoid ballooning artifact markup loops.
        content = re.sub(r"<antArtifact\\b[^>]*>[\\s\\S]*?</antArtifact>", "", content, flags=re.IGNORECASE).strip()
        if not content:
            continue
        parts.append(f"{role_labels[role]}:\\n{content}")
    prompt = "\\n\\n".join(parts).strip()
    return prompt[-30_000:] if len(prompt) > 30_000 else prompt


async def _require_business_access_or_superadmin(
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: dict,
    db_user: Any,
) -> BusinessProfile:
    result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == business_profile_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Business profile not found")

    # superadmin bypass
    if getattr(db_user, "is_superadmin", False):
        return profile

    user_id = UUID(current_user["id"])
    member = await db.execute(
        select(ProfileMember).where(ProfileMember.profile_id == business_profile_id, ProfileMember.user_id == user_id)
    )
    if not member.scalar_one_or_none():
        raise HTTPException(status_code=403, detail="Not authorized for this business profile")
    return profile


def _build_run_command_prompt(command: str, cwd: str, timeout_seconds: int) -> str:
    safe_timeout = max(5, min(int(timeout_seconds), 900))
    return (
        "<developer_worker_request>\\n"
        "  <mode>run_command</mode>\\n"
        "  <instruction>Execute exactly one shell command in the sandbox workspace.</instruction>\\n"
        "  <command><![CDATA[" + command + "]]></command>\\n"
        "  <cwd>" + cwd + "</cwd>\\n"
        "  <timeout_seconds>" + str(safe_timeout) + "</timeout_seconds>\\n"
        "  <rules>\\n"
        "    <rule>Run only the provided command once and do not chain additional commands.</rule>\\n"
        "    <rule>If the command is destructive or unsafe, refuse execution and explain in STATUS.</rule>\\n"
        "    <rule>Return plain text only in the exact section order below.</rule>\\n"
        "  </rules>\\n"
        "  <response_format>\\n"
        "COMMAND:\\n"
        f"{command}\\n"
        "EXIT_CODE:\\n"
        "<integer_or_unknown>\\n"
        "STDOUT:\\n"
        "<captured stdout>\\n"
        "STDERR:\\n"
        "<captured stderr>\\n"
        "STATUS:\\n"
        "<single short line>\\n"
        "  </response_format>\\n"
        "</developer_worker_request>"
    )


async def _bootstrap_mcp_files(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    sandbox_session_id: str,
) -> None:
    # If we don't have an encryption key, we can't hydrate tokens into the sandbox config.
    if not has_configured_key():
        logger.warning("Skipping MCP bootstrap: INTEGRATION_ENCRYPTION_KEY not configured")
        return

    result = await db.execute(
        select(EngineeringIntegrationConfig).where(EngineeringIntegrationConfig.business_profile_id == business_profile_id)
    )
    rows = result.scalars().all()
    enabled = [r for r in rows if r.enabled and r.token_encrypted]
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
        "Stimulir EngineeringOps MCP config\\n"
        "\\n"
        "This file is written by Stimulir Console to enable MCP tools for EngineeringOps.\\n"
        "\\n"
        "Config path: /workspace/.stimulir/mcp.json\\n"
        "Only enabled integrations with configured tokens are included.\\n"
        "\\n"
        "If your agent/runtime supports MCP, load that config and expose tools accordingly.\\n"
    )

    # Write using a single command (python heredoc) to satisfy the sandbox-agent command runner constraints.
    py = (
        "import os\\n"
        "os.makedirs('/workspace/.stimulir', exist_ok=True)\\n"
        f"open('/workspace/.stimulir/mcp.json','w',encoding='utf-8').write({mcp_json!r})\\n"
        f"open('/workspace/.stimulir/mcp.README.txt','w',encoding='utf-8').write({readme!r})\\n"
        "print('ok')\\n"
    )
    command = "python3 - <<'PY'\\n" + py + "PY"
    prompt = _build_run_command_prompt(command=command, cwd="/workspace", timeout_seconds=45)

    try:
        async for _ in sandbox_agent_service.iter_prompt_events(
            sandbox_session_id=sandbox_session_id,
            prompt=prompt,
            timeout_seconds=60,
        ):
            # Best-effort bootstrap: consume the stream to completion.
            pass
    except Exception as exc:
        logger.warning("MCP bootstrap failed for session %s: %s", sandbox_session_id, exc)


def _engineering_system_preamble(
    *,
    business_profile_id: str,
) -> str:
    return (
        "You are the Stimulir EngineeringOps agent.\\n"
        "\\n"
        "Tools (MCP):\\n"
        "- If MCP is available in your runtime, load config at /workspace/.stimulir/mcp.json\\n"
        "- Only use tools that are enabled for this business and respect repo/project scope.\\n"
        "\\n"
        "Safety rules:\\n"
        "- Ask before making destructive external changes (closing issues, deleting branches, etc.).\\n"
        "- Prefer read-only queries first.\\n"
        "\\n"
        f"Business profile: {business_profile_id}\\n"
    )


@router.post("/chat", response_model=ChatResponse)
async def engineering_chat(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user: Any = Depends(rbac.get_db_user),
):
    # Non-streaming convenience wrapper: collect stream and return full text.
    chunks: List[str] = []

    async for chunk in _engineering_chat_stream_impl(request, db, current_user, db_user):
        chunks.append(chunk)

    return ChatResponse(success=True, content="".join(chunks))


@router.post("/chat/stream")
async def engineering_chat_stream(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user: Any = Depends(rbac.get_db_user),
):
    logger.info(
        "engineering_chat_stream start mode=%s message_count=%s",
        request.mode,
        len(request.messages or []),
    )
    async def gen() -> AsyncGenerator[str, None]:
        import asyncio
        import time

        keepalive_seconds = 10
        first_token_timeout_seconds = 30
        total_timeout_seconds = 180
        started_at = time.monotonic()
        saw_any_token = False

        # First byte immediately.
        yield f"data: {json.dumps({'type': 'status', 'status': 'starting'})}\n\n"

        queue: "asyncio.Queue[str | None]" = asyncio.Queue()

        async def _producer():
            try:
                async for chunk in _engineering_chat_stream_impl(request, db, current_user, db_user):
                    await queue.put(chunk)
            finally:
                await queue.put(None)

        producer_task = asyncio.create_task(_producer())

        async def _cancel(reason: str):
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass
            yield f"data: {json.dumps({'type': 'error', 'error': reason})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        try:
            while True:
                now = time.monotonic()
                if now - started_at > total_timeout_seconds:
                    async for line in _cancel("Request timed out (server). Please retry."):
                        yield line
                    return

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'ping'})}\n\n"
                    if not saw_any_token and (time.monotonic() - started_at) > first_token_timeout_seconds:
                        async for line in _cancel("No response from agent (timeout). Please retry."):
                            yield line
                        return
                    continue

                if item is None:
                    break

                if item:
                    saw_any_token = True
                    payload = {"type": "content", "content": item}
                    yield f"data: {json.dumps(payload)}\n\n"

            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            msg = str(exc) or "Engineering chat failed"
            yield f"data: {json.dumps({'type': 'error', 'error': msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        finally:
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass

    return StreamingResponse(gen(), media_type="text/event-stream")


async def _engineering_chat_stream_impl(
    request: ChatRequest,
    db: AsyncSession,
    current_user: dict,
    db_user: Any,
) -> AsyncGenerator[str, None]:
    ctx = request.context or {}
    business_profile_id_raw = str(ctx.get("business_profile_id") or "").strip()
    if not business_profile_id_raw:
        raise HTTPException(status_code=400, detail="Missing context.business_profile_id")
    business_profile_id = UUID(business_profile_id_raw)

    await _require_business_access_or_superadmin(db, business_profile_id, current_user, db_user)

    chat_session_id = str(ctx.get("chat_session_id") or "").strip()
    if not chat_session_id:
        # Stable fallback per scope
        chat_session_id = f"{ctx.get('task_id') or 'unknown'}:{ctx.get('month_key') or 'na'}:{ctx.get('thread_type') or 'thread'}"

    user_id = UUID(current_user["id"])

    # Find or create sandbox session mapping.
    result = await db.execute(
        select(EngineeringSandboxSession).where(
            EngineeringSandboxSession.user_id == user_id,
            EngineeringSandboxSession.business_profile_id == business_profile_id,
            EngineeringSandboxSession.chat_session_id == chat_session_id,
        )
    )
    mapping = result.scalar_one_or_none()
    created = False
    if not mapping:
        mapping = EngineeringSandboxSession(
            user_id=user_id,
            business_profile_id=business_profile_id,
            chat_session_id=chat_session_id,
            sandbox_session_id=f"engchat-{uuid4().hex[:12]}",
            last_used_at=datetime.utcnow(),
        )
        db.add(mapping)
        await db.commit()
        await db.refresh(mapping)
        created = True
    else:
        mapping.last_used_at = datetime.utcnow()
        await db.commit()

    sandbox_session_id = mapping.sandbox_session_id
    await sandbox_agent_service.ensure_remote_session(sandbox_session_id)

    if created:
        await _bootstrap_mcp_files(db, business_profile_id=business_profile_id, sandbox_session_id=sandbox_session_id)

    preamble = _engineering_system_preamble(business_profile_id=str(business_profile_id))
    prompt = preamble + "\\n\\n" + _build_prompt_from_messages(request.messages)

    async for event in sandbox_agent_service.iter_prompt_events(
        sandbox_session_id=sandbox_session_id,
        prompt=prompt,
        timeout_seconds=120,
    ):
        if not isinstance(event, dict):
            continue
        if str(event.get("type") or "") == "item.delta":
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            delta = str(data.get("delta") or event.get("delta") or "")
            if delta:
                yield delta
