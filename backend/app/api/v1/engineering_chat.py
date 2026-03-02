from __future__ import annotations

import json
import logging
import re
import contextlib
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
from app.services.persona_router import PersonaSelection, select_persona
from app.services.prompt_assembly import assemble_prompt
from app.services.prompt_calibration import build_prompt_calibration_variables
from app.services.response_quality_gate import (
    QualityFailureCode,
    QualityGateError,
    enforce_quality,
)
from app.services.growth_llm import get_growth_llm
from app.services.sandbox_agent_service import sandbox_agent_service
from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator
from app.services.context_studio_artifacts import (
    _extract_unclosed_artifact_from_text,
    artifact_is_valid,
    extract_artifacts_from_text,
    looks_like_html_style_fragment,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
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
    model: Optional[str] = None
    error_code: Optional[str] = None
    trace_id: Optional[str] = None
    provider: Optional[str] = None
    quality_failures: Optional[List[str]] = None


DEFAULT_PROVIDER = "sandbox-agent/opencode"
# Match current HybrIE catalog for MiniMaxAI/MiniMax-M2.1.
MAX_CONTEXT_WINDOW_TOKENS = 256_000
MAX_CONTEXT_PROMPT_CHARS = MAX_CONTEXT_WINDOW_TOKENS * 4  # rough char->token budget
MAX_OUTPUT_TOKENS = 32_000
STREAM_KEEPALIVE_SECONDS = 10
STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS = 120
STREAM_TOTAL_TIMEOUT_SECONDS = 600


def _quality_failures_to_strings(values: Optional[List[QualityFailureCode]]) -> Optional[List[str]]:
    if not values:
        return None
    return [v.value if isinstance(v, QualityFailureCode) else str(v) for v in values]


def _build_chat_error(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> ChatResponse:
    return ChatResponse(
        success=False,
        error=error,
        model=model,
        error_code=error_code,
        trace_id=trace_id,
        provider=DEFAULT_PROVIDER,
        quality_failures=_quality_failures_to_strings(quality_failures),
    )


def _build_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> Dict[str, Any]:
    return {
        "type": "error",
        "error": error,
        "error_code": error_code,
        "trace_id": trace_id,
        "provider": DEFAULT_PROVIDER,
        "model": model,
        "quality_failures": _quality_failures_to_strings(quality_failures),
    }


def _clean_text(value: str) -> str:
    return (value or "").strip()


def redact_reasoning_text(value: str) -> str:
    # Keep reasoning human-readable while stripping control chars that can
    # degrade SSE/message rendering.
    cleaned = "".join(ch for ch in str(value or "") if ord(ch) >= 32 or ch in {"\n", "\t", "\r"})
    return cleaned


def _looks_like_trivial_chat(prompt: str) -> bool:
    text = (prompt or "").strip().lower()
    if not text:
        return True
    if len(text) > 140:
        return False
    return bool(
        re.match(r"^(hi|hello|hey|thanks|thank you|yo|howdy)\b", text)
        or re.search(r"\b(what can you do|capabilit|who are you)\b", text)
        or re.search(
            r"\b(tell me about (this|the) (task|issue)|what(?:'s| is) (this|the) (task|issue)|"
            r"summari[sz]e (this|the) (task|issue)|explain (this|the) (task|issue))\b",
            text,
        )
    )


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    if not messages:
        return ""
    tail = messages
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
    if len(prompt) > MAX_CONTEXT_PROMPT_CHARS:
        return prompt[-MAX_CONTEXT_PROMPT_CHARS:]
    return prompt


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
    return "text/markdown"


def _context_with_artifact_flags(
    context: Optional[Dict[str, Any]],
    *,
    require_artifact: bool,
    preferred_artifact_type: Optional[str] = None,
) -> Dict[str, Any]:
    ctx = dict(context or {})
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        ctx[key] = require_artifact
    if preferred_artifact_type:
        for key in ("artifact_type", "artifactType"):
            ctx[key] = preferred_artifact_type
    return ctx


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


def _engineering_response_augmentation(
    *,
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
) -> str:
    parts: List[str] = []

    parts.append(
        "<engagement_contract>\n"
        "Voice and engagement requirements:\n"
        "- Sound like a principal engineer in incident/delivery review, not a status template.\n"
        "- Lead with the operating call (ship, hold, escalate, unblock) in natural language.\n"
        "- Name the business stake explicitly (delivery risk, incident impact, SLA/customer exposure).\n"
        "- Use expressive markdown structure (section labels, bold highlights, readable spacing).\n"
        "- Keep cadence human and decisive: diagnosis first, then the move.\n"
        "- Be as detailed as needed; do not compress useful analysis just to be brief.\n"
        "</engagement_contract>"
    )

    artifact_wrapper = (
        f"For this request, artifact type MUST be {preferred_artifact_type}\n"
        "Artifact wrapper contract (do not repeat these rules in your answer):\n"
        "- Output exactly ONE <antArtifact identifier=\"...\" type=\"...\" title=\"...\"> block.\n"
        "- Required attributes: identifier, type, title (double-quoted).\n"
        "- Always include the closing </antArtifact> tag.\n"
        "- No antArtifactContent tags. No ``` code fences.\n"
        "- If type=\"text/html\": raw HTML with inline CSS only. FORBIDDEN: markdown (##, **, |---|).\n"
        "- If type=\"text/markdown\": markdown only. FORBIDDEN: HTML tags (<div>, <style>, <table>).\n"
    )

    if require_artifact:
        parts.append(
            "<artifact_contract>\n"
            "This request requires an artifact in your response.\n"
            "- Primary deliverable: one canonical artifact block.\n"
            "- Chat commentary is mandatory and must be streamed before artifact output.\n"
            "- Use clear markdown sections and include: stance, business stake, confidence reason, next action.\n"
            "- Include concrete engineering signals (counts of blockers/issues/PRs, severity/status).\n"
            f"{artifact_wrapper}"
            "- The artifact IS the deliverable. Do not duplicate full artifact content in chat.\n"
            "- Never output text after </antArtifact>.\n"
            "</artifact_contract>"
        )
    else:
        parts.append(
            "<artifact_contract>\n"
            "Default to normal chat for this turn.\n"
            "- Artifact output is disallowed unless this turn explicitly requires it.\n"
            "- Do NOT emit <antArtifact> markup, HTML artifact wrappers, or artifact-only payloads.\n"
            "- For engineering chat answers, include clear markdown sections with:\n"
            "  - Stance: ...\n"
            "  - Business stake: ...\n"
            "  - Confidence reason: ... because ...\n"
            "  - Next action: ...\n"
            "</artifact_contract>"
        )

    if visualization_required:
        parts.append(
            "This request needs visual output. Include status distribution and at least one ranked issue/PR table."
        )

    return "\n\n".join(parts)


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


async def _build_engineering_assembled_prompt(
    db: AsyncSession,
    *,
    business_profile_id: str,
    context: Optional[Dict[str, Any]] = None,
    persona_selection: PersonaSelection,
    profile_name: Optional[str] = None,
    profile_industry: Optional[str] = None,
) -> str:
    """Build engineering system prompt using modular assembly."""
    ctx = context or {}
    require_artifact = _explicit_artifact_required(ctx)
    preferred_artifact_type = _preferred_artifact_type(ctx)
    visualization_required = bool(ctx.get("visualization_required")) or (
        str(ctx.get("output_style") or "").strip().lower() == "dashboard"
    )
    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags_line = ", ".join(tool_tags[:12]) if tool_tags else "none"

    calibration_vars = build_prompt_calibration_variables(
        "engineering_ops",
        ctx,
        profile_name=profile_name,
        profile_industry=profile_industry,
    )

    variables = {
        "business_profile_id": business_profile_id,
        "tool_tags": tool_tags_line,
        "workspace_domain": "engineering_ops",
        "require_artifact": str(require_artifact),
        "preferred_artifact_type": preferred_artifact_type,
        "visualization_required": str(visualization_required),
        "persona_mode": persona_selection.mode,
        "persona_focus": persona_selection.focus,
        "persona_goal": persona_selection.goal,
        "persona_selection_reason": persona_selection.selection_reason,
        "quality_requirements": (
            "Mandatory: stance + business stake + confidence reason + next action. "
            "Reject generic phrasing and duplicated artifact/chat bodies. "
            "Use readable markdown structure for substantive responses."
        ),
        "artifact_policy": (
            "Artifact only when explicitly requested or required by operation context. "
            "Chat provides interpretation/recommendation; artifact provides reusable deliverable."
        ),
        **calibration_vars,
    }
    runtime_context = {
        "domain": "engineering_ops",
        "operation_type": str(ctx.get("operation_type") or ""),
        "month_key": str(ctx.get("month_key") or ""),
        "thread_type": str(ctx.get("thread_type") or ""),
        "tool_tags": tool_tags_line,
        "persona_mode": persona_selection.mode,
    }
    for key in ("company_name", "industry", "primary_objective", "urgency_window", "decision_style"):
        value = str(calibration_vars.get(key) or "").strip()
        if value and value.lower() != "unspecified":
            runtime_context[key] = value
    assembled = await assemble_prompt(
        db,
        domain="engineering_ops",
        variables=variables,
        runtime_context=runtime_context,
    )
    if not assembled.strip():
        raise RuntimeError("Prompt assembly failed: empty engineering base prompt.")
    augmentation = _engineering_response_augmentation(
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )
    return f"{assembled}\n\n{augmentation}"


@router.post("/chat", response_model=ChatResponse)
async def engineering_chat(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user: Any = Depends(rbac.get_db_user),
):
    model_name = getattr(settings, "SANDBOX_AGENT_DEFAULT_MODEL", None)
    user_messages = [m for m in request.messages if (m.role or "").lower() == "user"]
    if not user_messages:
        return _build_chat_error(
            error="No user message provided",
            error_code="invalid_request",
            model=model_name,
            trace_id=None,
        )
    last_user_message = user_messages[-1].content
    persona_selection = select_persona(
        "engineering_ops",
        user_prompt=last_user_message,
        context=request.context or {},
    )
    ctx = request.context or {}
    allow_sandbox_chat_execution = bool(ctx.get("sandbox_chat_execution"))

    if allow_sandbox_chat_execution:
        # Non-streaming convenience wrapper: collect stream and return full text.
        chunks: List[str] = []
        async for chunk in _engineering_chat_stream_impl(
            request,
            db,
            current_user,
            db_user,
            persona_selection=persona_selection,
        ):
            chunks.append(chunk)
        content = "".join(chunks)
    else:
        # Default policy: keep engineering chat non-sandbox. Coding execution is
        # triggered explicitly via approve/swipe dispatch flow.
        business_profile_id_raw = str(
            ctx.get("business_profile_id")
            or ctx.get("businessProfileId")
            or ""
        ).strip()
        if not business_profile_id_raw:
            return _build_chat_error(
                error="Missing context.business_profile_id",
                error_code="invalid_request",
                model=model_name,
                trace_id=None,
            )
        try:
            business_profile_id = UUID(business_profile_id_raw)
        except Exception:
            return _build_chat_error(
                error="Invalid context.business_profile_id",
                error_code="invalid_request",
                model=model_name,
                trace_id=None,
            )

        profile = await _require_business_access_or_superadmin(
            db,
            business_profile_id,
            current_user,
            db_user,
        )
        assembled_system = await _build_engineering_assembled_prompt(
            db,
            business_profile_id=str(business_profile_id),
            context=request.context,
            persona_selection=persona_selection,
            profile_name=str(profile.name or ""),
            profile_industry=str(profile.industry or ""),
        )
        prompt = _build_prompt_from_messages(request.messages) or last_user_message

        llm = get_growth_llm()
        if not llm.is_configured():
            return _build_chat_error(
                error="LLM unavailable: HYBRIE provider is not configured.",
                error_code="llm_unavailable",
                model="unavailable",
                trace_id=None,
            )

        llm_response = await llm.generate(
            prompt=prompt,
            system_prompt=assembled_system or None,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
        )
        if not llm_response.get("success"):
            return _build_chat_error(
                error=str(llm_response.get("message") or llm_response.get("error") or "LLM request failed"),
                error_code="llm_generation_failed",
                model=str(llm_response.get("model") or model_name or "unknown"),
                trace_id=None,
            )
        model_name = str(llm_response.get("model") or model_name or "unknown")
        content = str(llm_response.get("content") or "")
    require_artifact = _explicit_artifact_required(request.context)
    preferred_type = _preferred_artifact_type(request.context)
    artifact_allowed = require_artifact
    artifact: Optional[Dict[str, Any]] = None
    trace_id: Optional[str] = None
    if isinstance(request.context, dict):
        raw_trace = request.context.get("_trace_id")
        trace_id = str(raw_trace) if raw_trace else None

    raw_artifacts = extract_artifacts_from_text(content)
    candidate = raw_artifacts[0] if raw_artifacts else None

    if candidate and not artifact_allowed:
        return _build_chat_error(
            error="Artifact contract violation: artifact returned when artifact output is not allowed.",
            error_code="artifact_contract_violation",
            model=model_name,
            trace_id=trace_id,
        )

    if require_artifact:
        if not candidate:
            return _build_chat_error(
                error=f"Artifact generation failed: model output did not contain a valid {preferred_type} artifact.",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        if candidate.get("type") != preferred_type:
            return _build_chat_error(
                error=f"Artifact generation failed: expected {preferred_type}, got {candidate.get('type') or 'unknown'}.",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        ok, reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
        if not ok:
            return _build_chat_error(
                error=f"Artifact generation failed: invalid artifact payload ({reason}).",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        artifact = candidate

    chat_part = strip_artifact_markup_for_stream(content).strip()
    if artifact:
        chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
        chat_part = strip_meta_lines(chat_part)
        if looks_like_html_style_fragment(chat_part):
            chat_part = ""

    try:
        enforce_quality(
            chat_text=chat_part,
            artifact=artifact,
            artifact_required=require_artifact,
            artifact_allowed=artifact_allowed,
            enforce_required_signals=not _looks_like_trivial_chat(last_user_message),
        )
    except QualityGateError as quality_error:
        return _build_chat_error(
            error="Response failed strict quality gate.",
            error_code="quality_gate_failed",
            model=model_name,
            trace_id=trace_id,
            quality_failures=quality_error.failures,
        )

    final_content = chat_part
    if artifact:
        final_content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

    return ChatResponse(
        success=True,
        content=final_content,
        model=model_name,
        provider=DEFAULT_PROVIDER,
        trace_id=trace_id,
    )


@router.post("/chat/stream")
async def engineering_chat_stream(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user: Any = Depends(rbac.get_db_user),
):
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    model_name = getattr(settings, "SANDBOX_AGENT_DEFAULT_MODEL", None)
    logger.info(
        "engineering_chat_stream start mode=%s message_count=%s",
        request.mode,
        len(request.messages or []),
    )
    user_messages = [m for m in request.messages if (m.role or "").lower() == "user"]
    if not user_messages:
        async def _invalid_request_stream() -> AsyncGenerator[str, None]:
            yield f"data: {json.dumps(_build_sse_error_payload(error='No user message provided', error_code='invalid_request', model=model_name, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_invalid_request_stream(), media_type="text/event-stream", headers=sse_headers)

    last_user_message = user_messages[-1].content
    persona_selection = select_persona(
        "engineering_ops",
        user_prompt=last_user_message,
        context=request.context or {},
    )

    ctx = dict(request.context or {})
    if not bool(ctx.get("sandbox_chat_execution")):
        ctx["sandbox_enabled"] = False
        ctx["sandbox_mode"] = "off"
    use_unified_runtime = bool(getattr(settings, "ENGINEERING_SANDBOX_CHAT_ENABLED", True))
    if use_unified_runtime:
        async def _llm_fallback_stream() -> AsyncGenerator[str, None]:
            llm = get_growth_llm()
            if not llm.is_configured():
                yield f"data: {json.dumps(_build_sse_error_payload(error='LLM unavailable: HYBRIE provider is not configured.', error_code='llm_unavailable', model='unavailable', trace_id=None))}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return
            model = getattr(llm, "model", None) or "unknown"
            system_prompt = ""
            business_profile_id = str(ctx.get("business_profile_id") or "").strip()
            if business_profile_id:
                with contextlib.suppress(Exception):
                    system_prompt = await _build_engineering_assembled_prompt(
                        db,
                        business_profile_id=business_profile_id,
                        context=request.context,
                        persona_selection=persona_selection,
                        profile_name="",
                        profile_industry="",
                    )
            prompt = _build_prompt_from_messages(request.messages) or last_user_message
            yield f"data: {json.dumps({'type': 'status', 'status': 'starting', 'lane': 'llm'})}\n\n"
            yield f"data: {json.dumps({'type': 'phase', 'phase': 'analyzing', 'lane': 'llm'})}\n\n"
            yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
            reasoning_started = False
            async for chunk in llm.generate_stream(
                prompt=prompt,
                system_prompt=system_prompt or None,
                temperature=0.2,
                max_tokens=MAX_OUTPUT_TOKENS,
            ):
                if str(chunk.get("type") or "") == "content":
                    if str(chunk.get("content_kind") or "").strip().lower() == "reasoning":
                        reasoning_delta = redact_reasoning_text(str(chunk.get("content") or ""))
                        if reasoning_delta:
                            if not reasoning_started:
                                reasoning_started = True
                                yield f"data: {json.dumps({'type': 'reasoning_start'})}\n\n"
                            yield f"data: {json.dumps({'type': 'reasoning_delta', 'reasoning': reasoning_delta})}\n\n"
                        continue
                    content = str(chunk.get("content") or "")
                    if content:
                        yield f"data: {json.dumps({'type': 'content', 'content': content})}\n\n"
                    continue
                if str(chunk.get("type") or "") == "error":
                    yield f"data: {json.dumps(_build_sse_error_payload(error=str(chunk.get('error') or 'LLM fallback failed'), error_code='llm_generation_failed', model=model, trace_id=None))}\n\n"
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    return
            if reasoning_started:
                yield f"data: {json.dumps({'type': 'reasoning_done'})}\n\n"
            yield f"data: {json.dumps({'type': 'phase', 'phase': 'finalizing'})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            workspace_tool_runtime_orchestrator.stream_chat_turn(
                domain="engineering",
                context=ctx,
                messages=[message.model_dump() for message in request.messages],
                system_prompt=None,
                db=db,
                current_user=current_user,
                llm_fallback_factory=_llm_fallback_stream,
            ),
            media_type="text/event-stream",
            headers=sse_headers,
        )

    async def gen() -> AsyncGenerator[str, None]:
        import asyncio
        import time

        keepalive_seconds = STREAM_KEEPALIVE_SECONDS
        first_activity_timeout_seconds = STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS
        total_timeout_seconds = STREAM_TOTAL_TIMEOUT_SECONDS
        started_at = time.monotonic()
        saw_provider_activity = False
        require_artifact = _explicit_artifact_required(request.context)
        artifact_allowed = require_artifact
        accumulated = ""
        streamed_visible = ""
        trace_id: Optional[str] = None
        writing_phase_emitted = False
        reasoning_started = False
        reasoning_done_emitted = False
        artifact_stream_meta: Optional[Dict[str, Any]] = None
        artifact_stream_preview = ""
        preferred_type = _preferred_artifact_type(request.context)
        chat_context_override = (
            _context_with_artifact_flags(
                request.context,
                require_artifact=False,
                preferred_artifact_type=preferred_type,
            )
            if require_artifact
            else None
        )

        # First byte immediately.
        yield f"data: {json.dumps({'type': 'status', 'status': 'starting'})}\n\n"
        yield f"data: {json.dumps({'type': 'phase', 'phase': 'analyzing'})}\n\n"
        reasoning_started = True
        yield f"data: {json.dumps({'type': 'reasoning_start'})}\n\n"

        queue: "asyncio.Queue[str | None]" = asyncio.Queue()

        async def _producer():
            try:
                async for chunk in _engineering_chat_stream_impl(
                    request,
                    db,
                    current_user,
                    db_user,
                    persona_selection=persona_selection,
                    context_override=chat_context_override,
                ):
                    await queue.put(chunk)
            finally:
                await queue.put(None)

        producer_task = asyncio.create_task(_producer())

        async def _cancel(
            reason: str,
            *,
            error_code: str,
            quality_failures: Optional[List[QualityFailureCode]] = None,
        ):
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass
            yield f"data: {json.dumps(_build_sse_error_payload(error=reason, error_code=error_code, model=model_name, trace_id=trace_id, quality_failures=quality_failures))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        try:
            while True:
                now = time.monotonic()
                if now - started_at > total_timeout_seconds:
                    async for line in _cancel("Request timed out (server). Please retry.", error_code="stream_timeout"):
                        yield line
                    return

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'ping'})}\n\n"
                    if not saw_provider_activity and (time.monotonic() - started_at) > first_activity_timeout_seconds:
                        async for line in _cancel("No response from agent (timeout). Please retry.", error_code="stream_timeout"):
                            yield line
                        return
                    continue

                if item is None:
                    break

                if not item:
                    continue

                saw_provider_activity = True
                if trace_id is None and isinstance(request.context, dict):
                    raw_trace = request.context.get("_trace_id")
                    trace_id = str(raw_trace) if raw_trace else None

                accumulated += item

                if not require_artifact:
                    if reasoning_started and not reasoning_done_emitted:
                        reasoning_done_emitted = True
                        yield f"data: {json.dumps({'type': 'reasoning_done'})}\n\n"
                    if not writing_phase_emitted:
                        writing_phase_emitted = True
                        yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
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
                    if reasoning_started and not reasoning_done_emitted:
                        reasoning_done_emitted = True
                        yield f"data: {json.dumps({'type': 'reasoning_done'})}\n\n"
                    if not writing_phase_emitted:
                        writing_phase_emitted = True
                        yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
                    payload = {"type": "content", "content": delta}
                    yield f"data: {json.dumps(payload)}\n\n"

            artifact: Optional[Dict[str, Any]] = None
            if reasoning_started and not reasoning_done_emitted:
                reasoning_done_emitted = True
                yield f"data: {json.dumps({'type': 'reasoning_done'})}\n\n"

            chat_part = strip_artifact_markup_for_stream(accumulated).strip()
            if require_artifact:
                chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
                chat_part = strip_meta_lines(chat_part)
                if looks_like_html_style_fragment(chat_part):
                    chat_part = ""

                # Keep chat and artifact lanes decoupled: if chat text did not stream
                # during phase 1, emit finalized chat text before artifact generation.
                if chat_part and not streamed_visible.strip():
                    if not writing_phase_emitted:
                        writing_phase_emitted = True
                        yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
                    streamed_visible = chat_part
                    yield f"data: {json.dumps({'type': 'content', 'content': chat_part})}\n\n"
                elif chat_part and chat_part.startswith(streamed_visible):
                    tail_delta = chat_part[len(streamed_visible) :]
                    if tail_delta:
                        if not writing_phase_emitted:
                            writing_phase_emitted = True
                            yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
                        streamed_visible = chat_part
                        yield f"data: {json.dumps({'type': 'content', 'content': tail_delta})}\n\n"
                elif chat_part and chat_part.strip() != streamed_visible.strip():
                    if not writing_phase_emitted:
                        writing_phase_emitted = True
                        yield f"data: {json.dumps({'type': 'phase', 'phase': 'writing'})}\n\n"
                    rewritten_delta = chat_part if not streamed_visible.strip() else f"\n\n{chat_part}"
                    streamed_visible = f"{streamed_visible}{rewritten_delta}" if streamed_visible else rewritten_delta
                    yield f"data: {json.dumps({'type': 'content', 'content': rewritten_delta})}\n\n"

                yield f"data: {json.dumps({'type': 'phase', 'phase': 'tooling'})}\n\n"
                yield f"data: {json.dumps({'type': 'phase', 'phase': 'validating_artifact'})}\n\n"
                artifact_stream_meta = {
                    "identifier": "generated-artifact",
                    "title": "Generated artifact",
                    "type": preferred_type,
                }
                yield f"data: {json.dumps({'type': 'artifact_start', 'artifact': artifact_stream_meta})}\n\n"

                artifact_context_override = _context_with_artifact_flags(
                    request.context,
                    require_artifact=True,
                    preferred_artifact_type=preferred_type,
                )
                artifact_payload = ""
                artifact_stream_preview = ""
                try:
                    async for artifact_chunk in _engineering_chat_stream_impl(
                        request,
                        db,
                        current_user,
                        db_user,
                        persona_selection=persona_selection,
                        context_override=artifact_context_override,
                    ):
                        if not artifact_chunk:
                            continue
                        artifact_payload += artifact_chunk
                        preview_candidates = extract_artifacts_from_text(artifact_payload)
                        preview_artifact = (
                            preview_candidates[0]
                            if preview_candidates
                            else _extract_unclosed_artifact_from_text(artifact_payload)
                        )
                        if preview_artifact:
                            preview_meta = {
                                "id": preview_artifact.get("id"),
                                "identifier": preview_artifact.get("identifier")
                                or preview_artifact.get("id")
                                or (artifact_stream_meta or {}).get("identifier")
                                or "generated-artifact",
                                "title": preview_artifact.get("title")
                                or (artifact_stream_meta or {}).get("title")
                                or "Generated artifact",
                                "type": preview_artifact.get("type")
                                or (artifact_stream_meta or {}).get("type")
                                or preferred_type,
                            }
                            artifact_stream_meta = preview_meta
                            preview_content = str(preview_artifact.get("content") or "")
                            if preview_content:
                                if preview_content.startswith(artifact_stream_preview):
                                    artifact_delta = preview_content[len(artifact_stream_preview) :]
                                else:
                                    artifact_delta = preview_content
                                if artifact_delta:
                                    artifact_stream_preview = preview_content
                                    yield (
                                        "data: "
                                        + json.dumps(
                                            {
                                                "type": "artifact_delta",
                                                "artifact": {
                                                    **preview_meta,
                                                    "content": artifact_delta,
                                                },
                                            }
                                        )
                                        + "\n\n"
                                    )
                            continue

                        raw_visible = strip_artifact_markup_for_stream(artifact_payload)
                        if raw_visible.startswith(artifact_stream_preview):
                            artifact_delta = raw_visible[len(artifact_stream_preview) :]
                        else:
                            artifact_delta = raw_visible
                        if artifact_delta:
                            artifact_stream_preview = raw_visible
                            yield (
                                "data: "
                                + json.dumps(
                                    {
                                        "type": "artifact_delta",
                                        "artifact": {
                                            **(artifact_stream_meta or {}),
                                            "content": artifact_delta,
                                        },
                                    }
                                )
                                + "\n\n"
                            )
                except Exception as artifact_exc:
                    async for line in _cancel(
                        f"Artifact generation failed: {artifact_exc}",
                        error_code="llm_generation_failed",
                    ):
                        yield line
                    return

                raw_artifacts = extract_artifacts_from_text(artifact_payload)
                candidate = raw_artifacts[0] if raw_artifacts else _extract_unclosed_artifact_from_text(artifact_payload)
                if not candidate:
                    async for line in _cancel(
                        f"Artifact generation failed: streamed model output did not contain a valid {preferred_type} artifact.",
                        error_code="artifact_contract_violation",
                    ):
                        yield line
                    return
                if candidate.get("type") != preferred_type:
                    async for line in _cancel(
                        f"Artifact generation failed: expected {preferred_type}, got {candidate.get('type') or 'unknown'}.",
                        error_code="artifact_contract_violation",
                    ):
                        yield line
                    return
                ok, reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
                if not ok:
                    async for line in _cancel(
                        f"Artifact generation failed: invalid artifact payload ({reason}).",
                        error_code="artifact_contract_violation",
                    ):
                        yield line
                    return
                artifact = candidate
            else:
                raw_artifacts = extract_artifacts_from_text(accumulated)
                candidate = raw_artifacts[0] if raw_artifacts else None
                if candidate and not artifact_allowed:
                    async for line in _cancel(
                        "Artifact contract violation: artifact returned when artifact output is not allowed.",
                        error_code="artifact_contract_violation",
                    ):
                        yield line
                    return

            # `chat_part` was normalized before artifact generation to preserve
            # the exact same text shown in the chat lane.

            try:
                enforce_quality(
                    chat_text=chat_part,
                    artifact=artifact,
                    artifact_required=require_artifact,
                    artifact_allowed=artifact_allowed,
                    enforce_required_signals=not _looks_like_trivial_chat(last_user_message),
                )
            except QualityGateError as quality_error:
                async for line in _cancel(
                    "Response failed strict quality gate.",
                    error_code="quality_gate_failed",
                    quality_failures=quality_error.failures,
                ):
                    yield line
                return

            if artifact:
                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"

            yield f"data: {json.dumps({'type': 'phase', 'phase': 'finalizing'})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            msg = str(exc) or "Engineering chat failed"
            async for line in _cancel(msg, error_code="internal_error"):
                yield line
        finally:
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers=sse_headers,
    )


async def _engineering_chat_stream_impl(
    request: ChatRequest,
    db: AsyncSession,
    current_user: dict,
    db_user: Any,
    *,
    persona_selection: PersonaSelection,
    context_override: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[str, None]:
    ctx = dict(request.context or {})
    if context_override:
        ctx.update(context_override)
    business_profile_id_raw = str(ctx.get("business_profile_id") or "").strip()
    if not business_profile_id_raw:
        raise HTTPException(status_code=400, detail="Missing context.business_profile_id")
    business_profile_id = UUID(business_profile_id_raw)

    profile = await _require_business_access_or_superadmin(db, business_profile_id, current_user, db_user)

    chat_session_id = str(ctx.get("chat_session_id") or "").strip()
    if not chat_session_id:
        # Stable deterministic session key per scope.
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

    assembled_system = await _build_engineering_assembled_prompt(
        db,
        business_profile_id=str(business_profile_id),
        context=request.context,
        persona_selection=persona_selection,
        profile_name=str(profile.name or ""),
        profile_industry=str(profile.industry or ""),
    )
    prompt = assembled_system + "\\n\\n" + _build_prompt_from_messages(request.messages)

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
        if isinstance(request.context, dict) and trace.chat is not None:
            request.context["_trace_id"] = str(trace.chat.id)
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
