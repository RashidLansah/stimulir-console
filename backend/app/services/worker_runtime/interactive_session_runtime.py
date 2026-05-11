from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from .types import ActionState, InteractiveSessionAdapter, SessionState

logger = logging.getLogger(__name__)


@dataclass
class SessionRuntimeStatus:
    sessions_created: int = 0
    actions_started: int = 0
    actions_completed: int = 0
    actions_failed: int = 0
    last_error: Optional[str] = None


class InteractiveSessionRuntime:
    """Shared lifecycle runtime for session/action style workers."""

    def __init__(self, adapter: InteractiveSessionAdapter) -> None:
        self._adapter = adapter
        self._sessions: Dict[str, SessionState] = {}
        self._actions: Dict[str, ActionState] = {}
        self._action_tasks: Dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        self.status = SessionRuntimeStatus()

    @property
    def sessions(self) -> Dict[str, SessionState]:
        return self._sessions

    @property
    def actions(self) -> Dict[str, ActionState]:
        return self._actions

    @property
    def action_tasks(self) -> Dict[str, asyncio.Task]:
        return self._action_tasks

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    async def list_sessions(
        self,
        user_id: str,
        chat_session_id: Optional[str],
        status: Optional[str],
        limit: int,
    ) -> List[Dict[str, Any]]:
        async with self._lock:
            sessions = [session for session in self._sessions.values() if session.user_id == user_id]
            if chat_session_id:
                sessions = [session for session in sessions if session.chat_session_id == chat_session_id]
            if status:
                sessions = [session for session in sessions if session.status == status]
            sessions.sort(key=lambda item: item.last_activity_at, reverse=True)
            return [session.to_summary_dict() for session in sessions[:limit]]

    async def create_session(
        self,
        user_id: str,
        chat_session_id: str,
        cwd: str,
        execution_target: str = "cloud",
        permission_profile: str = "default",
        permission_mode: str = "bypass",
        client_platform: str = "desktop",
    ) -> Dict[str, Any]:
        session = await self._adapter.create_session(
            user_id=user_id,
            chat_session_id=chat_session_id,
            cwd=cwd,
            execution_target=execution_target,
            permission_profile=permission_profile,
            permission_mode=permission_mode,
            client_platform=client_platform,
        )
        async with self._lock:
            self._sessions[session.id] = session
            self.status.sessions_created += 1

        await self._emit(session.id, "session_created", {})
        await self._emit(session.id, "session_ready", {})
        return {"session": session.to_detail_dict(None, [])}

    async def get_session(self, user_id: str, session_id: str) -> Dict[str, Any]:
        session = await self._get_session_for_user(user_id, session_id)
        current_action = self._actions.get(session.current_action_id) if session.current_action_id else None
        history = [self._actions[action_id] for action_id in session.action_history_ids if action_id in self._actions]
        return session.to_detail_dict(current_action, history)

    async def keepalive(self, user_id: str, session_id: str) -> Dict[str, Any]:
        session = await self._get_session_for_user(user_id, session_id)
        await self._adapter.keepalive(session)
        return {"expiresAt": session.expires_at.isoformat() if session.expires_at else None}

    async def terminate(self, user_id: str, session_id: str) -> None:
        session = await self._get_session_for_user(user_id, session_id)
        session.status = "terminated"
        session.last_activity_at = datetime.utcnow()

        for action_id, task in list(self._action_tasks.items()):
            action = self._actions.get(action_id)
            if not action or action.session_id != session.id:
                continue
            if not task.done():
                task.cancel()

        await self._adapter.terminate(session)
        await self._emit(session.id, "session_terminated", {})

    async def execute_action(
        self,
        user_id: str,
        session_id: str,
        action: ActionState,
    ) -> Dict[str, Any]:
        session = await self._get_session_for_user(user_id, session_id)
        if session.status == "terminated":
            raise ValueError("Session is terminated")

        async with self._lock:
            self._actions[action.id] = action
            session.current_action_id = action.id
            session.action_history_ids.append(action.id)
            session.status = "executing"
            session.last_activity_at = datetime.utcnow()
            self.status.actions_started += 1

        task = asyncio.create_task(self._run_action(session, action))
        self._action_tasks[action.id] = task
        return {"actionId": action.id, "status": "queued"}

    async def get_action(self, user_id: str, action_id: str) -> Dict[str, Any]:
        action = await self._get_action_for_user(user_id, action_id)
        return action.to_dict()

    async def cancel_action(self, user_id: str, action_id: str) -> None:
        action = await self._get_action_for_user(user_id, action_id)
        task = self._action_tasks.get(action.id)
        if task and not task.done():
            task.cancel()

    async def get_action_output(self, user_id: str, action_id: str, offset: int) -> Dict[str, Any]:
        action = await self._get_action_for_user(user_id, action_id)
        full = action.output or ""
        safe_offset = max(0, min(offset, len(full)))
        return {
            "output": full[safe_offset:],
            "isComplete": action.status in {"completed", "failed", "cancelled"},
        }

    async def subscribe(self, user_id: str, session_id: str) -> asyncio.Queue:
        session = await self._get_session_for_user(user_id, session_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        session.subscribers.append(queue)
        return queue

    async def unsubscribe(self, user_id: str, session_id: str, queue: asyncio.Queue) -> None:
        session = await self._get_session_for_user(user_id, session_id)
        session.subscribers = [sub for sub in session.subscribers if sub is not queue]

    async def stream_turn(
        self,
        session: SessionState,
        action: ActionState,
        prompt: str,
        timeout_seconds: Optional[int] = None,
    ) -> None:
        emitted_item_deltas: Dict[str, bool] = {}
        saw_turn_end = False

        def _event_value(event: Dict[str, Any], data: Dict[str, Any], key: str, default: Any = None) -> Any:
            if key in data:
                return data.get(key, default)
            return event.get(key, default)

        timeout_s = int(timeout_seconds if timeout_seconds is not None else 60)
        async for event in self._adapter.stream_events(session.sandbox_session_id, prompt, timeout_s):
            event_type = str(event.get("type") or "").strip()
            data = event.get("data") if isinstance(event.get("data"), dict) else {}

            if event_type == "item.delta":
                delta = str(_event_value(event, data, "delta", "") or "")
                if delta:
                    item_id = str(_event_value(event, data, "item_id", "") or "")
                    if item_id:
                        emitted_item_deltas[item_id] = True
                    action.output += delta
                    await self._emit(
                        session.id,
                        "action_output",
                        {"output": delta, "action": {"id": action.id}},
                    )
                continue

            if event_type == "item.completed":
                item = _event_value(event, data, "item", {}) or {}
                if not isinstance(item, dict):
                    item = {}
                item_id = str(item.get("item_id") or "")
                if emitted_item_deltas.get(item_id):
                    continue
                completed_text = self._extract_text_from_item(item)
                if completed_text:
                    action.output += completed_text
                    await self._emit(
                        session.id,
                        "action_output",
                        {"output": completed_text, "action": {"id": action.id}},
                    )
                continue

            if event_type == "error":
                message = str(
                    _event_value(event, data, "message")
                    or _event_value(event, data, "error")
                    or "Agent OS runtime execution error"
                )
                if message:
                    action.error_output += f"{message}\n"
                raise RuntimeError(message)

            if event_type in {"turn.ended", "turn.completed"}:
                saw_turn_end = True
                break

        if not saw_turn_end and not action.output.strip() and not action.error_output.strip():
            raise RuntimeError("Agent OS runtime did not emit a completed turn")

    async def _run_action(self, session: SessionState, action: ActionState) -> None:
        action.status = "executing"
        action.started_at = datetime.utcnow()
        await self._emit(session.id, "action_start", {"action": action.to_dict()})
        try:
            await self._adapter.execute_action(session, action)
            if action.status not in {"failed", "cancelled"}:
                action.status = "completed"
                self.status.actions_completed += 1
        except asyncio.CancelledError:
            action.status = "cancelled"
            action.error = "Action cancelled"
        except Exception as exc:
            action.status = "failed"
            action.error = str(exc)
            self.status.actions_failed += 1
            self.status.last_error = str(exc)
            logger.exception(
                "interactive_runtime_action_failed session=%s action=%s", session.id, action.id
            )
            await self._emit(session.id, "action_error", {"error": str(exc), "action": action.to_dict()})
        finally:
            action.completed_at = datetime.utcnow()
            if action.started_at:
                action.duration_ms = int((action.completed_at - action.started_at).total_seconds() * 1000)
            session.current_action_id = None
            session.last_activity_at = datetime.utcnow()
            session.status = "ready" if action.status in {"completed", "cancelled"} else "error"
            if action.status == "failed":
                session.error_message = action.error
            await self._emit(session.id, "action_complete", {"action": action.to_dict()})
            self._action_tasks.pop(action.id, None)

    async def _emit(self, session_id: str, event_type: str, data: Dict[str, Any]) -> None:
        session = self._sessions.get(session_id)
        if not session:
            return
        event = {
            "type": event_type,
            "sessionId": session_id,
            "data": data,
            "timestamp": datetime.utcnow().isoformat(),
        }
        for subscriber in list(session.subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                subscriber.put_nowait(event)

    async def _get_session_for_user(self, user_id: str, session_id: str) -> SessionState:
        async with self._lock:
            session = self._sessions.get(session_id)
            if not session:
                raise KeyError("Session not found")
            if session.user_id != user_id:
                raise PermissionError("Session does not belong to current user")
            return session

    async def _get_action_for_user(self, user_id: str, action_id: str) -> ActionState:
        async with self._lock:
            action = self._actions.get(action_id)
            if not action:
                raise KeyError("Action not found")
            session = self._sessions.get(action.session_id)
            if not session or session.user_id != user_id:
                raise PermissionError("Action does not belong to current user")
            return action

    def _extract_text_from_item(self, item: Dict[str, Any]) -> str:
        content = item.get("content")
        if not isinstance(content, list):
            return ""
        parts: List[str] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            part_type = str(part.get("type") or "")
            if part_type == "text":
                text = part.get("text")
                if isinstance(text, str) and text:
                    parts.append(text)
            elif part_type == "tool_result":
                output = part.get("output")
                if isinstance(output, str) and output:
                    parts.append(output)
        return "".join(parts)
