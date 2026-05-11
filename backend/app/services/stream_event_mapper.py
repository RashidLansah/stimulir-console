"""
Universal Event → Frontend Stream Event Mapper

Converts Agent OS runtime REST API universal events into the typed event
schema that the frontend's useAgentChat hook expects.

Universal events (from Agent OS runtime):
  session.started, turn.started, item.started, item.delta,
  item.completed, turn.ended, permission.requested,
  question.requested, error, session.ended

Frontend events (for useAgentChat):
  message_start, message_delta, message_complete,
  reasoning_start, reasoning_delta, reasoning_done,
  tool_call_start, tool_call_result, tool_call_error,
  file_change, status_update, agent_input_request, error
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Generator, List

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.utcnow().isoformat()


def _extract_content_parts(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract content parts from a universal item."""
    content = item.get("content")
    if isinstance(content, list):
        return content
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return []


def _extract_text(item: Dict[str, Any]) -> str:
    """Extract plain text from a universal item's content parts."""
    parts = _extract_content_parts(item)
    return "".join(
        str(p.get("text") or "") for p in parts if p.get("type") == "text"
    )


def map_universal_to_stream_events(
    event: Dict[str, Any],
    *,
    session_id: str = "",
    message_id: str = "",
) -> Generator[Dict[str, Any], None, None]:
    """Convert a universal event to one or more frontend stream events.

    Yields dicts in the frontend StreamEvent shape:
    {
        "type": "<event_type>",
        "sessionId": "...",
        "messageId": "...",
        "data": { ... },
        "timestamp": "..."
    }
    """
    event_type = str(event.get("type") or "")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    seq = event.get("sequence")
    ts = str(event.get("timestamp") or _now_iso())

    def _emit(etype: str, edata: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "type": etype,
            "sessionId": session_id,
            "messageId": message_id,
            "data": edata,
            "timestamp": ts,
        }
        if seq is not None:
            out["sequence"] = seq
        return out

    # ── Session lifecycle ──

    if event_type == "session.started":
        yield _emit("session_update", {"session": {"status": "active"}})
        return

    if event_type == "session.ended":
        reason = data.get("reason", "completed")
        yield _emit("session_update", {"session": {"status": "ended", "reason": reason}})
        return

    # ── Turn lifecycle ──

    if event_type == "turn.started":
        yield _emit("message_start", {"content": ""})
        return

    if event_type == "turn.ended":
        yield _emit("message_complete", {})
        return

    # ── Item lifecycle (the core interleaving) ──

    if event_type == "item.started":
        item = data.get("item") if isinstance(data.get("item"), dict) else data
        kind = str(item.get("kind") or "")
        role = str(item.get("role") or "")
        item_id = str(item.get("item_id") or item.get("id") or "")

        if kind == "tool" or role == "tool":
            # Tool call starting
            content_parts = _extract_content_parts(item)
            for part in content_parts:
                if part.get("type") == "tool_call":
                    yield _emit("tool_call_start", {
                        "toolCall": {
                            "id": str(part.get("call_id") or part.get("id") or item_id),
                            "name": str(part.get("name") or ""),
                            "arguments": part.get("arguments") or part.get("args") or {},
                            "status": "running",
                        },
                    })
        elif role == "assistant" or kind == "message":
            # Assistant message starting — check for reasoning
            content_parts = _extract_content_parts(item)
            for part in content_parts:
                if part.get("type") == "reasoning":
                    yield _emit("reasoning_start", {})
        return

    if event_type == "item.delta":
        item_id = str(data.get("item_id") or data.get("id") or "")
        delta = str(data.get("delta") or "")

        # Check if this delta has typed content
        content_type = str(data.get("content_type") or data.get("type") or "")

        if content_type == "reasoning" or data.get("reasoning"):
            yield _emit("reasoning_delta", {
                "reasoning": delta or str(data.get("reasoning") or ""),
            })
        elif content_type == "tool_call":
            # Tool call argument streaming (rare — most agents send full args)
            pass
        else:
            # Default: text delta
            if delta:
                yield _emit("message_delta", {"content": delta})
        return

    if event_type == "item.completed":
        item = data.get("item") if isinstance(data.get("item"), dict) else data
        kind = str(item.get("kind") or "")
        role = str(item.get("role") or "")
        item_id = str(item.get("item_id") or item.get("id") or "")
        content_parts = _extract_content_parts(item)

        for part in content_parts:
            part_type = str(part.get("type") or "")

            if part_type == "text":
                # Final text — the frontend already accumulated via deltas
                pass

            elif part_type == "reasoning":
                yield _emit("reasoning_done", {})

            elif part_type == "tool_call":
                yield _emit("tool_call_start", {
                    "toolCall": {
                        "id": str(part.get("call_id") or part.get("id") or item_id),
                        "name": str(part.get("name") or ""),
                        "arguments": part.get("arguments") or part.get("args") or {},
                        "status": "running",
                    },
                })

            elif part_type == "tool_result":
                yield _emit("tool_call_result", {
                    "toolCall": {
                        "id": str(part.get("call_id") or part.get("id") or item_id),
                        "name": str(part.get("name") or ""),
                        "arguments": {},
                        "status": "completed",
                        "output": part.get("output") or part.get("text") or "",
                    },
                })

            elif part_type == "file_ref":
                yield _emit("file_change", {
                    "path": str(part.get("path") or ""),
                    "action": str(part.get("action") or "modify"),
                    "diff": part.get("diff"),
                })

            elif part_type == "status":
                yield _emit("status_update", {
                    "label": str(part.get("label") or ""),
                    "detail": part.get("detail"),
                })

            elif part_type == "image":
                yield _emit("browser_screenshot", {
                    "screenshot": part.get("path") or part.get("data") or "",
                })

        # If this was a tool item, emit the completed tool result
        if kind == "tool" or role == "tool":
            tool_parts = [p for p in content_parts if p.get("type") == "tool_result"]
            if not tool_parts:
                # Synthesize a result from the full item
                text = _extract_text(item)
                if text:
                    yield _emit("tool_call_result", {
                        "toolCall": {
                            "id": item_id,
                            "name": str(item.get("tool_name") or ""),
                            "arguments": {},
                            "status": "completed",
                            "output": text,
                        },
                    })
        return

    # ── HITL events ──

    if event_type == "permission.requested":
        yield _emit("agent_input_request", {
            "type": "permission",
            "requestId": str(data.get("permission_id") or data.get("id") or ""),
            "action": data.get("action") or data.get("tool_name") or "",
            "metadata": data.get("metadata") or {},
        })
        return

    if event_type == "permission.resolved":
        yield _emit("agent_input_resolved", {
            "type": "permission",
            "requestId": str(data.get("permission_id") or data.get("id") or ""),
            "status": str(data.get("status") or "resolved"),
        })
        return

    if event_type == "question.requested":
        yield _emit("agent_input_request", {
            "type": "question",
            "requestId": str(data.get("question_id") or data.get("id") or ""),
            "prompt": data.get("prompt") or data.get("text") or "",
            "options": data.get("options") or [],
        })
        return

    if event_type == "question.resolved":
        yield _emit("agent_input_resolved", {
            "type": "question",
            "requestId": str(data.get("question_id") or data.get("id") or ""),
            "status": str(data.get("status") or "resolved"),
        })
        return

    # ── Errors ──

    if event_type == "error":
        yield _emit("error", {
            "error": str(data.get("message") or data.get("error") or "Unknown error"),
            "error_code": str(data.get("code") or ""),
        })
        return

    if event_type == "agent.unparsed":
        logger.warning("agent.unparsed event: %s", data.get("error"))
        return

    # ── Passthrough for unknown events ──
    yield _emit(event_type, data)
