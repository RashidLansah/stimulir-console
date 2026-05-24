"""Pin the workspace-mode → direct-lane bypass for widget/tool_intents skills.

Background:
    In workspace mode (`chat_mode == "workspace"`), the orchestrator was
    routing EVERY turn through the code-runtime lane and spawning a
    foreground Choreo Supervisor plan, regardless of which skill matched.
    For skills like `hybrie_compute_admin` whose `output_format` is
    `tool_intents` (and whose render contract emits an ext-app form card
    via `stimulir_console.create_api_key`), this routes through Pi who
    has no way to render the form — Pi completes the turn with no
    visible output and the user sees:

        "Workspace coding runtime unavailable: Pi completed the Agent OS
         turn without visible output. Direct HybrIE fallback is disabled."

    The fix introduces `_skill_bypasses_choreo_supervisor(context)` which
    returns True when the matched skill's `output_format` is one of
    `inline_widget` / `tool_intents`. The orchestrator now consults this
    helper to (a) flip `use_workspace_coding_runtime = False` for the
    turn and (b) skip the foreground Choreo Supervisor plan creation.

    These tests pin the contract at the helper boundary so a future
    refactor can't quietly drop a format from the allowlist or stop
    reading `output_format` from the context.
"""
from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services.workspace_tool_runtime_orchestrator import (  # noqa: E402
    _SKILL_OUTPUT_FORMATS_BYPASSING_CHOREO_SUPERVISOR,
    _active_skill_output_format,
    _skill_bypasses_choreo_supervisor,
)


# ── _active_skill_output_format ──────────────────────────────────────────────


def test_active_skill_output_format_returns_empty_for_no_context() -> None:
    assert _active_skill_output_format(None) == ""


def test_active_skill_output_format_returns_empty_when_no_skill() -> None:
    assert _active_skill_output_format({}) == ""


def test_active_skill_output_format_normalizes_case_and_whitespace() -> None:
    ctx = {"_active_skill": {"output_format": "  Tool_Intents  "}}
    assert _active_skill_output_format(ctx) == "tool_intents"


def test_active_skill_output_format_returns_empty_for_missing_output_format() -> None:
    ctx = {"_active_skill": {"skill_id": "x"}}
    assert _active_skill_output_format(ctx) == ""


def test_active_skill_output_format_returns_empty_when_skill_is_not_dict() -> None:
    ctx = {"_active_skill": "not-a-dict"}
    assert _active_skill_output_format(ctx) == ""


# ── _skill_bypasses_choreo_supervisor ─────────────────────────────────────────


def test_bypass_true_for_tool_intents_skill() -> None:
    """`hybrie_compute_admin` and friends — bypasses choreo supervisor."""
    ctx = {
        "_active_skill": {
            "skill_id": "hybrie_compute_admin",
            "output_format": "tool_intents",
        }
    }
    assert _skill_bypasses_choreo_supervisor(ctx) is True


def test_bypass_true_for_inline_widget_skill() -> None:
    """Inline widget skills (finance task status, engineering status) also
    bypass — they emit widget HTML, not bash."""
    ctx = {
        "_active_skill": {
            "skill_id": "finance_task_status",
            "output_format": "inline_widget",
        }
    }
    assert _skill_bypasses_choreo_supervisor(ctx) is True


def test_bypass_false_for_prose_skill() -> None:
    """Prose skills (overview, analysis) still want code-runtime in
    workspace mode — Pi can write code, summaries, and other text."""
    ctx = {
        "_active_skill": {
            "skill_id": "finance_overview",
            "output_format": "prose",
        }
    }
    assert _skill_bypasses_choreo_supervisor(ctx) is False


def test_bypass_false_when_no_skill_matched() -> None:
    """Free-form turns in workspace mode keep the code-runtime lane —
    the user might be asking Pi to write a script."""
    assert _skill_bypasses_choreo_supervisor({}) is False
    assert _skill_bypasses_choreo_supervisor(None) is False


def test_bypass_false_when_output_format_empty() -> None:
    ctx = {"_active_skill": {"skill_id": "x"}}
    assert _skill_bypasses_choreo_supervisor(ctx) is False


def test_bypass_false_for_unrecognized_output_format() -> None:
    """Defensive: a new output_format (e.g. 'artifact_only') doesn't
    auto-bypass — must be explicitly added to the allowlist."""
    ctx = {"_active_skill": {"output_format": "artifact_only"}}
    assert _skill_bypasses_choreo_supervisor(ctx) is False


# ── Sentinel set parity with the prompt-level override ────────────────────────


def test_allowlist_matches_prompt_level_override() -> None:
    """The two layers must stay in sync — if a skill format is allowed to
    bypass the runtime contract at the prompt level, it must also bypass
    the supervisor at the orchestrator level. A drift here is exactly
    the kind of bug that landed us with this issue in the first place."""
    from app.services.workspace_runtime_skill_override import (
        _OVERRIDABLE_OUTPUT_FORMATS,
    )

    assert (
        set(_SKILL_OUTPUT_FORMATS_BYPASSING_CHOREO_SUPERVISOR)
        == set(_OVERRIDABLE_OUTPUT_FORMATS)
    ), (
        "_SKILL_OUTPUT_FORMATS_BYPASSING_CHOREO_SUPERVISOR has drifted from "
        "_OVERRIDABLE_OUTPUT_FORMATS in workspace_runtime_skill_override — "
        "the prompt-level override and the orchestrator-level bypass must "
        "cover the exact same set of skill output formats."
    )
