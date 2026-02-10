"""Finance/Accounting chat endpoints isolated from growth engine routes."""

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.database import get_db
from app.services.growth_llm import get_growth_llm
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)
router = APIRouter()

MANDATORY_OPERATION_TYPES = {
    "month_end_close",
    "reporting",
    "forecasting",
    "board_updates",
}

ARTIFACT_TRIGGER_PATTERNS = [
    re.compile(r"\b(report|summary|plan|checklist|board|forecast|dashboard)\b", re.IGNORECASE),
    re.compile(r"\b(generate|create|draft|produce|build)\b", re.IGNORECASE),
]

HTML_ARTIFACT_TRIGGER_PATTERNS = [
    re.compile(r"\b(chart|graph|plot|visual|visualiz|dashboard|interactive|heatmap|distribution)\b", re.IGNORECASE),
    re.compile(r"\b(html|artifact|presentation|executive\s+view)\b", re.IGNORECASE),
]

SUPPORTED_ARTIFACT_TYPES = {
    "text/markdown",
    "text/html",
    "application/vnd.ant.react",
    "image/svg+xml",
    "application/vnd.ant.mermaid",
}


class ChatMessage(BaseModel):
    role: str = Field(..., description="Message role: user, assistant, system")
    content: str = Field(..., description="Message content")


class ChatRequest(BaseModel):
    messages: List[ChatMessage] = Field(..., description="Conversation history")
    mode: str = Field("chat", description="Agent mode: chat, browser, code, auto")
    context: Optional[Dict[str, Any]] = Field(None, description="Finance operation context")


class ChatResponse(BaseModel):
    success: bool
    content: Optional[str] = None
    error: Optional[str] = None
    model: Optional[str] = None


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "artifact").strip().lower()).strip("-")
    return slug or "artifact"


def _clean_artifact_body(content: str) -> str:
    cleaned = (content or "").strip()
    cleaned = re.sub(r"^<\/?antArtifactContent>\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*<\/?antArtifactContent>$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*/\s*<antArtifact>\s*$", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    return cleaned.strip()


def _normalize_artifact(raw: Dict[str, Any], fallback_title: str = "Generated artifact") -> Dict[str, Any]:
    title = (raw.get("title") or fallback_title).strip()
    identifier = (raw.get("identifier") or raw.get("id") or _slugify(title)).strip()
    artifact_type = (raw.get("type") or "text/markdown").strip()
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        artifact_type = "text/markdown"

    return {
        "id": raw.get("id") or identifier,
        "identifier": identifier,
        "title": title,
        "type": artifact_type,
        "content": _clean_artifact_body(str(raw.get("content") or "")),
    }


def _operation_type_from_context(context: Optional[Dict[str, Any]]) -> Optional[str]:
    return (context or {}).get("operation_type")


def _artifact_required(context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = "") -> bool:
    operation_type = _operation_type_from_context(context)
    if operation_type in MANDATORY_OPERATION_TYPES:
        return True

    text = f"{user_prompt}\n{model_content}"
    return any(pattern.search(text) for pattern in ARTIFACT_TRIGGER_PATTERNS)


def _preferred_artifact_type(
    context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = ""
) -> str:
    ctx = context or {}
    explicit_type = str(ctx.get("artifact_type") or "").strip()
    if explicit_type in SUPPORTED_ARTIFACT_TYPES:
        return explicit_type

    if ctx.get("visualization_required") is True:
        return "text/html"

    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return "text/html"

    text = f"{user_prompt}\n{model_content}"
    if any(pattern.search(text) for pattern in HTML_ARTIFACT_TRIGGER_PATTERNS):
        return "text/html"

    return "text/markdown"


def _fallback_artifact(
    context: Optional[Dict[str, Any]], source_text: str, preferred_type: str = "text/markdown"
) -> Dict[str, Any]:
    ctx = context or {}
    month_key = ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m")
    operation = (ctx.get("operation_type") or "reporting").replace("_", " ").title()
    title = f"{month_key} {operation} Summary"
    body = source_text.strip() or "No additional detail was provided by the model."

    if preferred_type == "text/html":
        html = (
            "<section style=\"font-family:Manrope,Arial,sans-serif;color:#1f2937;line-height:1.55\">"
            f"<h1 style=\"margin:0 0 12px;font-size:22px\">{title}</h1>"
            "<div style=\"padding:14px;border:1px solid #e5e7eb;border-radius:12px;background:#f9fafb\">"
            "<h2 style=\"margin:0 0 8px;font-size:16px\">Executive Notes</h2>"
            f"<p style=\"margin:0;white-space:pre-wrap\">{body}</p>"
            "</div>"
            "</section>"
        )
        return _normalize_artifact(
            {
                "identifier": _slugify(title),
                "title": title,
                "type": "text/html",
                "content": html,
            },
            fallback_title=title,
        )

    markdown = f"## {title}\n\n{body}\n"
    return _normalize_artifact(
        {
            "identifier": _slugify(title),
            "title": title,
            "type": "text/markdown",
            "content": markdown,
        },
        fallback_title=title,
    )


def _extract_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    if not content:
        return []

    artifacts: List[Dict[str, Any]] = []
    ant_pattern = re.compile(r"<antArtifact([^>]*)>([\s\S]*?)</antArtifact>", re.IGNORECASE)
    for match in ant_pattern.finditer(content):
        attrs = match.group(1) or ""
        body = (match.group(2) or "").strip()

        def _attr(name: str) -> Optional[str]:
            found = re.search(rf"\b{name}=\"([^\"]+)\"", attrs)
            return found.group(1) if found else None

        artifacts.append(
            _normalize_artifact(
                {
                    "id": _attr("id"),
                    "identifier": _attr("identifier") or _attr("id"),
                    "title": _attr("title") or "Generated artifact",
                    "type": _attr("type") or "text/markdown",
                    "content": body,
                }
            )
        )

    # Heuristic fallback for malformed wrapper variants
    if not artifacts:
        malformed = re.search(r"<antArtifactContent>([\s\S]*?)</antArtifactContent>", content, re.IGNORECASE)
        if malformed:
            artifacts.append(
                _normalize_artifact(
                    {
                        "identifier": "artifact-content",
                        "title": "Generated artifact",
                        "type": "text/markdown",
                        "content": malformed.group(1),
                    }
                )
            )

    return artifacts


async def _repair_artifact_with_llm(
    llm: Any,
    user_prompt: str,
    model_content: str,
    context: Optional[Dict[str, Any]],
    preferred_type: str,
) -> Optional[Dict[str, Any]]:
    repair_prompt = (
        "Convert the following assistant response into exactly one canonical <antArtifact> block. "
        f"Use type={preferred_type} unless request intent clearly requires another supported type. "
        "Do not include commentary outside the artifact block.\n\n"
        f"User request:\n{user_prompt}\n\n"
        f"Assistant response:\n{model_content}\n"
    )

    repair_system = (
        "You produce strictly formatted artifact XML only. "
        "Return one block: <antArtifact identifier=\"...\" type=\"...\" title=\"...\">...</antArtifact>."
    )

    try:
        result = await llm.generate(
            prompt=repair_prompt,
            system_prompt=repair_system,
            temperature=0.2,
            max_tokens=1200,
        )
        if not result.get("success"):
            return None
        repair_content = result.get("content") or ""
        parsed = _extract_artifacts_from_text(repair_content)
        if parsed:
            return parsed[0]
    except Exception:
        logger.exception("Artifact repair generation failed")

    return None


def _parse_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    """Backward-compatible wrapper for tests/imports."""
    return _extract_artifacts_from_text(content)


def _strip_artifact_markup_for_stream(content: str) -> str:
    if not content:
        return ""

    cleaned = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", content, flags=re.IGNORECASE)

    lowered = cleaned.lower()
    last_open = lowered.rfind("<antartifact")
    last_close = lowered.rfind("</antartifact>")
    if last_open != -1 and last_open > last_close:
        cleaned = cleaned[:last_open]

    cleaned = re.sub(r"</?antArtifact[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\[Image\s+\d+\]\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    return cleaned


def _build_trace_kwargs(context: Optional[Dict[str, Any]], current_user: Optional[dict]) -> Dict[str, Any]:
    context = context or {}

    def _uuid_or_none(value: Any) -> Optional[UUID]:
        if not value:
            return None
        try:
            return UUID(str(value))
        except Exception:
            return None

    domain = str(context.get("domain") or "finance_accounting")
    if domain == "finance_ops":
        domain = "finance_accounting"

    return {
        "task_id": _uuid_or_none(context.get("task_id")),
        "business_profile_id": _uuid_or_none(context.get("business_profile_id")),
        "business_operation_domain": domain,
        "business_operation_type": context.get("operation_type") or "month_end_close",
        "business_operation_thread_type": context.get("thread_type") or "task_thread",
        "business_operation_month_key": context.get("month_key"),
        "business_operation_mode_context": context.get("mode_context") or "swipe",
        "created_by": _uuid_or_none((current_user or {}).get("id")),
    }


def _build_finance_system_prompt(
    context: Optional[Dict[str, Any]],
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
) -> str:
    base = (
        "You are the Stimulir Finance Agent. Help with month-end close, reporting, "
        "forecasting, and board/investor updates."
    )
    artifact_rules = (
        "When creating an artifact, output exactly one canonical block: "
        "<antArtifact identifier=\"...\" type=\"...\" title=\"...\">...</antArtifact>. "
        "Do not output antArtifactContent tags. Do not include wrapper text in artifact content. "
        f"Default to {preferred_artifact_type} for this request."
    )
    response_quality_rules = (
        "Reply in two parts: (1) concise conversational answer first, then (2) one artifact block. "
        "The conversational part should be brief and useful (3-8 bullets max). "
        "For analysis/prioritization asks, include: executive summary, ranked stack, assumptions, "
        "confidence signals, risks, and next actions."
    )
    html_quality_rules = (
        "If type is text/html: produce a polished, responsive finance dashboard look with clear section headers, "
        "readable spacing, and at least one chart representation (table+bar/progress visualization is acceptable). "
        "Prefer semantic HTML with inline CSS only; no external scripts."
    )
    context_questions_rule = (
        "When confidence is low or data is missing, include a short 'Needs context' section listing concrete questions."
    )
    visualization_rule = (
        "This request needs visual output. Include at least one clear visualization section "
        "(for example: horizontal bars, comparison chart block, or distribution chart)."
        if visualization_required
        else "Visual section is optional unless user asks for it."
    )

    if require_artifact:
        base = (
            f"{base} This request requires an artifact in your response. "
            "Include one canonical antArtifact block."
        )
    else:
        base = (
            f"{base} Use artifacts only when output is substantial, reusable, and standalone."
        )

    if context:
        context_str = "\n".join([f"- {k}: {v}" for k, v in context.items()])
        return (
            f"{base}\n\n{artifact_rules}\n\n{response_quality_rules}\n\n"
            f"{html_quality_rules}\n\n{visualization_rule}\n\n{context_questions_rule}\n\nContext:\n{context_str}"
        )

    return (
        f"{base}\n\n{artifact_rules}\n\n{response_quality_rules}\n\n"
        f"{html_quality_rules}\n\n{visualization_rule}\n\n{context_questions_rule}"
    )


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    return (
        f"<antArtifact identifier=\"{artifact['identifier']}\" type=\"{artifact['type']}\" "
        f"title=\"{artifact['title']}\">\n"
        f"{artifact['content']}\n"
        "</antArtifact>"
    )


@router.post("/chat", response_model=ChatResponse)
async def finance_chat_completion(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        return ChatResponse(success=False, error="No user message provided")

    last_user_message = user_messages[-1].content
    require_artifact = _artifact_required(request.context, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(request.context, last_user_message)
    visualization_required = bool((request.context or {}).get("visualization_required"))

    trace = ChatTraceLogger(db, context_type="finance_chat", **_build_trace_kwargs(request.context, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)

    nebius_key = os.getenv("NEBIUS_API_KEY")
    if not nebius_key:
        fallback = (
            f"I received your message: \"{last_user_message}\"\n\n"
            "The AI assistant is not fully configured yet (missing NEBIUS_API_KEY)."
        )
        artifact = _fallback_artifact(request.context, fallback, preferred_artifact_type)
        fallback_with_artifact = f"{fallback}\n\n{_serialize_artifact_block(artifact)}" if require_artifact else fallback
        await trace.log_assistant_message(fallback)
        await trace.complete(success=True)
        return ChatResponse(success=True, content=fallback_with_artifact, model="fallback")

    llm = get_growth_llm()
    system_prompt = _build_finance_system_prompt(
        request.context,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )

    try:
        result = await llm.generate(
            prompt=last_user_message,
            system_prompt=system_prompt,
            temperature=0.7,
            max_tokens=1400,
        )
        if result.get("success"):
            content = result.get("content") or ""
            artifacts = _extract_artifacts_from_text(content)
            preferred_mismatch = bool(artifacts) and preferred_artifact_type == "text/html" and all(
                artifact.get("type") != "text/html" for artifact in artifacts
            )

            if require_artifact and (not artifacts or preferred_mismatch):
                repaired = await _repair_artifact_with_llm(
                    llm, last_user_message, content, request.context, preferred_artifact_type
                )
                if repaired:
                    artifacts = [repaired]
                else:
                    artifacts = [_fallback_artifact(request.context, content, preferred_artifact_type)]

            if artifacts and not _extract_artifacts_from_text(content):
                # Ensure non-streaming path still carries canonical artifact content
                content = f"{content}\n\n{_serialize_artifact_block(artifacts[0])}"

            trace.set_model(result.get("model") or "unknown", "nebius")
            await trace.log_assistant_message(content)
            await trace.complete(success=True)
            return ChatResponse(success=True, content=content, model=result.get("model"))

        error_msg = result.get("message", "LLM generation failed")
        await trace.complete(success=False, error=error_msg)
        return ChatResponse(success=False, error=error_msg, model="fallback")
    except Exception as exc:
        logger.exception("Finance chat completion error: %s", exc)
        await trace.complete(success=False, error=str(exc))
        return ChatResponse(success=False, error=str(exc), model="fallback")


@router.post("/chat/stream")
async def finance_chat_stream(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            yield f"data: {json.dumps({'type': 'error', 'error': 'No user message provided'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream")

    last_user_message = user_messages[-1].content
    require_artifact = _artifact_required(request.context, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(request.context, last_user_message)
    visualization_required = bool((request.context or {}).get("visualization_required"))
    trace = ChatTraceLogger(db, context_type="finance_chat_stream", **_build_trace_kwargs(request.context, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)

    nebius_key = os.getenv("NEBIUS_API_KEY")
    if not nebius_key:
        async def fallback_stream():
            fallback = (
                f"I received your message: \"{last_user_message}\"\n\n"
                "The AI assistant is not fully configured yet (missing NEBIUS_API_KEY)."
            )
            for word in fallback.split(" "):
                yield f"data: {json.dumps({'type': 'content', 'content': word + ' '})}\n\n"
            if require_artifact:
                artifact = _fallback_artifact(request.context, fallback, preferred_artifact_type)
                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            await trace.log_assistant_message(fallback)
            await trace.complete(success=True)

        return StreamingResponse(fallback_stream(), media_type="text/event-stream")

    llm = get_growth_llm()
    system_prompt = _build_finance_system_prompt(
        request.context,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )

    async def generate_stream():
        accumulated = ""
        streamed_visible = ""
        try:
            async for chunk in llm.generate_stream(
                prompt=last_user_message,
                system_prompt=system_prompt,
                temperature=0.7,
                max_tokens=1400,
            ):
                chunk_type = chunk.get("type")

                if chunk_type == "content" and chunk.get("content"):
                    accumulated += chunk.get("content")
                    visible = _strip_artifact_markup_for_stream(accumulated)
                    if visible.startswith(streamed_visible):
                        delta = visible[len(streamed_visible) :]
                    else:
                        delta = ""
                    streamed_visible = visible

                    if delta:
                        yield f"data: {json.dumps({'type': 'content', 'content': delta})}\n\n"
                    continue

                if chunk_type == "error":
                    yield f"data: {json.dumps({'type': 'error', 'error': chunk.get('error') or 'Streaming error'})}\n\n"
                    return

            artifacts = _extract_artifacts_from_text(accumulated)
            preferred_mismatch = bool(artifacts) and preferred_artifact_type == "text/html" and all(
                artifact.get("type") != "text/html" for artifact in artifacts
            )

            if require_artifact and (not artifacts or preferred_mismatch):
                repaired = await _repair_artifact_with_llm(
                    llm, last_user_message, accumulated, request.context, preferred_artifact_type
                )
                if repaired:
                    artifacts = [repaired]
                else:
                    artifacts = [_fallback_artifact(request.context, accumulated, preferred_artifact_type)]

            for artifact in artifacts:
                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"

            yield f"data: {json.dumps({'type': 'done'})}\n\n"

            await trace.log_assistant_message(accumulated)
            await trace.complete(success=True)
        except Exception as exc:
            logger.exception("Finance chat stream error: %s", exc)
            await trace.complete(success=False, error=str(exc))
            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)})}\n\n"

    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
