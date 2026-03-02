from __future__ import annotations

import asyncio
import contextlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, AsyncGenerator, Callable, Dict, Iterable, List, Optional
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.engineering_ops import EngineeringSandboxSession
from app.services.sandbox_agent_service import SandboxAgentUnavailableError, sandbox_agent_service
from app.services.tool_runtime import (
    AccountingToolAdapter,
    BrowserToolAdapter,
    DeveloperWorkerToolAdapter,
    MailToolAdapter,
    NotionToolAdapter,
    ToolRuntimeCapabilityError,
    ToolRuntimeRegistry,
    ToolRuntimeValidationError,
)
from app.services.tool_runtime.base import ToolIntent, normalize_tool_intent


LlmFallbackFactory = Callable[[], AsyncGenerator[str, None]]


@dataclass(frozen=True)
class LaneDecision:
    use_sandbox: bool
    mode: str
    sandbox_enabled: bool


class WorkspaceToolRuntimeOrchestrator:
    """Unified workspace runtime selector + sandbox stream normalizer."""

    def __init__(self) -> None:
        self.registry = ToolRuntimeRegistry()
        self.registry.register(AccountingToolAdapter(), "xero", "quickbooks", "freeagent", "free_agent")
        self.registry.register(NotionToolAdapter())
        self.registry.register(MailToolAdapter(), "mailcli")
        self.registry.register(BrowserToolAdapter())
        self.registry.register(DeveloperWorkerToolAdapter(), "developer")

    def resolve_lane(self, *, domain: str, context: Optional[Dict[str, Any]]) -> LaneDecision:
        ctx = context or {}
        domain_key = str(domain or "").strip().lower()

        default_enabled = False
        if domain_key == "engineering":
            default_enabled = bool(getattr(settings, "ENGINEERING_SANDBOX_CHAT_ENABLED", True))
        elif domain_key == "growth":
            default_enabled = bool(getattr(settings, "GROWTH_SANDBOX_CHAT_ENABLED", False))
        elif domain_key == "finance":
            default_enabled = bool(getattr(settings, "FINANCE_SANDBOX_CHAT_ENABLED", False))

        sandbox_enabled = bool(ctx.get("sandbox_enabled", default_enabled))
        mode = str(ctx.get("sandbox_mode") or ("auto" if sandbox_enabled else "off")).strip().lower()
        if mode not in {"off", "auto", "force"}:
            mode = "auto" if sandbox_enabled else "off"
        if mode == "off":
            return LaneDecision(use_sandbox=False, mode=mode, sandbox_enabled=sandbox_enabled)
        return LaneDecision(use_sandbox=True, mode=mode, sandbox_enabled=sandbox_enabled)

    def _resolve_business_profile_id(self, context: Optional[Dict[str, Any]]) -> Optional[UUID]:
        ctx = context or {}
        raw = str(ctx.get("business_profile_id") or ctx.get("businessProfileId") or "").strip()
        if not raw:
            return None
        with contextlib.suppress(Exception):
            return UUID(raw)
        return None

    def _resolve_chat_session_id(self, context: Optional[Dict[str, Any]], *, domain: str) -> str:
        ctx = context or {}
        explicit = str(ctx.get("chat_session_id") or ctx.get("chatSessionId") or ctx.get("sessionId") or "").strip()
        if explicit:
            return explicit
        task_id = str(ctx.get("task_id") or "").strip() or "workspace"
        month_key = str(ctx.get("month_key") or ctx.get("monthKey") or "na").strip() or "na"
        thread_type = str(ctx.get("thread_type") or ctx.get("threadType") or "thread").strip() or "thread"
        return f"{domain}:{task_id}:{month_key}:{thread_type}"

    def _resolve_workspace_path(self, context: Optional[Dict[str, Any]]) -> str:
        ctx = context or {}
        workspace = str(ctx.get("sandbox_workspace_path") or "/workspace").strip()
        return workspace or "/workspace"

    def _build_prompt(
        self,
        *,
        messages: Iterable[Dict[str, Any]],
        system_prompt: Optional[str] = None,
    ) -> str:
        parts: List[str] = []
        if system_prompt and system_prompt.strip():
            parts.append(f"System:\n{system_prompt.strip()}")
        for item in messages:
            role = str((item or {}).get("role") or "").strip().lower()
            content = str((item or {}).get("content") or "").strip()
            if role not in {"system", "user", "assistant"} or not content:
                continue
            parts.append(f"{role.title()}:\n{content}")
        return "\n\n".join(parts).strip()

    async def _ensure_sandbox_session(
        self,
        *,
        db: AsyncSession,
        user_id: UUID,
        business_profile_id: UUID,
        chat_session_id: str,
        domain: str,
        workspace_path: str,
    ) -> str:
        result = await db.execute(
            select(EngineeringSandboxSession).where(
                EngineeringSandboxSession.user_id == user_id,
                EngineeringSandboxSession.business_profile_id == business_profile_id,
                EngineeringSandboxSession.chat_session_id == chat_session_id,
            )
        )
        mapping = result.scalar_one_or_none()

        if not mapping:
            server_id = f"{domain}-chat-{uuid4().hex[:12]}"
            upstream = await sandbox_agent_service.create_acp_opencode_session(
                server_id=server_id,
                cwd=workspace_path,
            )
            upstream_id = sandbox_agent_service._encode_acp_key(
                server_id=str(upstream.get("serverId") or server_id),
                session_id=str(upstream.get("sessionId") or ""),
            )
            mapping = EngineeringSandboxSession(
                user_id=user_id,
                business_profile_id=business_profile_id,
                chat_session_id=chat_session_id,
                sandbox_session_id=upstream_id,
                last_used_at=datetime.utcnow(),
            )
            db.add(mapping)
            await db.commit()
            await db.refresh(mapping)
            return str(mapping.sandbox_session_id)

        mapping.last_used_at = datetime.utcnow()
        await db.commit()
        sandbox_session_id = str(mapping.sandbox_session_id or "")
        try:
            await sandbox_agent_service.ensure_remote_session(sandbox_session_id)
            return sandbox_session_id
        except Exception:
            server_id = f"{domain}-chat-{uuid4().hex[:12]}"
            upstream = await sandbox_agent_service.create_acp_opencode_session(
                server_id=server_id,
                cwd=workspace_path,
            )
            upstream_id = sandbox_agent_service._encode_acp_key(
                server_id=str(upstream.get("serverId") or server_id),
                session_id=str(upstream.get("sessionId") or ""),
            )
            mapping.sandbox_session_id = upstream_id
            mapping.last_used_at = datetime.utcnow()
            await db.commit()
            return str(upstream_id)

    def _sse(self, payload: Dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    def _extract_tool_intents(self, context: Optional[Dict[str, Any]]) -> List[ToolIntent]:
        ctx = context or {}
        raw = ctx.get("tool_intents")
        if raw is None:
            raw = ctx.get("toolIntents")
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ToolRuntimeValidationError("tool_intents must be an array of tool intent objects")
        intents: List[ToolIntent] = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ToolRuntimeValidationError(f"tool_intents[{idx}] must be an object")
            intents.append(normalize_tool_intent(item, index=idx))
        return intents

    async def _iter_events_with_idle_timeout(
        self,
        *,
        source: AsyncGenerator[Dict[str, Any], None],
        idle_timeout_seconds: int,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        iterator = source.__aiter__()
        while True:
            try:
                event = await asyncio.wait_for(iterator.__anext__(), timeout=float(idle_timeout_seconds))
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError as exc:
                raise TimeoutError(f"No sandbox stream activity for {idle_timeout_seconds}s") from exc
            yield event

    async def _run_deterministic_tools(
        self,
        *,
        intents: List[ToolIntent],
        actor_user_id: str,
    ) -> AsyncGenerator[str, None]:
        for idx, intent in enumerate(intents):
            call_id = intent.call_id or f"{intent.tool}-{intent.operation}-{idx + 1}"
            yield self._sse(
                {
                    "type": "tool_call_start",
                    "tool_name": intent.tool,
                    "tool_call_id": call_id,
                    "arguments": intent.args,
                }
            )
            try:
                adapter = self.registry.resolve(intent.tool)
                result = await adapter.execute(intent, actor_user_id=actor_user_id)
                yield self._sse(
                    {
                        "type": "tool_call_result",
                        "tool_name": intent.tool,
                        "tool_call_id": call_id,
                        "result": result,
                    }
                )
            except ToolRuntimeCapabilityError as exc:
                yield self._sse(
                    {
                        "type": "tool_call_error",
                        "tool_name": intent.tool,
                        "tool_call_id": call_id,
                        "error": str(exc),
                        "error_code": getattr(exc, "code", "capability_unavailable"),
                    }
                )
            except Exception as exc:
                yield self._sse(
                    {
                        "type": "tool_call_error",
                        "tool_name": intent.tool,
                        "tool_call_id": call_id,
                        "error": str(exc) or "Tool execution failed",
                        "error_code": "tool_runtime_error",
                    }
                )

    async def stream_chat_turn(
        self,
        *,
        domain: str,
        context: Optional[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        system_prompt: Optional[str],
        db: AsyncSession,
        current_user: Dict[str, Any],
        llm_fallback_factory: Optional[LlmFallbackFactory] = None,
    ) -> AsyncGenerator[str, None]:
        decision = self.resolve_lane(domain=domain, context=context)
        if not decision.use_sandbox:
            if llm_fallback_factory:
                async for line in llm_fallback_factory():
                    yield line
                return
            yield self._sse(
                {
                    "type": "error",
                    "error": "Sandbox lane disabled and no LLM fallback is available.",
                    "error_code": "sandbox_disabled",
                }
            )
            yield self._sse({"type": "done"})
            return

        yield self._sse({"type": "status", "status": "starting", "lane": "sandbox"})
        yield self._sse({"type": "phase", "phase": "analyzing", "lane": "sandbox"})

        try:
            tool_intents = self._extract_tool_intents(context)
        except ToolRuntimeValidationError as exc:
            yield self._sse(
                {
                    "type": "error",
                    "error": str(exc),
                    "error_code": "invalid_tool_intent_schema",
                }
            )
            yield self._sse({"type": "done"})
            return

        if tool_intents:
            yield self._sse({"type": "phase", "phase": "tooling"})
            async for line in self._run_deterministic_tools(
                intents=tool_intents,
                actor_user_id=str(current_user.get("id") or ""),
            ):
                yield line

        business_profile_id = self._resolve_business_profile_id(context)
        if business_profile_id is None:
            if decision.mode == "auto" and llm_fallback_factory is not None:
                yield self._sse(
                    {
                        "type": "phase",
                        "phase": "sandbox_fallback",
                        "fallback_to": "llm",
                        "reason": "missing_business_profile_id",
                    }
                )
                async for line in llm_fallback_factory():
                    yield line
                return
            yield self._sse(
                {
                    "type": "error",
                    "error": "sandbox lane requires context.business_profile_id",
                    "error_code": "sandbox_missing_business_profile",
                }
            )
            yield self._sse({"type": "done"})
            return

        user_id = UUID(str(current_user["id"]))
        chat_session_id = self._resolve_chat_session_id(context, domain=domain)
        workspace_path = self._resolve_workspace_path(context)

        try:
            sandbox_session_id = await self._ensure_sandbox_session(
                db=db,
                user_id=user_id,
                business_profile_id=business_profile_id,
                chat_session_id=chat_session_id,
                domain=domain,
                workspace_path=workspace_path,
            )
        except SandboxAgentUnavailableError as exc:
            if decision.mode == "auto" and llm_fallback_factory is not None:
                yield self._sse(
                    {
                        "type": "phase",
                        "phase": "sandbox_fallback",
                        "fallback_to": "llm",
                        "reason": str(exc),
                    }
                )
                async for line in llm_fallback_factory():
                    yield line
                return
            yield self._sse(
                {
                    "type": "error",
                    "error": str(exc),
                    "error_code": getattr(exc, "error_code", "sandbox_unavailable"),
                }
            )
            yield self._sse({"type": "done"})
            return
        except Exception as exc:
            if decision.mode == "auto" and llm_fallback_factory is not None:
                yield self._sse(
                    {
                        "type": "phase",
                        "phase": "sandbox_fallback",
                        "fallback_to": "llm",
                        "reason": str(exc),
                    }
                )
                async for line in llm_fallback_factory():
                    yield line
                return
            yield self._sse(
                {
                    "type": "error",
                    "error": str(exc),
                    "error_code": "sandbox_session_error",
                }
            )
            yield self._sse({"type": "done"})
            return

        prompt = self._build_prompt(messages=messages, system_prompt=system_prompt)
        if not prompt:
            yield self._sse({"type": "error", "error": "No prompt content provided", "error_code": "invalid_request"})
            yield self._sse({"type": "done"})
            return

        def _extract_text_from_item_payload(payload: Any) -> str:
            if not isinstance(payload, dict):
                return ""
            content = payload.get("content")
            if not isinstance(content, list):
                return ""
            parts: List[str] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if str(part.get("type") or "").strip().lower() == "text":
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        parts.append(text)
            return "".join(parts)

        def _contains_artifact_markup(text: str) -> bool:
            return "<antartifact" in str(text or "").lower()

        try:
            sandbox_timeout_seconds = max(
                15,
                int(getattr(settings, "SANDBOX_AGENT_TIMEOUT_SECONDS", 90) or 90),
            )
            idle_timeout_seconds = max(
                10,
                int(getattr(settings, "SANDBOX_CHAT_STREAM_IDLE_TIMEOUT_SECONDS", 35) or 35),
            )
            writing_phase_emitted = False
            artifact_phase_emitted = False
            content_emitted = False
            source = sandbox_agent_service.iter_prompt_events(
                sandbox_session_id=sandbox_session_id,
                prompt=prompt,
                timeout_seconds=sandbox_timeout_seconds,
                chat_session_id=chat_session_id,
                business_profile_id=str(business_profile_id),
                workspace_domain=domain,
                task_id=str((context or {}).get("task_id") or "").strip() or None,
            )
            async for event in self._iter_events_with_idle_timeout(
                source=source,
                idle_timeout_seconds=idle_timeout_seconds,
            ):
                if not isinstance(event, dict):
                    continue
                event_type = str(event.get("type") or "").strip()
                data = event.get("data") if isinstance(event.get("data"), dict) else {}

                if event_type == "item.delta":
                    delta = str(data.get("delta") or event.get("delta") or "")
                    if delta:
                        if _contains_artifact_markup(delta) and not artifact_phase_emitted:
                            artifact_phase_emitted = True
                            yield self._sse({"type": "phase", "phase": "validating_artifact"})
                        elif not writing_phase_emitted:
                            writing_phase_emitted = True
                            yield self._sse({"type": "phase", "phase": "writing"})
                        content_emitted = True
                        yield self._sse({"type": "content", "content": delta})
                    continue

                if event_type == "item.completed":
                    item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                    completed_text = _extract_text_from_item_payload(item)
                    # sandbox_agent_service already streams incremental item.delta and then
                    # emits a synthesized item.completed with concatenated full text.
                    # Avoid duplicating output by only using item.completed when no deltas
                    # were emitted for this turn.
                    if completed_text and not content_emitted:
                        if _contains_artifact_markup(completed_text) and not artifact_phase_emitted:
                            artifact_phase_emitted = True
                            yield self._sse({"type": "phase", "phase": "validating_artifact"})
                        elif not writing_phase_emitted:
                            writing_phase_emitted = True
                            yield self._sse({"type": "phase", "phase": "writing"})
                        content_emitted = True
                        yield self._sse({"type": "content", "content": completed_text})
                    continue

                if event_type in {"artifact_start", "artifact_delta", "artifact_complete", "artifact_error"}:
                    if not artifact_phase_emitted:
                        artifact_phase_emitted = True
                        yield self._sse({"type": "phase", "phase": "validating_artifact"})
                    payload = {"type": event_type}
                    payload.update(data)
                    yield self._sse(payload)
                    continue

                if event_type == "phase":
                    phase_value = str(data.get("phase") or event.get("phase") or "").strip()
                    if phase_value:
                        yield self._sse({"type": "phase", "phase": phase_value})
                    continue

                if event_type in {"reasoning_delta", "reasoning_start", "reasoning_done"}:
                    payload = {"type": event_type}
                    if event_type == "reasoning_delta":
                        payload["reasoning"] = str(data.get("reasoning") or event.get("reasoning") or "")
                    yield self._sse(payload)
                    continue

                if event_type in {"tool_call_start", "tool_call_result", "tool_call_error"}:
                    payload = {"type": event_type}
                    payload.update(data)
                    if event_type == "tool_call_error":
                        payload["error"] = str(data.get("error") or "Tool call failed")
                    yield self._sse(payload)
                    continue

                if event_type == "agent_input_request":
                    payload = {"type": "agent_input_request"}
                    payload.update(data)
                    yield self._sse(payload)
                    continue

                if event_type == "agent_input_resolved":
                    payload = {"type": "agent_input_resolved"}
                    payload.update(data)
                    yield self._sse(payload)
                    continue

                if event_type == "error":
                    message = str(data.get("message") or event.get("error") or "Sandbox prompt failed")
                    if decision.mode == "auto" and llm_fallback_factory is not None:
                        yield self._sse(
                            {
                                "type": "phase",
                                "phase": "sandbox_fallback",
                                "fallback_to": "llm",
                                "reason": message,
                            }
                        )
                        async for line in llm_fallback_factory():
                            yield line
                        return
                    yield self._sse({"type": "error", "error": message, "error_code": "sandbox_prompt_failed"})
                    yield self._sse({"type": "done"})
                    return
        except Exception as exc:
            if decision.mode == "auto" and llm_fallback_factory is not None:
                yield self._sse(
                    {
                        "type": "phase",
                        "phase": "sandbox_fallback",
                        "fallback_to": "llm",
                        "reason": str(exc),
                    }
                )
                async for line in llm_fallback_factory():
                    yield line
                return
            yield self._sse({"type": "error", "error": str(exc), "error_code": "sandbox_stream_error"})
            yield self._sse({"type": "done"})
            return

        yield self._sse({"type": "phase", "phase": "finalizing"})
        yield self._sse({"type": "done"})


workspace_tool_runtime_orchestrator = WorkspaceToolRuntimeOrchestrator()
