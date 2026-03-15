"""Modular prompt assembly for Stimulir's multi-layer prompt framework.

Assembles XML-tagged prompt blocks (persona core, optional user calibration,
response contract, clarification gate, tool policy) with domain overlays and
runtime context.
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
    "user_calibration": "stimulir_user_calibration_v1",
    "persona_router": "stimulir_persona_router_v1",
    "response_contract": "stimulir_response_contract_v1",
    "stream_formatting_contract": "stimulir_stream_formatting_contract_v1",
    "interaction_contract": "stimulir_interaction_contract_v1",
    "clarification_gate": "stimulir_clarification_gate_v1",
    "tool_policy": "stimulir_tool_policy_v1",
    "quality_gate": "stimulir_quality_gate_v1",
}

# Required blocks gate modular mode. Optional blocks are included when present.
REQUIRED_BLOCK_ORDER = [
    "persona_core",
    "persona_router",
    "response_contract",
    "stream_formatting_contract",
    "interaction_contract",
    "clarification_gate",
    "tool_policy",
    "quality_gate",
]
RENDER_BLOCK_ORDER = [
    "persona_core",
    "user_calibration",
    "persona_router",
    "response_contract",
    "stream_formatting_contract",
    "interaction_contract",
    "clarification_gate",
    "tool_policy",
    "quality_gate",
]

# ── Domain overlay keys ───────────────────────────────────────────────────

DOMAIN_OVERLAY_KEYS = {
    "finance_ops": "stimulir_domain_finance_v1",
    "engineering_ops": "stimulir_domain_engineering_v1",
    "growth": "stimulir_domain_growth_v1",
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

        # Optional block(s): currently only user calibration.
        optional_key = PROMPT_BLOCK_KEYS["user_calibration"]
        optional_content = await self._load_block(optional_key, vars_, required=False)
        if optional_content:
            loaded_blocks["user_calibration"] = optional_content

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

        # ── 4. Output hygiene ─────────────────────────────────────────────
        parts.append(OUTPUT_HYGIENE)
        # Planner/tool-intent contracts should not be injected into the
        # user-facing response lane. When we need a dedicated planner turn, it
        # should get its own prompt path rather than sharing the main chat
        # assembly used for visible assistant responses.

        # ── 5. Runtime context ────────────────────────────────────────────
        ctx = runtime_context or {}
        if ctx:
            ctx_lines = "\n".join(f"  - {k}: {v}" for k, v in ctx.items() if v)
            if ctx_lines:
                parts.append(f"<runtime_context>\n{ctx_lines}\n</runtime_context>")

        return "\n\n".join(parts)


async def assemble_prompt(
    db: AsyncSession,
    domain: str,
    variables: Optional[Dict[str, Any]] = None,
    *,
    runtime_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Convenience function — instantiates PromptAssembly and calls assemble()."""
    assembly = PromptAssembly(db)
    return await assembly.assemble(domain, variables, runtime_context=runtime_context)
