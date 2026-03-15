from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, Iterable, List, Optional
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.engineering_ops import EngineeringSandboxSession
from app.models.task import BusinessProfile
from app.models.user import ProfileMember, User
from app.services.autumn import AutumnError
from app.services.credit_meter import (
    build_customer_data_from_user,
    calculate_agent_run_credits,
    calculate_agent_run_preflight_credits,
    check_credits_access,
    extract_run_domains,
    track_credits_usage,
)
from app.services.context_studio_artifacts import (
    extract_artifacts_from_text,
    normalize_chat_markdown_content,
    looks_like_html_style_fragment,
    serialize_artifact_block,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
    wrap_bare_html_as_artifact,
)
from app.services.growth_llm import get_growth_llm
from app.services.llm_runtime import redact_reasoning_text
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

logger = logging.getLogger(__name__)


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

    async def _assert_business_scope_access(
        self,
        *,
        db: AsyncSession,
        business_profile_id: UUID,
        current_user: Dict[str, Any],
    ) -> None:
        raw_user_id = str(current_user.get("id") or "").strip()
        try:
            user_id = UUID(raw_user_id)
        except Exception as exc:
            raise ValueError("Invalid authenticated user id") from exc

        profile_result = await db.execute(
            select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
        )
        profile_exists = profile_result.scalar_one_or_none()
        if inspect.isawaitable(profile_exists):
            profile_exists = await profile_exists
        if not profile_exists:
            raise LookupError("Business profile not found")

        superadmin_result = await db.execute(
            select(User.is_superadmin).where(User.id == user_id)
        )
        is_superadmin = superadmin_result.scalar_one_or_none()
        if inspect.isawaitable(is_superadmin):
            is_superadmin = await is_superadmin
        if bool(is_superadmin):
            return

        member_result = await db.execute(
            select(ProfileMember.id).where(
                ProfileMember.profile_id == business_profile_id,
                ProfileMember.user_id == user_id,
            )
        )
        member_row = member_result.scalar_one_or_none()
        if inspect.isawaitable(member_row):
            member_row = await member_row
        if not member_row:
            raise PermissionError("You do not have access to this business profile")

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
        # Strict no-fallback policy: do not preflight/recreate on every turn.
        # Reuse the persisted session immediately so chat stream startup latency
        # is not gated by an extra upstream round-trip.
        return str(mapping.sandbox_session_id or "")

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

    def _auto_mode_requires_sandbox(
        self,
        *,
        context: Optional[Dict[str, Any]],
        tool_intents: List[ToolIntent],
    ) -> bool:
        # Explicit tool intents mean we should use runtime/tool execution lane.
        if tool_intents:
            return True

        ctx = context or {}
        for key in (
            "sandbox_execution_intent",
            "sandboxExecutionIntent",
            "execution_intent",
            "executionIntent",
        ):
            if key in ctx:
                return bool(ctx.get(key))
        return False

    async def _check_credits_access(
        self,
        *,
        customer_id: str,
        current_user: Dict[str, Any],
        required_balance: int,
        customer_data: Optional[dict[str, str]] = None,
    ) -> tuple[bool, str | None]:
        payload_customer_data = customer_data or build_customer_data_from_user(current_user)
        return await check_credits_access(
            customer_id=customer_id,
            required_balance=required_balance,
            customer_data=payload_customer_data,
        )

    async def _track_credits_usage(
        self,
        *,
        customer_id: str,
        value: int,
        current_user: Dict[str, Any],
        customer_data: Optional[dict[str, str]] = None,
    ) -> None:
        payload_customer_data = customer_data or build_customer_data_from_user(current_user)
        await track_credits_usage(
            customer_id=customer_id,
            value=value,
            customer_data=payload_customer_data,
        )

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

    @staticmethod
    def _normalize_stream_text(value: Any) -> str:
        return " ".join(str(value or "").split())

    @staticmethod
    def _stream_structure_score(value: Any) -> int:
        text = str(value or "")
        line_breaks = text.count("\n")
        pipe_count = text.count("|")
        multi_space_runs = len(re.findall(r"\s{2,}", text))
        return line_breaks * 8 + pipe_count * 2 + multi_space_runs

    def _merge_stream_chunk(self, accumulated: str, chunk: str) -> tuple[str, str]:
        raw = str(chunk or "")
        if not raw:
            return accumulated, ""
        if not accumulated:
            return raw, raw
        if raw.startswith(accumulated):
            return raw, raw[len(accumulated) :]
        if accumulated.endswith(raw):
            return accumulated, ""

        normalized_accumulated = self._normalize_stream_text(accumulated)
        normalized_raw = self._normalize_stream_text(raw)
        if normalized_raw and normalized_raw == normalized_accumulated:
            # Same semantic text, different whitespace/newline formatting.
            # Preserve whichever payload has richer structure to avoid flattening
            # markdown/tables during mixed delta+snapshot streams.
            if self._stream_structure_score(raw) > self._stream_structure_score(accumulated):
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

        if len(raw) >= len(accumulated):
            full_match_idx = raw.rfind(accumulated)
            if full_match_idx >= 0:
                suffix = raw[full_match_idx + len(accumulated) :]
                if suffix:
                    return accumulated + suffix, suffix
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

    def _finalize_stream_content(self, content: str) -> tuple[str, List[Dict[str, Any]]]:
        raw_content = str(content or "")
        if not raw_content.strip():
            return "", []

        artifacts = extract_artifacts_from_text(raw_content)
        if not artifacts:
            wrapped_html = wrap_bare_html_as_artifact(
                raw_content,
                title="Generated artifact",
                preferred_type="text/html",
            )
            if wrapped_html:
                visible_text, html_artifact = wrapped_html
                artifacts = [html_artifact]
            else:
                visible_text = strip_artifact_markup_for_stream(raw_content).strip()
        else:
            visible_text = strip_artifact_markup_for_stream(raw_content).strip()

        if artifacts:
            visible_text = truncate_visible_at_first_angle_bracket(visible_text).strip()
            visible_text = strip_meta_lines(visible_text).strip()
            if looks_like_html_style_fragment(visible_text):
                visible_text = ""
        if visible_text:
            visible_text = normalize_chat_markdown_content(visible_text)

        artifact_blocks = "\n\n".join(serialize_artifact_block(artifact) for artifact in artifacts if artifact.get("content"))
        if artifact_blocks and visible_text:
            return f"{visible_text}\n\n{artifact_blocks}".strip(), artifacts
        if artifact_blocks:
            return artifact_blocks, artifacts
        return visible_text, artifacts

    async def _iter_direct_llm_events(
        self,
        *,
        prompt: str,
        system_prompt: Optional[str],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        llm = get_growth_llm()
        if not llm.is_configured():
            yield {
                "type": "error",
                "data": {"message": "LLM unavailable: HYBRIE provider is not configured."},
            }
            return

        reasoning_started = False
        text_stream_accumulated = ""

        try:
            async for chunk in llm.generate_stream(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=0.2,
                max_tokens=32_000,
            ):
                chunk_type = str((chunk or {}).get("type") or "").strip().lower()
                if chunk_type == "content":
                    raw_content = str(chunk.get("content") or "")
                    if not raw_content:
                        continue
                    if str(chunk.get("content_kind") or "").strip().lower() == "reasoning":
                        reasoning_delta = redact_reasoning_text(raw_content)
                        if not reasoning_delta:
                            continue
                        if not reasoning_started:
                            reasoning_started = True
                            yield {"type": "reasoning_start", "data": {}}
                        yield {"type": "reasoning_delta", "data": {"reasoning": reasoning_delta}}
                        continue

                    text_stream_accumulated, emit_delta = self._merge_stream_chunk(
                        text_stream_accumulated,
                        raw_content,
                    )
                    if not emit_delta:
                        continue
                    yield {
                        "type": "item.delta",
                        "data": {"item_id": "item-1", "delta": emit_delta},
                    }
                    continue

                if chunk_type == "error":
                    yield {
                        "type": "error",
                        "data": {"message": str(chunk.get("error") or "Direct LLM stream failed")},
                    }
                    return
        except Exception as exc:
            yield {"type": "error", "data": {"message": str(exc) or "Direct LLM stream failed"}}
            return

        if text_stream_accumulated:
            yield {
                "type": "item.completed",
                "data": {
                    "item": {
                        "item_id": "item-1",
                        "content": [{"type": "text", "text": text_stream_accumulated}],
                    }
                },
            }
        if reasoning_started:
            yield {"type": "reasoning_done", "data": {}}
        yield {"type": "turn.ended", "data": {}}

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
    ) -> AsyncGenerator[str, None]:
        decision = self.resolve_lane(domain=domain, context=context)
        if not decision.use_sandbox:
            yield self._sse(
                {
                    "type": "error",
                    "error": "Sandbox lane disabled.",
                    "error_code": "sandbox_disabled",
                }
            )
            yield self._sse({"type": "done"})
            return

        # Emit an immediate user-facing progress phase while preflight checks run.
        yield self._sse({"type": "phase", "phase": "analyzing"})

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

        should_use_sandbox_stream = decision.mode != "auto" or self._auto_mode_requires_sandbox(
            context=context,
            tool_intents=tool_intents,
        )

        if tool_intents:
            async for line in self._run_deterministic_tools(
                intents=tool_intents,
                actor_user_id=str(current_user.get("id") or ""),
            ):
                yield line

        business_profile_id = self._resolve_business_profile_id(context)
        if should_use_sandbox_stream and business_profile_id is None:
            yield self._sse(
                {
                    "type": "error",
                    "error": "sandbox lane requires context.business_profile_id",
                    "error_code": "sandbox_missing_business_profile",
                }
            )
            yield self._sse({"type": "done"})
            return

        if business_profile_id is not None:
            try:
                await self._assert_business_scope_access(
                    db=db,
                    business_profile_id=business_profile_id,
                    current_user=current_user,
                )
            except LookupError as exc:
                yield self._sse(
                    {
                        "type": "error",
                        "error": str(exc),
                        "error_code": "business_profile_not_found",
                    }
                )
                yield self._sse({"type": "done"})
                return
            except PermissionError as exc:
                yield self._sse(
                    {
                        "type": "error",
                        "error": str(exc),
                        "error_code": "forbidden",
                    }
                )
                yield self._sse({"type": "done"})
                return
            except ValueError as exc:
                yield self._sse(
                    {
                        "type": "error",
                        "error": str(exc),
                        "error_code": "invalid_request",
                    }
                )
                yield self._sse({"type": "done"})
                return

        user_id = UUID(str(current_user["id"]))
        chat_session_id = self._resolve_chat_session_id(context, domain=domain)
        workspace_path = self._resolve_workspace_path(context)
        customer_id = str(business_profile_id) if business_profile_id is not None else ""
        customer_data = build_customer_data_from_user(current_user)
        run_domains = extract_run_domains(primary_domain=domain, context=context)
        domain_count = max(len(run_domains), 1)
        known_tool_action_count = len(tool_intents)
        preflight_cost = calculate_agent_run_preflight_credits(
            tool_action_count=known_tool_action_count,
            domain_count=domain_count,
        )

        if customer_id:
            try:
                allowed, reason = await self._check_credits_access(
                    customer_id=customer_id,
                    current_user=current_user,
                    required_balance=preflight_cost.total_credits,
                    customer_data=customer_data,
                )
                if not allowed:
                    yield self._sse(
                        {
                            "type": "error",
                            "error": reason
                            or f"Credit limit reached for this billing plan (requires {preflight_cost.total_credits} credits to start run)",
                            "error_code": "billing_limit_reached",
                        }
                    )
                    yield self._sse({"type": "done"})
                    return
            except AutumnError as exc:
                logger.warning(
                    "Billing check failed; continuing without preflight enforcement customer_id=%s chat_session_id=%s: %s",
                    customer_id,
                    chat_session_id,
                    exc.message,
                )

        run_started_at = time.monotonic()
        deterministic_tool_action_count = len(tool_intents)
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

        try:
            sandbox_timeout_seconds = max(
                15,
                int(getattr(settings, "SANDBOX_AGENT_TIMEOUT_SECONDS", 90) or 90),
            )
            idle_timeout_seconds = int(
                getattr(settings, "SANDBOX_CHAT_STREAM_IDLE_TIMEOUT_SECONDS", 0) or 0
            )
            no_visible_output_timeout_seconds = max(
                15,
                int(
                    getattr(
                        settings,
                        "SANDBOX_CHAT_NO_VISIBLE_OUTPUT_TIMEOUT_SECONDS",
                        min(45, sandbox_timeout_seconds),
                    )
                    or min(45, sandbox_timeout_seconds)
                ),
            )
            content_emitted = False
            awaiting_agent_input = False
            reasoning_phase_emitted = False
            writing_phase_emitted = False
            artifact_phase_emitted = False
            finalizing_phase_emitted = False
            streamed_text_accumulated = ""
            runtime_tool_action_count = 0
            seen_tool_call_ids: set[str] = set()
            artifact_marker_window = ""
            artifact_event_seen = False
            fallback_used = False

            def _is_artifact_marker_pending(window: str) -> bool:
                marker = "<antartifact"
                sample = str(window or "").lower()
                if marker in sample:
                    return True
                lt_index = sample.rfind("<")
                if lt_index < 0:
                    return False
                tail = sample[lt_index:]
                return bool(tail) and marker.startswith(tail)

            if should_use_sandbox_stream:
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
                    yield self._sse(
                        {
                            "type": "error",
                            "error": str(exc),
                            "error_code": "sandbox_session_error",
                        }
                    )
                    yield self._sse({"type": "done"})
                    return

                source = sandbox_agent_service.iter_prompt_events(
                    sandbox_session_id=sandbox_session_id,
                    prompt=prompt,
                    timeout_seconds=sandbox_timeout_seconds,
                    chat_session_id=chat_session_id,
                    business_profile_id=str(business_profile_id),
                    workspace_domain=domain,
                    task_id=str((context or {}).get("task_id") or "").strip() or None,
                )
                active_source_kind = "sandbox"
                active_source_started_at = time.monotonic()
                if idle_timeout_seconds > 0:
                    active_source: AsyncGenerator[Dict[str, Any], None] = self._iter_events_with_idle_timeout(
                        source=source,
                        idle_timeout_seconds=idle_timeout_seconds,
                    )
                else:
                    active_source = source
            else:
                active_source_kind = "direct_llm"
                active_source_started_at = time.monotonic()
                active_source = self._iter_direct_llm_events(
                    prompt=prompt,
                    system_prompt=system_prompt,
                )

            while True:
                fallback_pending = False
                try:
                    async for event in active_source:
                        if not isinstance(event, dict):
                            continue
                        event_type = str(event.get("type") or "").strip()
                        data = event.get("data") if isinstance(event.get("data"), dict) else {}
                        no_visible_output_timed_out = (
                            active_source_kind == "sandbox"
                            and (not content_emitted)
                            and (not artifact_event_seen)
                            and (not awaiting_agent_input)
                            and (
                                time.monotonic() - active_source_started_at
                                >= no_visible_output_timeout_seconds
                            )
                        )

                        if event_type == "item.delta":
                            delta = str(data.get("delta") or event.get("delta") or "")
                            if delta:
                                streamed_text_accumulated, _ = self._merge_stream_chunk(
                                    streamed_text_accumulated,
                                    delta,
                                )
                                probe = f"{artifact_marker_window}{delta}".lower()
                                artifact_marker_window = probe[-256:]
                                if (not artifact_phase_emitted) and ("<antartifact" in probe):
                                    artifact_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "validating_artifact"})
                                marker_pending = _is_artifact_marker_pending(artifact_marker_window)
                                if (not artifact_phase_emitted) and (not writing_phase_emitted) and (not marker_pending):
                                    writing_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "writing"})
                                content_emitted = True
                                yield self._sse({"type": "content", "content": delta})
                            continue

                        if event_type == "item.completed":
                            item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                            completed_text = _extract_text_from_item_payload(item)
                            if completed_text:
                                if not content_emitted:
                                    if not writing_phase_emitted and not artifact_phase_emitted:
                                        writing_phase_emitted = True
                                        yield self._sse({"type": "phase", "phase": "writing"})
                                    content_emitted = True
                                    streamed_text_accumulated = completed_text
                                    yield self._sse({"type": "content", "content": completed_text})
                                else:
                                    normalized_completed = self._normalize_stream_text(completed_text)
                                    normalized_streamed = self._normalize_stream_text(streamed_text_accumulated)
                                    should_emit_snapshot = False
                                    if completed_text != streamed_text_accumulated:
                                        if normalized_completed and normalized_streamed:
                                            if normalized_completed == normalized_streamed:
                                                should_emit_snapshot = (
                                                    self._stream_structure_score(completed_text)
                                                    > self._stream_structure_score(streamed_text_accumulated)
                                                )
                                            else:
                                                should_emit_snapshot = True
                                        else:
                                            should_emit_snapshot = True

                                    if should_emit_snapshot:
                                        streamed_text_accumulated = completed_text
                                        yield self._sse({"type": "content", "content": completed_text})
                            continue

                        if event_type in {"artifact_start", "artifact_delta", "artifact_complete", "artifact_error"}:
                            artifact_event_seen = True
                            if not artifact_phase_emitted:
                                artifact_phase_emitted = True
                                yield self._sse({"type": "phase", "phase": "validating_artifact"})
                            payload = {"type": event_type}
                            payload.update(data)
                            yield self._sse(payload)
                            continue

                        if no_visible_output_timed_out:
                            if decision.mode == "auto" and (not fallback_used):
                                fallback_pending = True
                                fallback_used = True
                                logger.warning(
                                    "Sandbox stream produced no visible output after %ss; falling back to direct LLM stream.",
                                    no_visible_output_timeout_seconds,
                                )
                                break

                            yield self._sse(
                                {
                                    "type": "error",
                                    "error": (
                                        "Sandbox runtime did not produce visible output in time. "
                                        "Try again or switch runtime."
                                    ),
                                    "error_code": "sandbox_no_visible_output_timeout",
                                }
                            )
                            yield self._sse({"type": "done"})
                            return

                        if event_type == "phase":
                            phase_value = str(data.get("phase") or event.get("phase") or "").strip()
                            if phase_value:
                                normalized_phase = phase_value.strip().lower()
                                # Do not surface sandbox startup internals to chat UI.
                                if normalized_phase in {"preparing_runtime", "analyzing"}:
                                    continue
                                if normalized_phase == "reasoning":
                                    reasoning_phase_emitted = True
                                elif normalized_phase == "writing":
                                    writing_phase_emitted = True
                                elif normalized_phase == "validating_artifact":
                                    artifact_phase_emitted = True
                                elif normalized_phase == "finalizing":
                                    finalizing_phase_emitted = True
                                yield self._sse({"type": "phase", "phase": phase_value})
                            continue

                        if event_type in {"reasoning_delta", "reasoning_start", "reasoning_done"}:
                            if event_type == "reasoning_start":
                                if not reasoning_phase_emitted:
                                    reasoning_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "reasoning"})
                            payload = {"type": event_type}
                            if event_type == "reasoning_delta":
                                if not reasoning_phase_emitted:
                                    reasoning_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "reasoning"})
                                payload["reasoning"] = str(data.get("reasoning") or event.get("reasoning") or "")
                            yield self._sse(payload)
                            continue

                        if event_type in {"tool_call_start", "tool_call_result", "tool_call_error"}:
                            payload = {"type": event_type}
                            payload.update(data)
                            if event_type == "tool_call_start":
                                raw_call_id = str(data.get("tool_call_id") or data.get("toolCallId") or "").strip()
                                if raw_call_id:
                                    if raw_call_id not in seen_tool_call_ids:
                                        seen_tool_call_ids.add(raw_call_id)
                                        runtime_tool_action_count += 1
                                else:
                                    runtime_tool_action_count += 1
                            if event_type == "tool_call_error":
                                payload["error"] = str(data.get("error") or "Tool call failed")
                            yield self._sse(payload)
                            continue

                        if event_type == "agent_input_request":
                            awaiting_agent_input = True
                            payload = {"type": "agent_input_request"}
                            payload.update(data)
                            yield self._sse(payload)
                            continue

                        if event_type == "agent_input_resolved":
                            awaiting_agent_input = False
                            payload = {"type": "agent_input_resolved"}
                            payload.update(data)
                            yield self._sse(payload)
                            continue

                        if event_type == "error":
                            message = str(data.get("message") or event.get("error") or "Sandbox prompt failed")
                            if (
                                active_source_kind == "sandbox"
                                and decision.mode == "auto"
                                and (not fallback_used)
                                and (not content_emitted)
                                and (not awaiting_agent_input)
                            ):
                                fallback_pending = True
                                fallback_used = True
                                logger.warning(
                                    "Sandbox stream failed in auto mode; falling back to direct LLM stream: %s",
                                    message,
                                )
                                break

                            error_code = "sandbox_prompt_failed" if active_source_kind == "sandbox" else "llm_generation_failed"
                            yield self._sse({"type": "error", "error": message, "error_code": error_code})
                            yield self._sse({"type": "done"})
                            return
                except Exception as exc:
                    if (
                        active_source_kind == "sandbox"
                        and decision.mode == "auto"
                        and (not fallback_used)
                        and (not content_emitted)
                        and (not awaiting_agent_input)
                    ):
                        fallback_pending = True
                        fallback_used = True
                        logger.warning(
                            "Sandbox stream raised before content in auto mode; falling back to direct LLM stream: %s",
                            exc,
                        )
                    else:
                        error_code = "sandbox_stream_error" if active_source_kind == "sandbox" else "llm_stream_error"
                        yield self._sse({"type": "error", "error": str(exc), "error_code": error_code})
                        yield self._sse({"type": "done"})
                        return

                if (
                    active_source_kind == "sandbox"
                    and decision.mode == "auto"
                    and (not fallback_used)
                    and (not fallback_pending)
                    and (not content_emitted)
                    and (not awaiting_agent_input)
                ):
                    fallback_pending = True
                    fallback_used = True
                    logger.warning(
                        "Sandbox stream ended without content in auto mode; falling back to direct LLM stream."
                    )

                if fallback_pending:
                    active_source_kind = "direct_llm"
                    active_source_started_at = time.monotonic()
                    active_source = self._iter_direct_llm_events(
                        prompt=prompt,
                        system_prompt=system_prompt,
                    )
                    continue
                break
        except Exception as exc:
            yield self._sse({"type": "error", "error": str(exc), "error_code": "sandbox_stream_error"})
            yield self._sse({"type": "done"})
            return

        if not content_emitted and not awaiting_agent_input:
            error_code = "sandbox_no_content" if decision.mode == "force" else "llm_no_content"
            error_message = (
                "Sandbox turn ended without assistant response content."
                if error_code == "sandbox_no_content"
                else "LLM turn ended without assistant response content."
            )
            yield self._sse(
                {
                    "type": "error",
                    "error": error_message,
                    "error_code": error_code,
                }
            )
            yield self._sse({"type": "done"})
            return

        if content_emitted:
            final_content, recovered_artifacts = self._finalize_stream_content(streamed_text_accumulated)
            if recovered_artifacts and not artifact_event_seen:
                if not artifact_phase_emitted:
                    artifact_phase_emitted = True
                    yield self._sse({"type": "phase", "phase": "validating_artifact"})
                for artifact in recovered_artifacts:
                    artifact_payload = {
                        "id": artifact.get("id"),
                        "identifier": artifact.get("identifier") or artifact.get("id"),
                        "title": artifact.get("title") or "Generated artifact",
                        "type": artifact.get("type") or "text/markdown",
                        "content": artifact.get("content") or "",
                    }
                    yield self._sse({"type": "artifact_start", "artifact": {k: v for k, v in artifact_payload.items() if k != "content"}})
                    yield self._sse({"type": "artifact_complete", "artifact": artifact_payload})
            if final_content:
                yield self._sse(
                    {
                        "type": "item.completed",
                        "data": {
                            "item": {
                                "item_id": "item-final",
                                "content": [{"type": "text", "text": final_content}],
                            }
                        },
                    }
                )
            if not finalizing_phase_emitted:
                yield self._sse({"type": "phase", "phase": "finalizing"})
            run_duration_seconds = max(time.monotonic() - run_started_at, 0.0)
            total_tool_actions = deterministic_tool_action_count + runtime_tool_action_count
            run_cost = calculate_agent_run_credits(
                duration_seconds=run_duration_seconds,
                tool_action_count=total_tool_actions,
                domain_count=domain_count,
            )
            if customer_id:
                try:
                    await self._track_credits_usage(
                        customer_id=customer_id,
                        value=run_cost.total_credits,
                        current_user=current_user,
                        customer_data=customer_data,
                    )
                except AutumnError as exc:
                    logger.warning(
                        "Autumn credit track failed customer_id=%s chat_session_id=%s credits=%s: %s",
                        customer_id,
                        chat_session_id,
                        run_cost.total_credits,
                        exc.message,
                    )

        yield self._sse({"type": "done"})


workspace_tool_runtime_orchestrator = WorkspaceToolRuntimeOrchestrator()
