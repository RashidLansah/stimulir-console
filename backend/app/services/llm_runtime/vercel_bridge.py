"""Bridge canonical runtime events to Vercel UI stream-like chunks.

This module keeps backend transport choices isolated from endpoint-specific SSE shapes.
"""

from __future__ import annotations

from typing import Any, Dict

from .events import CanonicalEventType, CanonicalStreamEvent


class VercelBridgeAdapter:
    """Translate canonical runtime events into Vercel-friendly and SSE-friendly chunks."""

    @staticmethod
    def to_vercel_chunk(event: CanonicalStreamEvent) -> Dict[str, Any]:
        if event.type == CanonicalEventType.TEXT_DELTA:
            return {"type": "text-delta", "delta": event.text or ""}

        if event.type == CanonicalEventType.REASONING_DELTA:
            return {"type": "reasoning-delta", "delta": event.reasoning or ""}

        if event.type == CanonicalEventType.TOOL_START:
            return {
                "type": "tool-call",
                "toolCallId": event.tool_call_id,
                "toolName": event.tool_name,
                "args": event.meta.get("arguments"),
            }

        if event.type == CanonicalEventType.TOOL_RESULT:
            return {
                "type": "tool-result",
                "toolCallId": event.tool_call_id,
                "toolName": event.tool_name,
                "result": event.meta.get("result"),
            }

        if event.type == CanonicalEventType.TOOL_ERROR:
            return {
                "type": "tool-error",
                "toolCallId": event.tool_call_id,
                "toolName": event.tool_name,
                "error": event.error,
            }

        if event.type == CanonicalEventType.PHASE:
            return {
                "type": "data-part",
                "name": "phase",
                "data": {"phase": event.phase, **(event.meta or {})},
            }

        if event.type == CanonicalEventType.ARTIFACT:
            return {
                "type": "data-part",
                "name": "artifact",
                "data": event.artifact or {},
            }

        if event.type == CanonicalEventType.ERROR:
            return {"type": "error", "errorText": event.error or "Runtime error"}

        if event.type == CanonicalEventType.DONE:
            return {"type": "finish"}

        return {"type": "data-part", "name": "unknown", "data": event.meta}

    @staticmethod
    def to_existing_sse(event: CanonicalStreamEvent) -> Dict[str, Any]:
        """Map canonical events to Stimulir's current SSE event contract (additive)."""

        if event.type == CanonicalEventType.TEXT_DELTA:
            return {"type": "content", "content": event.text or ""}

        if event.type == CanonicalEventType.REASONING_DELTA:
            return {"type": "reasoning_delta", "reasoning": event.reasoning or ""}

        if event.type == CanonicalEventType.PHASE:
            return {"type": "phase", "phase": event.phase or "unknown", **(event.meta or {})}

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
            return {"type": "artifact_complete", "artifact": event.artifact, **(event.meta or {})}

        if event.type == CanonicalEventType.ERROR:
            return {"type": "error", "error": event.error or "Runtime error", **(event.meta or {})}

        if event.type == CanonicalEventType.DONE:
            return {"type": "done", **(event.meta or {})}

        return {"type": "unknown", **(event.meta or {})}
