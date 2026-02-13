from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shlex
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Dict, List, Optional
from urllib.parse import quote
from uuid import uuid4

import httpx

from app.core.config import settings
from app.services.worker_runtime import (
    ActionState as DevActionState,
    InteractiveSessionRuntime,
    SessionState as DevSessionState,
    UpstreamHealth,
)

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


class _SandboxSessionAdapter:
    name = "engineeringops-sandbox-adapter"

    def __init__(self, service: "SandboxAgentService") -> None:
        self._service = service

    async def health(self, force: bool = False) -> UpstreamHealth:
        return await self._service._check_upstream_health(force=force)

    async def create_session(
        self,
        user_id: str,
        chat_session_id: str,
        cwd: str,
        execution_target: str,
        permission_profile: str,
        permission_mode: str,
        client_platform: str,
    ) -> DevSessionState:
        return await self._service._create_remote_session_state(
            user_id=user_id,
            chat_session_id=chat_session_id,
            working_directory=cwd,
            execution_target=execution_target,
            permission_profile=permission_profile,
            permission_mode=permission_mode,
            client_platform=client_platform,
        )

    async def execute_action(self, session: DevSessionState, action: DevActionState) -> None:
        await self._service._ensure_upstream_available()
        await self._service._execute_action_impl(session, action)

    async def stream_events(
        self,
        sandbox_session_id: str,
        prompt: str,
        timeout_s: int,
    ) -> AsyncIterator[Dict[str, Any]]:
        async for event in self._service._iter_stream_events(
            sandbox_session_id,
            prompt,
            timeout_seconds=timeout_s,
        ):
            yield event

    async def keepalive(self, session: DevSessionState) -> None:
        session.expires_at = _now() + timedelta(minutes=30)
        session.last_activity_at = _now()

    async def terminate(self, session: DevSessionState) -> None:
        with contextlib.suppress(Exception):
            await self._service._request_json(
                method="POST",
                path=f"/v1/sessions/{quote(session.sandbox_session_id)}/terminate",
                payload={},
                expected_statuses={200, 202, 204, 404},
                allow_empty=True,
            )


class SandboxAgentService:
    """Developer worker service backed by sandbox-agent remote sessions."""

    def __init__(self) -> None:
        self._session_adapter = _SandboxSessionAdapter(self)
        self._session_runtime = InteractiveSessionRuntime(self._session_adapter)
        self._sessions = self._session_runtime.sessions
        self._actions = self._session_runtime.actions
        self._action_tasks = self._session_runtime.action_tasks
        self._lock = self._session_runtime.lock
        self._health_cache: Optional[UpstreamHealth] = None
        self._health_checked_at: Optional[datetime] = None

    async def ensure_remote_session(self, sandbox_session_id: str) -> None:
        """
        Ensure a sandbox-agent session exists.

        This is used by EngineeringOps chat endpoints that want a stable session id
        without going through the developer-worker action model.
        """
        await self._ensure_upstream_available()
        sid = (sandbox_session_id or "").strip()
        if not sid:
            raise ValueError("sandbox_session_id is required")

        payload = {
            "agent": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT", "opencode"),
            "agentMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT_MODE", "build"),
            "permissionMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_PERMISSION_MODE", "bypass"),
            "model": getattr(
                settings,
                "SANDBOX_AGENT_DEFAULT_MODEL",
                "nebius-token-factory/moonshotai/Kimi-K2.5",
            ),
        }

        # Accept 409/400 variants as "already exists" depending on upstream.
        await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sid)}",
            payload=payload,
            expected_statuses={200, 201, 202, 204, 409, 400},
            allow_empty=True,
        )

    async def iter_prompt_events(
        self,
        *,
        sandbox_session_id: str,
        prompt: str,
        timeout_seconds: int = 90,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream raw sandbox-agent events for a prompt."""
        await self._ensure_upstream_available()
        async for event in self._iter_stream_events(
            sandbox_session_id,
            prompt,
            timeout_seconds=timeout_seconds,
        ):
            yield event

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
        if "mode not supported" in text:
            return "UPSTREAM_MODE_NOT_SUPPORTED", False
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
            "executionTargetsSupported": ["cloud", "local_project"],
            "permissionProfilesSupported": ["default", "full"],
            "platformLocalExecutionAllowed": True,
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
                    "nebius-token-factory/moonshotai/Kimi-K2.5",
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
        return await self._session_runtime.list_sessions(user_id, chat_session_id, status, limit)

    async def create_session(
        self,
        user_id: str,
        chat_session_id: str,
        working_directory: Optional[str],
        execution_target: str = "cloud",
        permission_profile: str = "default",
        # Default to permissive/bypass for cloud sessions. Local sessions
        # explicitly map the permission profile to a stricter permission mode.
        permission_mode: str = "bypass",
        client_platform: str = "desktop",
    ) -> Dict[str, Any]:
        return await self._session_runtime.create_session(
            user_id=user_id,
            chat_session_id=chat_session_id,
            cwd=working_directory or "/workspace",
            execution_target=execution_target,
            permission_profile=permission_profile,
            permission_mode=permission_mode,
            client_platform=client_platform,
        )

    async def _create_remote_session_state(
        self,
        user_id: str,
        chat_session_id: str,
        working_directory: str,
        execution_target: str,
        permission_profile: str,
        permission_mode: str,
        client_platform: str,
    ) -> DevSessionState:
        await self._ensure_upstream_available()
        session_id = f"dev-{uuid4().hex[:12]}"
        sandbox_session_id = session_id
        workspace = self._normalize_workspace_path(working_directory or "/workspace")

        payload = {
            "agent": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT", "opencode"),
            "agentMode": getattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT_MODE", "build"),
            "permissionMode": permission_mode,
            "model": getattr(
                settings,
                "SANDBOX_AGENT_DEFAULT_MODEL",
                "nebius-token-factory/moonshotai/Kimi-K2.5",
            ),
        }
        try:
            await self._request_json(
                method="POST",
                path=f"/v1/sessions/{quote(sandbox_session_id)}",
                payload=payload,
                expected_statuses={200, 201},
                allow_empty=True,
            )
        except ValueError as exc:
            # Some opencode builds reject explicit bypass permission mode.
            # Retry once using server default permissions.
            if "mode not supported" not in str(exc).lower():
                raise
            logger.warning(
                "Sandbox Agent rejected permission mode '%s' for agent '%s'; retrying without permissionMode.",
                payload.get("permissionMode"),
                payload.get("agent"),
            )
            payload.pop("permissionMode", None)
            await self._request_json(
                method="POST",
                path=f"/v1/sessions/{quote(sandbox_session_id)}",
                payload=payload,
                expected_statuses={200, 201},
                allow_empty=True,
            )

        return DevSessionState(
            id=session_id,
            user_id=user_id,
            chat_session_id=chat_session_id,
            sandbox_session_id=sandbox_session_id,
            working_directory=workspace,
            execution_target=execution_target,
            permission_profile=permission_profile,
            client_platform=client_platform,
            status="ready",
            environment={
                "workingDirectory": workspace,
                "runtimes": {},
                "provider": "sandbox-agent",
                "executionTarget": execution_target,
                "permissionProfile": permission_profile,
                "clientPlatform": client_platform,
                "agent": payload["agent"],
                "model": payload["model"],
                "permissionMode": payload.get("permissionMode", "bypass"),
            },
        )

    async def get_session(self, user_id: str, session_id: str) -> Dict[str, Any]:
        return await self._session_runtime.get_session(user_id, session_id)

    async def keepalive(self, user_id: str, session_id: str) -> Dict[str, Any]:
        return await self._session_runtime.keepalive(user_id, session_id)

    async def terminate(self, user_id: str, session_id: str) -> None:
        await self._session_runtime.terminate(user_id, session_id)

    async def get_environment(self, user_id: str, session_id: str) -> Dict[str, Any]:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError("Session not found")
        if session.user_id != user_id:
            raise PermissionError("Session does not belong to current user")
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
        if action_type not in SUPPORTED_ACTIONS and action_type not in FILE_ACTIONS:
            raise ValueError(f"Unsupported action type: {action_type}")

        action = DevActionState(
            id=f"act-{uuid4().hex[:12]}",
            session_id=session_id,
            type=action_type,
            params=params or {},
            status="pending",
        )
        return await self._session_runtime.execute_action(user_id, session_id, action)

    async def get_action(self, user_id: str, action_id: str) -> Dict[str, Any]:
        return await self._session_runtime.get_action(user_id, action_id)

    async def cancel_action(self, user_id: str, action_id: str) -> None:
        await self._session_runtime.cancel_action(user_id, action_id)

    async def get_action_output(self, user_id: str, action_id: str, offset: int) -> Dict[str, Any]:
        return await self._session_runtime.get_action_output(user_id, action_id, offset)

    async def list_files(self, user_id: str, session_id: str, path: str) -> List[Dict[str, Any]]:
        await self._session_runtime.get_session(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def read_file(self, user_id: str, session_id: str, path: str) -> Dict[str, Any]:
        await self._session_runtime.get_session(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def search_files(
        self,
        user_id: str,
        session_id: str,
        pattern: str,
        path: Optional[str],
        include: Optional[str],
    ) -> List[Dict[str, Any]]:
        await self._session_runtime.get_session(user_id, session_id)
        raise ValueError(UNSUPPORTED_MESSAGE)

    async def subscribe(self, user_id: str, session_id: str) -> asyncio.Queue:
        return await self._session_runtime.subscribe(user_id, session_id)

    async def unsubscribe(self, user_id: str, session_id: str, queue: asyncio.Queue) -> None:
        await self._session_runtime.unsubscribe(user_id, session_id, queue)

    async def _execute_action_impl(self, session: DevSessionState, action: DevActionState) -> None:
        if action.type in FILE_ACTIONS:
            raise ValueError(UNSUPPORTED_MESSAGE)

        if action.type == "task_handoff":
            prompt = self._build_task_handoff_prompt(action.params)
            await self._stream_turn(session, action, prompt, timeout_seconds=min(60, int(self._timeout_seconds)))
            action.result = {
                "mode": "task_handoff",
                "taskId": action.params.get("task_id"),
                "raw": action.output or None,
            }
            return

        command = self._resolve_command(action.type, action.params)
        cwd = self._normalize_workspace_path(action.params.get("cwd") or session.working_directory)
        timeout = int(action.params.get("timeout") or min(45, int(self._timeout_seconds)))
        prompt = self._build_command_prompt(command=command, cwd=cwd, timeout_seconds=timeout)
        stream_timeout = max(20, min(timeout + 15, int(self._timeout_seconds)))
        await self._stream_turn(session, action, prompt, timeout_seconds=stream_timeout)
        self._hydrate_action_result(action)

    async def _stream_turn(
        self,
        session: DevSessionState,
        action: DevActionState,
        prompt: str,
        timeout_seconds: Optional[int] = None,
    ) -> None:
        await self._session_runtime.stream_turn(
            session=session,
            action=action,
            prompt=prompt,
            timeout_seconds=timeout_seconds,
        )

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

    async def _iter_stream_events(
        self,
        sandbox_session_id: str,
        prompt: str,
        timeout_seconds: Optional[int] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        if not self._base_url:
            raise self._unavailable_error(
                message="Missing SANDBOX_AGENT_BASE_URL",
                raw_detail="Missing SANDBOX_AGENT_BASE_URL",
            )

        url = f"{self._base_url}/v1/sessions/{quote(sandbox_session_id)}/messages/stream"
        effective_timeout = float(timeout_seconds if timeout_seconds is not None else self._timeout_seconds)
        timeout = httpx.Timeout(effective_timeout, connect=min(10.0, effective_timeout))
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
        except httpx.ReadTimeout as exc:
            raise self._unavailable_error(
                message="Sandbox Agent stream timed out waiting for events",
                raw_detail=str(exc),
            ) from exc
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
