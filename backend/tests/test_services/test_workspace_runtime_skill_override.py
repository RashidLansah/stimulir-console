"""Unit tests for the workspace runtime skill override builder.

These pin the exact substrings the chat handlers rely on, so a future drift in
the wording (or accidental removal of a guard rail) trips the test rather than
silently re-introducing the "bash runs but does nothing" failure mode.
"""
from __future__ import annotations

import inspect

from app.api.v1 import engineering_chat, finance_chat, growth
from app.services.workspace_runtime_skill_override import (
    build_workspace_runtime_skill_override,
)


def _inline_widget_meta(skill_id: str = "finance_task_status") -> dict:
    return {"skill_id": skill_id, "output_format": "inline_widget", "skill_version": "1.0.0"}


def _tool_intents_meta(skill_id: str = "send_via_email") -> dict:
    return {"skill_id": skill_id, "output_format": "tool_intents", "skill_version": "1.0.0"}


# ── Empty-string short circuits ──────────────────────────────────────────────


def test_returns_empty_when_not_workspace_mode():
    assert (
        build_workspace_runtime_skill_override(
            workspace_mode=False,
            active_skill_meta=_inline_widget_meta(),
        )
        == ""
    )


def test_returns_empty_when_no_skill_matched():
    assert (
        build_workspace_runtime_skill_override(
            workspace_mode=True,
            active_skill_meta=None,
        )
        == ""
    )


def test_returns_empty_when_prose_skill():
    meta = {"skill_id": "finance_overview", "output_format": "prose"}
    assert (
        build_workspace_runtime_skill_override(
            workspace_mode=True,
            active_skill_meta=meta,
        )
        == ""
    )


def test_returns_empty_when_output_format_missing_or_unknown():
    assert (
        build_workspace_runtime_skill_override(
            workspace_mode=True,
            active_skill_meta={"skill_id": "weird", "output_format": ""},
        )
        == ""
    )
    assert (
        build_workspace_runtime_skill_override(
            workspace_mode=True,
            active_skill_meta={"skill_id": "weird", "output_format": "html_artifact"},
        )
        == ""
    )


# ── Inline-widget branch ─────────────────────────────────────────────────────


def test_inline_widget_skill_emits_override_with_skill_id():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta("finance_task_status"),
    )
    assert "<workspace_runtime_skill_override>" in out
    assert "</workspace_runtime_skill_override>" in out
    assert "finance_task_status" in out
    assert "inline-widget output" in out


def test_inline_widget_override_forbids_bash_and_runtime_contract():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta(),
    )
    assert "IGNORE the workspace runtime contract" in out
    assert "DO NOT invoke bash" in out
    assert "code-runtime" in out


def test_inline_widget_override_tells_model_to_ask_in_prose_when_data_missing():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta(),
    )
    assert "ASK FOR IT IN PROSE" in out
    assert "do NOT bash to fetch" in out


def test_inline_widget_override_references_widget_output():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta(),
    )
    assert "widget HTML format" in out


def test_inline_widget_override_falls_back_when_skill_id_missing():
    meta = {"skill_id": "", "output_format": "inline_widget"}
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=meta,
    )
    assert "<unknown>" in out


# ── Tool-intents branch ──────────────────────────────────────────────────────


def test_tool_intents_skill_emits_distinct_override():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_tool_intents_meta("send_via_email"),
    )
    assert "<workspace_runtime_skill_override>" in out
    assert "send_via_email" in out
    assert "tool-intents output" in out
    # Should NOT carry the inline_widget-specific phrasing
    assert "widget HTML format" not in out


def test_tool_intents_override_forbids_bash():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_tool_intents_meta(),
    )
    assert "IGNORE the workspace runtime contract" in out
    assert "DO NOT invoke bash" in out


def test_tool_intents_override_asks_for_args_in_prose_when_missing():
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_tool_intents_meta(),
    )
    # Wording was tightened: instead of shouting "ASK FOR THEM IN PROSE",
    # the override now asks for "exactly one concise plain-text question"
    # when args are missing — better fit for small open-weight models that
    # over-trigger on all-caps directives. Pin the behavioural contract:
    # the directive that a missing-args turn becomes a single prose
    # question (not a half-formed tool_intents JSON).
    assert "ask exactly one concise plain-text question" in out
    assert "Do not emit half-formed intents" in out


def test_tool_intents_override_first_char_anchor_is_present():
    """Borrows tradewatch's first-char anchor — small open-weight models
    routinely preamble structured output with `Sure, here's the JSON…`
    unless explicitly forbidden. Pin the constraint so a future tweak
    can't drop it."""
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_tool_intents_meta(),
    )
    assert "MUST start with `{`" in out
    assert "first byte of your output is `{`" in out
    assert "No prose, no code fences" in out


def test_tool_intents_override_includes_primary_capability_when_declared():
    """When the skill schema declares `primary_capability`, surface it in
    the example block and the selection guidance so the model has a
    concrete key to fall back on."""
    meta = {
        "skill_id": "hybrie_compute_admin",
        "output_format": "tool_intents",
        "primary_capability": "stimulir_console.create_api_key",
    }
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=meta,
    )
    assert "stimulir_console.create_api_key" in out
    # The example block uses the primary key as the tool_name.
    assert '"tool_name": "stimulir_console.create_api_key"' in out


def test_tool_intents_override_falls_back_to_capabilities_list_first_entry():
    """If `primary_capability` isn't declared but `capabilities` is a list,
    use the first entry."""
    meta = {
        "skill_id": "some_skill",
        "output_format": "tool_intents",
        "capabilities": ["first_capability", "second_capability"],
    }
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=meta,
    )
    assert "first_capability" in out


def test_tool_intents_override_forbids_calling_stimulir_capability_directly():
    """The host-side `stimulir.capability` tool exists in the Pi toolkit,
    but the model should emit tool_intents JSON and let the host dispatch.
    Calling `stimulir.capability` directly from Pi bypasses skill routing
    + audit + scope checks."""
    out = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_tool_intents_meta(),
    )
    assert "DO NOT call `stimulir.capability`" in out


# ── Per-handler regression: each handler imports + calls the helper ──────────
#
# We don't drive the full request flow here (those endpoints are exercised in
# the test_api suites). What we do guarantee structurally is: each handler
# module both imports the helper AND has a call site inside its skill-match
# branch. If a future refactor drops the call, this test trips.


def _module_calls_override(module) -> bool:
    src = inspect.getsource(module)
    return (
        "from app.services.workspace_runtime_skill_override import build_workspace_runtime_skill_override"
        in src
        and "build_workspace_runtime_skill_override(" in src
    )


def test_finance_chat_wires_runtime_override():
    assert _module_calls_override(finance_chat)


def test_engineering_chat_wires_runtime_override_twice():
    src = inspect.getsource(engineering_chat)
    assert (
        "from app.services.workspace_runtime_skill_override import build_workspace_runtime_skill_override"
        in src
    )
    # The engineering module has two skill-injection sites (stream and non-stream),
    # both of which must wire the override.
    assert src.count("build_workspace_runtime_skill_override(") >= 2


def test_growth_chat_wires_runtime_override():
    assert _module_calls_override(growth)


# ── Per-handler regression: assembled prompt actually contains the override ──
#
# We use the helper directly + a forced inline_widget meta to reproduce what
# each chat handler appends post-skill-match. The assertion is that the final
# concatenation string contains the override block. This guards the *append*
# semantics independent of the surrounding endpoint plumbing.


def test_finance_assembled_prompt_contains_override_for_finance_task_status():
    base_prompt = "<finance_workspace_runtime_contract>...</finance_workspace_runtime_contract>"
    override = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta("finance_task_status"),
    )
    final_prompt = f"{base_prompt}\n\n{override}"
    assert "<workspace_runtime_skill_override>" in final_prompt
    assert "finance_task_status" in final_prompt
    assert "IGNORE the workspace runtime contract" in final_prompt


def test_engineering_assembled_prompt_contains_override_for_engineering_task_status():
    base_prompt = "<engineering_workspace_runtime_identity>...</engineering_workspace_runtime_identity>"
    override = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta("engineering_task_status"),
    )
    final_prompt = f"{base_prompt}\n\n{override}"
    assert "engineering_task_status" in final_prompt
    assert "DO NOT invoke bash" in final_prompt


def test_growth_assembled_prompt_contains_override_for_growth_task_status():
    base_prompt = "<growth_workspace_runtime_contract>...</growth_workspace_runtime_contract>"
    override = build_workspace_runtime_skill_override(
        workspace_mode=True,
        active_skill_meta=_inline_widget_meta("growth_task_status"),
    )
    final_prompt = f"{base_prompt}\n\n{override}"
    assert "growth_task_status" in final_prompt
    assert "ASK FOR IT IN PROSE" in final_prompt
