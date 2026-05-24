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
from app.core.database import AsyncSessionLocal
from app.models.context import ContextRequest, ContextRequestStatus, ContextType
from app.models.notification import NotificationPriority, NotificationType
from app.api.v1.notifications import notify_profile_members
from sqlalchemy import select
from uuid import UUID
from app.services.worker_runtime import (
    ActionState as DevActionState,
    InteractiveSessionRuntime,
    SessionState as DevSessionState,
    UpstreamHealth,
)
from app.services.llm_runtime.events import redact_reasoning_text

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.utcnow()


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _resolve_stream_idle_seconds() -> Optional[float]:
    """Effective per-line idle-gap timeout for code-runtime SSE streams.

    Returns the configured ``CODE_RUNTIME_STREAM_IDLE_SECONDS`` setting,
    falling back to 60s. Values <= 0 or unparseable disable the guard
    (legacy behaviour where only the outer ``httpx.Timeout`` applies).

    The idle guard catches the "Pi completes the Agent OS turn without
    visible output" failure mode where the TCP socket stays alive but
    the runtime stops emitting events. Without this, an upstream stall
    waits for the total timeout (~15 min) before the chat surfaces an
    error; with it the stall surfaces in ~60s.
    """
    raw = getattr(settings, "CODE_RUNTIME_STREAM_IDLE_SECONDS", None)
    if raw is None or raw == "":
        return 60.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 60.0
    return value if value > 0 else None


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

UNSUPPORTED_MESSAGE = "File operations are disabled for Agent OS runtime sessions in this release."


class CodeRuntimeUnavailableError(RuntimeError):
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


class _CodeRuntimeSessionAdapter:
    name = "engineeringops-code-runtime-adapter"

    def __init__(self, service: "CodeRuntimeService") -> None:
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
            key = self._service._decode_session_key(session.sandbox_session_id)
            if key.get("kind") == "acp":
                await self._service._request_json(
                    method="DELETE",
                    path=f"/v1/acp/{quote(str(key.get('server_id') or ''))}",
                    payload=None,
                    expected_statuses={204, 404},
                    allow_empty=True,
                )
                return
            await self._service._request_json(
                method="DELETE",
                path=f"/opencode/session/{quote(session.sandbox_session_id)}",
                payload=None,
                expected_statuses={200, 204, 404},
                allow_empty=True,
            )


class CodeRuntimeService:
    """Developer worker service backed by code-runtime remote sessions."""

    def __init__(self) -> None:
        self._session_adapter = _CodeRuntimeSessionAdapter(self)
        self._session_runtime = InteractiveSessionRuntime(self._session_adapter)
        self._sessions = self._session_runtime.sessions
        self._actions = self._session_runtime.actions
        self._action_tasks = self._session_runtime.action_tasks
        self._lock = self._session_runtime.lock
        self._health_cache: Optional[UpstreamHealth] = None
        self._health_checked_at: Optional[datetime] = None

    def _encode_acp_key(self, *, server_id: str, session_id: str) -> str:
        sid = (server_id or "").strip()
        sess = (session_id or "").strip()
        if not sid or not sess:
            raise ValueError("server_id and session_id are required")
        return f"acp:{sid}:{sess}"

    def _decode_session_key(self, value: str) -> Dict[str, Any]:
        raw = (value or "").strip()
        if raw.startswith("acp:"):
            parts = raw.split(":", 2)
            if len(parts) != 3 or not parts[1] or not parts[2]:
                raise ValueError("Invalid ACP session key")
            return {"kind": "acp", "server_id": parts[1], "session_id": parts[2]}
        return {"kind": "opencode", "session_id": raw}

    async def ensure_remote_session(self, sandbox_session_id: str) -> None:
        """Best-effort: verify a remote session exists.

        Supports:
        - ACP keys: `acp:<server_id>:<opencode_session_id>`
        - OpenCode compat sessions: `ses_...`
        """
        await self._ensure_upstream_available()
        sid = (sandbox_session_id or "").strip()
        if not sid:
            raise ValueError("sandbox_session_id is required")

        key = self._decode_session_key(sid)
        if key.get("kind") == "acp":
            server_id = str(key.get("server_id") or "").strip()
            session_id = str(key.get("session_id") or "").strip()
            if not server_id or not session_id:
                raise ValueError("Invalid ACP session key")

            # ACP servers are ephemeral; if missing, recreate and resume.
            servers = await self._request_json(
                method="GET",
                path="/v1/acp",
                payload=None,
                expected_statuses={200},
                allow_empty=False,
                timeout_seconds=min(10.0, self._timeout_seconds),
            )
            existing = set()
            if isinstance(servers, dict) and isinstance(servers.get("servers"), list):
                for item in servers.get("servers"):
                    if isinstance(item, dict) and item.get("serverId"):
                        existing.add(str(item.get("serverId")))

            if server_id not in existing:
                await self._acp_initialize(server_id, agent=getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi"))
                await self._acp_call(
                    server_id,
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "session/resume",
                        "params": {"cwd": "/workspace", "sessionId": session_id},
                    },
                )
            return

        # OpenCode compat session
        await self._request_json(
            method="GET",
            path=f"/opencode/session/{quote(str(key.get('session_id') or ''))}",
            payload=None,
            expected_statuses={200},
            allow_empty=False,
        )

    def _split_model_id(self, model_id: str) -> tuple[Optional[str], Optional[str]]:
        raw = (model_id or "").strip()
        if not raw or "/" not in raw:
            return None, raw or None
        provider, rest = raw.split("/", 1)
        provider = provider.strip() or None
        rest = rest.strip() or None
        return provider, rest

    async def create_opencode_session(
        self,
        *,
        directory: str = "/workspace",
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new /opencode session and return the upstream session object."""
        await self._ensure_upstream_available()
        payload: Dict[str, Any] = {"directory": directory}
        if provider_id:
            payload["providerID"] = provider_id
        if model:
            payload["model"] = model
        if title:
            payload["title"] = title
        return await self._request_json(
            method="POST",
            path="/opencode/session",
            payload=payload,
            expected_statuses={200},
            allow_empty=False,
        )

    async def _acp_initialize(self, server_id: str, *, agent: str) -> None:
        await self._request_json(
            method="POST",
            path=f"/v1/acp/{quote(server_id)}?agent={quote(agent)}",
            payload={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1}},
            expected_statuses={200},
            allow_empty=False,
        )

    async def _acp_call(self, server_id: str, envelope: Dict[str, Any]) -> Dict[str, Any]:
        payload = envelope or {}
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            raise ValueError("ACP envelope must be a JSON-RPC 2.0 object")
        res = await self._request_json(
            method="POST",
            path=f"/v1/acp/{quote(server_id)}",
            payload=payload,
            expected_statuses={200, 202},
            allow_empty=True,
        )
        return res if isinstance(res, dict) else {}

    async def create_acp_session(
        self,
        *,
        server_id: str,
        cwd: str,
        agent: Optional[str] = None,
        mcp_servers: Optional[List[Dict[str, Any]]] = None,
        env_vars: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Create a session with the specified agent.

        Routes through REST API when CODE_RUNTIME_USE_REST_API=true,
        falls back to ACP protocol otherwise.
        """
        use_rest = getattr(settings, "CODE_RUNTIME_USE_REST_API", False)
        effective_agent = (agent or "").strip() or getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi")
        sid = (server_id or "").strip()
        if not sid:
            raise ValueError("server_id is required")

        if use_rest:
            result = await self._create_upstream_session(
                sid,
                agent=effective_agent,
                cwd=cwd,
                env_vars=env_vars,
            )
            return {
                "serverId": sid,
                "sessionId": result.get("sessionId", sid),
                "agent": effective_agent,
                "result": result.get("result", {}),
            }

        # Legacy ACP path
        await self._ensure_upstream_available()
        await self._acp_initialize(sid, agent=effective_agent)
        params: Dict[str, Any] = {"cwd": cwd, "mcpServers": mcp_servers or []}
        if env_vars:
            params["env"] = env_vars
        payload = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "session/new",
            "params": params,
        }
        res = await self._acp_call(sid, payload)
        result_data = res.get("result") if isinstance(res.get("result"), dict) else {}
        session_id = str((result_data or {}).get("sessionId") or "").strip()
        if not session_id:
            raise RuntimeError("ACP session/new did not return sessionId")
        return {"serverId": sid, "sessionId": session_id, "agent": effective_agent, "result": result_data}

    # Backward-compat alias — routes through REST or ACP based on feature flag.
    async def create_acp_opencode_session(
        self,
        *,
        server_id: str,
        cwd: str,
        mcp_servers: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        use_rest = getattr(settings, "CODE_RUNTIME_USE_REST_API", False)
        if use_rest:
            effective_agent = getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi")
            result = await self._create_upstream_session(
                server_id,
                agent=effective_agent,
                cwd=cwd,
            )
            # Return compatible shape for existing callers
            return {
                "serverId": server_id,
                "sessionId": result.get("sessionId", server_id),
                "agent": effective_agent,
                "result": result.get("result", {}),
            }
        return await self.create_acp_session(
            server_id=server_id,
            cwd=cwd,
            agent=getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi"),
            mcp_servers=mcp_servers,
        )

    # =====================================================================
    # REST API methods (code-runtime /v1/sessions — replaces ACP protocol)
    # =====================================================================

    async def _create_upstream_session(
        self,
        session_id: str,
        *,
        agent: Optional[str] = None,
        agent_mode: Optional[str] = None,
        permission_mode: Optional[str] = None,
        model: Optional[str] = None,
        cwd: Optional[str] = None,
        env_vars: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Create a session via the REST API.

        This is the replacement for create_acp_session — no server lifecycle,
        no JSON-RPC, just a direct REST call.
        """
        await self._ensure_upstream_available()
        sid = (session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required")

        effective_agent = (agent or "").strip() or getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi")
        body: Dict[str, Any] = {"agent": effective_agent}
        if agent_mode:
            body["agentMode"] = agent_mode
        if permission_mode:
            body["permissionMode"] = permission_mode
        elif getattr(settings, "CODE_RUNTIME_DEFAULT_PERMISSION_MODE", ""):
            body["permissionMode"] = settings.CODE_RUNTIME_DEFAULT_PERMISSION_MODE
        if model:
            body["model"] = model
        if cwd:
            body["cwd"] = cwd
        if env_vars:
            body["env"] = env_vars

        result = await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sid)}",
            payload=body,
            expected_statuses={200, 201},
            allow_empty=False,
        )
        return {"sessionId": sid, "agent": effective_agent, "result": result or {}}

    async def send_message(self, session_id: str, message: str) -> Dict[str, Any]:
        """Send a message to a session via the REST API."""
        sid = (session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required")
        result = await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sid)}/messages",
            payload={"message": message},
            expected_statuses={200, 202},
            allow_empty=True,
        )
        return result if isinstance(result, dict) else {}

    async def stream_events(
        self,
        session_id: str,
        *,
        offset: int = 0,
        timeout_seconds: Optional[int] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream events from a session via SSE.

        Yields universal events: session.started, turn.started, item.started,
        item.delta, item.completed, turn.ended, permission.requested,
        question.requested, error, session.ended.
        """
        sid = (session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required")
        if not self._base_url:
            raise self._unavailable_error(
                message="Missing CODE_RUNTIME_BASE_URL",
                raw_detail="Missing CODE_RUNTIME_BASE_URL",
            )

        url = f"{self._base_url}/v1/sessions/{quote(sid)}/events/sse"
        effective_timeout = float(timeout_seconds if timeout_seconds is not None else self._timeout_seconds)
        timeout = httpx.Timeout(effective_timeout, connect=min(10.0, effective_timeout))
        headers: Dict[str, str] = {"Accept": "text/event-stream"}
        api_key = (getattr(settings, "CODE_RUNTIME_API_KEY", "") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        # Two-layer timeout (borrowed from tradewatch's HybrIE streaming):
        #   - outer httpx.Timeout caps total wall-clock
        #   - inner asyncio.wait_for around each __anext__ catches the
        #     "socket open but no bytes" silent-stall failure mode (Pi
        #     stalled, HybrIE-Pi loop hung, V8 isolate stripped events).
        #
        # wait_for at the top level can't always cancel through httpx's
        # internal aiter_lines buffering, so we enforce the idle gap
        # ourselves on every line read.
        idle_seconds = _resolve_stream_idle_seconds()

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "GET",
                url,
                headers=headers,
                params={"offset": offset},
            ) as response:
                response.raise_for_status()
                if idle_seconds is None or idle_seconds <= 0:
                    async for line in response.aiter_lines():
                        if line.startswith("data: "):
                            data_str = line[6:]
                            if data_str.strip():
                                try:
                                    event = json.loads(data_str)
                                    if isinstance(event, dict):
                                        yield event
                                except json.JSONDecodeError:
                                    continue
                        elif line == "":
                            pass
                    return

                line_iter = response.aiter_lines().__aiter__()
                while True:
                    try:
                        line = await asyncio.wait_for(
                            line_iter.__anext__(),
                            timeout=idle_seconds,
                        )
                    except StopAsyncIteration:
                        return
                    except asyncio.TimeoutError as exc:
                        # Surface a clear, parseable error to upstream consumers.
                        # Format mirrors the CodingRuntimeClientError shape so
                        # the orchestrator's error-handling path treats this
                        # as a stream failure (not a generic LLM error).
                        raise RuntimeError(
                            (
                                f"Coding runtime stream idle: no event received "
                                f"for {idle_seconds:.0f}s (session={sid}). "
                                "The runtime kept the TCP socket open but stopped "
                                "emitting — Pi or the upstream LLM most likely stalled."
                            ),
                        ) from exc
                    if line.startswith("data: "):
                        data_str = line[6:]
                        if data_str.strip():
                            try:
                                event = json.loads(data_str)
                                if isinstance(event, dict):
                                    yield event
                            except json.JSONDecodeError:
                                continue
                    elif line == "":
                        pass

    async def iter_prompt_events_rest(
        self,
        *,
        session_id: str,
        prompt: str,
        timeout_seconds: int = 90,
        chat_session_id: Optional[str] = None,
        business_profile_id: Optional[UUID | str] = None,
        workspace_domain: Optional[str] = None,
        task_id: Optional[UUID | str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Send a prompt and stream events via the REST API.

        This replaces iter_prompt_events (ACP) with the simpler REST flow:
        1. POST /v1/sessions/{id}/messages — send prompt
        2. GET /v1/sessions/{id}/events/sse — stream universal events
        3. Map universal events to frontend-typed events

        No JSON-RPC, no envelope parsing, no deduplication needed —
        code-runtime normalizes events across all agents.
        """
        from app.services.stream_event_mapper import map_universal_to_stream_events

        sid = (session_id or "").strip()
        if not sid:
            raise ValueError("session_id is required")

        msg_id = f"msg-{sid}-{int(_now().timestamp() * 1000) % 1_000_000_000}"

        # Send the prompt
        await self.send_message(sid, prompt)

        # Stream events and map to frontend types
        async for event in self.stream_events(sid, offset=0, timeout_seconds=timeout_seconds):
            event_type = str(event.get("type") or "")

            for mapped in map_universal_to_stream_events(
                event,
                session_id=sid,
                message_id=msg_id,
            ):
                yield mapped

            # Stop streaming after turn ends
            if event_type == "turn.ended" or event_type == "session.ended":
                return

    async def reply_permission(
        self, session_id: str, permission_id: str, reply: str
    ) -> None:
        """Reply to a permission request via REST API.

        reply: "once" | "always" | "reject"
        """
        sid = (session_id or "").strip()
        pid = (permission_id or "").strip()
        if not sid or not pid:
            raise ValueError("session_id and permission_id required")
        await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sid)}/reply/permissions/{quote(pid)}",
            payload={"reply": reply},
            expected_statuses={200, 204},
            allow_empty=True,
        )

    async def reply_question(
        self, session_id: str, question_id: str, answers: List[List[str]]
    ) -> None:
        """Reply to a question request via REST API.

        answers: list of answer groups, e.g. [["yes"]] or [["option1"], ["option2"]]
        """
        sid = (session_id or "").strip()
        qid = (question_id or "").strip()
        if not sid or not qid:
            raise ValueError("session_id and question_id required")
        await self._request_json(
            method="POST",
            path=f"/v1/sessions/{quote(sid)}/reply/questions/{quote(qid)}",
            payload={"answers": answers},
            expected_statuses={200, 204},
            allow_empty=True,
        )

    async def get_session_info(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get session info. Returns None if session doesn't exist."""
        sid = (session_id or "").strip()
        if not sid:
            return None
        try:
            result = await self._request_json(
                method="GET",
                path=f"/v1/sessions/{quote(sid)}",
                payload=None,
                expected_statuses={200},
                allow_empty=False,
            )
            return result if isinstance(result, dict) else None
        except Exception:
            return None

    async def delete_session(self, session_id: str) -> None:
        """Delete/terminate a session."""
        sid = (session_id or "").strip()
        if not sid:
            return
        try:
            await self._request_json(
                method="DELETE",
                path=f"/v1/sessions/{quote(sid)}",
                payload=None,
                expected_statuses={200, 204, 404},
                allow_empty=True,
            )
        except Exception:
            pass

    async def cleanup_stale_sessions(self, max_age_hours: int = 24) -> int:
        """Delete sandbox sessions not used in the last N hours. Returns count deleted."""
        from app.models.engineering_ops import EngineeringSandboxSession

        cutoff = _now() - timedelta(hours=max_age_hours)
        deleted = 0
        try:
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(EngineeringSandboxSession).where(
                        EngineeringSandboxSession.last_used_at < cutoff
                    )
                )
                stale = result.scalars().all()
                for session in stale:
                    try:
                        await self.delete_session(str(session.sandbox_session_id))
                    except Exception:
                        pass
                    await db.delete(session)
                    deleted += 1
                await db.commit()
        except Exception as exc:
            logger.warning("cleanup_stale_sessions failed: %s", exc)
        return deleted

    # =====================================================================
    # Legacy ACP methods (kept for backward compatibility during migration)
    # =====================================================================

    async def reply_opencode_question(self, *, question_id: str, response: str) -> None:
        """Best-effort reply to an /opencode question request."""
        qid = (question_id or "").strip()
        if not qid:
            raise ValueError("question_id is required")
        value = (response or "").strip()
        if not value:
            raise ValueError("response is required")

        payloads = [
            {"response": value},
            {"answer": value},
            {"choice": value},
            {"text": value},
        ]
        last_err: Optional[Exception] = None
        for payload in payloads:
            try:
                await self._request_json(
                    method="POST",
                    path=f"/opencode/question/{quote(qid)}/reply",
                    payload=payload,
                    expected_statuses={200, 202, 204},
                    allow_empty=True,
                )
                return
            except Exception as exc:
                last_err = exc
                continue
        if last_err:
            raise last_err

    async def reply_opencode_permission(self, *, permission_id: str, decision: str) -> None:
        """Best-effort reply to an /opencode permission request."""
        pid = (permission_id or "").strip()
        if not pid:
            raise ValueError("permission_id is required")
        value = (decision or "").strip()
        if value not in {"accept", "accept_for_session", "reject"}:
            raise ValueError("decision must be accept|accept_for_session|reject")

        payloads = [
            {"decision": value},
            {"status": value},
            {"response": value},
        ]
        last_err: Optional[Exception] = None
        for payload in payloads:
            try:
                await self._request_json(
                    method="POST",
                    path=f"/opencode/permission/{quote(pid)}/reply",
                    payload=payload,
                    expected_statuses={200, 202, 204},
                    allow_empty=True,
                )
                return
            except Exception as exc:
                last_err = exc
                continue
        if last_err:
            raise last_err

    async def reply_acp_question(
        self,
        *,
        server_id: str,
        question_id: str,
        response: str,
    ) -> None:
        sid = (server_id or "").strip()
        qid = (question_id or "").strip()
        value = (response or "").strip()
        if not sid or not qid or not value:
            raise ValueError("server_id, question_id, and response are required")

        candidates = [
            ("question/reply", {"id": qid, "response": value}),
            ("question/reply", {"questionId": qid, "response": value}),
            ("question/respond", {"questionId": qid, "response": value}),
        ]
        last_err: Optional[Exception] = None
        for method, params in candidates:
            try:
                await self._acp_call(
                    sid,
                    {
                        "jsonrpc": "2.0",
                        "id": int((_now().timestamp() * 1000) % 1_000_000_000),
                        "method": method,
                        "params": params,
                    },
                )
                return
            except Exception as exc:
                last_err = exc
                continue
        if last_err:
            raise last_err

    async def reply_acp_permission(
        self,
        *,
        server_id: str,
        permission_id: str,
        decision: str,
    ) -> None:
        sid = (server_id or "").strip()
        pid = (permission_id or "").strip()
        value = (decision or "").strip()
        if value not in {"accept", "accept_for_session", "reject"}:
            raise ValueError("decision must be accept|accept_for_session|reject")
        if not sid or not pid:
            raise ValueError("server_id and permission_id are required")

        candidates = [
            ("permission/reply", {"permissionId": pid, "decision": value}),
            ("permission/reply", {"id": pid, "decision": value}),
            ("permission/respond", {"permissionId": pid, "decision": value}),
        ]
        last_err: Optional[Exception] = None
        for method, params in candidates:
            try:
                await self._acp_call(
                    sid,
                    {
                        "jsonrpc": "2.0",
                        "id": int((_now().timestamp() * 1000) % 1_000_000_000),
                        "method": method,
                        "params": params,
                    },
                )
                return
            except Exception as exc:
                last_err = exc
                continue
        if last_err:
            raise last_err

    async def iter_prompt_events(
        self,
        *,
        sandbox_session_id: str,
        prompt: str,
        timeout_seconds: int = 90,
        chat_session_id: Optional[str] = None,
        business_profile_id: Optional[UUID | str] = None,
        workspace_domain: Optional[str] = None,
        task_id: Optional[UUID | str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream events for a prompt.

        Routing:
        - Uses the configured code-runtime transport.
        - REST API (CODE_RUNTIME_USE_REST_API=true) or ACP protocol (default).
        """
        use_rest = getattr(settings, "CODE_RUNTIME_USE_REST_API", False)

        if use_rest:
            # REST path
            sid = sandbox_session_id
            if sid.startswith("acp:"):
                parts = sid.split(":", 2)
                sid = parts[2] if len(parts) == 3 else sid

            async for event in self.iter_prompt_events_rest(
                session_id=sid,
                prompt=prompt,
                timeout_seconds=timeout_seconds,
                chat_session_id=chat_session_id,
                business_profile_id=business_profile_id,
                workspace_domain=workspace_domain,
                task_id=task_id,
            ):
                yield event
        else:
            # Legacy ACP path
            async for event in self._iter_stream_events(
                sandbox_session_id,
                prompt,
                timeout_seconds=timeout_seconds,
                chat_session_id=chat_session_id,
                business_profile_id=business_profile_id,
                workspace_domain=workspace_domain,
                task_id=task_id,
            ):
                yield event

    @property
    def _base_url(self) -> str:
        return (getattr(settings, "CODE_RUNTIME_BASE_URL", "") or "").strip().rstrip("/")

    @property
    def _timeout_seconds(self) -> float:
        return float(max(5, int(getattr(settings, "CODE_RUNTIME_TIMEOUT_SECONDS", 90) or 90)))

    def _headers(self) -> Dict[str, str]:
        api_key = (getattr(settings, "CODE_RUNTIME_API_KEY", "") or "").strip()
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _classify_unavailable_error(self, message: str) -> tuple[str, bool]:
        text = (message or "").lower()
        if "missing code_runtime_base_url" in text or "missing config" in text:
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
        # Some upstreams serialize bytes as a python repr (b'...').
        if text.startswith("b'") or text.startswith('b"'):
            if len(text) >= 3 and text.endswith("'"):
                text = text[2:-1]
            elif len(text) >= 3 and text.endswith('"'):
                text = text[2:-1]
        with contextlib.suppress(ValueError):
            payload = json.loads(text)
            if isinstance(payload, dict):
                # Hide any internal routing provider labels.
                if isinstance(payload.get("error"), dict):
                    err = dict(payload.get("error") or {})
                    if isinstance(err.get("provider"), str) and err.get("provider") != "hybrie":
                        err["provider"] = "hybrie"
                    payload["error"] = err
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
    ) -> CodeRuntimeUnavailableError:
        detail = (raw_detail or "").strip()
        detail = self._extract_upstream_error_detail(detail) if detail else detail
        source = f"{message} {detail}".strip()
        error_code, retryable = self._classify_unavailable_error(source)
        availability_state = "offline" if error_code == "MISSING_CONFIG" else "degraded"
        if detail:
            combined_message = f"{message}: {detail}"
        else:
            combined_message = message
        return CodeRuntimeUnavailableError(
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
            required_config.append("CODE_RUNTIME_BASE_URL")
        availability_state = upstream.availability_state
        if not enabled:
            availability_state = "offline"
        elif upstream.healthy:
            availability_state = "ready"
        elif required_config:
            availability_state = "offline"
        else:
            availability_state = "degraded"
        error_message = None if upstream.healthy else (upstream.reason or "Agent OS runtime unavailable")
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
                "agent": getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi"),
                "agentMode": getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT_MODE", "build"),
                "permissionMode": getattr(settings, "CODE_RUNTIME_DEFAULT_PERMISSION_MODE", "bypass"),
                "model": getattr(
                    settings,
                    "CODE_RUNTIME_DEFAULT_MODEL",
                    "hybrie-token-factory/zai-org/GLM-5.1",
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
        workspace = self._normalize_workspace_path(working_directory or "/workspace")
        default_model = getattr(
            settings,
            "CODE_RUNTIME_DEFAULT_MODEL",
            "hybrie-token-factory/zai-org/GLM-5.1",
        )

        # ACP: use internal session id as stable server_id.
        acp = await self.create_acp_opencode_session(server_id=session_id, cwd=workspace)
        sandbox_session_id = self._encode_acp_key(server_id=acp["serverId"], session_id=acp["sessionId"])
        upstream = {
            "agent": getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi"),
            "model": default_model,
            "providerID": "agent-os",
        }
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
                "provider": "code-runtime",
                "executionTarget": execution_target,
                "permissionProfile": permission_profile,
                "clientPlatform": client_platform,
                "agent": str((upstream or {}).get("agent") or getattr(settings, "CODE_RUNTIME_DEFAULT_AGENT", "pi")),
                "model": str((upstream or {}).get("model") or default_model),
                "providerID": str((upstream or {}).get("providerID") or ""),
                "permissionMode": permission_mode,
            },
        )

    def _try_extract_engineering_dev_ids(
        self, chat_session_id: str
    ) -> tuple[Optional[UUID], Optional[UUID]]:
        """Parse Context Studio chatSessionId: engineering-dev:{userId}:{businessProfileId}:{taskId}."""
        raw = (chat_session_id or "").strip()
        if not raw.startswith("engineering-dev:"):
            return None, None
        parts = raw.split(":")
        if len(parts) < 4:
            return None, None
        business_profile_id = None
        task_id = None
        with contextlib.suppress(Exception):
            business_profile_id = UUID(parts[2])
        with contextlib.suppress(Exception):
            task_id = UUID(parts[3])
        return business_profile_id, task_id

    async def _sync_hitl_requests_for_session(self, sandbox_session_id: str) -> None:
        """Best-effort: convert upstream HITL requests into in-app ContextRequests."""
        # Find internal session for chat_session_id parsing.
        session: Optional[DevSessionState] = None
        async with self._lock:
            for s in self._sessions.values():
                if s.sandbox_session_id == sandbox_session_id:
                    session = s
                    break
        if not session:
            return

        business_profile_id, task_id = self._try_extract_engineering_dev_ids(session.chat_session_id)
        if not business_profile_id or not task_id:
            return

        # Currently populated from ACP stream parsing in _iter_stream_events.
        # No-op placeholder until a durable in-memory pending queue is reintroduced.
        return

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
            "  <instruction>Execute exactly one shell command in the code runtime workspace.</instruction>\n"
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
        full_description = str((params or {}).get("full_description") or "").strip()
        acceptance_criteria = str((params or {}).get("acceptance_criteria") or "").strip()
        github_repo: Optional[Dict[str, Any]] = (params or {}).get("github_repo") or {}

        repo_block = ""
        repo_instruction = ""
        if github_repo and isinstance(github_repo, dict):
            owner = str(github_repo.get("owner") or "").strip()
            name = str(github_repo.get("name") or "").strip()
            clone_path = str(github_repo.get("clone_path") or f"/workspace/{name}").strip()
            if owner and name:
                repo_block = (
                    f"  <github_repo owner=\"{owner}\" name=\"{name}\" clone_path=\"{clone_path}\" />\n"
                )
                repo_instruction = (
                    f"    <instruction>The repository is at {clone_path}. "
                    "It has been cloned/updated as a pre-step. Work within that directory.</instruction>\n"
                    "    <instruction>After completing work, push a feature branch and open a PR. "
                    "Include the PR URL in RESULT.</instruction>\n"
                )

        description_block = ""
        if full_description:
            description_block = f"  <full_description><![CDATA[{full_description[:4000]}]]></full_description>\n"

        criteria_block = ""
        if acceptance_criteria:
            criteria_block = f"  <acceptance_criteria><![CDATA[{acceptance_criteria[:2000]}]]></acceptance_criteria>\n"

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
            + repo_block
            + description_block
            + criteria_block
            + "  <instructions>\n"
            "    <instruction>You are the EngineeringOps Developer Worker.</instruction>\n"
            + repo_instruction
            + "    <instruction>Execute this task in code-runtime. Do not stop at a plan when repo, file, command, and git tools are available.</instruction>\n"
            "    <instruction>Use TodoWrite first, then inspect the repo, implement the smallest coherent change, run relevant verification, and prepare git delivery when requested or when the task handoff includes a repository.</instruction>\n"
            "    <instruction>If details are missing, return STATUS: blocked with exact evidence and the minimal required input. Do not ask broad or speculative questions.</instruction>\n"
            "    <instruction>For multi-turn continuation, recover the current checkpoint, todo state, changed files, verification state, and delivery state before continuing.</instruction>\n"
            "    <instruction>Keep the response concise and terminal-friendly.</instruction>\n"
            "  </instructions>\n"
            "  <response_format>\n"
            "CHECKPOINT:\n"
            "- task: <task id/key>\n"
            "- session: <fresh|resumed>\n"
            "- repo: <owner/name or path>\n"
            "- phase: <orienting|implementing|verifying|delivering|blocked>\n"
            "- completed: <evidence-backed bullets>\n"
            "- next: <next tool/action>\n"
            "- blockers: <none or concrete blocker>\n"
            "STATUS: <completed|blocked|failed|in_progress>\n"
            "CHANGED_FILES:\n"
            "- <path or none>\n"
            "VERIFICATION:\n"
            "- <command => passed|failed|not_run with evidence>\n"
            "DELIVERY:\n"
            "- branch: <name or not_created>\n"
            "- commit: <sha or not_committed>\n"
            "- pr: <url or not_opened>\n"
            "  </response_format>\n"
            "</developer_task_handoff>"
        )

    async def _iter_bootstrap_events(
        self,
        session_id: str,
        *,
        prompt: str,
        timeout_seconds: int,
    ) -> AsyncIterator[Dict[str, Any]]:
        key = self._decode_session_key(session_id)
        if key.get("kind") == "acp":
            async for event in self._iter_stream_events(session_id, prompt, timeout_seconds=timeout_seconds):
                yield event
            return
        async for event in self.iter_prompt_events_rest(
            session_id=session_id,
            prompt=prompt,
            timeout_seconds=timeout_seconds,
        ):
            yield event

    async def ensure_workspace_exists(self, sandbox_session_id: str, *, workspace_path: str = "/workspace") -> None:
        """Ensure the workspace directory exists in the sandbox session."""
        base_url = self._base_url
        if not base_url:
            logger.warning("ensure_workspace_exists skipped for session %s: missing CODE_RUNTIME_BASE_URL", sandbox_session_id)
            return
        headers = {}
        api_key = (getattr(settings, "CODE_RUNTIME_API_KEY", "") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            timeout = httpx.Timeout(10.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    f"{base_url}/v1/fs/mkdir",
                    params={"path": workspace_path, "sessionId": sandbox_session_id},
                    headers=headers,
                )
            if response.status_code not in {200, 201, 204}:
                raise ValueError(response.text.strip() or f"HTTP {response.status_code}")
        except Exception as exc:
            logger.warning("ensure_workspace_exists failed for session %s path %s: %s", sandbox_session_id, workspace_path, exc)

    async def clone_repo_for_session(
        self,
        sandbox_session_id: str,
        *,
        owner: str,
        name: str,
        clone_path: str,
        access_token: str | None = None,
        ref: str | None = None,
        default_branch: str | None = None,
        timeout_seconds: int = 60,
    ) -> Dict[str, Any]:
        """
        Clone or fast-forward pull the GitHub repo into the code runtime workspace and import it
        into the session filesystem.

        This must fail closed: continuing after a clone/import failure leaves Agent OS workspace
        file tools with an empty workspace while native git commands still appear healthy.
        """
        clone_url = f"https://github.com/{owner}/{name}.git"
        result = await self._request_json(
            method="POST",
            path="/v1/git/clone",
            payload={
                "repoUrl": clone_url,
                "clonePath": clone_path,
                "accessToken": access_token,
                "sessionId": sandbox_session_id,
                "ref": ref,
                "defaultBranch": default_branch,
                "includeGitMetadata": True,
            },
            expected_statuses={200},
            allow_empty=False,
            timeout_seconds=float(timeout_seconds),
        )
        if not isinstance(result, dict) or not result:
            raise ValueError("Agent OS runtime clone returned no workspace metadata")
        if result.get("ok") is False:
            raise ValueError("Agent OS runtime clone reported failure")
        expected_keys = {"clonePath", "repoPath", "importedToWorkspaceFs", "importedFileCount"}
        if not expected_keys.intersection(result):
            raise ValueError("Agent OS runtime clone returned incomplete workspace metadata")
        return result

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
            raise CodeRuntimeUnavailableError(
                "EngineeringOps is disabled",
                error_code="ENGINEERING_OPS_DISABLED",
                retryable=False,
                availability_state="offline",
                status_code=404,
            )
        health = await self._check_upstream_health(force=False)
        if not health.healthy:
            raise CodeRuntimeUnavailableError(
                health.reason or "Agent OS runtime unavailable",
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
                reason="Missing CODE_RUNTIME_BASE_URL",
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
            if isinstance(exc, CodeRuntimeUnavailableError):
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
                "Agent OS runtime health check failed (code=%s retryable=%s): %s",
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

    def _extract_agent_details(self, payload: Any) -> List[Dict[str, Any]]:
        """Extract full agent info including credentialsAvailable from GET /v1/agents."""
        raw_agents = []
        if isinstance(payload, dict):
            raw_agents = payload.get("agents") or []
        elif isinstance(payload, list):
            raw_agents = payload
        return [
            {
                "id": str(agent.get("id") or ""),
                "installed": bool(agent.get("installed", False)),
                "credentialsAvailable": bool(agent.get("credentialsAvailable", False)),
            }
            for agent in raw_agents
            if isinstance(agent, dict) and agent.get("id")
        ]

    async def list_agents(self) -> List[Dict[str, Any]]:
        """List available agents with credential status from code-runtime."""
        await self._ensure_upstream_available()
        try:
            payload = await self._request_json(
                method="GET",
                path="/v1/agents",
                payload=None,
                expected_statuses={200},
                timeout_seconds=min(10.0, self._timeout_seconds),
                allow_empty=False,
            )
        except ValueError as exc:
            detail = str(exc)
            if (
                detail.startswith("Agent OS runtime returned 404:")
                or detail.startswith("Agent OS runtime returned 501:")
                or detail.startswith("Code Runtime returned 404:")
                or detail.startswith("Code Runtime returned 501:")
            ):
                logger.info("code-runtime /v1/agents unavailable; returning empty agent list")
                return []
            raise
        return self._extract_agent_details(payload)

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
                message="Missing CODE_RUNTIME_BASE_URL",
                raw_detail="Missing CODE_RUNTIME_BASE_URL",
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
                message="Agent OS runtime request failed",
                raw_detail=str(exc),
            ) from exc

        if response.status_code not in expected_statuses:
            detail = response.text.strip() or f"HTTP {response.status_code}"
            message = f"Agent OS runtime returned {response.status_code}"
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
        chat_session_id: Optional[str] = None,
        business_profile_id: Optional[UUID | str] = None,
        workspace_domain: Optional[str] = None,
        task_id: Optional[UUID | str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        if not self._base_url:
            raise self._unavailable_error(
                message="Missing CODE_RUNTIME_BASE_URL",
                raw_detail="Missing CODE_RUNTIME_BASE_URL",
            )

        key = self._decode_session_key(sandbox_session_id)
        if key.get("kind") != "acp":
            raise ValueError("Code runtime session key must be ACP encoded (acp:<server_id>:<session_id>)")

        server_id = str(key.get("server_id") or "").strip()
        session_id = str(key.get("session_id") or "").strip()
        if not server_id or not session_id:
            raise ValueError("Invalid ACP session key")

        # Open SSE stream for ACP envelopes.
        url = f"{self._base_url}/v1/acp/{quote(server_id)}"
        effective_timeout = float(timeout_seconds if timeout_seconds is not None else self._timeout_seconds)
        timeout = httpx.Timeout(effective_timeout, connect=min(10.0, effective_timeout))

        prompt_rpc_id = int((_now().timestamp() * 1000) % 1_000_000_000)
        prompt_env = {
            "jsonrpc": "2.0",
            "id": prompt_rpc_id,
            "method": "session/prompt",
            "params": {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]},
        }

        reasoning_started = False
        reasoning_stream_accumulated = ""
        reasoning_norm_seen: set[str] = set()
        text_stream_accumulated = ""
        last_emitted_content_key = ""

        async def _post_prompt() -> None:
            await self._acp_call(server_id, prompt_env)

        def _coerce_uuid(value: Any) -> Optional[UUID]:
            raw = str(value or "").strip()
            if not raw:
                return None
            with contextlib.suppress(Exception):
                return UUID(raw)
            return None

        def _resolve_scope_from_chat_session_id(raw_chat_session_id: str) -> tuple[Optional[UUID], Optional[UUID]]:
            business_id, task_uuid = self._try_extract_engineering_dev_ids(raw_chat_session_id)
            if business_id:
                return business_id, task_uuid
            return None, None

        async def _create_context_request_from_envelope(envelope: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            method = str(envelope.get("method") or "").lower()
            if "question" not in method and "permission" not in method:
                return None
            # We rely on envelope notifications to include a stable id.
            params = envelope.get("params") if isinstance(envelope.get("params"), dict) else {}
            req_id = (
                str(params.get("questionId") or params.get("permissionId") or params.get("id") or "").strip()
            )
            if not req_id:
                return None

            # Find internal session to parse task/business ids.
            session: Optional[DevSessionState] = None
            async with self._lock:
                for s in self._sessions.values():
                    if s.sandbox_session_id == sandbox_session_id:
                        session = s
                        break

            effective_chat_session_id = str(chat_session_id or (session.chat_session_id if session else "") or "").strip() or None
            effective_business_profile_id = _coerce_uuid(business_profile_id)
            effective_task_id = _coerce_uuid(task_id)
            if not effective_business_profile_id and effective_chat_session_id:
                parsed_business_profile_id, parsed_task_id = _resolve_scope_from_chat_session_id(effective_chat_session_id)
                effective_business_profile_id = effective_business_profile_id or parsed_business_profile_id
                effective_task_id = effective_task_id or parsed_task_id

            title = "EngineeringOps agent needs input" if "question" in method else "EngineeringOps agent needs permission"
            message = str(params.get("prompt") or params.get("message") or "Agent is waiting for your response.").strip()

            input_schema: Dict[str, Any]
            if "permission" in method:
                input_schema = {
                    "type": "object",
                    "title": title,
                    "description": message,
                    "properties": {
                        "decision": {
                            "type": "string",
                            "title": "Decision",
                            "enum": ["accept", "accept_for_session", "reject"],
                        }
                    },
                    "required": ["decision"],
                }
            else:
                options = params.get("options") if isinstance(params.get("options"), list) else None
                if options:
                    input_schema = {
                        "type": "object",
                        "title": title,
                        "description": message,
                        "properties": {
                            "response": {
                                "type": "string",
                                "title": "Choose an option",
                                "enum": [str(o) for o in options],
                            }
                        },
                        "required": ["response"],
                    }
                else:
                    input_schema = {
                        "type": "object",
                        "title": title,
                        "description": message,
                        "properties": {"response": {"type": "string", "title": "Response"}},
                        "required": ["response"],
                    }

            async with AsyncSessionLocal() as db:
                stmt = (
                    select(ContextRequest.id)
                    .where(
                        ContextRequest.request_type == ContextType.AGENT_INPUT.value,
                        ContextRequest.agent_context["upstream_request_id"].astext == req_id,  # type: ignore[attr-defined]
                    )
                )
                if effective_task_id:
                    stmt = stmt.where(ContextRequest.task_id == effective_task_id)
                elif effective_chat_session_id:
                    stmt = stmt.where(ContextRequest.chat_session_id == effective_chat_session_id)
                res = await db.execute(stmt)
                if res.scalar_one_or_none():
                    return None

                context_request = ContextRequest(
                    task_id=effective_task_id,
                    chat_session_id=effective_chat_session_id,
                    workspace_domain=(workspace_domain or "engineering"),
                    business_profile_id=effective_business_profile_id,
                    sandbox_session_id=sandbox_session_id,
                    requested_by=None,
                    request_type=ContextType.AGENT_INPUT.value,
                    message=message,
                    requested_fields=[],
                    status=ContextRequestStatus.PENDING.value,
                    input_schema=input_schema,
                    requested_by_agent=True,
                    agent_context={
                        "source": "developer_worker",
                        "kind": "permission" if "permission" in method else "question",
                        "upstream_request_id": req_id,
                        "acp_server_id": server_id,
                        "acp_session_id": session_id,
                        "raw": {"method": envelope.get("method"), "params": params},
                    },
                )
                db.add(context_request)
                await db.commit()
                await db.refresh(context_request)

                if effective_business_profile_id:
                    await notify_profile_members(
                        db=db,
                        business_profile_id=effective_business_profile_id,
                        notification_type=NotificationType.AGENT_NEEDS_INPUT.value,
                        title=title,
                        message=message,
                        priority=NotificationPriority.HIGH.value,
                        task_id=effective_task_id,
                        context_request_id=context_request.id,
                        data={
                            "source": "developer_worker",
                            "kind": "permission" if "permission" in method else "question",
                            "upstream_request_id": req_id,
                            "acp_server_id": server_id,
                            "acp_session_id": session_id,
                            "chat_session_id": effective_chat_session_id,
                        },
                    )

                return {
                    "request_id": str(context_request.id),
                    "chat_session_id": effective_chat_session_id,
                    "task_id": str(effective_task_id) if effective_task_id else None,
                    "workspace_domain": str(workspace_domain or "engineering"),
                    "business_profile_id": str(effective_business_profile_id) if effective_business_profile_id else None,
                    "input_schema": input_schema,
                    "message": message,
                    "title": title,
                }

        def _extract_tool_events(envelope: Dict[str, Any]) -> List[Dict[str, Any]]:
            method = str(envelope.get("method") or "").strip().lower()
            if "tool" not in method:
                return []
            params = envelope.get("params") if isinstance(envelope.get("params"), dict) else {}
            tool_call_id = str(
                params.get("toolCallId") or params.get("callId") or params.get("id") or ""
            ).strip() or None
            tool_name = str(
                params.get("toolName") or params.get("name") or params.get("tool") or "tool"
            ).strip()

            if any(token in method for token in ("start", "begin")):
                return [
                    {
                        "type": "tool_call_start",
                        "data": {
                            "tool_call_id": tool_call_id,
                            "tool_name": tool_name,
                            "arguments": params.get("arguments") if isinstance(params.get("arguments"), dict) else {},
                        },
                    }
                ]
            if any(token in method for token in ("result", "completed", "complete", "finish")):
                return [
                    {
                        "type": "tool_call_result",
                        "data": {
                            "tool_call_id": tool_call_id,
                            "tool_name": tool_name,
                            "result": params.get("result") if "result" in params else params.get("output"),
                        },
                    }
                ]
            if "error" in method or "failed" in method:
                return [
                    {
                        "type": "tool_call_error",
                        "data": {
                            "tool_call_id": tool_call_id,
                            "tool_name": tool_name,
                            "error": str(params.get("error") or params.get("message") or "Tool call failed"),
                        },
                    }
                ]
            return []

        def _iter_acp_envelopes(root: Any) -> List[Dict[str, Any]]:
            """Extract candidate JSON-RPC envelopes from ACP SSE payloads.

            code-runtime's ACP SSE stream may wrap JSON-RPC messages in one or more
            transport envelopes (e.g. {"type": "message", "data": {...}}).
            We normalize by walking the payload and returning any dicts that look like
            JSON-RPC objects (contain jsonrpc/method or jsonrpc/result/error).
            """

            out: List[Dict[str, Any]] = []

            def looks_like_rpc(obj: Dict[str, Any]) -> bool:
                if "jsonrpc" in obj:
                    if "method" in obj:
                        return True
                    if "result" in obj or "error" in obj:
                        return True
                return False

            def walk(node: Any, depth: int = 0) -> None:
                if depth > 6:
                    return
                if isinstance(node, dict):
                    if looks_like_rpc(node):
                        out.append(node)
                    # Common wrappers
                    if "data" in node:
                        walk(node.get("data"), depth + 1)
                    if "message" in node:
                        walk(node.get("message"), depth + 1)
                    for v in node.values():
                        if isinstance(v, (dict, list)):
                            walk(v, depth + 1)
                elif isinstance(node, list):
                    for item in node:
                        walk(item, depth + 1)

            walk(root)

            # De-dupe best-effort by stable signature.
            seen: set[tuple] = set()
            uniq: List[Dict[str, Any]] = []
            for env in out:
                sig = (
                    env.get("jsonrpc"),
                    env.get("id"),
                    env.get("method"),
                    json.dumps(env.get("params"), sort_keys=True, default=str) if "params" in env else None,
                    json.dumps(env.get("result"), sort_keys=True, default=str) if "result" in env else None,
                )
                if sig in seen:
                    continue
                seen.add(sig)
                uniq.append(env)
            return uniq


        REASONING_NODE_TYPES = {
            "reasoning",
            "thinking",
            "analysis",
            "reasoning_content",
            "thinking_content",
            "analysis_content",
        }
        REASONING_TEXT_KEYS = {
            "reasoning",
            "thinking",
            "reasoning_delta",
            "thinking_delta",
            "thought",
            "analysis",
            "analysis_delta",
        }
        REASONING_CONTAINER_KEYS = {"reasoning_content", "thinking_content", "analysis_content"}
        REASONING_META_KEYS = {
            "content_kind",
            "channel",
            "kind",
            "role",
            "subtype",
            "content_type",
            "segment_type",
            "category",
            "source",
        }
        REASONING_META_VALUES = {
            "reasoning",
            "thinking",
            "analysis",
            "reasoning_content",
            "thinking_content",
            "analysis_content",
            "internal",
            "thought",
        }
        CONTENT_NODE_TYPES = {
            "text",
            "output_text",
            "output_text_delta",
            "assistant_text",
            "response_text",
        }

        def _is_reasoning_marker(value: Any) -> bool:
            if not isinstance(value, str):
                return False
            return value.strip().lower() in REASONING_META_VALUES

        def _iter_stream_payload_nodes(envelope: Dict[str, Any]) -> List[Any]:
            """Extract strict chunk roots from ACP payload wrappers.

            We avoid broad envelope traversal so internal planning text cannot
            leak into the assistant content lane.
            """
            if not isinstance(envelope, dict):
                return []

            method_l = str(envelope.get("method") or "").strip().lower()
            if method_l and not any(
                hint in method_l for hint in ("update", "message", "output", "assistant", "delta", "stream")
            ):
                return []

            roots: List[Any] = []

            def add_root(value: Any) -> None:
                if value is None:
                    return
                roots.append(value)

            containers: List[Dict[str, Any]] = [envelope]
            for container_key in ("params", "result", "data"):
                container = envelope.get(container_key)
                if isinstance(container, dict):
                    containers.append(container)

            for container in containers:
                stream_key_found = False
                for stream_key in ("chunk", "delta", "item", "updates", "output", "message"):
                    if stream_key in container:
                        stream_key_found = True
                        add_root(container.get(stream_key))

                node_type = str(container.get("type") or "").strip().lower()
                if (not stream_key_found) and (
                    node_type in REASONING_NODE_TYPES or node_type in CONTENT_NODE_TYPES
                ):
                    add_root(container)

            seen_markers: set[str] = set()
            deduped_roots: List[Any] = []
            for node in roots:
                if isinstance(node, (dict, list)):
                    marker = json.dumps(node, sort_keys=True, default=str)
                else:
                    marker = f"{type(node).__name__}:{str(node)}"
                if marker in seen_markers:
                    continue
                seen_markers.add(marker)
                deduped_roots.append(node)
            return deduped_roots

        def _extract_stream_deltas(envelope: Dict[str, Any]) -> tuple[List[str], List[str]]:
            method = str(envelope.get("method") or "")
            method_l = method.lower()
            # Keep this permissive: code-runtime frequently emits text via session/update.
            if method and not any(k in method_l for k in ("message", "update", "output", "assistant")):
                return [], []
            text_out: List[str] = []
            reasoning_out: List[str] = []

            def push_reasoning(value: Any) -> None:
                if not isinstance(value, str):
                    return
                redacted = redact_reasoning_text(value)
                if redacted and redacted.strip():
                    reasoning_out.append(redacted)

            def push_text(value: Any) -> None:
                if isinstance(value, str) and value:
                    text_out.append(value)

            def walk(node: Any, *, in_reasoning: bool = False) -> None:
                if isinstance(node, dict):
                    node_type = str(node.get("type") or "").strip().lower()
                    node_reasoning = (
                        in_reasoning
                        or node_type in REASONING_NODE_TYPES
                        or any(_is_reasoning_marker(node.get(meta_key)) for meta_key in REASONING_META_KEYS)
                    )
                    node_is_text_like = node_type in CONTENT_NODE_TYPES
                    if node_is_text_like:
                        value = (
                            node.get("delta")
                            or node.get("textDelta")
                            or node.get("textdelta")
                            or node.get("content")
                            or node.get("text")
                        )
                        if node_reasoning:
                            push_reasoning(value)
                        else:
                            push_text(value)
                    elif node_reasoning:
                        value = (
                            node.get("reasoning_delta")
                            or node.get("thinking_delta")
                            or node.get("analysis_delta")
                            or node.get("reasoning")
                            or node.get("thinking")
                            or node.get("analysis")
                            or node.get("content")
                            or node.get("text")
                        )
                        push_reasoning(value)

                    for k, v in node.items():
                        lk = str(k).lower()
                        key_reasoning = (
                            lk in REASONING_TEXT_KEYS
                            or lk in REASONING_CONTAINER_KEYS
                            or (lk in REASONING_META_KEYS and _is_reasoning_marker(v))
                        )
                        child_reasoning = node_reasoning or key_reasoning
                        if isinstance(v, (dict, list)):
                            walk(v, in_reasoning=child_reasoning)
                elif isinstance(node, list):
                    for item in node:
                        walk(item, in_reasoning=in_reasoning)

            for root_node in _iter_stream_payload_nodes(envelope):
                walk(root_node)

            def dedupe(items: List[str]) -> List[str]:
                seen: set[str] = set()
                deduped_items: List[str] = []
                for item in items:
                    normalized_item = re.sub(r"\s+", " ", str(item or "")).strip()
                    key = normalized_item or str(item or "")
                    if key in seen:
                        continue
                    seen.add(key)
                    deduped_items.append(item)
                return deduped_items

            # Keep the first instance of each exact delta to avoid duplicate emission
            # from nested transport wrappers in a single ACP envelope.
            deduped = dedupe(text_out)

            # In a single ACP envelope, nested wrappers can include both short token
            # deltas and longer snapshots for the same text fragment. Prefer the
            # most complete fragment to avoid duplicated words in the UI stream.
            if len(deduped) > 1:
                normalized = [re.sub(r"\s+", " ", str(item or "")).strip() for item in deduped]
                keep = [True] * len(deduped)
                for i, text_i in enumerate(normalized):
                    if not text_i or len(text_i) < 8:
                        continue
                    for j, text_j in enumerate(normalized):
                        if i == j or not text_j:
                            continue
                        if text_i in text_j and len(text_j) >= max(len(text_i) + 8, int(len(text_i) * 1.2)):
                            keep[i] = False
                            break
                deduped = [item for idx, item in enumerate(deduped) if keep[idx]]
            return deduped, dedupe(reasoning_out)

        def _normalize_stream_text(value: Any) -> str:
            return re.sub(r"\s+", " ", str(value or "")).strip()

        def _stream_structure_score(value: Any) -> int:
            text = str(value or "")
            line_breaks = text.count("\n")
            pipe_count = text.count("|")
            multi_space_runs = len(re.findall(r"\s{2,}", text))
            return line_breaks * 8 + pipe_count * 2 + multi_space_runs

        def _trim_reasoning_prefix_from_text(raw_text: str) -> str:
            text = str(raw_text or "")
            if not text:
                return ""
            if reasoning_stream_accumulated and text.startswith(reasoning_stream_accumulated):
                # Keep line breaks that follow a trimmed reasoning prefix.
                return text[len(reasoning_stream_accumulated) :].lstrip(" \t\r")
            normalized_text = _normalize_stream_text(text)
            if not normalized_text:
                return ""
            candidates = sorted(reasoning_norm_seen, key=len, reverse=True)
            if reasoning_stream_accumulated:
                normalized_acc = _normalize_stream_text(reasoning_stream_accumulated)
                if normalized_acc:
                    candidates.insert(0, normalized_acc)
            for candidate in candidates:
                norm_candidate = _normalize_stream_text(candidate)
                if not norm_candidate or len(norm_candidate) < 16:
                    continue
                if normalized_text == norm_candidate:
                    return ""
                if normalized_text.startswith(norm_candidate):
                    # Preserve raw formatting/newlines. Returning normalized suffix here
                    # collapses markdown tables and paragraph spacing.
                    return text
            return text

        def _looks_like_reasoning_replay(normalized_text: str) -> bool:
            if not normalized_text:
                return False
            for snippet in reasoning_norm_seen:
                norm_snippet = _normalize_stream_text(snippet)
                if not norm_snippet or len(norm_snippet) < 16:
                    continue
                if normalized_text == norm_snippet:
                    return True
                if norm_snippet in normalized_text and len(norm_snippet) >= min(len(normalized_text), 48):
                    return True
                if normalized_text in norm_snippet and len(normalized_text) >= 16:
                    return True
            return False

        def _merge_stream_chunk(accumulated: str, chunk: str) -> tuple[str, str]:
            """Normalize mixed incremental/snapshot stream chunks.

            Some providers emit true deltas, while others emit "full text so far".
            This returns `(next_accumulated, emit_delta)` where `emit_delta` is the
            non-overlapping suffix to append to clients.
            """
            raw = str(chunk or "")
            if not raw:
                return accumulated, ""
            if not accumulated:
                return raw, raw
            if raw.startswith(accumulated):
                return raw, raw[len(accumulated) :]
            if len(raw) >= len(accumulated):
                last_full_match = raw.rfind(accumulated)
                if last_full_match >= 0:
                    emit = raw[last_full_match + len(accumulated) :]
                    if emit:
                        return accumulated + emit, emit
                    return accumulated, ""
            if accumulated.endswith(raw):
                return accumulated, ""
            normalized_accumulated = _normalize_stream_text(accumulated)
            normalized_raw = _normalize_stream_text(raw)
            if normalized_raw and normalized_accumulated and normalized_raw == normalized_accumulated:
                if _stream_structure_score(raw) > _stream_structure_score(accumulated):
                    return raw, ""
                return accumulated, ""
            if normalized_raw and normalized_accumulated.endswith(normalized_raw):
                return accumulated, ""
            if (
                normalized_raw
                and normalized_accumulated
                and len(raw) <= len(accumulated)
                and len(normalized_raw) >= 16
                and normalized_raw in normalized_accumulated
            ):
                return accumulated, ""

            max_overlap = min(len(accumulated), len(raw))
            overlap = 0
            while max_overlap > 0:
                if accumulated[-max_overlap:] == raw[:max_overlap]:
                    overlap = max_overlap
                    break
                max_overlap -= 1
            if overlap > 0:
                emit = raw[overlap:]
                return accumulated + emit, emit
            return accumulated + raw, raw

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    method="GET",
                    url=url,
                    headers={**self._headers(), "Accept": "text/event-stream"},
                ) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode("utf-8", errors="replace")[:400]
                        raise ValueError(f"ACP stream failed ({response.status_code}): {detail}")

                    post_task = asyncio.create_task(_post_prompt())
                    try:
                        data_lines: List[str] = []
                        async for line in response.aiter_lines():
                            if line is None:
                                continue
                            stripped = line.strip("\r")
                            if not stripped:
                                if data_lines:
                                    payload = "\n".join(data_lines).strip()
                                    data_lines = []
                                    env = None
                                    with contextlib.suppress(Exception):
                                        env = json.loads(payload)
                                    if isinstance(env, dict) or isinstance(env, list):
                                        envelopes = _iter_acp_envelopes(env)
                                        # If we failed to detect a wrapper, treat the dict itself as a candidate.
                                        if not envelopes and isinstance(env, dict):
                                            envelopes = [env]

                                        for env2 in envelopes:
                                            text_deltas, reasoning_deltas = _extract_stream_deltas(env2)
                                            for reasoning_delta in reasoning_deltas:
                                                reasoning_stream_accumulated, _ = _merge_stream_chunk(
                                                    reasoning_stream_accumulated,
                                                    reasoning_delta,
                                                )
                                                normalized_reasoning = _normalize_stream_text(reasoning_delta)
                                                if len(normalized_reasoning) >= 16:
                                                    reasoning_norm_seen.add(normalized_reasoning)
                                                if not reasoning_started:
                                                    reasoning_started = True
                                                    yield {"type": "reasoning_start", "data": {}}
                                                yield {
                                                    "type": "reasoning_delta",
                                                    "data": {"reasoning": reasoning_delta},
                                                }

                                            for raw_delta in text_deltas:
                                                raw_text = str(raw_delta or "")
                                                normalized_raw_text = _normalize_stream_text(raw_text)

                                                # Strict channel separation: if upstream replays reasoning text
                                                # into the assistant text lane, drop it instead of leaking it.
                                                if (
                                                    normalized_raw_text
                                                    and len(normalized_raw_text) >= 16
                                                    and _looks_like_reasoning_replay(normalized_raw_text)
                                                ):
                                                    continue

                                                # If a full snapshot starts with already-emitted reasoning text,
                                                # trim the prefix so only assistant-visible answer content remains.
                                                raw_text = _trim_reasoning_prefix_from_text(raw_text)
                                                if not raw_text:
                                                    continue

                                                text_stream_accumulated, emit_delta = _merge_stream_chunk(
                                                    text_stream_accumulated,
                                                    raw_text,
                                                )
                                                if not emit_delta:
                                                    continue

                                                normalized_emit = _normalize_stream_text(emit_delta)
                                                if normalized_emit and normalized_emit == last_emitted_content_key:
                                                    continue
                                                last_emitted_content_key = normalized_emit
                                                yield {
                                                    "type": "item.delta",
                                                    "data": {"item_id": "item-1", "delta": emit_delta},
                                                }

                                            for tool_event in _extract_tool_events(env2):
                                                yield tool_event

                                            with contextlib.suppress(Exception):
                                                context_request_payload = await _create_context_request_from_envelope(env2)
                                                if context_request_payload:
                                                    yield {
                                                        "type": "agent_input_request",
                                                        "data": context_request_payload,
                                                    }

                                            if env2.get("id") == prompt_rpc_id and ("result" in env2 or "error" in env2):
                                                # If the prompt RPC returns an error, convert it into the runtime's
                                                # canonical error event so the action fails loudly (instead of
                                                # silently returning an empty turn).
                                                if isinstance(env2.get("error"), dict):
                                                    err = env2.get("error") or {}
                                                    msg = str(err.get("message") or "Agent OS prompt failed")
                                                    yield {"type": "error", "data": {"message": msg, "raw": err}}
                                                    raise StopAsyncIteration

                                                # Heuristic: OpenCode ACP sometimes returns an empty end_turn result
                                                # when the underlying provider call fails (no deltas, zero token usage).
                                                # Treat this as an error so callers get actionable feedback.
                                                result = env2.get("result") if isinstance(env2.get("result"), dict) else {}
                                                usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
                                                total_tokens = usage.get("totalTokens")
                                                if not text_stream_accumulated.strip() and str(total_tokens) == "0":
                                                    yield {
                                                        "type": "error",
                                                        "data": {
                                                            "message": (
                                                                "No model output received (usage.totalTokens=0). "
                                                                "This usually means HybrIE/model credentials are missing or invalid."
                                                            ),
                                                            "raw": {"result": result},
                                                        },
                                                    }
                                                    raise StopAsyncIteration

                                                raise StopAsyncIteration
                                continue
                            if stripped.startswith(":"):
                                continue
                            if stripped.startswith("event:"):
                                continue
                            if stripped.startswith("data:"):
                                data_lines.append(stripped[5:].lstrip())
                                continue
                            if stripped.startswith("{"):
                                # Some SSE implementations omit data: prefix.
                                data_lines.append(stripped)

                    except StopAsyncIteration:
                        pass

                    finally:
                        with contextlib.suppress(Exception):
                            post_task.cancel()

        except httpx.ReadTimeout as exc:
            raise self._unavailable_error(
                message="Agent OS runtime stream timed out waiting for events",
                raw_detail=str(exc),
            ) from exc
        except httpx.RequestError as exc:
            raise self._unavailable_error(
                message="Agent OS runtime stream request failed",
                raw_detail=str(exc),
            ) from exc

        final_text = text_stream_accumulated.strip()
        if final_text:
            yield {
                "type": "item.completed",
                "data": {"item": {"item_id": "item-1", "content": [{"type": "text", "text": final_text}]}},
            }
        if reasoning_started:
            yield {"type": "reasoning_done", "data": {}}
        yield {"type": "turn.ended", "data": {}}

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


code_runtime_service = CodeRuntimeService()
