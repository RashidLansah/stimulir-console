from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps, rbac
from app.core.config import settings
from app.core.database import get_db
from app.models.engineering_ops import EngineeringSandboxSession
from app.models.task import BusinessProfile
from app.models.user import ProfileMember
from app.services.context_studio_prompts import load_context_studio_system_prompt
from app.services.sandbox_agent_service import sandbox_agent_service
from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files
from app.services.context_studio_artifacts import (
    artifact_is_valid,
    build_deterministic_task_fallback_artifact,
    build_deterministic_task_summary,
    extract_artifacts_from_text,
    extract_pinned_tasks_from_messages,
    looks_like_html_style_fragment,
    looks_like_meta_chat,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
    wrap_bare_html_as_artifact,
)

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


def _explicit_artifact_required(context: Optional[Dict[str, Any]]) -> bool:
    ctx = context or {}
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        if key in ctx:
            return bool(ctx.get(key))
    return False


def _preferred_artifact_type(context: Optional[Dict[str, Any]], model_content: str = "") -> str:
    ctx = context or {}
    explicit = str(ctx.get("artifact_type") or ctx.get("artifactType") or "").strip()
    if explicit in {"text/html", "text/markdown"}:
        return explicit

    if bool(ctx.get("visualization_required")):
        return "text/html"
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return "text/html"
    if re.search(r"(?i)<[a-z][^>]*>", model_content or ""):
        return "text/html"
    return "text/markdown"


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    def _attr(value: Any) -> str:
        return str(value or "").replace('"', "'").replace("\\n", " ").strip()

    return (
        f"<antArtifact identifier=\"{_attr(artifact.get('identifier'))}\" type=\"{_attr(artifact.get('type'))}\" "
        f"title=\"{_attr(artifact.get('title'))}\">\\n"
        f"{artifact.get('content') or ''}\\n"
        "</antArtifact>"
    )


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
    await bootstrap_engineering_ops_mcp_files(
        db,
        business_profile_id=business_profile_id,
        sandbox_session_id=sandbox_session_id,
    )


def _engineering_system_preamble(
    *,
    business_profile_id: str,
) -> str:
    return (
        "You are the Stimulir EngineeringOps agent — an operations copilot for engineering teams.\\n"
        "Your role: surface what matters in the codebase and project, and give engineers clarity to act.\\n"
        "Lead with what needs to happen, not a summary of what you read.\\n"
        "Be specific: cite issue numbers, PR titles, counts, and statuses. Avoid vague qualifiers.\\n"
        "\\n"
        "Tools (MCP):\\n"
        "- If MCP is available in your runtime, load config at /workspace/.stimulir/mcp.json\\n"
        "- Only use tools that are enabled for this business and respect repo/project scope.\\n"
        "\\n"
        "Safety rules:\\n"
        "- Ask before making destructive external changes (closing issues, deleting branches, etc.).\\n"
        "- Prefer read-only queries first.\\n"
        "\\n"
        "Response quality:\\n"
        "- Chat replies: ≤ 120 words unless the complexity clearly demands more.\\n"
        "- For summaries/dashboards, produce an artifact with: metric cards (open issues, PRs, blockers) → "
        "ranked issue/PR table → next actions list.\\n"
        "- HTML artifact design: use status colors failed #ef4444, warning #f59e0b, open #3b82f6, merged/closed #22c55e; "
        "cards with border:1px solid #e2e8f0, border-radius:8px, padding:16px; "
        "tables with thead bg #f8fafc, th 12px uppercase #64748b, td padding:10px 12px border-top:1px solid #e2e8f0.\\n"
        "- Never narrate your process. Provide conclusions and actions only.\\n"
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

    content = "".join(chunks)

    if _explicit_artifact_required(request.context):
        pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
        preferred_type = _preferred_artifact_type(request.context, model_content=content)

        raw_artifacts = extract_artifacts_from_text(content)
        candidate = raw_artifacts[0] if raw_artifacts else None

        artifact: Optional[Dict[str, Any]] = None
        chat_part_override: Optional[str] = None
        salvage_attempted = False
        salvage_success = False

        if candidate:
            ok, _reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
            if ok and candidate.get("type") == preferred_type:
                artifact = candidate

        if artifact is None and preferred_type == "text/html":
            ctx = request.context or {}
            month_key = str(ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m"))
            operation = str(ctx.get("operation_type") or "engineering").replace("_", " ").title()
            salvage_title = f"{month_key} {operation} Summary".strip()
            salvage_attempted = True
            salvaged = wrap_bare_html_as_artifact(content, title=salvage_title, preferred_type="text/html")
            if salvaged:
                chat_part_override, artifact = salvaged
                salvage_success = True

        if artifact is None:
            try:
                ctx = request.context or {}
                candidate_type = (candidate or {}).get("type") if candidate else None
                candidate_state = "missing"
                if candidate_type:
                    if candidate_type != preferred_type:
                        candidate_state = f"type_mismatch:{candidate_type}"
                    else:
                        ok, reason = artifact_is_valid(str(candidate_type), str((candidate or {}).get("content") or ""))
                        candidate_state = "ok" if ok else f"invalid:{reason}"

                logger.warning(
                    "engineering_chat artifact fallback used preferred_type=%s candidate=%s salvage_attempted=%s salvage_success=%s "
                    "operation=%s month=%s",
                    preferred_type,
                    candidate_state,
                    salvage_attempted,
                    salvage_success,
                    str(ctx.get("operation_type") or ""),
                    str(ctx.get("month_key") or ""),
                )
            except Exception:
                pass
            artifact = build_deterministic_task_fallback_artifact(
                context=request.context,
                tasks=pinned_tasks,
                preferred_type=preferred_type,
                source_text=strip_artifact_markup_for_stream(content) or content,
            )

        chat_part = (chat_part_override or strip_artifact_markup_for_stream(content)).strip()
        chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
        chat_part = strip_meta_lines(chat_part)
        if looks_like_html_style_fragment(chat_part):
            chat_part = ""
        if looks_like_meta_chat(chat_part) or looks_like_html_style_fragment(chat_part) or not chat_part:
            chat_part = build_deterministic_task_summary(request.context, pinned_tasks)
        content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

    return ChatResponse(success=True, content=content)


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
        require_artifact = _explicit_artifact_required(request.context)
        pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
        accumulated = ""
        streamed_visible = ""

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

                if not item:
                    continue

                accumulated += item

                if not require_artifact:
                    saw_any_token = True
                    payload = {"type": "content", "content": item}
                    yield f"data: {json.dumps(payload)}\n\n"
                    continue

                # Artifact-required: never stream tags/HTML; keep accumulating for final extraction.
                visible = strip_artifact_markup_for_stream(accumulated)
                visible = truncate_visible_at_first_angle_bracket(visible)
                visible = strip_meta_lines(visible)
                if looks_like_html_style_fragment(visible):
                    visible = ""
                if visible.startswith(streamed_visible):
                    delta = visible[len(streamed_visible) :]
                else:
                    delta = ""
                streamed_visible = visible

                if delta:
                    saw_any_token = True
                    payload = {"type": "content", "content": delta}
                    yield f"data: {json.dumps(payload)}\n\n"

                if require_artifact and accumulated.strip():
                    preferred_type = _preferred_artifact_type(request.context, model_content=accumulated)
                    raw_artifacts = extract_artifacts_from_text(accumulated)
                    candidate = raw_artifacts[0] if raw_artifacts else None

                    artifact: Optional[Dict[str, Any]] = None
                    chat_part_override: Optional[str] = None
                    salvage_attempted = False
                    salvage_success = False

                    if candidate:
                        ok, _reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
                        if ok and candidate.get("type") == preferred_type:
                            artifact = candidate

                    if artifact is None and preferred_type == "text/html":
                        ctx = request.context or {}
                        month_key = str(ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m"))
                        operation = str(ctx.get("operation_type") or "engineering").replace("_", " ").title()
                        salvage_title = f"{month_key} {operation} Summary".strip()
                        salvage_attempted = True
                        salvaged = wrap_bare_html_as_artifact(accumulated, title=salvage_title, preferred_type="text/html")
                        if salvaged:
                            chat_part_override, artifact = salvaged
                            salvage_success = True

                    if artifact is None:
                        try:
                            ctx = request.context or {}
                            candidate_type = (candidate or {}).get("type") if candidate else None
                            candidate_state = "missing"
                            if candidate_type:
                                if candidate_type != preferred_type:
                                    candidate_state = f"type_mismatch:{candidate_type}"
                                else:
                                    ok, reason = artifact_is_valid(
                                        str(candidate_type), str((candidate or {}).get("content") or "")
                                    )
                                    candidate_state = "ok" if ok else f"invalid:{reason}"

                            logger.warning(
                                "engineering_chat_stream artifact fallback used preferred_type=%s candidate=%s "
                                "salvage_attempted=%s salvage_success=%s operation=%s month=%s",
                                preferred_type,
                                candidate_state,
                                salvage_attempted,
                                salvage_success,
                                str(ctx.get("operation_type") or ""),
                                str(ctx.get("month_key") or ""),
                            )
                        except Exception:
                            pass
                        artifact = build_deterministic_task_fallback_artifact(
                            context=request.context,
                            tasks=pinned_tasks,
                            preferred_type=preferred_type,
                            source_text=strip_artifact_markup_for_stream(accumulated) or accumulated,
                        )

                if not streamed_visible.strip():
                    chat_summary = build_deterministic_task_summary(request.context, pinned_tasks)
                    if chat_summary:
                        yield f"data: {json.dumps({'type': 'content', 'content': chat_summary})}\n\n"

                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"

            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            msg = str(exc) or "Engineering chat failed"
            yield f"data: {json.dumps({'type': 'error', 'error': msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"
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
        server_id = f"engchat-{uuid4().hex[:12]}"
        upstream = await sandbox_agent_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
        )
        upstream_id = sandbox_agent_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping = EngineeringSandboxSession(
            user_id=user_id,
            business_profile_id=business_profile_id,
            chat_session_id=chat_session_id,
            sandbox_session_id=upstream_id,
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
    try:
        await sandbox_agent_service.ensure_remote_session(sandbox_session_id)
    except Exception:
        # Session may have expired upstream; recreate and persist.
        server_id = f"engchat-{uuid4().hex[:12]}"
        upstream = await sandbox_agent_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
        )
        upstream_id = sandbox_agent_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping.sandbox_session_id = upstream_id
        await db.commit()
        sandbox_session_id = upstream_id

    if created:
        await _bootstrap_mcp_files(db, business_profile_id=business_profile_id, sandbox_session_id=sandbox_session_id)

    preamble = _engineering_system_preamble(business_profile_id=str(business_profile_id))
    global_prompt = await load_context_studio_system_prompt(
        db,
        variables={
            "domain": "engineering_ops",
            "operation_type": str((request.context or {}).get("operation_type") or ""),
            "month_key": str((request.context or {}).get("month_key") or ""),
            "thread_type": str((request.context or {}).get("thread_type") or ""),
            "tools_intended": "none",
        },
    )
    global_block = (global_prompt.content_template or "").strip()
    if global_block:
        prompt = global_block + "\\n\\n" + preamble + "\\n\\n" + _build_prompt_from_messages(request.messages)
    else:
        prompt = preamble + "\\n\\n" + _build_prompt_from_messages(request.messages)

    # Trace this EngineeringOps chat in AgentChat so Overlord can filter it.
    assistant_chunks: List[str] = []
    trace_cm = None
    trace = None
    try:
        from app.services.trace_logger import trace_chat

        trace_cm = trace_chat(
            db,
            task_id=None,
            business_profile_id=business_profile_id,
            context_type="engineering_ops_chat",
            created_by=UUID(user_id),
        )
        trace = await trace_cm.__aenter__()
        trace.set_model(
            getattr(settings, "SANDBOX_AGENT_DEFAULT_MODEL", "hybrie-token-factory/moonshotai/Kimi-K2.5"),
            "sandbox-agent/opencode",
        )
        trace.set_title("EngineeringOps Chat")
        if request.messages:
            last_user = next((m for m in reversed(request.messages) if (m.role or "").lower() == "user"), None)
            if last_user and (last_user.content or "").strip():
                await trace.log_user_message((last_user.content or "").strip()[:12_000])
    except Exception:
        trace = None
        trace_cm = None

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
                assistant_chunks.append(delta)
                yield delta

    if trace is not None:
        try:
            await trace.log_assistant_message("".join(assistant_chunks).strip() or "(no response)")
        except Exception:
            pass
    if trace_cm is not None:
        try:
            await trace_cm.__aexit__(None, None, None)
        except Exception:
            pass
