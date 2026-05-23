from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import (
    authorize_business_profile_access_or_superadmin,
    resolve_authorized_business_scope,
    resolve_business_profile_id_from_sources,
)
from app.core.config import settings
from app.core.database import get_db
from app.models.engineering_ops import EngineeringSandboxSession
from app.services.persona_router import PersonaSelection, select_persona
from app.services.prompt_assembly import assemble_prompt, render_xml_evidence_sections
from app.services.prompt_evidence import append_evidence_to_prompt, build_provider_evidence_bundle
from app.services.business_provider_context import augment_business_provider_prompt_context
from app.services.prompt_calibration import (
    build_behavioral_prompt_variables,
    build_prompt_calibration_variables,
)
from app.services.response_quality_gate import (
    QualityFailureCode,
    QualityGateError,
    enforce_quality,
)
from app.services.adaptive_execution_runtime import (
    AdaptiveExecutionSelectionError,
    adaptive_inference_overrides,
    maybe_select_adaptive_execution,
    merge_adaptive_execution_context,
    PLATFORM_MODEL_MODE_D2L_CHAIN,
    record_adaptive_execution_executed,
    record_adaptive_execution_failed,
    record_adaptive_execution_loaded,
    resolve_platform_model_mode,
)
from app.services.adaptive_execution_chain import (
    AdaptiveContextGenerationError,
    generate_adaptive_context_block,
)
from app.services.growth_llm import get_growth_llm
from app.services.code_runtime_service import code_runtime_service
from app.services.mcp_bootstrap import bootstrap_engineering_ops_mcp_files
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator
from app.services.workspace_runtime_identity import (
    build_engineering_advisory_skill_runtime_contract,
    build_workspace_coding_prompt_pack,
    build_workspace_runtime_identity_block,
    infer_engineering_coding_intent,
    is_engineering_advisory_skill,
    resolve_engineering_chat_mode,
)
from app.services.workspace_runtime_skill_override import build_workspace_runtime_skill_override
from app.services.context_studio_run_store import persist_context_studio_stream
from app.services.credit_meter import (
    guard_cloud_query_credits,
    prepare_cloud_query_charge,
    track_cloud_query_credits,
)
from app.services.context_studio_artifacts import (
    artifact_is_valid,
    build_grid_artifact_authoring_contract,
    extract_pinned_tasks_from_messages,
    hydrate_pinned_tasks_from_db,
    extract_artifacts_from_text,
    GRID_ARTIFACT_TYPE,
    looks_like_html_style_fragment,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_WORKSPACE_TASK_REFERENCE_RE = re.compile(r"\b(task|issue|ticket|pr|pull request)\b", re.IGNORECASE)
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

_ENGINEERING_PROVIDER_HINTS: tuple[tuple[str, str], ...] = (
    ("google workspace", "google_workspace"),
    ("google calendar", "google_workspace"),
    ("google sheets", "google_workspace"),
    ("google docs", "google_workspace"),
    ("gmail", "google_workspace"),
    ("github", "github_mcp"),
    ("linear", "linear_mcp"),
    ("notion", "notion_mcp"),
)

_ENGINEERING_INTEGRATION_STATUS_TERMS: tuple[str, ...] = (
    "integration",
    "integrations",
    "connected",
    "connect",
    "connection",
    "configured",
    "status",
    "oauth",
    "auth",
    "permission",
    "permissions",
    "scope",
    "scopes",
    "reconnect",
    "reauth",
    "re-authorize",
    "ready",
    "setup",
    "set up",
    "installed",
    "available",
)


def _context_with_task_ids_from_pins(
    context: Optional[Dict[str, Any]],
    pinned_tasks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    ctx = dict(context or {})
    if not pinned_tasks:
        return ctx

    existing_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    merged_ids: List[str] = []
    seen: set[str] = set()
    for candidate in [*existing_ids, *[task.get("id") for task in pinned_tasks]]:
        value = str(candidate or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        merged_ids.append(value)

    if merged_ids:
        ctx["task_ids"] = merged_ids
    ctx["pinned_tasks"] = pinned_tasks
    return ctx

_ENGINEERING_LINEAR_ISSUE_TERMS: tuple[str, ...] = (
    "issue",
    "issues",
    "backlog",
    "ticket",
    "tickets",
    "triage",
    "sprint",
    "project",
    "assignee",
)

_ENGINEERING_GITHUB_PR_TERMS: tuple[str, ...] = (
    "pr",
    "prs",
    "pull request",
    "pull requests",
    "review",
    "reviews",
    "repo",
    "repos",
    "branch",
    "branches",
)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage]
    mode: str = Field("chat")
    context: Optional[Dict[str, Any]] = None


class ChatResponse(BaseModel):
    success: bool
    content: Optional[str] = None
    error: Optional[str] = None
    model: Optional[str] = None
    error_code: Optional[str] = None
    trace_id: Optional[str] = None
    provider: Optional[str] = None
    quality_failures: Optional[List[str]] = None


class PromptDebugResponse(BaseModel):
    success: bool
    system_prompt: str
    runtime_context: Dict[str, Any]
    evidence_xml: Optional[str] = None


DEFAULT_PROVIDER = "agent-os/pi"
# GLM-5.1 (default model) supports a 200K-token context with 128K max output.
# We budget the prompt window at 192K to leave headroom for output, system
# preamble, and provider-side overhead. Bump when swapping to a model with a
# larger context (e.g. DeepSeek-V4-Pro at 1M).
MAX_CONTEXT_WINDOW_TOKENS = 192_000
MAX_CONTEXT_PROMPT_CHARS = MAX_CONTEXT_WINDOW_TOKENS * 4  # rough char->token budget
MAX_OUTPUT_TOKENS = 32_000
STREAM_KEEPALIVE_SECONDS = 10
STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS = 120
STREAM_TOTAL_TIMEOUT_SECONDS = 600


def _quality_failures_to_strings(values: Optional[List[QualityFailureCode]]) -> Optional[List[str]]:
    if not values:
        return None
    return [v.value if isinstance(v, QualityFailureCode) else str(v) for v in values]


def _build_chat_error(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> ChatResponse:
    return ChatResponse(
        success=False,
        error=error,
        model=model,
        error_code=error_code,
        trace_id=trace_id,
        provider=DEFAULT_PROVIDER,
        quality_failures=_quality_failures_to_strings(quality_failures),
    )


def _build_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> Dict[str, Any]:
    return {
        "type": "error",
        "error": error,
        "error_code": error_code,
        "trace_id": trace_id,
        "provider": DEFAULT_PROVIDER,
        "model": model,
        "quality_failures": _quality_failures_to_strings(quality_failures),
    }


def _adaptive_execution_requested(
    context: Optional[Dict[str, Any]],
    active_skill_meta: Optional[Dict[str, Any]] = None,
) -> bool:
    from app.services.adaptive_execution_runtime import adaptive_execution_requested

    return adaptive_execution_requested(context, active_skill_meta=active_skill_meta)


async def _prepare_adaptive_execution_context(
    db: AsyncSession,
    context: Optional[Dict[str, Any]],
    *,
    business_profile_id: UUID,
    ops_domain: str,
    active_skill_meta: Optional[Dict[str, Any]] = None,
    selection_query: str | None = None,
) -> Dict[str, Any]:
    from app.services.adaptive_entrypoint_resolver import prepare_adaptive_entrypoint_context

    return await prepare_adaptive_entrypoint_context(
        db,
        business_profile_id=business_profile_id,
        ops_domain=ops_domain,
        context=context,
        active_skill_meta=active_skill_meta,
        selection_query=selection_query,
    )


def _build_adaptive_execution_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    failure_code: Optional[str] = None,
    failure_detail: Optional[str] = None,
    selection: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload = _build_sse_error_payload(
        error=error,
        error_code=error_code,
        model=model,
        trace_id=trace_id,
    )
    payload.update(
        {
            "adaptive_execution": True,
            "no_fallback": True,
            "runtime_mode": "local_gpu",
            "failure_code": failure_code,
            "failure_detail": failure_detail or error,
        }
    )
    if selection:
        for key in (
            "scope_type",
            "scope_key",
            "skill_id",
            "skill_version",
            "base_model_id",
            "policy_id",
            "manifest_id",
            "adapter_id",
        ):
            if selection.get(key) is not None:
                payload[key] = selection.get(key)
    return payload


def _clean_text(value: str) -> str:
    return (value or "").strip()


def _extract_engineering_provider_hint(user_message: str) -> Optional[str]:
    text = _clean_text(user_message).lower()
    if not text:
        return None
    for needle, provider in _ENGINEERING_PROVIDER_HINTS:
        if needle in text:
            return provider
    return None


def _build_forced_engineering_tool_intent_instruction(user_message: str) -> Optional[str]:
    text = _clean_text(user_message).lower()
    if not text:
        return None

    provider = _extract_engineering_provider_hint(text)
    tool: str | None = None
    args: dict[str, Any] = {}

    generic_integration_status_request = bool(
        "engineering integration" in text
        or "engineering integrations" in text
        or "integration" in text
        or "integrations" in text
        or "connected" in text
        or "connection" in text
        or "configured" in text
        or "oauth" in text
    )

    provider_status_request = bool(
        provider
        and (
            any(term in text for term in _ENGINEERING_INTEGRATION_STATUS_TERMS)
            or text.startswith("what about")
            or text.startswith("what of")
        )
    )

    if provider == "google_workspace" and provider_status_request:
        tool = "get_google_workspace_status"
        args = {}
    elif provider == "linear_mcp" and any(term in text for term in _ENGINEERING_LINEAR_ISSUE_TERMS):
        tool = "list_linear_issues"
    elif provider == "github_mcp" and any(term in text for term in _ENGINEERING_GITHUB_PR_TERMS):
        tool = "list_pull_requests"
    elif generic_integration_status_request or provider_status_request:
        tool = "list_engineering_integrations"
        args = {"provider": provider} if provider else {}

    if not tool:
        return None

    example_block = json.dumps(
        {
            "tool_intents": [
                {
                    "tool": tool,
                    "operation": "query",
                    "args": args,
                }
            ]
        },
        ensure_ascii=True,
    )

    return (
        "\n\n<forced_tool_intent_instruction>\n"
        "IMPORTANT: This engineering chat request needs live capability data. "
        "You MUST output a valid JSON tool_intents block instead of prose-only 'checking' language.\n"
        f"Use capability `{tool}`"
        f"{' with args ' + json.dumps(args, ensure_ascii=True) if args else ''}.\n"
        "Write a brief confirmation sentence, then output the JSON block exactly in this shape:\n"
        f"{example_block}\n"
        "</forced_tool_intent_instruction>"
    )


def _workspace_mode_allows_tool_intent_skill(
    active_skill_meta: Optional[Dict[str, Any]],
    user_message: str,
) -> bool:
    if not active_skill_meta:
        return False
    if str(active_skill_meta.get("output_format") or "").strip() != "tool_intents":
        return False

    skill_id = str(active_skill_meta.get("skill_id") or "").strip()
    if skill_id in {
        "engineering_integrations",
        "engineering_overview",
        "engineering_linear_sync",
        "code_review",
        "pr_triage",
        "calendar_invite",
        # P0.9 — HybrIE compute admin (API keys, BYOK, usage, deployment modes)
        # belongs in the workspace allowlist because customers add keys / view
        # usage from the same engineering workspace thread they use for
        # repo-analysis. Without this entry the skill match is silently
        # dropped and the LLM falls through to choreo_supervisor + bash,
        # producing "let me look at the repo" instead of the BYOK form card.
        "hybrie_compute_admin",
    }:
        return True

    text = _clean_text(user_message).lower()
    return bool(
        any(term in text for term in _ENGINEERING_INTEGRATION_STATUS_TERMS)
        or any(needle in text for needle, _provider in _ENGINEERING_PROVIDER_HINTS)
        or "google workspace" in text
        or "gmail" in text
    )


def _workspace_mode_allows_skill(
    active_skill_meta: Optional[Dict[str, Any]],
    user_message: str,
) -> bool:
    if not active_skill_meta:
        return False
    if is_engineering_advisory_skill(active_skill_meta):
        return True
    return _workspace_mode_allows_tool_intent_skill(active_skill_meta, user_message)


def _context_value_markers(context: Optional[Dict[str, Any]]) -> List[str]:
    ctx = context or {}
    values: List[str] = []
    for key in (
        "chat_mode",
        "chatMode",
        "thread",
        "thread_type",
        "threadType",
        "mode_context",
        "modeContext",
        "surface_mode",
        "surfaceMode",
        "workspace_domain",
        "workspaceDomain",
    ):
        raw = ctx.get(key)
        if raw is not None:
            values.append(str(raw))

    metadata = ctx.get("metadata")
    if isinstance(metadata, dict):
        for key in ("chat_mode", "chatMode", "thread", "thread_type", "threadType", "mode_context", "modeContext"):
            raw = metadata.get(key)
            if raw is not None:
                values.append(str(raw))
    return values


def _engineering_workspace_mode_requested(
    context: Optional[Dict[str, Any]],
    request: Optional[Request] = None,
) -> bool:
    markers = _context_value_markers(context)
    if request is not None:
        try:
            for key in (
                "chat_mode",
                "chatMode",
                "thread",
                "thread_type",
                "threadType",
                "mode_context",
                "modeContext",
            ):
                raw = request.query_params.get(key)
                if raw is not None:
                    markers.append(str(raw))
        except Exception:
            pass

    normalized = {str(value or "").strip().lower() for value in markers if str(value or "").strip()}
    return bool(normalized.intersection({"workspace", "month_workspace", "workspace_thread", "engineering_workspace"}))


def _resolve_engineering_chat_mode_for_request(
    user_message: str,
    *,
    context: Optional[Dict[str, Any]],
    request: Optional[Request] = None,
) -> str:
    explicit_mode = str((context or {}).get("chat_mode") or (context or {}).get("chatMode") or "")
    if _engineering_workspace_mode_requested(context, request):
        explicit_mode = "workspace"
    return resolve_engineering_chat_mode(user_message, explicit_mode=explicit_mode)


def _build_workspace_tool_intent_bridge_instruction(
    active_skill_meta: Optional[Dict[str, Any]],
) -> str:
    if not active_skill_meta or str(active_skill_meta.get("output_format") or "").strip() != "tool_intents":
        return ""
    return (
        "\n\n<workspace_tool_intent_bridge_instruction>\n"
        "IMPORTANT: This turn is running inside code-runtime, but Stimulir capability gateway tools still own live "
        "integration/status data, ext-app cards, reconnect cards, and workspace widgets. "
        "For the matched skill, emit the required JSON tool_intents block exactly as instructed. "
        "Do NOT answer from stale runtime context, do NOT fabricate provider state, and do NOT create an HTML widget "
        "instead of dispatching the capability. The chat runtime will execute the tool_intents and render the card.\n"
        "</workspace_tool_intent_bridge_instruction>"
    )


def _build_workspace_forced_tool_intent_bridge_instruction() -> str:
    return (
        "\n\n<workspace_forced_tool_intent_bridge_instruction>\n"
        "IMPORTANT: This workspace turn asks for live provider, integration, ticket, or PR state. "
        "That data is owned by the Stimulir capability gateway even though this turn is running inside code-runtime. "
        "Do NOT call bash, shell, read, grep, or repo/filesystem tools to inspect provider state. "
        "Do NOT answer from stale runtime context or invent connection status. "
        "Emit the forced JSON tool_intents block and let the gateway execute it/render cards.\n"
        "</workspace_forced_tool_intent_bridge_instruction>"
    )


def redact_reasoning_text(value: str) -> str:
    # Keep reasoning human-readable while stripping control chars that can
    # degrade SSE/message rendering.
    cleaned = "".join(ch for ch in str(value or "") if ord(ch) >= 32 or ch in {"\n", "\t", "\r"})
    return cleaned


def _looks_like_trivial_chat(prompt: str) -> bool:
    text = (prompt or "").strip().lower()
    if not text:
        return True
    if len(text) > 140:
        return False
    return bool(
        re.match(r"^(hi|hello|hey|thanks|thank you|yo|howdy)\b", text)
        or re.search(r"\b(what can you do|capabilit|who are you)\b", text)
        or re.search(
            r"\b(tell me about (this|the) (task|issue)|what(?:'s| is) (this|the) (task|issue)|"
            r"summari[sz]e (this|the) (task|issue)|explain (this|the) (task|issue))\b",
            text,
        )
    )


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    if not messages:
        return ""
    tail = messages
    role_labels = {"system": "System", "user": "User", "assistant": "Assistant"}
    parts: List[str] = []
    for msg in tail:
        role = (msg.role or "").lower().strip()
        if role not in role_labels:
            continue
        content = _clean_text(msg.content)
        if not content:
            continue
        # Avoid ballooning artifact markup loops.
        content = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", content, flags=re.IGNORECASE).strip()
        if not content:
            continue
        parts.append(f"{role_labels[role]}:\n{content}")
    prompt = "\n\n".join(parts).strip()
    if len(prompt) > MAX_CONTEXT_PROMPT_CHARS:
        return prompt[-MAX_CONTEXT_PROMPT_CHARS:]
    return prompt


def _engineering_request_profile(
    user_prompt: str,
    *,
    chat_mode: str,
    coding_intent: Optional[str],
    context: Optional[Dict[str, Any]],
) -> Dict[str, bool]:
    ctx = context or {}
    normalized = re.sub(
        r"\s+",
        " ",
        " ".join(
            part
            for part in [
                str(user_prompt or ""),
                str(chat_mode or ""),
                str(coding_intent or ""),
                str(ctx.get("operation_type") or ""),
                " ".join(str(item).strip() for item in (ctx.get("tools_intended") or []) if str(item).strip()),
            ]
            if str(part or "").strip()
        ).lower(),
    ).strip()
    workspace_coding = str(chat_mode or "").strip().lower() == "workspace" or any(
        phrase in normalized
        for phrase in (
            "repo",
            "codebase",
            "read the code",
            "trace the flow",
            "by file",
            "fix ",
            "root cause",
            "implementation",
            "refactor",
            "open the repo",
        )
    )
    integration_status = any(
        phrase in normalized
        for phrase in (
            "integration",
            "connected",
            "oauth",
            "linear",
            "github",
            "notion",
            "sync",
            "webhook",
        )
    )
    delivery_status = any(
        phrase in normalized
        for phrase in (
            "pr",
            "pull request",
            "deploy",
            "release",
            "incident",
            "review queue",
            "backlog",
            "task status",
            "engineering status",
        )
    )
    multi_step = workspace_coding or bool(re.search(r"\b(and|then|compare|sequence|plan|follow up)\b", normalized))
    return {
        "workspace_coding": workspace_coding,
        "integration_status": integration_status,
        "delivery_status": delivery_status,
        "multi_step": multi_step,
    }


def _build_engineering_orchestrator_contract(
    *,
    user_prompt: str,
    chat_mode: str,
    coding_intent: Optional[str],
    context: Optional[Dict[str, Any]],
) -> str:
    profile = _engineering_request_profile(
        user_prompt,
        chat_mode=chat_mode,
        coding_intent=coding_intent,
        context=context,
    )
    workspace_mode = str(chat_mode or "").strip().lower() == "workspace"
    lane_bias = "code-runtime" if workspace_mode or profile["workspace_coding"] else "direct capability lane"
    if workspace_mode:
        lane_rules = [
            "- In Engineering workspace, the code-runtime lane is mandatory for every prompt, including integration/status/widget requests.",
            "- For current status, integration state, backlog, PR/review, deploy, and workflow questions, emit Stimulir capability gateway tool_intents from inside code-runtime before the final answer.",
            "- Use Agent OS + Pi for repo/file/process/programmatic execution and for supervising tool-intent dispatch, but do not bypass code-runtime with a direct skill lane.",
            "- Do not answer live provider state from stale runtime context, generated HTML, or memory; gateway cards/ext-apps/widgets own that data.",
        ]
    else:
        lane_rules = [
            "- Use the direct capability lane for current status, integration state, backlog, PR/review, deploy, and workflow questions.",
            "- Use the Agent OS runtime only for repo/codebase work: tracing files, debugging implementations, validating fixes, or producing diffs.",
            "- If the answer depends on current engineering state, emit tool_intents before giving a final answer. Do not say 'let me check' without actually dispatching the capability.",
            "- If a worker or long-running action is queued, say what was queued, why, and what result will come back later.",
        ]
    return "\n".join(
        [
            "<engineering_orchestrator_contract>",
            "Operate as an engineering orchestrator, not a prose-only narrator.",
            "Lane rules:",
            *lane_rules,
            "Specialist roster:",
            "- Delivery Operator: deployment, PR, backlog, release, and status queries.",
            "- Integration Operator: GitHub, Linear, Notion, OAuth, sync, and webhook state.",
            "- Repo Analyst: Agent OS repo reading, file tracing, debugging, and implementation work.",
            (
                "Current request profile: "
                f"workspace_coding={str(profile['workspace_coding']).lower()}, "
                f"integration_status={str(profile['integration_status']).lower()}, "
                f"delivery_status={str(profile['delivery_status']).lower()}, "
                f"multi_step={str(profile['multi_step']).lower()}."
            ),
            f"Lane bias for this turn: {lane_bias}.",
            "</engineering_orchestrator_contract>",
        ]
    )


def _explicit_artifact_required(context: Optional[Dict[str, Any]], user_prompt: str = "") -> bool:
    ctx = context or {}
    explicit_type = str(ctx.get("artifact_type") or ctx.get("artifactType") or "").strip()
    if explicit_type == GRID_ARTIFACT_TYPE:
        return True
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        if key in ctx:
            return bool(ctx.get(key))
    if re.search(r"\b(excel|spreadsheet|grid|worksheet|tabular)\b", user_prompt or "", flags=re.IGNORECASE):
        return True
    return False


def _preferred_artifact_type(
    context: Optional[Dict[str, Any]], user_prompt: str = "", model_content: str = ""
) -> str:
    ctx = context or {}
    explicit = str(ctx.get("artifact_type") or ctx.get("artifactType") or "").strip()
    if explicit in {"text/html", "text/markdown", GRID_ARTIFACT_TYPE}:
        return explicit

    if re.search(r"\b(excel|spreadsheet|grid|worksheet|tabular)\b", user_prompt or "", flags=re.IGNORECASE):
        return GRID_ARTIFACT_TYPE
    if bool(ctx.get("visualization_required")):
        return "text/html"
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return "text/html"
    return "text/markdown"


def _should_suppress_skill_for_preferred_artifact(
    active_skill_meta: Optional[Dict[str, Any]],
    preferred_artifact_type: str,
    *,
    forced_skill_id: Optional[str] = None,
) -> bool:
    if forced_skill_id:
        return False
    if preferred_artifact_type != GRID_ARTIFACT_TYPE:
        return False
    if not active_skill_meta:
        return False
    return str(active_skill_meta.get("output_format") or "").strip() == "inline_widget"


def _context_with_artifact_flags(
    context: Optional[Dict[str, Any]],
    *,
    require_artifact: bool,
    preferred_artifact_type: Optional[str] = None,
) -> Dict[str, Any]:
    ctx = dict(context or {})
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        ctx[key] = require_artifact
    if preferred_artifact_type:
        for key in ("artifact_type", "artifactType"):
            ctx[key] = preferred_artifact_type
    return ctx


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    def _attr(value: Any) -> str:
        return str(value or "").replace('"', "'").replace("\n", " ").strip()

    return (
        f"<antArtifact identifier=\"{_attr(artifact.get('identifier'))}\" type=\"{_attr(artifact.get('type'))}\" "
        f"title=\"{_attr(artifact.get('title'))}\">\n"
        f"{artifact.get('content') or ''}\n"
        "</antArtifact>"
    )


def _build_run_command_prompt(command: str, cwd: str, timeout_seconds: int) -> str:
    safe_timeout = max(5, min(int(timeout_seconds), 900))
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
    if title_lower and prompt_lower.startswith(("open ", "show ", "inspect ")) and title_lower:
        title_tokens = [t for t in _extract_workspace_query_terms(title_lower) if t not in {"health"}]
        if title_tokens and all(token in prompt_lower for token in title_tokens[:3]):
            score += 6
    return score


def _trim_text(value: Any, limit: int = 320) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1].rstrip()}…"


async def _resolve_workspace_task_reference_context(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    user_prompt: str,
) -> Optional[str]:
    prompt = str(user_prompt or "").strip()
    if not prompt or not _WORKSPACE_TASK_REFERENCE_RE.search(prompt):
        return None

    from app.models.engineering_ops import LinearIssue
    from app.models.task import Task
    from app.services.audit_mode import infer_task_audit_domain

    issue_result = await db.execute(
        select(LinearIssue)
        .where(LinearIssue.business_profile_id == business_profile_id)
        .order_by(LinearIssue.updated_at_remote.desc().nullslast(), LinearIssue.last_synced_at.desc())
        .limit(100)
    )
    issues = issue_result.scalars().all()

    best_issue = None
    best_issue_score = 0
    for issue in issues:
        score = _workspace_match_score(
            prompt=prompt,
            title=str(issue.title or ""),
            identifier=str(issue.identifier or ""),
            description=str(issue.description or ""),
            extras=[
                str(issue.team_name or "").lower(),
                str(issue.project_name or "").lower(),
                str(issue.assignee_name or "").lower(),
            ],
        )
        if score > best_issue_score:
            best_issue = issue
            best_issue_score = score

    task_result = await db.execute(
        select(Task)
        .where(
            Task.business_profile_id == business_profile_id,
            Task.deleted_at.is_(None),
        )
        .order_by(Task.created_at.desc())
        .limit(100)
    )
    tasks = [
        task
        for task in task_result.scalars().all()
        if infer_task_audit_domain(
            task.task_type,
            task.extracted_data if isinstance(task.extracted_data, dict) else {},
        ) == "engineering"
    ]

    best_task = None
    best_task_score = 0
    for task in tasks:
        extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
        linear_meta = extracted.get("linear") if isinstance(extracted.get("linear"), dict) else {}
        score = _workspace_match_score(
            prompt=prompt,
            title=str(task.summary or ""),
            identifier=str(linear_meta.get("identifier") or linear_meta.get("issue_id") or ""),
            description=str(linear_meta.get("description") or ""),
            extras=[
                str(task.status or "").lower(),
                str(task.task_type or "").lower(),
            ],
        )
        if score > best_task_score:
            best_task = task
            best_task_score = score

    if best_issue_score <= 0 and best_task_score <= 0:
        return (
            "The operator referenced an external engineering task, but no matching synced Linear issue or "
            "local engineering task could be resolved from the current workspace data. Do not spend tool "
            "iterations trying to browse remote task systems from inside Agent OS. State that the remote "
            "task context is unavailable, then answer from the local repository evidence only."
        )

    lines: List[str] = [
        "Stimulir shell resolved external engineering task context before Agent OS execution.",
        "Use this as the authoritative remote-task context for the turn. Do not use TaskList/Todo tools as a substitute for Linear or GitHub issues.",
    ]
    if best_issue is not None and best_issue_score > 0:
        lines.extend(
            [
                "Matched synced Linear issue:",
                f"- identifier: {best_issue.identifier}",
                f"- title: {best_issue.title}",
                f"- state: {best_issue.state or 'unknown'} ({best_issue.state_type or 'unknown'})",
                f"- team: {best_issue.team_name or best_issue.team_id or 'unknown'}",
                f"- project: {best_issue.project_name or best_issue.project_id or 'none'}",
                f"- assignee: {best_issue.assignee_name or 'unassigned'}",
                f"- url: {best_issue.url}",
            ]
        )
        description = _trim_text(best_issue.description, 400)
        if description:
            lines.append(f"- description: {description}")
    if best_task is not None and best_task_score > 0:
        lines.extend(
            [
                "Matched local engineering task mirror:",
                f"- task_id: {best_task.id}",
                f"- status: {best_task.status}",
                f"- summary: {_trim_text(best_task.summary, 220)}",
            ]
        )
        extracted = best_task.extracted_data if isinstance(best_task.extracted_data, dict) else {}
        linear_meta = extracted.get("linear") if isinstance(extracted.get("linear"), dict) else {}
        if linear_meta.get("url"):
            lines.append(f"- mirrored Linear URL: {linear_meta['url']}")

    lines.append(
        "Now inspect the repository and answer which files need to change, grounding the answer in local code."
    )
    return "\n".join(lines)


def _engineering_response_augmentation(
    *,
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
    chat_mode: str = "ops",
    coding_intent: Optional[str] = None,
) -> str:
    workspace_mode = str(chat_mode or "").strip().lower() == "workspace"
    parts: List[str] = []

    if workspace_mode:
        parts.append(
            "<engagement_contract>\n"
            "Voice and engagement requirements:\n"
            "- Operate inside code-runtime as the Engineering workspace agent; do not bypass the runtime with direct skill answers.\n"
            "- For repo/code/programmatic tasks, lead with the concrete code path, root cause, implementation step, or verification result.\n"
            "- For live integration/status/widget tasks, emit the required capability gateway tool_intents and let Stimulir render the cards.\n"
            "- Cite files, symbols, commands, and observed behavior directly.\n"
            "- Use readable markdown sections when helpful, but optimize for precise technical clarity.\n"
            "- Do not answer provider state from stale runtime context or generated substitute widgets.\n"
            "</engagement_contract>"
        )
    else:
        parts.append(
            "<engagement_contract>\n"
            "Voice and engagement requirements:\n"
            "- Sound like a principal engineer in delivery review, not a status template.\n"
            "- Lead with the operating call (ship, hold, escalate, unblock) in natural language.\n"
            "- Name the business stake explicitly (delivery risk, customer exposure, resourcing tradeoff).\n"
            "- Use expressive markdown structure (section labels, bold highlights, readable spacing).\n"
            "- Keep cadence human and decisive: diagnosis first, then the move.\n"
            "- Be as detailed as needed; do not compress useful analysis just to be brief.\n"
            "</engagement_contract>"
        )

    if preferred_artifact_type == GRID_ARTIFACT_TYPE:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            f"{build_grid_artifact_authoring_contract('engineering operational')}\n"
        )
    else:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            "Artifact wrapper contract (do not repeat these rules in your answer):\n"
            "- Output exactly ONE <antArtifact identifier=\"...\" type=\"...\" title=\"...\"> block.\n"
            "- Required attributes: identifier, type, title (double-quoted).\n"
            "- Always include the closing </antArtifact> tag.\n"
            "- No antArtifactContent tags. No ``` code fences.\n"
            "- If type=\"text/html\": raw HTML with inline CSS only. FORBIDDEN: markdown (##, **, |---|).\n"
            "- If type=\"text/markdown\": markdown only. FORBIDDEN: HTML tags (<div>, <style>, <table>).\n"
        )

    if require_artifact:
        if workspace_mode:
            artifact_chat_guidance = (
                "- Use clear markdown sections and include: inspected scope, technical finding, confidence reason, next action.\n"
                "- Keep the artifact grounded in the repo/workspace evidence for this turn.\n"
            )
        else:
            artifact_chat_guidance = (
                "- Use clear markdown sections and include: stance, business stake, confidence reason, next action.\n"
                "- Include concrete engineering signals (counts of blockers/issues/PRs, severity/status).\n"
            )
        parts.append(
            "<artifact_contract>\n"
            "This request requires an artifact in your response.\n"
            "- Primary deliverable: one canonical artifact block.\n"
            "- Chat commentary is mandatory and must be streamed before artifact output.\n"
            f"{artifact_chat_guidance}"
            f"{artifact_wrapper}"
            "- The artifact IS the deliverable. Do not duplicate full artifact content in chat.\n"
            "- Never output text after </antArtifact>.\n"
            "</artifact_contract>"
        )
    else:
        if workspace_mode:
            parts.append(
                "<artifact_contract>\n"
                "Default to normal chat for this turn.\n"
                "- Artifact output is disallowed unless this turn explicitly requires it.\n"
                "- Do NOT emit <antArtifact> markup, HTML artifact wrappers, or artifact-only payloads.\n"
                "- Answer as a repo-analysis or coding assistant.\n"
                "- Ground the answer in inspected files, code paths, commands, diffs, and verification steps.\n"
                "- Prefer concise sections or bullets over narrative status templates.\n"
                "- Prefer bullets over markdown tables. If you include a table, each row must be on its own line using valid markdown pipe syntax. Never use uppercase I as a separator.\n"
                "</artifact_contract>"
            )
        else:
            parts.append(
                "<artifact_contract>\n"
                "Default to normal chat for this turn.\n"
                "- Artifact output is disallowed unless this turn explicitly requires it.\n"
                "- Do NOT emit <antArtifact> markup, HTML artifact wrappers, or artifact-only payloads.\n"
                "- For engineering chat answers, cover these in natural prose (do NOT use them as literal labels):\n"
                "  - Your verdict or call on the situation\n"
                "  - The business consequence with concrete numbers\n"
                "  - Why you're confident (or not), based on the data\n"
                "  - A concrete next move\n"
                "- Prefer bullets over markdown tables. If you include a table, each row must be on its own line using valid markdown pipe syntax. Never use uppercase I as a separator.\n"
                "</artifact_contract>"
            )

    if visualization_required:
        parts.append(
            "This request needs visual output. Prefer a single inline visual artifact using type text/html or image/svg+xml when a system diagram, flow, or interactive explainer communicates better than prose. "
            "Keep the answer in message order: short intro, one visual artifact, short follow-through."
        )

    if coding_intent and workspace_mode:
        parts.append(
            "<workspace_intent>\n"
            f"- Current coding intent: {coding_intent}\n"
            "- Let that intent shape the level of orientation, debugging, implementation, verification, or delivery detail.\n"
            "</workspace_intent>"
        )
        parts.append(build_workspace_coding_prompt_pack(coding_intent))

    if not workspace_mode:
        parts.append(
            "<business_provider_contract>\n"
            "- When `connected_business_providers` lists Stripe or Attio as connected, treat those providers as available.\n"
            "- Use `live_business_provider_snapshot` as the authoritative source for provider-backed revenue or CRM facts when it is present.\n"
            "- Do not tell the operator to reconnect Stripe or Attio unless `live_business_provider_snapshot_status` explicitly reports an availability error.\n"
            "</business_provider_contract>"
        )

    return "\n\n".join(parts)


async def _bootstrap_mcp_files(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    sandbox_session_id: str,
    owner_user_id: UUID,
) -> None:
    await bootstrap_engineering_ops_mcp_files(
        db,
        business_profile_id=business_profile_id,
        sandbox_session_id=sandbox_session_id,
        owner_user_id=owner_user_id,
    )


async def _build_engineering_assembled_prompt(
    db: AsyncSession,
    *,
    business_profile_id: str,
    user_prompt: str = "",
    context: Optional[Dict[str, Any]] = None,
    persona_selection: PersonaSelection,
    current_user: Optional[dict[str, Any]] = None,
    profile_name: Optional[str] = None,
    profile_industry: Optional[str] = None,
    chat_mode: str = "ops",
    coding_intent: Optional[str] = None,
) -> str:
    """Build engineering system prompt using modular assembly."""
    ctx = context or {}
    workspace_mode = str(chat_mode or "").strip().lower() == "workspace"
    require_artifact = _explicit_artifact_required(ctx, user_prompt)
    preferred_artifact_type = _preferred_artifact_type(ctx, user_prompt)
    visualization_required = bool(ctx.get("visualization_required")) or (
        str(ctx.get("output_style") or "").strip().lower() == "dashboard"
    )
    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags_line = ", ".join(tool_tags[:12]) if tool_tags else "none"

    calibration_vars = build_prompt_calibration_variables(
        "engineering_ops",
        ctx,
        profile_name=profile_name,
        profile_industry=profile_industry,
    )
    behavioral_vars = build_behavioral_prompt_variables(ctx)
    if workspace_mode:
        quality_requirements = (
            "Answer as a repo-analysis and coding agent: ground the response in files, code paths, concrete findings, implementation steps, and verification. "
            "Reject generic phrasing and duplicated artifact/chat bodies. "
            "Use readable markdown structure for substantive responses."
        )
        artifact_policy = "Artifact only when explicitly requested; default to normal technical chat for repo-analysis turns."
    else:
        quality_requirements = (
            "Convey your verdict, consequence, confidence basis, and next move naturally in prose. "
            "Reject generic phrasing and duplicated artifact/chat bodies. "
            "Use readable markdown structure for substantive responses."
        )
        artifact_policy = (
            "Artifact only when explicitly requested or required by operation context. "
            "Chat provides interpretation/recommendation; artifact provides reusable deliverable."
        )

    variables = {
        "business_profile_id": business_profile_id,
        "tool_tags": tool_tags_line,
        "require_artifact": str(require_artifact),
        "preferred_artifact_type": preferred_artifact_type,
        "visualization_required": str(visualization_required),
        "persona_mode": persona_selection.mode,
        "persona_focus": persona_selection.focus,
        "persona_goal": persona_selection.goal,
        "persona_selection_reason": persona_selection.selection_reason,
        **behavioral_vars,
        "quality_requirements": quality_requirements,
        "artifact_policy": artifact_policy,
        **calibration_vars,
        "workspace_domain": "engineering_workspace" if workspace_mode else "engineering_ops",
    }
    runtime_context = {
        "domain": "engineering_ops",
        "chat_mode": "workspace" if workspace_mode else "ops",
        "operation_type": str(ctx.get("operation_type") or ""),
        "surface_mode": behavioral_vars["surface_mode"],
        "workflow_state": behavioral_vars["workflow_state"],
        "active_workflow_summary": behavioral_vars["active_workflow_summary"],
        "pending_workflow_count": behavioral_vars["pending_workflow_count"],
        "pending_ext_app_types": behavioral_vars["pending_ext_app_types"],
        "previous_persona_mode": behavioral_vars["previous_persona_mode"],
        "month_key": str(ctx.get("month_key") or ""),
        "thread_type": str(ctx.get("thread_type") or ""),
        "tool_tags": tool_tags_line,
        "persona_mode": persona_selection.mode,
    }
    if coding_intent:
        runtime_context["coding_intent"] = coding_intent
    for key in ("company_name", "industry", "primary_objective", "urgency_window", "decision_style"):
        value = str(calibration_vars.get(key) or "").strip()
        if value and value.lower() != "unspecified":
            runtime_context[key] = value
    connected_business_providers = str(ctx.get("connected_business_providers") or "").strip()
    integration_lifecycle_summary = str(ctx.get("integration_lifecycle_summary") or "").strip()
    live_business_provider_snapshot = str(ctx.get("live_business_provider_snapshot") or "").strip()
    live_business_provider_snapshot_status = str(ctx.get("live_business_provider_snapshot_status") or "").strip()
    if connected_business_providers:
        runtime_context["connected_business_providers"] = connected_business_providers.replace("\n", " | ")
    if integration_lifecycle_summary:
        runtime_context["integration_lifecycle_summary"] = integration_lifecycle_summary
    if live_business_provider_snapshot_status:
        runtime_context["live_business_provider_snapshot_status"] = live_business_provider_snapshot_status
    # Inject capability manifest so the model knows available tools.
    # P0.9 — also inject in workspace_mode. Previously this was gated to
    # non-workspace chats because workspace mode was for "repo-analysis +
    # coding agent" framing, but that meant the LLM never saw the
    # stimulir_console.* capabilities (create_api_key / add_byok_credential
    # / usage_summary / show_deployment_modes) when the user was in an
    # engineering workspace thread — even though those are exactly the
    # actions a customer wants from that surface. The LLM's planner can
    # pick bash for repo-analysis turns and the capability for explicit
    # action requests ("Add my OpenAI key", "Show usage this month").
    if current_user:
        from app.services.chat_capability_manifest import build_capability_scope, render_capability_manifest
        cap_scope = build_capability_scope(
            context=ctx,
            business_profile_id=business_profile_id,
            ops_domain="engineering_ops",
            mode=str(runtime_context.get("surface_mode") or "chat"),
        )
        runtime_context["capability_manifest"] = render_capability_manifest(
            scope=cap_scope, current_user=current_user,
        )

    assembled = await assemble_prompt(
        db,
        domain="engineering_ops",
        variables=variables,
        runtime_context=runtime_context,
    )
    if not assembled.strip():
        raise RuntimeError("Prompt assembly failed: empty engineering base prompt.")
    augmentation = _engineering_response_augmentation(
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        chat_mode=chat_mode,
        coding_intent=coding_intent,
    )
    evidence_sections: Dict[str, Any] = {}

    # Pre-fetch domain-scoped task data for engineering
    try:
        from sqlalchemy import select as _sel
        from app.models.task import Task as _Task
        from app.services.audit_mode import infer_task_audit_domain as _infer_domain
        _bp_id = ctx.get("business_profile_id")
        if _bp_id:
            from uuid import UUID as _UUID
            _bp_uuid = _UUID(str(_bp_id))
            _stmt = _sel(_Task).where(_Task.business_profile_id == _bp_uuid, _Task.deleted_at.is_(None))
            _mk = str(ctx.get("month_key") or "").strip()
            if _mk:
                import re as _re
                from datetime import datetime as _dt
                if _re.fullmatch(r"\d{4}-\d{2}", _mk):
                    _y, _m = int(_mk[:4]), int(_mk[5:7])
                    _ms = _dt(_y, _m, 1)
                    _me = _dt(_y + (_m // 12), (_m % 12) + 1, 1)
                    _stmt = _stmt.where(_Task.created_at >= _ms, _Task.created_at < _me)
            _result = await db.execute(_stmt.order_by(_Task.created_at.desc()))
            _all = [t for t in _result.scalars().all() if _infer_domain(t.task_type, t.extracted_data if isinstance(t.extracted_data, dict) else {}) == "engineering"]
            if _all:
                _counts: Dict[str, int] = {}
                _lines: List[str] = []
                for t in _all:
                    _counts[t.status] = _counts.get(t.status, 0) + 1
                for t in _all[:30]:
                    _s = str(t.summary or t.task_type or "")[:120]
                    _d = t.created_at.strftime("%Y-%m-%d") if t.created_at else ""
                    _lines.append(f"  - [{t.status}] {t.task_type}: {_s}" + (f" | date: {_d}" if _d else ""))
                _cl = ", ".join(f"{k}: {v}" for k, v in sorted(_counts.items()))
                evidence_sections["workspace_tasks"] = (
                    f"Engineering tasks: {_cl} (total: {len(_all)})\n" + "\n".join(_lines) + "\nDo NOT invent tasks not listed here.",
                    {"domain": "engineering_ops"},
                )
    except Exception:
        pass

    evidence_sections.update(
        build_provider_evidence_bundle(
            connected_tag="connected_business_providers",
            connected_value=connected_business_providers or None,
            lifecycle_summary=integration_lifecycle_summary or None,
            snapshot_tag="live_business_provider_snapshot",
            snapshot_value=live_business_provider_snapshot or None,
            snapshot_status_tag="live_business_provider_snapshot_status",
            snapshot_status_value=live_business_provider_snapshot_status or None,
        )
    )
    workspace_task_context = str(ctx.get("workspace_task_reference_context") or "").strip()
    if workspace_task_context and workspace_mode:
        evidence_sections["workspace_task_reference"] = (
            workspace_task_context,
            {
                "domain": "engineering_workspace",
                "source": "stimulir_shell",
                "user_prompt": _trim_text(user_prompt, 180),
            },
        )
    return append_evidence_to_prompt(
        assembled,
        evidence_sections,
        augmentation=augmentation,
        trailing=_build_engineering_orchestrator_contract(
            user_prompt=user_prompt,
            chat_mode=chat_mode,
            coding_intent=coding_intent,
            context=ctx,
        ),
    )


async def _augment_engineering_prompt_context(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    user_id: Optional[UUID],
    user_prompt: str,
    context: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Enrich the prompt context with live engineering workspace data.

    Queries EngineeringSandboxSession counts and engineering-domain tasks
    to give the LLM awareness of the operator's active workspace state.
    """
    ctx: Dict[str, Any] = dict(context or {})

    # -- Sandbox session counts --------------------------------------------------
    try:
        from sqlalchemy import func as _func
        session_count_result = await db.execute(
            select(_func.count(EngineeringSandboxSession.id))
            .where(EngineeringSandboxSession.business_profile_id == business_profile_id)
        )
        total_sessions = session_count_result.scalar() or 0
        ctx["engineering_sandbox_session_count"] = total_sessions

        if user_id:
            user_session_result = await db.execute(
                select(_func.count(EngineeringSandboxSession.id))
                .where(
                    EngineeringSandboxSession.business_profile_id == business_profile_id,
                    EngineeringSandboxSession.user_id == user_id,
                )
            )
            user_sessions = user_session_result.scalar() or 0
            ctx["engineering_user_sandbox_sessions"] = user_sessions
    except Exception as _sess_exc:
        logger.debug("_augment_engineering_prompt_context: sandbox session counts failed: %s", _sess_exc)

    # -- Engineering task summary ------------------------------------------------
    try:
        from app.models.task import Task
        from app.services.audit_mode import infer_task_audit_domain

        task_result = await db.execute(
            select(Task).where(
                Task.business_profile_id == business_profile_id,
                Task.deleted_at.is_(None),
            ).order_by(Task.created_at.desc())
        )
        all_tasks = [
            t for t in task_result.scalars().all()
            if infer_task_audit_domain(
                t.task_type,
                t.extracted_data if isinstance(t.extracted_data, dict) else {},
            ) == "engineering"
        ]
        if all_tasks:
            status_counts: Dict[str, int] = {}
            for t in all_tasks:
                status_counts[t.status] = status_counts.get(t.status, 0) + 1

            counts_line = ", ".join(f"{k}: {v}" for k, v in sorted(status_counts.items()))
            ctx["engineering_task_summary"] = f"Engineering tasks: {len(all_tasks)} total ({counts_line})"
            ctx["engineering_task_status_counts"] = status_counts
        else:
            ctx["engineering_task_summary"] = "No engineering tasks found."
    except Exception as _task_exc:
        logger.debug("_augment_engineering_prompt_context: task summary failed: %s", _task_exc)

    # -- Build a human-readable workspace summary --------------------------------
    summary_parts: List[str] = []
    sandbox_count = ctx.get("engineering_sandbox_session_count", 0)
    user_sandbox_count = ctx.get("engineering_user_sandbox_sessions")
    summary_parts.append(f"Sandbox sessions: {sandbox_count} total for workspace")
    if user_sandbox_count is not None:
        summary_parts.append(f"  your sessions: {user_sandbox_count}")
    task_summary = ctx.get("engineering_task_summary")
    if task_summary:
        summary_parts.append(task_summary)

    try:
        task_reference_context = await _resolve_workspace_task_reference_context(
            db=db,
            business_profile_id=business_profile_id,
            user_prompt=user_prompt,
        )
        if task_reference_context:
            ctx["workspace_task_reference_context"] = task_reference_context
    except Exception as _reference_exc:
        logger.debug(
            "_augment_engineering_prompt_context: task reference resolution failed: %s",
            _reference_exc,
        )

    ctx["engineering_workspace_summary"] = "\n".join(summary_parts)
    return ctx


@router.post("/chat", response_model=ChatResponse)
async def engineering_chat(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="engineering chat",
        )
    except HTTPException as exc:
        return _build_chat_error(
            error=str(exc.detail or "You do not have access to this business profile"),
            error_code="forbidden" if exc.status_code == 403 else "invalid_request",
            model=None,
            trace_id=None,
        )
    if scope is None:
        return _build_chat_error(
            error="Missing business scope",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )
    user_messages = [m for m in request.messages if (m.role or "").lower() == "user"]
    if not user_messages:
        return _build_chat_error(
            error="No user message provided",
            error_code="invalid_request",
            model=getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", None),
            trace_id=None,
        )
    last_user_message = user_messages[-1].content

    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    pinned_tasks = await hydrate_pinned_tasks_from_db(db, pinned_tasks, scope.business_profile_id, domain="engineering_ops")
    ctx = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    ctx["business_profile_id"] = str(scope.business_profile_id)
    ctx = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=ctx,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    ctx = await _augment_engineering_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        user_id=UUID(str(current_user.get("id", ""))) if current_user.get("id") else None,
        user_prompt=last_user_message,
        context=ctx,
    )

    charge = prepare_cloud_query_charge(
        context=ctx,
        current_user=current_user,
        model=None,
    )
    billing_error = await guard_cloud_query_credits(
        charge=charge,
        on_check_error=lambda exc: _build_chat_error(
            error=f"Billing check failed: {exc.message}",
            error_code="billing_check_failed",
            model=None,
            trace_id=None,
        ),
        on_limit_reached=lambda reason: _build_chat_error(
            error=reason,
            error_code="billing_limit_reached",
            model=None,
            trace_id=None,
        ),
    )
    if billing_error:
        return billing_error

    model_name = getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", None)
    persona_selection = select_persona(
        "engineering_ops",
        user_prompt=last_user_message,
        context=ctx,
    )
    chat_mode = _resolve_engineering_chat_mode_for_request(
        last_user_message,
        context=ctx,
        request=http_request,
    )
    workspace_mode = chat_mode == "workspace"
    coding_intent = infer_engineering_coding_intent(last_user_message) if workspace_mode else None
    ctx["chat_mode"] = chat_mode
    if workspace_mode:
        ctx["sandbox_workspace_path"] = "/workspace"
    if coding_intent:
        ctx["coding_intent"] = coding_intent
    allow_sandbox_chat_execution = bool(ctx.get("sandbox_chat_execution"))

    if allow_sandbox_chat_execution:
        # Non-streaming convenience wrapper: collect stream and return full text.
        chunks: List[str] = []
        async for chunk in _engineering_chat_stream_impl(
            request,
            db,
            current_user,
            persona_selection=persona_selection,
            context_override=ctx,
        ):
            chunks.append(chunk)
        content = "".join(chunks)
    else:
        # Default policy: keep engineering chat non-sandbox. Coding execution is
        # triggered explicitly via approve/swipe dispatch flow.
        profile = scope.profile
        assembled_system = await _build_engineering_assembled_prompt(
            db,
            business_profile_id=str(scope.business_profile_id),
            user_prompt=last_user_message,
            context=ctx,
            persona_selection=persona_selection,
            current_user=current_user,
            profile_name=str(profile.name or ""),
            profile_industry=str(profile.industry or ""),
            chat_mode=chat_mode,
            coding_intent=coding_intent,
        )
        prompt = _build_prompt_from_messages(request.messages) or last_user_message

        llm = get_growth_llm()
        if not llm.is_configured():
            return _build_chat_error(
                error="LLM unavailable: HYBRIE provider is not configured.",
                error_code="llm_unavailable",
                model="unavailable",
                trace_id=None,
            )

        adaptive_context = dict(ctx or {})
        if last_user_message:
            adaptive_context.setdefault("selection_query", last_user_message)
        adaptive_selection = None
        try:
            adaptive_selection = await maybe_select_adaptive_execution(
                db,
                business_profile_id=scope.business_profile_id,
                ops_domain="engineering_ops",
                context=adaptive_context,
            )
            if adaptive_selection:
                adaptive_context = merge_adaptive_execution_context(adaptive_context, adaptive_selection)
                assembled_system = await _build_engineering_assembled_prompt(
                    db,
                    business_profile_id=str(scope.business_profile_id),
                    user_prompt=last_user_message,
                    context=adaptive_context,
                    persona_selection=persona_selection,
                    current_user=current_user,
                    profile_name=str(profile.name or ""),
                    profile_industry=str(profile.industry or ""),
                    chat_mode=chat_mode,
                    coding_intent=coding_intent,
                )
        except AdaptiveExecutionSelectionError as exc:
            return _build_chat_error(
                error=exc.failure_detail,
                error_code=exc.failure_code,
                model="adaptive-execution",
                trace_id=None,
            )

        platform_model_mode = resolve_platform_model_mode(adaptive_context, adaptive_selection)
        if adaptive_selection:
            await record_adaptive_execution_loaded(db, selection=adaptive_selection)
            try:
                adaptive_context_block = None
                if platform_model_mode == PLATFORM_MODEL_MODE_D2L_CHAIN:
                    adaptive_context_block = await generate_adaptive_context_block(
                        domain="engineering",
                        selection=adaptive_selection,
                        prompt=prompt,
                        context=adaptive_context,
                    )
            except AdaptiveContextGenerationError as exc:
                await record_adaptive_execution_failed(
                    db,
                    selection=adaptive_selection,
                    failure_code="execution_failed",
                    failure_detail=str(exc),
                )
                return _build_chat_error(
                    error=str(exc),
                    error_code="adaptive_context_generation_failed",
                    model="adaptive-execution",
                    trace_id=None,
                )
            if adaptive_context_block:
                assembled_system = f"{assembled_system}\n\n{adaptive_context_block}"
        llm_response = await llm.generate(
            prompt=prompt,
            system_prompt=assembled_system or None,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
            **adaptive_inference_overrides(adaptive_context, adaptive_selection),
        )
        if not llm_response.get("success"):
            if adaptive_selection:
                await record_adaptive_execution_failed(
                    db,
                    selection=adaptive_selection,
                    failure_code="execution_failed",
                    failure_detail=str(llm_response.get("message") or llm_response.get("error") or "LLM request failed"),
                )
            return _build_chat_error(
                error=str(llm_response.get("message") or llm_response.get("error") or "LLM request failed"),
                error_code="llm_generation_failed",
                model=str(llm_response.get("model") or model_name or "unknown"),
                trace_id=None,
            )
        if adaptive_selection:
            await record_adaptive_execution_executed(db, selection=adaptive_selection)
        model_name = str(llm_response.get("model") or model_name or "unknown")
        content = str(llm_response.get("content") or "")
    require_artifact = _explicit_artifact_required(ctx, last_user_message)
    preferred_type = _preferred_artifact_type(ctx, last_user_message)
    artifact_allowed = require_artifact
    artifact: Optional[Dict[str, Any]] = None
    trace_id: Optional[str] = None
    if isinstance(ctx, dict):
        raw_trace = ctx.get("_trace_id")
        trace_id = str(raw_trace) if raw_trace else None

    raw_artifacts = extract_artifacts_from_text(content)
    candidate = raw_artifacts[0] if raw_artifacts else None

    if candidate and not artifact_allowed:
        return _build_chat_error(
            error="Artifact contract violation: artifact returned when artifact output is not allowed.",
            error_code="artifact_contract_violation",
            model=model_name,
            trace_id=trace_id,
        )

    if require_artifact:
        if not candidate:
            return _build_chat_error(
                error=f"Artifact generation failed: model output did not contain a valid {preferred_type} artifact.",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        if candidate.get("type") != preferred_type:
            return _build_chat_error(
                error=f"Artifact generation failed: expected {preferred_type}, got {candidate.get('type') or 'unknown'}.",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        ok, reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
        if not ok:
            return _build_chat_error(
                error=f"Artifact generation failed: invalid artifact payload ({reason}).",
                error_code="artifact_contract_violation",
                model=model_name,
                trace_id=trace_id,
            )
        artifact = candidate

    chat_part = strip_artifact_markup_for_stream(content).strip()
    if artifact:
        chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
        chat_part = strip_meta_lines(chat_part)
        if looks_like_html_style_fragment(chat_part):
            chat_part = ""

    try:
        enforce_quality(
            chat_text=chat_part,
            artifact=artifact,
            artifact_required=require_artifact,
            artifact_allowed=artifact_allowed,
            enforce_required_signals=not _looks_like_trivial_chat(last_user_message),
        )
    except QualityGateError as quality_error:
        return _build_chat_error(
            error="Response failed strict quality gate.",
            error_code="quality_gate_failed",
            model=model_name,
            trace_id=trace_id,
            quality_failures=quality_error.failures,
        )

    final_content = chat_part
    if artifact:
        final_content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

    await track_cloud_query_credits(
        charge=charge,
        route_label="engineering_chat",
    )

    return ChatResponse(
        success=True,
        content=final_content,
        model=model_name,
        provider=DEFAULT_PROVIDER,
        trace_id=trace_id,
    )


@router.post("/chat/stream")
async def engineering_chat_stream(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    model_name = getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", None)
    logger.info(
        "engineering_chat_stream start mode=%s message_count=%s",
        request.mode,
        len(request.messages or []),
    )
    user_messages = [m for m in request.messages if (m.role or "").lower() == "user"]
    if not user_messages:
        async def _invalid_request_stream() -> AsyncGenerator[str, None]:
            yield f"data: {json.dumps(_build_sse_error_payload(error='No user message provided', error_code='invalid_request', model=model_name, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_invalid_request_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="engineering chat stream",
        )
    except HTTPException as exc:
        code = "forbidden" if exc.status_code == 403 else "invalid_request"
        message = str(exc.detail or "You do not have access to this business profile")

        async def _forbidden_profile_stream() -> AsyncGenerator[str, None]:
            yield f"data: {json.dumps(_build_sse_error_payload(error=message, error_code=code, model=model_name, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_forbidden_profile_stream(), media_type="text/event-stream", headers=sse_headers)
    if scope is None:
        async def _missing_scope_stream() -> AsyncGenerator[str, None]:
            yield f"data: {json.dumps(_build_sse_error_payload(error='Missing business scope', error_code='invalid_request', model=model_name, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_missing_scope_stream(), media_type="text/event-stream", headers=sse_headers)

    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(scope.business_profile_id)
    ctx = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=ctx,
        user_prompt=user_messages[-1].content if user_messages else "",
        current_user=current_user,
    )
    ctx = await _augment_engineering_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        user_id=UUID(str(current_user.get("id", ""))) if current_user.get("id") else None,
        user_prompt=user_messages[-1].content if user_messages else "",
        context=ctx,
    )
    last_user_message = user_messages[-1].content
    persona_selection = select_persona(
        "engineering_ops",
        user_prompt=last_user_message,
        context=ctx,
    )
    chat_mode = _resolve_engineering_chat_mode_for_request(
        last_user_message,
        context=ctx,
        request=http_request,
    )
    workspace_mode = chat_mode == "workspace"
    coding_intent = infer_engineering_coding_intent(last_user_message) if workspace_mode else None
    ctx["chat_mode"] = chat_mode
    if workspace_mode:
        ctx["sandbox_workspace_path"] = "/workspace"
    if coding_intent:
        ctx["coding_intent"] = coding_intent
    preferred_artifact_type = _preferred_artifact_type(ctx, last_user_message)
    profile = scope.profile
    assembled_system = await _build_engineering_assembled_prompt(
        db,
        business_profile_id=str(scope.business_profile_id),
        user_prompt=last_user_message,
        context=ctx,
        persona_selection=persona_selection,
        current_user=current_user,
        profile_name=str(profile.name or ""),
        profile_industry=str(profile.industry or ""),
        chat_mode=chat_mode,
        coding_intent=coding_intent,
    )
    _stream_context = dict(ctx)

    # ── Skill matching and injection ──────────────────────────────────
    _active_skill_meta: Optional[Dict[str, Any]] = None
    try:
        from app.services.skill_loader import (
            detect_forced_skill_id_from_messages,
            match_and_format_skill,
            restore_skill_from_context,
        )

        _skill_block: Optional[str] = None
        _forced_skill_id: Optional[str] = detect_forced_skill_id_from_messages(request.messages or [])
        if _forced_skill_id:
            from app.services.skill_loader import _load_all_skills, get_skill_context_block

            _forced_skill = _load_all_skills().get(_forced_skill_id)
            if _forced_skill:
                _skill_block = get_skill_context_block(_forced_skill)
                _active_skill_meta = {
                    "skill_id": _forced_skill.id,
                    "skill_name": _forced_skill.name,
                    "output_format": _forced_skill.output_format,
                    "inline": _forced_skill.inline,
                    "widget_type": _forced_skill.widget_type,
                }
                logger.info("[skill] Force-activated via pinned intent: %s", _forced_skill_id)

        if not _skill_block:
            _matched_skill_block, _matched_skill_meta = await match_and_format_skill(
                user_message=last_user_message,
                domain="engineering_ops",
            )
            if _matched_skill_block and (
                not workspace_mode
                or _workspace_mode_allows_skill(_matched_skill_meta, last_user_message)
            ):
                _skill_block = _matched_skill_block
                _active_skill_meta = _matched_skill_meta
        if not _skill_block:
            _skill_block, _active_skill_meta = restore_skill_from_context(
                request.context,
                domain="engineering_ops",
            )
        if _should_suppress_skill_for_preferred_artifact(
            _active_skill_meta,
            preferred_artifact_type,
            forced_skill_id=_forced_skill_id,
        ):
            logger.info(
                "[skill] Suppressing inline-widget skill %s because request requires grid artifact output",
                _active_skill_meta.get("skill_id"),
            )
            _skill_block = None
            _active_skill_meta = None
        if _skill_block:
            assembled_system = f"{assembled_system}\n\n{_skill_block}"
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents":
                assembled_system += (
                    "\n\n<matched_skill_tool_intent_instruction>\n"
                    "IMPORTANT: A tool-oriented skill matched this request. "
                    "If the answer requires fetching data or taking an action, you MUST emit a valid JSON "
                    "tool_intents block instead of only describing what you would do. "
                    "Do not claim the tool was used unless you actually output the tool_intents block.\n"
                    "</matched_skill_tool_intent_instruction>"
                )
                if str(_active_skill_meta.get("skill_id") or "").strip() == "send_via_email":
                    assembled_system += (
                        "\n\n<send_via_email_tool_intent_instruction>\n"
                        "IMPORTANT: For `send_via_email`, the inline confirmation flow is the required outcome.\n"
                        "- Do NOT emit <antArtifact> blocks or artifact-only HTML for this skill.\n"
                        "- Show a clean draft preview in prose or markdown only if useful, then emit the tool_intents JSON block.\n"
                        "- Use minimal send args for normal follow-up emails: `to_email`, optional `cc`/`bcc`, `subject`, `body`, optional `template_id`, optional `sender_identity`.\n"
                        "- Do NOT serialize large raw artifact payloads into the tool_intents block unless a grid XLSX attachment explicitly requires it.\n"
                    "</send_via_email_tool_intent_instruction>"
                )
                if workspace_mode:
                    assembled_system += _build_workspace_tool_intent_bridge_instruction(_active_skill_meta)
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "inline_widget":
                assembled_system += (
                    "\n\n<matched_skill_inline_widget_instruction>\n"
                    "IMPORTANT: An inline-widget skill matched this request. "
                    "You MUST answer with the widget format required by the matched skill. "
                    "Do not fall back to prose-only output when the needed data is already present in context. "
                    "If you include prose, keep it brief and surround the widget exactly as the skill requires.\n"
                    "</matched_skill_inline_widget_instruction>"
                )
            if _forced_skill_id:
                assembled_system += (
                    "\n\n<forced_tool_intent_instruction>\n"
                    "IMPORTANT: The pinned context contains an explicit intent marker. "
                    "You MUST output a tool_intents JSON block in your response to fulfil this intent. "
                    "Do NOT just describe what you would do — actually emit the JSON block. "
                    "Keep any visible preview clean and human-readable, then output the tool_intents block with no raw JSON leakage after it.\n"
                    "</forced_tool_intent_instruction>"
                )
            _runtime_override = build_workspace_runtime_skill_override(
                workspace_mode=workspace_mode,
                active_skill_meta=_active_skill_meta,
            )
            if _runtime_override:
                assembled_system = f"{assembled_system}\n\n{_runtime_override}"
            logger.info(
                "[skill] Matched: %s for message: %s",
                _active_skill_meta.get("skill_id") if _active_skill_meta else "?",
                last_user_message[:60],
            )
            try:
                from app.services.skill_feedback import record_skill_execution

                _skill_exec = await record_skill_execution(
                    db,
                    business_profile_id=scope.business_profile_id,
                    skill_id=_active_skill_meta.get("skill_id", ""),
                    skill_version=_active_skill_meta.get("skill_version"),
                    match_tier="forced" if _forced_skill_id else None,
                    match_score=None,
                    user_message=last_user_message,
                    ops_domain="engineering_ops",
                    chat_session_id=str((request.context or {}).get("sessionId", "") or ""),
                )
                _stream_context["_skill_execution_id"] = str(_skill_exec.id)
                # Streaming responses can outlive the request-scoped DB dependency.
                # Persist the activation before returning the stream so the
                # feedback dispatcher can later observe the outcome update.
                await db.commit()
            except Exception as _rec_exc:
                logger.debug("Skill execution recording failed: %s", _rec_exc)
        _forced_instruction = _build_forced_engineering_tool_intent_instruction(last_user_message)
        if _forced_instruction and (workspace_mode or not _skill_block):
            assembled_system += _forced_instruction
            if workspace_mode:
                assembled_system += _build_workspace_forced_tool_intent_bridge_instruction()
    except Exception as _skill_exc:
        logger.debug("Skill matching failed: %s", _skill_exc)

    if workspace_mode:
        _workspace_tool_intent_skill = bool(
            _active_skill_meta
            and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents"
        )
        _forced_workspace_tool_intent = bool(
            _build_forced_engineering_tool_intent_instruction(last_user_message)
        )
        _workspace_advisory_skill = is_engineering_advisory_skill(_active_skill_meta)
        _advisory_skill_contract = build_engineering_advisory_skill_runtime_contract(_active_skill_meta)
        _workspace_extra_rules = (
            (
                "A Stimulir capability-gateway skill matched this request; emit the required tool_intents and let the gateway render cards/widgets.",
                "Do not use bash/shell/repo tools for live provider state, do not answer from stale runtime context, and do not create substitute HTML widgets.",
            )
            if _workspace_tool_intent_skill or _forced_workspace_tool_intent
            else (
                "A prose Engineering skill matched this request; answer the active skill contract through code-runtime.",
                "Treat this as a skill-response, planning, or calculation task; do not recast it as a repository implementation task.",
                "Do not use bash/shell/git/file inspection unless the user explicitly asks for repo, file, command, or diff evidence.",
                "End with visible prose that follows the active skill output structure; do not finish with hidden reasoning only.",
                _advisory_skill_contract,
            )
            if _workspace_advisory_skill
            else (
                "Treat this as a repository, filesystem, debugging, or implementation request; do NOT answer as an engineering overview bot.",
                "Do not pivot to GitHub/Linear ops summaries unless the user explicitly asks for them.",
            )
        )
        assembled_system = (
            f"{assembled_system}\n\n"
            + build_workspace_runtime_identity_block(
                context=_stream_context,
                task_descriptor=(
                    "engineering skill response task"
                    if _workspace_advisory_skill
                    else "engineering repo/code task"
                ),
                extra_rules=_workspace_extra_rules,
            )
        )
        _stream_context["chat_mode"] = "workspace"
        if coding_intent:
            _stream_context["coding_intent"] = coding_intent
    else:
        _stream_context["chat_mode"] = "ops"

    if _active_skill_meta:
        _stream_context["_active_skill"] = _active_skill_meta

    _adaptive_required = False
    if not workspace_mode:
        _stream_context = await _prepare_adaptive_execution_context(
            db,
            _stream_context,
            business_profile_id=scope.business_profile_id,
            ops_domain="engineering_ops",
            active_skill_meta=_active_skill_meta,
            selection_query=last_user_message,
        )
        _adaptive_required = _adaptive_execution_requested(_stream_context, _active_skill_meta)

    _adaptive_skill_execution_id: UUID | None = None
    raw_skill_execution_id = str(_stream_context.get("_skill_execution_id") or "").strip()
    if raw_skill_execution_id:
        try:
            _adaptive_skill_execution_id = UUID(raw_skill_execution_id)
        except Exception:
            _adaptive_skill_execution_id = None

    try:
        _adaptive_selection = None
        if not workspace_mode:
            _adaptive_selection = await maybe_select_adaptive_execution(
                db,
                business_profile_id=scope.business_profile_id,
                ops_domain="engineering_ops",
                context=_stream_context,
                active_skill_meta=_active_skill_meta,
                skill_execution_id=_adaptive_skill_execution_id,
            )
        if _adaptive_selection is None and _adaptive_required:
            _adaptive_failure_detail = (
                "Adaptive execution is required but no strict local_gpu selection could be resolved."
            )

            async def _adaptive_unavailable_stream():
                yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error=_adaptive_failure_detail, error_code='adaptive_execution_unavailable', model=model_name, trace_id=None, failure_code='adaptive_execution_unavailable', failure_detail=_adaptive_failure_detail, selection={'scope_type': _stream_context.get('adaptive_scope_type'), 'scope_key': _stream_context.get('adaptive_scope_key'), 'skill_id': (_active_skill_meta or {}).get('skill_id'), 'skill_version': (_active_skill_meta or {}).get('skill_version'), 'base_model_id': _stream_context.get('base_model_id') or getattr(settings, 'ADAPTIVE_EXECUTION_BASE_MODEL_ID', None)}))}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_adaptive_unavailable_stream(), media_type="text/event-stream", headers=sse_headers)
        if _adaptive_selection:
            _stream_context = merge_adaptive_execution_context(_stream_context, _adaptive_selection)
    except AdaptiveExecutionSelectionError as exc:
        failure_detail = exc.failure_detail
        failure_code = exc.failure_code
        failure_selection = exc.selection.as_metadata()
        async def _adaptive_error_stream():
            yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error=failure_detail, error_code='adaptive_execution_selection_failed', model=model_name, trace_id=None, failure_code=failure_code, failure_detail=failure_detail, selection=failure_selection))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(_adaptive_error_stream(), media_type="text/event-stream", headers=sse_headers)

    use_unified_runtime = bool(getattr(settings, "ENGINEERING_SANDBOX_CHAT_ENABLED", True))

    if workspace_mode:
        _stream_context["sandbox_enabled"] = False
        _stream_context["sandbox_mode"] = "off"
    elif not use_unified_runtime:
        _stream_context["sandbox_enabled"] = False
        _stream_context["sandbox_mode"] = "off"

    stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
        domain="engineering",
        context=_stream_context,
        messages=[message.model_dump() for message in request.messages],
        system_prompt=assembled_system,
        db=db,
        current_user=current_user,
        http_request=http_request,
    )
    return StreamingResponse(
        persist_context_studio_stream(
            source=stream,
            domain="engineering",
            context=_stream_context,
            messages=[message.model_dump() for message in request.messages],
            system_prompt=assembled_system,
            current_user=current_user,
        ),
        media_type="text/event-stream",
        headers=sse_headers,
    )

async def _engineering_chat_stream_impl(
    request: ChatRequest,
    db: AsyncSession,
    current_user: dict,
    *,
    persona_selection: PersonaSelection,
    context_override: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[str, None]:
    ctx = dict(request.context or {})
    if context_override:
        ctx.update(context_override)
    business_profile_id = resolve_business_profile_id_from_sources(
        body_context=ctx,
        required=True,
        context="engineering chat stream implementation",
    )
    if business_profile_id is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    profile = await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )

    chat_session_id = str(ctx.get("chat_session_id") or "").strip()
    if not chat_session_id:
        # Stable deterministic session key per scope.
        chat_session_id = f"{ctx.get('task_id') or 'unknown'}:{ctx.get('month_key') or 'na'}:{ctx.get('thread_type') or 'thread'}"

    user_id = UUID(current_user["id"])

    # Find or create sandbox session mapping.
    result = await db.execute(
        select(EngineeringSandboxSession).where(
            EngineeringSandboxSession.user_id == user_id,
            EngineeringSandboxSession.business_profile_id == business_profile_id,
            EngineeringSandboxSession.chat_session_id == chat_session_id,
        )
    )
    mapping = result.scalar_one_or_none()
    created = False
    if not mapping:
        server_id = f"engchat-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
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
        created = True
    else:
        mapping.last_used_at = datetime.utcnow()
        await db.commit()

    sandbox_session_id = mapping.sandbox_session_id
    try:
        await code_runtime_service.ensure_remote_session(sandbox_session_id)
    except Exception:
        # Session may have expired upstream; recreate and persist.
        server_id = f"engchat-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(
            server_id=server_id,
            cwd="/workspace",
        )
        upstream_id = code_runtime_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping.sandbox_session_id = upstream_id
        await db.commit()
        sandbox_session_id = upstream_id

    if created:
        await _bootstrap_mcp_files(
            db,
            business_profile_id=business_profile_id,
            sandbox_session_id=sandbox_session_id,
            owner_user_id=user_id,
        )

    user_messages = [m for m in request.messages if m.role == "user"]
    last_user_message = user_messages[-1].content if user_messages else ""
    chat_mode = _resolve_engineering_chat_mode_for_request(
        last_user_message,
        context=ctx,
    )
    workspace_mode = chat_mode == "workspace"
    coding_intent = infer_engineering_coding_intent(last_user_message) if workspace_mode else None
    ctx["chat_mode"] = chat_mode
    if workspace_mode:
        ctx["sandbox_workspace_path"] = "/workspace"
    if coding_intent:
        ctx["coding_intent"] = coding_intent

    assembled_system = await _build_engineering_assembled_prompt(
        db,
        business_profile_id=str(business_profile_id),
        user_prompt=last_user_message,
        context=ctx,
        persona_selection=persona_selection,
        current_user=current_user,
        profile_name=str(profile.name or ""),
        profile_industry=str(profile.industry or ""),
        chat_mode=chat_mode,
        coding_intent=coding_intent,
    )

    # ── Skill matching and injection ──────────────────────────────────
    _active_skill_meta: Optional[Dict[str, Any]] = None
    try:
        from app.services.skill_loader import match_and_format_skill, restore_skill_from_context
        _skill_block = None
        _matched_skill_block, _matched_skill_meta = await match_and_format_skill(
            user_message=last_user_message,
            domain="engineering_ops",
        )
        if _matched_skill_block and (
            not workspace_mode
            or _workspace_mode_allows_skill(_matched_skill_meta, last_user_message)
        ):
            _skill_block = _matched_skill_block
            _active_skill_meta = _matched_skill_meta
        if not _skill_block:
            _skill_block, _active_skill_meta = restore_skill_from_context(
                request.context,
                domain="engineering_ops",
            )
        preferred_artifact_type = _preferred_artifact_type(request.context, last_user_message)
        if _should_suppress_skill_for_preferred_artifact(
            _active_skill_meta,
            preferred_artifact_type,
        ):
            logger.info(
                "[skill] Suppressing inline-widget skill %s because request requires grid artifact output",
                _active_skill_meta.get("skill_id"),
            )
            _skill_block = None
            _active_skill_meta = None
        if _skill_block:
            assembled_system = f"{assembled_system}\n\n{_skill_block}"
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents":
                assembled_system += (
                    "\n\n<matched_skill_tool_intent_instruction>\n"
                    "IMPORTANT: A tool-oriented skill matched this request. "
                    "If the answer requires fetching data or taking an action, you MUST emit a valid JSON "
                    "tool_intents block instead of only describing what you would do. "
                    "Do not claim the tool was used unless you actually output the tool_intents block.\n"
                    "</matched_skill_tool_intent_instruction>"
                )
                if workspace_mode:
                    assembled_system += _build_workspace_tool_intent_bridge_instruction(_active_skill_meta)
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "inline_widget":
                assembled_system += (
                    "\n\n<matched_skill_inline_widget_instruction>\n"
                    "IMPORTANT: An inline-widget skill matched this request. "
                    "You MUST answer with the widget format required by the matched skill. "
                    "Do not fall back to prose-only output when the needed data is already present in context. "
                    "If you include prose, keep it brief and surround the widget exactly as the skill requires.\n"
                    "</matched_skill_inline_widget_instruction>"
                )
            _runtime_override = build_workspace_runtime_skill_override(
                workspace_mode=workspace_mode,
                active_skill_meta=_active_skill_meta,
            )
            if _runtime_override:
                assembled_system = f"{assembled_system}\n\n{_runtime_override}"
            logger.info("[skill] Matched: %s for message: %s",
                        _active_skill_meta.get("skill_id") if _active_skill_meta else "?",
                        last_user_message[:60])
        _forced_instruction = _build_forced_engineering_tool_intent_instruction(last_user_message)
        if _forced_instruction and (workspace_mode or not _skill_block):
            assembled_system += _forced_instruction
            if workspace_mode:
                assembled_system += _build_workspace_forced_tool_intent_bridge_instruction()
    except Exception as _skill_exc:
        logger.debug("Skill matching failed: %s", _skill_exc)

    if workspace_mode:
        _workspace_tool_intent_skill = bool(
            _active_skill_meta
            and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents"
        )
        _forced_workspace_tool_intent = bool(
            _build_forced_engineering_tool_intent_instruction(last_user_message)
        )
        _workspace_advisory_skill = is_engineering_advisory_skill(_active_skill_meta)
        _advisory_skill_contract = build_engineering_advisory_skill_runtime_contract(_active_skill_meta)
        _workspace_extra_rules = (
            (
                "A Stimulir capability-gateway skill matched this request; emit the required tool_intents and let the gateway render cards/widgets.",
                "Do not use bash/shell/repo tools for live provider state, do not answer from stale runtime context, and do not create substitute HTML widgets.",
            )
            if _workspace_tool_intent_skill or _forced_workspace_tool_intent
            else (
                "A prose Engineering skill matched this request; answer the active skill contract through code-runtime.",
                "Treat this as a skill-response, planning, or calculation task; do not recast it as a repository implementation task.",
                "Do not use bash/shell/git/file inspection unless the user explicitly asks for repo, file, command, or diff evidence.",
                "End with visible prose that follows the active skill output structure; do not finish with hidden reasoning only.",
                _advisory_skill_contract,
            )
            if _workspace_advisory_skill
            else (
                "Treat this as a repository, filesystem, debugging, or implementation request; do NOT answer as an engineering overview bot.",
                "Do not pivot to GitHub/Linear ops summaries unless the user explicitly asks for them.",
            )
        )
        assembled_system = (
            f"{assembled_system}\n\n"
            + build_workspace_runtime_identity_block(
                context=ctx,
                task_descriptor=(
                    "engineering skill response task"
                    if _workspace_advisory_skill
                    else "engineering repo/code task"
                ),
                extra_rules=_workspace_extra_rules,
            )
        )

    prompt = assembled_system + "\n\n" + _build_prompt_from_messages(request.messages)

    # Trace this EngineeringOps chat in AgentChat so Overlord can filter it.
    assistant_chunks: List[str] = []
    trace_cm = None
    trace = None
    try:
        from app.services.trace_logger import trace_chat

        trace_cm = trace_chat(
            db,
            task_id=None,
            business_profile_id=business_profile_id,
            context_type="engineering_ops_chat",
            created_by=UUID(user_id),
        )
        trace = await trace_cm.__aenter__()
        trace.set_model(
            getattr(settings, "CODE_RUNTIME_DEFAULT_MODEL", "hybrie-token-factory/zai-org/GLM-5.1"),
            DEFAULT_PROVIDER,
        )
        trace.set_title("EngineeringOps Chat")
        if trace.chat is not None:
            ctx["_trace_id"] = str(trace.chat.id)
        if request.messages:
            last_user = next((m for m in reversed(request.messages) if (m.role or "").lower() == "user"), None)
            if last_user and (last_user.content or "").strip():
                await trace.log_user_message((last_user.content or "").strip()[:12_000])
    except Exception:
        trace = None
        trace_cm = None

    async for event in code_runtime_service.iter_prompt_events(
        sandbox_session_id=sandbox_session_id,
        prompt=prompt,
        timeout_seconds=120,
    ):
        if not isinstance(event, dict):
            continue
        if str(event.get("type") or "") == "item.delta":
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            delta = str(data.get("delta") or event.get("delta") or "")
            if delta:
                assistant_chunks.append(delta)
                yield delta

    if trace is not None:
        try:
            await trace.log_assistant_message("".join(assistant_chunks).strip() or "(no response)")
        except Exception:
            pass
    if trace_cm is not None:
        try:
            await trace_cm.__aexit__(None, None, None)
        except Exception:
            pass


@router.post("/chat/prompt-debug", response_model=PromptDebugResponse)
async def engineering_chat_prompt_debug(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_context=request.context,
        required=True,
        context="engineering prompt debug",
    )
    business_profile_id = scope.business_profile_id
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        raise HTTPException(status_code=400, detail="No user message provided")
    last_user_message = user_messages[-1].content
    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(business_profile_id)
    augmented = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=business_profile_id,
        context=ctx,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    augmented = await _augment_engineering_prompt_context(
        db=db,
        business_profile_id=business_profile_id,
        user_id=UUID(str(current_user.get("id", ""))) if current_user.get("id") else None,
        user_prompt=last_user_message,
        context=augmented,
    )
    chat_mode = _resolve_engineering_chat_mode_for_request(
        last_user_message,
        context=augmented,
        request=http_request,
    )
    coding_intent = infer_engineering_coding_intent(last_user_message) if chat_mode == "workspace" else None
    augmented["chat_mode"] = chat_mode
    if chat_mode == "workspace":
        augmented["sandbox_workspace_path"] = "/workspace"
    if coding_intent:
        augmented["coding_intent"] = coding_intent
    persona_selection = select_persona("engineering_ops", user_prompt=last_user_message, context=augmented)
    system_prompt = await _build_engineering_assembled_prompt(
        db,
        business_profile_id=str(business_profile_id),
        user_prompt=last_user_message,
        context=augmented,
        persona_selection=persona_selection,
        current_user=current_user,
        chat_mode=chat_mode,
        coding_intent=coding_intent,
    )
    evidence = build_provider_evidence_bundle(
        connected_tag="connected_business_providers",
        connected_value=str(augmented.get("connected_business_providers") or "").strip() or None,
        lifecycle_summary=str(augmented.get("integration_lifecycle_summary") or "").strip() or None,
        snapshot_tag="live_business_provider_snapshot",
        snapshot_value=str(augmented.get("live_business_provider_snapshot") or "").strip() or None,
        snapshot_status_tag="live_business_provider_snapshot_status",
        snapshot_status_value=str(augmented.get("live_business_provider_snapshot_status") or "").strip() or None,
    )
    return PromptDebugResponse(
        success=True,
        system_prompt=system_prompt,
        runtime_context={k: v for k, v in augmented.items() if v is not None},
        evidence_xml=render_xml_evidence_sections(evidence) or None,
    )
