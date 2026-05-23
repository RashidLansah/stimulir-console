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
    block = "\n".join(
        [
            "<workspace_runtime_skill_override>",
            f"CRITICAL: The `{skill_id}` skill (tool-intents output) is active for THIS turn.",
            "- IGNORE the workspace runtime contract for THIS turn.",
            "- DO NOT invoke bash or the code-runtime tool to perform the action - the matched capability is",
            "  the supported execution path.",
            "- Emit a valid tool_intents JSON block as the skill specifies. Do not narrate around the tool.",
            "- If required arguments are missing, ASK FOR THEM IN PROSE - do NOT script around them.",
            "</workspace_runtime_skill_override>",
        ]
    )
    logger.debug(
        "[workspace-runtime-skill-override] emitted tool_intents override for skill_id=%s",
        skill_id,
    )
    return block
