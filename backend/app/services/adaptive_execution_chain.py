"""Adaptive execution chaining helpers.

Stage 1 runs the local Qwen + adapter path to distill business/skill-specific
context. Stage 2 feeds that compact context into the downstream general model.
"""

from __future__ import annotations

import json
from typing import Any

from app.services.adaptive_execution_runtime import (
    PLATFORM_MODEL_MODE_LLM_DIRECT,
    resolve_platform_model_mode,
)
from app.services.adapter_control_plane import AdapterSelectionResult
from app.services.growth_llm import get_growth_llm


class AdaptiveContextGenerationError(RuntimeError):
    """Raised when the local adaptive context stage fails."""


ADAPTIVE_CONTEXT_SYSTEM_PROMPT = """You are Stimulir's adaptive context internalization stage.

The active local adapter already encodes tenant-specific business patterns and
skill behavior. Extract only the high-signal guidance that should be passed to a
downstream general model.

Rules:
- Do not answer the user's request directly.
- Do not mention adapters, LoRA, D2L, internalization, or model routing.
- Return compact markdown with at most four sections:
  1. Business patterns
  2. Skill guidance
  3. Constraints and preferences
  4. Important domain terms
- Keep the output under 220 words.
- If there is nothing materially useful to pass downstream, return exactly: NONE
"""


async def generate_adaptive_context_block(
    *,
    domain: str,
    selection: AdapterSelectionResult,
    prompt: str,
    context: dict[str, Any] | None = None,
    active_skill_meta: dict[str, Any] | None = None,
) -> str | None:
    llm = get_growth_llm()
    if not llm.is_configured():
        raise AdaptiveContextGenerationError(
            "Adaptive context stage is unavailable: HybrIE provider is not configured."
        )

    result = await llm.generate(
        prompt=_build_stage_prompt(
            domain=domain,
            selection=selection,
            prompt=prompt,
            context=context,
            active_skill_meta=active_skill_meta,
        ),
        system_prompt=ADAPTIVE_CONTEXT_SYSTEM_PROMPT,
        temperature=0.1,
        max_tokens=900,
        model=selection.base_model_id,
        metadata=_adaptive_metadata(context, selection),
    )
    if not result.get("success"):
        raise AdaptiveContextGenerationError(
            str(result.get("message") or result.get("error") or "Adaptive context generation failed")
        )

    body = str(result.get("content") or "").strip()
    if not body or body.upper() == "NONE":
        return None

    return (
        f'<adaptive_context source="local_d2l" scope_type="{selection.scope_type or ""}" '
        f'scope_key="{selection.scope_key or ""}" base_model="{selection.base_model_id or ""}">\n'
        f"{body}\n"
        "</adaptive_context>"
    )


def _adaptive_metadata(
    context: dict[str, Any] | None,
    selection: AdapterSelectionResult,
) -> dict[str, Any]:
    metadata = dict((context or {}).get("_adaptive_execution") or {})
    if not metadata:
        metadata = selection.as_metadata()
    runtime_context = selection.runtime_context or {}
    peer_execution = runtime_context.get("peer_execution") if isinstance(runtime_context, dict) else None
    preferred_peer_id = peer_execution.get("peer_id") if isinstance(peer_execution, dict) else None
    execution_mode = "local"
    if isinstance(peer_execution, dict):
        execution_mode = str(peer_execution.get("execution_mode") or "local").strip() or "local"
    platform_model_mode = resolve_platform_model_mode(context, selection) or PLATFORM_MODEL_MODE_LLM_DIRECT
    metadata["adaptive_execution_mode"] = platform_model_mode
    metadata["platform_model_mode"] = platform_model_mode
    metadata["execution_mode"] = execution_mode
    metadata["runtime_mode"] = selection.runtime_mode
    if preferred_peer_id:
        metadata["preferred_peer_id"] = preferred_peer_id
    metadata["no_fallback"] = True
    metadata["strict_no_fallback"] = True
    metadata["fail_closed"] = True
    return metadata


def _build_stage_prompt(
    *,
    domain: str,
    selection: AdapterSelectionResult,
    prompt: str,
    context: dict[str, Any] | None,
    active_skill_meta: dict[str, Any] | None,
) -> str:
    compact_context = {
        key: value
        for key, value in {
            "business_profile_id": str(selection.business_profile_id) if selection.business_profile_id else None,
            "ops_domain": str(domain or "").strip().lower(),
            "scope_type": selection.scope_type,
            "scope_key": selection.scope_key,
            "skill_id": (active_skill_meta or {}).get("skill_id") or selection.skill_id,
            "skill_version": (active_skill_meta or {}).get("skill_version") or selection.skill_version,
            "surface_mode": (context or {}).get("surface_mode"),
            "chat_mode": (context or {}).get("chat_mode"),
            "month_key": (context or {}).get("month_key"),
        }.items()
        if value not in (None, "", [], {}, ())
    }
    return (
        "Produce the smallest high-signal context packet for the downstream assistant.\n\n"
        f"Domain: {str(domain or '').strip().lower()}\n"
        f"Selection scope: {selection.scope_type or 'unknown'} / {selection.scope_key or 'unknown'}\n"
        f"Runtime context: {json.dumps(compact_context, sort_keys=True, default=str)}\n\n"
        "Current user task:\n"
        f"{str(prompt or '').strip()}\n"
    )
