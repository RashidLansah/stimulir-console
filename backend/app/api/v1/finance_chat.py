"""Finance/Accounting chat endpoints isolated from growth engine routes."""

import json
import logging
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
from app.services.context_studio_prompts import load_context_studio_system_prompt
from app.services.context_studio_artifacts import (
    build_deterministic_task_fallback_artifact,
    build_deterministic_task_summary,
    redact_uuids,
    extract_pinned_tasks_from_messages,
    find_likely_html_start,
    looks_like_html_style_fragment,
    looks_like_meta_chat,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
    wrap_bare_html_as_artifact,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _is_llm_ready() -> bool:
    return bool(get_growth_llm().is_configured())


def _context_with_task_ids_from_pins(
    context: Optional[Dict[str, Any]], pinned_tasks: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Augment context with task_ids when tasks are only present via pinned attachments."""
    ctx: Dict[str, Any] = dict(context or {})
    if not pinned_tasks:
        return ctx

    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    if task_ids:
        return ctx

    pinned_ids = [str(t.get("id") or "").strip() for t in pinned_tasks if str(t.get("id") or "").strip()]
    if pinned_ids:
        ctx["task_ids"] = pinned_ids
    return ctx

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


class SessionSummaryRequest(BaseModel):
    user_content: str = Field(..., description="First user message content")
    assistant_content: str = Field(..., description="First assistant response content")
    context: Optional[Dict[str, Any]] = Field(None, description="Optional finance context")


class SessionSummaryResponse(BaseModel):
    success: bool
    title: str
    summary: str
    model: Optional[str] = None
    error: Optional[str] = None


MAX_SESSION_TITLE_CHARS = 50
MAX_SESSION_SUMMARY_CHARS = 180


def _clean_plain_text(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"`+", "", text)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"\*|_", "", text)
    text = re.sub(r"\[(.*?)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _sanitize_session_title(value: str, fallback: str) -> str:
    cleaned = _clean_plain_text(value).rstrip(".")
    words = [w for w in cleaned.split(" ") if w]
    if len(words) > 6:
        cleaned = " ".join(words[:6])
    if len(cleaned) > MAX_SESSION_TITLE_CHARS:
        cleaned = cleaned[:MAX_SESSION_TITLE_CHARS].rstrip(" .")
    return cleaned or fallback


def _sanitize_session_summary(value: str, fallback: str) -> str:
    cleaned = _clean_plain_text(value)
    if not cleaned:
        cleaned = fallback

    # Keep summary to a single sentence.
    sentence_match = re.search(r"(.+?[.!?])(?:\s|$)", cleaned)
    if sentence_match:
        cleaned = sentence_match.group(1).strip()

    if len(cleaned) > MAX_SESSION_SUMMARY_CHARS:
        cleaned = cleaned[:MAX_SESSION_SUMMARY_CHARS].rstrip(" .")
    if cleaned and cleaned[-1] not in ".!?":
        cleaned = f"{cleaned}."

    return cleaned or fallback


def _build_fallback_session_summary(
    user_content: str,
    assistant_content: str,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    cleaned_user = _clean_plain_text(user_content)
    cleaned_assistant = _clean_plain_text(_strip_artifact_markup_for_stream(assistant_content or ""))
    ctx = context or {}

    month_key = _clean_plain_text(str(ctx.get("month_key") or ""))
    operation_type = _clean_plain_text(str(ctx.get("operation_type") or "")).replace("_", " ")

    title_source = cleaned_user or cleaned_assistant or "Finance conversation"
    if month_key and operation_type:
        title_source = f"{month_key} {operation_type}".strip()
    title = _sanitize_session_title(title_source, "New conversation")

    summary_source = cleaned_assistant or cleaned_user or "Conversation captured for follow-up."
    summary = _sanitize_session_summary(summary_source, "Conversation captured for follow-up.")
    return {"title": title, "summary": summary}


def _parse_session_summary_json(raw: str, fallback: Dict[str, str]) -> Dict[str, str]:
    if not raw:
        return fallback

    text = raw.strip()
    text = re.sub(r"^```json\s*", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"```$", "", text).strip()

    parsed: Dict[str, Any] = {}
    try:
        parsed = json.loads(text)
    except Exception:
        # Some models wrap JSON with extra text; extract first JSON object if present.
        maybe = re.search(r"\{[\s\S]*\}", text)
        if maybe:
            try:
                parsed = json.loads(maybe.group(0))
            except Exception:
                return fallback
        else:
            return fallback

    title = _sanitize_session_title(str(parsed.get("title") or ""), fallback["title"])
    summary = _sanitize_session_summary(str(parsed.get("summary") or ""), fallback["summary"])
    return {"title": title, "summary": summary}


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    """Flatten chat history into a single prompt.

    Our HybrIE client currently accepts a single user prompt + system prompt (not a full message array).
    This ensures pinned/system context and prior turns are visible to the model.
    """

    if not messages:
        return ""

    # Keep the tail to avoid ballooning prompts.
    tail = messages[-14:]

    def _clean(text: str) -> str:
        text = text or ""
        # Avoid feeding artifact markup back into the model.
        text = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", text, flags=re.IGNORECASE)
        return text.strip()

    role_labels = {
        "system": "System",
        "user": "User",
        "assistant": "Assistant",
    }

    parts: List[str] = []
    for msg in tail:
        role = (msg.role or "").lower().strip()
        if role not in role_labels:
            continue
        content = _clean(msg.content)
        if not content:
            continue
        parts.append(f"{role_labels[role]}:\n{content}")

    prompt = "\n\n".join(parts).strip()
    # Hard clamp (defensive).
    return prompt[-20_000:] if len(prompt) > 20_000 else prompt


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "artifact").strip().lower()).strip("-")
    return slug or "artifact"


def _strip_code_fences(text: str) -> str:
    """Remove triple-backtick code fences from a string.

    Models sometimes wrap HTML/Markdown in ```html ... ``` or ```markdown ... ```.
    We strip those so artifact validators and renderers see the raw content.
    """

    if not text:
        return ""

    cleaned = text.strip()

    # If the whole body is fenced, remove the outer fence lines.
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned)

    # Also remove stray fence lines that leak into the body.
    cleaned = re.sub(r"(?m)^```[a-zA-Z0-9_-]*\s*$", "", cleaned)
    return cleaned.strip()


def _escape_html(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def _strip_markdown_markers(text: str) -> str:
    cleaned = _strip_code_fences(text or "")
    cleaned = re.sub(r"(?m)^\s*#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-*]\s+", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*\d+\.\s+", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = cleaned.replace("|", " ")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _clean_artifact_body(content: str) -> str:
    cleaned = (content or "").strip()
    cleaned = _strip_code_fences(cleaned)
    cleaned = re.sub(r"^<!\[CDATA\[\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*\]\]>\s*$", "", cleaned, flags=re.IGNORECASE)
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


def _artifact_is_valid(artifact_type: str, content: str) -> tuple[bool, str]:
    body = (content or "").strip()
    if not body:
        return False, "empty"

    if artifact_type == "text/html":
        markdown_patterns = [
            r"(?m)^#{1,6}\s",  # headings
            r"\*\*[^*]+\*\*",  # bold
            r"(?m)^\s*[-*]\s+",  # list markers
            r"(?m)^\s*\|.*\|\s*$",  # table rows
            r"```",  # code fences
        ]
        for pattern in markdown_patterns:
            if re.search(pattern, body):
                return False, f"markdown_token:{pattern}"

        if not re.search(r"<[a-zA-Z][^>]*>", body):
            return False, "missing_html_tags"

        return True, "ok"

    if artifact_type == "text/markdown":
        if re.search(r"(?i)<\s*(div|section|table|html|body|style|head|script)\b", body):
            return False, "html_tag_in_markdown"
        if "```" in body:
            return False, "code_fence_in_markdown"
        return True, "ok"

    # Other artifact types are validated by non-empty body only.
    return True, "ok"


def _artifact_required(context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = "") -> bool:
    ctx = context or {}

    # Explicit override from the caller (UI or other service).
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        if key in ctx:
            return bool(ctx.get(key))

    prompt = str(user_prompt or "").strip()
    text = f"{prompt}\n{model_content or ''}"

    # User intent overrides.
    if re.search(r"\b(no|without)\s+(an?\s+)?artifact\b", text, flags=re.IGNORECASE):
        return False
    if re.search(r"\bartifact\b", text, flags=re.IGNORECASE):
        return True

    # Visualizations require an artifact container (HTML).
    if ctx.get("visualization_required") is True:
        return True
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return True

    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    task_count = len(task_ids or [])

    # Avoid forcing artifacts for "small talk" or capability questions even when tasks are attached.
    if _looks_like_trivial_chat(prompt):
        return False

    # If many tasks are attached, a standalone artifact is usually the right UX.
    if task_count >= 3:
        return True

    # If tasks are attached and the user asks for a structured output, require an artifact.
    if task_count > 0 and re.search(
        r"\b(analy[sz]e|summar(y|ize)|prioriti[sz]e|rank|stack|list|table|matrix|chart|dashboard|plan|checklist|report)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    # Require an artifact when the user explicitly asks for a deliverable.
    if re.search(r"\b(draft|generate|create|produce|build|prepare|write)\b", text, flags=re.IGNORECASE) and re.search(
        r"\b(report|summary|plan|checklist|update|board|forecast|deck|presentation|dashboard)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    # Default: artifact is optional (model may still choose to include one).
    return False


def _looks_like_trivial_chat(prompt: str) -> bool:
    """Heuristic: treat greetings, acknowledgements, and capability questions as chat-only."""
    text = (prompt or "").strip().lower()
    if not text:
        return True

    if len(text) > 140:
        return False

    # Greetings / acknowledgements.
    if re.match(r"^(hi|hello|hey|yo|hiya|howdy)\b", text):
        return True
    if re.match(r"^good\s+(morning|afternoon|evening)\b", text):
        return True
    if re.match(r"^(thanks|thank you|thx)\b", text):
        return True

    # Capability / tooling questions ("what tools do you have", etc).
    if re.search(r"\b(what\s+tools|tools\s+do\s+you\s+have|capabilit|what\s+can\s+you\s+do)\b", text):
        return True

    return False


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
    context: Optional[Dict[str, Any]],
    source_text: str,
    preferred_type: str = "text/markdown",
    pinned_tasks: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    return build_deterministic_task_fallback_artifact(
        context=context,
        tasks=pinned_tasks or [],
        preferred_type=preferred_type,
        source_text=source_text,
    )


def _extract_unclosed_artifact_from_text(content: str) -> Optional[Dict[str, Any]]:
    """Best-effort extractor for streaming outputs that omit </antArtifact>.

    Some models will start an <antArtifact ...> wrapper but never emit the closing tag in streaming mode.
    In that case we treat the remainder of the response as the artifact body.
    """

    if not content:
        return None

    open_pattern = re.compile(r"<antArtifact([^>]*)>", re.IGNORECASE)
    matches = list(open_pattern.finditer(content))
    if not matches:
        return None

    match = matches[-1]
    attrs = match.group(1) or ""
    tail = content[match.end() :]

    # If a close tag exists after this opening tag, the normal extractor should handle it.
    if re.search(r"</antArtifact>", tail, flags=re.IGNORECASE):
        return None

    def _attr(name: str) -> Optional[str]:
        found = re.search(rf"\b{name}=\"([^\"]+)\"", attrs, flags=re.IGNORECASE)
        return found.group(1) if found else None

    body = tail.strip()
    if not body:
        return None

    return _normalize_artifact(
        {
            "id": _attr("id"),
            "identifier": _attr("identifier") or _attr("id"),
            "title": _attr("title") or "Generated artifact",
            "type": _attr("type") or "text/markdown",
            "content": body,
        }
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
            found = re.search(rf"\b{name}=\"([^\"]+)\"", attrs, flags=re.IGNORECASE)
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

    # Best-effort fallback for unclosed wrappers (common in streaming).
    if not artifacts:
        unclosed = _extract_unclosed_artifact_from_text(content)
        if unclosed:
            artifacts.append(unclosed)

    return artifacts


async def _repair_artifact_with_llm(
    llm: Any,
    user_prompt: str,
    model_content: str,
    context: Optional[Dict[str, Any]],
    preferred_type: str,
) -> Optional[Dict[str, Any]]:
    ctx = context or {}
    month_key = ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m")
    operation = (ctx.get("operation_type") or "reporting").replace("_", " ").title()
    skeleton_title = _escape_html(f"{month_key} {operation} Summary")

    html_skeleton = (
        "<section style=\"font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;"
        "color:#0f172a;line-height:1.5\">"
        f"<h1 style=\"margin:0 0 10px;font-size:22px\">{skeleton_title}</h1>"
        "<div style=\"display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:12px 0\">"
        "<div style=\"padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#fff\">"
        "<div style=\"font-size:11px;color:#64748b\">Top priority</div>"
        "<div style=\"margin-top:6px;font-size:14px;font-weight:700\">(fill)</div>"
        "</div>"
        "<div style=\"padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#fff\">"
        "<div style=\"font-size:11px;color:#64748b\">At risk</div>"
        "<div style=\"margin-top:6px;font-size:14px;font-weight:700\">(fill)</div>"
        "</div>"
        "<div style=\"padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#fff\">"
        "<div style=\"font-size:11px;color:#64748b\">Next action</div>"
        "<div style=\"margin-top:6px;font-size:14px;font-weight:700\">(fill)</div>"
        "</div>"
        "</div>"
        "<h2 style=\"margin:16px 0 8px;font-size:14px\">Priority stack</h2>"
        "<table style=\"width:100%;border-collapse:collapse\">"
        "<thead><tr>"
        "<th style=\"text-align:left;padding:10px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0\">Rank</th>"
        "<th style=\"text-align:left;padding:10px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0\">Task</th>"
        "<th style=\"text-align:left;padding:10px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0\">Status</th>"
        "<th style=\"text-align:left;padding:10px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0\">Action</th>"
        "</tr></thead>"
        "<tbody>"
        "<tr>"
        "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0\">1</td>"
        "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0\">(fill)</td>"
        "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0\">(fill)</td>"
        "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0\">(fill)</td>"
        "</tr>"
        "</tbody>"
        "</table>"
        "<h2 style=\"margin:16px 0 8px;font-size:14px\">Visualization</h2>"
        "<div style=\"display:grid;gap:10px\">"
        "<div style=\"display:flex;align-items:center;gap:10px\">"
        "<div style=\"width:140px;font-size:12px;color:#334155\">Critical</div>"
        "<div style=\"flex:1;height:10px;border-radius:999px;background:#f1f5f9;overflow:hidden\">"
        "<div style=\"height:10px;width:60%;background:#c9a07a\"></div>"
        "</div>"
        "<div style=\"width:42px;text-align:right;font-size:12px;color:#64748b\">(n)</div>"
        "</div>"
        "</div>"
        "</section>"
    )

    base_prompt = (
        "Convert the assistant response into exactly one canonical <antArtifact> block.\n"
        f"Preferred type is {preferred_type}.\n\n"
        f"User request:\n{user_prompt}\n\n"
        f"Assistant response:\n{model_content}\n"
    )

    if preferred_type == "text/html":
        repair_system = (
            "You output ONLY one XML artifact block and nothing else. "
            "Return exactly:\n"
            "<antArtifact identifier=\"...\" type=\"text/html\" title=\"...\">\n"
            "...HTML...\n"
            "</antArtifact>\n"
            "Rules:\n"
            "- type MUST be text/html\n"
            "- Artifact content MUST be raw HTML (inline CSS allowed)\n"
            "- FORBIDDEN: markdown tokens like ##, **, |---|, leading '- ' list markers\n"
            "- No ``` code fences\n"
            "- No antArtifactContent tags\n"
            "- No external scripts\n"
            "- The closing </antArtifact> tag MUST be present (on its own line)\n"
            "- If you are running out of space, shorten details but ALWAYS include </antArtifact>\n"
        )
    elif preferred_type == "text/markdown":
        repair_system = (
            "You output ONLY one XML artifact block and nothing else. "
            "Return exactly:\n"
            "<antArtifact identifier=\"...\" type=\"text/markdown\" title=\"...\">\n"
            "...MARKDOWN...\n"
            "</antArtifact>\n"
            "Rules:\n"
            "- type MUST be text/markdown\n"
            "- Artifact content MUST be markdown only (no HTML tags like <div>, <section>, <table>, <style>)\n"
            "- No ``` code fences\n"
            "- No antArtifactContent tags\n"
            "- The closing </antArtifact> tag MUST be present (on its own line)\n"
            "- If you are running out of space, shorten details but ALWAYS include </antArtifact>\n"
        )
    else:
        repair_system = (
            "You output ONLY one XML artifact block and nothing else. "
            "Return one block: <antArtifact identifier=\"...\" type=\"...\" title=\"...\">...</antArtifact>."
        )

    for attempt in range(2):
        attempt_rule = (
            "Attempt 1: rewrite into the canonical artifact block.\n"
            if attempt == 0
            else "Attempt 2: fix only formatting/type violations (do not change meaning).\n"
        )

        repair_prompt = f"{attempt_rule}\n{base_prompt}"
        if preferred_type == "text/html":
            repair_prompt = (
                f"{attempt_rule}\n"
                "Use the following HTML skeleton (keep structure, fill content):\n"
                f"{html_skeleton}\n\n"
                f"{base_prompt}"
            )

        try:
            result = await llm.generate(
                prompt=repair_prompt,
                system_prompt=repair_system,
                temperature=0.15,
                max_tokens=1400,
            )
            if not result.get("success"):
                continue

            repair_content = str(result.get("content") or "")
            parsed = _extract_artifacts_from_text(repair_content)
            if not parsed:
                continue

            artifact = parsed[0]
            if preferred_type in {"text/html", "text/markdown"} and artifact.get("type") != preferred_type:
                continue

            ok, _reason = _artifact_is_valid(artifact.get("type") or preferred_type, artifact.get("content") or "")
            if ok:
                return artifact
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
    last_close = lowered.rfind("</antartifact>")
    # When the model starts streaming an artifact tag token-by-token, we must not emit partial
    # "<ant..." fragments; the client appends deltas and cannot retract previously streamed text.
    last_partial = lowered.rfind("<ant")
    if last_partial != -1 and last_partial > last_close:
        cleaned = cleaned[:last_partial]

    # Also trim any dangling '<' prefixes that could become '<antArtifact' (or '</antArtifact') in the
    # next streamed delta. We only trim when the tail is a prefix of the artifact tags to avoid
    # eating legitimate '<' characters in normal prose.
    lowered = cleaned.lower()
    last_close = lowered.rfind("</antartifact>")
    last_lt = lowered.rfind("<")
    if last_lt != -1 and last_lt > last_close:
        tail = lowered[last_lt:]
        candidates = ("<antartifact", "</antartifact", "<antartifactcontent", "</antartifactcontent")
        if any(candidate.startswith(tail) for candidate in candidates):
            cleaned = cleaned[:last_lt]

    cleaned = re.sub(r"</?antArtifact[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\[Image\s+\d+\]\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    return redact_uuids(cleaned)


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


def _context_studio_system_prompt_vars(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    ctx = context or {}
    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags = tool_tags[:12]
    return {
        "domain": str(ctx.get("domain") or "finance_ops"),
        "operation_type": str(ctx.get("operation_type") or ""),
        "month_key": str(ctx.get("month_key") or ""),
        "thread_type": str(ctx.get("thread_type") or ""),
        "tools_intended": ", ".join(tool_tags) if tool_tags else "none",
    }


def _build_finance_system_prompt(
    context: Optional[Dict[str, Any]],
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
    context_studio_system_prompt: Optional[str] = None,
) -> str:
    ctx = context or {}
    managed = ""
    if _clean_plain_text(context_studio_system_prompt or ""):
        managed = (context_studio_system_prompt or "").strip() + "\n\n"

    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags = tool_tags[:12]
    tool_tags_line = ", ".join(tool_tags) if tool_tags else "none"

    base = (
        "You are the Stimulir Finance Agent. Help with month-end close, reporting, "
        "forecasting, and board/investor updates."
    )
    tooling_rules = (
        "TOOLING / CAPABILITIES:\n"
        "- You do NOT have web browsing, shell/code execution, filesystem access, or direct API access.\n"
        "- You can only use what the user provides in chat plus any pinned context attachments.\n"
        f"- Session tool tags (hints only, not direct access): {tool_tags_line}\n"
        "- Never claim you fetched/updated external systems unless the result is explicitly present in the conversation.\n"
    )
    artifact_wrapper_contract = (
        "<antArtifact identifier=\"...\" type=\"...\" title=\"...\">\n"
        "...content...\n"
        "</antArtifact>\n"
        "Artifact rules (do not repeat these rules in your answer):\n"
        "- Output exactly ONE <antArtifact> block when an artifact is required.\n"
        "- Required attributes: identifier, type, title (double quotes).\n"
        "- Always include the closing </antArtifact> tag.\n"
        "- No antArtifactContent tags.\n"
        "- No ``` code fences anywhere.\n"
        f"- For this request, type MUST be {preferred_artifact_type}\n"
        "- If type=\"text/html\": content MUST be raw HTML (inline CSS allowed). "
        "FORBIDDEN: markdown tokens like ##, **, |---|, leading '- ' list markers.\n"
        "- If type=\"text/markdown\": content MUST be markdown only. "
        "FORBIDDEN: HTML tags like <div>, <section>, <table>, <style>.\n"
    )

    if require_artifact:
        format_contract = (
            "OUTPUT FORMAT (do not restate these rules in your answer):\n"
            "- Chat summary first: ≤120 words, no headings, no tables. "
            "Use 1-3 sentences of prose OR 2-4 key bullets — choose what best fits the finding. "
            "Lead with the single most important number or conclusion. "
            "Never start your response with '<'. Never include raw HTML/CSS fragments in chat.\n"
            "- Then output the artifact block and nothing else.\n"
            f"{artifact_wrapper_contract}"
            "- If you are running out of space, shorten details but ALWAYS include </antArtifact>.\n"
        )

        artifact_rules = (
            "Artifacts are the full deliverable. The chat summary must NOT repeat the artifact.\n"
            "If the user asked for a report, dashboard, or document — the artifact IS the answer. "
            "In that case, the chat message is a single handoff sentence only (e.g. 'February close report, ready.' "
            "or 'Here's the priority dashboard.'). Do not summarise what is already in the artifact.\n"
            "When an artifact is required, include exactly one artifact block after the chat summary.\n"
        )
    else:
        format_contract = (
            "RESPONSE MODE:\n"
            "- Default to normal chat: answer directly (no meta commentary like 'Prepared ...').\n"
            "- Only include an artifact when the user explicitly asks for a reusable deliverable "
            "(report/plan/checklist/dashboard/presentation) or when the system requires it.\n"
            f"- If you include an artifact, it MUST follow the wrapper contract below:\n"
            f"{artifact_wrapper_contract}\n"
        )
        artifact_rules = (
            "If you include an artifact, it must be standalone and reusable; otherwise reply in chat only.\n"
        )
    response_quality_rules = (
        "For analysis/prioritization asks, the artifact MUST include:\n"
        "- Executive summary: 2-3 sentences, total £/$ exposure, key risk drivers.\n"
        "- Ranked P1/P2/P3 stack: table with rank badge, task name/vendor, status pill, type, amount. "
        "  P1=failed/blocking (red badge bg:#fee2e2 text:#dc2626), "
        "  P2=needs_context/at-risk (amber badge bg:#fef3c7 text:#d97706), "
        "  P3=pending/review (blue badge bg:#eff6ff text:#3b82f6).\n"
        "- Confidence signals and assumptions section.\n"
        "- Next actions: numbered list, most urgent first, each ≤ 15 words.\n"
        "Layout order for HTML artifacts: (1) metric summary cards row → "
        "(2) status distribution bar → (3) ranked table → (4) next actions list."
    )
    context_questions_rule = (
        "When confidence is low or data is missing, include a short 'Needs context' section listing concrete questions."
    )
    visualization_rule = (
        "This request needs visual output. Include a status distribution bar (horizontal colored segments "
        "showing failed/needs-context/pending/completed proportions) and at least one ranked table or chart. "
        "Use status colors: failed #ef4444, needs-context #f59e0b, pending #3b82f6, completed #22c55e."
        if visualization_required
        else "Visual section is optional unless user asks for it; if included, use the status color palette."
    )

    if require_artifact:
        base = f"{base} This request requires an artifact in your response."
    else:
        base = f"{base} Use artifacts only when output is substantial, reusable, and standalone."

    if context:
        context_str = "\n".join([f"- {k}: {v}" for k, v in context.items()])
        return (
            f"{managed}{base}\n\n{tooling_rules}\n\n{format_contract}\n\n{artifact_rules}\n\n{response_quality_rules}\n\n"
            f"{visualization_rule}\n\n{context_questions_rule}\n\nContext:\n{context_str}"
        )

    return (
        f"{managed}{base}\n\n{tooling_rules}\n\n{format_contract}\n\n{artifact_rules}\n\n{response_quality_rules}\n\n"
        f"{visualization_rule}\n\n{context_questions_rule}"
    )


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    def _attr(value: Any) -> str:
        # Keep the XML-ish wrapper parseable even if the model includes quotes/newlines.
        return str(value or "").replace('"', "'").replace("\n", " ").strip()

    return (
        f"<antArtifact identifier=\"{_attr(artifact.get('identifier'))}\" type=\"{_attr(artifact.get('type'))}\" "
        f"title=\"{_attr(artifact.get('title'))}\">\n"
        f"{artifact['content']}\n"
        "</antArtifact>"
    )


def _build_artifact_only_chat_summary(
    user_prompt: str,
    artifact: Dict[str, Any],
    context: Optional[Dict[str, Any]],
) -> str:
    # When the model emits only an artifact block (no chat text), the UI would otherwise show a
    # generic "prepared artifact" stub. Prefer a short excerpt of the artifact for small outputs,
    # but preserve a meaningful pointer for substantial artifacts (title + scope).
    ctx = context or {}
    title = _clean_plain_text(str(artifact.get("title") or "Generated artifact")) or "Generated artifact"
    artifact_type = str(artifact.get("type") or "artifact")
    month_key = _clean_plain_text(str(ctx.get("month_key") or ""))
    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    task_count = len(task_ids or [])

    raw_body = str(artifact.get("content") or "").strip()
    if raw_body:
        if artifact_type == "text/html":
            excerpt = _clean_plain_text(re.sub(r"<[^>]+>", " ", raw_body))
        else:
            excerpt = _clean_plain_text(raw_body)

        if excerpt:
            max_chars = 240
            if len(excerpt) > max_chars:
                excerpt = excerpt[:max_chars].rstrip(" .") + "..."
            # If the excerpt is short, treat it as the chat answer.
            if len(excerpt) <= 180:
                return excerpt

    scope_bits: List[str] = []
    if month_key:
        scope_bits.append(month_key)
    if task_count:
        scope_bits.append(f"{task_count} attached tasks")

    lines = [f"- Prepared **{title}** ({artifact_type})."]
    if scope_bits:
        lines.append(f"- Scope: {' · '.join(scope_bits)}.")
    if _clean_plain_text(user_prompt):
        lines.append("- Open the artifact card for the full details.")
    return "\n".join(lines[:3])


@router.post("/session-summary", response_model=SessionSummaryResponse)
async def finance_chat_session_summary(
    request: SessionSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    # Keep signature consistent with authenticated finance endpoints.
    _ = db
    _ = current_user

    fallback = _build_fallback_session_summary(
        request.user_content,
        request.assistant_content,
        request.context,
    )

    if not _is_llm_ready():
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
            error="HYBRIE_API_KEY missing",
        )

    llm = get_growth_llm()
    context_json = json.dumps(request.context or {}, ensure_ascii=False)
    assistant_text = _strip_artifact_markup_for_stream(request.assistant_content or "")

    system_prompt = (
        "You generate concise finance chat session metadata. "
        "Output STRICT JSON ONLY with keys: title, summary.\n"
        "Rules:\n"
        "- title: 3-6 words, no trailing period\n"
        "- summary: one sentence, <=180 chars\n"
        "- no markdown, no code fences, no extra keys\n"
    )

    prompt = (
        "Generate session metadata from this exchange.\n\n"
        f"User message:\n{request.user_content}\n\n"
        f"Assistant message:\n{assistant_text}\n\n"
        f"Context:\n{context_json}\n"
    )

    try:
        result = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.1,
            max_tokens=220,
        )
        if not result.get("success"):
            return SessionSummaryResponse(
                success=True,
                title=fallback["title"],
                summary=fallback["summary"],
                model="fallback",
                error=result.get("message") or "Session summary generation failed",
            )

        parsed = _parse_session_summary_json(str(result.get("content") or ""), fallback)
        return SessionSummaryResponse(
            success=True,
            title=parsed["title"],
            summary=parsed["summary"],
            model=result.get("model") or "unknown",
        )
    except Exception as exc:
        logger.exception("Finance session summary generation error: %s", exc)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
            error=str(exc),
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
    logger.info(
        "finance_chat_stream start mode=%s message_count=%s context_domain=%s",
        request.mode,
        len(request.messages or []),
        (request.context or {}).get("domain"),
    )
    prompt = _build_prompt_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))

    trace = ChatTraceLogger(db, context_type="finance_chat", **_build_trace_kwargs(request.context, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)

    if not _is_llm_ready():
        fallback = (
            f"I received your message: \"{last_user_message}\"\n\n"
            "The AI assistant is not fully configured yet (missing HYBRIE_API_KEY)."
        )
        artifact = _fallback_artifact(request.context, fallback, preferred_artifact_type, pinned_tasks=pinned_tasks)
        fallback_with_artifact = f"{fallback}\n\n{_serialize_artifact_block(artifact)}" if require_artifact else fallback
        await trace.log_assistant_message(fallback)
        await trace.complete(success=True)
        return ChatResponse(success=True, content=fallback_with_artifact, model="fallback")

    llm = get_growth_llm()
    loaded_prompt = await load_context_studio_system_prompt(
        db,
        variables=_context_studio_system_prompt_vars(request.context),
    )
    try:
        if trace.chat:
            trace.chat.prompt_key = loaded_prompt.key
            trace.chat.prompt_version = loaded_prompt.version
            await db.flush()
        await trace.log_prompt_loaded(loaded_prompt.key, version=loaded_prompt.version, source=loaded_prompt.source)
    except Exception:
        pass
    system_prompt = _build_finance_system_prompt(
        ctx_for_policy,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        context_studio_system_prompt=loaded_prompt.content_template,
    )

    try:
        result = await llm.generate(
            prompt=prompt or last_user_message,
            system_prompt=system_prompt,
            temperature=0.4,
            max_tokens=4096,
        )
        if result.get("success"):
            content = str(result.get("content") or "")
            raw_artifacts = _extract_artifacts_from_text(content)
            candidate = raw_artifacts[0] if raw_artifacts else None

            def _needs_repair(artifact: Optional[Dict[str, Any]]) -> bool:
                if not artifact:
                    return True
                if require_artifact and artifact.get("type") != preferred_artifact_type:
                    return True
                ok, _reason = _artifact_is_valid(artifact.get("type") or "", artifact.get("content") or "")
                return not ok

            artifact: Optional[Dict[str, Any]] = None
            chat_part_override: Optional[str] = None
            wants_artifact = require_artifact or candidate is not None
            salvage_attempted = False
            salvage_success = False

            # Salvage: if the model emitted bare HTML without an <antArtifact> wrapper, auto-wrap it.
            if (
                wants_artifact
                and artifact is None
                and candidate is None
                and require_artifact
                and preferred_artifact_type == "text/html"
            ):
                salvage_attempted = True
                ctx = request.context or {}
                month_key = ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m")
                operation = (ctx.get("operation_type") or "reporting").replace("_", " ").title()
                salvage_title = f"{month_key} {operation} Summary".strip()
                salvaged = wrap_bare_html_as_artifact(
                    content,
                    title=salvage_title,
                    preferred_type="text/html",
                    identifier=_slugify(salvage_title),
                )
                if salvaged:
                    chat_part_override, artifact = salvaged
                    salvage_success = True

            if wants_artifact and artifact is None:
                if _needs_repair(candidate):
                    repaired = await _repair_artifact_with_llm(
                        llm, last_user_message, content, request.context, preferred_artifact_type
                    )
                    if repaired and not _needs_repair(repaired):
                        artifact = repaired
                    else:
                        if candidate:
                            ok, _reason = _artifact_is_valid(
                                candidate.get("type") or "", candidate.get("content") or ""
                            )
                            if ok and candidate.get("type") == preferred_artifact_type:
                                artifact = candidate

                        if not artifact:
                            try:
                                ctx = request.context or {}
                                candidate_type = (candidate or {}).get("type") if candidate else None
                                candidate_state = "missing"
                                if candidate_type:
                                    if require_artifact and candidate_type != preferred_artifact_type:
                                        candidate_state = f"type_mismatch:{candidate_type}"
                                    else:
                                        ok, reason = _artifact_is_valid(
                                            str(candidate_type), str((candidate or {}).get("content") or "")
                                        )
                                        candidate_state = "ok" if ok else f"invalid:{reason}"

                                repaired_type = (repaired or {}).get("type") if repaired else None
                                repaired_state = "missing"
                                if repaired_type:
                                    if require_artifact and repaired_type != preferred_artifact_type:
                                        repaired_state = f"type_mismatch:{repaired_type}"
                                    else:
                                        ok, reason = _artifact_is_valid(
                                            str(repaired_type), str((repaired or {}).get("content") or "")
                                        )
                                        repaired_state = "ok" if ok else f"invalid:{reason}"

                                logger.warning(
                                    "finance_chat artifact fallback used "
                                    "trace_id=%s require_artifact=%s preferred_type=%s candidate=%s repaired=%s "
                                    "salvage_attempted=%s salvage_success=%s domain=%s operation=%s month=%s",
                                    str(trace.chat.id) if trace.chat else None,
                                    require_artifact,
                                    preferred_artifact_type,
                                    candidate_state,
                                    repaired_state,
                                    salvage_attempted,
                                    salvage_success,
                                    str(ctx.get("domain") or ""),
                                    str(ctx.get("operation_type") or ""),
                                    str(ctx.get("month_key") or ""),
                                )
                            except Exception:
                                pass
                            artifact = _fallback_artifact(
                                request.context,
                                _strip_artifact_markup_for_stream(content) or content,
                                preferred_artifact_type,
                                pinned_tasks=pinned_tasks,
                            )
                else:
                    artifact = candidate

            # Ensure a single canonical artifact block at the end (and no duplicated/invalid blocks).
            if artifact:
                chat_part = (chat_part_override or _strip_artifact_markup_for_stream(content)).strip()
                if require_artifact:
                    chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
                    chat_part = strip_meta_lines(chat_part)
                if require_artifact and (looks_like_meta_chat(chat_part) or looks_like_html_style_fragment(chat_part) or not chat_part.strip()):
                    chat_part = build_deterministic_task_summary(request.context, pinned_tasks)
                if not chat_part:
                    chat_part = _build_artifact_only_chat_summary(last_user_message, artifact, request.context)
                content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

            trace.set_model(result.get("model") or "unknown", "hybrie")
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
    import asyncio
    import time

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            yield f"data: {json.dumps({'type': 'error', 'error': 'No user message provided'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream")

    last_user_message = user_messages[-1].content
    prompt = _build_prompt_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    trace = ChatTraceLogger(db, context_type="finance_chat_stream", **_build_trace_kwargs(request.context, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)

    if not _is_llm_ready():
        async def fallback_stream():
            fallback = (
                f"I received your message: \"{last_user_message}\"\n\n"
                "The AI assistant is not fully configured yet (missing HYBRIE_API_KEY)."
            )
            for word in fallback.split(" "):
                yield f"data: {json.dumps({'type': 'content', 'content': word + ' '})}\n\n"
            if require_artifact:
                artifact = _fallback_artifact(request.context, fallback, preferred_artifact_type, pinned_tasks=pinned_tasks)
                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            await trace.log_assistant_message(fallback)
            await trace.complete(success=True)

        return StreamingResponse(fallback_stream(), media_type="text/event-stream")

    llm = get_growth_llm()
    loaded_prompt = await load_context_studio_system_prompt(
        db,
        variables=_context_studio_system_prompt_vars(request.context),
    )
    try:
        if trace.chat:
            trace.chat.prompt_key = loaded_prompt.key
            trace.chat.prompt_version = loaded_prompt.version
            await db.flush()
        await trace.log_prompt_loaded(loaded_prompt.key, version=loaded_prompt.version, source=loaded_prompt.source)
    except Exception:
        pass
    system_prompt = _build_finance_system_prompt(
        ctx_for_policy,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        context_studio_system_prompt=loaded_prompt.content_template,
    )

    async def generate_stream():
        accumulated = ""
        streamed_visible = ""
        no_streamable_content = False

        # First byte immediately (prevents client/proxies from waiting silently).
        yield f"data: {json.dumps({'type': 'status', 'status': 'starting'})}\n\n"

        keepalive_seconds = 10
        first_token_timeout_seconds = 30
        total_timeout_seconds = 180
        started_at = time.monotonic()
        saw_any_token = False

        queue: "asyncio.Queue[dict | None]" = asyncio.Queue()

        async def _producer():
            try:
                async for chunk in llm.generate_stream(
                    prompt=prompt or last_user_message,
                    system_prompt=system_prompt,
                    temperature=0.4,
                    max_tokens=4096,
                ):
                    await queue.put(chunk)
            finally:
                await queue.put(None)

        producer_task = asyncio.create_task(_producer())

        async def _drain_and_cancel(reason: str):
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass
            try:
                await trace.complete(success=False, error=reason)
            except Exception:
                pass
            yield f"data: {json.dumps({'type': 'error', 'error': reason})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        try:
            while True:
                now = time.monotonic()
                if now - started_at > total_timeout_seconds:
                    async for line in _drain_and_cancel("Request timed out (server). Please retry."):
                        yield line
                    return

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'ping'})}\n\n"
                    if not saw_any_token and (time.monotonic() - started_at) > first_token_timeout_seconds:
                        async for line in _drain_and_cancel("No response from AI service (timeout). Please retry."):
                            yield line
                        return
                    continue

                if item is None:
                    break

                chunk = item
                chunk_type = chunk.get("type")

                if chunk_type == "content" and chunk.get("content"):
                    if chunk.get("content_kind") == "reasoning":
                        continue

                    accumulated += str(chunk.get("content") or "")

                    force_html_artifact = (not require_artifact) and (find_likely_html_start(accumulated) is not None)
                    artifact_mode = require_artifact or force_html_artifact

                    visible = _strip_artifact_markup_for_stream(accumulated)
                    if artifact_mode:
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
                        yield f"data: {json.dumps({'type': 'content', 'content': delta})}\n\n"
                    continue

                if chunk_type == "error":
                    reason = str(chunk.get("error") or "Streaming error")
                    if reason == "No streamable content received from provider":
                        no_streamable_content = True
                        continue

                    async for line in _drain_and_cancel(reason):
                        yield line
                    return

            try:
                if not producer_task.done():
                    await producer_task
            except Exception:
                pass

            if not accumulated.strip():
                chat_summary = build_deterministic_task_summary(request.context, pinned_tasks).strip()
                if chat_summary:
                    yield f"data: {json.dumps({'type': 'content', 'content': chat_summary})}\n\n"

                if require_artifact:
                    artifact = _fallback_artifact(
                        request.context,
                        chat_summary or last_user_message,
                        preferred_artifact_type,
                        pinned_tasks=pinned_tasks,
                    )
                    yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"

                try:
                    logger.warning(
                        "finance_chat_stream empty LLM output; used deterministic fallback no_streamable=%s domain=%s operation=%s month=%s",
                        no_streamable_content,
                        str((request.context or {}).get("domain") or ""),
                        str((request.context or {}).get("operation_type") or ""),
                        str((request.context or {}).get("month_key") or ""),
                    )
                except Exception:
                    pass

                try:
                    await trace.log_assistant_message(chat_summary)
                    await trace.complete(success=True)
                except Exception:
                    pass

                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            raw_artifacts = _extract_artifacts_from_text(accumulated)
            candidate = raw_artifacts[0] if raw_artifacts else None

            force_html_artifact_final = find_likely_html_start(accumulated) is not None
            require_artifact_effective = require_artifact or force_html_artifact_final
            preferred_type_effective = "text/html" if force_html_artifact_final else preferred_artifact_type

            def _needs_repair(artifact: Optional[Dict[str, Any]]) -> bool:
                if not artifact:
                    return True
                if require_artifact_effective and artifact.get("type") != preferred_type_effective:
                    return True
                ok, _reason = _artifact_is_valid(artifact.get("type") or "", artifact.get("content") or "")
                return not ok

            artifact: Optional[Dict[str, Any]] = None
            chat_part_override: Optional[str] = None
            wants_artifact = require_artifact_effective or candidate is not None
            salvage_attempted = False
            salvage_success = False

            if (
                wants_artifact
                and artifact is None
                and candidate is None
                and require_artifact_effective
                and preferred_type_effective == "text/html"
            ):
                salvage_attempted = True
                ctx = request.context or {}
                month_key = ctx.get("month_key") or datetime.utcnow().strftime("%Y-%m")
                operation = (ctx.get("operation_type") or "reporting").replace("_", " ").title()
                salvage_title = f"{month_key} {operation} Summary".strip()
                salvaged = wrap_bare_html_as_artifact(
                    accumulated,
                    title=salvage_title,
                    preferred_type="text/html",
                    identifier=_slugify(salvage_title),
                )
                if salvaged:
                    chat_part_override, artifact = salvaged
                    salvage_success = True

            repaired: Optional[Dict[str, Any]] = None
            if wants_artifact and artifact is None:
                if _needs_repair(candidate):
                    repaired = await _repair_artifact_with_llm(
                        llm,
                        last_user_message,
                        accumulated,
                        request.context,
                        preferred_type_effective,
                    )
                    if repaired and not _needs_repair(repaired):
                        artifact = repaired
                    else:
                        if candidate:
                            ok, _reason = _artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
                            if ok and candidate.get("type") == preferred_type_effective:
                                artifact = candidate

                        if not artifact and require_artifact_effective:
                            try:
                                ctx = request.context or {}
                                candidate_type = (candidate or {}).get("type") if candidate else None
                                candidate_state = "missing"
                                if candidate_type:
                                    if require_artifact_effective and candidate_type != preferred_type_effective:
                                        candidate_state = f"type_mismatch:{candidate_type}"
                                    else:
                                        ok, reason = _artifact_is_valid(
                                            str(candidate_type),
                                            str((candidate or {}).get("content") or ""),
                                        )
                                        candidate_state = "ok" if ok else f"invalid:{reason}"

                                repaired_type = (repaired or {}).get("type") if repaired else None
                                repaired_state = "missing"
                                if repaired_type:
                                    if require_artifact_effective and repaired_type != preferred_type_effective:
                                        repaired_state = f"type_mismatch:{repaired_type}"
                                    else:
                                        ok, reason = _artifact_is_valid(
                                            str(repaired_type),
                                            str((repaired or {}).get("content") or ""),
                                        )
                                        repaired_state = "ok" if ok else f"invalid:{reason}"

                                logger.warning(
                                    "finance_chat_stream artifact fallback used trace_id=%s require_artifact=%s preferred_type=%s candidate=%s repaired=%s "
                                    "salvage_attempted=%s salvage_success=%s domain=%s operation=%s month=%s",
                                    str(trace.chat.id) if trace.chat else None,
                                    require_artifact_effective,
                                    preferred_type_effective,
                                    candidate_state,
                                    repaired_state,
                                    salvage_attempted,
                                    salvage_success,
                                    str(ctx.get("domain") or ""),
                                    str(ctx.get("operation_type") or ""),
                                    str(ctx.get("month_key") or ""),
                                )
                            except Exception:
                                pass

                            artifact = _fallback_artifact(
                                request.context,
                                _strip_artifact_markup_for_stream(accumulated) or accumulated,
                                preferred_type_effective,
                                pinned_tasks=pinned_tasks,
                            )
                else:
                    artifact = candidate

            if artifact:
                if not streamed_visible.strip():
                    chat_summary = build_deterministic_task_summary(request.context, pinned_tasks).strip()
                    if not chat_summary:
                        chat_summary = _build_artifact_only_chat_summary(last_user_message, artifact, request.context)
                    if chat_summary:
                        yield f"data: {json.dumps({'type': 'content', 'content': chat_summary})}\n\n"

                yield f"data: {json.dumps({'type': 'artifact_complete', 'artifact': artifact})}\n\n"

            yield f"data: {json.dumps({'type': 'done'})}\n\n"

            await trace.log_assistant_message(accumulated)
            await trace.complete(success=True)
        except Exception as exc:
            logger.exception("Finance chat stream error: %s", exc)
            try:
                await trace.complete(success=False, error=str(exc))
            except Exception:
                pass
            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        finally:
            if not producer_task.done():
                producer_task.cancel()
                try:
                    await producer_task
                except Exception:
                    pass


    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
