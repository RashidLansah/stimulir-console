from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, Iterable, List, Optional
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.models.agent_trace import (
    AgentChat,
    AgentMessage,
    AgentToolCall,
    MessageRole,
    ToolCallStatus,
)
from app.services.context_studio_artifacts import serialize_artifact_block

logger = logging.getLogger(__name__)


def build_internal_chat_session_key(*, user_id: str, session_key: str) -> str:
    raw_user = str(user_id or "").strip()
    raw_session = str(session_key or "").strip()
    if not raw_user or not raw_session:
        return raw_session
    return f"{raw_user}:{raw_session}"


def externalize_chat_session_key(*, user_id: str, internal_key: str) -> str:
    raw_user = str(user_id or "").strip()
    raw_key = str(internal_key or "").strip()
    prefix = f"{raw_user}:"
    if raw_user and raw_key.startswith(prefix):
        return raw_key[len(prefix):]
    return raw_key


def _parse_sse_payload(line: str) -> Optional[Dict[str, Any]]:
    raw = str(line or "")
    if not raw:
        return None
    for segment in raw.splitlines():
        if not segment.startswith("data:"):
            continue
        payload = segment[len("data:") :].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            parsed = json.loads(payload)
        except Exception:
            continue
        return parsed if isinstance(parsed, dict) else None
    return None


def _coerce_json_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _coerce_json_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _clean_optional_uuid(value: Any) -> Optional[UUID]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


def _truncate_text(value: str, limit: int) -> str:
    text = " ".join(str(value or "").split()).strip()
    if len(text) <= limit:
        return text
    return f"{text[: max(1, limit - 3)].rstrip()}..."


@dataclass
class _ToolCallState:
    tool_call_id: str
    name: str
    args: Dict[str, Any] = field(default_factory=dict)
    status: str = "running"
    result: Any = None
    error: Optional[str] = None
    duration_ms: Optional[int] = None
    invocation_id: Optional[str] = None
    cards: List[Dict[str, Any]] = field(default_factory=list)
    row: Optional[AgentToolCall] = None

    def as_message_tool_call(self) -> Dict[str, Any]:
        output = self.result
        if self.cards:
            base = output if isinstance(output, dict) else {"success": self.status == "completed"}
            output = dict(base)
            output["_extAppCards"] = list(self.cards)
            if self.invocation_id:
                output["_invocationId"] = self.invocation_id
        return {
            "id": self.tool_call_id,
            "name": self.name,
            "arguments": dict(self.args),
            "status": self.status,
            "output": output,
            "error": self.error,
            "durationMs": self.duration_ms,
        }

    def apply_cards(self, *, invocation_id: Optional[str], cards: Iterable[Dict[str, Any]]) -> None:
        if invocation_id:
            self.invocation_id = str(invocation_id)
        self.cards = [card for card in cards if isinstance(card, dict)]
        if self.cards:
            current = self.result if isinstance(self.result, dict) else {"success": self.status == "completed"}
            current = dict(current)
            current["_extAppCards"] = list(self.cards)
            if self.invocation_id:
                current["_invocationId"] = self.invocation_id
            self.result = current


class ContextStudioTranscriptAccumulator:
    def __init__(self) -> None:
        self.parts: List[Dict[str, Any]] = []
        self.runtime_lane: Optional[str] = None
        self.runtime_label: Optional[str] = None
        self.skill_name: Optional[str] = None
        self.skill_id: Optional[str] = None
        self.phase: Optional[str] = None
        self.current_chunk_id: Optional[str] = None
        self.current_chunk_type: Optional[str] = None
        self.tool_calls: List[_ToolCallState] = []
        self._tool_calls_by_id: Dict[str, _ToolCallState] = {}
        self.artifacts: List[Dict[str, Any]] = []
        self.final_error: Optional[str] = None
        self.final_error_code: Optional[str] = None

    def apply_payload(self, payload: Dict[str, Any]) -> None:
        event_type = str(payload.get("type") or "").strip()
        if not event_type:
            return

        if event_type == "runtime_selected":
            self.runtime_lane = str(payload.get("runtime_lane") or payload.get("data", {}).get("runtime_lane") or "").strip() or None
            self.runtime_label = str(payload.get("runtime_label") or payload.get("data", {}).get("runtime_label") or "").strip() or None
            return

        if event_type in {"skill_matched", "skill_activated"}:
            self.skill_id = str(payload.get("skill_id") or payload.get("skillId") or self.skill_id or "").strip() or self.skill_id
            resolved_name = str(payload.get("skill_name") or payload.get("skillName") or "").strip()
            if resolved_name:
                self.skill_name = resolved_name
            elif self.skill_id and not self.skill_name:
                self.skill_name = self.skill_id
            return

        if event_type == "phase":
            self.phase = str(payload.get("phase") or payload.get("data", {}).get("phase") or "").strip() or self.phase
            return

        if event_type == "chunk_start":
            self.current_chunk_id = str(payload.get("chunk_id") or "").strip() or None
            self.current_chunk_type = str(payload.get("chunk_type") or "").strip().lower() or "prose"
            return

        if event_type == "chunk_end":
            self._finalize_streaming_part(
                chunk_id=str(payload.get("chunk_id") or self.current_chunk_id or "").strip() or None,
                chunk_type=self.current_chunk_type,
            )
            self.current_chunk_id = None
            self.current_chunk_type = None
            return

        if event_type == "content":
            content = str(payload.get("content") or "")
            if not content:
                return
            if str(self.current_chunk_type or "").lower() == "html_widget":
                self._append_widget_part(content, chunk_id=self.current_chunk_id)
            else:
                self._append_text_part(content)
            return

        if event_type == "reasoning_delta":
            reasoning = str(payload.get("reasoning") or payload.get("data", {}).get("reasoning") or "")
            if reasoning:
                self._append_reasoning_part(reasoning)
            return

        if event_type == "reasoning_done":
            self._finalize_last_part("reasoning")
            return

        if event_type == "tool_call_start":
            tool_call = self._ensure_tool_call(
                tool_call_id=str(payload.get("tool_call_id") or payload.get("toolCallId") or payload.get("tool_name") or f"tool-{len(self.tool_calls)+1}").strip(),
                name=str(payload.get("tool_name") or payload.get("toolName") or "tool").strip() or "tool",
            )
            raw_args = payload.get("arguments") or payload.get("args") or {}
            tool_call.args = raw_args if isinstance(raw_args, dict) else {}
            tool_call.status = "running"
            self._upsert_tool_call_part(tool_call)
            return

        if event_type == "tool_call_result":
            tool_call = self._ensure_tool_call(
                tool_call_id=str(payload.get("tool_call_id") or payload.get("toolCallId") or payload.get("tool_name") or f"tool-{len(self.tool_calls)+1}").strip(),
                name=str(payload.get("tool_name") or payload.get("toolName") or "tool").strip() or "tool",
            )
            tool_call.result = payload.get("result")
            tool_call.status = "completed" if payload.get("success", True) else "error"
            duration = payload.get("duration_ms") or payload.get("durationMs")
            tool_call.duration_ms = int(duration) if isinstance(duration, (int, float)) else tool_call.duration_ms
            if isinstance(tool_call.result, dict):
                invocation_id = str(tool_call.result.get("_invocationId") or "").strip() or None
                cards = _coerce_json_list(tool_call.result.get("_extAppCards"))
                if cards:
                    tool_call.apply_cards(invocation_id=invocation_id, cards=cards)
                elif tool_call.cards or tool_call.invocation_id:
                    tool_call.apply_cards(invocation_id=invocation_id or tool_call.invocation_id, cards=tool_call.cards)
            elif tool_call.cards or tool_call.invocation_id:
                tool_call.apply_cards(invocation_id=tool_call.invocation_id, cards=tool_call.cards)
            self._upsert_tool_call_part(tool_call)
            return

        if event_type == "tool_call_error":
            tool_call = self._ensure_tool_call(
                tool_call_id=str(payload.get("tool_call_id") or payload.get("toolCallId") or payload.get("tool_name") or f"tool-{len(self.tool_calls)+1}").strip(),
                name=str(payload.get("tool_name") or payload.get("toolName") or "tool").strip() or "tool",
            )
            tool_call.status = "error"
            tool_call.error = str(payload.get("error") or "Tool call failed")
            self._upsert_tool_call_part(tool_call)
            return

        if event_type == "ext_app_cards":
            cards = _coerce_json_list(payload.get("cards"))
            capability = str(payload.get("capability") or "").strip()
            invocation_id = str(payload.get("invocationId") or payload.get("invocation_id") or "").strip() or None
            tool_call = None
            if capability:
                tool_call = next((state for state in reversed(self.tool_calls) if state.name == capability), None)
            if tool_call is None and self.tool_calls:
                tool_call = self.tool_calls[-1]
            if tool_call is not None:
                tool_call.apply_cards(invocation_id=invocation_id, cards=cards)
                self._upsert_tool_call_part(tool_call)
            return

        if event_type == "file_change":
            path = str(payload.get("path") or payload.get("data", {}).get("path") or "").strip()
            if path:
                self.parts.append(
                    {
                        "type": "file_ref",
                        "path": path,
                        "action": str(payload.get("action") or payload.get("data", {}).get("action") or "modify"),
                        "diff": payload.get("diff") or payload.get("data", {}).get("diff"),
                    }
                )
            return

        if event_type == "status_update":
            label = str(payload.get("label") or payload.get("data", {}).get("label") or "").strip()
            if label:
                self.parts.append(
                    {
                        "type": "status",
                        "label": label,
                        "detail": str(payload.get("detail") or payload.get("data", {}).get("detail") or "").strip() or None,
                    }
                )
            return

        if event_type == "widget_block":
            html = str(payload.get("content") or payload.get("html") or payload.get("data", {}).get("content") or "")
            if html:
                self.parts.append({"type": "widget", "html": html, "streaming": False})
            return

        if event_type == "artifact_complete":
            artifact = _coerce_json_dict(payload.get("artifact") or payload.get("data", {}).get("artifact"))
            if artifact:
                self.artifacts.append(artifact)
            return

        if event_type == "error":
            self.final_error = str(payload.get("error") or payload.get("data", {}).get("error") or "Stream failed")
            self.final_error_code = str(payload.get("error_code") or payload.get("data", {}).get("error_code") or "").strip() or None
            return

        if event_type == "done":
            self.finalize_streaming_parts()

    def finalize_streaming_parts(self) -> None:
        for index, part in enumerate(self.parts):
            if part.get("streaming"):
                self.parts[index] = {**part, "streaming": False}

    def to_message_payload(self) -> Dict[str, Any]:
        normalized_parts = [
            cleaned
            for cleaned in (self._sanitize_part(part) for part in self.parts)
            if cleaned
        ]
        reasoning = "\n".join(
            str(part.get("text") or "")
            for part in normalized_parts
            if part.get("type") == "reasoning" and str(part.get("text") or "").strip()
        ).strip() or None

        return {
            "contentParts": normalized_parts,
            "runtimeLane": self.runtime_lane,
            "runtimeLabel": self.runtime_label,
            "skillName": self.skill_name,
            "skillId": self.skill_id,
            "phase": self.phase,
            "reasoning": reasoning,
            "artifacts": list(self.artifacts),
            "toolCalls": [tool.as_message_tool_call() for tool in self.tool_calls],
            "error": self.final_error,
            "errorCode": self.final_error_code,
        }

    def build_visible_content(self) -> str:
        text_parts = [
            str(part.get("text") or "")
            for part in self.parts
            if part.get("type") == "text" and str(part.get("text") or "")
        ]
        content = "".join(text_parts).strip()
        artifact_blocks = []
        for artifact in self.artifacts:
            try:
                artifact_blocks.append(serialize_artifact_block(artifact))
            except Exception:
                logger.debug("Failed to serialize artifact block for persisted transcript", exc_info=True)
        if not artifact_blocks:
            return content
        joined_artifacts = "\n\n".join(artifact_blocks)
        if not content:
            return joined_artifacts
        return f"{content}\n\n{joined_artifacts}"

    def _append_text_part(self, text: str) -> None:
        if not text:
            return
        if self.parts and self.parts[-1].get("type") == "text" and self.parts[-1].get("streaming", False):
            self.parts[-1]["text"] = f"{self.parts[-1].get('text', '')}{text}"
            return
        self.parts.append({"type": "text", "text": text, "streaming": True})

    def _append_reasoning_part(self, text: str) -> None:
        if not text:
            return
        if self.parts and self.parts[-1].get("type") == "reasoning" and self.parts[-1].get("streaming", False):
            self.parts[-1]["text"] = f"{self.parts[-1].get('text', '')}{text}"
            return
        self.parts.append({"type": "reasoning", "text": text, "streaming": True})

    def _append_widget_part(self, html: str, *, chunk_id: Optional[str]) -> None:
        if not html:
            return
        if (
            self.parts
            and self.parts[-1].get("type") == "widget"
            and self.parts[-1].get("streaming", False)
            and self.parts[-1].get("widgetId") == chunk_id
        ):
            self.parts[-1]["html"] = f"{self.parts[-1].get('html', '')}{html}"
            return
        self.parts.append({"type": "widget", "html": html, "streaming": True, "widgetId": chunk_id})

    def _ensure_tool_call(self, *, tool_call_id: str, name: str) -> _ToolCallState:
        existing = self._tool_calls_by_id.get(tool_call_id)
        if existing is not None:
            if name and existing.name == "tool":
                existing.name = name
            return existing
        created = _ToolCallState(tool_call_id=tool_call_id, name=name or "tool")
        self._tool_calls_by_id[tool_call_id] = created
        self.tool_calls.append(created)
        return created

    def _upsert_tool_call_part(self, tool_call: _ToolCallState) -> None:
        for index, part in enumerate(self.parts):
            if part.get("type") == "tool_call" and part.get("toolCallId") == tool_call.tool_call_id:
                self.parts[index] = {
                    "type": "tool_call",
                    "toolCallId": tool_call.tool_call_id,
                    "name": tool_call.name,
                    "args": dict(tool_call.args),
                    "status": tool_call.status,
                    "result": tool_call.result,
                    "error": tool_call.error,
                    "durationMs": tool_call.duration_ms,
                }
                return
        self.parts.append(
            {
                "type": "tool_call",
                "toolCallId": tool_call.tool_call_id,
                "name": tool_call.name,
                "args": dict(tool_call.args),
                "status": tool_call.status,
                "result": tool_call.result,
                "error": tool_call.error,
                "durationMs": tool_call.duration_ms,
            }
        )

    def _finalize_streaming_part(self, *, chunk_id: Optional[str], chunk_type: Optional[str]) -> None:
        target_type = "widget" if str(chunk_type or "").lower() == "html_widget" else "text"
        for index in range(len(self.parts) - 1, -1, -1):
            part = self.parts[index]
            if part.get("type") != target_type:
                continue
            if target_type == "widget" and chunk_id and part.get("widgetId") != chunk_id:
                continue
            if part.get("streaming"):
                self.parts[index] = {**part, "streaming": False}
            return

    def _finalize_last_part(self, part_type: str) -> None:
        for index in range(len(self.parts) - 1, -1, -1):
            part = self.parts[index]
            if part.get("type") != part_type:
                continue
            if part.get("streaming"):
                self.parts[index] = {**part, "streaming": False}
            return

    @staticmethod
    def _sanitize_part(part: Dict[str, Any]) -> Dict[str, Any]:
        clean = dict(part)
        if clean.get("type") == "reasoning" and not str(clean.get("text") or "").strip():
            return {}
        return {key: value for key, value in clean.items() if value is not None}


class ContextStudioRunRecorder:
    def __init__(
        self,
        *,
        db: AsyncSession,
        domain: str,
        current_user: Dict[str, Any],
        context: Optional[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        system_prompt: Optional[str],
    ) -> None:
        self.db = db
        self.domain = str(domain or "").strip().lower() or "finance"
        self.current_user = current_user
        self.context = dict(context or {})
        self.messages = [dict(message or {}) for message in messages]
        self.system_prompt = str(system_prompt or "")
        self.accumulator = ContextStudioTranscriptAccumulator()
        self.chat: Optional[AgentChat] = None
        self.user_message: Optional[AgentMessage] = None
        self.assistant_message: Optional[AgentMessage] = None
        self.session_key = self._resolve_external_session_key()
        self.internal_session_key = build_internal_chat_session_key(
            user_id=str(current_user.get("id") or ""),
            session_key=self.session_key,
        )
        self._dirty_events = 0
        self._last_flush_at = time.monotonic()

    async def start(self) -> None:
        await self._load_or_create_chat()
        await self._append_turn_messages()
        await self.flush()

    async def record_sse_line(self, line: str) -> None:
        payload = _parse_sse_payload(line)
        if not payload:
            return
        self.accumulator.apply_payload(payload)
        self._dirty_events += 1
        if self._should_flush(str(payload.get("type") or "").strip()):
            await self.flush()

    async def finalize(self) -> None:
        self.accumulator.finalize_streaming_parts()
        await self.flush(final=True)

    async def record_exception(self, exc: Exception) -> None:
        self.accumulator.final_error = str(exc)
        self.accumulator.final_error_code = "stream_recorder_error"
        await self.flush(final=True)

    async def _load_or_create_chat(self) -> None:
        chat_stmt = select(AgentChat).where(AgentChat.communication_session_key == self.internal_session_key)
        self.chat = (await self.db.execute(chat_stmt)).scalar_one_or_none()
        if self.chat is not None:
            self.chat.started_at = datetime.utcnow()
            self.chat.status = "running"
            self.chat.error_message = None
            self.chat.completed_at = None
            self.chat.duration_ms = None
            return

        business_profile_id = _clean_optional_uuid(
            self.context.get("business_profile_id")
            or self.context.get("businessProfileId")
            or self.context.get("business_profile")
        )
        title = self._derive_title()
        chat_mode = str(self.context.get("chat_mode") or self.context.get("chatMode") or "").strip().lower()
        self.chat = AgentChat(
            business_profile_id=business_profile_id,
            model_name="code-runtime" if chat_mode == "workspace" else None,
            model_provider="context_studio",
            title=title,
            context_type=self._derive_context_type(),
            status="running",
            communication_session_key=self.internal_session_key,
            communication_provider="context_studio",
            started_at=datetime.utcnow(),
        )
        self.db.add(self.chat)
        await self.db.flush()

    async def _append_turn_messages(self) -> None:
        if self.chat is None:
            raise RuntimeError("Recorder chat must be initialized before appending messages")

        max_sequence_result = await self.db.execute(
            select(func.max(AgentMessage.sequence_number)).where(AgentMessage.chat_id == self.chat.id)
        )
        max_sequence = max_sequence_result.scalar_one_or_none()
        next_sequence = int(max_sequence or -1) + 1

        latest_user_content = self._latest_user_message_content()
        if latest_user_content:
            self.user_message = AgentMessage(
                chat_id=self.chat.id,
                role=MessageRole.USER,
                content=latest_user_content,
                sequence_number=next_sequence,
            )
            self.db.add(self.user_message)
            next_sequence += 1

        self.assistant_message = AgentMessage(
            chat_id=self.chat.id,
            role=MessageRole.ASSISTANT,
            content="",
            json_response={},
            sequence_number=next_sequence,
        )
        self.db.add(self.assistant_message)
        await self.db.flush()

    async def flush(self, *, final: bool = False) -> None:
        if self.chat is None or self.assistant_message is None:
            return

        payload = self.accumulator.to_message_payload()
        self.assistant_message.content = self.accumulator.build_visible_content()
        self.assistant_message.json_response = payload

        for tool_state in self.accumulator.tool_calls:
            await self._upsert_tool_call_row(tool_state)

        if final:
            completed_at = datetime.utcnow()
            self.chat.completed_at = completed_at
            self.chat.duration_ms = (
                int((completed_at - self.chat.started_at).total_seconds() * 1000)
                if self.chat.started_at
                else None
            )
            if self.accumulator.final_error:
                self.chat.status = "failed"
                self.chat.error_message = self.accumulator.final_error
            else:
                self.chat.status = "completed"
                self.chat.error_message = None
        else:
            self.chat.status = "running"
            self.chat.error_message = None

        await self.db.commit()
        self._dirty_events = 0
        self._last_flush_at = time.monotonic()

    async def _upsert_tool_call_row(self, tool_state: _ToolCallState) -> None:
        if self.assistant_message is None:
            return
        row = tool_state.row
        if row is None:
            row = AgentToolCall(
                message_id=self.assistant_message.id,
                tool_call_id=tool_state.tool_call_id,
                name=tool_state.name,
                arguments=tool_state.args,
                status=ToolCallStatus.PENDING,
            )
            self.db.add(row)
            tool_state.row = row
            await self.db.flush()
        row.name = tool_state.name
        row.arguments = dict(tool_state.args)
        row.output_data = tool_state.result if tool_state.result is not None else row.output_data
        row.error_message = tool_state.error
        row.duration_ms = tool_state.duration_ms
        if tool_state.status == "running":
            if row.started_at is None:
                row.started_at = datetime.utcnow()
            row.status = ToolCallStatus.EXECUTING
        elif tool_state.status == "completed":
            if row.started_at is None:
                row.started_at = datetime.utcnow()
            if row.completed_at is None:
                row.completed_at = datetime.utcnow()
            row.status = ToolCallStatus.COMPLETED
        elif tool_state.status == "error":
            if row.started_at is None:
                row.started_at = datetime.utcnow()
            if row.completed_at is None:
                row.completed_at = datetime.utcnow()
            row.status = ToolCallStatus.FAILED

    def _resolve_external_session_key(self) -> str:
        explicit = str(
            self.context.get("chat_session_id")
            or self.context.get("chatSessionId")
            or self.context.get("sessionId")
            or ""
        ).strip()
        if explicit:
            return explicit
        task_id = str(self.context.get("task_id") or "workspace").strip() or "workspace"
        month_key = str(self.context.get("month_key") or self.context.get("monthKey") or "na").strip() or "na"
        thread_type = str(self.context.get("thread_type") or self.context.get("threadType") or "thread").strip() or "thread"
        return f"{self.domain}:{task_id}:{month_key}:{thread_type}"

    def _latest_user_message_content(self) -> str:
        for message in reversed(self.messages):
            if str(message.get("role") or "").strip().lower() != "user":
                continue
            content = str(message.get("content") or "").strip()
            if content:
                return content
        return ""

    def _derive_title(self) -> str:
        latest_user = self._latest_user_message_content()
        if latest_user:
            return _truncate_text(latest_user, 72)
        return "Context Studio"

    def _derive_context_type(self) -> str:
        chat_mode = str(self.context.get("chat_mode") or self.context.get("chatMode") or "").strip().lower()
        if chat_mode == "workspace":
            return "engineering_workspace_chat"
        return f"{self.domain}_chat_stream"

    def _should_flush(self, event_type: str) -> bool:
        if event_type in {
            "runtime_selected",
            "skill_matched",
            "skill_activated",
            "tool_call_result",
            "tool_call_error",
            "ext_app_cards",
            "artifact_complete",
            "error",
            "done",
        }:
            return True
        if self._dirty_events >= 12:
            return True
        return (time.monotonic() - self._last_flush_at) >= 1.0


async def persist_context_studio_stream(
    *,
    source: AsyncGenerator[str, None],
    domain: str,
    current_user: Dict[str, Any],
    context: Optional[Dict[str, Any]],
    messages: List[Dict[str, Any]],
    system_prompt: Optional[str],
) -> AsyncGenerator[str, None]:
    recorder: Optional[ContextStudioRunRecorder] = None
    try:
        async with get_async_session() as trace_db:
            try:
                recorder = ContextStudioRunRecorder(
                    db=trace_db,
                    domain=domain,
                    current_user=current_user,
                    context=context,
                    messages=messages,
                    system_prompt=system_prompt,
                )
                await recorder.start()
            except Exception:
                logger.warning("Failed to initialize Context Studio run recorder", exc_info=True)
                recorder = None

            try:
                async for line in source:
                    if recorder is not None:
                        try:
                            await recorder.record_sse_line(line)
                        except Exception:
                            logger.warning("Failed to persist streamed Context Studio event", exc_info=True)
                            recorder = None
                    yield line
            except Exception as exc:
                if recorder is not None:
                    try:
                        await recorder.record_exception(exc)
                    except Exception:
                        logger.warning("Failed to persist Context Studio stream exception", exc_info=True)
                raise
            finally:
                if recorder is not None:
                    try:
                        await recorder.finalize()
                    except Exception:
                        logger.warning("Failed to finalize persisted Context Studio run", exc_info=True)
    except Exception:
        logger.warning("Context Studio persistence wrapper failed open; continuing without recorder", exc_info=True)
        async for line in source:
            yield line
