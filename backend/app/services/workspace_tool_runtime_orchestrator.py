from __future__ import annotations

import asyncio
import contextlib
import contextvars
import html
import inspect
import json
import logging
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, Iterable, List, Optional
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_session
from app.models.engineering_ops import (
    EngineeringIntegrationConfig,
    EngineeringOpsLink,
    EngineeringSandboxSession,
    LinearIssue,
)
from app.models.task import BusinessProfile, Task
from app.models.user import ProfileMember, User
from app.services.autumn import AutumnError
from app.services.autumn_customer_provisioning import is_autumn_not_configured_error
from app.services.credit_meter import (
    build_customer_data_from_user,
    calculate_agent_run_credits,
    calculate_agent_run_preflight_credits,
    check_credits_access,
    extract_run_domains,
    track_credits_usage,
)
from app.services.context_studio_artifacts import (
    GRID_ARTIFACT_TYPE,
    WORKBOOK_ARTIFACT_TYPE,
    artifact_is_valid,
    extract_artifacts_from_text,
    normalize_chat_markdown_content,
    looks_like_html_style_fragment,
    serialize_artifact_block,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
    wrap_bare_html_as_artifact,
)
from app.services.coding_runtime_client import CodingRuntimeClient, CodingRuntimeClientError
from app.services.adaptive_execution_chain import (
    AdaptiveContextGenerationError,
    generate_adaptive_context_block,
)
from app.services.coding_runtime_contract import (
    ChatMode,
    CodingRuntimeMessageRequest,
    CodingRuntimeSessionRequest,
)
from app.services.growth_llm import get_growth_llm
from app.services.llm_runtime import redact_reasoning_text
from app.services.code_runtime_service import CodeRuntimeUnavailableError, code_runtime_service
from app.services.adapter_control_plane import (
    ACTIVATION_STATUS_EXECUTED,
    ACTIVATION_STATUS_FAILED,
    ACTIVATION_STATUS_LOADED,
    AdapterSelectionRequest,
    LOCAL_RUNTIME_MODE,
    SCOPE_BUSINESS_PATTERN,
    SCOPE_SKILL_ADAPTATION,
)
from app.services.adapter_runtime_selector import record_runtime_activation, select_adapter
from app.services.adaptive_execution_runtime import (
    PLATFORM_MODEL_MODE_D2L_CHAIN,
    PLATFORM_MODEL_MODE_D2L_ONLY,
    PLATFORM_MODEL_MODE_LLM_DIRECT,
    adaptive_inference_overrides,
    selection_from_context,
    resolve_platform_model_mode,
)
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
from app.services.runtime_policy import RuntimePolicy, get_runtime_policy
from app.services.workspace_runtime_identity import (
    build_artifact_emitting_skill_runtime_contract,
    build_engineering_advisory_skill_runtime_contract,
)
from app.services.choreo_orchestrate.retry_hint import (
    RetryHint,
    diagnose_worker_failure,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LaneDecision:
    use_sandbox: bool
    mode: str
    sandbox_enabled: bool
    policy: RuntimePolicy | None = None


@dataclass(frozen=True)
class WorkspaceRepoContext:
    owner: str
    name: str
    full_name: str
    clone_path: str
    access_token: str
    integration_owner_user_id: UUID | None = None


def _uuid_or_none(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except Exception:
        return None


async def _rollback_safely(db: AsyncSession | None) -> None:
    if db is None:
        return
    with contextlib.suppress(Exception):
        await db.rollback()


async def _update_skill_execution_outcome_durable(
    db: AsyncSession | None,
    *,
    execution_id: Any,
    outcome: str,
    capability_keys: list[str] | None = None,
    invocation_id: UUID | None = None,
    execution_time_ms: int | None = None,
) -> None:
    execution_uuid = _uuid_or_none(execution_id)
    if execution_uuid is None:
        return

    from app.services.skill_feedback import update_skill_execution_outcome

    if db is not None:
        try:
            await update_skill_execution_outcome(
                db,
                execution_id=execution_uuid,
                outcome=outcome,
                capability_keys=capability_keys,
                invocation_id=invocation_id,
                execution_time_ms=execution_time_ms,
                commit=True,
            )
            return
        except Exception:
            logger.debug(
                "Failed to persist skill execution outcome for %s with request-scoped session",
                execution_uuid,
                exc_info=True,
            )
            await _rollback_safely(db)

    try:
        async with get_async_session() as fallback_db:
            await update_skill_execution_outcome(
                fallback_db,
                execution_id=execution_uuid,
                outcome=outcome,
                capability_keys=capability_keys,
                invocation_id=invocation_id,
                execution_time_ms=execution_time_ms,
                commit=True,
            )
    except Exception:
        logger.warning(
            "Failed to persist skill execution outcome for %s with fallback session",
            execution_uuid,
            exc_info=True,
        )


async def _bind_skill_execution_invocation_durable(
    db: AsyncSession | None,
    *,
    execution_id: Any,
    invocation_id: UUID,
    capability_keys: list[str] | None = None,
) -> None:
    execution_uuid = _uuid_or_none(execution_id)
    if execution_uuid is None:
        return

    from app.services.skill_feedback import bind_skill_execution_invocation

    if db is not None:
        try:
            await bind_skill_execution_invocation(
                db,
                execution_id=execution_uuid,
                invocation_id=invocation_id,
                capability_keys=capability_keys,
                commit=True,
            )
            return
        except Exception:
            logger.debug(
                "Failed to bind skill execution %s with request-scoped session",
                execution_uuid,
                exc_info=True,
            )
            await _rollback_safely(db)

    try:
        async with get_async_session() as fallback_db:
            await bind_skill_execution_invocation(
                fallback_db,
                execution_id=execution_uuid,
                invocation_id=invocation_id,
                capability_keys=capability_keys,
                commit=True,
            )
    except Exception:
        logger.warning(
            "Failed to bind skill execution %s with fallback session",
            execution_uuid,
            exc_info=True,
        )


def _active_skill_output_format(context: dict[str, Any] | None) -> str:
    active_skill = (context or {}).get("_active_skill")
    if not isinstance(active_skill, dict):
        return ""
    return str(active_skill.get("output_format") or "").strip().lower()


# Skills whose output is a self-contained widget or tool_intents block
# MUST NOT be wrapped in the foreground Choreo Supervisor / code-runtime
# pipeline. The supervisor expects Pi to write code/files, but these skills
# render their UI through the capability dispatch (`stimulir_console.*`,
# `growth.*`, etc.) — pushing them through code-runtime makes Pi fail with
# "no visible output" and starves the actual capability of execution.
#
# Matches `_OVERRIDABLE_OUTPUT_FORMATS` in `workspace_runtime_skill_override.py`.
_SKILL_OUTPUT_FORMATS_BYPASSING_CHOREO_SUPERVISOR = frozenset(
    {"inline_widget", "tool_intents"}
)


def _skill_bypasses_choreo_supervisor(context: dict[str, Any] | None) -> bool:
    """Return True when the matched skill should skip the foreground
    code-runtime supervisor plan entirely.

    The supervisor is correct for prompts that ask Pi to *do work in code*
    (write a script, transform a file, run a workbook). It's actively wrong
    for prompts whose matched skill produces a widget / form / tool_intent
    JSON — in that case the capability is the supported execution path,
    and the supervisor's choreo plan competes with it and starves it.
    """
    fmt = _active_skill_output_format(context)
    if not fmt:
        return False
    return fmt in _SKILL_OUTPUT_FORMATS_BYPASSING_CHOREO_SUPERVISOR


def _result_requires_confirmation(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("requiresConfirmation"):
        return True
    cards = result.get("cards")
    if not isinstance(cards, list):
        return False
    return any(
        isinstance(card, dict) and str(card.get("type") or "").strip() == "pending_confirmation"
        for card in cards
    )


async def _persist_stream_skill_terminal_outcome(
    db: AsyncSession | None,
    *,
    execution_id: UUID | None,
    active_skill_output_format: str,
    skill_activated: bool,
    content_emitted: bool,
    non_text_output_emitted: bool,
    execution_time_ms: int | None = None,
) -> str | None:
    if execution_id is None:
        return None

    if active_skill_output_format == "tool_intents":
        if skill_activated:
            return None
        await _update_skill_execution_outcome_durable(
            db,
            execution_id=execution_id,
            outcome="no_tool_intent",
            execution_time_ms=execution_time_ms,
        )
        return "no_tool_intent"

    if not content_emitted and not non_text_output_emitted:
        return None

    await _update_skill_execution_outcome_durable(
        db,
        execution_id=execution_id,
        outcome="completed",
        execution_time_ms=execution_time_ms,
    )
    return "completed"


async def _persist_post_stream_capability_result(
    db: AsyncSession | None,
    *,
    execution_id: UUID | None,
    capability_key: str,
    invocation: Any,
    result: dict[str, Any] | Any,
    execution_time_ms: int | None = None,
) -> str | None:
    if execution_id is None:
        return None

    invocation_id = getattr(invocation, "id", None)
    if _result_requires_confirmation(result) and invocation_id is not None:
        await _bind_skill_execution_invocation_durable(
            db,
            execution_id=execution_id,
            invocation_id=invocation_id,
            capability_keys=[capability_key],
        )
        return "pending_confirmation"

    tool_success = bool(result.get("success")) if isinstance(result, dict) else True
    await _update_skill_execution_outcome_durable(
        db,
        execution_id=execution_id,
        outcome="completed" if tool_success else "failed",
        capability_keys=[capability_key],
        invocation_id=invocation_id,
        execution_time_ms=execution_time_ms,
    )
    return "completed" if tool_success else "failed"


_GITHUB_REPO_URL_RE = re.compile(
    r"https?://github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<name>[A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?(?=$|[\s)\]>])",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s<>()\"']+", re.IGNORECASE)
_LINEAR_IDENTIFIER_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
_EMAIL_HEADER_LINE_RE = re.compile(r"^(to|cc|bcc|subject)\s*:\s*(.+)$", re.IGNORECASE)
_EMAIL_ADDRESS_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
_EMAIL_TEMPLATE_TAIL_LINE_RE = re.compile(
    r"^[\"',\s]*(formal_report|internal_update|client_deliverable|brief_summary)\s+"
    r"(gmail|stimulir)\s+(true|false)\b.*\btext/(html|plain)\b[\"',\s]*$",
    re.IGNORECASE,
)
_SEND_EMAIL_JSON_LEAK_PATTERNS = [
    re.compile(r"```(?:json)?\s*\{[\s\S]*?send_via_email[\s\S]*?\}\s*```", re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*(?:json)?\s*\{[\s\S]*?send_via_email[\s\S]*?\}\s*(?=\n|$)", re.IGNORECASE),
]
_SEND_EMAIL_FOLLOW_THROUGH_RE = re.compile(
    r"^(?:yes[,!\s]*)?"
    r"(?:"
    r"send(?:\s+(?:it|this|that|the\s+email|the\s+draft|now))?"
    r"|let(?:\s+us|'s)\s+send(?:\s+(?:it|this|that|the\s+email|the\s+draft))?"
    r"|go\s+ahead(?:\s+and)?(?:\s+send(?:\s+(?:it|this|that|the\s+email|the\s+draft))?)?"
    r"|looks?\s+good(?:\s*[,! ]*\s*send(?:\s+(?:it|this|that))?)?"
    r"|use\s+that"
    r"|ready\s+to\s+send"
    r"|ship\s+it"
    r")\b",
    re.IGNORECASE,
)
# v4 starts fresh repo sessions after Agent OS S3 import now preserves .git
# metadata and writes sanitized GitHub/Linear context into the VM.
_ENGINEERING_WORKSPACE_SESSION_SCHEMA_VERSION = "wsrepo-v4"
_ENGINEERING_SCRATCH_SESSION_SCHEMA_VERSION = "wsscratch-v1"
_WORKSPACE_QUERY_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "what",
    "need",
    "needs",
    "change",
    "changes",
    "open",
    "explain",
    "please",
    "stimulir",
    "console",
    "code",
    "runtime",
    "task",
    "issue",
    "ticket",
}


def _extract_workspace_query_terms(text: str) -> list[str]:
    normalized = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower())
    return [
        token
        for token in normalized.split()
        if len(token) >= 3 and token not in _WORKSPACE_QUERY_STOPWORDS
    ]


def _workspace_match_score(
    *,
    prompt: str,
    title: str,
    identifier: str = "",
    description: str = "",
    extras: Optional[list[str]] = None,
) -> int:
    prompt_lower = str(prompt or "").strip().lower()
    title_lower = str(title or "").strip().lower()
    identifier_lower = str(identifier or "").strip().lower()
    haystack = " ".join(
        part for part in [identifier_lower, title_lower, str(description or "").lower(), *(extras or [])] if part
    )
    score = 0
    if identifier_lower and identifier_lower in prompt_lower:
        score += 20
    if title_lower and title_lower in prompt_lower:
        score += 18
    for term in _extract_workspace_query_terms(prompt_lower):
        if term in haystack:
            score += 3 if len(term) >= 6 else 2
    if title_lower and prompt_lower.startswith(("open ", "show ", "inspect ")):
        title_tokens = [t for t in _extract_workspace_query_terms(title_lower) if t not in {"health"}]
        if title_tokens and all(token in prompt_lower for token in title_tokens[:3]):
            score += 6
    return score


def _growth_status_update_payload(
    capability_key: str,
    *,
    phase: str,
    args: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any] | None:
    safe_key = str(capability_key or "").strip()
    safe_phase = str(phase or "").strip().lower()
    safe_args = args or {}
    safe_result = result or {}
    safe_result_data = safe_result.get("data", {}) if isinstance(safe_result.get("data"), dict) else {}

    def _payload(
        label: str,
        detail: str,
        *,
        status_family: str,
        phase_name: str,
        worker_type: str | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "label": label,
            "detail": detail,
            "status_family": status_family,
            "phase": phase_name,
            "capability_key": safe_key,
        }
        if worker_type:
            payload["worker_type"] = worker_type
        if task_id:
            payload["task_id"] = task_id
        return payload

    if safe_phase == "start":
        if safe_key == "search_growth_signals":
            query = str(safe_args.get("query") or "").strip()
            return _payload(
                "Signal Analyst",
                f'Searching live demand signals for "{query}"' if query else "Scanning live demand signals",
                status_family="analysis",
                phase_name="running",
            )
        if safe_key == "list_growth_signals":
            return _payload("Signal Analyst", "Reviewing the recent demand-signal queue", status_family="analysis", phase_name="running")
        if safe_key == "get_growth_signal":
            return _payload("Signal Analyst", "Inspecting the selected growth signal", status_family="analysis", phase_name="running")
        if safe_key == "list_growth_leads":
            return _payload("Pipeline Operator", "Reviewing the current lead pipeline", status_family="pipeline", phase_name="running")
        if safe_key == "get_growth_lead":
            return _payload("Pipeline Operator", "Inspecting the selected lead", status_family="pipeline", phase_name="running")
        if safe_key == "qualify_growth_signal":
            return _payload("Pipeline Operator", "Promoting the signal into the lead pipeline", status_family="pipeline", phase_name="running")
        if safe_key == "dismiss_growth_signal":
            return _payload("Signal Analyst", "Clearing the signal from active review", status_family="analysis", phase_name="running")
        if safe_key in {"run_growth_radar", "run_growth_radar_search", "run_choreo_growth_radar", "run_choreo_growth_radar_search"}:
            return _payload(
                "Market Simulator",
                "Dispatching Demand Radar for fresh market evidence",
                status_family="worker",
                phase_name="queued",
                worker_type="Demand Radar",
            )
        if safe_key in {"run_growth_experiment", "run_choreo_growth_experiment"}:
            return _payload(
                "Experiment Runner",
                "Dispatching the experiment worker",
                status_family="worker",
                phase_name="queued",
                worker_type="Experiment Runner",
            )
        if safe_key in {"generate_growth_content_chain", "run_choreo_growth_content_chain"}:
            return _payload(
                "Content Skill Graph",
                "Dispatching the content-chain worker",
                status_family="worker",
                phase_name="queued",
                worker_type="Content Skill Graph",
            )
        if safe_key in {"run_growth_research", "run_choreo_growth_research"}:
            return _payload(
                "Research",
                "Dispatching Signal Research",
                status_family="worker",
                phase_name="queued",
                worker_type="Research",
            )
        return None

    if safe_phase == "result":
        if safe_key in {"search_growth_signals", "list_growth_signals"}:
            count = int(safe_result_data.get("count") or 0)
            return _payload("Evidence ready", f"Found {count} signal(s) to review", status_family="analysis", phase_name="completed")
        if safe_key == "list_growth_leads":
            count = int(safe_result_data.get("count") or 0)
            return _payload("Pipeline ready", f"Found {count} lead(s) in the current pipeline", status_family="pipeline", phase_name="completed")
        if safe_key == "get_growth_signal":
            return _payload("Evidence ready", "Loaded the signal details", status_family="analysis", phase_name="completed")
        if safe_key == "get_growth_lead":
            return _payload("Pipeline ready", "Loaded the lead details", status_family="pipeline", phase_name="completed")
        if safe_key == "qualify_growth_signal":
            lead = safe_result_data.get("lead") or {}
            lead_name = str(lead.get("name") or lead.get("company") or "the lead").strip()
            return _payload("Lead created", f"Qualified the signal and created {lead_name}", status_family="pipeline", phase_name="completed")
        if safe_key == "dismiss_growth_signal":
            return _payload("Signal dismissed", "Removed the signal from the active queue", status_family="analysis", phase_name="completed")
        if safe_key in {
            "run_growth_radar",
            "run_growth_radar_search",
            "run_growth_research",
            "run_growth_experiment",
            "generate_growth_content_chain",
            "run_choreo_growth_radar",
            "run_choreo_growth_radar_search",
            "run_choreo_growth_research",
            "run_choreo_growth_experiment",
            "run_choreo_growth_content_chain",
        }:
            worker_result = safe_result_data.get("result") or {}
            worker_message = str(worker_result.get("message") or "").strip()
            default_message = "Growth worker queued successfully"
            task_id = (
                str(worker_result.get("task_id") or "").strip()
                or next(
                    (
                        str(item).strip()
                        for item in (worker_result.get("task_ids") or [])
                        if str(item).strip()
                    ),
                    "",
                )
                or None
            )
            worker_type = (
                "Experiment Runner"
                if safe_key in {"run_growth_experiment", "run_choreo_growth_experiment"}
                else "Content Skill Graph"
                if safe_key in {"generate_growth_content_chain", "run_choreo_growth_content_chain"}
                else "Research"
                if safe_key in {"run_growth_research", "run_choreo_growth_research"}
                else "Demand Radar"
            )
            return _payload(
                "Worker queued",
                worker_message or default_message,
                status_family="worker",
                phase_name="queued",
                worker_type=worker_type,
                task_id=task_id,
            )
        return None

    if safe_phase == "error":
        if safe_key in {
            "run_growth_radar",
            "run_growth_radar_search",
            "run_growth_research",
            "run_growth_experiment",
            "generate_growth_content_chain",
            "run_choreo_growth_radar",
            "run_choreo_growth_radar_search",
            "run_choreo_growth_research",
            "run_choreo_growth_experiment",
            "run_choreo_growth_content_chain",
        }:
            return _payload(
                "Worker dispatch failed",
                str(error or "Growth worker execution failed").strip(),
                status_family="error",
                phase_name="failed",
                worker_type=(
                    "Experiment Runner"
                    if safe_key in {"run_growth_experiment", "run_choreo_growth_experiment"}
                    else "Content Skill Graph"
                    if safe_key in {"generate_growth_content_chain", "run_choreo_growth_content_chain"}
                    else "Research"
                    if safe_key in {"run_growth_research", "run_choreo_growth_research"}
                    else "Demand Radar"
                ),
            )
        if safe_key.startswith("list_growth_") or safe_key.startswith("get_growth_") or safe_key.endswith("_growth_signal"):
            return _payload(
                "Growth capability failed",
                str(error or "Growth capability execution failed").strip(),
                status_family="error",
                phase_name="failed",
            )
        return None

    return None


# ---------------------------------------------------------------------------
# StreamChunker — splits a linear token stream into typed prose/widget chunks
# ---------------------------------------------------------------------------
# Sits between the LLM delta stream and SSE emission. Detects blank-line +
# `<div style=` transitions to split prose from HTML widgets. Prose deltas
# stream immediately; widget HTML is buffered until balanced tags complete,
# then emitted as a single shot.
#
# Emits lightweight boundary events (chunk_start / chunk_end) alongside the
# normal `content` events so the frontend can build a typed chunk array
# without reparsing the full response string.
# ---------------------------------------------------------------------------

_WIDGET_OPEN_RE = re.compile(
    r"<(?:div|svg)\b[^>]*\bstyle\s*=", re.IGNORECASE
)


class StreamChunker:
    """Splits a linear content stream into typed prose / html_widget chunks."""

    def __init__(self, sse_fn):
        self._sse = sse_fn  # function to serialize an SSE event dict → str
        self._mode: str = "idle"  # idle | prose | widget | artifact | tool_call | tool_intent
        self._chunk_idx: int = 0
        self._buffer: str = ""
        self._widget_tag: str = "div"  # tag name of the current widget root

    # -- public API ----------------------------------------------------------

    def feed(self, delta: str) -> list[str]:
        """Accept a content delta. Return list of SSE event strings to yield."""
        if not delta:
            return []
        self._buffer += delta
        return self._drain()

    def flush(self) -> list[str]:
        """Flush remaining buffer at end of stream."""
        events: list[str] = []
        if self._mode in {"artifact", "tool_call", "tool_intent"}:
            # Artifact/tool-call/tool-intent markup is processed post-stream. Never leak it
            # as visible prose if the provider ends without a closing tag.
            self._buffer = ""
            return events
        if self._mode == "widget" and self._buffer.strip():
            # Widget never closed — emit what we have as widget content
            events.append(self._sse({"type": "content", "content": self._buffer.strip()}))
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
            self._buffer = ""
        elif self._buffer.strip():
            if self._mode == "idle":
                self._mode = "prose"
                events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
            events.append(self._sse({"type": "content", "content": self._buffer}))
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
            self._buffer = ""
        elif self._mode not in ("idle",):
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
        return events

    def clear_pending_buffer(self) -> None:
        """Discard any buffered tail when a completed snapshot replaces streamed text."""
        self._buffer = ""

    # -- internal ------------------------------------------------------------

    def _drain(self) -> list[str]:
        events: list[str] = []
        iterations = 0
        while self._buffer and iterations < 50:
            iterations += 1
            if self._mode == "idle":
                self._mode = "prose"
                events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))

            if self._mode == "prose":
                consumed = self._drain_prose(events)
                if not consumed:
                    break

            elif self._mode == "widget":
                consumed = self._drain_widget(events)
                if not consumed:
                    break

            elif self._mode == "artifact":
                consumed = self._drain_artifact(events)
                if not consumed:
                    break

            elif self._mode == "tool_call":
                consumed = self._drain_tool_call(events)
                if not consumed:
                    break

            elif self._mode == "tool_intent":
                consumed = self._drain_tool_intent(events)
                if not consumed:
                    break
        return events

    def _drain_prose(self, events: list[str]) -> bool:
        """Process buffer in prose mode. Returns True if progress was made."""
        # Check for artifact start: <antArtifact — must NOT leak into chat stream
        artifact_match = re.search(r"<antArtifact\b", self._buffer, re.IGNORECASE)
        if artifact_match:
            # Emit prose before the artifact tag
            prose = self._buffer[: artifact_match.start()]
            if prose.strip():
                events.append(self._sse({"type": "content", "content": prose}))
            # End prose chunk, switch to artifact mode (silently absorbs content)
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
            self._chunk_idx += 1
            self._mode = "artifact"
            self._buffer = self._buffer[artifact_match.start():]
            return True

        tool_call_match = re.search(r"<(?:minimax:)?tool_call\b|<invoke\b", self._buffer, re.IGNORECASE)
        if tool_call_match:
            prose = self._buffer[: tool_call_match.start()]
            if prose.strip():
                events.append(self._sse({"type": "content", "content": prose}))
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
            self._chunk_idx += 1
            self._mode = "tool_call"
            self._buffer = self._buffer[tool_call_match.start():]
            return True

        tool_intent_start = self._find_tool_intent_start(self._buffer)
        if tool_intent_start is not None:
            prose = self._buffer[:tool_intent_start]
            if prose.strip():
                events.append(self._sse({"type": "content", "content": prose}))
            events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
            self._chunk_idx += 1
            self._mode = "tool_intent"
            self._buffer = self._buffer[tool_intent_start:]
            return True

        # Look for widget start: blank line followed by <div style= or <svg style=
        match = re.search(r"\n\s*\n\s*(?=<(?:div|svg)\b)", self._buffer, re.IGNORECASE)
        if match:
            # Check that the tag after the blank line actually has style=
            after = self._buffer[match.end():]
            if _WIDGET_OPEN_RE.match(after):
                # Emit prose up to the blank line
                prose = self._buffer[: match.start()]
                if prose.strip():
                    events.append(self._sse({"type": "content", "content": prose}))
                # End prose chunk, start widget chunk
                events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
                self._chunk_idx += 1
                # Detect tag name for balanced matching
                tag_m = re.match(r"<(div|svg)\b", after, re.IGNORECASE)
                self._widget_tag = tag_m.group(1).lower() if tag_m else "div"
                events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "html_widget"}))
                self._mode = "widget"
                self._buffer = after  # drop the blank lines, keep from <div...
                return True

        # No widget or artifact transition found — emit safe prose
        # Hold back enough tail to detect partial artifact, widget, provider
        # tool-call, or JSON tool-intent blocks before they leak into visible prose.
        hold = 32
        safe = len(self._buffer) - hold
        if safe > 0:
            emit = self._buffer[:safe]
            self._buffer = self._buffer[safe:]
            events.append(self._sse({"type": "content", "content": emit}))
            return True
        return False  # need more data

    @classmethod
    def _find_tool_intent_start(cls, text: str) -> int | None:
        """Find a model-emitted tool_intents control block in a prose buffer."""
        sample = str(text or "")
        lowered = sample.lower()
        if "tool_intents" not in lowered and "<tool_intents" not in lowered:
            return None

        candidates: list[int] = []
        xml_index = lowered.find("<tool_intents")
        if xml_index >= 0:
            candidates.append(xml_index)

        for match in re.finditer(r"```(?:json)?\s*\{[\s\S]{0,4096}?\"tool_intents\"", sample, re.IGNORECASE):
            candidates.append(match.start())

        for match in re.finditer(r"(?m)^\s*(?:json\s*)?(\{\s*\"tool_intents\")", sample, re.IGNORECASE):
            candidates.append(match.start())

        intent_index = lowered.find('"tool_intents"')
        if intent_index >= 0:
            fence_index = lowered.rfind("```", 0, intent_index)
            if fence_index >= 0 and intent_index - fence_index <= 4096:
                candidates.append(fence_index)

            brace_index = lowered.rfind("{", 0, intent_index)
            if brace_index >= 0 and intent_index - brace_index <= 2048:
                prefix = sample[brace_index:intent_index]
                if re.match(r"\{\s*\"?$", prefix):
                    candidates.append(brace_index)

        return min(candidates) if candidates else None

    def _drain_widget(self, events: list[str]) -> bool:
        """Process buffer in widget mode. Returns True if progress was made."""
        end = self._find_balanced_close(self._buffer, self._widget_tag)
        if end <= 0:
            return False  # widget incomplete, wait for more tokens

        widget_html = self._buffer[:end].strip()
        remaining = self._buffer[end:]

        # Emit the complete widget as a single content event
        events.append(self._sse({"type": "content", "content": widget_html}))
        events.append(self._sse({"type": "chunk_end", "chunk_id": f"c-{self._chunk_idx}"}))
        self._chunk_idx += 1

        # Start new prose chunk
        self._mode = "prose"
        events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
        self._buffer = remaining
        return True

    def _drain_artifact(self, events: list[str]) -> bool:
        """Silently absorb artifact content — never emit to chat stream.

        Artifact markup (<antArtifact>...</antArtifact>) is processed
        post-stream by _finalize_stream_content. The chunker just needs
        to prevent it from leaking into visible prose chunks.
        """
        close_match = re.search(r"</antArtifact\s*>", self._buffer, re.IGNORECASE)
        if not close_match:
            return False  # artifact still incomplete, wait for more tokens

        # Artifact closed — discard everything up to and including the close tag
        remaining = self._buffer[close_match.end():]
        self._buffer = remaining

        # Resume prose mode
        self._mode = "prose"
        events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
        return True

    def _drain_tool_call(self, events: list[str]) -> bool:
        """Silently absorb provider tool-call markup.

        MiniMax can emit XML-ish `<minimax:tool_call><invoke ...>` blocks
        in the text stream. The post-stream interceptor parses and executes
        them; the chunker only prevents raw tags from rendering in chat.
        """
        close_match = re.search(r"</(?:minimax:)?tool_call\s*>", self._buffer, re.IGNORECASE)
        if close_match:
            self._buffer = self._buffer[close_match.end():]
            self._mode = "prose"
            events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
            return True

        invoke_matches = list(re.finditer(r"</invoke\s*>", self._buffer, re.IGNORECASE))
        if self._buffer.lstrip().lower().startswith("<invoke") and invoke_matches:
            self._buffer = self._buffer[invoke_matches[-1].end():]
            self._mode = "prose"
            events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
            return True

        return False

    def _drain_tool_intent(self, events: list[str]) -> bool:
        """Silently absorb JSON/XML tool-intent control blocks."""
        stripped = self._buffer.lstrip()
        lowered = stripped.lower()

        if lowered.startswith("<tool_intents"):
            close_match = re.search(r"</tool_intents\s*>", stripped, re.IGNORECASE)
            if not close_match:
                return False
            self._buffer = stripped[close_match.end():]
        elif lowered.startswith("```"):
            first_newline = stripped.find("\n")
            search_from = first_newline + 1 if first_newline >= 0 else 3
            close_index = stripped.find("```", search_from)
            if close_index < 0:
                return False
            self._buffer = stripped[close_index + 3 :]
        else:
            brace_index = stripped.find("{")
            if brace_index < 0:
                return False
            end_index = WorkspaceToolRuntimeOrchestrator._find_balanced_json_object_end(stripped, brace_index)
            if end_index is None:
                return False
            self._buffer = stripped[end_index:]

        self._mode = "prose"
        events.append(self._sse({"type": "chunk_start", "chunk_id": f"c-{self._chunk_idx}", "chunk_type": "prose"}))
        return True

    @staticmethod
    def _find_balanced_close(html: str, tag_name: str) -> int:
        """Find end index (after closing tag) of the outermost balanced tag."""
        open_re = re.compile(rf"<{tag_name}\b", re.IGNORECASE)
        close_re = re.compile(rf"</{tag_name}\s*>", re.IGNORECASE)
        depth = 0
        pos = 0
        while pos < len(html):
            next_open = open_re.search(html, pos)
            next_close = close_re.search(html, pos)
            if not next_close:
                return -1
            if next_open and next_open.start() < next_close.start():
                depth += 1
                pos = next_open.end()
            else:
                depth -= 1
                if depth <= 0:
                    return next_close.end()
                pos = next_close.end()
        return -1


# Per-turn reasoning-budget state. Open models (GLM-5, DeepSeek-V4) don't
# always honour ``thinking_token_budget`` upstream, so this is our safety
# net: once the cumulative reasoning text reaches the cap, we stop relaying
# further reasoning deltas to the UI (the model still emits them upstream
# until it finishes). Single ContextVar with a mutable dict — asyncio-task
# isolated, no cross-turn bleed. Reset via the token in ``stream_chat_turn``.
_REASONING_TURN_STATE: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "stimulir_reasoning_turn_state", default=None
)


def _reasoning_char_budget_for(effort: str) -> int:
    """Char budget ≈ tokens × 4 with 25 % overrun grace.

    Derived from the canonical ``REASONING_BUDGET_TOKENS`` map in the
    inference router so all three previously-drifting tables collapse into
    one source of truth.
    """
    from app.services.inference.router import REASONING_BUDGET_TOKENS

    tokens = REASONING_BUDGET_TOKENS.get(effort)
    if not tokens:
        return 0
    return int(tokens * 4 * 1.25)


class WorkspaceToolRuntimeOrchestrator:
    """Unified workspace runtime selector + sandbox stream normalizer."""

    def __init__(self) -> None:
        self.registry = ToolRuntimeRegistry()
        self.coding_runtime = CodingRuntimeClient()
        self.registry.register(AccountingToolAdapter(), "xero", "quickbooks", "freeagent", "free_agent")
        self.registry.register(NotionToolAdapter())
        self.registry.register(MailToolAdapter(), "mailcli")
        self.registry.register(BrowserToolAdapter())
        self.registry.register(DeveloperWorkerToolAdapter(), "developer")

    @staticmethod
    def _engineering_provider_status_recovery_tool_intents(user_message: str) -> list[dict[str, Any]]:
        text = " ".join(str(user_message or "").strip().lower().split())
        if not text:
            return []
        has_google_workspace_provider = bool(
            re.search(r"\bgoogle\s+(workspace|calendar|docs|sheets)\b|\bgmail\b", text)
        )
        if not has_google_workspace_provider:
            return []
        status_terms = (
            "status",
            "connected",
            "connection",
            "connect",
            "reconnect",
            "permission",
            "permissions",
            "scope",
            "scopes",
            "oauth",
            "auth",
            "ready",
        )
        if not any(term in text for term in status_terms):
            return []
        return [{"tool": "get_google_workspace_status", "operation": "query", "args": {}}]

    @staticmethod
    def _capability_result_summary_text(tool_key: str, result: dict[str, Any] | None) -> str:
        if not isinstance(result, dict):
            return ""
        explicit = str(result.get("message") or result.get("summary") or "").strip()
        if explicit:
            return explicit
        if tool_key != "get_google_workspace_status":
            return ""
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        state = str(status.get("status") or "").strip().lower()
        connected_email = str(status.get("connected_email") or "").strip()
        suffix = f" Connected as {connected_email}." if connected_email else ""
        if state == "ready" or bool(status.get("ready")):
            return f"Google Workspace is connected and ready.{suffix}"
        if state == "needs_reconnect":
            return f"Google Workspace is connected but needs reconnect or permission refresh.{suffix}"
        if state == "not_connected" or status:
            return "Google Workspace is not connected for this workspace."
        return ""

    @staticmethod
    def _active_tool_intent_skill(context: Optional[Dict[str, Any]]) -> dict[str, Any] | None:
        active_skill = (context or {}).get("_active_skill")
        if not isinstance(active_skill, dict):
            return None
        if str(active_skill.get("output_format") or "").strip().lower() != "tool_intents":
            return None
        return active_skill

    @staticmethod
    def _looks_like_unfinished_tool_intent_handoff(content: str) -> bool:
        text = " ".join(str(content or "").strip().split()).lower()
        if not text:
            return True
        generation_handoff_pattern = (
            r"\b(?:building|generating|creating)\s+(?:the\s+)?"
            r"(?:(?:\d+[-\s]?(?:month|year)|gbp|usd|eur|editable|stimulir|financial|model|workbook|forecast|projection)\s+){0,10}"
            r"(?:financial\s+model|model\s+workbook|workbook|forecast|projection)\b"
        )
        patterns = (
            r"\b(?:let me|i(?:'ll| will)|i can|i should|i need to|i must)\s+(?:now\s+)?(?:emit|produce|send|call|invoke|run|trigger|output|return|include|structure|construct|build)\s+(?:the\s+)?(?:json\s+)?(?:tool[_\s-]?intents?|tool|capability|workflow|control\s+block)\b",
            r"\b(?:let me|i(?:'ll| will)|i can|i should|i need to|i must)\s+(?:now\s+)?(?:include|put|place)\s+.+\b(?:in|as)\s+(?:the\s+)?(?:json\s+)?(?:tool[_\s-]?intents?|tool[_\s-]?intent|control\s+block)\b",
            r"\b(?:emit|produce|send|call|invoke|run|trigger|output|return|include|structure|construct|build)ing?\s+(?:the\s+)?(?:json\s+)?(?:tool[_\s-]?intents?|tool|capability|workflow|control\s+block)\s+(?:now|next|properly)?\b",
            r"\b(?:tool[_\s-]?intents?|capability|control\s+block)\s+(?:now|next)\b",
            r"\b(?:provided|contains|has)\s+.+\b(?:key|material|required)\s+(?:assumptions|inputs)\b.+\b(?:tool[_\s-]?intents?|capability|control\s+block)\b",
            r"\b(?:generating|creating|building)\s+(?:the\s+)?(?:artifact|workbook|report|packet)\s+(?:now|next)\b",
            generation_handoff_pattern,
        )
        return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)

    @staticmethod
    def _looks_like_financial_modeling_generation_handoff(content: str) -> bool:
        text = " ".join(str(content or "").strip().split()).lower()
        if not text:
            return False
        patterns = (
            r"\b(?:building|generating|creating)\s+(?:the\s+)?(?:(?:\d+[-\s]?(?:month|year)|gbp|usd|eur|editable|stimulir|financial|model|workbook|forecast|projection)\s+){0,10}(?:financial\s+model|model\s+workbook|workbook|forecast|projection)\b",
            r"\bworkbook\s+(?:will|would|is going to)\s+(?:include|contain|have)\b",
            r"\b(?:all|the)\s*\d+\s+sheets?\s+with\s+formulas\b",
        )
        return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)

    @staticmethod
    def _tool_intent_continuation_prompt(
        *,
        active_skill: dict[str, Any],
        latest_user_message: str,
        previous_assistant_draft: str,
        artifact_required: bool = False,
    ) -> str:
        skill_id = str(active_skill.get("skill_id") or active_skill.get("id") or "").strip()
        skill_name = str(active_skill.get("skill_name") or active_skill.get("name") or skill_id or "matched skill").strip()
        primary_capability = str(
            active_skill.get("primary_capability")
            or active_skill.get("primaryCapability")
            or ""
        ).strip()
        capability_hint = (
            f"\nPrimary capability declared by the skill schema: `{primary_capability}`."
            if primary_capability
            else ""
        )
        strict_contract = ""
        if skill_id == "financial_modeling" and artifact_required:
            strict_contract = (
                "\nThis Financial Modeling turn requires a workbook artifact. "
                "If the latest user message already contains sufficient modelling assumptions, you MUST output only a valid JSON object with `tool_intents` for the workbook capability. "
                "Do not answer with reasoning, a plan, or a prose summary. "
                "If the previous draft started a raw `<antArtifact>` workbook, discard that artifact draft and output the structured workbook capability intent instead. "
                "Ask one concise plain-text question only if material assumptions are actually missing."
            )
        return (
            "<tool_intent_turn_continuation>\n"
            f"The previous assistant stream for `{skill_name}` (`{skill_id}`) ended without a valid `tool_intents` control block."
            f"{capability_hint}\n"
            f"{strict_contract}\n"
            "Continue the same turn. Follow the active skill instructions and capability manifest.\n"
            "If the latest user request requires a capability/action/artifact and enough inputs are present, output ONLY a valid JSON object with `tool_intents`.\n"
            "If inputs are missing, output exactly one concise user-facing question in plain text.\n"
            "Do not describe that you will emit a tool intent. Do not mention this continuation instruction. Do not use code fences.\n"
            "\nLatest user message:\n"
            f"{latest_user_message.strip()}\n"
            "\nPrevious assistant draft, if any:\n"
            f"{previous_assistant_draft.strip() or '[empty]'}\n"
            "</tool_intent_turn_continuation>"
        )

    async def _collect_direct_llm_text(
        self,
        *,
        prompt: str,
        system_prompt: str | None,
    ) -> str:
        collected = ""
        reasoning_collected = ""
        async for event in self._iter_direct_llm_events(prompt=prompt, system_prompt=system_prompt):
            if not isinstance(event, dict):
                continue
            event_type = str(event.get("type") or "").strip()
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if event_type == "item.delta":
                delta = str(data.get("delta") or event.get("delta") or "")
                if delta:
                    collected, _ = self._merge_stream_chunk(collected, delta)
                continue
            if event_type == "item.completed":
                item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                completed_text = ""
                if isinstance(item, dict):
                    item_content = item.get("content")
                    if isinstance(item_content, list):
                        for part in item_content:
                            if isinstance(part, dict) and str(part.get("type") or "") == "text":
                                text = part.get("text")
                                if isinstance(text, str):
                                    completed_text += text
                if completed_text:
                    collected, _ = self._merge_stream_chunk(collected, completed_text)
                continue
            if event_type == "reasoning_delta":
                reasoning_delta = str(data.get("reasoning") or event.get("reasoning") or "")
                if reasoning_delta:
                    reasoning_collected, _ = self._merge_stream_chunk(reasoning_collected, reasoning_delta)
                continue
            if event_type == "error":
                message = str(data.get("message") or event.get("error") or "LLM continuation failed")
                raise RuntimeError(message)
        return (collected or reasoning_collected).strip()

    async def _recover_tool_intent_continuation(
        self,
        *,
        context: Optional[Dict[str, Any]],
        messages: list[dict[str, Any]] | None,
        system_prompt: str | None,
        previous_assistant_draft: str,
    ) -> tuple[list[dict[str, Any]], str]:
        active_skill = self._active_tool_intent_skill(context)
        if not active_skill:
            return [], ""
        artifact_required = bool(
            (context or {}).get("artifact_required")
            or (context or {}).get("artifactRequired")
            or (context or {}).get("require_artifact")
            or (context or {}).get("requireArtifact")
        )
        active_skill_id = str(active_skill.get("skill_id") or active_skill.get("id") or "").strip()
        raw_financial_modeling_artifact_draft = (
            active_skill_id == "financial_modeling"
            and "<antartifact" in str(previous_assistant_draft or "").lower()
        )
        should_force_financial_modeling_retry = (
            active_skill_id == "financial_modeling"
            and artifact_required
            and (
                not previous_assistant_draft.strip()
                or raw_financial_modeling_artifact_draft
                or self._looks_like_financial_modeling_generation_handoff(previous_assistant_draft)
            )
        )
        if (
            previous_assistant_draft.strip()
            and not should_force_financial_modeling_retry
            and not self._looks_like_unfinished_tool_intent_handoff(previous_assistant_draft)
        ):
            return [], ""

        latest_user = str(
            (context or {}).get("latestUserMessage")
            or (context or {}).get("latest_user_message")
            or self._latest_user_message(messages)
            or ""
        ).strip()
        continuation_prompt = self._tool_intent_continuation_prompt(
            active_skill=active_skill,
            latest_user_message=latest_user,
            previous_assistant_draft=previous_assistant_draft,
            artifact_required=artifact_required,
        )
        try:
            continuation_text = await self._collect_direct_llm_text(
                prompt=continuation_prompt,
                system_prompt=system_prompt,
            )
        except Exception:
            recovered = self._recover_empty_tool_intent_skill(
                active_skill=active_skill,
                latest_user_message=latest_user,
                messages=messages,
                artifact_required=artifact_required,
            )
            if recovered:
                return recovered, ""
            raise
        if not continuation_text:
            recovered = self._recover_empty_tool_intent_skill(
                active_skill=active_skill,
                latest_user_message=latest_user,
                messages=messages,
                artifact_required=artifact_required,
            )
            if recovered:
                return recovered, ""
            recovered = self._recover_financial_modeling_generation_handoff_tool_intent(
                active_skill=active_skill,
                latest_user_message=latest_user,
                previous_assistant_draft=previous_assistant_draft,
                continuation_text="",
                messages=messages,
            )
            if recovered:
                return recovered, ""
            return [], ""
        intents, _ = self._extract_stream_tool_intent_block(continuation_text)
        if intents:
            return intents, ""
        recovered = self._recover_skill_tool_intents(
            active_skill_id=str(active_skill.get("skill_id") or active_skill.get("id") or ""),
            content=continuation_text,
            messages=messages,
        )
        if recovered:
            return recovered, ""
        final_content, _ = self._finalize_stream_content(
            continuation_text,
            active_skill_id=str(active_skill.get("skill_id") or active_skill.get("id") or ""),
            prompt_context=latest_user,
        )
        recovered = self._recover_financial_modeling_generation_handoff_tool_intent(
            active_skill=active_skill,
            latest_user_message=latest_user,
            previous_assistant_draft=previous_assistant_draft,
            continuation_text=final_content,
            messages=messages,
        )
        if recovered:
            return recovered, ""
        return [], final_content.strip()

    def resolve_lane(self, *, domain: str, context: Optional[Dict[str, Any]]) -> LaneDecision:
        ctx = context or {}
        domain_key = str(domain or "").strip().lower()
        mode_context = str(
            ctx.get("mode_context") or ctx.get("modeContext") or "workspace"
        ).strip().lower() or "workspace"

        # Look up formal runtime policy
        policy = get_runtime_policy(domain_key, mode_context)

        default_enabled = False
        if domain_key == "engineering":
            default_enabled = bool(getattr(settings, "ENGINEERING_SANDBOX_CHAT_ENABLED", True))
        elif domain_key == "growth":
            default_enabled = bool(getattr(settings, "GROWTH_SANDBOX_CHAT_ENABLED", False))
        elif domain_key == "finance":
            default_enabled = bool(getattr(settings, "FINANCE_SANDBOX_CHAT_ENABLED", False))

        # Policy gate: if policy disallows sandbox, override settings
        if not policy.sandbox_allowed:
            default_enabled = False

        sandbox_enabled = bool(ctx.get("sandbox_enabled", default_enabled))

        # Hard gate: policy disallows sandbox regardless of caller request
        if not policy.sandbox_allowed:
            sandbox_enabled = False

        mode = str(ctx.get("sandbox_mode") or ("auto" if sandbox_enabled else "off")).strip().lower()
        if mode not in {"off", "auto", "force"}:
            mode = "auto" if sandbox_enabled else "off"
        if mode == "off":
            return LaneDecision(use_sandbox=False, mode=mode, sandbox_enabled=sandbox_enabled, policy=policy)
        return LaneDecision(use_sandbox=True, mode=mode, sandbox_enabled=sandbox_enabled, policy=policy)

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

    def _resolve_workspace_path(self, context: Optional[Dict[str, Any]], *, business_profile_id: Optional[UUID] = None) -> str:
        ctx = context or {}
        # Tenant-scoped workspace: /workspace/{bp_short_id} isolates business profiles.
        bp_id = business_profile_id or self._resolve_business_profile_id(ctx)
        tenant_root = ""
        if bp_id:
            bp_short = str(bp_id).replace("-", "")[:12]
            tenant_root = f"/workspace/{bp_short}"

        explicit = str(ctx.get("sandbox_workspace_path") or "").strip()
        if explicit:
            normalized = re.sub(r"/+", "/", explicit).rstrip("/") or "/workspace"
            # Older workspace cards can still send the shared mount root. Do not
            # allow that to bypass the tenant S3 prefix when business context is known.
            if normalized == "/workspace" and tenant_root:
                return tenant_root
            return normalized
        if tenant_root:
            return tenant_root
        return "/workspace"

    @staticmethod
    def _apply_workspace_repo_root_contract(
        system_prompt: Optional[str],
        *,
        workspace_path: str,
        repo_clone_path: Optional[str],
    ) -> Optional[str]:
        prompt = str(system_prompt or "").strip()
        repo_root = str(repo_clone_path or "").strip()
        tenant_root = str(workspace_path or "").strip() or "/workspace"
        if not repo_root:
            return prompt or system_prompt

        contract = (
            "<workspace_repo_mount>\n"
            "Authoritative filesystem contract for this coding session:\n"
            f"- Tenant workspace root: `{tenant_root}`\n"
            f"- Git repository root and current working directory: `{repo_root}`\n"
            f"- Treat `{repo_root}` as the repo root for git and file operations.\n"
            f"- Do NOT read from or write to `{tenant_root}` unless the user explicitly asks for the tenant root.\n"
            f"- Prefer repo-relative paths or absolute paths rooted at `{repo_root}`.\n"
            "</workspace_repo_mount>"
        )
        if not prompt:
            return contract
        return f"{prompt}\n\n{contract}"

    @staticmethod
    def _extract_github_repo_from_text(*texts: str) -> tuple[str, str] | None:
        for text in texts:
            sample = str(text or "").strip()
            if not sample:
                continue
            match = _GITHUB_REPO_URL_RE.search(sample)
            if not match:
                continue
            owner = str(match.group("owner") or "").strip()
            name = str(match.group("name") or "").strip()
            if owner and name:
                return owner, name
        return None

    async def _resolve_workspace_repo_context(
        self,
        *,
        db: AsyncSession,
        business_profile_id: UUID,
        current_user: Dict[str, Any],
        context: Optional[Dict[str, Any]],
        prompt: str,
        workspace_path: str,
    ) -> WorkspaceRepoContext | None:
        """Resolve the engineering repo strictly from the active task/ticket context."""
        ctx = context or {}
        repo_target = self._extract_github_repo_from_text(prompt)

        ordered_task_ids: list[UUID] = []
        raw_task_candidates: list[str] = []
        raw_primary_task_id = str(ctx.get("task_id") or ctx.get("taskId") or "").strip()
        if raw_primary_task_id:
            raw_task_candidates.append(raw_primary_task_id)
        raw_task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
        raw_task_candidates.extend(str(item).strip() for item in raw_task_ids if str(item).strip())
        pinned_tasks = ctx.get("pinned_tasks") if isinstance(ctx.get("pinned_tasks"), list) else []
        raw_task_candidates.extend(
            str(item.get("id") or "").strip()
            for item in pinned_tasks
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        )
        seen_task_ids: set[UUID] = set()
        for raw_task_candidate in raw_task_candidates:
            with contextlib.suppress(Exception):
                parsed_task_id = UUID(raw_task_candidate)
                if parsed_task_id in seen_task_ids:
                    continue
                seen_task_ids.add(parsed_task_id)
                ordered_task_ids.append(parsed_task_id)

        tasks_by_id: dict[UUID, Task] = {}
        if ordered_task_ids:
            task_result = await db.execute(
                select(Task).where(
                    Task.id.in_(ordered_task_ids),
                    Task.business_profile_id == business_profile_id,
                    Task.deleted_at.is_(None),
                )
            )
            tasks_by_id = {task.id: task for task in task_result.scalars().all()}
        ordered_tasks: list[Task] = [tasks_by_id[task_id] for task_id in ordered_task_ids if task_id in tasks_by_id]

        issue: LinearIssue | None = None
        prompt_identifiers = list(dict.fromkeys(match.group(0).upper() for match in _LINEAR_IDENTIFIER_RE.finditer(prompt)))
        for identifier in prompt_identifiers:
            issue_result = await db.execute(
                select(LinearIssue).where(
                    LinearIssue.business_profile_id == business_profile_id,
                    LinearIssue.identifier == identifier,
                )
            )
            issue = issue_result.scalar_one_or_none()
            if issue is not None:
                break

        from app.services.audit_mode import infer_task_audit_domain

        if issue is None:
            issue_result = await db.execute(
                select(LinearIssue)
                .where(LinearIssue.business_profile_id == business_profile_id)
                .order_by(LinearIssue.updated_at_remote.desc().nullslast(), LinearIssue.last_synced_at.desc())
                .limit(100)
            )
            best_issue: LinearIssue | None = None
            best_issue_score = 0
            for candidate_issue in issue_result.scalars().all():
                score = _workspace_match_score(
                    prompt=prompt,
                    title=str(candidate_issue.title or ""),
                    identifier=str(candidate_issue.identifier or ""),
                    description=str(candidate_issue.description or ""),
                    extras=[
                        str(candidate_issue.team_name or "").lower(),
                        str(candidate_issue.project_name or "").lower(),
                        str(candidate_issue.assignee_name or "").lower(),
                    ],
                )
                if score > best_issue_score:
                    best_issue = candidate_issue
                    best_issue_score = score
            if best_issue is not None and best_issue_score > 0:
                issue = best_issue

        if not ordered_tasks:
            task_result = await db.execute(
                select(Task)
                .where(
                    Task.business_profile_id == business_profile_id,
                    Task.deleted_at.is_(None),
                )
                .order_by(Task.created_at.desc())
                .limit(100)
            )
            best_task: Task | None = None
            best_task_score = 0
            for candidate_task in task_result.scalars().all():
                extracted = candidate_task.extracted_data if isinstance(candidate_task.extracted_data, dict) else {}
                if infer_task_audit_domain(candidate_task.task_type, extracted) != "engineering":
                    continue
                linear_meta = extracted.get("linear") if isinstance(extracted.get("linear"), dict) else {}
                score = _workspace_match_score(
                    prompt=prompt,
                    title=str(candidate_task.summary or ""),
                    identifier=str(linear_meta.get("identifier") or linear_meta.get("issue_id") or ""),
                    description=str(linear_meta.get("description") or extracted.get("description") or ""),
                    extras=[
                        str(candidate_task.status or "").lower(),
                        str(candidate_task.task_type or "").lower(),
                        str(extracted.get("external_url") or "").lower(),
                        str(linear_meta.get("url") or "").lower(),
                    ],
                )
                if score > best_task_score:
                    best_task = candidate_task
                    best_task_score = score
            if best_task is not None and best_task_score > 0:
                ordered_tasks = [best_task]

        github_links: list[EngineeringOpsLink] = []
        if ordered_tasks:
            link_result = await db.execute(
                select(EngineeringOpsLink).where(
                    EngineeringOpsLink.business_profile_id == business_profile_id,
                    EngineeringOpsLink.task_id.in_([task.id for task in ordered_tasks]),
                    EngineeringOpsLink.provider == "github",
                )
            )
            github_links = list(link_result.scalars().all())

        candidate_texts: list[str] = [prompt]
        for task in ordered_tasks:
            extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
            linear_meta = extracted.get("linear") if isinstance(extracted.get("linear"), dict) else {}
            candidate_texts.extend(
                [
                    str(task.summary or ""),
                    str(extracted.get("description") or ""),
                    str(extracted.get("external_url") or ""),
                    str(linear_meta.get("description") or ""),
                    str(linear_meta.get("url") or ""),
                ]
            )
        if issue is not None:
            candidate_texts.extend(
                [
                    str(issue.title or ""),
                    str(issue.description or ""),
                    str(issue.url or ""),
                ]
            )
        for link in github_links:
            candidate_texts.append(str(link.external_url or ""))
            if isinstance(link.link_metadata, dict):
                candidate_texts.extend(
                    [
                        str(link.link_metadata.get("repo") or ""),
                        str(link.link_metadata.get("repo_full_name") or ""),
                        str(link.link_metadata.get("url") or ""),
                    ]
                )
        for pinned_task in pinned_tasks:
            if not isinstance(pinned_task, dict):
                continue
            candidate_texts.extend(
                [
                    str(pinned_task.get("summary") or ""),
                    str(pinned_task.get("description") or ""),
                    str(pinned_task.get("reference") or ""),
                    str(pinned_task.get("external_url") or ""),
                    str(pinned_task.get("url") or ""),
                    str(pinned_task.get("repo") or ""),
                    str(pinned_task.get("repo_full_name") or ""),
                ]
            )

        repo_target = repo_target or self._extract_github_repo_from_text(*candidate_texts)
        if repo_target is None:
            return None

        owner, name = repo_target

        from app.services.capabilities_gateway import (
            _get_engineering_integration_config,
            _resolve_github_access_token,
        )

        config_row = await _get_engineering_integration_config(
            db=db,
            business_profile_id=business_profile_id,
            provider="github_mcp",
            current_user=current_user,
            repo_full_name=f"{owner}/{name}",
        )
        if config_row is None:
            return None
        access_token = await _resolve_github_access_token(config_row)
        clone_path = f"{workspace_path}/{name}"
        return WorkspaceRepoContext(
            owner=owner,
            name=name,
            full_name=f"{owner}/{name}",
            clone_path=clone_path,
            access_token=access_token,
            integration_owner_user_id=getattr(config_row, "owner_user_id", None),
        )

    @staticmethod
    def _resolve_chat_mode(context: Optional[Dict[str, Any]]) -> ChatMode:
        raw = str((context or {}).get("chat_mode") or (context or {}).get("chatMode") or "").strip().lower()
        if raw == "workspace":
            return "workspace"
        return "ops"

    def _runtime_selected_event(self, *, lane: str, label: str) -> str:
        payload = {
            "type": "runtime_selected",
            "runtime_lane": lane,
            "runtime_label": label,
            "data": {
                "runtime_lane": lane,
                "runtime_label": label,
            },
        }
        return self._sse(payload)

    @staticmethod
    def _context_flag(context: Optional[Dict[str, Any]], *keys: str) -> bool:
        ctx = context or {}
        for key in keys:
            value = ctx.get(key)
            if isinstance(value, bool):
                if value:
                    return True
                continue
            if str(value or "").strip().lower() in {"1", "true", "yes", "on"}:
                return True
        return False

    def _is_adaptive_execution_context(self, context: Optional[Dict[str, Any]]) -> bool:
        ctx = context or {}
        explicit_mode = str(
            ctx.get("platform_model_mode")
            or ctx.get("platformModelMode")
            or ctx.get("adaptive_execution_mode")
            or ctx.get("model_mode")
            or ""
        ).strip().lower()
        if explicit_mode in {PLATFORM_MODEL_MODE_D2L_ONLY, PLATFORM_MODEL_MODE_D2L_CHAIN}:
            return True
        if self._context_flag(ctx, "adaptive_execution", "no_fallback", "strict_no_fallback", "fail_closed"):
            return True
        if isinstance(ctx.get("_adaptive_execution"), dict):
            return True
        if str(ctx.get("runtime_mode") or "").strip().lower() == "local_gpu":
            return True
        return any(
            str(ctx.get(key) or "").strip()
            for key in (
                "adapter_id",
                "adapter_manifest_id",
                "activation_policy_id",
                "internalization_pack_id",
                "scope_type",
                "scope_key",
            )
        )

    @staticmethod
    def _resolve_adaptive_scope(
        context: Optional[Dict[str, Any]],
        *,
        active_skill_id: str,
        active_skill_version: str,
        business_profile_id: Optional[UUID],
    ) -> tuple[str, str]:
        ctx = context or {}
        scope_type = str(ctx.get("scope_type") or ctx.get("adaptive_scope_type") or "").strip()
        scope_key = str(ctx.get("scope_key") or ctx.get("adaptive_scope_key") or "").strip()
        if not scope_type and active_skill_id:
            scope_type = SCOPE_SKILL_ADAPTATION
        if not scope_type and business_profile_id:
            scope_type = SCOPE_BUSINESS_PATTERN
        if not scope_key and scope_type == SCOPE_SKILL_ADAPTATION and active_skill_id:
            scope_key = f"{active_skill_id}:{active_skill_version}" if active_skill_version else active_skill_id
        if not scope_key and scope_type == SCOPE_BUSINESS_PATTERN and business_profile_id:
            scope_key = str(business_profile_id)
        return scope_type, scope_key

    def _resolve_adaptive_base_model_id(self, context: Optional[Dict[str, Any]]) -> str:
        ctx = context or {}
        value = str(
            ctx.get("base_model_id")
            or ctx.get("adaptive_base_model_id")
            or ctx.get("model")
            or getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "")
            or ""
        ).strip()
        return value

    @staticmethod
    def _build_adaptive_request_scope(
        context: Optional[Dict[str, Any]],
        *,
        business_profile_id: UUID,
        domain: str,
        active_skill_id: str,
        active_skill_version: str,
        skill_execution_id: Optional[UUID],
        scope_type: str,
        scope_key: str,
        selection_query: str | None = None,
    ) -> Dict[str, Any]:
        ctx = context or {}
        scope: Dict[str, Any] = {
            "business_profile_id": str(business_profile_id),
            "ops_domain": str(domain or "").strip().lower(),
            "scope_type": scope_type,
            "scope_key": scope_key,
            "selection_query": str(
                selection_query
                or ctx.get("selection_query")
                or ctx.get("adaptive_selection_query")
                or ctx.get("user_prompt")
                or ctx.get("last_user_message")
                or ctx.get("prompt")
                or ""
            ).strip() or None,
            "surface_mode": str(ctx.get("surface_mode") or "").strip() or None,
            "thread_type": str(ctx.get("thread_type") or ctx.get("threadType") or "").strip() or None,
            "chat_mode": str(ctx.get("chat_mode") or ctx.get("chatMode") or "").strip() or None,
            "session_id": str(ctx.get("sessionId") or ctx.get("chat_session_id") or "").strip() or None,
            "skill_execution_id": str(skill_execution_id) if skill_execution_id else None,
        }
        if active_skill_id:
            scope["active_skill"] = {
                "skill_id": active_skill_id,
                "skill_version": active_skill_version or None,
            }
        return {key: value for key, value in scope.items() if value not in (None, "", {}, [])}

    @staticmethod
    def _selection_query_from_messages(messages: List[Dict[str, Any]]) -> str | None:
        for message in reversed(messages or []):
            if str(message.get("role") or "").lower() != "user":
                continue
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts = [
                    str(item.get("text") or "").strip()
                    for item in content
                    if isinstance(item, dict) and str(item.get("text") or "").strip()
                ]
                if parts:
                    return "\n".join(parts)
        return None

    @staticmethod
    def _build_adaptive_runtime_metadata(
        selection: Any,
        *,
        context: Optional[Dict[str, Any]],
        active_skill_id: str,
        active_skill_version: str,
    ) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        if isinstance(context, dict):
            for key in (
                "adaptive_execution",
                "no_fallback",
                "strict_no_fallback",
                "fail_closed",
                "scope_type",
                "scope_key",
                "base_model_id",
                "platform_model_mode",
            ):
                if key in context:
                    merged[key] = context.get(key)

        selection_metadata = selection.as_metadata() if selection else {}
        merged.update(selection_metadata)
        merged["adaptive_execution"] = True
        merged["no_fallback"] = True
        merged["strict_no_fallback"] = True
        merged["fail_closed"] = True
        merged["adaptive_execution_mode"] = resolve_platform_model_mode(context, selection)
        merged["platform_model_mode"] = resolve_platform_model_mode(context, selection)
        merged["execution_mode"] = WorkspaceToolRuntimeOrchestrator._selection_execution_mode(selection)
        merged["runtime_mode"] = str(selection.runtime_mode or "local_gpu").strip()
        preferred_peer_id = WorkspaceToolRuntimeOrchestrator._selection_preferred_peer_id(selection)
        if preferred_peer_id:
            merged["preferred_peer_id"] = preferred_peer_id
        merged["activation_policy_id"] = str(selection.policy_id) if getattr(selection, "policy_id", None) else None
        merged["adapter_manifest_id"] = str(selection.manifest_id) if getattr(selection, "manifest_id", None) else None
        merged["adapter_version"] = (
            ((selection.manifest or {}) if isinstance(selection.manifest, dict) else {}).get("adapter_version")
        )
        merged["internalization_pack_id"] = (
            ((selection.manifest or {}) if isinstance(selection.manifest, dict) else {}).get("internalization_pack_id")
        )
        merged["selection_mode"] = (
            ((selection.policy or {}) if isinstance(selection.policy, dict) else {}).get("selection_mode")
        )
        merged["base_skill_id"] = active_skill_id or merged.get("base_skill_id")
        merged["base_skill_version"] = active_skill_version or merged.get("base_skill_version")
        return {key: value for key, value in merged.items() if value is not None}

    @staticmethod
    def _selection_execution_mode(selection: Any) -> str:
        runtime_context = getattr(selection, "runtime_context", None) or {}
        if isinstance(runtime_context, dict):
            peer_execution = runtime_context.get("peer_execution")
            if isinstance(peer_execution, dict):
                execution_mode = str(peer_execution.get("execution_mode") or "").strip()
                if execution_mode:
                    return execution_mode
        return "local"

    @staticmethod
    def _selection_preferred_peer_id(selection: Any) -> str | None:
        runtime_context = getattr(selection, "runtime_context", None) or {}
        if isinstance(runtime_context, dict):
            peer_execution = runtime_context.get("peer_execution")
            if isinstance(peer_execution, dict):
                peer_id = str(peer_execution.get("peer_id") or "").strip()
                if peer_id:
                    return peer_id
        return None

    def _adaptive_lifecycle_event(
        self,
        *,
        phase: str,
        selection: Any,
        failure_code: Optional[str] = None,
        failure_detail: Optional[str] = None,
    ) -> str:
        payload = {
            "type": "adaptive_execution_lifecycle",
            "phase": phase,
            "adaptive_execution": True,
            "runtime_mode": getattr(selection, "runtime_mode", "local_gpu"),
            "business_profile_id": str(getattr(selection, "business_profile_id", "") or ""),
            "scope_type": getattr(selection, "scope_type", None),
            "scope_key": getattr(selection, "scope_key", None),
            "skill_id": getattr(selection, "skill_id", None),
            "skill_version": getattr(selection, "skill_version", None),
            "base_model_id": getattr(selection, "base_model_id", None),
            "adapter_id": getattr(selection, "adapter_id", None),
            "adapter_manifest_id": str(getattr(selection, "manifest_id", "") or "") or None,
            "activation_policy_id": str(getattr(selection, "policy_id", "") or "") or None,
            "failure_code": failure_code,
            "failure_detail": failure_detail,
        }
        return self._sse(payload)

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
    ) -> tuple[str, bool]:
        """Return (sandbox_session_id, is_new_session)."""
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
            upstream = await code_runtime_service.create_acp_opencode_session(
                server_id=server_id,
                cwd=workspace_path,
            )
            upstream_id = code_runtime_service._encode_acp_key(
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
            return str(mapping.sandbox_session_id), True

        mapping.last_used_at = datetime.utcnow()
        await db.commit()
        # Strict no-fallback policy: do not preflight/recreate on every turn.
        # Reuse the persisted session immediately so chat stream startup latency
        # is not gated by an extra upstream round-trip.
        return str(mapping.sandbox_session_id or ""), False

    async def _bootstrap_sandbox_workspace(
        self,
        *,
        db: AsyncSession,
        sandbox_session_id: str,
        user_id: UUID,
        business_profile_id: UUID,
        workspace_path: str,
        domain: str,
    ) -> None:
        """Provision tenant-scoped workspace: mkdir, MCP bootstrap, clone default repo."""
        from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files

        # 1. Ensure tenant workspace directory exists
        await code_runtime_service.ensure_workspace_exists(sandbox_session_id, workspace_path=workspace_path)

        # 2. Bootstrap MCP tools (GitHub, Linear tokens)
        try:
            await bootstrap_engineering_ops_mcp_files(
                db,
                business_profile_id=business_profile_id,
                sandbox_session_id=sandbox_session_id,
                owner_user_id=user_id,
            )
        except Exception as exc:
            logger.warning("sandbox workspace MCP bootstrap failed: %s", exc)

        # 3. Clone the default configured repo into tenant workspace
        try:
            result = await db.execute(
                select(EngineeringIntegrationConfig).where(
                    EngineeringIntegrationConfig.business_profile_id == business_profile_id,
                    EngineeringIntegrationConfig.provider == "github_mcp",
                    EngineeringIntegrationConfig.enabled.is_(True),
                )
            )
            config_row = result.scalar_one_or_none()
            if config_row and isinstance(config_row.config, dict):
                repos = config_row.config.get("repos") or []
                short_id = sandbox_session_id[-8:] if len(sandbox_session_id) > 8 else sandbox_session_id
                for repo in repos:
                    if not isinstance(repo, dict):
                        continue
                    owner = str(repo.get("owner") or "").strip()
                    name = str(repo.get("name") or "").strip()
                    if not owner or not name:
                        continue
                    clone_path = f"{workspace_path}/{name}-{short_id}"
                    await code_runtime_service.clone_repo_for_session(
                        sandbox_session_id,
                        owner=owner,
                        name=name,
                        clone_path=clone_path,
                    )
                    break  # Clone the first configured repo
        except Exception as exc:
            logger.warning("sandbox workspace repo clone failed: %s", exc)

    def _sse(self, payload: Dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    def _gate_reasoning_delta(self, delta: str) -> List[str]:
        """Apply the client-side reasoning budget cap.

        Returns a list of SSE frames to yield (zero, one, or two). The caller
        should yield each frame in order *instead of* emitting its own
        reasoning_delta. The cap state is per-turn, set at ``stream_chat_turn``
        entry and reset on the next turn.

        - Within budget: returns ``[reasoning_delta SSE]`` for this delta.
        - First time over budget: returns ``[reasoning_done SSE]`` and
          suppresses the delta — the UI ticker stops here.
        - Subsequently over budget: returns ``[]`` (silently drop).
        - Cap disabled (Low effort or no state): returns the delta as-is.

        Callers should additionally check :meth:`_should_cancel_upstream_for_budget`
        after each gate call to decide whether to break out of the upstream
        stream loop. Breaking the loop closes the httpx connection, which
        propagates a cancellation upstream — the model server actually stops
        generating, rather than us silently dropping its output.
        """
        delta_str = str(delta or "")
        if not delta_str:
            return []
        state = _REASONING_TURN_STATE.get()
        # No state (e.g. non-chat-turn callers) or cap disabled.
        if not state or state.get("cap", 0) <= 0:
            return [self._sse({"type": "reasoning_delta", "reasoning": delta_str})]
        if state.get("capped"):
            return []
        state["chars"] = int(state.get("chars", 0)) + len(delta_str)
        if state["chars"] < state["cap"]:
            return [self._sse({"type": "reasoning_delta", "reasoning": delta_str})]
        # Just crossed the cap.
        state["capped"] = True
        if state.get("done_emitted"):
            return []
        state["done_emitted"] = True
        return [
            self._sse({"type": "reasoning_delta", "reasoning": delta_str}),
            self._sse({"type": "reasoning_done", "reason": "client_budget_exceeded"}),
        ]

    def _should_cancel_upstream_for_budget(self, *, content_started: bool) -> bool:
        """Decide whether the caller should break out of an upstream stream
        because the reasoning budget was exceeded.

        Cancelling closes our httpx connection, which is propagated as
        cancellation to HybrIE → model server. The model actually stops
        generating tokens — no more wasted compute, no more waiting.

        We only cancel when **no visible content has started yet**. If content
        is already streaming, the user is mid-answer and aborting would lose
        the partial result. In that case we keep dropping reasoning deltas
        silently and let the content finish.
        """
        if content_started:
            return False
        state = _REASONING_TURN_STATE.get()
        if not state or not state.get("capped"):
            return False
        # Cancel-on-cap is opt-out via state.cancel_on_exceed (default True).
        return bool(state.get("cancel_on_exceed", True))

    @staticmethod
    def _is_widget_artifact_type(artifact_type: str | None) -> bool:
        normalized = str(artifact_type or "").strip().lower()
        return normalized in {
            "application/vnd.stimulir.widget+html",
            "application/vnd.stimulir.widget+svg",
            "text/html",
            "image/svg+xml",
        }

    def _emit_artifact_events(self, artifact_payload: Dict[str, Any]) -> List[str]:
        if self._is_widget_artifact_type(str(artifact_payload.get("type") or "")):
            return [
                self._sse({"type": "phase", "phase": "creating_artifact"}),
                self._sse({"type": "widget_block", "artifact": artifact_payload}),
            ]

        base = [{k: v for k, v in artifact_payload.items() if k != "content"}]
        return [
            self._sse({"type": "phase", "phase": "creating_artifact"}),
            self._sse({"type": "artifact_start", "artifact": base[0]}),
            self._sse({"type": "artifact_complete", "artifact": artifact_payload}),
        ]

    @staticmethod
    def _coerce_capability_artifact_payload(raw: Any) -> Dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        content = raw.get("content")
        if isinstance(content, (dict, list)):
            content = json.dumps(content, ensure_ascii=False)
        content_text = str(content or "").strip()
        artifact_type = str(raw.get("type") or raw.get("mimeType") or raw.get("mime_type") or "text/markdown").strip()
        identifier = str(raw.get("identifier") or raw.get("id") or "").strip()
        title = str(raw.get("title") or identifier or "Generated artifact").strip()
        if not content_text or not artifact_type:
            return None
        return {
            "id": str(raw.get("id") or identifier or "").strip() or identifier or title,
            "identifier": identifier or str(raw.get("id") or "").strip() or title,
            "title": title,
            "type": artifact_type,
            "content": content_text,
        }

    def _extract_capability_artifact_payloads(self, result: Any) -> List[Dict[str, Any]]:
        if not isinstance(result, dict):
            return []

        candidates: list[Any] = [
            result.get("artifactPayload"),
            result.get("artifact_payload"),
            result.get("artifact"),
            result.get("gridArtifact"),
            result.get("markdownArtifact"),
        ]
        data = result.get("data")
        if isinstance(data, dict):
            candidates.extend(
                [
                    data.get("artifactPayload"),
                    data.get("artifact_payload"),
                    data.get("artifact"),
                    data.get("gridArtifact"),
                    data.get("markdownArtifact"),
                ]
            )
        cards = result.get("cards") if isinstance(result.get("cards"), list) else []
        for card in cards:
            if not isinstance(card, dict):
                continue
            payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
            candidates.extend(
                [
                    payload.get("artifactPayload"),
                    payload.get("artifact_payload"),
                    payload.get("artifact"),
                    payload.get("gridArtifact"),
                    payload.get("markdownArtifact"),
                ]
            )

        artifacts: list[Dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for candidate in candidates:
            artifact = self._coerce_capability_artifact_payload(candidate)
            if not artifact:
                continue
            artifact = self._canonicalize_stream_artifact(artifact)
            key = (str(artifact.get("identifier") or artifact.get("id") or ""), str(artifact.get("type") or ""))
            if key in seen:
                continue
            seen.add(key)
            artifacts.append(artifact)
        return artifacts

    def _emit_capability_artifact_events(self, result: Any) -> List[str]:
        events: list[str] = []
        for artifact in self._extract_capability_artifact_payloads(result):
            events.extend(self._emit_artifact_events(artifact))
        return events

    @staticmethod
    def _serialize_valid_spreadsheet_payload(payload: dict[str, Any], artifact_type: str) -> str | None:
        if artifact_type == WORKBOOK_ARTIFACT_TYPE:
            payload = dict(payload)
            payload["type"] = WORKBOOK_ARTIFACT_TYPE
            workbook_id = str(payload.get("workbook_id") or payload.get("grid_id") or payload.get("id") or "workbook-artifact").strip()
            payload["workbook_id"] = workbook_id
            payload["grid_id"] = str(payload.get("grid_id") or workbook_id).strip() or workbook_id
            capabilities = payload.get("capabilities") if isinstance(payload.get("capabilities"), dict) else {}
            payload["capabilities"] = {"editable": True, "formulas": True, "sortable": False, "filterable": False, "export": True, **capabilities}
            model = payload.get("model")
            if isinstance(model, dict) and str(model.get("kind") or "").strip() == "workbook":
                payload["model"] = {**model, "kind": "sheet"}
        elif artifact_type == GRID_ARTIFACT_TYPE:
            payload = dict(payload)
            payload["type"] = GRID_ARTIFACT_TYPE
            grid_id = str(payload.get("grid_id") or payload.get("id") or "grid-artifact").strip()
            payload["grid_id"] = grid_id
            capabilities = payload.get("capabilities") if isinstance(payload.get("capabilities"), dict) else {}
            payload["capabilities"] = {"editable": True, **capabilities}
        else:
            return None

        payload["schema_version"] = str(payload.get("schema_version") or "1.0.0")
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        ok, _ = artifact_is_valid(artifact_type, content)
        return content if ok else None

    def _canonicalize_stream_artifact(
        self,
        artifact: Dict[str, Any],
        *,
        prompt_context: str = "",
    ) -> Dict[str, Any]:
        artifact_type = str(artifact.get("type") or "").strip()
        if artifact_type not in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE}:
            return artifact

        content = str(artifact.get("content") or "")
        ok, _ = artifact_is_valid(artifact_type, content)
        if ok:
            return artifact

        with contextlib.suppress(Exception):
            from app.services.grid_to_xlsx import parse_grid_artifact_payload

            parsed = parse_grid_artifact_payload(content)
            if isinstance(parsed, dict):
                serialized = self._serialize_valid_spreadsheet_payload(parsed, artifact_type)
                if serialized:
                    return {**artifact, "content": serialized}

        return artifact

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

    @staticmethod
    def _find_balanced_json_object_end(text: str, start_index: int) -> int | None:
        if start_index < 0 or start_index >= len(text) or text[start_index] != "{":
            return None

        depth = 0
        in_string = False
        escape = False

        for idx in range(start_index, len(text)):
            char = text[idx]

            if in_string:
                if escape:
                    escape = False
                    continue
                if char == "\\":
                    escape = True
                    continue
                if char == '"':
                    in_string = False
                continue

            if char == '"':
                in_string = True
                continue
            if char == "{":
                depth += 1
                continue
            if char == "}":
                depth -= 1
                if depth == 0:
                    return idx + 1

        return None

    @staticmethod
    def _coerce_minimax_tool_parameter(value: str) -> Any:
        text = html.unescape(str(value or "")).strip()
        if not text:
            return ""
        try:
            return json.loads(text)
        except Exception:
            return text

    @classmethod
    def _extract_minimax_tool_call_block(cls, text: str) -> tuple[list[dict[str, Any]], tuple[int, int] | None]:
        if not text or ("<invoke" not in text.lower() and "<minimax:tool_call" not in text.lower()):
            return [], None

        block_match = re.search(
            r"<(?:minimax:)?tool_call\b[^>]*>[\s\S]*?</(?:minimax:)?tool_call\s*>",
            text,
            re.IGNORECASE,
        )
        if block_match:
            block = block_match.group(0)
            span = block_match.span()
        else:
            invoke_matches = list(re.finditer(r"<invoke\b[^>]*>[\s\S]*?</invoke\s*>", text, re.IGNORECASE))
            if not invoke_matches:
                return [], None
            span = (invoke_matches[0].start(), invoke_matches[-1].end())
            block = text[span[0] : span[1]]

        intents: list[dict[str, Any]] = []
        for invoke_match in re.finditer(r"<invoke\b([^>]*)>([\s\S]*?)</invoke\s*>", block, re.IGNORECASE):
            attrs = invoke_match.group(1) or ""
            body = invoke_match.group(2) or ""
            name_match = re.search(r"\bname\s*=\s*(['\"])(.*?)\1", attrs, re.IGNORECASE)
            tool_name = html.unescape(name_match.group(2)).strip() if name_match else ""
            if not tool_name:
                continue
            args: dict[str, Any] = {}
            for param_match in re.finditer(
                r"<parameter\b([^>]*)>([\s\S]*?)</parameter\s*>",
                body,
                re.IGNORECASE,
            ):
                param_attrs = param_match.group(1) or ""
                param_name_match = re.search(r"\bname\s*=\s*(['\"])(.*?)\1", param_attrs, re.IGNORECASE)
                param_name = html.unescape(param_name_match.group(2)).strip() if param_name_match else ""
                if not param_name:
                    continue
                args[param_name] = cls._coerce_minimax_tool_parameter(param_match.group(2) or "")

            operation = "query" if re.match(r"^(query|list|get|search)_", tool_name, re.IGNORECASE) else "action"
            intents.append({"tool": tool_name, "operation": operation, "args": args})

        return intents, span if intents else None

    def _extract_stream_tool_intent_block(
        self,
        text: str,
    ) -> tuple[list[dict[str, Any]], tuple[int, int] | None]:
        minimax_intents, minimax_span = self._extract_minimax_tool_call_block(text)
        if minimax_intents:
            return minimax_intents, minimax_span

        if not text or '"tool_intents"' not in text:
            return [], None

        def _canonicalize_intent(raw_intent: dict[str, Any]) -> dict[str, Any] | None:
            tool_name = str(
                raw_intent.get("tool")
                or raw_intent.get("tool_name")
                or raw_intent.get("toolName")
                or raw_intent.get("name")
                or ""
            ).strip()
            if not tool_name:
                return None
            canonical_intent = dict(raw_intent)
            canonical_intent["tool"] = tool_name
            if canonical_intent.get("args") is None and isinstance(canonical_intent.get("arguments"), dict):
                canonical_intent["args"] = canonical_intent.get("arguments")
            return canonical_intent

        for idx, char in enumerate(text):
            if char != "{":
                continue

            end_index = self._find_balanced_json_object_end(text, idx)
            if end_index is None:
                continue

            candidate = text[idx:end_index]
            if '"tool_intents"' not in candidate:
                continue

            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue

            raw_intents = parsed.get("tool_intents") if isinstance(parsed, dict) else None
            if isinstance(raw_intents, list):
                normalized_intents = [
                    canonical
                    for intent in raw_intents
                    if isinstance(intent, dict)
                    for canonical in [_canonicalize_intent(intent)]
                    if canonical
                ]
                if normalized_intents:
                    return normalized_intents, (idx, end_index)

        return [], None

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
        source_label: str = "stream",
    ) -> AsyncGenerator[Dict[str, Any], None]:
        iterator = source.__aiter__()
        while True:
            try:
                event = await asyncio.wait_for(iterator.__anext__(), timeout=float(idle_timeout_seconds))
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError as exc:
                label = str(source_label or "stream").strip() or "stream"
                raise TimeoutError(f"No {label} activity for {idle_timeout_seconds}s") from exc
            yield event

    @staticmethod
    def _artifact_tool_intent_no_visible_output_timeout_seconds(context: Optional[Dict[str, Any]]) -> int:
        ctx = context or {}
        raw = (
            ctx.get("tool_intent_no_visible_output_timeout_seconds")
            or ctx.get("toolIntentNoVisibleOutputTimeoutSeconds")
            or getattr(settings, "TOOL_INTENT_DIRECT_NO_VISIBLE_OUTPUT_TIMEOUT_SECONDS", 15)
        )
        try:
            timeout = int(raw)
        except (TypeError, ValueError):
            timeout = 15
        return max(5, min(timeout, 60))

    @staticmethod
    def _should_cut_over_artifact_tool_intent_no_visible_output(
        *,
        context: Optional[Dict[str, Any]],
        active_source_kind: str,
    ) -> bool:
        if str(active_source_kind or "").strip() not in {"direct", "direct_llm"}:
            return False
        ctx = context or {}
        active_skill = ctx.get("_active_skill") if isinstance(ctx.get("_active_skill"), dict) else {}
        output_format = str(
            active_skill.get("output_format")
            or active_skill.get("outputFormat")
            or ctx.get("output_format")
            or ctx.get("outputFormat")
            or ""
        ).strip()
        if output_format != "tool_intents":
            return False
        return bool(
            ctx.get("artifact_required")
            or ctx.get("artifactRequired")
            or ctx.get("require_artifact")
            or ctx.get("requireArtifact")
        )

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

    @staticmethod
    def _strip_think_tags(content: str) -> tuple[str, str]:
        """Strip <think>...</think> blocks from content.

        Returns (visible_content, reasoning_content).
        M2.5 and similar models emit <think> tags inline in text content
        instead of using the provider's reasoning API.
        """
        import re
        think_pattern = re.compile(r'<think>(.*?)</think>', re.DOTALL)
        reasoning_parts: list[str] = []
        for match in think_pattern.finditer(content):
            reasoning_parts.append(match.group(1).strip())
        visible = think_pattern.sub('', content).strip()
        return visible, '\n'.join(reasoning_parts)

    @staticmethod
    def _strip_provider_tool_call_markup(content: str) -> str:
        text = str(content or "")
        if not text:
            return ""
        text = re.sub(
            r"<(?:minimax:)?tool_call\b[^>]*>[\s\S]*?</(?:minimax:)?tool_call\s*>",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(
            r"(?:<invoke\b[^>]*>[\s\S]*?</invoke\s*>\s*)+",
            "",
            text,
            flags=re.IGNORECASE,
        )
        lowered = text.lower()
        partial_starts = [
            lowered.rfind("<minimax:tool_call"),
            lowered.rfind("<tool_call"),
            lowered.rfind("<invoke"),
        ]
        last_partial = max(partial_starts)
        last_close = max(
            lowered.rfind("</minimax:tool_call>"),
            lowered.rfind("</tool_call>"),
            lowered.rfind("</invoke>"),
        )
        if last_partial != -1 and last_partial > last_close:
            text = text[:last_partial]
        return text

    @staticmethod
    def _render_html_preview_text(content: str) -> str:
        import re

        text = str(content or "")
        if not text.strip():
            return ""

        normalized = text
        normalized = re.sub(r"(?i)<br\s*/?>", "\n", normalized)
        normalized = re.sub(r"(?i)</p\s*>", "\n\n", normalized)
        normalized = re.sub(r"(?i)</div\s*>", "\n", normalized)
        normalized = re.sub(r"(?i)</li\s*>", "\n", normalized)
        normalized = re.sub(r"(?i)<li\b[^>]*>", "- ", normalized)
        normalized = re.sub(r"<[^>]+>", "", normalized)
        normalized = html.unescape(normalized)
        normalized = re.sub(r"\n{3,}", "\n\n", normalized)
        return normalized.strip()

    @staticmethod
    def _strip_send_email_preview_noise(content: str) -> str:
        text = strip_artifact_markup_for_stream(str(content or "")).strip()
        if not text:
            return ""
        for pattern in _SEND_EMAIL_JSON_LEAK_PATTERNS:
            text = pattern.sub("", text)
        text = text.strip()
        if not text:
            return ""
        if "<" in text and ">" in text:
            text = WorkspaceToolRuntimeOrchestrator._render_html_preview_text(text)
        lines = [
            line
            for line in text.splitlines()
            if not _EMAIL_TEMPLATE_TAIL_LINE_RE.match(line.strip())
        ]
        cleaned = "\n".join(lines).strip()
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip()

    @classmethod
    def _parse_send_email_preview(cls, content: str) -> dict[str, str]:
        cleaned = cls._strip_send_email_preview_noise(content)
        if not cleaned:
            return {"to_email": "", "cc": "", "bcc": "", "subject": "", "body": ""}

        headers: dict[str, str] = {}
        body_lines: list[str] = []
        saw_header = False
        body_started = False

        for raw_line in cleaned.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()
            header_match = _EMAIL_HEADER_LINE_RE.match(stripped)
            if not body_started and header_match:
                saw_header = True
                headers[header_match.group(1).lower()] = header_match.group(2).strip()
                continue
            if saw_header and not body_started and not stripped:
                body_started = True
                continue
            if saw_header and not body_started:
                body_started = True
            if body_started or not saw_header:
                body_lines.append(line)

        body = "\n".join(body_lines).strip()
        if not saw_header:
            body = cleaned

        return {
            "to_email": str(headers.get("to") or "").strip(),
            "cc": str(headers.get("cc") or "").strip(),
            "bcc": str(headers.get("bcc") or "").strip(),
            "subject": str(headers.get("subject") or "").strip(),
            "body": body,
        }

    @staticmethod
    def _extract_email_addresses(text: str) -> list[str]:
        seen: set[str] = set()
        emails: list[str] = []
        for match in _EMAIL_ADDRESS_RE.findall(str(text or "")):
            normalized = str(match or "").strip().strip(".,;:")
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            emails.append(normalized)
        return emails

    @staticmethod
    def _latest_user_message(messages: list[dict[str, Any]] | None = None) -> str:
        for message in reversed(messages or []):
            if not isinstance(message, dict):
                continue
            if str(message.get("role") or "").strip().lower() != "user":
                continue
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
        return ""

    @staticmethod
    def _latest_material_financial_model_user_message(messages: list[dict[str, Any]] | None = None) -> str:
        try:
            from app.services.financial_model_workbook import has_material_financial_model_assumptions
        except Exception:
            return ""
        for message in reversed(messages or []):
            if not isinstance(message, dict):
                continue
            if str(message.get("role") or "").strip().lower() != "user":
                continue
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            text = content.strip()
            if has_material_financial_model_assumptions(source_prompt=text):
                return text
        return ""

    @staticmethod
    def _extract_prompt_urls(text: str) -> list[str]:
        urls: list[str] = []
        seen: set[str] = set()
        for match in _URL_RE.findall(str(text or "")):
            normalized = str(match or "").strip().rstrip(".,;:!?)]}\"'")
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            urls.append(normalized)
        return urls

    @classmethod
    def _route_chat_growth_worker_to_choreo(cls, tool_key: str) -> str:
        """Keep chat skill output on Choreo even if an older prompt emits
        the direct Growth worker capability.

        Do not put these exact direct keys in the global gateway alias map:
        Choreo durable workers intentionally call the direct keys internally.
        """
        direct_to_choreo = {
            "run_growth_radar": "run_choreo_growth_radar",
            "run_growth_radar_search": "run_choreo_growth_radar_search",
            "run_growth_research": "run_choreo_growth_research",
            "generate_growth_content_chain": "run_choreo_growth_content_chain",
            "run_growth_experiment": "run_choreo_growth_experiment",
        }
        return direct_to_choreo.get(str(tool_key or "").strip(), tool_key)

    @classmethod
    def _repair_growth_content_chain_args(
        cls,
        *,
        tool_key: str,
        args: dict[str, Any],
        messages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if str(tool_key or "").strip() not in {"generate_growth_content_chain", "run_choreo_growth_content_chain"}:
            return args
        latest_user_prompt = cls._latest_user_message(messages)
        prompt_urls = cls._extract_prompt_urls(latest_user_prompt)
        if not prompt_urls:
            return args

        current_source_url = str(
            args.get("source_url")
            or args.get("sourceUrl")
            or ""
        ).strip()
        if current_source_url and current_source_url in latest_user_prompt:
            return args

        repaired = dict(args)
        repaired["source_url"] = prompt_urls[0]
        repaired.pop("sourceUrl", None)
        return repaired

    @staticmethod
    def _looks_like_send_email_follow_through(prompt: str) -> bool:
        normalized = re.sub(r"\s+", " ", str(prompt or "").strip())
        if not normalized or len(normalized) > 120:
            return False
        return bool(_SEND_EMAIL_FOLLOW_THROUGH_RE.match(normalized))

    @staticmethod
    def _looks_like_email_draft_body(body: str) -> bool:
        text = str(body or "").strip()
        if not text:
            return False
        if len(text) < 40:
            return False
        lowered = text.lower()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return False
        first = lines[0].lower()
        last = lines[-1].lower()
        if re.match(r"^(hi|hello|dear)\b", first):
            return True
        if re.match(r"^(best|kind regards|regards|thanks|thank you)\b", last):
            return True
        if "\n\n" in text and ("best" in lowered or "regards" in lowered or "thanks" in lowered):
            return True
        return False

    @classmethod
    def _recover_skill_tool_intents(
        cls,
        *,
        active_skill_id: str | None,
        content: str,
        messages: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        skill_id = str(active_skill_id or "").strip()
        if skill_id == "financial_modeling":
            return cls._recover_financial_modeling_declared_tool_intent(
                content=content,
                messages=messages,
            )

        if skill_id != "send_via_email":
            return []

        current = cls._parse_send_email_preview(content)
        latest_user_prompt = cls._latest_user_message(messages)
        follow_through = cls._looks_like_send_email_follow_through(latest_user_prompt)
        prompt_recipients = cls._extract_email_addresses("\n".join(filter(None, [latest_user_prompt, content])))
        current_has_headers = bool(
            str(current.get("to_email") or "").strip()
            or str(current.get("cc") or "").strip()
            or str(current.get("bcc") or "").strip()
            or str(current.get("subject") or "").strip()
        )
        current_has_draft_body = cls._looks_like_email_draft_body(current.get("body") or "")
        resolved = dict(current)
        if not current_has_draft_body and not current_has_headers:
            resolved["body"] = ""
        if not resolved.get("to_email") and prompt_recipients:
            resolved["to_email"] = ", ".join(prompt_recipients)

        for message in reversed(messages or []):
            if not isinstance(message, dict):
                continue
            if str(message.get("role") or "").strip().lower() != "assistant":
                continue
            raw_content = message.get("content")
            if not isinstance(raw_content, str) or not raw_content.strip():
                continue
            parsed = cls._parse_send_email_preview(raw_content)
            if not resolved.get("to_email") and parsed.get("to_email"):
                resolved["to_email"] = parsed["to_email"]
            if follow_through or current_has_draft_body or current_has_headers:
                if not resolved.get("cc") and parsed.get("cc"):
                    resolved["cc"] = parsed["cc"]
                if not resolved.get("bcc") and parsed.get("bcc"):
                    resolved["bcc"] = parsed["bcc"]
                if not resolved.get("subject") and parsed.get("subject"):
                    resolved["subject"] = parsed["subject"]
            if follow_through and not resolved.get("body") and parsed.get("body"):
                resolved["body"] = parsed["body"]
            if resolved.get("to_email") and (
                follow_through
                or current_has_draft_body
                or (resolved.get("subject") and resolved.get("body"))
            ):
                break

        to_email_values = cls._extract_email_addresses(str(resolved.get("to_email") or ""))
        cc_values = cls._extract_email_addresses(str(resolved.get("cc") or ""))
        bcc_values = cls._extract_email_addresses(str(resolved.get("bcc") or ""))
        to_email = ", ".join(to_email_values)
        body = str(resolved.get("body") or "").strip()
        if not to_email:
            return []

        subject = str(resolved.get("subject") or "").strip()
        args: dict[str, Any] = {"to_email": to_email}
        if cc_values:
            args["cc"] = ", ".join(cc_values)
        if bcc_values:
            args["bcc"] = ", ".join(bcc_values)
        if subject:
            args["subject"] = subject
        if body:
            args["body"] = body
        return [{"tool": "send_via_email", "args": args}]

    @classmethod
    def _recover_financial_modeling_declared_tool_intent(
        cls,
        *,
        content: str,
        messages: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Recover only when the model explicitly declared the skill tool it meant to emit.

        This is intentionally narrower than auto-dispatch: a matched skill alone is
        not enough. The streamed draft/reasoning must name both the `tool_intents`
        contract and the Financial Modeling Choreo capability.
        """
        text = " ".join(str(content or "").split())
        lowered = text.lower()
        if "tool_intents" not in lowered:
            return []
        if "run_choreo_financial_model_workbook" not in lowered:
            return []
        if not re.search(
            r"\b(?:need|must|should|will|would|going)\s+to\s+"
            r"(?:emit|output|return|include|construct|build|create)\b|"
            r"\b(?:now|next)\s+i(?:'ll| will)\s+"
            r"(?:emit|output|return|include|construct|build|create)\b",
            lowered,
            flags=re.IGNORECASE,
        ):
            return []

        latest_user_prompt = cls._latest_user_message(messages)
        prompt_text = " ".join(str(latest_user_prompt or "").split()).lower()
        if not re.search(r"\b(?:build|create|make|generate|produce)\b", prompt_text):
            return []
        if not re.search(r"\b(?:financial\s+model|model\s+workbook|workbook|projection|forecast)\b", prompt_text):
            return []

        return [
            {
                "tool": "run_choreo_financial_model_workbook",
                "args": {"sourcePromptRef": "latest_user_message"},
            }
        ]

    @classmethod
    def _recover_empty_tool_intent_skill(
        cls,
        *,
        active_skill: dict[str, Any] | None,
        latest_user_message: str,
        messages: list[dict[str, Any]] | None = None,
        artifact_required: bool = False,
    ) -> list[dict[str, Any]]:
        if not isinstance(active_skill, dict):
            return []
        skill_id = str(active_skill.get("skill_id") or active_skill.get("id") or "").strip()
        if skill_id == "financial_modeling":
            return cls._recover_financial_modeling_empty_tool_intent(
                active_skill=active_skill,
                latest_user_message=latest_user_message,
                messages=messages,
                artifact_required=artifact_required,
            )
        return []

    @classmethod
    def _recover_financial_modeling_empty_tool_intent(
        cls,
        *,
        active_skill: dict[str, Any],
        latest_user_message: str,
        messages: list[dict[str, Any]] | None = None,
        artifact_required: bool = False,
    ) -> list[dict[str, Any]]:
        """Recover an empty LLM turn through the skill-declared Choreo capability.

        This is intentionally stricter than generation-handoff recovery: an empty
        model turn has no text evidence, so we require the active skill schema to
        declare the exact Choreo workbook capability and the finance route to have
        already marked this turn as artifact-required.
        """
        if not artifact_required:
            return []

        primary_capability = str(
            active_skill.get("primary_capability")
            or active_skill.get("primaryCapability")
            or ""
        ).strip()
        if primary_capability != "run_choreo_financial_model_workbook":
            return []

        latest_user = str(latest_user_message or "").strip()
        try:
            from app.services.financial_model_workbook import has_material_financial_model_assumptions

            if not has_material_financial_model_assumptions(source_prompt=latest_user):
                material_user = cls._latest_material_financial_model_user_message(messages)
                if material_user:
                    latest_user = material_user
            if not has_material_financial_model_assumptions(source_prompt=latest_user):
                return []
        except Exception:
            return []

        prompt_lower = " ".join(latest_user.lower().split())
        if not re.search(r"\b(?:build|create|make|generate|produce|start fresh)\b", prompt_lower):
            return []
        if not re.search(r"\b(?:financial\s+model|model\s+workbook|workbook|projection|forecast)\b", prompt_lower):
            return []

        raw_args = (
            active_skill.get("primary_capability_args")
            if isinstance(active_skill.get("primary_capability_args"), dict)
            else active_skill.get("primaryCapabilityArgs")
        )
        args = dict(raw_args) if isinstance(raw_args, dict) else {}
        args.setdefault("sourcePromptRef", "latest_user_message")
        return [{"tool": primary_capability, "args": args}]

    @classmethod
    def _recover_financial_modeling_generation_handoff_tool_intent(
        cls,
        *,
        active_skill: dict[str, Any] | None,
        latest_user_message: str,
        previous_assistant_draft: str,
        continuation_text: str = "",
        messages: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Recover when the model committed to building but omitted the control block.

        This is narrower than schema auto-dispatch: it requires the active
        Financial Modeling skill, a workbook-generation handoff from the model,
        and material financial assumptions in the user prompt.
        """
        if not isinstance(active_skill, dict):
            return []
        skill_id = str(active_skill.get("skill_id") or active_skill.get("id") or "").strip()
        if skill_id != "financial_modeling":
            return []

        primary_capability = str(
            active_skill.get("primary_capability")
            or active_skill.get("primaryCapability")
            or ""
        ).strip()
        if primary_capability and primary_capability != "run_choreo_financial_model_workbook":
            return []

        handoff_text = str(continuation_text or "").strip() or str(previous_assistant_draft or "").strip()
        if not handoff_text:
            return []
        handoff_lower = handoff_text.lower()
        if "<antartifact" not in handoff_lower and not cls._looks_like_financial_modeling_generation_handoff(handoff_text):
            return []

        latest_user = str(latest_user_message or "").strip()
        try:
            from app.services.financial_model_workbook import has_material_financial_model_assumptions

            if not has_material_financial_model_assumptions(source_prompt=latest_user):
                material_user = cls._latest_material_financial_model_user_message(messages)
                if material_user:
                    latest_user = material_user
            if not has_material_financial_model_assumptions(source_prompt=latest_user):
                return []
        except Exception:
            return []

        prompt_lower = " ".join(latest_user.lower().split())
        if not re.search(r"\b(?:build|create|make|generate|produce|start fresh)\b", prompt_lower):
            return []
        if not re.search(r"\b(?:financial\s+model|model\s+workbook|workbook|projection|forecast)\b", prompt_lower):
            return []

        return [
            {
                "tool": "run_choreo_financial_model_workbook",
                "args": {"sourcePromptRef": "latest_user_message"},
            }
        ]

    @staticmethod
    def _log_tool_intent_diagnostics(
        *,
        skill_id: str | None,
        skill_name: str | None,
        lane: str,
        domain: str,
        stage: str,
        streamed_text_accumulated: str,
        content_emitted: bool,
        control_only_tool_intent: bool,
        continuation_tool_intents: list[dict[str, Any]],
        continuation_visible_content: str,
        artifact_required: bool,
        error_code: str | None = None,
    ) -> None:
        logger.info(
            "[skill-flow] tool_intent_diag skill=%s name=%s lane=%s domain=%s stage=%s content=%s control_only=%s continuation_intents=%d continuation_visible=%s streamed_chars=%d artifact_required=%s error_code=%s",
            skill_id or "?",
            skill_name or "?",
            lane,
            domain,
            stage,
            content_emitted,
            control_only_tool_intent,
            len(continuation_tool_intents or []),
            bool(str(continuation_visible_content or "").strip()),
            len(str(streamed_text_accumulated or "")),
            artifact_required,
            error_code or "",
        )

    def _finalize_stream_content(
        self,
        content: str,
        *,
        active_skill_id: str | None = None,
        prompt_context: str = "",
    ) -> tuple[str, List[Dict[str, Any]]]:
        raw_content = str(content or "")
        if not raw_content.strip():
            return "", []
        # Strip <think> tags — reasoning should not appear in visible content
        raw_content, _ = self._strip_think_tags(raw_content)
        raw_content = self._strip_provider_tool_call_markup(raw_content)
        if not raw_content.strip():
            return "", []

        artifacts = extract_artifacts_from_text(raw_content)
        # Filter out artifacts that contain sendPrompt — these are inline widgets, not document artifacts
        artifacts = [a for a in artifacts if "sendPrompt(" not in str(a.get("content") or "")]
        artifacts = [
            self._canonicalize_stream_artifact(artifact, prompt_context=prompt_context or raw_content)
            for artifact in artifacts
        ]
        if str(active_skill_id or "").strip() == "financial_modeling":
            # Financial Modeling workbooks must be produced through the
            # generate_financial_model_workbook capability. Raw model-emitted
            # artifacts skip the structured assumption contract and make the
            # flow look deterministic/canned, so suppress every artifact here.
            artifacts = []
        if not artifacts:
            # Skip artifact wrapping for interactive inline widgets (they have sendPrompt calls).
            # These render inline in the chat via the frontend's InlineHtmlWidget, not in the artifact pane.
            has_inline_widgets = "sendPrompt(" in raw_content
            if has_inline_widgets:
                visible_text = raw_content.strip()
            elif str(active_skill_id or "").strip() == "send_via_email":
                visible_text = self._render_html_preview_text(raw_content)
            else:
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
        model: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        llm = get_growth_llm()
        if not llm.is_configured():
            yield {
                "type": "error",
                "data": {"message": "LLM unavailable: HYBRIE provider is not configured."},
            }
            return

        # Thread the turn-scoped reasoning effort into metadata so the inference
        # router can map it to per-model thinking-mode controls.
        effective_metadata: Dict[str, Any] = dict(metadata or {})
        turn_state = _REASONING_TURN_STATE.get()
        if "reasoning_effort" not in effective_metadata and turn_state:
            effective_metadata["reasoning_effort"] = turn_state.get("effort")

        reasoning_started = False
        text_stream_accumulated = ""

        try:
            async for chunk in llm.generate_stream(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=0.2,
                max_tokens=32_000,
                model=model,
                metadata=effective_metadata,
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
                        # Single shared cap: the same _gate_reasoning_delta /
                        # _should_cancel_upstream_for_budget the other paths
                        # use. State lives in _REASONING_TURN_STATE.
                        gated_frames = self._gate_reasoning_delta(reasoning_delta)
                        budget_just_exceeded = False
                        for frame in gated_frames:
                            if not reasoning_started:
                                reasoning_started = True
                                yield {"type": "reasoning_start", "data": {}}
                            if '"reasoning_done"' in frame:
                                yield {"type": "reasoning_done", "data": {"reason": "client_budget_exceeded"}}
                                budget_just_exceeded = True
                            elif '"reasoning_delta"' in frame:
                                yield {"type": "reasoning_delta", "data": {"reasoning": reasoning_delta}}
                        if budget_just_exceeded and self._should_cancel_upstream_for_budget(
                            content_started=bool(text_stream_accumulated),
                        ):
                            yield {
                                "type": "error",
                                "data": {
                                    "message": (
                                        "Reasoning budget exceeded with no content emitted — "
                                        "stream aborted. Pick a higher effort level for tasks "
                                        "that need deeper reasoning."
                                    ),
                                    "reason": "reasoning_budget_exceeded",
                                },
                            }
                            break  # cancels upstream via gc/close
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

    @staticmethod
    def _coding_runtime_loaded_status(*, domain: str, coding_intent: str) -> tuple[str, str]:
        normalized_domain = str(domain or "").strip().lower()
        normalized_intent = str(coding_intent or "").strip().lower()

        if normalized_domain == "growth":
            if normalized_intent == "growth_analysis":
                return "Runtime Loaded", "Growth Analysis Runtime"
            return "Runtime Loaded", f"Growth Workspace Runtime + {normalized_intent or 'general'}"

        if normalized_domain == "engineering":
            return "Skill Loaded", f"Developer Worker Runtime + {normalized_intent or 'repo_orientation'}"

        return "Runtime Loaded", f"Workspace Runtime + {normalized_intent or 'general'}"

    @staticmethod
    def _engineering_choreo_plan_card(
        *,
        invocation_id: str,
        plan_id: str,
        summary: str,
    ) -> dict[str, Any]:
        return {
            "cardId": f"choreo-plan:{plan_id}",
            "type": "choreo_orchestrate_plan",
            "status": "in_progress",
            "title": summary[:120] or "Engineering Choreo supervisor",
            "subtitle": "Supervising live code-runtime stream",
            "payload": {
                "invocationId": invocation_id,
                "planId": plan_id,
                "appId": "choreo-orchestrate-plan",
                "viewPath": f"/choreo-orchestrate/plans/{plan_id}",
                "foregroundStream": True,
            },
        }

    async def _create_engineering_foreground_choreo_plan(
        self,
        *,
        db: AsyncSession,
        business_profile_id: UUID,
        session_id: str,
        prompt: str,
        system_prompt: Optional[str],
        context: Optional[Dict[str, Any]],
        current_user: Dict[str, Any],
        workspace_path: str,
    ) -> dict[str, str]:
        from app.services.choreo_orchestrate import build_engineering_task_plan
        from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

        latest_prompt = str((context or {}).get("latest_user_message") or (context or {}).get("latestUserMessage") or "").strip()
        task_prompt = latest_prompt or prompt
        plan_args = {
            "taskPrompt": task_prompt,
            "sourcePrompt": task_prompt,
            "systemPrompt": system_prompt or "",
            "summary": task_prompt[:120] or "Engineering coding task",
            "contextSnapshot": dict(context or {}),
            "developerSessionId": session_id,
            "chatSessionId": session_id,
            "workspacePath": workspace_path,
            "userId": str((current_user or {}).get("id") or "").strip(),
            "executionMode": "foreground_stream",
        }
        plan = build_engineering_task_plan(
            business_profile_id=business_profile_id,
            session_id=session_id,
            args=plan_args,
        )
        repo = ChoreoOrchestrateRepository()
        plan_id = await repo.create_plan(db, plan)
        await db.commit()
        return {
            "planId": str(plan_id),
            "summary": plan.summary or "Engineering Choreo supervisor",
            "sessionId": session_id,
        }

    async def _persist_engineering_foreground_handoff(
        self,
        *,
        db: AsyncSession,
        plan_id: str,
        session_id: str,
        target: str,
        status: str,
        summary: str,
        evidence: dict[str, Any] | None = None,
        attempt: int = 1,
        verdict: str | None = None,
        error_text: str | None = None,
    ) -> None:
        from app.services.choreo_orchestrate.handoff import Handoff, HandoffStatus, VerifierVerdict
        from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

        repo = ChoreoOrchestrateRepository()
        handoff = Handoff(
            session_id=session_id,
            target=target,
            attempt=attempt,
            status=HandoffStatus(status),
            summary=summary,
            evidence=dict(evidence or {}),
            verdict=VerifierVerdict(verdict) if verdict else None,
            error_text=error_text,
        )
        await repo.persist_handoff(db, UUID(plan_id), handoff)
        await repo.checkpoint_handoff_state(db, UUID(plan_id), handoff)
        await db.commit()

    async def _iter_coding_runtime_events(
        self,
        *,
        db: AsyncSession,
        prompt: str,
        system_prompt: Optional[str],
        domain: str,
        context: Optional[Dict[str, Any]],
        current_user: Dict[str, Any],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        chat_mode = self._resolve_chat_mode(context)
        business_profile_id = self._resolve_business_profile_id(context)
        if business_profile_id is None:
            yield {
                "type": "error",
                "data": {"message": "Workspace coding runtime requires a business_profile_id."},
            }
            return
        raw_user_id = str(current_user.get("id") or "").strip()
        if not raw_user_id:
            yield {
                "type": "error",
                "data": {"message": "Workspace coding runtime requires an authenticated user id."},
            }
            return

        session_id = self._resolve_chat_session_id(context, domain=domain)
        workspace_path = self._resolve_workspace_path(context)
        resume_checkpoint = (context or {}).get("resume_runtime_checkpoint")
        resume_checkpoint = resume_checkpoint if isinstance(resume_checkpoint, dict) else {}
        resume_runtime_session_id = str(
            (context or {}).get("resume_runtime_session_id")
            or (context or {}).get("resumeRuntimeSessionId")
            or resume_checkpoint.get("runtimeSessionId")
            or ""
        ).strip()
        resumed_repo_root = str(
            resume_checkpoint.get("repo_root")
            or resume_checkpoint.get("repoRoot")
            or resume_checkpoint.get("cwd")
            or ""
        ).strip()
        if resume_runtime_session_id:
            allowed_prefix = f"{session_id}:"
            if resume_runtime_session_id == session_id or resume_runtime_session_id.startswith(allowed_prefix):
                session_id = resume_runtime_session_id
        repo_context: WorkspaceRepoContext | None = None
        workspace_context_mode = "standard"
        linear_identifiers = list(dict.fromkeys(match.group(0).upper() for match in _LINEAR_IDENTIFIER_RE.finditer(prompt)))
        pinned_tasks_context: list[dict[str, str]] = []
        raw_pinned_tasks = (context or {}).get("pinned_tasks") if isinstance((context or {}).get("pinned_tasks"), list) else []
        for pinned_task in raw_pinned_tasks[:5]:
            if not isinstance(pinned_task, dict):
                continue
            pinned_tasks_context.append(
                {
                    "id": str(pinned_task.get("id") or ""),
                    "summary": str(pinned_task.get("summary") or ""),
                    "status": str(pinned_task.get("status") or ""),
                    "reference": str(pinned_task.get("reference") or ""),
                    "externalUrl": str(pinned_task.get("external_url") or pinned_task.get("url") or ""),
                }
            )
        if str(domain or "").strip().lower() == "engineering":
            needs_repo_resolution = not (
                resume_runtime_session_id
                and resumed_repo_root
                and session_id == resume_runtime_session_id
            )
            if needs_repo_resolution:
                try:
                    repo_context = await self._resolve_workspace_repo_context(
                        db=db,
                        business_profile_id=business_profile_id,
                        current_user=current_user,
                        context=context,
                        prompt=prompt,
                        workspace_path=workspace_path,
                    )
                except Exception as exc:
                    yield {
                        "type": "error",
                        "data": {"message": f"Workspace repo bootstrap failed: {exc}"},
                    }
                    return
                if repo_context is None:
                    workspace_context_mode = "scratch"
                    session_id = f"{session_id}:scratch:schema:{_ENGINEERING_SCRATCH_SESSION_SCHEMA_VERSION}"
                    yield {
                        "type": "status_update",
                        "data": {
                            "label": "Scratch Agent OS Workspace",
                            "detail": (
                                "No GitHub repository was resolved from the current task, ticket, or prompt. "
                                "Pi will run in a tenant-scoped scratch workspace."
                            )
                        },
                    }
                else:
                    workspace_context_mode = "repo"
                    repo_session_suffix = f"{repo_context.owner}--{repo_context.name}".replace("/", "--")
                    session_id = (
                        f"{session_id}:repo:{repo_session_suffix}:schema:{_ENGINEERING_WORKSPACE_SESSION_SCHEMA_VERSION}"
                    )
        permission_profile = str(
            (context or {}).get("sandbox_permission_profile")
            or (context or {}).get("sandboxPermissionProfile")
            or ""
        ).strip().lower()
        permission_mode = str(
            (context or {}).get("permission_mode")
            or (context or {}).get("permissionMode")
            or ("bypass" if permission_profile == "full" else "default" if permission_profile == "default" else "")
            or getattr(settings, "CODE_RUNTIME_DEFAULT_PERMISSION_MODE", "")
            or "prompt"
        ).strip() or "prompt"
        coding_intent = str((context or {}).get("coding_intent") or "").strip() or None
        repo_root = repo_context.clone_path if repo_context is not None else (resumed_repo_root or workspace_path)
        runtime_context_metadata = {
            "surfaceMode": str((context or {}).get("surface_mode") or "chat"),
            "threadType": str((context or {}).get("thread_type") or (context or {}).get("threadType") or ""),
            "tenantWorkspaceRoot": workspace_path,
            "repoRoot": repo_root,
            "workspaceMode": workspace_context_mode,
            "linearIdentifiers": linear_identifiers,
            "pinnedTasks": pinned_tasks_context,
        }
        if repo_context is not None:
            runtime_context_metadata["repo"] = {
                "provider": "github",
                "owner": repo_context.owner,
                "name": repo_context.name,
                "fullName": repo_context.full_name,
                "clonePath": repo_context.clone_path,
            }
        active_skill_meta = (context or {}).get("_active_skill")
        _domain_for_contract = str(domain or "").strip().lower()
        if isinstance(active_skill_meta, dict):
            if _domain_for_contract == "engineering":
                active_skill_contract = build_engineering_advisory_skill_runtime_contract(
                    active_skill_meta
                )
            elif _domain_for_contract in {"finance", "growth", "legal"}:
                # Pi needs an artifact-emission contract or it falls back to
                # writing files / running shell tools, which breaks grid +
                # workbook editing for these workspaces.
                active_skill_contract = build_artifact_emitting_skill_runtime_contract(
                    active_skill_meta,
                    domain=_domain_for_contract,
                )
            else:
                active_skill_contract = ""
        else:
            active_skill_contract = ""
        if active_skill_contract:
            runtime_context_metadata["activeSkill"] = {
                "id": str(active_skill_meta.get("skill_id") or active_skill_meta.get("id") or ""),
                "name": str(active_skill_meta.get("skill_name") or active_skill_meta.get("name") or ""),
                "outputFormat": str(active_skill_meta.get("output_format") or ""),
                "runtimeMode": "advisory_skill_response",
            }
        session_request = CodingRuntimeSessionRequest(
            session_id=session_id,
            chat_mode=chat_mode,
            ops_domain=str(domain or "").strip().lower() or "engineering",
            cwd=repo_root,
            user_id=raw_user_id,
            business_profile_id=str(business_profile_id),
            permission_mode=permission_mode,
            coding_intent=coding_intent,
            metadata=runtime_context_metadata,
        )
        effective_system_prompt = self._apply_workspace_repo_root_contract(
            system_prompt,
            workspace_path=workspace_path,
            repo_clone_path=repo_context.clone_path if repo_context is not None else (resumed_repo_root or None),
        )
        if active_skill_contract:
            effective_system_prompt = (
                f"{effective_system_prompt}\n\n{active_skill_contract}"
                if str(effective_system_prompt or "").strip()
                else active_skill_contract
            )
        message_request = CodingRuntimeMessageRequest(
            message=prompt,
            system_prompt=effective_system_prompt,
            metadata={
                "chatMode": chat_mode,
                "codingIntent": coding_intent,
                "opsDomain": str(domain or "").strip().lower() or "engineering",
                "tenantWorkspaceRoot": workspace_path,
                "repoRoot": repo_root,
                "workspaceMode": workspace_context_mode,
                "linearIdentifiers": linear_identifiers,
                "activeSkill": runtime_context_metadata.get("activeSkill"),
            },
        )

        try:
            session_reused = False
            try:
                session_metadata = await self.coding_runtime.get_session(session_id)
                session_reused = True
                existing_metadata = (
                    session_metadata.get("metadata") if isinstance(session_metadata, dict) else None
                )
                existing_cwd = (
                    str((existing_metadata or {}).get("cwd") or "").strip()
                    if isinstance(existing_metadata, dict)
                    else ""
                )
                if (
                    str(domain or "").strip().lower() == "engineering"
                    and existing_cwd
                    and repo_root
                    and existing_cwd != repo_root
                ):
                    logger.warning(
                        "Recreating code-runtime session %s because cwd drifted from %s to %s",
                        session_id,
                        existing_cwd,
                        repo_root,
                    )
                    await self.coding_runtime.delete_session(session_id)
                    await self.coding_runtime.create_session(session_request)
                    session_metadata = await self.coding_runtime.get_session(session_id)
                    session_reused = False
                    yield {
                        "type": "status_update",
                        "data": {
                            "label": "Workspace FS Repaired",
                            "detail": "Recreated code-runtime session with the tenant-scoped workspace root",
                            "status_family": "warning",
                        },
                    }
            except CodingRuntimeClientError as exc:
                if exc.status_code != 404:
                    raise
                await self.coding_runtime.create_session(session_request)
                session_metadata = await self.coding_runtime.get_session(session_id)
            if str(domain or "").strip().lower() == "engineering" and not session_reused:
                from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files

                await code_runtime_service.ensure_workspace_exists(session_id, workspace_path=workspace_path)
                try:
                    await bootstrap_engineering_ops_mcp_files(
                        db,
                        business_profile_id=business_profile_id,
                        sandbox_session_id=session_id,
                        owner_user_id=repo_context.integration_owner_user_id if repo_context is not None else UUID(raw_user_id),
                    )
                except Exception as exc:
                    logger.warning("coding runtime MCP bootstrap failed for %s: %s", session_id, exc)
                if repo_context is not None:
                    try:
                        clone_result = await code_runtime_service.clone_repo_for_session(
                            session_id,
                            owner=repo_context.owner,
                            name=repo_context.name,
                            clone_path=repo_context.clone_path,
                            access_token=repo_context.access_token,
                        )
                    except Exception as exc:
                        yield {
                            "type": "error",
                            "data": {
                                "message": (
                                    "Workspace repo bootstrap failed: could not import the GitHub repo "
                                    f"into the Agent OS session workspace ({exc})"
                                )
                            },
                        }
                        return
                    yield {
                        "type": "status_update",
                        "data": {
                            "label": "Workspace FS Ready",
                            "detail": (
                                "Agent OS workspace import completed"
                                if clone_result.get("importedToWorkspaceFs")
                                else "Repo clone completed without workspace import metadata"
                            ),
                        },
                    }
            status_label, status_detail = self._coding_runtime_loaded_status(
                domain=domain,
                coding_intent=coding_intent,
            )
            yield {
                "type": "status_update",
                "data": {
                    "label": status_label,
                    "detail": status_detail,
                },
            }
            yield {
                "type": "runtime_checkpoint",
                "data": {
                    "checkpoint": {
                        "status": "session_ready",
                        "session_id": session_id,
                        "chat_mode": chat_mode,
                        "ops_domain": str(domain or "").strip().lower() or "engineering",
                        "cwd": repo_context.clone_path if repo_context is not None else (resumed_repo_root or workspace_path),
                        "repo_root": repo_context.clone_path if repo_context is not None else (resumed_repo_root or workspace_path),
                        "permission_mode": permission_mode,
                        "session_reused": session_reused,
                    }
                },
            }
            def _event_visible_text(event: dict[str, Any]) -> str:
                event_type = str((event or {}).get("type") or "").strip()
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                if event_type == "item.delta":
                    content_type = str(
                        data.get("content_type")
                        or data.get("contentType")
                        or event.get("content_type")
                        or event.get("contentType")
                        or ""
                    ).strip().lower()
                    if content_type == "reasoning":
                        return ""
                    return str(data.get("delta") or event.get("delta") or "")
                if event_type == "item.completed":
                    item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                    if not isinstance(item, dict):
                        return ""
                    content = item.get("content")
                    if not isinstance(content, list):
                        return ""
                    return "".join(
                        str(part.get("text") or "")
                        for part in content
                        if isinstance(part, dict) and str(part.get("type") or "") == "text"
                    )
                return ""

            def _advisory_retry_reason(event: dict[str, Any]) -> str:
                if not active_skill_contract:
                    return ""
                if str((event or {}).get("type") or "").strip() != "error":
                    return ""
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                sample = " ".join(
                    str(value or "")
                    for value in (
                        data.get("message"),
                        data.get("code"),
                        event.get("error"),
                        event.get("error_code"),
                    )
                ).lower()
                if "no visible output" in sample or "without visible output" in sample:
                    return "Pi returned no visible skill output."
                return ""

            event_offset = int(session_metadata.get("eventCount") or 0)
            # Per-turn retry budget. Only fire the verifier-diagnosis
            # retry loop when the active skill ACTUALLY contracts to emit
            # an ``<antartifact>`` block — widget-based skills (Finance
            # Task Status, Growth Overview, etc.) finish through tool
            # call results / ext-app cards and would otherwise trigger
            # false-positive retries that corrupt the chat surface.
            _norm_domain = str(domain or "").strip().lower()
            _active_skill_meta = (
                (context or {}).get("_active_skill") if isinstance(context, dict) else None
            )
            _skill_output_format = str(
                (_active_skill_meta or {}).get("output_format")
                if isinstance(_active_skill_meta, dict)
                else ""
            ).strip().lower()
            _ctx_artifact_required = bool(
                (context or {}).get("artifact_required")
                or (context or {}).get("artifactRequired")
                or (context or {}).get("require_artifact")
                or (context or {}).get("requireArtifact")
            )
            _skill_expects_artifact = _skill_output_format in {
                "artifact",
                "antartifact",
                "json",
                "workbook",
                "grid",
            }
            _diagnose_artifacts = (
                _norm_domain in {"finance", "growth", "legal"}
                and bool(active_skill_contract)
                and (_ctx_artifact_required or _skill_expects_artifact)
            )
            max_attempts = 3 if _diagnose_artifacts else (2 if active_skill_contract else 1)
            attempt = 0
            # Verifier→worker retry hint produced by the diagnosis pass
            # at turn.ended. Consumed by the next attempt's send_message
            # so Pi's inner LLM sees the rejection + remediation directly.
            pending_retry_hint: RetryHint | None = None
            while attempt < max_attempts:
                request_for_attempt = message_request
                if attempt and pending_retry_hint is not None:
                    request_for_attempt = CodingRuntimeMessageRequest(
                        message=(
                            "<choreo_retry_hint>\n"
                            "Your previous attempt was rejected by the Choreo verifier.\n"
                            f"Failure mode: {pending_retry_hint.failure_mode}\n"
                            f"Authoritative feedback: {pending_retry_hint.hint}\n"
                            "Read the failure mode and the feedback above, address exactly the "
                            "failure named, and re-emit your full reply. Do not repeat the same "
                            "mistake. Honor the artifact-emission contract from the system prompt."
                            "\n</choreo_retry_hint>"
                        ),
                        system_prompt=effective_system_prompt,
                        metadata={
                            **message_request.metadata,
                            "retryAttempt": attempt + 1,
                            "retryReason": f"verifier_diagnosis:{pending_retry_hint.failure_mode}",
                        },
                    )
                    pending_retry_hint = None  # consumed by this attempt
                elif attempt:
                    request_for_attempt = CodingRuntimeMessageRequest(
                        message=(
                            f"{prompt}\n\n"
                            "<advisory_skill_retry_instruction>\n"
                            "Retry the active Engineering skill response now. Produce visible prose only. "
                            "Do not run bash, list files, inspect git, or use hidden-only reasoning. "
                            "If assumptions are missing, state them and answer the skill deliverable directly.\n"
                            "</advisory_skill_retry_instruction>"
                        ),
                        system_prompt=effective_system_prompt,
                        metadata={
                            **message_request.metadata,
                            "retryAttempt": attempt + 1,
                            "retryReason": "advisory_skill_no_visible_output",
                        },
                    )
                await self.coding_runtime.send_message(session_id, request_for_attempt)
                visible_text_seen = False
                retry_reason = ""
                # Accumulate the live turn's evidence so the verifier
                # diagnosis at turn.ended can inspect it without
                # touching the orchestrator's outer stream state.
                turn_assistant_text = ""
                turn_tool_calls: list[dict[str, Any]] = []
                async for event in self.coding_runtime.stream_events(session_id, offset=event_offset):
                    _evt_type = str((event or {}).get("type") or "").strip()
                    _evt_data = event.get("data") if isinstance(event.get("data"), dict) else {}

                    if _evt_type == "item.delta":
                        _delta = str(_evt_data.get("delta") or event.get("delta") or "")
                        if _delta:
                            turn_assistant_text += _delta
                    elif _evt_type in {"tool_call_result", "tool_call_completed"}:
                        turn_tool_calls.append(dict(_evt_data or {}))

                    if _event_visible_text(event).strip():
                        visible_text_seen = True
                    if not visible_text_seen:
                        retry_reason = _advisory_retry_reason(event)
                        if retry_reason and attempt + 1 < max_attempts:
                            yield {
                                "type": "status_update",
                                "data": {
                                    "label": "Choreo Supervisor",
                                    "detail": "Retrying active skill response through code-runtime",
                                    "status_family": "warning",
                                },
                            }
                            break
                    # Suppress the verbose Pi/Agent OS runtime metadata row
                    # ("code-runtime — Running Pi through Agent OS via HybrIE…")
                    # so it doesn't leak into the chat surface. The supervisor
                    # card already conveys what's running.
                    if _evt_type == "status_update":
                        if str((_evt_data or {}).get("label") or "").strip().lower() == "code-runtime":
                            continue

                    if _evt_type == "turn.ended":
                        # Verifier diagnosis on the just-finished turn.
                        # For artifact-emitting workspaces, run the same
                        # detectors used by the Choreo plan runner: if
                        # the turn produced no artifact / malformed JSON
                        # / ext-app failure / truncated text, prepare a
                        # retry hint and skip yielding turn.ended so the
                        # orchestrator's outer loop doesn't end the chat.
                        if _diagnose_artifacts and attempt + 1 < max_attempts:
                            worker_evidence = {
                                "assistantText": turn_assistant_text,
                                "evidence": {"toolCalls": turn_tool_calls},
                            }
                            hint = diagnose_worker_failure(worker_evidence)
                            if hint is not None:
                                # Status row so the user sees self-correction
                                yield {
                                    "type": "status_update",
                                    "data": {
                                        "label": "Choreo Supervisor",
                                        "detail": (
                                            f"Retrying with verifier diagnosis: "
                                            f"{hint.failure_mode}"
                                        ),
                                        "status_family": "warning",
                                        "choreo_retry": hint.to_dict(),
                                    },
                                }
                                # Internal signal for the outer
                                # ``stream_chat_turn`` to persist a
                                # FAILURE verifier handoff against the
                                # supervisor plan's ``verify-work``
                                # task AND emit a durable runtime
                                # checkpoint + visible "Checkpointing
                                # retry attempt N" status row. The
                                # outer loop owns those because it has
                                # access to ``engineering_foreground_choreo``
                                # (plan id) — this generator only knows
                                # the Pi session id.
                                yield {
                                    "type": "verifier_diagnosis",
                                    "data": {
                                        # ``attempt``: the 1-indexed
                                        # attempt the verifier just
                                        # rejected. Persisted on the
                                        # ``verify-work`` handoff so
                                        # the audit trail matches the
                                        # plan's task attempt counter.
                                        "attempt": attempt + 1,
                                        # ``next_attempt``: the
                                        # upcoming retry's 1-indexed
                                        # number. Used for the visible
                                        # "Checkpointing retry attempt
                                        # N" supervisor row and the
                                        # runtime_checkpoint payload.
                                        "next_attempt": attempt + 2,
                                        "hint": hint.to_dict(),
                                        "runtime_session_id": session_id,
                                    },
                                }
                                pending_retry_hint = hint
                                # Bump event_offset so the next stream
                                # picks up only NEW events from Pi.
                                event_offset = int(
                                    (await self.coding_runtime.get_session(session_id)).get(
                                        "eventCount"
                                    ) or event_offset
                                )
                                break  # to outer while; attempt += 1
                        yield event
                        return

                    yield event
                # Inner async-for ended. Decide whether to loop:
                #   - pending verifier-driven retry hint? → loop
                #   - legacy advisory retry triggered? → loop
                #   - neither? → done.
                if pending_retry_hint is not None:
                    attempt += 1
                    continue
                if not retry_reason or attempt + 1 >= max_attempts:
                    return
                attempt += 1
                with contextlib.suppress(Exception):
                    session_metadata = await self.coding_runtime.get_session(session_id)
                    event_offset = int(session_metadata.get("eventCount") or event_offset)
        except CodingRuntimeClientError as exc:
            yield {
                "type": "error",
                "data": {"message": str(exc) or "Workspace coding runtime failed"},
            }
            return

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

    # ------------------------------------------------------------------
    # Utility: convert Anthropic-style tool definitions to OpenAI format
    # ------------------------------------------------------------------

    @staticmethod
    def _to_openai_tools(anthropic_tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert Anthropic tool-use definitions to OpenAI function-calling format.

        Anthropic format:  {"name": ..., "description": ..., "input_schema": {...}}
        OpenAI format:     {"type": "function", "function": {"name": ..., "description": ..., "parameters": {...}}}
        """
        openai_tools: List[Dict[str, Any]] = []
        for tool in anthropic_tools:
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": tool.get("name") or "",
                    "description": tool.get("description") or "",
                    "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
                },
            })
        return openai_tools

    # ------------------------------------------------------------------
    # Utility: extract tool_calls from OpenAI-compatible chat response
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_tool_calls_from_response(
        payload: Dict[str, Any],
    ) -> tuple[str, List[Dict[str, Any]], str]:
        """Parse an OpenAI chat completion response for text content and tool calls.

        Returns:
            (text_content, tool_calls_list, finish_reason)

        Each item in tool_calls_list has keys: id, name, arguments (parsed dict).
        """
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return "", [], ""
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        finish_reason = str(choice.get("finish_reason") or "").strip()

        # Extract text content
        text_content = ""
        raw_content = message.get("content")
        if isinstance(raw_content, str) and raw_content:
            text_content = raw_content
        elif isinstance(raw_content, list):
            parts: List[str] = []
            for part in raw_content:
                if isinstance(part, dict) and str(part.get("type") or "") == "text":
                    text = part.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            text_content = "".join(parts)

        # Extract tool calls
        raw_tool_calls = message.get("tool_calls")
        tool_calls: List[Dict[str, Any]] = []
        if isinstance(raw_tool_calls, list):
            for tc in raw_tool_calls:
                if not isinstance(tc, dict):
                    continue
                tc_id = str(tc.get("id") or "").strip()
                function_block = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                name = str(function_block.get("name") or "").strip()
                raw_arguments = function_block.get("arguments") or "{}"
                if isinstance(raw_arguments, str):
                    try:
                        arguments = json.loads(raw_arguments)
                    except (json.JSONDecodeError, ValueError):
                        arguments = {"_raw": raw_arguments}
                elif isinstance(raw_arguments, dict):
                    arguments = raw_arguments
                else:
                    arguments = {}
                if name:
                    tool_calls.append({
                        "id": tc_id or f"call_{uuid4().hex[:12]}",
                        "name": name,
                        "arguments": arguments,
                    })

        return text_content, tool_calls, finish_reason

    # ------------------------------------------------------------------
    # Native tool-use loop
    # ------------------------------------------------------------------

    async def _native_tool_loop(
        self,
        *,
        domain: str,
        context: Dict[str, Any],
        messages: List[Dict[str, Any]],
        system_prompt: Optional[str],
        db: AsyncSession,
        current_user: Dict[str, Any],
        scope: Dict[str, Any],
        policy: RuntimePolicy,
        http_request: Optional[Request] = None,
    ) -> AsyncGenerator[str, None]:
        """Run a native tool-use loop: model emits tool calls, gateway executes, results fed back.

        Yields SSE-formatted strings matching the existing streaming patterns.
        Falls back gracefully to text-only streaming if no tools are available
        or if the LLM does not emit tool calls.
        """
        from app.services.capabilities_gateway import (
            export_tool_definitions,
            execute_capability,
            CapabilityExecutionError,
        )
        from app.services.chat_capability_manifest import build_capability_scope
        from app.api.business_scope import BusinessScope, authorize_business_profile_access_or_superadmin
        from app.services.inference.router import get_inference_router

        # Build tool definitions for this scope
        # Normalize bare domain strings ("finance") to registry keys ("finance_ops")
        _DOMAIN_TO_OPS = {"finance": "finance_ops", "growth": "growth_ops", "engineering": "engineering_ops", "legal": "legal_ops"}
        ops_domain = _DOMAIN_TO_OPS.get(domain.strip().lower(), domain) if domain else "finance_ops"
        cap_scope = build_capability_scope(
            context=context,
            business_profile_id=str(context.get("business_profile_id") or ""),
            ops_domain=ops_domain,
            mode="chat",
        )
        anthropic_tools = export_tool_definitions(scope=cap_scope, current_user=current_user)

        if not anthropic_tools:
            # No tools available -- signal caller to fall through to regular streaming.
            return

        _active_skill = (context or {}).get("_active_skill")
        _active_skill_id = (
            str((_active_skill or {}).get("skill_id") or "").strip()
            if isinstance(_active_skill, dict)
            else ""
        )

        # Build the capability manifest as an XML instruction block injected into
        # the system prompt. This works with ANY model (no function-calling required).
        # The model outputs tool_intents as JSON in its text response.
        from app.services.chat_capability_manifest import render_capability_manifest, render_slack_team_members_context
        capability_manifest = render_capability_manifest(scope=cap_scope, current_user=current_user)

        # Inject Slack workspace members so the LLM can auto-resolve chase recipients
        business_profile_id_for_slack = str(context.get("business_profile_id") or "").strip()
        slack_members_context = ""
        if business_profile_id_for_slack:
            try:
                slack_members_context = await render_slack_team_members_context(
                    db, business_profile_id=business_profile_id_for_slack,
                )
            except Exception:
                logger.debug("Failed to load Slack members context", exc_info=True)

        from app.services.prompt_assembly import TOOL_INTENT_SCHEMA
        tool_intent_instruction = (
            f"\n\n{capability_manifest}\n\n{slack_members_context}\n\n{TOOL_INTENT_SCHEMA}\n\n"
            "When you need data to answer the user's question, output a JSON block with key `tool_intents` "
            "containing an array of tool calls. Example:\n"
            '```json\n{"tool_intents": [{"tool": "list_tasks", "operation": "query", "args": {"statuses": ["pending"]}}]}\n```\n'
            "After you receive tool results, synthesize them into your response. "
            "Do NOT ask the user to provide data that you can fetch with an available capability."
        )

        # Build authorized business scope for capability execution
        authorized_scope: Optional[BusinessScope] = None
        business_profile_id = self._resolve_business_profile_id(context)
        if business_profile_id is not None:
            try:
                profile = await authorize_business_profile_access_or_superadmin(
                    db=db,
                    business_profile_id=business_profile_id,
                    current_user=current_user,
                )
                authorized_scope = BusinessScope(
                    business_profile_id=business_profile_id,
                    profile=profile,
                )
            except Exception:
                # Access check already done upstream; proceed without authorized scope
                # rather than blocking the tool loop.
                logger.debug(
                    "Could not resolve authorized business scope for tool loop; "
                    "proceeding without it."
                )

        # Build the initial conversation in OpenAI messages format.
        # Strip tool messages and assistant messages with tool_calls from history —
        # the tool loop manages its own tool call/result pairs within the loop.
        # Sending orphaned tool or tool_calls messages causes provider rejection:
        # "Message has tool role, but there was no previous assistant message with a tool call!"
        prompt = self._build_prompt(messages=messages, system_prompt=system_prompt)
        conversation: List[Dict[str, Any]] = []
        # Inject capability manifest + tool_intent schema into system prompt
        augmented_system = (system_prompt or "") + tool_intent_instruction
        if augmented_system.strip():
            conversation.append({"role": "system", "content": augmented_system})
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role") or "").strip().lower()
            content = msg.get("content")
            # Skip tool messages entirely — they're orphaned without their assistant+tool_calls pair
            if role == "tool":
                continue
            # Skip assistant messages that contain tool_calls — they'd create orphaned pairs
            if role == "assistant" and msg.get("tool_calls"):
                continue
            if role in {"system", "user", "assistant"} and content:
                conversation.append({"role": role, "content": content})

        router = get_inference_router()
        llm = get_growth_llm()
        stream_started_at = time.monotonic()
        if not llm.is_configured():
            yield self._sse({
                "type": "error",
                "error": "LLM unavailable: HYBRIE provider is not configured.",
                "error_code": "llm_not_configured",
            })
            return

        max_turns = policy.max_tool_turns if policy else 10
        tool_turn_count = 0
        total_tool_actions = 0

        yield self._sse({"type": "phase", "phase": "analyzing"})

        # Resolve provider once outside the loop
        provider = router.providers.get("hybrie")
        if provider is None:
            yield self._sse({
                "type": "error",
                "error": "No inference provider available for tool loop",
                "error_code": "llm_provider_unavailable",
            })
            return

        while tool_turn_count < max_turns:
            tool_turn_count += 1

            if tool_turn_count > 1:
                yield self._sse({"type": "phase", "phase": "reasoning"})
            if provider is None:
                yield self._sse({
                    "type": "error",
                    "error": "No inference provider available for tool loop",
                    "error_code": "llm_provider_unavailable",
                })
                return

            # Call LLM — no `tools` param, capabilities are in the system prompt.
            try:
                ok, raw_payload, raw_error = await provider._post_chat_completion(
                    base_url=f"{provider.base_url}/v1",
                    api_key=provider.api_key,
                    model=llm.model,
                    messages=list(conversation),
                    temperature=0.2,
                    max_tokens=getattr(policy, "token_budget", 32_000) if policy else 32_000,
                    stream=False,
                    timeout_seconds=provider.timeout_seconds,
                )
            except Exception as exc:
                logger.exception("Native tool loop LLM call failed on turn %d", tool_turn_count)
                yield self._sse({
                    "type": "error",
                    "error": f"LLM call failed: {exc}",
                    "error_code": "llm_call_failed",
                })
                return

            if not ok or raw_payload is None:
                yield self._sse({
                    "type": "error",
                    "error": raw_error or "LLM request failed during tool loop",
                    "error_code": "llm_generation_failed",
                })
                return

            # Extract text from the response
            text_content, _, finish_reason = self._extract_tool_calls_from_response(raw_payload)
            logger.info(
                "Tool loop turn %d: text_len=%d finish=%s",
                tool_turn_count,
                len(text_content or ""),
                finish_reason,
            )

            # Parse tool_intents from the text response (JSON block in model output)
            tool_calls: List[Dict[str, Any]] = []
            if text_content:
                from app.services.capabilities_gateway import normalize_capability_key

                raw_intents, intent_span = self._extract_stream_tool_intent_block(text_content)
                recovered_intents: list[dict[str, Any]] = []
                if not raw_intents:
                    recovered_intents = self._recover_skill_tool_intents(
                        active_skill_id=_active_skill_id,
                        content=text_content,
                        messages=messages,
                    )
                    raw_intents = recovered_intents
                for idx, intent in enumerate(raw_intents):
                    raw_tool_name = str(intent["tool"]).strip()
                    normalized_tool_name = self._route_chat_growth_worker_to_choreo(normalize_capability_key(raw_tool_name) or raw_tool_name)
                    call_args = self._repair_growth_content_chain_args(
                        tool_key=normalized_tool_name,
                        args=dict(intent.get("args") or {}),
                        messages=messages,
                    )
                    tool_calls.append({
                        "id": f"call_{tool_turn_count}_{idx}",
                        "name": normalized_tool_name,
                        "arguments": call_args,
                    })

                if tool_calls and intent_span:
                    start_index, end_index = intent_span
                    text_content = text_content[:start_index] + text_content[end_index:]
                    text_content = text_content.strip()
                elif tool_calls and recovered_intents and str(_active_skill_id or "").strip() == "send_via_email":
                    text_content = self._strip_send_email_preview_noise(text_content)

            # Emit any text content the model produced
            if text_content:
                yield self._sse({"type": "phase", "phase": "writing"})
                yield self._sse({"type": "content", "content": text_content})

            # If no tool calls, the model is done -- emit final content and return
            if not tool_calls:
                # Track skill feedback: no tool_intent produced despite skill activation
                _skill_exec_id = (context or {}).get("_skill_execution_id")
                if _skill_exec_id:
                    await _update_skill_execution_outcome_durable(
                        db,
                        execution_id=_skill_exec_id,
                        outcome="no_tool_intent",
                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                    )
                if text_content:
                    final_content, recovered_artifacts = self._finalize_stream_content(
                        text_content,
                        active_skill_id=_active_skill_id,
                        prompt_context=prompt,
                    )
                    if recovered_artifacts:
                        yield self._sse({"type": "phase", "phase": "validating_artifact"})
                        for artifact in recovered_artifacts:
                            artifact_payload = {
                                "id": artifact.get("id"),
                                "identifier": artifact.get("identifier") or artifact.get("id"),
                                "title": artifact.get("title") or "Generated artifact",
                                "type": artifact.get("type") or "text/markdown",
                                "content": artifact.get("content") or "",
                            }
                            for _evt in self._emit_artifact_events(artifact_payload):
                                yield _evt
                    if final_content:
                        yield self._sse({
                            "type": "item.completed",
                            "data": {
                                "item": {
                                    "item_id": "item-final",
                                    "content": [{"type": "text", "text": final_content}],
                                }
                            },
                        })
                yield self._sse({"type": "phase", "phase": "finalizing"})
                yield self._sse({"type": "done"})
                return

            # Add the assistant's text response to conversation (without tool_calls structure)
            if text_content:
                conversation.append({"role": "assistant", "content": text_content})
            else:
                conversation.append({"role": "assistant", "content": "(executing tool calls)"})

            # Execute each tool call
            for tc in tool_calls:
                capability_key = tc["name"]
                call_id = tc["id"]
                call_args = tc["arguments"]
                total_tool_actions += 1

                if domain.strip().lower() == "growth":
                    growth_start_status = _growth_status_update_payload(
                        capability_key,
                        phase="start",
                        args=call_args,
                    )
                    if growth_start_status:
                        yield self._sse({"type": "status_update", **growth_start_status})

                yield self._sse({
                    "type": "tool_start",
                    "capability": capability_key,
                    "tool_call_id": call_id,
                    "turn": tool_turn_count,
                })
                _tool_call_id = f"{capability_key}:{call_id}"
                yield self._sse({
                    "type": "tool_call_start",
                    "tool_call_id": _tool_call_id,
                    "tool_name": capability_key,
                    "arguments": call_args,
                })

                tool_result_content: str
                tool_success: bool

                try:
                    # For confirmation-required capabilities, execute_capability(confirmed=False)
                    # returns a pending_confirmation card without executing the action.
                    # The frontend renders the card; user clicks Confirm to execute.
                    invocation, result = await execute_capability(
                        db=db,
                        request=http_request,
                        current_user=current_user,
                        key=capability_key,
                        scope=cap_scope,
                        args=call_args,
                        authorized_scope=authorized_scope,
                        confirmed=False,
                    )
                    await db.commit()

                    # Check if the result indicates a pending confirmation
                    # (execute_capability may still return a confirmation result
                    #  even if we checked definition.requires_confirmation above,
                    #  for dynamically-determined confirmation requirements)
                    if isinstance(result, dict) and result.get("requiresConfirmation"):
                        confirmation_info = result["requiresConfirmation"]
                        cards = result.get("cards", [])
                        invocation_id = confirmation_info.get("invocationId", str(invocation.id) if invocation else "")
                        _skill_exec_id = (context or {}).get("_skill_execution_id")
                        if _skill_exec_id and invocation:
                            await _bind_skill_execution_invocation_durable(
                                db,
                                execution_id=_skill_exec_id,
                                invocation_id=invocation.id,
                                capability_keys=[capability_key],
                            )
                        # Emit as tool_call_result so frontend can extract cards
                        yield self._sse({
                            "type": "tool_call_result",
                            "tool_call_id": call_id,
                            "tool_name": capability_key,
                            "result": {
                                **result,
                                "_extAppCards": cards,
                                "_invocationId": invocation_id,
                            },
                            "success": False,
                        })
                        if cards:
                            yield self._sse({
                                "type": "ext_app_cards",
                                "capability": capability_key,
                                "invocationId": invocation_id,
                                "cards": cards,
                            })
                        yield self._sse({"type": "phase", "phase": "finalizing"})
                        yield self._sse({"type": "done"})
                        return

                    tool_result_content = json.dumps(result) if isinstance(result, dict) else str(result)
                    tool_success = bool(result.get("success")) if isinstance(result, dict) else True

                    # Track skill feedback: tool_intent produced and executed
                    _skill_exec_id = (context or {}).get("_skill_execution_id")
                    if _skill_exec_id:
                        await _update_skill_execution_outcome_durable(
                            db,
                            execution_id=_skill_exec_id,
                            outcome="completed" if tool_success else "failed",
                            capability_keys=[capability_key],
                            invocation_id=invocation.id if invocation else None,
                        )

                    # Extract ext-app cards from capability result for frontend persistence
                    _cards = result.get("cards", []) if isinstance(result, dict) else []
                    _invocation_id = str(invocation.id) if invocation else call_id
                    _tool_result_payload = dict(result) if isinstance(result, dict) else {"success": tool_success}
                    if _cards:
                        _tool_result_payload["_extAppCards"] = _cards
                    _tool_result_payload["_invocationId"] = _invocation_id

                    for _evt in self._emit_capability_artifact_events(result):
                        yield _evt

                    yield self._sse({
                        "type": "tool_call_result",
                        "tool_call_id": _tool_call_id,
                        "tool_name": capability_key,
                        "result": _tool_result_payload,
                        "success": tool_success,
                    })
                    if _cards:
                        yield self._sse({
                            "type": "ext_app_cards",
                            "capability": capability_key,
                            "invocationId": _invocation_id,
                            "cards": _cards,
                        })
                    yield self._sse({
                        "type": "tool_result",
                        "capability": capability_key,
                        "tool_call_id": call_id,
                        "success": tool_success,
                        "turn": tool_turn_count,
                    })
                    if domain.strip().lower() == "growth":
                        growth_result_status = _growth_status_update_payload(
                            capability_key,
                            phase="result",
                            result=result if isinstance(result, dict) else None,
                        )
                        if growth_result_status:
                            yield self._sse({"type": "status_update", **growth_result_status})

                except CapabilityExecutionError as exc:
                    tool_result_content = json.dumps({
                        "success": False,
                        "error": exc.message if hasattr(exc, "message") else str(exc),
                    })
                    tool_success = False
                    _skill_exec_id = (context or {}).get("_skill_execution_id")
                    if _skill_exec_id:
                        await _update_skill_execution_outcome_durable(
                            db,
                            execution_id=_skill_exec_id,
                            outcome="failed",
                            capability_keys=[capability_key],
                            execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                        )
                    yield self._sse({
                        "type": "tool_call_result",
                        "tool_call_id": _tool_call_id,
                        "tool_name": capability_key,
                        "result": {"success": False, "error": exc.message if hasattr(exc, "message") else str(exc)},
                        "success": False,
                    })
                    yield self._sse({
                        "type": "tool_result",
                        "capability": capability_key,
                        "tool_call_id": call_id,
                        "success": False,
                        "error": exc.message if hasattr(exc, "message") else str(exc),
                        "turn": tool_turn_count,
                    })
                    if domain.strip().lower() == "growth":
                        growth_error_status = _growth_status_update_payload(
                            capability_key,
                            phase="error",
                            error=exc.message if hasattr(exc, "message") else str(exc),
                        )
                        if growth_error_status:
                            yield self._sse({"type": "status_update", **growth_error_status})
                except Exception as exc:
                    logger.exception(
                        "Tool execution failed for %s on turn %d",
                        capability_key,
                        tool_turn_count,
                    )
                    tool_result_content = json.dumps({
                        "success": False,
                        "error": str(exc) or "Tool execution failed",
                    })
                    tool_success = False
                    _skill_exec_id = (context or {}).get("_skill_execution_id")
                    if _skill_exec_id:
                        await _update_skill_execution_outcome_durable(
                            db,
                            execution_id=_skill_exec_id,
                            outcome="failed",
                            capability_keys=[capability_key],
                            execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                        )
                    yield self._sse({
                        "type": "tool_call_result",
                        "tool_call_id": _tool_call_id,
                        "tool_name": capability_key,
                        "result": {"success": False, "error": str(exc) or "Tool execution failed"},
                        "success": False,
                    })
                    yield self._sse({
                        "type": "tool_result",
                        "capability": capability_key,
                        "tool_call_id": call_id,
                        "success": False,
                        "error": str(exc) or "Tool execution failed",
                        "turn": tool_turn_count,
                    })
                    if domain.strip().lower() == "growth":
                        growth_error_status = _growth_status_update_payload(
                            capability_key,
                            phase="error",
                            error=str(exc) or "Tool execution failed",
                        )
                        if growth_error_status:
                            yield self._sse({"type": "status_update", **growth_error_status})

                # Append tool result to conversation for the next LLM turn
                # Truncate very large results to stay within token budget
                max_result_chars = 8_000
                if len(tool_result_content) > max_result_chars:
                    tool_result_content = tool_result_content[:max_result_chars] + "\n[truncated]"

                # Use "user" role for tool results since we're not using the OpenAI
                # tools API — the model sees results as user-provided context.
                conversation.append({
                    "role": "user",
                    "content": f"[Tool result for {capability_key}]:\n{tool_result_content}",
                })

        # Exhausted max_turns without the model finishing
        yield self._sse({
            "type": "warning",
            "message": f"Tool loop reached maximum turns ({max_turns}). The assistant may not have completed its response.",
        })
        yield self._sse({"type": "phase", "phase": "finalizing"})
        yield self._sse({"type": "done"})

    async def stream_chat_turn(
        self,
        *,
        domain: str,
        context: Optional[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        system_prompt: Optional[str],
        db: AsyncSession,
        current_user: Dict[str, Any],
        http_request: Optional[Request] = None,
    ) -> AsyncGenerator[str, None]:
        # Product-narrative phase: fires before any other work so the chat
        # immediately shows "Planning" instead of sitting silent until the
        # first LLM token arrives.
        yield self._sse({"type": "phase", "phase": "planning"})

        # Capture the caller's reasoning effort + cap into a single per-task
        # ContextVar so every LLM call site in this turn shares the same
        # state. The frontend's long-press send picker drives this.
        from app.services.inference.router import normalize_reasoning_effort

        _effort_raw = (context or {}).get("reasoning_effort") if isinstance(context, dict) else None
        _effort_normalized = normalize_reasoning_effort(_effort_raw)
        _REASONING_TURN_STATE.set({
            "effort": _effort_normalized,
            "chars": 0,
            "cap": _reasoning_char_budget_for(_effort_normalized),
            "capped": False,
            "done_emitted": False,
            "cancel_on_exceed": True,
        })

        decision = self.resolve_lane(domain=domain, context=context)
        chat_mode = self._resolve_chat_mode(context)
        use_workspace_coding_runtime = chat_mode == "workspace"

        # ── Resolve skill metadata for SSE emission ─────
        _active_skill = (context or {}).get("_active_skill")
        _skill_activation_emitted = False
        _active_skill_id = (
            str(
                ((_active_skill or {}).get("skill_id") if isinstance(_active_skill, dict) else "")
                or (context or {}).get("adaptive_skill_id")
                or (context or {}).get("base_skill_id")
                or ""
            ).strip()
        )
        _active_skill_name = str((_active_skill or {}).get("skill_name") or _active_skill_id).strip() if isinstance(_active_skill, dict) else ""
        _active_skill_version = (
            str(
                ((_active_skill or {}).get("skill_version") if isinstance(_active_skill, dict) else "")
                or (context or {}).get("adaptive_skill_version")
                or (context or {}).get("base_skill_version")
                or ""
            ).strip()
        )
        _skill_execution_id: UUID | None = None
        raw_skill_execution_id = str((context or {}).get("_skill_execution_id") or "").strip()
        if raw_skill_execution_id:
            with contextlib.suppress(Exception):
                _skill_execution_id = UUID(raw_skill_execution_id)

        if use_workspace_coding_runtime:
            adaptive_requested = False
            adaptive_selection_candidate = None
            platform_model_mode = PLATFORM_MODEL_MODE_LLM_DIRECT
            adaptive_selection = None
        else:
            adaptive_requested = self._is_adaptive_execution_context(context)
            adaptive_selection_candidate = selection_from_context(context)
            platform_model_mode = resolve_platform_model_mode(context, adaptive_selection_candidate)
            adaptive_selection = (
                None
                if platform_model_mode == PLATFORM_MODEL_MODE_LLM_DIRECT
                else adaptive_selection_candidate
            )
        if adaptive_requested and not adaptive_selection:
            business_profile_id = self._resolve_business_profile_id(context)
            if business_profile_id is None:
                yield self._sse({
                    "type": "error",
                    "error": "Adaptive execution requires a business_profile_id.",
                    "error_code": "missing_business_profile",
                })
                yield self._sse({"type": "done"})
                return

            scope_type, scope_key = self._resolve_adaptive_scope(
                context,
                active_skill_id=_active_skill_id,
                active_skill_version=_active_skill_version,
                business_profile_id=business_profile_id,
            )
            base_model_id = self._resolve_adaptive_base_model_id(context)
            selection_request = AdapterSelectionRequest(
                business_profile_id=business_profile_id,
                base_model_id=base_model_id,
                scope_type=scope_type,
                scope_key=scope_key,
                skill_id=_active_skill_id or None,
                skill_version=_active_skill_version or None,
                ops_domain=str(domain or "").strip().lower(),
                runtime_mode=LOCAL_RUNTIME_MODE,
                request_scope=self._build_adaptive_request_scope(
                    context,
                    business_profile_id=business_profile_id,
                    domain=domain,
                    active_skill_id=_active_skill_id,
                    active_skill_version=_active_skill_version,
                    skill_execution_id=_skill_execution_id,
                    scope_type=scope_type,
                    scope_key=scope_key,
                    selection_query=self._selection_query_from_messages(messages),
                ),
            )
            adaptive_selection = await select_adapter(
                db,
                selection_request,
                record_activation=True,
                skill_execution_id=_skill_execution_id,
            )
            if not adaptive_selection.is_selected:
                yield self._adaptive_lifecycle_event(
                    phase="failed",
                    selection=adaptive_selection,
                    failure_code=adaptive_selection.failure_code,
                    failure_detail=adaptive_selection.failure_detail,
                )
                yield self._sse({
                    "type": "error",
                    "error": adaptive_selection.failure_detail or "Adaptive execution selection failed.",
                    "error_code": adaptive_selection.failure_code or "adaptive_execution_failed",
                })
                yield self._sse({"type": "done"})
                return
            context = dict(context or {})
            adaptive_metadata = self._build_adaptive_runtime_metadata(
                adaptive_selection,
                context=context,
                active_skill_id=_active_skill_id,
                active_skill_version=_active_skill_version,
            )
            context["_adaptive_execution"] = adaptive_metadata
            context["adaptive_execution_metadata"] = adaptive_metadata
            context["adaptive_execution"] = True
            context["no_fallback"] = True
            context["strict_no_fallback"] = True
            context["fail_closed"] = True
            context["sandbox_enabled"] = False
            context["sandbox_mode"] = "off"
        elif adaptive_selection:
            context = dict(context or {})
            adaptive_metadata = self._build_adaptive_runtime_metadata(
                adaptive_selection,
                context=context,
                active_skill_id=_active_skill_id,
                active_skill_version=_active_skill_version,
            )
            context["_adaptive_execution"] = adaptive_metadata
            context["adaptive_execution_metadata"] = adaptive_metadata
            context["adaptive_execution"] = True
            context["no_fallback"] = True
            context["strict_no_fallback"] = True
            context["fail_closed"] = True
            context["sandbox_enabled"] = False
            context["sandbox_mode"] = "off"

        adaptive_direct_lane = (
            adaptive_requested or adaptive_selection is not None
        ) and not use_workspace_coding_runtime
        if adaptive_direct_lane:
            use_workspace_coding_runtime = False

        # If the matched skill emits an inline widget or tool_intents JSON
        # block (e.g. `hybrie_compute_admin` → `stimulir_console.create_api_key`
        # → `api_key_create_form` ext-app card), force this turn onto the
        # direct LLM lane — never code-runtime. Pi has no way to render the
        # widget and no API surface to invoke the capability, so any
        # workspace-mode routing through Pi for these skills ends in
        # "Pi completed without visible output" and the user sees the chat
        # error card instead of the form/widget the skill was designed to
        # produce.
        if (
            use_workspace_coding_runtime
            and _skill_bypasses_choreo_supervisor(context)
        ):
            logger.info(
                "[skill-flow] forcing direct lane — matched skill output_format=%s skill=%s domain=%s",
                _active_skill_output_format(context),
                _active_skill_id or "?",
                str(domain or "").strip().lower() or "?",
            )
            use_workspace_coding_runtime = False
            # Mark the context so the prompt-assembly path knows this turn
            # is a widget/tool_intent turn even though chat_mode is still
            # "workspace" (we don't mutate chat_mode — other consumers
            # expect it stable).
            if isinstance(context, dict):
                context["_workspace_runtime_bypassed"] = True
                context["_workspace_runtime_bypass_reason"] = "inline_widget_or_tool_intents_skill"

        def _build_skill_event(event_type: str) -> Optional[str]:
            if _active_skill and isinstance(_active_skill, dict):
                return self._sse({"type": event_type, **_active_skill})
            return None

        def _display_runtime_selection(lane: str, label: str) -> tuple[str, str]:
            if lane == "direct" and _active_skill_id:
                return "skill", (_active_skill_name or _active_skill_id or "Skill")
            # Finance, growth, and legal ride the same Choreo supervisor flow
            # as engineering but flip the runtime chip from the green
            # code-runtime tag to the active skill name — engineering keeps
            # code-runtime since Pi is its native runtime contract.
            if lane == "code-runtime" and str(domain or "").strip().lower() in {"finance", "growth", "legal"}:
                return "skill", (_active_skill_name or _active_skill_id or "Skill")
            return lane, label

        async def _record_adaptive_failure(failure_code: str, failure_detail: str) -> None:
            if not adaptive_selection or not adaptive_selection.policy_id or not adaptive_selection.manifest_id:
                return
            with contextlib.suppress(Exception):
                await record_runtime_activation(
                    db,
                    selection=replace(
                        adaptive_selection,
                        selected=False,
                        failure_code=failure_code,
                        failure_detail=failure_detail,
                    ),
                    status=ACTIVATION_STATUS_FAILED,
                    failure_code=failure_code,
                    failure_detail=failure_detail,
                    skill_execution_id=_skill_execution_id,
                )

        stream_started_at = time.monotonic()

        def _hydrate_capability_latest_user_message(scope: dict[str, Any]) -> None:
            if scope.get("latestUserMessage"):
                return
            latest_user = str(
                (context or {}).get("latestUserMessage")
                or (context or {}).get("latest_user_message")
                or (context or {}).get("lastUserMessage")
                or (context or {}).get("last_user_message")
                or (context or {}).get("userPrompt")
                or (context or {}).get("user_prompt")
                or ""
            ).strip()
            if not latest_user:
                latest_user = self._latest_user_message(messages)
            if str(_active_skill_id or "").strip() == "financial_modeling" and latest_user:
                try:
                    from app.services.financial_model_workbook import has_material_financial_model_assumptions

                    if not has_material_financial_model_assumptions(source_prompt=latest_user):
                        material_user = self._latest_material_financial_model_user_message(messages)
                        if material_user:
                            latest_user = material_user
                except Exception:
                    pass
            if latest_user:
                scope["latestUserMessage"] = latest_user
                scope["latest_user_message"] = latest_user

        async def _emit_capability_tool_intents(
            intents: list[dict[str, Any]],
            *,
            lane_label: str,
        ) -> AsyncGenerator[str, None]:
            nonlocal _skill_activation_emitted
            if not intents:
                return
            if not _skill_activation_emitted:
                _skill_activated_event = _build_skill_event("skill_activated")
                if _skill_activated_event:
                    logger.info(
                        "[skill-flow] activated skill=%s name=%s lane=%s domain=%s intents=%d",
                        _active_skill_id or "?",
                        _active_skill_name or "?",
                        lane_label,
                        domain,
                        len(intents),
                    )
                    yield _skill_activated_event
                _skill_activation_emitted = True

            from app.api.business_scope import BusinessScope, authorize_business_profile_access_or_superadmin
            from app.services.capabilities_gateway import (
                CapabilityExecutionError,
                execute_capability,
                get_capability_definition,
                normalize_capability_key,
            )
            from app.services.chat_capability_manifest import build_capability_scope

            _DOMAIN_TO_OPS = {
                "finance": "finance_ops",
                "growth": "growth_ops",
                "engineering": "engineering_ops",
                "legal": "legal_ops",
            }
            _ops = _DOMAIN_TO_OPS.get(domain.strip().lower(), domain) if domain else "finance_ops"
            _cap_scope = build_capability_scope(
                context=context or {},
                business_profile_id=str((context or {}).get("business_profile_id") or ""),
                ops_domain=_ops,
                mode="chat",
            )
            _hydrate_capability_latest_user_message(_cap_scope)

            _auth_scope = None
            _bp_id = self._resolve_business_profile_id(context)
            if _bp_id:
                try:
                    _profile = await authorize_business_profile_access_or_superadmin(
                        db=db,
                        business_profile_id=_bp_id,
                        current_user=current_user,
                    )
                    _auth_scope = BusinessScope(business_profile_id=_bp_id, profile=_profile)
                except Exception:
                    logger.debug("Capability auth scope resolution failed", exc_info=True)

            for _intent in intents:
                if not isinstance(_intent, dict):
                    continue
                _raw_key = str(
                    _intent.get("tool")
                    or _intent.get("tool_name")
                    or _intent.get("toolName")
                    or _intent.get("name")
                    or ""
                ).strip()
                if not _raw_key:
                    continue
                _key = self._route_chat_growth_worker_to_choreo(normalize_capability_key(_raw_key) or _raw_key)
                _args = _intent.get("args")
                if _args is None and isinstance(_intent.get("arguments"), dict):
                    _args = _intent.get("arguments")
                _args = _args or {}
                _args = self._repair_growth_content_chain_args(
                    tool_key=_key,
                    args=dict(_args),
                    messages=messages,
                )
                try:
                    get_capability_definition(_key)
                    yield self._sse({"type": "phase", "phase": "validating_artifact"})
                    yield self._sse(
                        {
                            "type": "tool_call_start",
                            "tool_name": _key,
                            "tool_call_id": f"skill_{_key}",
                            "arguments": _args,
                        }
                    )
                    _inv, _result = await execute_capability(
                        db=db,
                        request=http_request,
                        current_user=current_user,
                        key=_key,
                        scope=_cap_scope,
                        args=_args,
                        authorized_scope=_auth_scope,
                        confirmed=False,
                    )
                    await db.commit()
                    await _persist_post_stream_capability_result(
                        db,
                        execution_id=_skill_execution_id,
                        capability_key=_key,
                        invocation=_inv,
                        result=_result,
                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                    )

                    _cards = _result.get("cards") or [] if isinstance(_result, dict) else []
                    if _cards:
                        yield self._sse(
                            {
                                "type": "ext_app_cards",
                                "invocationId": str(_inv.id),
                                "cards": _cards,
                                "capability": _key,
                            }
                        )

                    _ui_actions = _result.get("uiActions") or [] if isinstance(_result, dict) else []
                    if _ui_actions:
                        yield self._sse({"type": "ui_actions", "actions": _ui_actions})

                    for _evt in self._emit_capability_artifact_events(_result):
                        yield _evt

                    _invocation_id = str(_inv.id) if _inv else ""
                    _result_with_cards = dict(_result) if isinstance(_result, dict) else {"success": True}
                    if _cards:
                        _result_with_cards["_extAppCards"] = _cards
                        _result_with_cards["_invocationId"] = _invocation_id
                    yield self._sse(
                        {
                            "type": "tool_call_result",
                            "tool_name": _key,
                            "tool_call_id": f"skill_{_key}",
                            "result": _result_with_cards,
                            "success": bool(_result.get("success")) if isinstance(_result, dict) else True,
                        }
                    )
                    # Emit a text completion from the capability's message field so
                    # the chat bubble shows context alongside the ext-app card.
                    _cap_text = self._capability_result_summary_text(
                        _key,
                        _result if isinstance(_result, dict) else None,
                    )
                    if _cap_text:
                        logger.info(
                            "[skill-flow] emitting item.completed from skill capability skill=%s cap=%s",
                            _active_skill_id or "?",
                            _key,
                        )
                        yield self._sse({"type": "item.completed", "content": _cap_text})
                except CapabilityExecutionError as _exc:
                    await _update_skill_execution_outcome_durable(
                        db,
                        execution_id=_skill_execution_id,
                        outcome="failed",
                        capability_keys=[_key],
                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                    )
                    yield self._sse(
                        {
                            "type": "tool_call_error",
                            "tool_name": _key,
                            "tool_call_id": f"skill_{_key}",
                            "error": _exc.message if hasattr(_exc, "message") else str(_exc),
                        }
                    )
                except Exception as _exc:
                    await _update_skill_execution_outcome_durable(
                        db,
                        execution_id=_skill_execution_id,
                        outcome="failed",
                        capability_keys=[_key],
                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                    )
                    logger.error("Skill capability failed for %s: %s", _key, _exc, exc_info=True)
                    yield self._sse(
                        {
                            "type": "tool_call_error",
                            "tool_name": _key,
                            "tool_call_id": f"skill_{_key}",
                            "error": f"Action failed: {_exc}",
                        }
                    )

        if adaptive_direct_lane or use_workspace_coding_runtime or not decision.use_sandbox:
            # ----------------------------------------------------------
            # Chat runtime lane:
            # - Agent OS runtime for workspace/code mode
            # - OpenClaw when explicitly enabled for the domain
            # - otherwise the existing streaming direct LLM path
            #
            # Both routes share the same assembled prompt, skill blocks,
            # capability manifest, widget/artifact contracts, and
            # post-stream tool_intent interception.
            # ----------------------------------------------------------
            lane_label = "code-runtime" if use_workspace_coding_runtime else "direct"
            display_lane, display_label = _display_runtime_selection(
                lane_label,
                "code-runtime" if use_workspace_coding_runtime else "Direct",
            )
            active_stream_lane = display_lane
            active_runtime_kind = "coding_runtime" if use_workspace_coding_runtime else lane_label
            if adaptive_selection:
                yield self._adaptive_lifecycle_event(phase="selected", selection=adaptive_selection)
            yield self._runtime_selected_event(
                lane=display_lane,
                label=display_label,
            )
            yield self._sse({"type": "phase", "phase": "analyzing"})
            _skill_matched_event = _build_skill_event("skill_matched")
            if _skill_matched_event:
                logger.info(
                    "[skill-flow] matched skill=%s name=%s lane=%s domain=%s",
                    _active_skill_id or "?",
                    _active_skill_name or "?",
                    lane_label,
                    domain,
                )
                yield _skill_matched_event
            prompt = self._build_prompt(messages=messages, system_prompt=system_prompt)
            if not prompt:
                yield self._sse({"type": "error", "error": "No prompt content provided", "error_code": "invalid_request"})
                yield self._sse({"type": "done"})
                return
            engineering_foreground_choreo: dict[str, str] | None = None
            engineering_foreground_tool_call_id = ""
            # Skip the foreground Choreo Supervisor entirely when the matched
            # skill produces a widget / tool_intents output — those skills run
            # via the capability dispatch, not via code-runtime. Without this
            # guard, `hybrie_compute_admin` (api-key minting), engineering
            # status widgets, and any other inline-widget skill get pushed
            # through Pi, who fails the `implement-with-pi` step because
            # there's nothing for Pi to implement — the capability is the
            # action.
            _skill_skips_supervisor = _skill_bypasses_choreo_supervisor(context)
            if _skill_skips_supervisor:
                logger.info(
                    "[skill-flow] skipping foreground choreo supervisor — matched skill output_format=%s skill=%s",
                    _active_skill_output_format(context),
                    _active_skill_id or "?",
                )
            if (
                use_workspace_coding_runtime
                and not _skill_skips_supervisor
                and str(domain or "").strip().lower() in {"engineering", "finance", "growth", "legal"}
            ):
                business_profile_id = self._resolve_business_profile_id(context)
                if business_profile_id is not None:
                    try:
                        chat_session_id = self._resolve_chat_session_id(context, domain=domain)
                        latest_user_for_summary = self._latest_user_message(messages).strip()
                        engineering_foreground_choreo = await self._create_engineering_foreground_choreo_plan(
                            db=db,
                            business_profile_id=business_profile_id,
                            session_id=chat_session_id,
                            prompt=latest_user_for_summary or prompt,
                            system_prompt=system_prompt,
                            context=context,
                            current_user=current_user,
                            workspace_path=self._resolve_workspace_path(context),
                        )
                        plan_id = engineering_foreground_choreo["planId"]
                        engineering_foreground_tool_call_id = f"choreo_supervisor:{plan_id}"
                        card = self._engineering_choreo_plan_card(
                            invocation_id=engineering_foreground_tool_call_id,
                            plan_id=plan_id,
                            summary=engineering_foreground_choreo["summary"],
                        )
                        yield self._sse({
                            "type": "tool_call_start",
                            "tool_name": "choreo_supervisor",
                            "tool_call_id": engineering_foreground_tool_call_id,
                            "arguments": {"mode": "foreground_stream", "planId": plan_id},
                        })
                        yield self._sse({
                            "type": "tool_call_result",
                            "tool_name": "choreo_supervisor",
                            "tool_call_id": engineering_foreground_tool_call_id,
                            "result": {
                                "success": True,
                                "message": "Choreo supervisor armed; continuing live code-runtime stream.",
                                "planId": plan_id,
                                "_extAppCards": [card],
                                "_invocationId": engineering_foreground_tool_call_id,
                            },
                            "success": True,
                        })
                        yield self._sse({
                            "type": "ext_app_cards",
                            "invocationId": engineering_foreground_tool_call_id,
                            "tool_call_id": engineering_foreground_tool_call_id,
                            "cards": [card],
                            "capability": "choreo_supervisor",
                        })
                        yield self._sse({
                            "type": "status_update",
                            "label": "Choreo Supervisor",
                            "detail": "Checkpointing the live code-runtime stream",
                        })
                    except Exception as exc:
                        engineering_foreground_choreo = None
                        logger.warning(
                            "Foreground Choreo supervisor could not start (domain=%s): %s",
                            str(domain or "").strip().lower(),
                            exc,
                            exc_info=True,
                        )
                        with contextlib.suppress(Exception):
                            await db.rollback()
                        yield self._sse({
                            "type": "status_update",
                            "label": "Choreo Supervisor",
                            "detail": "Supervisor unavailable; continuing live code-runtime stream",
                            "status_family": "warning",
                        })

            content_emitted = False
            non_text_output_emitted = False
            streamed_text_accumulated = ""
            reasoning_text_accumulated = ""
            engineering_runtime_checkpoint: dict[str, Any] | None = None
            engineering_tool_calls: list[dict[str, Any]] = []
            engineering_status_updates: list[dict[str, Any]] = []
            engineering_errors: list[dict[str, Any]] = []
            engineering_terminal: dict[str, Any] | None = None
            code_runtime_recovery_tool_intents: list[dict[str, Any]] = []
            code_runtime_recovery_reason = ""
            engineering_prepare_handoff_written = False
            engineering_completion_handoffs_written = False
            # Count of verifier-driven retries that fired during this
            # chat turn. Used to write the completion verify-work handoff
            # at attempt = (count + 1) so the final SUCCESS lands at a
            # higher attempt slot than the FAILURE handoffs from each
            # diagnosis — otherwise the (plan_id, task, attempt=1)
            # unique key clobbers state-update order and leaves
            # ``state_json["verify-work"]`` flipping back to error.
            verifier_diagnosis_count = 0
            direct_system_prompt = system_prompt
            writing_phase_emitted = False
            reasoning_phase_emitted = False
            artifact_phase_emitted = False
            artifact_marker_window = ""
            inside_think_tag = False  # Track if we're inside a <think> block
            financial_modeling_raw_artifact_blocked = False
            financial_modeling_artifact_required = bool(
                (context or {}).get("artifact_required")
                or (context or {}).get("artifactRequired")
                or (context or {}).get("require_artifact")
                or (context or {}).get("requireArtifact")
            )
            chunker = StreamChunker(self._sse)
            tool_intent_no_visible_timeout_seconds = (
                self._artifact_tool_intent_no_visible_output_timeout_seconds(context)
            )
            tool_intent_no_visible_cutover = self._should_cut_over_artifact_tool_intent_no_visible_output(
                context=context,
                active_source_kind=active_runtime_kind,
            )
            tool_intent_no_visible_started_at = time.monotonic()

            def _wrap_direct_tool_intent_source(
                source: AsyncGenerator[Dict[str, Any], None],
            ) -> AsyncGenerator[Dict[str, Any], None]:
                if not tool_intent_no_visible_cutover:
                    return source
                return self._iter_events_with_idle_timeout(
                    source=source,
                    idle_timeout_seconds=tool_intent_no_visible_timeout_seconds,
                    source_label="direct LLM stream",
                )

            def _direct_tool_intent_no_visible_timed_out() -> bool:
                return (
                    tool_intent_no_visible_cutover
                    and (not content_emitted)
                    and (not non_text_output_emitted)
                    and (
                        time.monotonic() - tool_intent_no_visible_started_at
                        >= tool_intent_no_visible_timeout_seconds
                    )
                )

            def _engineering_provider_status_recovery_intents() -> list[dict[str, Any]]:
                if active_runtime_kind != "coding_runtime":
                    return []
                if str(domain or "").strip().lower() != "engineering":
                    return []
                return self._engineering_provider_status_recovery_tool_intents(
                    self._latest_user_message(messages)
                )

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

            async def _persist_engineering_prepare_checkpoint(checkpoint: dict[str, Any]) -> None:
                nonlocal engineering_prepare_handoff_written
                if engineering_prepare_handoff_written or not engineering_foreground_choreo:
                    return
                await self._persist_engineering_foreground_handoff(
                    db=db,
                    plan_id=engineering_foreground_choreo["planId"],
                    session_id=engineering_foreground_choreo["sessionId"],
                    target="prepare-runtime",
                    status="success",
                    summary=f"code-runtime ready at {checkpoint.get('repo_root') or checkpoint.get('cwd') or 'workspace'}",
                    evidence={"checkpoint": checkpoint},
                )
                engineering_prepare_handoff_written = True

            async def _persist_engineering_completion_handoffs(
                *,
                success: bool,
                summary: str,
                error_text: str | None = None,
            ) -> None:
                nonlocal engineering_completion_handoffs_written, engineering_prepare_handoff_written
                if engineering_completion_handoffs_written or not engineering_foreground_choreo:
                    return
                if not engineering_prepare_handoff_written:
                    await self._persist_engineering_foreground_handoff(
                        db=db,
                        plan_id=engineering_foreground_choreo["planId"],
                        session_id=engineering_foreground_choreo["sessionId"],
                        target="prepare-runtime",
                        status="success" if success else "blocked",
                        summary="code-runtime stream started" if success else "code-runtime did not reach a ready checkpoint",
                        evidence={"checkpoint": engineering_runtime_checkpoint or {}},
                    )
                    engineering_prepare_handoff_written = True

                implementation_evidence = {
                    "developerSessionId": (
                        (engineering_runtime_checkpoint or {}).get("session_id")
                        or (engineering_runtime_checkpoint or {}).get("runtimeSessionId")
                        or engineering_foreground_choreo["sessionId"]
                    ),
                    "assistantText": streamed_text_accumulated.strip(),
                    "terminal": engineering_terminal or {},
                    "toolCalls": engineering_tool_calls,
                    "statusUpdates": engineering_status_updates,
                    "checkpoint": engineering_runtime_checkpoint or {},
                    "foregroundStream": True,
                }
                await self._persist_engineering_foreground_handoff(
                    db=db,
                    plan_id=engineering_foreground_choreo["planId"],
                    session_id=engineering_foreground_choreo["sessionId"],
                    target="implement-with-pi",
                    status="success" if success else "error",
                    summary=summary,
                    evidence=implementation_evidence,
                    error_text=error_text,
                )
                if success:
                    await self._persist_engineering_foreground_handoff(
                        db=db,
                        plan_id=engineering_foreground_choreo["planId"],
                        session_id=engineering_foreground_choreo["sessionId"],
                        target="collect-implementation",
                        status="success",
                        summary="implementation evidence collected from foreground stream",
                        evidence=implementation_evidence,
                    )
                    # Verify-work SUCCESS must land at a higher attempt
                    # slot than any FAILURE handoffs the diagnosis loop
                    # already wrote. Otherwise the unique constraint
                    # (plan_id, task_name, attempt) leaves stale failure
                    # rows that keep ``state_json["verify-work"]`` flipping
                    # to ``error`` on each handoff write and the
                    # supervisor card never transitions to green.
                    final_verify_attempt = verifier_diagnosis_count + 1
                    await self._persist_engineering_foreground_handoff(
                        db=db,
                        plan_id=engineering_foreground_choreo["planId"],
                        session_id=engineering_foreground_choreo["sessionId"],
                        target="verify-work",
                        status="success",
                        summary="Verified foreground code-runtime turn completed",
                        evidence=implementation_evidence,
                        verdict="live-ui-verified",
                        attempt=final_verify_attempt,
                    )
                    await self._persist_engineering_foreground_handoff(
                        db=db,
                        plan_id=engineering_foreground_choreo["planId"],
                        session_id=engineering_foreground_choreo["sessionId"],
                        target="sync-back",
                        status="success",
                        summary="Engineering foreground stream result synced",
                        evidence={"delivery": {"status": "synced", "target": "stimulir_engineering_workspace"}},
                    )
                else:
                    # On failure, stamp verify-work at the next attempt
                    # past any diagnosis-driven FAILURE rows so the
                    # state_json ends on a deterministic final value.
                    final_verify_attempt = verifier_diagnosis_count + 1
                    for target in ("collect-implementation", "verify-work", "sync-back"):
                        kwargs: dict[str, Any] = dict(
                            db=db,
                            plan_id=engineering_foreground_choreo["planId"],
                            session_id=engineering_foreground_choreo["sessionId"],
                            target=target,
                            status="blocked",
                            summary="Blocked because foreground code-runtime stream did not complete",
                            evidence=implementation_evidence,
                            error_text=error_text,
                        )
                        if target == "verify-work":
                            kwargs["attempt"] = final_verify_attempt
                        await self._persist_engineering_foreground_handoff(**kwargs)
                engineering_completion_handoffs_written = True

            def _engineering_exact_readback_completion_from_tools() -> str:
                if active_runtime_kind != "coding_runtime":
                    return ""
                sample = f"{self._latest_user_message(messages)}\n{prompt}".lower()
                if not any(
                    phrase in sample
                    for phrase in (
                        "read it back",
                        "read back",
                        "exact contents",
                        "report the exact",
                        "report only",
                    )
                ):
                    return ""

                writes_by_id: dict[str, str] = {}
                completed_ids: list[str] = []
                failed_ids: set[str] = set()
                for call in engineering_tool_calls:
                    if not isinstance(call, dict):
                        continue
                    call_type = str(call.get("type") or "").strip()
                    tool = str(call.get("tool") or "").strip().lower()
                    call_id = str(call.get("toolCallId") or "").strip()
                    if call_type == "tool_call_error" and call_id:
                        failed_ids.add(call_id)
                        continue
                    if call_type == "tool_call_start" and tool == "write" and call_id:
                        args = call.get("arguments")
                        if isinstance(args, dict):
                            content = args.get("content")
                            if isinstance(content, str) and content:
                                writes_by_id[call_id] = content
                        continue
                    if call_type == "tool_call_result" and call_id and call_id in writes_by_id:
                        completed_ids.append(call_id)

                for call_id in reversed(completed_ids):
                    if call_id not in failed_ids:
                        return writes_by_id.get(call_id, "")
                return ""

            def _engineering_tool_output_to_text(output: Any) -> str:
                if output is None:
                    return ""
                if isinstance(output, str):
                    return output
                if isinstance(output, dict):
                    content = output.get("content")
                    if isinstance(content, list):
                        parts: list[str] = []
                        for item in content:
                            if isinstance(item, dict):
                                text = item.get("text")
                                if isinstance(text, str):
                                    parts.append(text)
                        if parts:
                            return "\n".join(parts)
                    stdout = output.get("stdout")
                    stderr = output.get("stderr")
                    if isinstance(stdout, str) or isinstance(stderr, str):
                        chunks: list[str] = []
                        if isinstance(stdout, str) and stdout:
                            chunks.append(stdout.rstrip("\n"))
                        if isinstance(stderr, str) and stderr:
                            chunks.append(stderr.rstrip("\n"))
                        return "\n".join(chunks)
                    for key in ("output", "result", "text", "message"):
                        value = output.get(key)
                        if isinstance(value, str):
                            return value
                return ""

            def _engineering_command_output_completion_from_tools() -> str:
                if active_runtime_kind != "coding_runtime":
                    return ""
                sample = f"{self._latest_user_message(messages)}\n{prompt}".lower()
                if not any(
                    phrase in sample
                    for phrase in (
                        "exact output",
                        "exact outputs",
                        "command plus exact output",
                        "report the command",
                        "report exact",
                        "run it",
                    )
                ):
                    return ""

                starts_by_id: dict[str, dict[str, Any]] = {}
                failed_ids: set[str] = set()
                completed: list[tuple[str, str, str]] = []
                for call in engineering_tool_calls:
                    if not isinstance(call, dict):
                        continue
                    call_type = str(call.get("type") or "").strip()
                    tool = str(call.get("tool") or "").strip().lower()
                    call_id = str(call.get("toolCallId") or "").strip()
                    if not call_id:
                        continue
                    if call_type == "tool_call_error":
                        failed_ids.add(call_id)
                        continue
                    if call_type == "tool_call_start":
                        starts_by_id[call_id] = call
                        continue
                    if call_type != "tool_call_result" or call_id not in starts_by_id or call_id in failed_ids:
                        continue
                    start = starts_by_id[call_id]
                    start_tool = str(start.get("tool") or tool).strip().lower()
                    args = start.get("arguments")
                    command = ""
                    if isinstance(args, dict):
                        command = str(args.get("command") or args.get("cmd") or "").strip()
                    if start_tool not in {"bash", "shell", "sh", "exec"} and not command:
                        continue
                    output_text = _engineering_tool_output_to_text(call.get("output"))
                    if not output_text:
                        continue
                    completed.append((start_tool or tool or "bash", command, output_text.rstrip("\n")))

                if not completed:
                    return ""

                blocks: list[str] = []
                for tool, command, output_text in completed:
                    heading = f"`{command}`" if command else f"`{tool}`"
                    blocks.append(f"Command: {heading}\n\nOutput:\n```text\n{output_text}\n```")
                return "\n\n".join(blocks)

            def _engineering_latest_successful_write_from_tools() -> tuple[str, str]:
                starts_by_id: dict[str, dict[str, str]] = {}
                completed_ids: list[str] = []
                failed_ids: set[str] = set()
                for call in engineering_tool_calls:
                    if not isinstance(call, dict):
                        continue
                    call_type = str(call.get("type") or "").strip()
                    tool = str(call.get("tool") or "").strip().lower()
                    call_id = str(call.get("toolCallId") or "").strip()
                    if not call_id:
                        continue
                    if call_type == "tool_call_error":
                        failed_ids.add(call_id)
                        continue
                    if call_type == "tool_call_start" and tool in {"write", "write_file", "filesystem.write"}:
                        args = call.get("arguments")
                        if isinstance(args, dict):
                            content = args.get("content")
                            path = args.get("path") or args.get("file_path") or args.get("filepath")
                            if isinstance(content, str) and content:
                                starts_by_id[call_id] = {
                                    "content": content,
                                    "path": str(path or "").strip(),
                                }
                        continue
                    if call_type == "tool_call_result" and call_id in starts_by_id:
                        completed_ids.append(call_id)

                for call_id in reversed(completed_ids):
                    if call_id in failed_ids:
                        continue
                    payload = starts_by_id.get(call_id) or {}
                    content = payload.get("content") or ""
                    if content:
                        return payload.get("path") or "", content
                return "", ""

            def _engineering_markdown_artifact_completion_from_tools() -> str:
                if active_runtime_kind != "coding_runtime" or not engineering_foreground_choreo:
                    return ""
                sample = f"{self._latest_user_message(messages)}\n{prompt}".lower()
                if not any(
                    phrase in sample
                    for phrase in (
                        "artifact",
                        "export",
                        "markdown",
                        "make it a markdown",
                        "downloadable",
                    )
                ):
                    return ""

                path, content = _engineering_latest_successful_write_from_tools()
                if not content:
                    return ""

                filename = (path.rstrip("/").rsplit("/", 1)[-1] if path else "").strip()
                basename = filename.rsplit(".", 1)[0] if filename else "code-runtime-markdown-artifact"
                identifier = re.sub(r"[^a-z0-9_-]+", "-", basename.lower()).strip("-") or "code-runtime-markdown-artifact"
                title = re.sub(r"[-_]+", " ", basename).strip().title() or "Markdown Artifact"
                artifact_block = serialize_artifact_block(
                    {
                        "identifier": identifier,
                        "type": "text/markdown",
                        "title": title,
                        "content": content.strip(),
                    }
                )
                if path:
                    return f"Created a Markdown artifact for export from `{path}`.\n\n{artifact_block}"
                return f"Created a Markdown artifact for export.\n\n{artifact_block}"

            def _engineering_verified_completion_from_tools() -> str:
                return (
                    _engineering_exact_readback_completion_from_tools()
                    or _engineering_command_output_completion_from_tools()
                    or _engineering_markdown_artifact_completion_from_tools()
                )

            def _engineering_content_looks_incomplete(text: str) -> bool:
                normalized = re.sub(r"\s+", " ", str(text or "").strip()).lower()
                if not normalized:
                    return True
                incomplete_tails = (
                    "then verifying",
                    "then verifying with",
                    "let me",
                    "i'll",
                    "i will",
                    "creating",
                    "verifying",
                )
                return normalized.endswith(incomplete_tails) or normalized.endswith((",", ":", ";"))

            try:
                if use_workspace_coding_runtime:
                    if self.coding_runtime.is_configured():
                        event_source = self._iter_coding_runtime_events(
                            db=db,
                            prompt=prompt,
                            system_prompt=system_prompt,
                            domain=domain,
                            context=context,
                            current_user=current_user,
                        )
                    else:
                        if engineering_foreground_choreo:
                            with contextlib.suppress(Exception):
                                await _persist_engineering_completion_handoffs(
                                    success=False,
                                    summary="Workspace coding runtime is not configured.",
                                    error_text="Workspace coding runtime is not configured.",
                                )
                        yield self._sse({
                            "type": "error",
                            "error": "Workspace coding runtime is not configured.",
                            "error_code": "coding_runtime_unavailable",
                        })
                        yield self._sse({"type": "done"})
                        return
                else:
                    platform_model_mode = resolve_platform_model_mode(context, adaptive_selection)
                    if adaptive_selection:
                        await record_runtime_activation(
                            db,
                            selection=adaptive_selection,
                            skill_execution_id=_skill_execution_id,
                            status=ACTIVATION_STATUS_LOADED,
                        )
                        yield self._adaptive_lifecycle_event(phase="loaded", selection=adaptive_selection)
                        if platform_model_mode == PLATFORM_MODEL_MODE_D2L_CHAIN:
                            try:
                                adaptive_context_block = await generate_adaptive_context_block(
                                    domain=domain,
                                    selection=adaptive_selection,
                                    prompt=prompt,
                                    context=context,
                                    active_skill_meta=_active_skill if isinstance(_active_skill, dict) else None,
                                )
                            except AdaptiveContextGenerationError as exc:
                                failure_detail = str(exc) or "adaptive context generation failed"
                                await _record_adaptive_failure("execution_failed", failure_detail)
                                yield self._adaptive_lifecycle_event(
                                    phase="failed",
                                    selection=adaptive_selection,
                                    failure_code="execution_failed",
                                    failure_detail=failure_detail,
                                )
                                yield self._sse({"type": "error", "error": failure_detail, "error_code": "adaptive_context_generation_failed"})
                                yield self._sse({"type": "done"})
                                return
                            if adaptive_context_block:
                                direct_system_prompt = (
                                    f"{system_prompt}\n\n{adaptive_context_block}"
                                    if system_prompt
                                    else adaptive_context_block
                                )
                    direct_llm_kwargs: dict[str, Any] = {
                        "prompt": prompt,
                        "system_prompt": direct_system_prompt,
                    }
                    direct_llm_kwargs.update(adaptive_inference_overrides(context, adaptive_selection))
                    tool_intent_no_visible_started_at = time.monotonic()
                    event_source = _wrap_direct_tool_intent_source(
                        self._iter_direct_llm_events(**direct_llm_kwargs)
                    )

                while True:
                    fallback_to_direct = False
                    try:
                        async for event in event_source:
                            if not isinstance(event, dict):
                                continue
                            event_type = str(event.get("type") or "").strip()
                            data = event.get("data") if isinstance(event.get("data"), dict) else {}

                            if event_type == "item.delta":
                                delta = str(data.get("delta") or event.get("delta") or "")
                                if delta:
                                    content_type = str(
                                        data.get("content_type")
                                        or data.get("contentType")
                                        or event.get("content_type")
                                        or event.get("contentType")
                                        or ""
                                    ).strip().lower()
                                    if content_type == "reasoning":
                                        if not reasoning_phase_emitted:
                                            reasoning_phase_emitted = True
                                            yield self._sse({"type": "phase", "phase": "reasoning"})
                                        reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                            reasoning_text_accumulated,
                                            delta,
                                        )
                                        for _gated_frame in self._gate_reasoning_delta(delta):
                                            yield _gated_frame
                                        continue
                                    streamed_text_accumulated, _ = self._merge_stream_chunk(
                                        streamed_text_accumulated, delta,
                                    )

                                    # Handle <think> tags — redirect to reasoning, don't show in content
                                    visible_delta = delta
                                    if "<think>" in delta:
                                        inside_think_tag = True
                                        if not reasoning_phase_emitted:
                                            reasoning_phase_emitted = True
                                            yield self._sse({"type": "phase", "phase": "reasoning"})
                                        # Split: content before <think> is visible, rest is reasoning
                                        parts = delta.split("<think>", 1)
                                        visible_delta = parts[0]
                                        reasoning_text = parts[1] if len(parts) > 1 else ""
                                        if reasoning_text:
                                            reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                                reasoning_text_accumulated,
                                                reasoning_text,
                                            )
                                            for _gated_frame in self._gate_reasoning_delta(reasoning_text):
                                                yield _gated_frame
                                    elif "</think>" in delta:
                                        inside_think_tag = False
                                        parts = delta.split("</think>", 1)
                                        reasoning_text = parts[0]
                                        visible_delta = parts[1] if len(parts) > 1 else ""
                                        if reasoning_text:
                                            reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                                reasoning_text_accumulated,
                                                reasoning_text,
                                            )
                                            for _gated_frame in self._gate_reasoning_delta(reasoning_text):
                                                yield _gated_frame
                                    elif inside_think_tag:
                                        # All content inside think tags goes to reasoning
                                        reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                            reasoning_text_accumulated,
                                            delta,
                                        )
                                        for _gated_frame in self._gate_reasoning_delta(delta):
                                            yield _gated_frame
                                        visible_delta = ""

                                    if visible_delta.strip():
                                        probe = f"{artifact_marker_window}{visible_delta}".lower()
                                        artifact_marker_window = probe[-256:]
                                        if (
                                            str(_active_skill_id or "").strip() == "financial_modeling"
                                            and (financial_modeling_raw_artifact_blocked or "<antartifact" in probe)
                                        ):
                                            financial_modeling_raw_artifact_blocked = True
                                            chunker.clear_pending_buffer()
                                            continue
                                        if (
                                            str(_active_skill_id or "").strip() == "financial_modeling"
                                            and financial_modeling_artifact_required
                                            and self._looks_like_financial_modeling_generation_handoff(streamed_text_accumulated)
                                        ):
                                            chunker.clear_pending_buffer()
                                            break
                                        if (not artifact_phase_emitted) and ("<antartifact" in probe):
                                            artifact_phase_emitted = True
                                            yield self._sse({"type": "phase", "phase": "validating_artifact"})
                                        marker_pending = _is_artifact_marker_pending(artifact_marker_window)
                                        if (not artifact_phase_emitted) and (not writing_phase_emitted) and (not marker_pending):
                                            writing_phase_emitted = True
                                            yield self._sse({"type": "phase", "phase": "writing"})
                                        content_emitted = True
                                        for _evt in chunker.feed(visible_delta):
                                            yield _evt
                                continue

                            if event_type == "item.completed":
                                item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                                completed_text = ""
                                if isinstance(item, dict):
                                    item_content = item.get("content")
                                    if isinstance(item_content, list):
                                        for part in item_content:
                                            if isinstance(part, dict) and str(part.get("type") or "") == "text":
                                                text = part.get("text")
                                                if isinstance(text, str):
                                                    completed_text += text
                                if completed_text:
                                    if str(_active_skill_id or "").strip() == "financial_modeling" and "<antartifact" in completed_text.lower():
                                        financial_modeling_raw_artifact_blocked = True
                                        chunker.clear_pending_buffer()
                                        if not streamed_text_accumulated:
                                            streamed_text_accumulated = completed_text
                                        continue
                                    if (
                                        str(_active_skill_id or "").strip() == "financial_modeling"
                                        and financial_modeling_artifact_required
                                        and self._looks_like_financial_modeling_generation_handoff(completed_text)
                                    ):
                                        chunker.clear_pending_buffer()
                                        if not streamed_text_accumulated:
                                            streamed_text_accumulated = completed_text
                                        continue
                                    if not content_emitted:
                                        if not writing_phase_emitted and not artifact_phase_emitted:
                                            writing_phase_emitted = True
                                            yield self._sse({"type": "phase", "phase": "writing"})
                                        content_emitted = True
                                        streamed_text_accumulated = completed_text
                                        for _evt in chunker.feed(completed_text):
                                            yield _evt
                                continue

                            if event_type in {"reasoning_start", "reasoning_delta", "reasoning_done"}:
                                if event_type in {"reasoning_start", "reasoning_delta"}:
                                    if not reasoning_phase_emitted:
                                        reasoning_phase_emitted = True
                                        yield self._sse({"type": "phase", "phase": "reasoning"})
                                if event_type == "reasoning_delta":
                                    reasoning_delta = str(data.get("reasoning") or event.get("reasoning") or "")
                                    if reasoning_delta:
                                        reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                            reasoning_text_accumulated,
                                            reasoning_delta,
                                        )
                                    # Gate through the client-side cap so this path stops
                                    # streaming reasoning to the UI past the configured budget.
                                    for _gated_frame in self._gate_reasoning_delta(reasoning_delta):
                                        yield _gated_frame
                                else:
                                    payload: Dict[str, Any] = {"type": event_type}
                                    yield self._sse(payload)
                                if _direct_tool_intent_no_visible_timed_out():
                                    logger.warning(
                                        "Direct LLM stream only produced hidden reasoning for %ss; cutting over to tool-intent continuation.",
                                        tool_intent_no_visible_timeout_seconds,
                                    )
                                    break
                                continue

                            if event_type == "status_update":
                                non_text_output_emitted = True
                                payload = {"type": "status_update"}
                                payload.update(data)
                                if engineering_foreground_choreo:
                                    engineering_status_updates.append(dict(data))
                                yield self._sse(payload)
                                continue

                            if event_type == "verifier_diagnosis":
                                # Internal event from
                                # ``_iter_coding_runtime_events`` when
                                # the per-turn diagnosis pass diagnoses
                                # a worker failure and stages a retry.
                                # Three things happen here:
                                #  1. Persist a FAILURE handoff against
                                #     the supervisor plan's
                                #     ``verify-work`` task so the
                                #     durable run reflects the
                                #     rejection + remediation.
                                #  2. Emit a structured
                                #     ``runtime_checkpoint`` event so a
                                #     mid-retry refresh can resume the
                                #     loop (the frontend writes the
                                #     payload into chat session
                                #     metadata).
                                #  3. Emit a visible
                                #     "Checkpointing retry attempt N"
                                #     status row paired with the
                                #     checkpoint, mirroring the
                                #     supervisor-armed row from turn
                                #     start.
                                hint_payload = data.get("hint") if isinstance(data, dict) else None
                                # The verifier-attempt that JUST FAILED — used for the
                                # ``verify-work`` handoff so it matches the plan's
                                # task attempt counter.
                                failed_attempt = int(data.get("attempt") or 1)
                                # The upcoming retry's number — used for the visible
                                # "Checkpointing retry attempt N" row + checkpoint.
                                next_attempt = int(data.get("next_attempt") or (failed_attempt + 1))
                                runtime_session_id_for_retry = str(data.get("runtime_session_id") or "").strip()
                                failure_mode_label = (
                                    str((hint_payload or {}).get("failure_mode") or "unknown")
                                    if isinstance(hint_payload, dict)
                                    else "unknown"
                                )
                                if engineering_foreground_choreo and isinstance(hint_payload, dict):
                                    with contextlib.suppress(Exception):
                                        await self._persist_engineering_foreground_handoff(
                                            db=db,
                                            plan_id=engineering_foreground_choreo["planId"],
                                            session_id=engineering_foreground_choreo["sessionId"],
                                            target="verify-work",
                                            status="error",
                                            summary=(
                                                f"Verifier rejected attempt "
                                                f"{failed_attempt}: "
                                                f"{failure_mode_label}"
                                            ),
                                            evidence={
                                                "choreo_retry": hint_payload,
                                                "attempt": failed_attempt,
                                            },
                                            error_text=str(hint_payload.get("hint") or ""),
                                            verdict="verifier-failed",
                                            attempt=failed_attempt,
                                        )
                                if engineering_foreground_choreo and isinstance(hint_payload, dict):
                                    retry_checkpoint = {
                                        "status": "verifier_retry",
                                        "plan_id": engineering_foreground_choreo.get("planId"),
                                        "chat_session_id": engineering_foreground_choreo.get("sessionId"),
                                        "session_id": runtime_session_id_for_retry,
                                        "ops_domain": str(domain or "").strip().lower(),
                                        "attempt": next_attempt,
                                        "rejected_attempt": failed_attempt,
                                        "failure_mode": failure_mode_label,
                                        "hint": hint_payload,
                                    }
                                    engineering_runtime_checkpoint = dict(retry_checkpoint)
                                    yield self._sse({
                                        "type": "runtime_checkpoint",
                                        "checkpoint": retry_checkpoint,
                                    })
                                    yield self._sse({
                                        "type": "status_update",
                                        "label": "Choreo Supervisor",
                                        "detail": (
                                            f"Checkpointing retry attempt "
                                            f"{next_attempt} ({failure_mode_label})"
                                        ),
                                    })
                                    # Drop the failed attempt's content +
                                    # parsed artifacts from the chat
                                    # surface so the retry doesn't
                                    # concatenate onto the corrupted
                                    # prior reply. Status rows, tool
                                    # calls, and ext-app cards stay —
                                    # only the assistant text + parsed
                                    # artifact list are reset.
                                    yield self._sse({
                                        "type": "stream_reset",
                                        "reason": "verifier_retry",
                                        "rejected_attempt": failed_attempt,
                                        "next_attempt": next_attempt,
                                        "failure_mode": failure_mode_label,
                                    })
                                    # Local outer-loop state mirrors
                                    # the frontend reset so accumulated
                                    # text from the failed attempt
                                    # doesn't bleed into completion
                                    # handoff evidence. The chunker's
                                    # internal buffer is cleared too so
                                    # half-emitted prose from attempt 1
                                    # doesn't get glued onto attempt 2.
                                    streamed_text_accumulated = ""
                                    content_emitted = False
                                    writing_phase_emitted = False
                                    artifact_phase_emitted = False
                                    artifact_marker_window = ""
                                    chunker.clear_pending_buffer()
                                verifier_diagnosis_count += 1
                                continue

                            if event_type == "runtime_checkpoint":
                                checkpoint = data.get("checkpoint") if isinstance(data.get("checkpoint"), dict) else event.get("checkpoint")
                                if isinstance(checkpoint, dict):
                                    engineering_runtime_checkpoint = dict(checkpoint)
                                    await _persist_engineering_prepare_checkpoint(engineering_runtime_checkpoint)
                                yield self._sse({"type": "runtime_checkpoint", "checkpoint": checkpoint or {}})
                                continue

                            if event_type in {"tool_call_start", "tool_call_result", "tool_call_error"}:
                                non_text_output_emitted = True
                                payload = {"type": event_type}
                                payload.update(data)
                                if event_type == "tool_call_error":
                                    payload["error"] = str(data.get("error") or event.get("error") or "Tool call failed")
                                if engineering_foreground_choreo:
                                    engineering_tool_calls.append(
                                        {
                                            "type": event_type,
                                            "tool": data.get("tool_name") or event.get("tool_name"),
                                            "toolCallId": data.get("tool_call_id") or event.get("tool_call_id"),
                                            "arguments": data.get("arguments"),
                                            "output": data.get("output") or data.get("result"),
                                            "error": payload.get("error"),
                                        }
                                    )
                                yield self._sse(payload)
                                continue

                            if event_type == "error":
                                message = str(data.get("message") or event.get("error") or "LLM generation failed")
                                if active_runtime_kind == "coding_runtime" and not content_emitted:
                                    verified_tool_completion = _engineering_verified_completion_from_tools()
                                    if verified_tool_completion:
                                        logger.warning(
                                            "code-runtime emitted an error after verified tool evidence; completing turn from tool output: %s",
                                            message,
                                        )
                                        streamed_text_accumulated = verified_tool_completion
                                        content_emitted = True
                                        break
                                    recovery_intents = _engineering_provider_status_recovery_intents()
                                    if recovery_intents:
                                        code_runtime_recovery_tool_intents = recovery_intents
                                        code_runtime_recovery_reason = message
                                        engineering_errors.append(dict(data) or {"message": message})
                                        yield self._sse(
                                            {
                                                "type": "status_update",
                                                "label": "Choreo Supervisor",
                                                "detail": "Retrying live provider status through the capability gateway",
                                                "status_family": "warning",
                                            }
                                        )
                                        break
                                # Non-engineering workspaces (finance / growth / legal)
                                # let Choreo recover: when Pi emits no visible output,
                                # fall back to direct HybrIE under the supervisor instead
                                # of failing the chat. Engineering stays strict because
                                # silent Pi there usually means a real tooling problem.
                                _domain_norm_for_fallback = str(domain or "").strip().lower()
                                if (
                                    active_runtime_kind == "coding_runtime"
                                    and not content_emitted
                                    and _domain_norm_for_fallback in {"finance", "growth", "legal"}
                                ):
                                    if engineering_foreground_choreo:
                                        engineering_errors.append(dict(data) or {"message": message})
                                    logger.warning(
                                        "Pi produced no visible output for domain=%s; falling back to direct HybrIE under the Choreo supervisor: %s",
                                        _domain_norm_for_fallback,
                                        message,
                                    )
                                    yield self._sse({
                                        "type": "status_update",
                                        "label": "Choreo Supervisor",
                                        "detail": "Falling back to direct LLM after no visible runtime output",
                                        "status_family": "warning",
                                    })
                                    fallback_to_direct = True
                                    break
                                if engineering_foreground_choreo:
                                    engineering_errors.append(dict(data) or {"message": message})
                                    with contextlib.suppress(Exception):
                                        await _persist_engineering_completion_handoffs(
                                            success=False,
                                            summary=message,
                                            error_text=message,
                                        )
                                if active_runtime_kind == "coding_runtime" and not content_emitted:
                                    yield self._sse({
                                        "type": "error",
                                        "error": f"Workspace coding runtime unavailable: {message}",
                                        "error_code": "coding_runtime_unavailable",
                                    })
                                    yield self._sse({"type": "done"})
                                    return
                                await _record_adaptive_failure("execution_failed", message)
                                if adaptive_selection:
                                    yield self._adaptive_lifecycle_event(
                                        phase="failed",
                                        selection=adaptive_selection,
                                        failure_code="execution_failed",
                                        failure_detail=message,
                                    )
                                yield self._sse({"type": "error", "error": message, "error_code": "llm_generation_failed"})
                                yield self._sse({"type": "done"})
                                return

                            if event_type == "turn.ended":
                                engineering_terminal = dict(data)
                                continue
                    except Exception as exc:
                        if isinstance(exc, TimeoutError) and tool_intent_no_visible_cutover and not content_emitted and not non_text_output_emitted:
                            logger.warning(
                                "Direct LLM stream produced no visible artifact/tool signal after %ss; cutting over to tool-intent continuation.",
                                tool_intent_no_visible_timeout_seconds,
                            )
                            break
                        if active_runtime_kind == "coding_runtime":
                            verified_tool_completion = _engineering_verified_completion_from_tools()
                            if verified_tool_completion:
                                logger.warning(
                                    "code-runtime stream ended with an exception after verified tool evidence; completing turn from tool output: %s",
                                    exc,
                                )
                                streamed_text_accumulated = verified_tool_completion
                                content_emitted = True
                                break
                            if not content_emitted:
                                recovery_intents = _engineering_provider_status_recovery_intents()
                                if recovery_intents:
                                    code_runtime_recovery_tool_intents = recovery_intents
                                    code_runtime_recovery_reason = str(exc) or "Workspace coding runtime failed before visible output."
                                    engineering_errors.append({"message": code_runtime_recovery_reason})
                                    yield self._sse(
                                        {
                                            "type": "status_update",
                                            "label": "Choreo Supervisor",
                                            "detail": "Retrying live provider status through the capability gateway",
                                            "status_family": "warning",
                                        }
                                    )
                                    break
                        # Non-engineering workspaces let Choreo recover via direct
                        # HybrIE when the coding runtime stream raises before
                        # emitting any content.
                        _domain_norm_for_fallback = str(domain or "").strip().lower()
                        if (
                            active_runtime_kind == "coding_runtime"
                            and not content_emitted
                            and _domain_norm_for_fallback in {"finance", "growth", "legal"}
                        ):
                            logger.warning(
                                "code-runtime stream raised for domain=%s with no content emitted; falling back to direct HybrIE under the Choreo supervisor: %s",
                                _domain_norm_for_fallback,
                                exc,
                            )
                            yield self._sse({
                                "type": "status_update",
                                "label": "Choreo Supervisor",
                                "detail": "Falling back to direct LLM after runtime stream error",
                                "status_family": "warning",
                            })
                            fallback_to_direct = True
                        elif active_runtime_kind == "coding_runtime" and not content_emitted:
                            if engineering_foreground_choreo:
                                with contextlib.suppress(Exception):
                                    await _persist_engineering_completion_handoffs(
                                        success=False,
                                        summary=str(exc) or "Workspace coding runtime unavailable",
                                        error_text=str(exc) or "Workspace coding runtime unavailable",
                                    )
                            yield self._sse({
                                "type": "error",
                                "error": f"Workspace coding runtime unavailable: {exc}",
                                "error_code": "coding_runtime_unavailable",
                            })
                            yield self._sse({"type": "done"})
                            return
                        failure_detail = str(exc) or "direct llm stream failed"
                        await _record_adaptive_failure("execution_failed", failure_detail)
                        if adaptive_selection:
                            yield self._adaptive_lifecycle_event(
                                phase="failed",
                                selection=adaptive_selection,
                                failure_code="execution_failed",
                                failure_detail=failure_detail,
                            )
                        raise

                    if fallback_to_direct:
                        display_lane, display_label = _display_runtime_selection("direct", "Direct")
                        active_stream_lane = display_lane
                        active_runtime_kind = "direct"
                        yield self._runtime_selected_event(lane=display_lane, label=display_label)
                        tool_intent_no_visible_started_at = time.monotonic()
                        event_source = _wrap_direct_tool_intent_source(
                            self._iter_direct_llm_events(
                                prompt=prompt,
                                system_prompt=direct_system_prompt,
                            )
                        )
                        continue
                    break

            except Exception as exc:
                failure_detail = str(exc) or "llm stream error"
                if engineering_foreground_choreo:
                    with contextlib.suppress(Exception):
                        await _persist_engineering_completion_handoffs(
                            success=False,
                            summary=failure_detail,
                            error_text=failure_detail,
                        )
                await _record_adaptive_failure("execution_failed", failure_detail)
                if adaptive_selection:
                    yield self._adaptive_lifecycle_event(
                        phase="failed",
                        selection=adaptive_selection,
                        failure_code="execution_failed",
                        failure_detail=failure_detail,
                    )
                if active_runtime_kind == "coding_runtime":
                    yield self._sse(
                        {
                            "type": "error",
                            "error": f"Workspace coding runtime stream failed: {failure_detail}",
                            "error_code": "coding_runtime_stream_error",
                        }
                    )
                else:
                    yield self._sse({"type": "error", "error": str(exc), "error_code": "llm_stream_error"})
                yield self._sse({"type": "done"})
                return

            # Flush any buffered content from the chunker
            for _evt in chunker.flush():
                yield _evt

            tool_intent_recovery_text = streamed_text_accumulated
            if reasoning_text_accumulated.strip():
                _reasoning_recovery_text = reasoning_text_accumulated.strip()
                _stream_recovery_text = streamed_text_accumulated.strip()
                if not _stream_recovery_text:
                    tool_intent_recovery_text = _reasoning_recovery_text
                elif _reasoning_recovery_text not in _stream_recovery_text:
                    tool_intent_recovery_text = f"{_stream_recovery_text}\n\n{_reasoning_recovery_text}"

            control_only_tool_intent = False
            continuation_tool_intents: list[dict[str, Any]] = []
            continuation_visible_content = ""
            artifact_required = bool(
                (context or {}).get("artifact_required")
                or (context or {}).get("artifactRequired")
                or (context or {}).get("require_artifact")
                or (context or {}).get("requireArtifact")
            )
            if code_runtime_recovery_tool_intents:
                continuation_tool_intents = code_runtime_recovery_tool_intents
                control_only_tool_intent = True
                logger.warning(
                    "Recovering Engineering provider-status turn through capability gateway after code-runtime no-output: %s",
                    code_runtime_recovery_reason or "unknown runtime failure",
                )
            if not content_emitted and tool_intent_recovery_text:
                try:
                    _control_intents, _ = self._extract_stream_tool_intent_block(tool_intent_recovery_text)
                    control_only_tool_intent = bool(_control_intents)
                    if control_only_tool_intent:
                        continuation_tool_intents = _control_intents
                except Exception:
                    control_only_tool_intent = False

            if not control_only_tool_intent and tool_intent_recovery_text:
                _declared_intents = self._recover_skill_tool_intents(
                    active_skill_id=_active_skill_id,
                    content=tool_intent_recovery_text,
                    messages=messages,
                )
                if _declared_intents:
                    continuation_tool_intents = _declared_intents
                    control_only_tool_intent = True

            if active_runtime_kind == "coding_runtime" and not content_emitted:
                verified_tool_completion = _engineering_verified_completion_from_tools()
                if verified_tool_completion:
                    if not writing_phase_emitted and not artifact_phase_emitted:
                        writing_phase_emitted = True
                        yield self._sse({"type": "phase", "phase": "writing"})
                    streamed_text_accumulated = verified_tool_completion
                    tool_intent_recovery_text = verified_tool_completion
                    content_emitted = True

            if not control_only_tool_intent and active_runtime_kind != "coding_runtime":
                try:
                    continuation_tool_intents, continuation_visible_content = await self._recover_tool_intent_continuation(
                        context=context,
                        messages=messages,
                        system_prompt=direct_system_prompt,
                        previous_assistant_draft=tool_intent_recovery_text,
                    )
                except Exception as exc:
                    logger.warning("Tool-intent continuation failed: %s", exc, exc_info=True)
                    continuation_tool_intents = []
                    continuation_visible_content = ""
                if continuation_tool_intents and not content_emitted:
                    control_only_tool_intent = True
                if continuation_visible_content and not content_emitted:
                    content_emitted = True
                    streamed_text_accumulated = continuation_visible_content

            if _active_skill_id == "financial_modeling":
                self._log_tool_intent_diagnostics(
                    skill_id=_active_skill_id,
                    skill_name=_active_skill_name,
                    lane=active_stream_lane,
                    domain=domain,
                    stage="post_recovery",
                    streamed_text_accumulated=streamed_text_accumulated,
                    content_emitted=content_emitted,
                    control_only_tool_intent=control_only_tool_intent,
                    continuation_tool_intents=continuation_tool_intents,
                    continuation_visible_content=continuation_visible_content,
                    artifact_required=artifact_required,
                )

            if active_runtime_kind == "coding_runtime" and not content_emitted:
                verified_tool_completion = _engineering_verified_completion_from_tools()
                if verified_tool_completion:
                    if not writing_phase_emitted and not artifact_phase_emitted:
                        writing_phase_emitted = True
                        yield self._sse({"type": "phase", "phase": "writing"})
                    streamed_text_accumulated = verified_tool_completion
                    content_emitted = True

            if (
                not content_emitted
                and not control_only_tool_intent
                and not continuation_tool_intents
            ):
                error_code = "coding_runtime_no_content" if active_runtime_kind == "coding_runtime" else "llm_no_content"
                failure_detail = (
                    "Workspace coding runtime turn ended without assistant response content."
                    if error_code == "coding_runtime_no_content"
                    else "LLM turn ended without assistant response content."
                )
                if engineering_foreground_choreo:
                    with contextlib.suppress(Exception):
                        await _persist_engineering_completion_handoffs(
                            success=False,
                            summary=failure_detail,
                            error_text=failure_detail,
                        )
                await _record_adaptive_failure("execution_failed", failure_detail)
                if adaptive_selection:
                    yield self._adaptive_lifecycle_event(
                        phase="failed",
                        selection=adaptive_selection,
                        failure_code="execution_failed",
                        failure_detail=failure_detail,
                    )
                if _active_skill_id == "financial_modeling":
                    self._log_tool_intent_diagnostics(
                        skill_id=_active_skill_id,
                        skill_name=_active_skill_name,
                        lane=active_stream_lane,
                        domain=domain,
                        stage="no_content_error",
                        streamed_text_accumulated=streamed_text_accumulated,
                        content_emitted=content_emitted,
                        control_only_tool_intent=control_only_tool_intent,
                        continuation_tool_intents=continuation_tool_intents,
                        continuation_visible_content=continuation_visible_content,
                        artifact_required=artifact_required,
                        error_code=error_code,
                    )
                yield self._sse({"type": "error", "error": failure_detail, "error_code": error_code})
                yield self._sse({"type": "done"})
                return

            if content_emitted:
                if adaptive_selection:
                    with contextlib.suppress(Exception):
                        await record_runtime_activation(
                            db,
                            selection=adaptive_selection,
                            skill_execution_id=_skill_execution_id,
                            status=ACTIVATION_STATUS_EXECUTED,
                        )
                    yield self._adaptive_lifecycle_event(phase="executed", selection=adaptive_selection)
                final_content, recovered_artifacts = self._finalize_stream_content(
                    streamed_text_accumulated,
                    active_skill_id=_active_skill_id,
                    prompt_context=prompt,
                )
                verified_tool_completion = _engineering_verified_completion_from_tools()
                if verified_tool_completion and _engineering_content_looks_incomplete(final_content):
                    final_content = verified_tool_completion
                    recovered_artifacts = []
                if continuation_visible_content:
                    final_content = continuation_visible_content
                    recovered_artifacts = []
                elif continuation_tool_intents and (
                    financial_modeling_raw_artifact_blocked
                    or self._looks_like_unfinished_tool_intent_handoff(final_content)
                ):
                    final_content = ""
                    recovered_artifacts = []
                if recovered_artifacts:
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
                        for _evt in self._emit_artifact_events(artifact_payload):
                            yield _evt
                if final_content:
                    yield self._sse({
                        "type": "item.completed",
                        "data": {
                            "item": {
                                "item_id": "item-final",
                                "content": [{"type": "text", "text": final_content}],
                            }
                        },
                    })
                yield self._sse({"type": "phase", "phase": "finalizing"})
                if engineering_foreground_choreo:
                    with contextlib.suppress(Exception):
                        incomplete_engineering_turn = (
                            active_runtime_kind == "coding_runtime"
                            and _engineering_content_looks_incomplete(final_content)
                            and not verified_tool_completion
                            and not continuation_tool_intents
                        )
                        engineering_completion_summary = strip_artifact_markup_for_stream(
                            final_content or streamed_text_accumulated or ""
                        ).strip() or "code-runtime turn completed"
                        await _persist_engineering_completion_handoffs(
                            success=not incomplete_engineering_turn,
                            summary=(
                                "code-runtime stopped before producing requested verification output"
                                if incomplete_engineering_turn
                                else engineering_completion_summary[:500]
                            ),
                            error_text=(
                                "code-runtime stopped before producing requested verification output"
                                if incomplete_engineering_turn
                                else None
                            ),
                        )

            # ── Post-stream capability interceptor ───────────────────────
            # Scan the streamed text for tool_intents JSON blocks. If found,
            # execute deterministic capabilities and surface the raw results
            # as tool_call_result events. This keeps the streaming UX intact
            # for runtimes that do not run a full multi-turn tool loop.
            if (content_emitted or control_only_tool_intent or continuation_tool_intents) and (
                tool_intent_recovery_text or continuation_tool_intents
            ):
                try:
                    _intents, _intent_span = self._extract_stream_tool_intent_block(tool_intent_recovery_text)
                    _recovered_intents: list[dict[str, Any]] = []
                    if not _intents:
                        _recovered_intents = self._recover_skill_tool_intents(
                            active_skill_id=_active_skill_id,
                            content=tool_intent_recovery_text,
                            messages=messages,
                        )
                        _intents = _recovered_intents
                    if not _intents and continuation_tool_intents:
                        _intents = continuation_tool_intents
                    # Always initialize — referenced after the if _intents: block.
                    _cap_completion_texts: list[str] = []
                    _capability_execution_succeeded = False
                    if _intents:
                            if _recovered_intents and not _intent_span and str(_active_skill_id or "").strip() == "send_via_email":
                                _clean_preview = self._strip_send_email_preview_noise(streamed_text_accumulated)
                                if _clean_preview != streamed_text_accumulated:
                                    streamed_text_accumulated = _clean_preview
                                    yield self._sse({"type": "item.completed", "content": _clean_preview})
                            if not _skill_activation_emitted:
                                _skill_activated_event = _build_skill_event("skill_activated")
                                if _skill_activated_event:
                                    logger.info(
                                        "[skill-flow] activated skill=%s name=%s lane=%s domain=%s intents=%d",
                                        _active_skill_id or "?",
                                        _active_skill_name or "?",
                                        active_stream_lane,
                                        domain,
                                        len(_intents),
                                    )
                                    yield _skill_activated_event
                                _skill_activation_emitted = True
                            from app.services.capabilities_gateway import (
                                execute_capability,
                                get_capability_definition,
                                CapabilityExecutionError,
                                normalize_capability_key,
                            )
                            from app.services.chat_capability_manifest import build_capability_scope
                            from app.api.business_scope import BusinessScope, authorize_business_profile_access_or_superadmin

                            _DOMAIN_TO_OPS = {"finance": "finance_ops", "growth": "growth_ops", "engineering": "engineering_ops", "legal": "legal_ops"}
                            _ops = _DOMAIN_TO_OPS.get(domain.strip().lower(), domain) if domain else "finance_ops"
                            _cap_scope = build_capability_scope(
                                context=context or {},
                                business_profile_id=str((context or {}).get("business_profile_id") or ""),
                                ops_domain=_ops,
                                mode="chat",
                            )
                            _hydrate_capability_latest_user_message(_cap_scope)

                            # Resolve business scope for capability execution
                            _auth_scope = None
                            _bp_id = self._resolve_business_profile_id(context)
                            if _bp_id:
                                try:
                                    _profile = await authorize_business_profile_access_or_superadmin(
                                        db=db, business_profile_id=_bp_id, current_user=current_user,
                                    )
                                    _auth_scope = BusinessScope(business_profile_id=_bp_id, profile=_profile)
                                except Exception:
                                    pass

                            for _intent in _intents:
                                if not isinstance(_intent, dict):
                                    continue
                                _raw_key = str(
                                    _intent.get("tool")
                                    or _intent.get("tool_name")
                                    or _intent.get("toolName")
                                    or _intent.get("name")
                                    or ""
                                ).strip()
                                if not _raw_key:
                                    continue
                                _key = self._route_chat_growth_worker_to_choreo(normalize_capability_key(_raw_key) or _raw_key)
                                _args = _intent.get("args")
                                if _args is None and isinstance(_intent.get("arguments"), dict):
                                    _args = _intent.get("arguments")
                                _args = _args or {}
                                _args = self._repair_growth_content_chain_args(
                                    tool_key=_key,
                                    args=dict(_args),
                                    messages=messages,
                                )
                                try:
                                    _defn = get_capability_definition(_key)

                                    if domain.strip().lower() == "growth":
                                        _growth_start_status = _growth_status_update_payload(
                                            _key,
                                            phase="start",
                                            args=_args if isinstance(_args, dict) else None,
                                        )
                                        if _growth_start_status:
                                            yield self._sse({"type": "status_update", **_growth_start_status})

                                    yield self._sse({
                                        "type": "tool_call_start",
                                        "tool_name": _key,
                                        "tool_call_id": f"post_stream_{_key}",
                                    })

                                    _inv, _result = await execute_capability(
                                        db=db,
                                        request=http_request,
                                        current_user=current_user,
                                        key=_key,
                                        scope=_cap_scope,
                                        args=_args,
                                        authorized_scope=_auth_scope,
                                        confirmed=False,
                                    )
                                    await db.commit()
                                    await _persist_post_stream_capability_result(
                                        db,
                                        execution_id=_skill_execution_id,
                                        capability_key=_key,
                                        invocation=_inv,
                                        result=_result,
                                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                                    )

                                    # Emit ext-app cards if the capability produced any
                                    _cards = _result.get("cards") or [] if isinstance(_result, dict) else []
                                    if _cards:
                                        yield self._sse({
                                            "type": "ext_app_cards",
                                            "invocationId": str(_inv.id),
                                            "cards": _cards,
                                            "capability": _key,
                                        })

                                    # Emit UI actions (toasts, navigation, refresh)
                                    _ui_actions = _result.get("uiActions") or [] if isinstance(_result, dict) else []
                                    if _ui_actions:
                                        yield self._sse({
                                            "type": "ui_actions",
                                            "actions": _ui_actions,
                                        })

                                    for _evt in self._emit_capability_artifact_events(_result):
                                        yield _evt

                                    _invocation_id = str(_inv.id) if _inv else ""
                                    _result_with_cards = dict(_result) if isinstance(_result, dict) else {"success": True}
                                    if _cards:
                                        _result_with_cards["_extAppCards"] = _cards
                                        _result_with_cards["_invocationId"] = _invocation_id
                                    yield self._sse({
                                        "type": "tool_call_result",
                                        "tool_name": _key,
                                        "tool_call_id": f"post_stream_{_key}",
                                        "result": _result_with_cards,
                                        "success": bool(_result.get("success")) if isinstance(_result, dict) else True,
                                    })
                                    if not isinstance(_result, dict) or bool(_result.get("success")):
                                        _capability_execution_succeeded = True
                                    if domain.strip().lower() == "growth":
                                        _growth_result_status = _growth_status_update_payload(
                                            _key,
                                            phase="result",
                                            result=_result if isinstance(_result, dict) else None,
                                        )
                                        if _growth_result_status:
                                            yield self._sse({"type": "status_update", **_growth_result_status})

                                    # Collect the capability's message text for post-loop emission.
                                    _cap_msg = self._capability_result_summary_text(
                                        _key,
                                        _result if isinstance(_result, dict) else None,
                                    )
                                    if _cap_msg:
                                        _cap_completion_texts.append(_cap_msg)

                                except CapabilityExecutionError as _exc:
                                    await _update_skill_execution_outcome_durable(
                                        db,
                                        execution_id=_skill_execution_id,
                                        outcome="failed",
                                        capability_keys=[_key],
                                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                                    )
                                    yield self._sse({
                                        "type": "tool_call_error",
                                        "tool_name": _key,
                                        "error": _exc.message if hasattr(_exc, "message") else str(_exc),
                                    })
                                    if domain.strip().lower() == "growth":
                                        _growth_error_status = _growth_status_update_payload(
                                            _key,
                                            phase="error",
                                            error=_exc.message if hasattr(_exc, "message") else str(_exc),
                                        )
                                        if _growth_error_status:
                                            yield self._sse({"type": "status_update", **_growth_error_status})
                                except Exception as _exc:
                                    await _update_skill_execution_outcome_durable(
                                        db,
                                        execution_id=_skill_execution_id,
                                        outcome="failed",
                                        capability_keys=[_key],
                                        execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                                    )
                                    logger.error("Post-stream action failed for %s: %s", _key, _exc, exc_info=True)
                                    yield self._sse({
                                        "type": "tool_call_error",
                                        "tool_name": _key,
                                        "tool_call_id": f"post_stream_{_key}",
                                        "error": f"Action failed: {_exc}",
                                    })
                                    if domain.strip().lower() == "growth":
                                        _growth_error_status = _growth_status_update_payload(
                                            _key,
                                            phase="error",
                                            error=str(_exc),
                                        )
                                        if _growth_error_status:
                                            yield self._sse({"type": "status_update", **_growth_error_status})
                    # Emit a text completion when JSON-only skill output
                    # has no visible prose flanking the capability.
                    if _cap_completion_texts:
                        if _intent_span is None:
                            _should_emit_cap_text = True
                        else:
                            _pre = streamed_text_accumulated[:_intent_span[0]].strip()
                            _post = streamed_text_accumulated[_intent_span[1]:].strip()
                            _should_emit_cap_text = not _pre and not _post
                        if _should_emit_cap_text:
                            logger.info(
                                "[skill-flow] emitting item.completed for JSON-only skill stream skill=%s",
                                _active_skill_id or "?",
                            )
                            yield self._sse({
                                "type": "item.completed",
                                "content": " ".join(_cap_completion_texts),
                            })
                    if (
                        code_runtime_recovery_tool_intents
                        and engineering_foreground_choreo
                        and _capability_execution_succeeded
                    ):
                        with contextlib.suppress(Exception):
                            recovery_summary = (
                                " ".join(_cap_completion_texts).strip()
                                or "Recovered provider status through the capability gateway after code-runtime no-output."
                            )
                            await _persist_engineering_completion_handoffs(
                                success=True,
                                summary=recovery_summary,
                            )
                except ValueError:
                    pass  # No valid tool_intents in response — normal prose

            if _active_skill_id:
                persisted_outcome = await _persist_stream_skill_terminal_outcome(
                    db,
                    execution_id=_skill_execution_id,
                    active_skill_output_format=_active_skill_output_format(context),
                    skill_activated=_skill_activation_emitted,
                    content_emitted=content_emitted,
                    non_text_output_emitted=non_text_output_emitted,
                    execution_time_ms=int((time.monotonic() - stream_started_at) * 1000),
                )
                if persisted_outcome == "no_tool_intent":
                    logger.info(
                        "[skill-flow] no_tool_intent skill=%s name=%s lane=%s domain=%s",
                        _active_skill_id or "?",
                        _active_skill_name or "?",
                        active_stream_lane,
                        domain,
                    )
                    if (
                        _active_skill_id == "financial_modeling"
                        and artifact_required
                        and not non_text_output_emitted
                        and (
                            not content_emitted
                            or self._looks_like_unfinished_tool_intent_handoff(streamed_text_accumulated)
                        )
                    ):
                        yield self._sse(
                            {
                                "type": "error",
                                "error": "Financial Modeling matched this request but the model did not emit the required workbook tool intent. Please retry.",
                                "error_code": "required_tool_intent_missing",
                            }
                        )
                        yield self._sse({"type": "done"})
                        return

            yield self._sse({"type": "done"})
            return

        # Emit an immediate user-facing progress phase while preflight checks run.
        yield self._runtime_selected_event(lane="code-runtime", label="code-runtime")
        yield self._sse({"type": "phase", "phase": "analyzing"})
        _skill_matched_event = _build_skill_event("skill_matched")
        if _skill_matched_event:
            logger.info(
                "[skill-flow] matched skill=%s name=%s lane=sandbox domain=%s",
                _active_skill_id or "?",
                _active_skill_name or "?",
                domain,
            )
            yield _skill_matched_event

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
            if not _skill_activation_emitted:
                _skill_activated_event = _build_skill_event("skill_activated")
                if _skill_activated_event:
                    logger.info(
                        "[skill-flow] activated skill=%s name=%s lane=sandbox domain=%s intents=%d",
                        _active_skill_id or "?",
                        _active_skill_name or "?",
                        domain,
                        len(tool_intents),
                    )
                    yield _skill_activated_event
                _skill_activation_emitted = True
            async for line in self._run_deterministic_tools(
                intents=tool_intents,
                actor_user_id=str(current_user.get("id") or ""),
            ):
                yield line
        elif _active_skill_id:
            logger.info(
                "[skill-flow] no_tool_intent skill=%s name=%s lane=sandbox domain=%s",
                _active_skill_id or "?",
                _active_skill_name or "?",
                domain,
            )

        business_profile_id = self._resolve_business_profile_id(context)
        if should_use_sandbox_stream and business_profile_id is None:
            yield self._sse(
                {
                    "type": "error",
                    "error": "code runtime lane requires context.business_profile_id",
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
                if (
                    is_autumn_not_configured_error(exc)
                    and str(getattr(settings, "ENVIRONMENT", "development")).strip().lower() != "production"
                ):
                    logger.warning(
                        "Billing is not configured; continuing without preflight enforcement customer_id=%s chat_session_id=%s: %s",
                        customer_id,
                        chat_session_id,
                        exc.message,
                    )
                else:
                    yield self._sse(
                        {
                            "type": "error",
                            "error": exc.message or "Billing check failed before starting agent run",
                            "error_code": "billing_unavailable",
                        }
                    )
                    yield self._sse({"type": "done"})
                    return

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
            code_runtime_timeout_seconds = max(
                15,
                int(getattr(settings, "CODE_RUNTIME_TIMEOUT_SECONDS", 0) or 0)
                or int(getattr(settings, "CODE_RUNTIME_TIMEOUT_SECONDS", 90) or 90),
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
                        min(45, code_runtime_timeout_seconds),
                    )
                    or min(45, code_runtime_timeout_seconds)
                ),
            )
            content_emitted = False
            awaiting_agent_input = False
            reasoning_phase_emitted = False
            writing_phase_emitted = False
            artifact_phase_emitted = False
            finalizing_phase_emitted = False
            streamed_text_accumulated = ""
            reasoning_text_accumulated = ""
            runtime_tool_action_count = 0
            non_text_output_emitted = False
            seen_tool_call_ids: set[str] = set()
            chunker = StreamChunker(self._sse)
            artifact_marker_window = ""
            artifact_event_seen = False
            financial_modeling_raw_artifact_blocked = False
            financial_modeling_artifact_required = bool(
                (context or {}).get("artifact_required")
                or (context or {}).get("artifactRequired")
                or (context or {}).get("require_artifact")
                or (context or {}).get("requireArtifact")
            )
            fallback_used = False
            tool_intent_no_visible_timeout_seconds = (
                self._artifact_tool_intent_no_visible_output_timeout_seconds(context)
            )
            tool_intent_no_visible_cutover = self._should_cut_over_artifact_tool_intent_no_visible_output(
                context=context,
                active_source_kind="direct_llm",
            )
            tool_intent_no_visible_started_at = time.monotonic()

            def _wrap_direct_tool_intent_source(
                source: AsyncGenerator[Dict[str, Any], None],
            ) -> AsyncGenerator[Dict[str, Any], None]:
                if not tool_intent_no_visible_cutover:
                    return source
                return self._iter_events_with_idle_timeout(
                    source=source,
                    idle_timeout_seconds=tool_intent_no_visible_timeout_seconds,
                    source_label="direct LLM stream",
                )

            def _direct_tool_intent_no_visible_timed_out() -> bool:
                return (
                    active_source_kind == "direct_llm"
                    and tool_intent_no_visible_cutover
                    and (not content_emitted)
                    and (not artifact_event_seen)
                    and (not non_text_output_emitted)
                    and (not awaiting_agent_input)
                    and (
                        time.monotonic() - tool_intent_no_visible_started_at
                        >= tool_intent_no_visible_timeout_seconds
                    )
                )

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
                    sandbox_session_id, is_new_sandbox = await self._ensure_sandbox_session(
                        db=db,
                        user_id=user_id,
                        business_profile_id=business_profile_id,
                        chat_session_id=chat_session_id,
                        domain=domain,
                        workspace_path=workspace_path,
                    )
                    if is_new_sandbox:
                        await self._bootstrap_sandbox_workspace(
                            db=db,
                            sandbox_session_id=sandbox_session_id,
                            user_id=user_id,
                            business_profile_id=business_profile_id,
                            workspace_path=workspace_path,
                            domain=domain,
                        )
                except CodeRuntimeUnavailableError as exc:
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

                source = code_runtime_service.iter_prompt_events(
                    sandbox_session_id=sandbox_session_id,
                    prompt=prompt,
                    timeout_seconds=code_runtime_timeout_seconds,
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
                        source_label="sandbox stream",
                    )
                else:
                    active_source = source
            else:
                active_source_kind = "direct_llm"
                active_source_started_at = time.monotonic()
                tool_intent_no_visible_started_at = active_source_started_at
                active_source = _wrap_direct_tool_intent_source(
                    self._iter_direct_llm_events(
                        prompt=prompt,
                        system_prompt=system_prompt,
                    )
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
                            and (not non_text_output_emitted)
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
                                if (
                                    str(_active_skill_id or "").strip() == "financial_modeling"
                                    and (financial_modeling_raw_artifact_blocked or "<antartifact" in probe)
                                ):
                                    financial_modeling_raw_artifact_blocked = True
                                    chunker.clear_pending_buffer()
                                    continue
                                if (
                                    str(_active_skill_id or "").strip() == "financial_modeling"
                                    and financial_modeling_artifact_required
                                    and self._looks_like_financial_modeling_generation_handoff(streamed_text_accumulated)
                                ):
                                    chunker.clear_pending_buffer()
                                    break
                                if (not artifact_phase_emitted) and ("<antartifact" in probe):
                                    artifact_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "validating_artifact"})
                                marker_pending = _is_artifact_marker_pending(artifact_marker_window)
                                if (not artifact_phase_emitted) and (not writing_phase_emitted) and (not marker_pending):
                                    writing_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "writing"})
                                content_emitted = True
                                for _evt in chunker.feed(delta):
                                    yield _evt
                            continue

                        if event_type == "item.completed":
                            item = data.get("item") if isinstance(data.get("item"), dict) else event.get("item")
                            completed_text = _extract_text_from_item_payload(item)
                            if completed_text:
                                if str(_active_skill_id or "").strip() == "financial_modeling" and "<antartifact" in completed_text.lower():
                                    financial_modeling_raw_artifact_blocked = True
                                    chunker.clear_pending_buffer()
                                    if not streamed_text_accumulated:
                                        streamed_text_accumulated = completed_text
                                    continue
                                if (
                                    str(_active_skill_id or "").strip() == "financial_modeling"
                                    and financial_modeling_artifact_required
                                    and self._looks_like_financial_modeling_generation_handoff(completed_text)
                                ):
                                    chunker.clear_pending_buffer()
                                    if not streamed_text_accumulated:
                                        streamed_text_accumulated = completed_text
                                    continue
                                if not content_emitted:
                                    if not writing_phase_emitted and not artifact_phase_emitted:
                                        writing_phase_emitted = True
                                        yield self._sse({"type": "phase", "phase": "writing"})
                                    content_emitted = True
                                    streamed_text_accumulated = completed_text
                                    for _evt in chunker.feed(completed_text):
                                        yield _evt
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
                                        chunker.clear_pending_buffer()
                                        yield self._sse({"type": "content", "content": completed_text})
                            continue

                        if event_type in {"artifact_start", "artifact_delta", "artifact_complete", "artifact_error", "widget_block"}:
                            artifact_event_seen = True
                            non_text_output_emitted = True
                            if not artifact_phase_emitted:
                                artifact_phase_emitted = True
                                yield self._sse({"type": "phase", "phase": "validating_artifact"})
                            payload = {"type": event_type}
                            payload.update(data)
                            yield self._sse(payload)
                            continue

                        if event_type == "runtime_checkpoint":
                            checkpoint = data.get("checkpoint") if isinstance(data.get("checkpoint"), dict) else event.get("checkpoint")
                            yield self._sse({"type": "runtime_checkpoint", "checkpoint": checkpoint or {}})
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
                                        "Agent OS runtime did not produce visible output in time. "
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
                            if event_type == "reasoning_delta":
                                if not reasoning_phase_emitted:
                                    reasoning_phase_emitted = True
                                    yield self._sse({"type": "phase", "phase": "reasoning"})
                                reasoning_delta = str(data.get("reasoning") or event.get("reasoning") or "")
                                if reasoning_delta:
                                    reasoning_text_accumulated, _ = self._merge_stream_chunk(
                                        reasoning_text_accumulated,
                                        reasoning_delta,
                                    )
                                # Gate through the client-side budget cap.
                                for _gated_frame in self._gate_reasoning_delta(reasoning_delta):
                                    yield _gated_frame
                            else:
                                payload = {"type": event_type}
                                yield self._sse(payload)
                            if _direct_tool_intent_no_visible_timed_out():
                                logger.warning(
                                    "Direct LLM stream only produced hidden reasoning for %ss; cutting over to tool-intent continuation.",
                                    tool_intent_no_visible_timeout_seconds,
                                )
                                break
                            continue

                        if event_type in {"tool_call_start", "tool_call_result", "tool_call_error"}:
                            non_text_output_emitted = True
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

                        if event_type in {"ext_app_cards", "ui_actions"}:
                            non_text_output_emitted = True
                            payload = {"type": event_type}
                            payload.update(data if data else {k: v for k, v in event.items() if k != "type"})
                            yield self._sse(payload)
                            continue

                        if event_type == "agent_input_request":
                            awaiting_agent_input = True
                            non_text_output_emitted = True
                            yield self._sse({"type": "phase", "phase": "waiting_for_input"})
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
                            message = str(data.get("message") or event.get("error") or "Agent OS prompt failed")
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
                        isinstance(exc, TimeoutError)
                        and active_source_kind == "direct_llm"
                        and tool_intent_no_visible_cutover
                        and (not content_emitted)
                        and (not artifact_event_seen)
                        and (not non_text_output_emitted)
                        and (not awaiting_agent_input)
                    ):
                        logger.warning(
                            "Direct LLM stream produced no visible artifact/tool signal after %ss; cutting over to tool-intent continuation.",
                            tool_intent_no_visible_timeout_seconds,
                        )
                    elif (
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
                        and (not non_text_output_emitted)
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
                    tool_intent_no_visible_started_at = active_source_started_at
                    active_source = _wrap_direct_tool_intent_source(
                        self._iter_direct_llm_events(
                            prompt=prompt,
                            system_prompt=system_prompt,
                        )
                    )
                    continue
                break
        except Exception as exc:
            yield self._sse({"type": "error", "error": str(exc), "error_code": "sandbox_stream_error"})
            yield self._sse({"type": "done"})
            return

        # Flush any buffered content from the chunker
        for _evt in chunker.flush():
            yield _evt

        tool_intent_recovery_text = streamed_text_accumulated
        if reasoning_text_accumulated.strip():
            _reasoning_recovery_text = reasoning_text_accumulated.strip()
            _stream_recovery_text = streamed_text_accumulated.strip()
            if not _stream_recovery_text:
                tool_intent_recovery_text = _reasoning_recovery_text
            elif _reasoning_recovery_text not in _stream_recovery_text:
                tool_intent_recovery_text = f"{_stream_recovery_text}\n\n{_reasoning_recovery_text}"

        control_only_tool_intent = False
        control_only_intents: list[dict[str, Any]] = []
        continuation_tool_intents: list[dict[str, Any]] = []
        continuation_visible_content = ""
        artifact_required = bool(
            (context or {}).get("artifact_required")
            or (context or {}).get("artifactRequired")
            or (context or {}).get("require_artifact")
            or (context or {}).get("requireArtifact")
        )
        if not content_emitted and tool_intent_recovery_text:
            try:
                control_only_intents, _ = self._extract_stream_tool_intent_block(tool_intent_recovery_text)
                control_only_tool_intent = bool(control_only_intents)
                if control_only_tool_intent:
                    continuation_tool_intents = control_only_intents
            except Exception:
                control_only_tool_intent = False
                control_only_intents = []

        if not control_only_tool_intent and tool_intent_recovery_text:
            _declared_intents = self._recover_skill_tool_intents(
                active_skill_id=_active_skill_id,
                content=tool_intent_recovery_text,
                messages=messages,
            )
            if _declared_intents:
                control_only_intents = _declared_intents
                continuation_tool_intents = _declared_intents
                control_only_tool_intent = True

        if not control_only_tool_intent:
            try:
                continuation_tool_intents, continuation_visible_content = await self._recover_tool_intent_continuation(
                    context=context,
                    messages=messages,
                    system_prompt=system_prompt,
                    previous_assistant_draft=tool_intent_recovery_text,
                )
            except Exception as exc:
                logger.warning("Tool-intent continuation failed: %s", exc, exc_info=True)
                continuation_tool_intents = []
                continuation_visible_content = ""
            if continuation_tool_intents and not content_emitted:
                control_only_tool_intent = True
            if continuation_visible_content and not content_emitted:
                content_emitted = True
                streamed_text_accumulated = continuation_visible_content

        if _active_skill_id == "financial_modeling":
            self._log_tool_intent_diagnostics(
                skill_id=_active_skill_id,
                skill_name=_active_skill_name,
                lane=active_source_kind,
                domain=domain,
                stage="post_recovery",
                streamed_text_accumulated=streamed_text_accumulated,
                content_emitted=content_emitted,
                control_only_tool_intent=control_only_tool_intent,
                continuation_tool_intents=continuation_tool_intents,
                continuation_visible_content=continuation_visible_content,
                artifact_required=artifact_required,
            )

        if (
            not content_emitted
            and not non_text_output_emitted
            and not awaiting_agent_input
            and not control_only_tool_intent
            and not continuation_tool_intents
        ):
            error_code = "sandbox_no_content" if decision.mode == "force" else "llm_no_content"
            error_message = (
                "Agent OS turn ended without assistant response content."
                if error_code == "sandbox_no_content"
                else "LLM turn ended without assistant response content."
            )
            if _active_skill_id == "financial_modeling":
                self._log_tool_intent_diagnostics(
                    skill_id=_active_skill_id,
                    skill_name=_active_skill_name,
                    lane=active_source_kind,
                    domain=domain,
                    stage="no_content_error",
                    streamed_text_accumulated=streamed_text_accumulated,
                    content_emitted=content_emitted,
                    control_only_tool_intent=control_only_tool_intent,
                    continuation_tool_intents=continuation_tool_intents,
                    continuation_visible_content=continuation_visible_content,
                    artifact_required=artifact_required,
                    error_code=error_code,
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
            final_content, recovered_artifacts = self._finalize_stream_content(
                streamed_text_accumulated,
                active_skill_id=_active_skill_id,
                prompt_context=prompt,
            )
            if continuation_visible_content:
                final_content = continuation_visible_content
                recovered_artifacts = []
            elif continuation_tool_intents and (
                financial_modeling_raw_artifact_blocked
                or self._looks_like_unfinished_tool_intent_handoff(final_content)
            ):
                final_content = ""
                recovered_artifacts = []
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
                    for _evt in self._emit_artifact_events(artifact_payload):
                        yield _evt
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

            # ── Post-stream capability interceptor ───────────────────────
            # Some runtimes stream plain text containing tool_intents without
            # running a full multi-turn tool loop. Execute those deterministic
            # capabilities here so the chat can still surface live tool results.
            if tool_intent_recovery_text or continuation_tool_intents:
                try:
                    _intents, _intent_span = self._extract_stream_tool_intent_block(tool_intent_recovery_text)
                    _recovered_intents: list[dict[str, Any]] = []
                    if not _intents:
                        _recovered_intents = self._recover_skill_tool_intents(
                            active_skill_id=_active_skill_id,
                            content=tool_intent_recovery_text,
                            messages=messages,
                        )
                        _intents = _recovered_intents
                    if not _intents and continuation_tool_intents:
                        _intents = continuation_tool_intents
                    if _intents:
                            if _recovered_intents and not _intent_span and str(_active_skill_id or "").strip() == "send_via_email":
                                _clean_preview = self._strip_send_email_preview_noise(streamed_text_accumulated)
                                if _clean_preview != streamed_text_accumulated:
                                    streamed_text_accumulated = _clean_preview
                                    yield self._sse({"type": "item.completed", "content": _clean_preview})
                            if not _skill_activation_emitted:
                                _skill_activated_event = _build_skill_event("skill_activated")
                                if _skill_activated_event:
                                    logger.info(
                                        "[skill-flow] activated skill=%s name=%s lane=%s domain=%s intents=%d",
                                        _active_skill_id or "?",
                                        _active_skill_name or "?",
                                        active_source_kind,
                                        domain,
                                        len(_intents),
                                    )
                                    yield _skill_activated_event
                                _skill_activation_emitted = True

                            from app.api.business_scope import BusinessScope, authorize_business_profile_access_or_superadmin
                            from app.services.capabilities_gateway import (
                                CapabilityExecutionError,
                                execute_capability,
                                get_capability_definition,
                                normalize_capability_key,
                            )
                            from app.services.chat_capability_manifest import build_capability_scope

                            _DOMAIN_TO_OPS = {"finance": "finance_ops", "growth": "growth_ops", "engineering": "engineering_ops", "legal": "legal_ops"}
                            _ops = _DOMAIN_TO_OPS.get(domain.strip().lower(), domain) if domain else "finance_ops"
                            _cap_scope = build_capability_scope(
                                context=context or {},
                                business_profile_id=str((context or {}).get("business_profile_id") or ""),
                                ops_domain=_ops,
                                mode="chat",
                            )
                            _hydrate_capability_latest_user_message(_cap_scope)

                            _auth_scope = None
                            _bp_id = self._resolve_business_profile_id(context)
                            if _bp_id:
                                try:
                                    _profile = await authorize_business_profile_access_or_superadmin(
                                        db=db,
                                        business_profile_id=_bp_id,
                                        current_user=current_user,
                                    )
                                    _auth_scope = BusinessScope(business_profile_id=_bp_id, profile=_profile)
                                except Exception:
                                    pass

                            for _intent in _intents:
                                if not isinstance(_intent, dict):
                                    continue
                                _raw_key = str(
                                    _intent.get("tool")
                                    or _intent.get("tool_name")
                                    or _intent.get("toolName")
                                    or _intent.get("name")
                                    or ""
                                ).strip()
                                if not _raw_key:
                                    continue
                                _key = self._route_chat_growth_worker_to_choreo(normalize_capability_key(_raw_key) or _raw_key)
                                _args = _intent.get("args")
                                if _args is None and isinstance(_intent.get("arguments"), dict):
                                    _args = _intent.get("arguments")
                                _args = _args or {}
                                _args = self._repair_growth_content_chain_args(
                                    tool_key=_key,
                                    args=dict(_args),
                                    messages=messages,
                                )
                                try:
                                    get_capability_definition(_key)
                                    runtime_tool_action_count += 1
                                    yield self._sse(
                                        {
                                            "type": "tool_call_start",
                                            "tool_name": _key,
                                            "tool_call_id": f"post_stream_{_key}",
                                        }
                                    )

                                    _inv, _result = await execute_capability(
                                        db=db,
                                        request=http_request,
                                        current_user=current_user,
                                        key=_key,
                                        scope=_cap_scope,
                                        args=_args,
                                        authorized_scope=_auth_scope,
                                        confirmed=False,
                                    )
                                    await db.commit()
                                    await _persist_post_stream_capability_result(
                                        db,
                                        execution_id=_skill_execution_id,
                                        capability_key=_key,
                                        invocation=_inv,
                                        result=_result,
                                        execution_time_ms=int((time.monotonic() - run_started_at) * 1000),
                                    )

                                    _cards = _result.get("cards") or [] if isinstance(_result, dict) else []
                                    if _cards:
                                        yield self._sse(
                                            {
                                                "type": "ext_app_cards",
                                                "invocationId": str(_inv.id),
                                                "cards": _cards,
                                                "capability": _key,
                                            }
                                        )

                                    _ui_actions = _result.get("uiActions") or [] if isinstance(_result, dict) else []
                                    if _ui_actions:
                                        yield self._sse({"type": "ui_actions", "actions": _ui_actions})

                                    for _evt in self._emit_capability_artifact_events(_result):
                                        yield _evt

                                    _invocation_id = str(_inv.id) if _inv else ""
                                    _result_with_cards = dict(_result) if isinstance(_result, dict) else {"success": True}
                                    if _cards:
                                        _result_with_cards["_extAppCards"] = _cards
                                        _result_with_cards["_invocationId"] = _invocation_id
                                    yield self._sse(
                                        {
                                            "type": "tool_call_result",
                                            "tool_name": _key,
                                            "tool_call_id": f"post_stream_{_key}",
                                            "result": _result_with_cards,
                                            "success": bool(_result.get("success")) if isinstance(_result, dict) else True,
                                        }
                                    )
                                except CapabilityExecutionError as _exc:
                                    await _update_skill_execution_outcome_durable(
                                        db,
                                        execution_id=_skill_execution_id,
                                        outcome="failed",
                                        capability_keys=[_key],
                                        execution_time_ms=int((time.monotonic() - run_started_at) * 1000),
                                    )
                                    yield self._sse(
                                        {
                                            "type": "tool_call_error",
                                            "tool_name": _key,
                                            "tool_call_id": f"post_stream_{_key}",
                                            "error": _exc.message if hasattr(_exc, "message") else str(_exc),
                                        }
                                    )
                                except Exception as _exc:
                                    await _update_skill_execution_outcome_durable(
                                        db,
                                        execution_id=_skill_execution_id,
                                        outcome="failed",
                                        capability_keys=[_key],
                                        execution_time_ms=int((time.monotonic() - run_started_at) * 1000),
                                    )
                                    logger.error("Post-stream capability failed for %s: %s", _key, _exc, exc_info=True)
                                    yield self._sse(
                                        {
                                            "type": "tool_call_error",
                                            "tool_name": _key,
                                            "tool_call_id": f"post_stream_{_key}",
                                            "error": f"Action failed: {_exc}",
                                        }
                                    )
                except ValueError:
                    pass

        if not content_emitted and (control_only_tool_intent or continuation_tool_intents):
            _intents = control_only_intents or continuation_tool_intents
            async for _line in _emit_capability_tool_intents(
                _intents,
                lane_label=active_source_kind,
            ):
                yield _line
            if not finalizing_phase_emitted:
                yield self._sse({"type": "phase", "phase": "finalizing"})

        if _active_skill_id:
            persisted_outcome = await _persist_stream_skill_terminal_outcome(
                db,
                execution_id=_skill_execution_id,
                active_skill_output_format=_active_skill_output_format(context),
                skill_activated=_skill_activation_emitted,
                content_emitted=content_emitted,
                non_text_output_emitted=non_text_output_emitted,
                execution_time_ms=int((time.monotonic() - run_started_at) * 1000),
            )
            if persisted_outcome == "no_tool_intent":
                logger.info(
                    "[skill-flow] no_tool_intent skill=%s name=%s lane=%s domain=%s",
                    _active_skill_id or "?",
                    _active_skill_name or "?",
                    active_source_kind,
                    domain,
                )
                if (
                    _active_skill_id == "financial_modeling"
                    and artifact_required
                    and not non_text_output_emitted
                    and (
                        not content_emitted
                        or self._looks_like_unfinished_tool_intent_handoff(streamed_text_accumulated)
                    )
                ):
                    yield self._sse(
                        {
                            "type": "error",
                            "error": "Financial Modeling matched this request but the model did not emit the required workbook tool intent. Please retry.",
                            "error_code": "required_tool_intent_missing",
                        }
                    )
                    yield self._sse({"type": "done"})
                    return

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
