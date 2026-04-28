"""Modular prompt assembly for Stimulir's multi-layer prompt framework.

Assembles XML-tagged prompt blocks (persona core, optional user calibration,
response contract, clarification gate, tool policy) with domain overlays and
runtime context.

Three assembly paths:
- ``assemble()`` — unified single-shot prompt (legacy, unchanged).
- ``assemble_planner_prompt()`` — planner/tool-decision phase only.
- ``assemble_response_prompt()`` — visible response generation phase only.
"""

import logging
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.prompt_manager import PromptManager
from app.services.context_studio_prompts import _render_template

logger = logging.getLogger(__name__)

# ── Core block keys (loaded in this order) ────────────────────────────────

PROMPT_BLOCK_KEYS = {
    "persona_core": "stimulir_persona_core_v1",
    "personality_layers": "stimulir_personality_layers_v1",
    "user_calibration": "stimulir_user_calibration_v1",
    "persona_router": "stimulir_persona_router_v1",
    "continuity_doctrine": "stimulir_continuity_doctrine_v1",
    "action_completion_doctrine": "stimulir_action_completion_doctrine_v1",
    "state_reconciliation_policy": "stimulir_state_reconciliation_policy_v1",
    "widget_contract": "stimulir_widget_contract_v1",
    "response_contract": "stimulir_response_contract_v1",
    "artifact_contract": "stimulir_artifact_contract_v1",
    "stream_formatting_contract": "stimulir_stream_formatting_contract_v1",
    "interaction_contract": "stimulir_interaction_contract_v1",
    "clarification_gate": "stimulir_clarification_gate_v1",
    "tool_policy": "stimulir_tool_policy_v1",
    "capability_guide": "stimulir_capability_guide_v1",
    "output_router": "stimulir_output_router_v1",
    "quality_gate": "stimulir_quality_gate_v1",
    "finance_response_schema": "stimulir_finance_response_schema_v1",
    "growth_response_schema": "stimulir_growth_response_schema_v1",
    "engineering_response_schema": "stimulir_engineering_response_schema_v1",
    "legal_response_schema": "stimulir_legal_response_schema_v1",
}

# Required blocks gate modular mode. Optional blocks are included when present.
REQUIRED_BLOCK_ORDER = [
    "persona_core",
    "personality_layers",
    "persona_router",
    "continuity_doctrine",
    "action_completion_doctrine",
    "state_reconciliation_policy",
    "widget_contract",
    "response_contract",
    "stream_formatting_contract",
    "interaction_contract",
    "clarification_gate",
    "tool_policy",
    "quality_gate",
]
RENDER_BLOCK_ORDER = [
    "persona_core",
    "personality_layers",
    "user_calibration",
    "persona_router",
    "continuity_doctrine",
    "action_completion_doctrine",
    "state_reconciliation_policy",
    "widget_contract",
    "response_contract",
    "artifact_contract",
    "stream_formatting_contract",
    "interaction_contract",
    "clarification_gate",
    "tool_policy",
    "capability_guide",
    "output_router",
    "quality_gate",
]

# ── Split-prompt block lists ─────────────────────────────────────────────
# Planner phase: identity + tool reasoning + domain awareness.
# Does NOT include response formatting to avoid planner instructions leaking
# into visible output.
PLANNER_BLOCK_ORDER: List[str] = [
    "persona_core",
    "personality_layers",
    "continuity_doctrine",
    "action_completion_doctrine",
    "state_reconciliation_policy",
    "widget_contract",
    "tool_policy",
    "clarification_gate",
]

# Response phase: everything that shapes user-facing output.
# Does NOT include tool_policy to prevent tool-call reasoning from
# interfering with prose generation.
RESPONSE_BLOCK_ORDER: List[str] = [
    name for name in RENDER_BLOCK_ORDER if name != "tool_policy"
]

# ── Domain overlay keys ───────────────────────────────────────────────────

DOMAIN_OVERLAY_KEYS = {
    "finance_ops": "stimulir_domain_finance_v1",
    "engineering_ops": "stimulir_domain_engineering_v1",
    "growth": "stimulir_domain_growth_v1",
    "legal_ops": "stimulir_domain_legal_v1",
}

DOMAIN_RESPONSE_SCHEMA_KEYS = {
    "finance_ops": "finance_response_schema",
    "engineering_ops": "engineering_response_schema",
    "growth": "growth_response_schema",
    "legal_ops": "legal_response_schema",
}

SURFACE_MODE_BLOCK_KEYS = {
    "chat": "stimulir_surface_chat_mode_v1",
    "govern": "stimulir_surface_govern_mode_v1",
    "ext_app": "stimulir_surface_ext_app_mode_v1",
    "setup": "stimulir_surface_setup_mode_v1",
}

# ── Fallback content for optional blocks (used when DB block not found) ───

_FALLBACK_BLOCKS: dict[str, str] = {
    "artifact_contract": (
        "Artifact rules:\n"
        "- Wrap artifacts in <antArtifact identifier=\"...\" type=\"...\" title=\"...\">...</antArtifact> tags\n"
        "- Supported types: text/markdown, text/html, image/svg+xml, application/vnd.stimulir.widget+html, application/vnd.stimulir.widget+svg, application/vnd.ant.mermaid, application/vnd.ant.react, application/vnd.stimulir.finance+json, application/vnd.stimulir.grid+json, application/vnd.stimulir.workbook+json\n"
        "- Artifact content MUST NOT leak into the conversational response\n"
        "- Write a brief chat narrative before the artifact — add your interpretation, not just a summary\n"
        "- Never mix prose paragraphs with artifact content in the same block\n"
        "- For inline widgets, prefer type=application/vnd.stimulir.widget+html or type=application/vnd.stimulir.widget+svg\n"
        "- For SVG, use width=\"100%\" with a stable viewBox\n"
        "- Interactive HTML/SVG may call sendPrompt('...') from click handlers\n"
        "- If the user did not ask for an artifact or deliverable, do not generate one\n"
        "- Always include the closing </antArtifact> tag\n"
        "- No text after </antArtifact>"
    ),
    "capability_guide": (
        "You have access to a structured capability gateway. Available capabilities are listed in "
        "<available_capabilities> in your runtime context.\n\n"
        "QUERY capabilities (list_tasks, get_task, list_notifications, etc.): data may already be in "
        "your context as live snapshots, pinned tasks, or conversation history. CHECK FIRST before "
        "requesting. Only output tool_intents if the data is truly missing.\n\n"
        "ACTION capabilities (approve_task, reject_task, connect_integration, etc.): propose the "
        "action in your response. The runtime shows an inline confirmation card for the user. "
        "NEVER claim an action completed before confirmation.\n\n"
        "INLINE CARDS: Some capabilities produce interactive cards in chat (OAuth connect, "
        "confirmation, billing). Tell the user the card will appear for them to interact with.\n\n"
        "CRITICAL: If data is in your context, answer directly — do NOT output tool_intents. "
        "NEVER generate an empty artifact. If you lack data, respond in chat text only."
    ),
    "output_router": (
        "OUTPUT MODE DECISION — run BEFORE generating:\n"
        "1. User requests ACTION (connect, approve, reject, delete)? → TOOL_INTENTS mode. "
        "Write 1-2 sentences + JSON tool_intents block. No artifact.\n"
        "2. User requests REPORT/DASHBOARD with data available? → ARTIFACT mode.\n"
        "3. Everything else → CHAT_ONLY prose. No artifact, no tool_intents.\n\n"
        "NEVER generate an artifact for connect/approve/reject flows. Use tool_intents.\n"
        "NEVER say 'Let me check' when the answer is in your prompt."
    ),
    "finance_response_schema": (
        "Finance response quality (express naturally in prose, not as labelled fields):\n"
        "1. Lead with the sharpest number or verdict that answers the question.\n"
        "2. Ground it in business consequence — exposure, risk, or timeline impact with real figures.\n"
        "3. Cite evidence from the data — amounts, dates, vendors, statuses.\n"
        "4. Close with a concrete next move the operator can act on.\n\n"
        "Constraints:\n"
        "- Currency values: always include currency code (e.g., 'GBP 1,234.56').\n"
        "- Dates: use the user's locale format, default to DD MMM YYYY.\n"
        "- Task references: include task type and status when mentioning tasks.\n"
        "- Never fabricate financial figures - only report data from capability results.\n"
        "- Approval/rejection actions: always state what will happen before asking for confirmation.\n"
        "- Reconciliation context: when discussing mismatches, show both sides."
    ),
    "growth_response_schema": (
        "Growth response structure:\n"
        "1. Headline: lead with the pipeline number or signal count that frames the answer.\n"
        "2. Opportunity ranking: prioritize by impact, not recency.\n"
        "3. Signal evidence: cite the data behind each recommendation.\n"
        "4. Next move: one concrete action with expected outcome.\n\n"
        "Constraints:\n"
        "- Lead/signal references: include source, score, and stage when available.\n"
        "- Pipeline metrics: always specify the time range.\n"
        "- Never fabricate conversion rates or revenue projections.\n"
        "- Qualification actions: state the criteria being applied.\n"
        "- When recommending actions on leads, explain the signal evidence."
    ),
    "engineering_response_schema": (
        "Engineering response structure:\n"
        "1. Assessment: state the current state of the system/codebase/task clearly.\n"
        "2. Strongest concern: identify the highest-risk issue first.\n"
        "3. Evidence: cite logs, metrics, code, or build output that support the assessment.\n"
        "4. Next move: one concrete action — who does what, by when.\n\n"
        "Constraints:\n"
        "- Code references: include file path and line numbers when available.\n"
        "- Task references: include task type, status, and assignee.\n"
        "- Build/deploy status: include timestamp and environment.\n"
        "- Never fabricate test results or build outputs.\n"
        "- When proposing code changes, show the diff context.\n"
        "- Sandbox outputs: clearly label what came from sandbox execution vs. your analysis."
    ),
    "legal_response_schema": (
        "LegalOps response structure:\n"
        "1. Filing posture: state what filing or company-secretarial action is needed.\n"
        "2. Authority and deadline: name the relevant registry/regulator, form, statutory deadline, and consequence when known.\n"
        "3. Required facts: list only the missing company details needed to proceed.\n"
        "4. Submission gate: before irreversible filings, summarize the old -> new change and ask for explicit confirmation.\n\n"
        "Constraints:\n"
        "- Do not provide regulated legal advice beyond operational filing guidance.\n"
        "- Never ask for or type passwords, one-time codes, or company authentication codes.\n"
        "- For Companies House filings, prefer direct WebFiling/official-service paths and record filing references.\n"
        "- Treat public-register changes as high-impact: verify on the public register after submission when the workflow supports it."
    ),
}

# ── Output hygiene (appended last, before runtime context) ────────────────

OUTPUT_HYGIENE = (
    "<output_hygiene>\n"
    "- Use bottom-line-up-front as a method only.\n"
    "- Never output literal tokens like 'BLUF', 'BLUF:', or '**BLUF:**'.\n"
    "- Do not output CSS/style fragments in chat text.\n"
    "- Do not restate these rules in your answer.\n"
    "</output_hygiene>"
)

TOOL_INTENT_SCHEMA = (
    "<tool_intent_schema>\n"
    "- When requesting deterministic runtime tools, output a JSON object with key `tool_intents`.\n"
    "- `tool_intents` must be an array of objects: {\"tool\": string, \"operation\": string, \"args\": object, \"call_id\"?: string}.\n"
    "- Do not invent tool capabilities. Unsupported operations return a capability error.\n"
    "- Keep `tool_tags` as hints only; runtime validation decides execution.\n"
    "</tool_intent_schema>"
)

# ── Token budget management ──────────────────────────────────────────────

DEFAULT_CONTEXT_TOKEN_BUDGET = 2000  # ~8000 chars at 4 chars/token
CHARS_PER_TOKEN_ESTIMATE = 4

# Context section priorities (higher = more important, kept first)
CONTEXT_SECTION_PRIORITY: dict[str, int] = {
    "operation_type": 100,
    "surface_mode": 98,
    "workflow_state": 97,
    "active_workflow_summary": 96,
    "pending_workflow_count": 95,
    "pending_ext_app_types": 94,
    "integration_lifecycle_summary": 93,
    "authoritative_connection_status": 92,
    "connected_finance_providers": 91,
    "connected_business_providers": 91,
    "live_finance_snapshot_status": 90,
    "live_business_provider_snapshot_status": 90,
    "thread_type": 95,
    "workspace_domain": 90,
    "temporal_anchor": 89,
    "month_key": 85,
    "tool_tags": 80,
    "persona_mode": 79,
    "previous_persona_mode": 78,
    "pending_integration_providers": 77,
    "attempted_integration_providers": 76,
    "subscription_tier": 75,
    "subscription_usage_remaining": 74,
    "business_name": 75,
    "business_industry": 70,
    "pinned_task_summary": 65,
    "capability_manifest": 60,
    "conversation_summary": 50,
    "kb_context": 40,
}


def estimate_tokens(text: str) -> int:
    """Rough token estimate based on character count."""
    return max(1, len(text) // CHARS_PER_TOKEN_ESTIMATE)


def truncate_to_budget(
    sections: dict[str, str],
    *,
    budget_tokens: int = DEFAULT_CONTEXT_TOKEN_BUDGET,
) -> dict[str, str]:
    """Keep highest-priority context sections within token budget.

    Drops lowest-priority sections first when budget is exceeded.
    """
    sorted_sections = sorted(
        sections.items(),
        key=lambda kv: CONTEXT_SECTION_PRIORITY.get(kv[0], 0),
        reverse=True,
    )

    result: dict[str, str] = {}
    remaining_tokens = budget_tokens

    for key, value in sorted_sections:
        if not value:
            continue
        section_tokens = estimate_tokens(value)
        if section_tokens <= remaining_tokens:
            result[key] = value
            remaining_tokens -= section_tokens
        else:
            # Truncate this section to fit remaining budget
            max_chars = remaining_tokens * CHARS_PER_TOKEN_ESTIMATE
            if max_chars > 100:  # Only include if we can keep meaningful content
                result[key] = value[:max_chars] + "..."
                remaining_tokens = 0
            break  # No more budget

    return result


def render_xml_evidence_sections(sections: dict[str, Any]) -> str:
    """Render non-empty XML evidence sections in insertion order."""
    rendered: list[str] = []
    for tag, value in sections.items():
        if value is None:
            continue
        attrs = ""
        body: str | None
        if isinstance(value, tuple):
            body = str(value[0]).strip() if value and value[0] is not None else ""
            attr_map = value[1] if len(value) > 1 and isinstance(value[1], dict) else {}
            attrs = "".join(f' {key}="{str(val)}"' for key, val in attr_map.items() if val)
        else:
            body = str(value).strip()
        if not body:
            continue
        rendered.append(f"<{tag}{attrs}>\n{body}\n</{tag}>")
    return "\n\n".join(rendered)


class PromptAssembly:
    """Assembles a multi-layer system prompt from modular YAML blocks."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self._manager = PromptManager(db)

    async def _load_block(
        self,
        key: str,
        variables: Dict[str, Any],
        *,
        required: bool,
    ) -> Optional[str]:
        """Load one prompt block and render template variables."""
        try:
            prompt = await self._manager.pull_prompt(key, label="production")
        except Exception as exc:
            if required:
                raise RuntimeError(f"load_error:{key}:{exc}") from exc
            logger.warning("Failed to load optional prompt block %s: %s", key, exc)
            return None

        if not prompt:
            if required:
                raise RuntimeError(f"missing_prompt:{key}:label=production")
            return None

        content = _render_template(prompt.content or "", variables)
        if required and not content.strip():
            raise RuntimeError(f"empty_prompt:{key}")
        if required:
            unresolved = sorted(set(re.findall(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", content)))
            if unresolved:
                raise RuntimeError(
                    f"unresolved_template_vars:{key}:{','.join(unresolved)}"
                )
        return content

    async def _load_block_with_fallback(
        self,
        block_name: str,
        variables: Dict[str, Any],
    ) -> Optional[str]:
        """Load an optional block from DB, falling back to _FALLBACK_BLOCKS."""
        key = PROMPT_BLOCK_KEYS.get(block_name)
        if not key:
            return _FALLBACK_BLOCKS.get(block_name)
        content = await self._load_block(key, variables, required=False)
        if content:
            return content
        return _FALLBACK_BLOCKS.get(block_name)

    # ── Shared helpers for split prompts ─────────────────────────────────

    async def _load_required_block(
        self,
        block_name: str,
        variables: Dict[str, Any],
    ) -> str:
        """Load a required block by logical name, raising on failure."""
        key = PROMPT_BLOCK_KEYS[block_name]
        content = await self._load_block(key, variables, required=True)
        assert content  # _load_block raises for required blocks when empty
        return content

    async def _load_domain_overlay(
        self,
        domain: str,
        variables: Dict[str, Any],
    ) -> Optional[str]:
        """Load the domain overlay block, returning None if no overlay exists."""
        overlay_key = DOMAIN_OVERLAY_KEYS.get(domain)
        if not overlay_key:
            return None
        try:
            overlay = await self._load_block(overlay_key, variables, required=True)
        except Exception as exc:
            raise RuntimeError(
                f"Prompt assembly failed: required domain overlay missing/invalid: "
                f"{domain}:{overlay_key}:{exc}"
            ) from exc
        return overlay

    async def _load_surface_mode_block(
        self,
        runtime_context: Optional[Dict[str, Any]],
        variables: Dict[str, Any],
    ) -> Optional[tuple[str, str]]:
        mode = str((runtime_context or {}).get("surface_mode") or "").strip().lower()
        key = SURFACE_MODE_BLOCK_KEYS.get(mode)
        if not key:
            return None
        content = await self._load_block(key, variables, required=False)
        if not content:
            return None
        return mode, content

    async def _finalize_runtime_context(
        self,
        domain: str,
        runtime_context: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        _ = domain
        return dict(runtime_context or {})

    @staticmethod
    def _is_adaptive_execution_context(runtime_context: Optional[Dict[str, Any]]) -> bool:
        ctx = runtime_context or {}
        if not ctx:
            return False
        adaptive_metadata = ctx.get("_adaptive_execution")
        if isinstance(adaptive_metadata, dict):
            return True
        for key in ("adaptive_execution", "no_fallback", "strict_no_fallback", "fail_closed"):
            value = ctx.get(key)
            if isinstance(value, bool):
                if value:
                    return True
            elif str(value or "").strip().lower() in {"1", "true", "yes", "on"}:
                return True
        if str(ctx.get("runtime_mode") or "").strip().lower() == "local_gpu":
            return True
        if any(
            str(ctx.get(key) or "").strip()
            for key in (
                "adapter_id",
                "adapter_manifest_id",
                "activation_policy_id",
                "internalization_pack_id",
                "scope_type",
                "scope_key",
            )
        ):
            return True
        return False

    @staticmethod
    def _render_runtime_context(
        runtime_context: Optional[Dict[str, Any]],
    ) -> Optional[str]:
        """Budget and render runtime context as an XML section.

        Automatically injects a temporal anchor if month_key is present,
        so every domain gets date/time awareness from the UI date picker.
        """
        from datetime import datetime as _dt, timezone as _tz

        ctx = runtime_context or {}
        if not ctx:
            return None

        # ── Platform-level temporal anchor ────────────────────────────
        # Derived from month_key (UI date picker) + current server time.
        # Every domain gets this — finance, growth, engineering.
        if "temporal_anchor" not in ctx:
            now = _dt.now(_tz.utc)
            month_key = str(ctx.get("month_key") or "").strip()
            if month_key and re.fullmatch(r"\d{4}-\d{2}", month_key):
                year, month = int(month_key[:4]), int(month_key[5:7])
                month_label = _dt(year, month, 1).strftime("%B %Y")
            else:
                month_label = now.strftime("%B %Y")
                month_key = now.strftime("%Y-%m")

            ctx["temporal_anchor"] = (
                f"Selected period: {month_label} ({month_key}). "
                f"Server time: {now.strftime('%Y-%m-%d %H:%M:%S UTC')}. "
                f"'This month' = {month_label}. "
                f"'Today' = {now.strftime('%Y-%m-%d')}."
            )

        ctx_sections = {k: str(v) for k, v in ctx.items() if v}
        budgeted = truncate_to_budget(ctx_sections)
        if not budgeted:
            return None
        ctx_lines = "\n".join(f"  - {k}: {v}" for k, v in budgeted.items())
        return f"<runtime_context>\n{ctx_lines}\n</runtime_context>"

    # ── Legacy unified prompt (unchanged) ────────────────────────────────

    async def assemble(
        self,
        domain: str,
        variables: Optional[Dict[str, Any]] = None,
        *,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Build the full system prompt from modular blocks + domain overlay.

        Args:
            domain: One of "finance_ops", "engineering_ops", "growth".
            variables: Template variables for {{var}} substitution across all blocks.
            runtime_context: Request-time context dict (domain, operation_type,
                month_key, thread_type, tool_tags, etc.) appended as
                <runtime_context> XML.

        Returns:
            Assembled system prompt string.
        """
        vars_ = dict(variables or {})
        parts: List[str] = []
        runtime_ctx = await self._finalize_runtime_context(domain, runtime_context)

        # ── 1. Load core blocks ───────────────────────────────────────────
        loaded_blocks: Dict[str, str] = {}
        required_errors: List[str] = []

        for block_name in REQUIRED_BLOCK_ORDER:
            key = PROMPT_BLOCK_KEYS[block_name]
            try:
                content = await self._load_block(key, vars_, required=True)
                if content:
                    loaded_blocks[block_name] = content
            except Exception as exc:
                required_errors.append(f"{block_name}:{key}:{exc}")

        if required_errors:
            raise RuntimeError(
                "Prompt assembly failed: required modular blocks missing/invalid: "
                + "; ".join(required_errors)
            )

        # Optional block(s): loaded with fallback content if DB misses.
        for optional_block in ("user_calibration", "artifact_contract", "capability_guide", "output_router"):
            content = await self._load_block_with_fallback(optional_block, vars_)
            if content:
                loaded_blocks[optional_block] = content

        # ── 2. Compose only when all required blocks are present ───────────
        inner = "\n\n".join(
            f"  <{name}>\n{loaded_blocks[name].strip()}\n  </{name}>"
            for name in RENDER_BLOCK_ORDER
            if name in loaded_blocks
        )
        parts.append(f"<stimulir_prompt>\n{inner}\n</stimulir_prompt>")

        # ── 3. Domain overlay ─────────────────────────────────────────────
        overlay_key = DOMAIN_OVERLAY_KEYS.get(domain)
        if overlay_key:
            try:
                overlay = await self._load_block(overlay_key, vars_, required=True)
            except Exception as exc:
                raise RuntimeError(
                    f"Prompt assembly failed: required domain overlay missing/invalid: {domain}:{overlay_key}:{exc}"
                ) from exc
            if overlay:
                parts.append(f"<domain_overlay>\n{overlay.strip()}\n</domain_overlay>")

        surface_block = await self._load_surface_mode_block(runtime_ctx, vars_)
        if surface_block:
            surface_mode, surface_content = surface_block
            parts.append(
                f'<surface_mode_contract mode="{surface_mode}">\n{surface_content.strip()}\n</surface_mode_contract>'
            )

        # ── 3b. Domain response schema (optional, with fallback) ──────────
        schema_block_name = DOMAIN_RESPONSE_SCHEMA_KEYS.get(domain)
        if schema_block_name:
            schema_content = await self._load_block_with_fallback(schema_block_name, vars_)
            if schema_content:
                parts.append(
                    f'<domain_response_contract domain="{domain}">\n'
                    f"{schema_content.strip()}\n"
                    f"</domain_response_contract>"
                )

        # ── 4. Output hygiene ─────────────────────────────────────────────
        parts.append(OUTPUT_HYGIENE)
        # Planner/tool-intent contracts should not be injected into the
        # user-facing response lane. When we need a dedicated planner turn, it
        # should get its own prompt path rather than sharing the main chat
        # assembly used for visible assistant responses.

        # ── 5. Runtime context (token-budgeted) ───────────────────────────
        rendered_runtime_context = self._render_runtime_context(runtime_ctx)
        if rendered_runtime_context:
            parts.append(rendered_runtime_context)

        return "\n\n".join(parts)

    # ── Planner prompt (native tool loop) ────────────────────────────────

    async def assemble_planner_prompt(
        self,
        domain: str,
        variables: Optional[Dict[str, Any]] = None,
        *,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Build the system prompt for the planner/tool-decision phase.

        This prompt helps the model decide WHICH tools to call and with what
        arguments.  It includes persona_core (for voice consistency),
        tool_policy (execution ordering: THINK -> DIAGNOSE -> ACT -> RETRIEVE
        -> RESPOND), clarification_gate (when to ask vs act), runtime_context,
        and the domain overlay for domain awareness.

        It deliberately omits response_contract, stream_formatting_contract,
        artifact_contract, interaction_contract, quality_gate,
        user_calibration, and persona_router so that formatting rules cannot
        leak into tool-call reasoning.

        Args:
            domain: One of "finance_ops", "engineering_ops", "growth".
            variables: Template variables for {{var}} substitution.
            runtime_context: Request-time context dict appended as
                <runtime_context> XML (token-budgeted).

        Returns:
            Assembled planner system prompt string.
        """
        vars_ = dict(variables or {})
        parts: List[str] = []
        runtime_ctx = await self._finalize_runtime_context(domain, runtime_context)

        # ── 1. Load planner blocks ───────────────────────────────────────
        loaded_blocks: Dict[str, str] = {}
        load_errors: List[str] = []

        for block_name in PLANNER_BLOCK_ORDER:
            key = PROMPT_BLOCK_KEYS[block_name]
            try:
                content = await self._load_block(key, vars_, required=True)
                if content:
                    loaded_blocks[block_name] = content
            except Exception as exc:
                load_errors.append(f"{block_name}:{key}:{exc}")

        if load_errors:
            raise RuntimeError(
                "Planner prompt assembly failed: required blocks missing/invalid: "
                + "; ".join(load_errors)
            )

        # ── 2. Compose planner XML ───────────────────────────────────────
        inner = "\n\n".join(
            f"  <{name}>\n{loaded_blocks[name].strip()}\n  </{name}>"
            for name in PLANNER_BLOCK_ORDER
            if name in loaded_blocks
        )
        parts.append(f"<stimulir_planner>\n{inner}\n</stimulir_planner>")

        # ── 3. Domain overlay (for domain awareness) ─────────────────────
        overlay = await self._load_domain_overlay(domain, vars_)
        if overlay:
            parts.append(f"<domain_overlay>\n{overlay.strip()}\n</domain_overlay>")

        surface_block = await self._load_surface_mode_block(runtime_ctx, vars_)
        if surface_block:
            surface_mode, surface_content = surface_block
            parts.append(
                f'<surface_mode_contract mode="{surface_mode}">\n{surface_content.strip()}\n</surface_mode_contract>'
            )

        # ── 4. Runtime context (token-budgeted) ──────────────────────────
        ctx_section = self._render_runtime_context(runtime_ctx)
        if ctx_section:
            parts.append(ctx_section)

        return "\n\n".join(parts)

    # ── Response prompt (native tool loop) ───────────────────────────────

    async def assemble_response_prompt(
        self,
        domain: str,
        variables: Optional[Dict[str, Any]] = None,
        *,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Build the system prompt for the visible response generation phase.

        This prompt shapes the user-facing answer.  It includes all
        formatting, persona, and quality rules from RENDER_BLOCK_ORDER
        *except* tool_policy, plus domain overlay, domain response schema,
        output hygiene, and runtime context.

        It deliberately omits tool_policy so that tool-call reasoning
        instructions cannot interfere with prose generation.

        Args:
            domain: One of "finance_ops", "engineering_ops", "growth".
            variables: Template variables for {{var}} substitution.
            runtime_context: Request-time context dict appended as
                <runtime_context> XML (token-budgeted).

        Returns:
            Assembled response system prompt string.
        """
        vars_ = dict(variables or {})
        parts: List[str] = []
        runtime_ctx = await self._finalize_runtime_context(domain, runtime_context)

        # ── 1. Load response blocks ──────────────────────────────────────
        loaded_blocks: Dict[str, str] = {}
        required_errors: List[str] = []

        # Required blocks for the response phase are everything in
        # REQUIRED_BLOCK_ORDER except tool_policy.
        response_required = [
            name for name in REQUIRED_BLOCK_ORDER if name != "tool_policy"
        ]

        for block_name in response_required:
            key = PROMPT_BLOCK_KEYS[block_name]
            try:
                content = await self._load_block(key, vars_, required=True)
                if content:
                    loaded_blocks[block_name] = content
            except Exception as exc:
                required_errors.append(f"{block_name}:{key}:{exc}")

        if required_errors:
            raise RuntimeError(
                "Response prompt assembly failed: required blocks missing/invalid: "
                + "; ".join(required_errors)
            )

        # Optional blocks: user_calibration + artifact_contract
        optional_key = PROMPT_BLOCK_KEYS["user_calibration"]
        optional_content = await self._load_block(optional_key, vars_, required=False)
        if optional_content:
            loaded_blocks["user_calibration"] = optional_content

        artifact_content = await self._load_block_with_fallback("artifact_contract", vars_)
        if artifact_content:
            loaded_blocks["artifact_contract"] = artifact_content

        # ── 2. Compose response XML ──────────────────────────────────────
        inner = "\n\n".join(
            f"  <{name}>\n{loaded_blocks[name].strip()}\n  </{name}>"
            for name in RESPONSE_BLOCK_ORDER
            if name in loaded_blocks
        )
        parts.append(f"<stimulir_prompt>\n{inner}\n</stimulir_prompt>")

        # ── 3. Domain overlay ────────────────────────────────────────────
        overlay = await self._load_domain_overlay(domain, vars_)
        if overlay:
            parts.append(f"<domain_overlay>\n{overlay.strip()}\n</domain_overlay>")

        surface_block = await self._load_surface_mode_block(runtime_ctx, vars_)
        if surface_block:
            surface_mode, surface_content = surface_block
            parts.append(
                f'<surface_mode_contract mode="{surface_mode}">\n{surface_content.strip()}\n</surface_mode_contract>'
            )

        # ── 3b. Domain response schema (optional, with fallback) ─────────
        schema_block_name = DOMAIN_RESPONSE_SCHEMA_KEYS.get(domain)
        if schema_block_name:
            schema_content = await self._load_block_with_fallback(schema_block_name, vars_)
            if schema_content:
                parts.append(
                    f'<domain_response_contract domain="{domain}">\n'
                    f"{schema_content.strip()}\n"
                    f"</domain_response_contract>"
                )

        # ── 4. Output hygiene ────────────────────────────────────────────
        parts.append(OUTPUT_HYGIENE)

        # ── 5. Runtime context (token-budgeted) ──────────────────────────
        ctx_section = self._render_runtime_context(runtime_ctx)
        if ctx_section:
            parts.append(ctx_section)

        return "\n\n".join(parts)


# ── Convenience functions ────────────────────────────────────────────────

async def assemble_prompt(
    db: AsyncSession,
    domain: str,
    variables: Optional[Dict[str, Any]] = None,
    *,
    runtime_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Convenience function -- instantiates PromptAssembly and calls assemble()."""
    assembly = PromptAssembly(db)
    return await assembly.assemble(domain, variables, runtime_context=runtime_context)


async def assemble_planner_prompt_fn(
    db: AsyncSession,
    domain: str,
    variables: Optional[Dict[str, Any]] = None,
    *,
    runtime_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Convenience function for the planner/tool-decision phase prompt."""
    assembly = PromptAssembly(db)
    return await assembly.assemble_planner_prompt(
        domain, variables, runtime_context=runtime_context
    )


async def assemble_response_prompt_fn(
    db: AsyncSession,
    domain: str,
    variables: Optional[Dict[str, Any]] = None,
    *,
    runtime_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Convenience function for the visible response generation phase prompt."""
    assembly = PromptAssembly(db)
    return await assembly.assemble_response_prompt(
        domain, variables, runtime_context=runtime_context
    )
