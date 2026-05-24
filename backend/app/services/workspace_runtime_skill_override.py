"""Workspace runtime contract override for matched inline-widget/tool-intents skills.

When a chat handler is in `?thread=workspace` mode, the system prompt is augmented
with a "workspace runtime contract" that biases the model toward bash/code-runtime
execution. That bias is correct for code/file-transformation turns, but it
silently sabotages turns where an inline-widget or tool-intents skill has matched:
the model prefers bash, the bash has no DB access, and the skill's widget output
never lands.

This module builds a hard `<workspace_runtime_skill_override>` directive that
must be appended AFTER the runtime contract and AFTER the matched-skill output
instructions, nullifying the contract for that single turn.

The override is purely additive — when no qualifying skill matched (or the call
is not in workspace mode), the function returns an empty string and the prompt
is unchanged.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


_OVERRIDABLE_OUTPUT_FORMATS = {"inline_widget", "tool_intents"}


def _primary_capability(meta: Dict[str, Any]) -> str:
    """Best-effort pick of the skill's primary capability key.

    Tries explicit declarations first, then falls back to the first entry
    in the skill's `capabilities` array. Returns "" if nothing resolves.
    """
    for key in ("primary_capability", "primaryCapability"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    caps = meta.get("capabilities")
    if isinstance(caps, list) and caps:
        first = caps[0]
        if isinstance(first, str) and first.strip():
            return first.strip()
        if isinstance(first, dict):
            inner = str(first.get("key") or first.get("name") or "").strip()
            if inner:
                return inner
    return ""


def build_workspace_runtime_skill_override(
    *,
    workspace_mode: bool,
    active_skill_meta: Optional[Dict[str, Any]],
) -> str:
    """Return a `<workspace_runtime_skill_override>` block, or "" if not needed.

    The override is emitted only when ALL of the following hold:
      - the chat handler is in workspace mode (the runtime contract is active)
      - a skill matched for this turn
      - the matched skill's `output_format` is one we override for
        (currently: ``inline_widget`` or ``tool_intents``)

    For any other combination the function returns an empty string, so callers
    can append the result unconditionally without affecting prose-only turns.
    """

    if not workspace_mode:
        return ""
    if not active_skill_meta:
        return ""

    output_format = str((active_skill_meta or {}).get("output_format") or "").strip().lower()
    if output_format not in _OVERRIDABLE_OUTPUT_FORMATS:
        return ""

    skill_id = str((active_skill_meta or {}).get("skill_id") or "").strip() or "<unknown>"

    if output_format == "inline_widget":
        block = "\n".join(
            [
                "<workspace_runtime_skill_override>",
                f"CRITICAL: The `{skill_id}` skill (inline-widget output) is active for THIS turn.",
                "- IGNORE the workspace runtime contract / runtime identity block for this turn.",
                "- DO NOT invoke bash, the code-runtime tool, or any programmatic execution.",
                "- ANSWER by emitting the widget HTML format the skill specifies, plus minimal supporting prose.",
                "- The data the skill needs (task_data, live_*_snapshot, integration_lifecycle_summary, etc.) is",
                "  already in the system prompt context. Read it from there.",
                "- If a required input is genuinely missing, ASK FOR IT IN PROSE - do NOT bash to fetch it.",
                "- The runtime contract applies on turns where the user wants code/file work, not on inline-widget",
                "  status / dashboard / form turns like this one.",
                "</workspace_runtime_skill_override>",
            ]
        )
        logger.debug(
            "[workspace-runtime-skill-override] emitted inline_widget override for skill_id=%s",
            skill_id,
        )
        return block

    # tool_intents
    primary = _primary_capability(active_skill_meta or {})
    primary_line = (
        f"- The skill's primary capability key is `{primary}`. Use it unless the user's request"
        " is clearly asking for a different capability from the skill's manifest."
        if primary
        else "- Pick the capability key from the skill's `capabilities` manifest that best matches the user's intent."
    )
    # Concrete example. Borrows tradewatch's "first character must be `{`"
    # anchor — small open-weight models routinely preamble structured output
    # with "Sure, here's the JSON…" unless explicitly forbidden. The example
    # is intentionally minimal (one tool intent) so the model can adapt args
    # without copying our example verbatim.
    example_key = primary or "<capability_key_from_skill_manifest>"
    example_block = (
        '{\n'
        '  "tool_intents": [\n'
        '    {\n'
        f'      "tool_name": "{example_key}",\n'
        '      "arguments": { /* args inferred from the user message */ }\n'
        '    }\n'
        '  ]\n'
        '}'
    )

    block = "\n".join(
        [
            "<workspace_runtime_skill_override>",
            f"CRITICAL: The `{skill_id}` skill (tool-intents output) is active for THIS turn.",
            "",
            "OUTPUT FORMAT (the only thing you should emit):",
            "- Your response MUST start with `{` as the first character. No prose, no code fences,",
            "  no `Sure, here's…` preamble. The first byte of your output is `{`.",
            "- Respond with EXACTLY ONE valid JSON object containing a `tool_intents` array.",
            "- Each entry has `tool_name` (a capability key) and `arguments` (an object).",
            "",
            "CAPABILITY SELECTION:",
            primary_line,
            "",
            "ROUTING RULES:",
            "- IGNORE the workspace runtime contract for THIS turn.",
            "- DO NOT invoke bash, the code-runtime tool, or any shell to perform the action.",
            "  The matched capability IS the supported execution path.",
            "- DO NOT call `stimulir.capability` from the agent toolkit — that's the host-side",
            "  bridge. Emit the tool_intents JSON; the host dispatches it.",
            "- If required arguments are missing AND cannot be inferred from the user message,",
            "  ask exactly one concise plain-text question instead. Do not emit half-formed intents.",
            "",
            "EXAMPLE (shape only — substitute real args from the user's message):",
            example_block,
            "</workspace_runtime_skill_override>",
        ]
    )
    logger.debug(
        "[workspace-runtime-skill-override] emitted tool_intents override for skill_id=%s primary=%s",
        skill_id,
        primary or "<none>",
    )
    return block
