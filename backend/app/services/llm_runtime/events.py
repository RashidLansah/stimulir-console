"""Canonical runtime stream events shared across LLM adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Dict, Optional


class CanonicalEventType(str, Enum):
    TEXT_DELTA = "text_delta"
    REASONING_DELTA = "reasoning_delta"
    TOOL_START = "tool_start"
    TOOL_RESULT = "tool_result"
    TOOL_ERROR = "tool_error"
    ARTIFACT = "artifact"
    WIDGET = "widget"
    PHASE = "phase"
    AGENT_INPUT_REQUEST = "agent_input_request"
    AGENT_INPUT_RESOLVED = "agent_input_resolved"
    ERROR = "error"
    DONE = "done"


@dataclass(frozen=True)
class CanonicalStreamEvent:
    type: CanonicalEventType
    text: Optional[str] = None
    reasoning: Optional[str] = None
    tool_name: Optional[str] = None
    tool_call_id: Optional[str] = None
    artifact: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    phase: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


_SECRET_PATTERNS = [
    # Authorization headers / bearer tokens.
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"),
    # Common API key forms.
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(token\s*[:=]\s*)[A-Za-z0-9_\-]{8,}"),
    # OpenAI-like secret prefixes.
    re.compile(r"\bsk-[A-Za-z0-9]{10,}\b"),
]

_MAX_REASONING_CHARS = 8000


def _is_widget_artifact(artifact: Optional[Dict[str, Any]]) -> bool:
    artifact_type = str((artifact or {}).get("type") or "").strip().lower()
    return artifact_type in {
        "application/vnd.stimulir.widget+html",
        "application/vnd.stimulir.widget+svg",
        "text/html",
        "image/svg+xml",
    }


def redact_reasoning_text(text: str) -> str:
    """Redact common secret-like substrings before exposing reasoning in UI."""

    value = text or ""
    if value == "":
        return ""

    sanitized = value
    for pattern in _SECRET_PATTERNS:
        sanitized = pattern.sub(lambda m: f"{m.group(1) if m.lastindex else ''}[REDACTED]", sanitized)

    if len(sanitized) > _MAX_REASONING_CHARS:
        sanitized = sanitized[:_MAX_REASONING_CHARS] + "\n[truncated]"

    return sanitized


def from_legacy_inference_chunk(chunk: Dict[str, Any]) -> Optional[CanonicalStreamEvent]:
    """Convert legacy inference chunk shape into canonical event."""

    chunk_type = str((chunk or {}).get("type") or "").strip().lower()
    if not chunk_type:
        return None

    if chunk_type == "content":
        content = str(chunk.get("content") or "")
        if not content:
            return None
        if str(chunk.get("content_kind") or "").strip().lower() == "reasoning":
            return CanonicalStreamEvent(
                type=CanonicalEventType.REASONING_DELTA,
                reasoning=redact_reasoning_text(content),
            )
        return CanonicalStreamEvent(type=CanonicalEventType.TEXT_DELTA, text=content)

    if chunk_type == "error":
        return CanonicalStreamEvent(
            type=CanonicalEventType.ERROR,
            error=str(chunk.get("error") or "Streaming error"),
        )

    if chunk_type == "done":
        return CanonicalStreamEvent(type=CanonicalEventType.DONE)

    return None


def to_legacy_stream_chunk(event: CanonicalStreamEvent) -> Dict[str, Any]:
    """Convert canonical event back into legacy stream chunk shape."""

    if event.type == CanonicalEventType.TEXT_DELTA:
        return {"type": "content", "content": event.text or ""}

    if event.type == CanonicalEventType.REASONING_DELTA:
        return {
            "type": "content",
            "content": event.reasoning or "",
            "content_kind": "reasoning",
        }

    if event.type == CanonicalEventType.ERROR:
        return {"type": "error", "error": event.error or "Streaming error"}

    if event.type == CanonicalEventType.DONE:
        return {"type": "done"}

    if event.type == CanonicalEventType.PHASE:
        return {
            "type": "phase",
            "phase": event.phase or "unknown",
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.AGENT_INPUT_REQUEST:
        return {
            "type": "agent_input_request",
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.AGENT_INPUT_RESOLVED:
        return {
            "type": "agent_input_resolved",
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.TOOL_START:
        return {
            "type": "tool_call_start",
            "tool_name": event.tool_name,
            "tool_call_id": event.tool_call_id,
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.TOOL_RESULT:
        return {
            "type": "tool_call_result",
            "tool_name": event.tool_name,
            "tool_call_id": event.tool_call_id,
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.TOOL_ERROR:
        return {
            "type": "tool_call_error",
            "tool_name": event.tool_name,
            "tool_call_id": event.tool_call_id,
            "error": event.error,
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.ARTIFACT:
        if _is_widget_artifact(event.artifact):
            return {
                "type": "widget_block",
                "artifact": event.artifact,
                **(event.meta or {}),
            }
        return {
            "type": "artifact_complete",
            "artifact": event.artifact,
            **(event.meta or {}),
        }

    if event.type == CanonicalEventType.WIDGET:
        return {
            "type": "widget_block",
            "artifact": event.artifact,
            **(event.meta or {}),
        }

    return {"type": "unknown"}
