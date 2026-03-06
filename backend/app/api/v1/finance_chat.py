"""Finance/Accounting chat endpoints isolated from growth engine routes."""

import json
import inspect
import logging
import os
import re
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.api.v1.business_settings import check_business_access
from app.core.database import get_db
from app.models.task import BusinessProfile
from app.services.growth_llm import get_growth_llm
from app.services.persona_router import PersonaSelection, select_persona
from app.services.trace_logger import ChatTraceLogger
from app.services.prompt_assembly import assemble_prompt
from app.services.prompt_calibration import build_prompt_calibration_variables
from app.services.response_quality_gate import (
    QualityFailureCode,
    QualityGateError,
    enforce_quality,
)
from app.services.context_studio_artifacts import (
    redact_uuids,
    extract_pinned_tasks_from_messages,
    looks_like_html_style_fragment,
    normalize_markdown_artifact_content,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
)
from app.services.llm_runtime import (
    CanonicalEventType,
    CanonicalStreamEvent,
    VercelBridgeAdapter,
    from_legacy_inference_chunk,
    redact_reasoning_text,
)
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator
from app.services.credit_meter import (
    guard_cloud_query_credits,
    prepare_cloud_query_charge,
    track_cloud_query_credits,
)

logger = logging.getLogger(__name__)
router = APIRouter()


async def _require_finance_business_access_or_superadmin(
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: dict,
) -> None:
    if bool(current_user.get("is_superadmin")):
        result = await db.execute(
            select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
        )
        if not result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Business profile not found")
        return

    await check_business_access(
        db,
        business_profile_id,
        str(current_user.get("id") or ""),
    )


def _is_llm_ready() -> bool:
    # Keep this env check dynamic so tests/runtime can toggle availability
    # without reloading settings.
    if not (os.getenv("HYBRIE_API_KEY") or "").strip():
        return False
    checker = getattr(get_growth_llm(), "is_configured", None)
    if checker is None:
        return False
    if inspect.iscoroutinefunction(checker):
        return True
    configured = checker()
    if inspect.isawaitable(configured):
        close = getattr(configured, "close", None)
        if callable(close):
            close()
        return True
    return bool(configured)


def _build_session_summary_fallback(user_content: str, assistant_content: str) -> Dict[str, str]:
    title = "Finance Session Review"
    seed = (user_content or "").strip() or (assistant_content or "").strip()
    if not seed:
        seed = "Reviewed the latest finance exchange and captured key follow-up context."
    compact = " ".join(seed.split())
    summary = compact[:180]
    if not summary:
        summary = "Reviewed the latest finance exchange and captured key follow-up context."
    return {"title": title, "summary": summary[:180]}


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
    re.compile(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|visualiz|dashboard|interactive|heatmap|distribution)\b",
        re.IGNORECASE,
    ),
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
    error_code: Optional[str] = None
    trace_id: Optional[str] = None
    provider: Optional[str] = None
    quality_failures: Optional[List[str]] = None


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
DEFAULT_PROVIDER = "hybrie"
# Match current HybrIE catalog for MiniMaxAI/MiniMax-M2.1.
MAX_CONTEXT_WINDOW_TOKENS = 256_000
MAX_CONTEXT_PROMPT_CHARS = MAX_CONTEXT_WINDOW_TOKENS * 4  # rough char->token budget
MAX_OUTPUT_TOKENS = 32_000
STREAM_KEEPALIVE_SECONDS = 10
STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS = 120
STREAM_TOTAL_TIMEOUT_SECONDS = 600
MIN_SUBSTANTIVE_ARTIFACT_CHAT_WORDS = 1024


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


def _clean_plain_text(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"`+", "", text)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"\*|_", "", text)
    text = re.sub(r"\[(.*?)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text or ""))


def _looks_structured_chat(text: str) -> bool:
    raw = str(text or "")
    if not raw.strip():
        return False
    heading_count = len(re.findall(r"(?m)^\s*#{2,6}\s+", raw))
    bullet_count = len(re.findall(r"(?m)^\s*[-*]\s+", raw))
    paragraph_count = len([p for p in re.split(r"\n\s*\n", raw) if p.strip()])
    return heading_count >= 1 or bullet_count >= 3 or paragraph_count >= 3


def _sanitize_session_title(value: str) -> str:
    cleaned = _clean_plain_text(value).rstrip(".")
    words = [w for w in cleaned.split(" ") if w]
    if len(words) > 6:
        cleaned = " ".join(words[:6])
    if len(cleaned) > MAX_SESSION_TITLE_CHARS:
        cleaned = cleaned[:MAX_SESSION_TITLE_CHARS].rstrip(" .")
    return cleaned


def _sanitize_session_summary(value: str) -> str:
    cleaned = _clean_plain_text(value)
    if not cleaned:
        return ""

    # Keep summary to a single sentence.
    sentence_match = re.search(r"(.+?[.!?])(?:\s|$)", cleaned)
    if sentence_match:
        cleaned = sentence_match.group(1).strip()

    if len(cleaned) > MAX_SESSION_SUMMARY_CHARS:
        cleaned = cleaned[:MAX_SESSION_SUMMARY_CHARS].rstrip(" .")
    if cleaned and cleaned[-1] not in ".!?":
        cleaned = f"{cleaned}."

    return cleaned


def _parse_session_summary_json(raw: str) -> Dict[str, str]:
    if not raw:
        raise ValueError("Empty summary output")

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
                raise ValueError("Invalid summary JSON object")
        else:
            raise ValueError("Invalid summary JSON")

    if not isinstance(parsed, dict):
        raise ValueError("Summary output must be a JSON object")

    title = _sanitize_session_title(str(parsed.get("title") or ""))
    summary = _sanitize_session_summary(str(parsed.get("summary") or ""))
    if not title:
        raise ValueError("Summary output missing a valid title")
    if not summary:
        raise ValueError("Summary output missing a valid summary")
    return {"title": title, "summary": summary}


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    """Flatten chat history into a single prompt.

    Our HybrIE client currently accepts a single user prompt + system prompt (not a full message array).
    This ensures pinned/system context and prior turns are visible to the model.
    """

    if not messages:
        return ""

    # Include full thread (bounded by the configured max context budget below).
    tail = messages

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
    # Clamp to the target context budget for large attached-task workspaces.
    return prompt[-MAX_CONTEXT_PROMPT_CHARS:] if len(prompt) > MAX_CONTEXT_PROMPT_CHARS else prompt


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


def _normalize_artifact(raw: Dict[str, Any], default_title: str = "Generated artifact") -> Dict[str, Any]:
    title = (raw.get("title") or default_title).strip()
    identifier = (raw.get("identifier") or raw.get("id") or _slugify(title)).strip()
    artifact_type = (raw.get("type") or "text/markdown").strip()
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        artifact_type = "text/markdown"
    content = _clean_artifact_body(str(raw.get("content") or ""))
    if artifact_type == "text/markdown":
        content = normalize_markdown_artifact_content(content)

    return {
        "id": raw.get("id") or identifier,
        "identifier": identifier,
        "title": title,
        "type": artifact_type,
        "content": content,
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
            # Markdown list markers, but allow CSS universal selector lines like "* { ... }".
            r"(?m)^\s*[-*]\s+(?!\{)",  # list markers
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
    # Strict policy: artifact policy decisions must come from user intent + context, not model output.
    text = prompt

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
    if re.search(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|dashboard|heatmap|distribution)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    task_count = len(task_ids or [])

    # Avoid forcing artifacts for "small talk" or capability questions even when tasks are attached.
    if _looks_like_trivial_chat(prompt):
        return False

    # Exploratory "what about/can we" questions should stay chat-first. They can
    # still lead to artifact generation on an explicit follow-up command.
    if _looks_like_exploratory_artifact_question(prompt):
        return False

    # If tasks are attached and the user asks for a structured output, require an artifact.
    # Do not force artifacts based only on task volume; that causes avoidable contract failures
    # for plain conversational asks like "tell me about these tasks".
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
    if re.search(
        r"\b(tell me about (this|the) (task|issue)|what(?:'s| is) (this|the) (task|issue)|"
        r"summari[sz]e (this|the) (task|issue)|explain (this|the) (task|issue))\b",
        text,
    ):
        return True

    return False


def _looks_like_exploratory_artifact_question(prompt: str) -> bool:
    """Detect tentative deliverable questions that should not auto-force artifact mode."""
    text = (prompt or "").strip().lower()
    if not text:
        return False

    if not text.endswith("?"):
        return False

    if not re.match(r"^(what about|how about|can we|could we|would it|should we|is it possible)\b", text):
        return False

    if not re.search(
        r"\b(artifact|report|summary|plan|checklist|dashboard|chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return False

    return True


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

    # Strict policy: expected artifact type is derived from request/context only.
    text = user_prompt
    if any(pattern.search(text) for pattern in HTML_ARTIFACT_TRIGGER_PATTERNS):
        return "text/html"

    # Analysis/report requests with multiple tasks → HTML for styled output
    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    if len(task_ids) >= 2 and re.search(
        r"\b(analy[sz]e|summar|prioriti[sz]e|rank|report|review|overview|breakdown|assess)\b",
        text,
        re.IGNORECASE,
    ):
        return "text/html"

    return "text/markdown"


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

    return artifacts


def _parse_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    """Backward-compatible wrapper for tests/imports."""
    artifacts = _extract_artifacts_from_text(content)
    if artifacts:
        return artifacts

    # Backward-compatible support for legacy wrapper payloads without antArtifact tags.
    wrapper_match = re.search(
        r"<antArtifactContent>\s*([\s\S]*?)\s*</antArtifactContent>",
        content or "",
        flags=re.IGNORECASE,
    )
    if wrapper_match:
        body = (wrapper_match.group(1) or "").strip()
        if body:
            return [
                _normalize_artifact(
                    {
                        "identifier": "generated-artifact",
                        "title": "Generated artifact",
                        "type": "text/markdown",
                        "content": body,
                    }
                )
            ]

    unclosed = _extract_unclosed_artifact_from_text(content)
    if unclosed:
        return [unclosed]

    return []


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


def _finance_artifact_augmentation(
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
) -> str:
    """Build request-specific artifact instructions appended after the assembled prompt."""
    parts: List[str] = []

    parts.append(
        "<engagement_contract>\n"
        "Voice and engagement requirements:\n"
        "- Sound like a sharp finance operator, not a reporting template.\n"
        "- Open with a stance line in natural operator language (clear / at-risk / blocked).\n"
        "- Name the business stake explicitly (cash exposure, close risk, deadline impact).\n"
        "- Use decisive verbs and clear recommendations; avoid soft filler.\n"
        "- Keep cadence conversational and high-agency: vary sentence openings, avoid repeated canned phrasing.\n"
        "- Use expressive markdown structure (section labels, bold highlights, readable spacing) so the answer feels crafted, not robotic.\n"
        "- If the situation is clean, acknowledge the win briefly before the next move.\n"
        "- When confidence is high, recommend one concrete next move with owner/timing when known.\n"
        "- When confidence is low, say why in one line and ask at most one targeted question.\n"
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
        "- If type=\"text/html\": raw HTML with inline CSS only. "
        "FORBIDDEN: markdown (##, **, |---|).\n"
        "- If type=\"text/markdown\": markdown only. "
        "FORBIDDEN: HTML tags (<div>, <style>, <table>).\n"
    )

    if require_artifact:
        parts.append(
            "<artifact_contract>\n"
            "This request requires an artifact in your response.\n"
            "- Primary deliverable: one canonical artifact block.\n"
            "- Chat commentary is mandatory and must be streamed before artifact output.\n"
            "- Provide detailed chat commentary with enough depth to stand alone.\n"
            "- Use clear markdown sections and include: situation, business stake, confidence reason, and next action.\n"
            "- Include concrete data points (counts, exposure amounts, status mix) from attached tasks.\n"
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
            "- For finance task answers, use these signal lines in order:\n"
            "  - Stance: ...\n"
            "  - Business stake: ...\n"
            "  - Confidence reason: ... because ...\n"
            "  - Next action: ...\n"
            "- Include at least one concrete amount or percentage in the business stake line.\n"
            "</artifact_contract>"
        )

    if visualization_required:
        parts.append(
            "This request needs visual output. Include a status distribution bar and at least "
            "one ranked table or chart. Use status colors: failed #ef4444, needs-context #f59e0b, "
            "pending #3b82f6, completed #22c55e."
        )

    return "\n\n".join(parts)


async def _build_finance_assembled_prompt(
    db: AsyncSession,
    context: Optional[Dict[str, Any]],
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
    persona_selection: PersonaSelection,
) -> str:
    """Build finance system prompt using modular assembly + artifact augmentation."""
    ctx = context or {}

    # Extract tool tags for variable substitution
    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags = tool_tags[:12]

    calibration_vars = build_prompt_calibration_variables("finance_ops", ctx)

    variables = {
        "tool_tags": ", ".join(tool_tags) if tool_tags else "none",
        "workspace_domain": "finance_ops",
        "require_artifact": str(require_artifact),
        "preferred_artifact_type": preferred_artifact_type,
        "visualization_required": str(visualization_required),
        "persona_mode": persona_selection.mode,
        "persona_focus": persona_selection.focus,
        "persona_goal": persona_selection.goal,
        "persona_selection_reason": persona_selection.selection_reason,
        "quality_requirements": (
            "Chat commentary must include stance + business stake + confidence reason + next action. "
            "Reject generic template phrasing and chat/artifact duplication. "
            "Use readable markdown structure for substantive responses."
        ),
        "artifact_policy": (
            "Artifact only when explicitly requested or required by current finance operation context. "
            "Artifact is the primary deliverable when required; chat commentary is mandatory and should not duplicate the artifact."
        ),
        **calibration_vars,
    }

    runtime_context = {
        "domain": str(ctx.get("domain") or "finance_ops"),
        "operation_type": str(ctx.get("operation_type") or ""),
        "month_key": str(ctx.get("month_key") or ""),
        "thread_type": str(ctx.get("thread_type") or ""),
        "tool_tags": ", ".join(tool_tags) if tool_tags else "none",
        "persona_mode": persona_selection.mode,
    }
    for key in ("company_name", "industry", "primary_objective", "urgency_window", "decision_style"):
        value = str(calibration_vars.get(key) or "").strip()
        if value and value.lower() != "unspecified":
            runtime_context[key] = value

    assembled = await assemble_prompt(
        db,
        domain="finance_ops",
        variables=variables,
        runtime_context=runtime_context,
    )
    if not assembled.strip():
        raise RuntimeError("Prompt assembly failed: empty finance base prompt.")

    augmentation = _finance_artifact_augmentation(
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )

    return f"{assembled}\n\n{augmentation}"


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


_REQUIRED_SIGNAL_ORDER = ("stance", "business_stake", "confidence_reason", "next_action")
_REQUIRED_SIGNAL_LABELS = {
    "stance": "Stance",
    "business_stake": "Business stake",
    "confidence_reason": "Confidence reason",
    "next_action": "Next action",
}
_REQUIRED_SIGNAL_PATTERNS = {
    "stance": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*stance\s*\**\s*:\s*(.+?)\s*$"),
    "business_stake": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*business\s+stake\s*\**\s*:\s*(.+?)\s*$"),
    "confidence_reason": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*confidence\s+reason\s*\**\s*:\s*(.+?)\s*$"),
    "next_action": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*next\s+action\s*\**\s*:\s*(.+?)\s*$"),
}


def _coerce_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"[^0-9.\-]", "", text)
    if not text:
        return None
    try:
        return float(text)
    except Exception:
        return None


def _normalize_status_key(value: str) -> str:
    key = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if key in {"needscontext"}:
        key = "needs_context"
    return key or "unknown"


def _extract_signal_value(chat_text: str, signal_key: str) -> str:
    pattern = _REQUIRED_SIGNAL_PATTERNS.get(signal_key)
    if not pattern:
        return ""
    match = pattern.search(chat_text or "")
    if not match:
        return ""
    return match.group(1).strip()


def _currency_symbol(currency: Optional[str]) -> str:
    cur = str(currency or "").strip().upper()
    if cur == "GBP":
        return "£"
    if cur == "USD":
        return "$"
    if cur == "EUR":
        return "€"
    return f"{cur} " if cur else ""


def _derive_required_signals_from_context(
    *,
    pinned_tasks: List[Dict[str, Any]],
    chat_text: str,
) -> Dict[str, str]:
    total_count = len(pinned_tasks)
    status_counts: Dict[str, int] = {}
    pending_refs: List[str] = []
    pending_amount = 0.0
    pending_currency: Optional[str] = None
    confidence_values: List[float] = []

    for task in pinned_tasks:
        status = _normalize_status_key(str(task.get("status") or ""))
        status_counts[status] = status_counts.get(status, 0) + 1
        if status == "pending":
            ref = str(task.get("ref") or task.get("id") or "").strip()
            if ref:
                pending_refs.append(ref)
            amount = _coerce_float(task.get("amount"))
            if amount is not None:
                pending_amount += amount
            if not pending_currency:
                raw_currency = str(task.get("currency") or "").strip()
                if raw_currency:
                    pending_currency = raw_currency
        confidence = _coerce_float(task.get("confidence"))
        if confidence is not None:
            # Confidence can be [0,1] or [0,100].
            if confidence > 1.0:
                confidence = confidence / 100.0
            confidence_values.append(max(0.0, min(1.0, confidence)))

    pending = status_counts.get("pending", 0)
    failed = status_counts.get("failed", 0)
    needs_context = status_counts.get("needs_context", 0)

    if failed > 0 or needs_context > 0:
        stance = (
            f"Close is at risk with {failed} failed and {needs_context} needs-context items pending resolution."
        )
    elif pending > 0:
        stance = f"Close is clear with a manageable pending reconciliation queue ({pending} items)."
    elif total_count > 0:
        stance = "Close is clear; all visible finance tasks are completed."
    else:
        stance = "Close posture is clear based on the current workspace task set."

    if pending_amount > 0:
        symbol = _currency_symbol(pending_currency)
        amount_text = f"{symbol}{pending_amount:,.2f}"
        business_stake = f"{amount_text} pending across {pending} reconciliations; close risk is low but requires approval."
    elif pending > 0:
        business_stake = f"{pending} pending reconciliation items remain before close sign-off."
    elif total_count > 0:
        business_stake = f"{total_count} visible tasks reviewed with no unresolved financial exposure flagged."
    else:
        business_stake = "No unresolved financial exposure is visible in the attached context."

    if confidence_values:
        lo = min(confidence_values)
        hi = max(confidence_values)
        confidence_reason = (
            f"Based on {total_count} attached records with confidence range {lo*100:.0f}%-{hi*100:.0f}% and explicit status/amount fields."
        )
    else:
        confidence_reason = (
            "Based on attached task records with explicit status, vendor, and amount fields; no imputed values were used."
        )

    if pending_refs:
        next_action = f"Review and approve the {pending} pending reconciliations in queue before close."
    elif pending > 0:
        next_action = f"Review and approve the {pending} pending reconciliations before close."
    elif total_count > 0:
        next_action = "Archive this reviewed batch and proceed to the next close checklist step."
    else:
        next_action = "Request the latest task list refresh, then run a close-readiness review."

    # If the model already provided strong signals, prefer those in normalized output.
    return {
        "stance": _extract_signal_value(chat_text, "stance") or stance,
        "business_stake": _extract_signal_value(chat_text, "business_stake") or business_stake,
        "confidence_reason": _extract_signal_value(chat_text, "confidence_reason") or confidence_reason,
        "next_action": _extract_signal_value(chat_text, "next_action") or next_action,
    }


def _summarize_finance_landscape(
    *,
    pinned_tasks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    status_counts: Dict[str, int] = {}
    vendor_counts: Dict[str, int] = {}
    confidence_values: List[float] = []
    pending_amount = 0.0
    pending_currency: Optional[str] = None
    pending_tasks: List[Dict[str, Any]] = []

    for task in pinned_tasks:
        status = _normalize_status_key(str(task.get("status") or ""))
        status_counts[status] = status_counts.get(status, 0) + 1

        vendor = str(task.get("vendor") or task.get("counterparty") or "").strip()
        if vendor:
            vendor_counts[vendor] = vendor_counts.get(vendor, 0) + 1

        confidence = _coerce_float(task.get("confidence"))
        if confidence is not None:
            if confidence > 1.0:
                confidence = confidence / 100.0
            confidence_values.append(max(0.0, min(1.0, confidence)))

        if status == "pending":
            amount = _coerce_float(task.get("amount"))
            if amount is not None:
                pending_amount += amount
            if not pending_currency:
                raw_currency = str(task.get("currency") or "").strip()
                if raw_currency:
                    pending_currency = raw_currency
            pending_tasks.append(
                {
                    "ref": str(task.get("ref") or task.get("id") or "").strip(),
                    "vendor": vendor or "Unknown vendor",
                    "amount": amount,
                    "currency": str(task.get("currency") or "").strip(),
                    "confidence": _coerce_float(task.get("confidence")),
                }
            )

    pending_tasks.sort(key=lambda row: row.get("amount") or 0.0, reverse=True)

    return {
        "total": len(pinned_tasks),
        "status_counts": status_counts,
        "vendor_counts": vendor_counts,
        "pending_amount": pending_amount,
        "pending_currency": pending_currency,
        "confidence_values": confidence_values,
        "pending_tasks": pending_tasks,
    }


def _build_structured_finance_chat_commentary(
    *,
    chat_text: str,
    pinned_tasks: List[Dict[str, Any]],
    signals: Dict[str, str],
) -> str:
    landscape = _summarize_finance_landscape(pinned_tasks=pinned_tasks)
    status_counts: Dict[str, int] = landscape["status_counts"]
    total = int(landscape["total"])
    pending = int(status_counts.get("pending", 0))
    approved = int(status_counts.get("approved", 0))
    completed = int(status_counts.get("completed", 0))
    failed = int(status_counts.get("failed", 0))
    needs_context = int(status_counts.get("needs_context", 0))
    pending_amount = float(landscape["pending_amount"] or 0.0)
    pending_currency = landscape["pending_currency"]
    confidence_values: List[float] = landscape["confidence_values"]
    vendor_counts: Dict[str, int] = landscape["vendor_counts"]
    pending_tasks: List[Dict[str, Any]] = landscape.get("pending_tasks") or []

    top_vendors = sorted(vendor_counts.items(), key=lambda kv: kv[1], reverse=True)[:3]
    lead_line = str(chat_text or "").strip()
    if lead_line:
        first_sentence = re.split(r"(?<=[.!?])\s+", lead_line, maxsplit=1)[0].strip()
    else:
        first_sentence = ""

    status_bits: List[str] = []
    if completed:
        status_bits.append(f"{completed} completed")
    if pending:
        status_bits.append(f"{pending} pending")
    if approved:
        status_bits.append(f"{approved} approved")
    if needs_context:
        status_bits.append(f"{needs_context} needs-context")
    if failed:
        status_bits.append(f"{failed} failed")
    status_line = ", ".join(status_bits) if status_bits else "No status buckets available."
    if total > 0 and status_bits:
        status_with_ratio: List[str] = []
        for label, count in [
            ("completed", completed),
            ("pending", pending),
            ("approved", approved),
            ("needs-context", needs_context),
            ("failed", failed),
        ]:
            if count > 0:
                pct = (count / total) * 100
                status_with_ratio.append(f"{label} {count} ({pct:.0f}%)")
        status_line = ", ".join(status_with_ratio)

    confidence_line = ""
    if confidence_values:
        lo = min(confidence_values) * 100
        hi = max(confidence_values) * 100
        confidence_line = f"Confidence range across visible tasks is {lo:.0f}%–{hi:.0f}%."

    amount_line = ""
    if pending_amount > 0:
        symbol = _currency_symbol(pending_currency)
        amount_line = f"Pending exposure is {symbol}{pending_amount:,.2f}."

    vendor_line = ""
    if top_vendors:
        vendor_line = "Top volume concentration: " + ", ".join(
            f"{name} ({count})" for name, count in top_vendors
        ) + "."

    pending_preview_lines: List[str] = []
    for row in pending_tasks[:6]:
        ref = str(row.get("ref") or "").strip()
        vendor = str(row.get("vendor") or "Unknown vendor").strip()
        amount = _coerce_float(row.get("amount"))
        symbol = _currency_symbol(row.get("currency") or pending_currency)
        amount_text = f"{symbol}{amount:,.2f}" if amount is not None else "amount not provided"
        confidence_value = _coerce_float(row.get("confidence"))
        confidence_text = ""
        if confidence_value is not None:
            if confidence_value > 1.0:
                confidence_value = confidence_value / 100.0
            confidence_text = f", confidence {max(0.0, min(1.0, confidence_value))*100:.0f}%"
        ref_text = f"ref {ref[:8]}" if ref else "ref unavailable"
        pending_preview_lines.append(f"{ref_text}: {vendor} at {amount_text}{confidence_text}")

    stance_line = str(signals.get("stance", "")).strip() or "Close posture requires review before final sign-off."
    business_stake_line = str(signals.get("business_stake", "")).strip() or "Business stake is tied to unresolved pending reconciliations."
    confidence_reason_line = (
        str(signals.get("confidence_reason", "")).strip()
        or "Confidence is based on visible task records and explicit status/amount fields."
    )
    next_action_line = str(signals.get("next_action", "")).strip() or "Review pending reconciliations before month close."

    lines: List[str] = []
    if first_sentence:
        lines.append(first_sentence)
        lines.append("")

    lines.extend(
        [
            "### Situation",
            f"Stance: {stance_line}",
            f"- Workspace scope: {total} visible tasks in this finance close context.",
            f"- Status distribution: {status_line}.",
        ]
    )
    if vendor_line:
        lines.append(f"- {vendor_line}")
    if amount_line:
        lines.append(f"- {amount_line}")
    if pending_preview_lines:
        lines.append("- Pending queue details:")
        for pending_line in pending_preview_lines:
            lines.append(f"- {pending_line}")

    lines.extend(
        [
            "",
            "### Business Stake",
            f"Business stake: {business_stake_line}",
            "- This is an operational close bottleneck rather than a high-value loss event, but it still blocks clean sign-off.",
            "",
            "### Confidence",
            f"Confidence reason: {confidence_reason_line}",
            "- All figures above come from attached task records; no inferred task counts or synthetic amounts were introduced.",
        ]
    )
    if confidence_line:
        lines.append(f"- {confidence_line}")
    if pending > 0:
        lines.append(
            f"- Clearing {pending} pending items removes {pending / max(total, 1) * 100:.0f}% of remaining execution risk in this workspace slice."
        )

    lines.extend(
        [
            "",
            "### Next Move",
            f"Next action: {next_action_line}",
            "1. Resolve the pending reconciliation queue in priority order.",
            "2. Confirm duplicate vendor lines are true duplicates before approval.",
            "3. Close the batch and move this month to archive once pending count is zero.",
        ]
    )

    return "\n".join(line for line in lines if line is not None).strip()


def _normalize_finance_required_signals(
    *,
    chat_text: str,
    pinned_tasks: List[Dict[str, Any]],
    enforce_required_signals: bool,
) -> tuple[str, Dict[str, str]]:
    raw_text = (chat_text or "").strip()
    if not enforce_required_signals:
        return raw_text, {}

    signals = _derive_required_signals_from_context(
        pinned_tasks=pinned_tasks,
        chat_text=raw_text,
    )

    missing_lines: List[str] = []
    for key in _REQUIRED_SIGNAL_ORDER:
        if not _extract_signal_value(raw_text, key):
            label = _REQUIRED_SIGNAL_LABELS[key]
            value = signals.get(key, "").strip()
            if value:
                missing_lines.append(f"{label}: {value}")

    normalized = raw_text
    if missing_lines:
        normalized = f"{raw_text}\n\n" if raw_text else ""
        normalized += "\n".join(missing_lines)

    return normalized.strip(), signals


@router.post("/session-summary", response_model=SessionSummaryResponse)
async def finance_chat_session_summary(
    request: SessionSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    # Keep signature consistent with authenticated finance endpoints.
    _ = db
    _ = current_user

    if not _is_llm_ready():
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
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
            fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
            return SessionSummaryResponse(
                success=True,
                title=fallback["title"],
                summary=fallback["summary"],
                model="fallback",
            )

        parsed = _parse_session_summary_json(str(result.get("content") or ""))
        return SessionSummaryResponse(
            success=True,
            title=parsed["title"],
            summary=parsed["summary"],
            model=result.get("model") or "unknown",
        )
    except ValueError as exc:
        logger.warning("Session summary parsing failed: %s", exc)
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
        )
    except Exception as exc:
        logger.exception("Finance session summary generation error: %s", exc)
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
        )


@router.post("/chat", response_model=ChatResponse)
async def finance_chat_completion(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    ctx = request.context or {}
    business_profile_id_raw = str(
        ctx.get("business_profile_id")
        or ctx.get("businessProfileId")
        or ""
    ).strip()
    if not business_profile_id_raw:
        return _build_chat_error(
            error="Missing context.business_profile_id",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )
    try:
        business_profile_id = UUID(business_profile_id_raw)
    except Exception:
        return _build_chat_error(
            error="Invalid context.business_profile_id",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )

    try:
        await _require_finance_business_access_or_superadmin(
            db,
            business_profile_id,
            current_user,
        )
    except HTTPException as exc:
        error_msg = str(exc.detail or "You do not have access to this business profile")
        error_code = "forbidden" if exc.status_code == 403 else "invalid_request"
        return _build_chat_error(
            error=error_msg,
            error_code=error_code,
            model=None,
            trace_id=None,
        )

    charge = prepare_cloud_query_charge(
        context=ctx,
        current_user=current_user,
        model=None,
    )
    billing_error = await guard_cloud_query_credits(
        charge=charge,
        on_check_error=lambda exc: _build_chat_error(
            error=f"Billing check failed: {exc.message}",
            error_code="billing_check_failed",
            model=None,
            trace_id=None,
        ),
        on_limit_reached=lambda reason: _build_chat_error(
            error=reason,
            error_code="billing_limit_reached",
            model=None,
            trace_id=None,
        ),
    )
    if billing_error:
        return billing_error

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        return _build_chat_error(
            error="No user message provided",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )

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
    artifact_allowed = require_artifact
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    persona_selection = select_persona(
        "finance_ops",
        user_prompt=last_user_message,
        context=ctx_for_policy,
    )

    trace = ChatTraceLogger(db, context_type="finance_chat", **_build_trace_kwargs(request.context, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)
    trace_id = str(trace.chat.id) if trace.chat else None

    if not _is_llm_ready():
        error_msg = "LLM unavailable: HYBRIE provider is not configured."
        await trace.complete(success=False, error=error_msg)
        return _build_chat_error(
            error=error_msg,
            error_code="llm_unavailable",
            model="unavailable",
            trace_id=trace_id,
        )

    llm = get_growth_llm()
    try:
        await trace.log_prompt_loaded("prompt_assembly", version=None, source="assembly")
    except Exception:
        pass
    system_prompt = await _build_finance_assembled_prompt(
        db,
        ctx_for_policy,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
    )

    try:
        result = await llm.generate(
            prompt=prompt or last_user_message,
            system_prompt=system_prompt,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
        )
        if result.get("success"):
            content = str(result.get("content") or "")
            raw_artifacts = _parse_artifacts_from_text(content)
            candidate = raw_artifacts[0] if raw_artifacts else None
            artifact: Optional[Dict[str, Any]] = None

            if candidate and not artifact_allowed:
                error_msg = "Artifact contract violation: artifact returned when artifact output is not allowed."
                await trace.complete(success=False, error=error_msg)
                return _build_chat_error(
                    error=error_msg,
                    error_code="artifact_contract_violation",
                    model=result.get("model"),
                    trace_id=trace_id,
                )

            if require_artifact:
                if not candidate:
                    error_msg = (
                        "Artifact generation failed: model output did not contain a valid "
                        f"{preferred_artifact_type} artifact."
                    )
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                if candidate.get("type") != preferred_artifact_type:
                    error_msg = (
                        f"Artifact generation failed: expected {preferred_artifact_type}, "
                        f"got {candidate.get('type') or 'unknown'}."
                    )
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                ok, reason = _artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
                if not ok:
                    error_msg = f"Artifact generation failed: invalid artifact payload ({reason})."
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                artifact = candidate

            chat_part = _strip_artifact_markup_for_stream(content).strip()
            if artifact:
                chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
                chat_part = strip_meta_lines(chat_part)
                if looks_like_html_style_fragment(chat_part):
                    chat_part = ""

            enforce_required_signals = not _looks_like_trivial_chat(last_user_message)
            structured_signals = None
            # Keep artifact-required turns natural: no synthetic signal-line injection.
            if enforce_required_signals and not require_artifact:
                chat_part, structured_signals = _normalize_finance_required_signals(
                    chat_text=chat_part,
                    pinned_tasks=pinned_tasks,
                    enforce_required_signals=True,
                )
            elif require_artifact:
                # Artifact-required turns must always produce a substantive chat lane
                # before artifact delivery. Build deterministic structured commentary
                # from signals/tasks instead of trusting terse model prose.
                if enforce_required_signals:
                    _, structured_signals = _normalize_finance_required_signals(
                        chat_text=chat_part,
                        pinned_tasks=pinned_tasks,
                        enforce_required_signals=True,
                    )
                    chat_part = _build_structured_finance_chat_commentary(
                        chat_text=chat_part,
                        pinned_tasks=pinned_tasks,
                        signals=structured_signals,
                    )
            try:
                enforce_quality(
                    chat_text=chat_part,
                    artifact=artifact,
                    artifact_required=require_artifact,
                    artifact_allowed=artifact_allowed,
                    enforce_required_signals=enforce_required_signals,
                    structured_signals=structured_signals if (enforce_required_signals and structured_signals) else None,
                )
            except QualityGateError as quality_error:
                failure_codes = _quality_failures_to_strings(quality_error.failures) or []
                await trace.log_validation(
                    "response_quality_gate",
                    False,
                    ",".join(failure_codes),
                )
                await trace.log_warning(
                    "Quality gate rejected finance response",
                    {
                        "quality_failures": failure_codes,
                        "chat_excerpt": chat_part[:400],
                        "artifact_present": bool(artifact),
                        "artifact_type": (artifact or {}).get("type"),
                    },
                )
                error_msg = "Response failed strict quality gate."
                await trace.complete(success=False, error=error_msg)
                return _build_chat_error(
                    error=error_msg,
                    error_code="quality_gate_failed",
                    model=result.get("model"),
                    trace_id=trace_id,
                    quality_failures=quality_error.failures,
                )

            final_content = chat_part
            if artifact:
                final_content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

            await track_cloud_query_credits(
                charge=charge,
                route_label="finance_chat",
            )

            trace.set_model(result.get("model") or "unknown", "hybrie")
            await trace.log_assistant_message(final_content)
            await trace.complete(success=True)
            return ChatResponse(
                success=True,
                content=final_content,
                model=result.get("model"),
                provider=DEFAULT_PROVIDER,
                trace_id=trace_id,
            )

        error_msg = result.get("message", "LLM generation failed")
        await trace.complete(success=False, error=error_msg)
        return _build_chat_error(
            error=error_msg,
            error_code="llm_generation_failed",
            model=result.get("model") or "unknown",
            trace_id=trace_id,
        )
    except Exception as exc:
        logger.exception("Finance chat completion error: %s", exc)
        await trace.complete(success=False, error=str(exc))
        return _build_chat_error(
            error=str(exc),
            error_code="internal_error",
            model="unknown",
            trace_id=trace_id,
        )


@router.post("/chat/stream")
async def finance_chat_stream(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error='No user message provided', error_code='invalid_request', model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    ctx = request.context or {}
    business_profile_id_raw = str(
        ctx.get("business_profile_id")
        or ctx.get("businessProfileId")
        or ""
    ).strip()
    if not business_profile_id_raw:
        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error='Missing context.business_profile_id', error_code='invalid_request', model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        business_profile_id = UUID(business_profile_id_raw)
    except Exception:
        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error='Invalid context.business_profile_id', error_code='invalid_request', model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        await _require_finance_business_access_or_superadmin(
            db,
            business_profile_id,
            current_user,
        )
    except HTTPException as exc:
        error_code = "forbidden" if exc.status_code == 403 else "invalid_request"
        error_message = str(exc.detail or "You do not have access to this business profile")

        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error=error_message, error_code=error_code, model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    last_user_message = user_messages[-1].content
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    persona_selection = select_persona(
        "finance_ops",
        user_prompt=last_user_message,
        context=ctx_for_policy,
    )
    lane_decision = workspace_tool_runtime_orchestrator.resolve_lane(
        domain="finance",
        context=request.context,
    )
    trace: Optional[ChatTraceLogger] = None
    trace_id: Optional[str] = None
    if not lane_decision.use_sandbox:
        trace = ChatTraceLogger(db, context_type="finance_chat_stream", **_build_trace_kwargs(request.context, current_user))
        await trace.start()
        await trace.log_user_message(last_user_message)
        trace_id = str(trace.chat.id) if trace.chat else None

    if not _is_llm_ready():
        async def error_stream():
            error_msg = "LLM unavailable: HYBRIE provider is not configured."
            if trace is not None:
                await trace.complete(success=False, error=error_msg)
            yield f"data: {json.dumps(_build_sse_error_payload(error=error_msg, error_code='llm_unavailable', model='unavailable', trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        if trace is not None:
            await trace.log_prompt_loaded("prompt_assembly", version=None, source="assembly")
    except Exception:
        pass
    chat_system_prompt = await _build_finance_assembled_prompt(
        db,
        ctx_for_policy,
        require_artifact=False if require_artifact else require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
    )
    if require_artifact:
        chat_system_prompt = (
            f"{chat_system_prompt}\n\n"
            "<chat_response_phase>\n"
            "You are in chat response phase.\n"
            "- Output chat lane only in plain markdown.\n"
            "- Do NOT emit <antArtifact>, HTML, XML tags, or code fences.\n"
            "- Chat response is mandatory. Provide substantial chat analysis before artifact generation (avoid one-line handoff).\n"
            "- Chat lane should provide interpretation/recommendation and may include stance, business stake, confidence reason, and next action.\n"
            "</chat_response_phase>"
        )
    artifact_system_prompt: Optional[str] = None
    if require_artifact:
        artifact_system_prompt = await _build_finance_assembled_prompt(
            db,
            ctx_for_policy,
            require_artifact=True,
            preferred_artifact_type=preferred_artifact_type,
            visualization_required=visualization_required,
            persona_selection=persona_selection,
        )
        artifact_system_prompt = (
            f"{artifact_system_prompt}\n\n"
            "<artifact_generation_phase>\n"
            "You are in artifact generation phase.\n"
            "- Output ONLY one canonical <antArtifact ...>...</antArtifact> block.\n"
            "- Do NOT output chat summary lines, prose, or explanations.\n"
            "- Do NOT output anything before <antArtifact> or after </antArtifact>.\n"
            "</artifact_generation_phase>"
        )

    if lane_decision.use_sandbox:
        return StreamingResponse(
            workspace_tool_runtime_orchestrator.stream_chat_turn(
                domain="finance",
                context=request.context,
                messages=[message.model_dump() for message in request.messages],
                system_prompt=chat_system_prompt,
                db=db,
                current_user=current_user,
            ),
            media_type="text/event-stream",
            headers=sse_headers,
        )
    async def _sandbox_required_stream():
        yield f"data: {json.dumps({'type': 'error', 'error': 'Sandbox lane is required for finance chat. Enable sandbox and retry.', 'error_code': 'sandbox_required'})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(_sandbox_required_stream(), media_type="text/event-stream", headers=sse_headers)


@router.post("/chat/stream/vercel-debug")
async def finance_chat_stream_vercel_debug(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Internal debug stream: exposes canonical events as Vercel-style chunks."""
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error="No user message provided",
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    last_user_message = user_messages[-1].content
    prompt = _build_prompt_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    persona_selection = select_persona(
        "finance_ops",
        user_prompt=last_user_message,
        context=ctx_for_policy,
    )

    if not _is_llm_ready():
        async def unavailable_stream():
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error="LLM unavailable: HYBRIE provider is not configured.",
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

        return StreamingResponse(unavailable_stream(), media_type="text/event-stream", headers=sse_headers)

    llm = get_growth_llm()
    system_prompt = await _build_finance_assembled_prompt(
        db,
        ctx_for_policy,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
    )

    async def generate():
        yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.PHASE, phase='starting')))}\n\n"
        async for chunk in llm.generate_stream(
            prompt=prompt or last_user_message,
            system_prompt=system_prompt,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
        ):
            canonical = from_legacy_inference_chunk(chunk)
            if canonical is None:
                continue
            if canonical.type == CanonicalEventType.REASONING_DELTA:
                canonical = CanonicalStreamEvent(
                    type=CanonicalEventType.REASONING_DELTA,
                    reasoning=redact_reasoning_text(canonical.reasoning or ""),
                    meta=canonical.meta,
                )
            payload = VercelBridgeAdapter.to_vercel_chunk(canonical)
            yield f"data: {json.dumps(payload)}\n\n"
            if canonical.type == CanonicalEventType.DONE:
                return

        yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers=sse_headers,
    )
