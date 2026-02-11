from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shlex
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import quote
from uuid import uuid4

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.utcnow()


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


SUPPORTED_ACTIONS: List[str] = [
    "run_command",
    "task_handoff",
    "git_status",
    "git_commit",
    "git_push",
    "npm_install",
    "npm_run",
    "python_run",
]

FILE_ACTIONS = {
    "write_file",
    "read_file",
    "edit_file",
    "delete_file",
    "list_files",
    "search_files",
}

UNSUPPORTED_MESSAGE = "File operations are disabled for Sandbox Agent sessions in this release."


class SandboxAgentUnavailableError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        error_code: str = "UPSTREAM_UNAVAILABLE",
        retryable: bool = True,
        status_code: int = 503,
        availability_state: str = "degraded",
        upstream_detail: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable
        self.status_code = status_code
        self.availability_state = availability_state
        self.upstream_detail = upstream_detail

    def to_payload(self) -> Dict[str, Any]:
        return {
            "message": str(self),
            "errorCode": self.error_code,
            "retryable": self.retryable,
            "availabilityState": self.availability_state,
            "upstreamStatus": self.status_code,
            "upstreamDetail": self.upstream_detail,
        }


@dataclass
class UpstreamHealth:
    healthy: bool
    reason: Optional[str] = None
    agents: List[str] = field(default_factory=list)
    error_code: Optional[str] = None
    retryable: bool = True
    availability_state: str = "ready"
    checked_at: Optional[datetime] = None


@dataclass
class DevActionState:
    id: str
    session_id: str
    type: str
    params: Dict[str, Any]
    status: str = "pending"
    output: str = ""
    error_output: str = ""
    exit_code: Optional[int] = None
    result: Any = None
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "params": self.params,
            "status": self.status,
            "output": self.output or None,
            "errorOutput": self.error_output or None,
            "exitCode": self.exit_code,
            "result": self.result,
            "error": self.error,
            "startedAt": _iso(self.started_at),
            "completedAt": _iso(self.completed_at),
            "durationMs": self.duration_ms,
        }


@dataclass
class DevSessionState:
    id: str
    user_id: str
    chat_session_id: str
    sandbox_session_id: str
    working_directory: str
    status: str = "initializing"
    created_at: datetime = field(default_factory=_now)
    last_activity_at: datetime = field(default_factory=_now)
    expires_at: datetime = field(default_factory=lambda: _now() + timedelta(minutes=30))
    action_history_ids: List[str] = field(default_factory=list)
    current_action_id: Optional[str] = None
    error_message: Optional[str] = None
    subscribers: List[asyncio.Queue] = field(default_factory=list)
    environment: Dict[str, Any] = field(default_factory=dict)

    def to_summary_dict(self) -> Dict[str, Any]:
        git_status = self.environment.get("gitStatus") if isinstance(self.environment, dict) else None
        return {
            "id": self.id,
            "chatSessionId": self.chat_session_id,
            "status": self.status,
            "workingDirectory": self.working_directory,
            "gitBranch": git_status.get("branch") if isinstance(git_status, dict) else None,
            "lastActivityAt": _iso(self.last_activity_at),
        }

    def to_detail_dict(self, current_action: Optional[DevActionState], history: List[DevActionState]) -> Dict[str, Any]:
        return {
            "id": self.id,
            "chatSessionId": self.chat_session_id,
            "status": self.status,
            "environment": self.environment or {"workingDirectory": self.working_directory, "runtimes": {}},
            "currentAction": current_action.to_dict() if current_action else None,
            "actionHistory": [item.to_dict() for item in history],
            "errorMessage": self.error_message,
            "createdAt": _iso(self.created_at),
            "lastActivityAt": _iso(self.last_activity_at),
            "expiresAt": _iso(self.expires_at),
        }


class SandboxAgentService:
    """Developer worker service backed by sandbox-agent remote sessions."""

    def __init__(self) -> None:
        self._sessions: Dict[str, DevSessionState] = {}
        self._actions: Dict[str, DevActionState] = {}
        self._action_tasks: Dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        self._health_cache: Optional[UpstreamHealth] = None
        self._health_checked_at: Optional[datetime] = None

    @property
    def _base_url(self) -> str:
        return (getattr(settings, "SANDBOX_AGENT_BASE_URL", "") or "").strip().rstrip("/")

    @property
    def _timeout_seconds(self) -> float:
        return float(max(5, int(getattr(settings, "SANDBOX_AGENT_TIMEOUT_SECONDS", 90) or 90)))

    def _headers(self) -> Dict[str, str]:
        api_key = (getattr(settings, "SANDBOX_AGENT_API_KEY", "") or "").strip()
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _classify_unavailable_error(self, message: str) -> tuple[str, bool]:
        text = (message or "").lower()
        if "missing sandbox_agent_base_url" in text or "missing config" in text:
            return "MISSING_CONFIG", False
        if "certificate" in text or "tls" in text or "ssl routines" in text or "x509" in text:
            return "UPSTREAM_TLS_CERT", False
        if "install_failed" in text or "install failed" in text:
            return "UPSTREAM_INSTALL_FAILED", True
        if (
            "request failed" in text
            or "connection refused" in text
            or "name or service not known" in text
            or "temporary failure in name resolution" in text
            or "timed out" in text
            or "timeout" in text
            or "connect" in text
        ):
            return "UPSTREAM_UNREACHABLE", True
        return "UPSTREAM_UNAVAILABLE", True

    def _extract_upstream_error_detail(self, raw_text: str) -> str:
        text = (raw_text or "").strip()
        if not text:
            return ""
        with contextlib.suppress(ValueError):
            payload = json.loads(text)
            if isinstance(payload, dict):
                parts: List[str] = []
                if payload.get("title"):
                    parts.append(str(payload.get("title")))
                if payload.get("message"):
                    parts.append(str(payload.get("message")))
                if payload.get("error"):
                    parts.append(str(payload.get("error")))
                if payload.get("detail"):
                    parts.append(str(payload.get("detail")))
                if payload.get("details"):
                    parts.append(str(payload.get("details")))
                if payload.get("type"):
                    parts.append(str(payload.get("type")))
                combined = " | ".join(part for part in parts if part)
                if combined:
                    return combined
            elif isinstance(payload, list):
                return " ".join(str(item) for item in payload[:5])
        return text

    def _unavailable_error(
        self,
        *,
        message: str,
        raw_detail: Optional[str] = None,
        status_code: int = 503,
    ) -> SandboxAgentUnavailableError:
        detail = (raw_detail or "").strip()
        detail = self._extract_upstream_error_detail(detail) if detail else detail
        source = f"{message} {detail}".strip()
        error_code, retryable = self._classify_unavailable_error(source)
        availability_state = "offline" if error_code == "MISSING_CONFIG" else "degraded"
        if detail:
            combined_message = f"{message}: {detail}"
        else:
            combined_message = message
        return SandboxAgentUnavailableError(
            combined_message[:800],
            error_code=error_code,
            retryable=retryable,
            status_code=status_code,
            availability_state=availability_state,
            upstream_detail=(detail[:800] if detail else None),
        )

    async def get_capabilities(self) -> Dict[str, Any]:
        enabled = bool(getattr(settings, "ENGINEERING_OPS_ENABLED", False))
        if enabled:
            upstream = await self._check_upstream_health(force=True)
        else:
            upstream = UpstreamHealth(
                healthy=False,
                reason="EngineeringOps is disabled",
                error_code="ENGINEERING_OPS_DISABLED",
                retryable=False,
                availability_state="offline",
                checked_at=_now(),
            )
        file_toggles_requested = bool(getattr(settings, "ENGINEERING_OPS_FILES_ENABLED", False))
        files_supported = False
        is_enabled = enabled and upstream.healthy
        required_config: List[str] = []
        if enabled and not self._base_url:
            required_config.append("SANDBOX_AGENT_BASE_URL")
        availability_state = upstream.availability_state
        if not enabled:
            availability_state = "offline"
        elif upstream.healthy:
            availability_state = "ready"
        elif required_config:
            availability_state = "offline"
        else:
            availability_state = "degraded"
        error_message = None if upstream.healthy else (upstream.reason or "Sandbox Agent unavailable")
        error_code = None if upstream.healthy else (upstream.error_code or "UPSTREAM_UNAVAILABLE")
        last_checked_at = upstream.checked_at or self._health_checked_at

        return {
            "enabled": is_enabled,
            "streaming": True,
            "files": files_supported and file_toggles_requested and is_enabled,
            "search": files_supported and file_toggles_requested and is_enabled,
            "supportedActions": list(SUPPORTED_ACTIONS),
            "upstreamHealthy": upstream.healthy,
            "reason": error_message,
            "availabilityState": availability_state,
            "errorCode": error_code,
            "errorMessage": error_message,
            "retryable": False if upstream.healthy else upstream.retryable,
            "lastCheckedAt": _iso(last_checked_at),
            "requiredConfig": required_config,
            "defaults": {
                "agent": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT", "opencode"),
                "agentMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT_MODE", "build"),
                "permissionMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_PERMISSION_MODE", "bypass"),
                "model": getattr(
                    settings,
                    "SANDBOX_AGENT_DEFAULT_MODEL",
                    "nebius-token-factory/MiniMaxAI/MiniMax-M2.1",
                ),
            },
            "agents": upstream.agents,
        }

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
        working_directory: Optional[str],
    ) -> Dict[str, Any]:
        await self._ensure_upstream_available()
        session_id = f"dev-{uuid4().hex[:12]}"
        sandbox_session_id = session_id
        workspace = self._normalize_workspace_path(working_directory or "/workspace")

        payload = {
            "agent": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT", "opencode"),
            "agentMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT_MODE", "build"),
            "permissionMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_PERMISSION_MODE", "bypass"),
            "model": getattr(
                settings,
                "SANDBOX_AGENT_DEFAULT_MODEL",
                "nebius-token-factory/MiniMaxAI/MiniMax-M2.1",
            ),
        }
        await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sandbox_session_id)}",
            payload=payload,
            expected_statuses={200, 201},
            allow_empty=True,
        )

        session = DevSessionState(
            id=session_id,
            user_id=user_id,
            chat_session_id=chat_session_id,
            sandbox_session_id=sandbox_session_id,
            working_directory=workspace,
            status="ready",
            environment={
                "workingDirectory": workspace,
                "runtimes": {},
                "provider": "sandbox-agent",
                "agent": payload["agent"],
                "model": payload["model"],
            },
        )
        async with self._lock:
            self._sessions[session.id] = session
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
        session.expires_at = _now() + timedelta(minutes=30)
        session.last_activity_at = _now()
        return {"expiresAt": _iso(session.expires_at)}

    async def terminate(self, user_id: str, session_id: str) -> None:
        session = await self._get_session_for_user(user_id, session_id)
        session.status = "terminated"
        session.last_activity_at = _now()

        for action_id, task in list(self._action_tasks.items()):
            action = self._actions.get(action_id)
            if not action or action.session_id != session.id:
                continue
            if not task.done():
                task.cancel()

        with contextlib.suppress(Exception):
            await self._request_json(
                method="POST",
                path=f"/v1/sessions/{quote(session.sandbox_session_id)}/terminate",
                payload={},
                expected_statuses={200, 202, 204, 404},
                allow_empty=True,
            )

        await self._emit(session.id, "session_terminated", {})

    async def get_environment(self, user_id: str, session_id: str) -> Dict[str, Any]:
        session = await self._get_session_for_user(user_id, session_id)
        return session.environment or {"workingDirectory": session.working_directory, "runtimes": {}}

    async def execute_action(
        self,
        user_id: str,
        session_id: str,
        action_type: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not action_type:
            raise ValueError("Action type is required")
        session = await self._get_session_for_user(user_id, session_id)
        if session.status == "terminated":
            raise ValueError("Session is terminated")
        if action_type not in SUPPORTED_ACTIONS and action_type not in FILE_ACTIONS:
            raise ValueError(f"Unsupported action type: {action_type}")

        action = DevActionState(
            id=f"act-{uuid4().hex[:12]}",
            session_id=session.id,
            type=action_type,
            params=params or {},
            status="pending",
        )
        async with self._lock:
            self._actions[action.id] = action
            session.current_action_id = action.id
            session.action_history_ids.append(action.id)
            session.status = "executing"
            session.last_activity_at = _now()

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

    async def list_files(self, user_id: str, session_id: str, path: str) -> List[Dict[str, Any]]:
        await self._get_session_for_user(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def read_file(self, user_id: str, session_id: str, path: str) -> Dict[str, Any]:
        await self._get_session_for_user(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def search_files(
        self,
        user_id: str,
        session_id: str,
        pattern: str,
        path: Optional[str],
        include: Optional[str],
    ) -> List[Dict[str, Any]]:
        await self._get_session_for_user(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def subscribe(self, user_id: str, session_id: str) -> asyncio.Queue:
        session = await self._get_session_for_user(user_id, session_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        session.subscribers.append(queue)
        return queue

    async def unsubscribe(self, user_id: str, session_id: str, queue: asyncio.Queue) -> None:
        session = await self._get_session_for_user(user_id, session_id)
        session.subscribers = [sub for sub in session.subscribers if sub is not queue]

    async def _run_action(self, session: DevSessionState, action: DevActionState) -> None:
        action.status = "executing"
        action.started_at = _now()
        await self._emit(session.id, "action_start", {"action": action.to_dict()})
        try:
            await self._ensure_upstream_available()
            await self._execute_action_impl(session, action)
            if action.status not in {"failed", "cancelled"}:
                action.status = "completed"
        except asyncio.CancelledError:
            action.status = "cancelled"
            action.error = "Action cancelled"
        except Exception as exc:
            action.status = "failed"
            action.error = str(exc)
            if isinstance(exc, SandboxAgentUnavailableError):
                logger.error(
                    "Developer worker action failed (session=%s action=%s code=%s status=%s retryable=%s): %s",
                    session.id,
                    action.id,
                    exc.error_code,
                    exc.status_code,
                    exc.retryable,
                    str(exc),
                )
            else:
                logger.exception(
                    "Developer worker action failed unexpectedly (session=%s action=%s)",
                    session.id,
                    action.id,
                )
            await self._emit(session.id, "action_error", {"error": str(exc), "action": action.to_dict()})
        finally:
            action.completed_at = _now()
            if action.started_at:
                action.duration_ms = int((action.completed_at - action.started_at).total_seconds() * 1000)
            session.current_action_id = None
            session.last_activity_at = _now()
            session.status = "ready" if action.status in {"completed", "cancelled"} else "error"
            if action.status == "failed":
                session.error_message = action.error
            await self._emit(session.id, "action_complete", {"action": action.to_dict()})
            self._action_tasks.pop(action.id, None)

    async def _execute_action_impl(self, session: DevSessionState, action: DevActionState) -> None:
        if action.type in FILE_ACTIONS:
            raise ValueError(UNSUPPORTED_MESSAGE)

        if action.type == "task_handoff":
            prompt = self._build_task_handoff_prompt(action.params)
            await self._stream_turn(session, action, prompt)
            action.result = {
                "mode": "task_handoff",
                "taskId": action.params.get("task_id"),
                "raw": action.output or None,
            }
            return

        command = self._resolve_command(action.type, action.params)
        cwd = self._normalize_workspace_path(action.params.get("cwd") or session.working_directory)
        timeout = int(action.params.get("timeout") or self._timeout_seconds)
        prompt = self._build_command_prompt(command=command, cwd=cwd, timeout_seconds=timeout)
        await self._stream_turn(session, action, prompt)
        self._hydrate_action_result(action)

    async def _stream_turn(self, session: DevSessionState, action: DevActionState, prompt: str) -> None:
        emitted_item_deltas: Dict[str, bool] = {}
        async for event in self._iter_stream_events(session.sandbox_session_id, prompt):
            event_type = str(event.get("type") or "").strip()
            data = event.get("data") or {}

            if event_type == "item.delta":
                delta = str(data.get("delta") or "")
                if delta:
                    item_id = str(data.get("item_id") or "")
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
                item = data.get("item") or {}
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
                message = str(data.get("message") or data.get("error") or "Sandbox Agent execution error")
                if message:
                    action.error_output += f"{message}\n"
                raise RuntimeError(message)

    def _resolve_command(self, action_type: str, params: Dict[str, Any]) -> str:
        if action_type == "run_command":
            command = str((params or {}).get("command") or "").strip()
            if not command:
                raise ValueError("Command is required")
            return command

        if action_type == "git_status":
            return "git status --short --branch"

        if action_type == "git_commit":
            message = str((params or {}).get("message") or "").strip() or "chore: update files"
            files = (params or {}).get("files") or []
            file_suffix = ""
            if isinstance(files, list) and files:
                file_suffix = " " + " ".join(shlex.quote(str(path)) for path in files)
            return f"git commit{file_suffix} -m {shlex.quote(message)}"

        if action_type == "git_push":
            return "git push"

        if action_type == "npm_install":
            packages = (params or {}).get("packages") or []
            suffix = ""
            if isinstance(packages, list) and packages:
                suffix = " " + " ".join(shlex.quote(str(pkg)) for pkg in packages)
            return f"npm install{suffix}"

        if action_type == "npm_run":
            script = str((params or {}).get("script") or "").strip()
            if not script:
                raise ValueError("Script is required for npm_run")
            return f"npm run {shlex.quote(script)}"

        if action_type == "python_run":
            script = str((params or {}).get("script") or "").strip()
            if not script:
                raise ValueError("Script is required for python_run")
            return f"python3 -c {shlex.quote(script)}"

        raise ValueError(f"Unsupported action type: {action_type}")

    def _build_command_prompt(self, command: str, cwd: str, timeout_seconds: int) -> str:
        safe_timeout = max(5, min(timeout_seconds, 900))
        return (
            "<developer_worker_request>\n"
            "  <mode>run_command</mode>\n"
            "  <instruction>Execute exactly one shell command in the sandbox workspace.</instruction>\n"
            "  <command><![CDATA[" + command + "]]></command>\n"
            "  <cwd>" + cwd + "</cwd>\n"
            "  <timeout_seconds>" + str(safe_timeout) + "</timeout_seconds>\n"
            "  <rules>\n"
            "    <rule>Run only the provided command once and do not chain additional commands.</rule>\n"
            "    <rule>If the command is destructive or unsafe, refuse execution and explain in STATUS.</rule>\n"
            "    <rule>Return plain text only in the exact section order below.</rule>\n"
            "  </rules>\n"
            "  <response_format>\n"
            "COMMAND:\n"
            f"{command}\n"
            "EXIT_CODE:\n"
            "<integer_or_unknown>\n"
            "STDOUT:\n"
            "<captured stdout>\n"
            "STDERR:\n"
            "<captured stderr>\n"
            "STATUS:\n"
            "<single short line>\n"
            "  </response_format>\n"
            "</developer_worker_request>"
        )

    def _build_task_handoff_prompt(self, params: Dict[str, Any]) -> str:
        task_id = str((params or {}).get("task_id") or "").strip() or "unknown-task"
        summary = str((params or {}).get("summary") or "").strip() or "No summary provided"
        status = str((params or {}).get("status") or "leased").strip()
        lane = str((params or {}).get("lane") or "executing").strip()
        business_profile_id = str((params or {}).get("business_profile_id") or "").strip()
        task_type = str((params or {}).get("task_type") or "engineering_task").strip()

        return (
            "<developer_task_handoff>\n"
            "  <task>\n"
            f"    <id>{task_id}</id>\n"
            f"    <type>{task_type}</type>\n"
            f"    <status>{status}</status>\n"
            f"    <lane>{lane}</lane>\n"
            f"    <business_profile_id>{business_profile_id}</business_profile_id>\n"
            f"    <summary><![CDATA[{summary}]]></summary>\n"
            "  </task>\n"
            "  <instructions>\n"
            "    <instruction>You are the EngineeringOps Developer Worker.</instruction>\n"
            "    <instruction>Start executing this task in the sandbox and propose the first concrete steps.</instruction>\n"
            "    <instruction>If details are missing, ask concise clarifying questions tied to the task id.</instruction>\n"
            "    <instruction>Keep the response concise and terminal-friendly.</instruction>\n"
            "  </instructions>\n"
            "  <response_format>\n"
            "HANDOFF_ACK: <one short line>\n"
            "NEXT_STEPS:\n"
            "- <step 1>\n"
            "- <step 2>\n"
            "- <step 3>\n"
            "BLOCKERS:\n"
            "- <or 'none'>\n"
            "  </response_format>\n"
            "</developer_task_handoff>"
        )

    def _hydrate_action_result(self, action: DevActionState) -> None:
        raw = action.output or ""
        if not raw.strip():
            return

        exit_code_match = re.search(r"(?im)^EXIT_CODE\s*:\s*(-?\d+|unknown)\s*$", raw)
        if exit_code_match:
            value = exit_code_match.group(1).strip().lower()
            if value != "unknown":
                with contextlib.suppress(ValueError):
                    action.exit_code = int(value)

        def _extract(label: str, next_labels: List[str]) -> str:
            if next_labels:
                boundary = "|".join(re.escape(item) for item in next_labels)
                pattern = rf"(?is){re.escape(label)}\s*:\s*(.*?)(?=\n(?:{boundary})\s*:|\Z)"
            else:
                pattern = rf"(?is){re.escape(label)}\s*:\s*(.*)\Z"
            match = re.search(pattern, raw)
            return (match.group(1).strip() if match else "")

        stdout = _extract("STDOUT", ["STDERR", "STATUS"])
        stderr = _extract("STDERR", ["STATUS"])
        status_line = _extract("STATUS", [])
        if stderr:
            action.error_output = stderr

        action.result = {
            "command": _extract("COMMAND", ["EXIT_CODE", "STDOUT", "STDERR", "STATUS"]) or action.params.get("command"),
            "status": status_line or None,
            "stdout": stdout or None,
            "stderr": stderr or None,
            "raw": raw,
        }

        if action.exit_code is not None and action.exit_code != 0:
            action.status = "failed"
            action.error = stderr or status_line or f"Command exited with code {action.exit_code}"

    async def _emit(self, session_id: str, event_type: str, data: Dict[str, Any]) -> None:
        session = self._sessions.get(session_id)
        if not session:
            return
        event = {
            "type": event_type,
            "sessionId": session_id,
            "data": data,
            "timestamp": _iso(_now()),
        }
        for subscriber in list(session.subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                subscriber.put_nowait(event)

    async def _get_session_for_user(self, user_id: str, session_id: str) -> DevSessionState:
        async with self._lock:
            session = self._sessions.get(session_id)
            if not session:
                raise KeyError("Session not found")
            if session.user_id != user_id:
                raise PermissionError("Session does not belong to current user")
            return session

    async def _get_action_for_user(self, user_id: str, action_id: str) -> DevActionState:
        async with self._lock:
            action = self._actions.get(action_id)
            if not action:
                raise KeyError("Action not found")
            session = self._sessions.get(action.session_id)
            if not session or session.user_id != user_id:
                raise PermissionError("Action does not belong to current user")
            return action

    def _normalize_workspace_path(self, path: str) -> str:
        raw = (path or "/workspace").strip()
        if not raw:
            return "/workspace"
        if raw == "/workspace":
            return raw
        if raw.startswith("/workspace/"):
            return raw.rstrip("/")
        return f"/workspace/{raw.lstrip('./').lstrip('/')}".rstrip("/")

    async def _ensure_upstream_available(self) -> None:
        if not getattr(settings, "ENGINEERING_OPS_ENABLED", False):
            raise SandboxAgentUnavailableError(
                "EngineeringOps is disabled",
                error_code="ENGINEERING_OPS_DISABLED",
                retryable=False,
                availability_state="offline",
                status_code=404,
            )
        health = await self._check_upstream_health(force=False)
        if not health.healthy:
            raise SandboxAgentUnavailableError(
                health.reason or "Sandbox Agent unavailable",
                error_code=health.error_code or "UPSTREAM_UNAVAILABLE",
                retryable=health.retryable,
                availability_state=health.availability_state,
            )

    async def _check_upstream_health(self, force: bool) -> UpstreamHealth:
        now = _now()
        if (
            not force
            and self._health_cache is not None
            and self._health_checked_at is not None
            and (now - self._health_checked_at).total_seconds() < 10
        ):
            return self._health_cache

        if not self._base_url:
            health = UpstreamHealth(
                healthy=False,
                reason="Missing SANDBOX_AGENT_BASE_URL",
                error_code="MISSING_CONFIG",
                retryable=False,
                availability_state="offline",
                checked_at=now,
            )
            self._health_cache = health
            self._health_checked_at = now
            return health

        try:
            payload = await self._request_json(
                method="GET",
                path="/v1/agents",
                payload=None,
                expected_statuses={200},
                timeout_seconds=min(10.0, self._timeout_seconds),
                allow_empty=False,
            )
            agents = self._extract_agent_ids(payload)
            health = UpstreamHealth(
                healthy=True,
                agents=agents,
                error_code=None,
                retryable=False,
                availability_state="ready",
                checked_at=now,
            )
        except Exception as exc:
            if isinstance(exc, SandboxAgentUnavailableError):
                health = UpstreamHealth(
                    healthy=False,
                    reason=str(exc),
                    error_code=exc.error_code,
                    retryable=exc.retryable,
                    availability_state=exc.availability_state,
                    checked_at=now,
                )
            else:
                error_code, retryable = self._classify_unavailable_error(str(exc))
                health = UpstreamHealth(
                    healthy=False,
                    reason=str(exc),
                    error_code=error_code,
                    retryable=retryable,
                    availability_state="offline" if error_code == "MISSING_CONFIG" else "degraded",
                    checked_at=now,
                )
            logger.warning(
                "Sandbox Agent health check failed (code=%s retryable=%s): %s",
                health.error_code,
                health.retryable,
                health.reason,
            )
        self._health_cache = health
        self._health_checked_at = now
        return health

    def _extract_agent_ids(self, payload: Any) -> List[str]:
        if isinstance(payload, dict):
            agents = payload.get("agents")
            if isinstance(agents, list):
                return [str(agent.get("id")) for agent in agents if isinstance(agent, dict) and agent.get("id")]
        if isinstance(payload, list):
            return [str(agent.get("id")) for agent in payload if isinstance(agent, dict) and agent.get("id")]
        return []

    async def _request_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]],
        expected_statuses: set[int],
        timeout_seconds: Optional[float] = None,
        allow_empty: bool = False,
    ) -> Any:
        if not self._base_url:
            raise self._unavailable_error(
                message="Missing SANDBOX_AGENT_BASE_URL",
                raw_detail="Missing SANDBOX_AGENT_BASE_URL",
            )

        url = f"{self._base_url}{path}"
        timeout = httpx.Timeout(timeout_seconds or self._timeout_seconds)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.request(
                    method=method,
                    url=url,
                    json=payload,
                    headers=self._headers(),
                )
        except httpx.RequestError as exc:
            raise self._unavailable_error(
                message="Sandbox Agent request failed",
                raw_detail=str(exc),
            ) from exc

        if response.status_code not in expected_statuses:
            detail = response.text.strip() or f"HTTP {response.status_code}"
            message = f"Sandbox Agent returned {response.status_code}"
            if response.status_code >= 500:
                raise self._unavailable_error(
                    message=message,
                    raw_detail=detail,
                    status_code=response.status_code,
                )
            detail_text = self._extract_upstream_error_detail(detail)[:400]
            raise ValueError(f"{message}: {detail_text}")

        if not response.text.strip():
            return {} if allow_empty else None
        with contextlib.suppress(ValueError):
            return response.json()
        return {}

    async def _iter_stream_events(self, sandbox_session_id: str, prompt: str) -> AsyncIterator[Dict[str, Any]]:
        if not self._base_url:
            raise self._unavailable_error(
                message="Missing SANDBOX_AGENT_BASE_URL",
                raw_detail="Missing SANDBOX_AGENT_BASE_URL",
            )

        url = f"{self._base_url}/v1/sessions/{quote(sandbox_session_id)}/messages/stream"
        timeout = httpx.Timeout(self._timeout_seconds, connect=min(10.0, self._timeout_seconds))
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    method="POST",
                    url=url,
                    json={"message": prompt},
                    headers=self._headers(),
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        detail = body.strip()[:400] or f"HTTP {response.status_code}"
                        if response.status_code >= 500:
                            raise self._unavailable_error(
                                message=f"Sandbox Agent stream failed ({response.status_code})",
                                raw_detail=detail,
                                status_code=response.status_code,
                            )
                        raise ValueError(f"Sandbox Agent stream failed ({response.status_code}): {detail}")

                    event_name: Optional[str] = None
                    data_lines: List[str] = []
                    async for line in response.aiter_lines():
                        if line is None:
                            continue
                        stripped = line.strip("\r")
                        if not stripped:
                            if data_lines:
                                decoded = self._decode_stream_event("\n".join(data_lines), event_name)
                                if decoded is not None:
                                    yield decoded
                            event_name = None
                            data_lines = []
                            continue
                        if stripped.startswith(":"):
                            continue
                        if stripped.startswith("event:"):
                            event_name = stripped[6:].strip()
                            continue
                        if stripped.startswith("data:"):
                            data_lines.append(stripped[5:].lstrip())
                            continue
                        if stripped.startswith("{"):
                            decoded = self._decode_stream_event(stripped, event_name)
                            if decoded is not None:
                                yield decoded

                    if data_lines:
                        decoded = self._decode_stream_event("\n".join(data_lines), event_name)
                        if decoded is not None:
                            yield decoded
        except httpx.RequestError as exc:
            raise self._unavailable_error(
                message="Sandbox Agent stream request failed",
                raw_detail=str(exc),
            ) from exc

    def _decode_stream_event(self, raw_data: str, event_name: Optional[str]) -> Optional[Dict[str, Any]]:
        payload = (raw_data or "").strip()
        if not payload or payload == "[DONE]":
            return None

        try:
            decoded = json.loads(payload)
            if isinstance(decoded, dict):
                if decoded.get("type"):
                    return decoded
                if decoded.get("event") and isinstance(decoded.get("data"), dict):
                    return {"type": decoded.get("event"), "data": decoded.get("data")}
                if event_name:
                    return {"type": event_name, "data": decoded}
        except json.JSONDecodeError:
            if event_name:
                return {"type": event_name, "data": {"delta": payload}}
            return {"type": "item.delta", "data": {"delta": payload}}

        return None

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


sandbox_agent_service = SandboxAgentService()
