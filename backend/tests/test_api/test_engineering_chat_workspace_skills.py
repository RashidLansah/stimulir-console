"""Tests for engineering chat workspace-mode skill gating.

Pins the fix for a regression that broke HybrIE compute admin requests
in the engineering workspace thread. Symptoms before the fix: a user
typing "Add my OpenAI key for the team." in
``ops/engineering/chat?thread=workspace`` got a bash-mode response
("let me look at the repo to understand the project structure")
instead of the BYOK form card.

Root cause:
- ``_workspace_mode_allows_tool_intent_skill`` allowlisted a small set
  of skills (engineering_integrations, code_review, etc.) and silently
  dropped any tool-intent skill not on that list — including
  ``hybrie_compute_admin``.
- The capability manifest was injected only when ``not workspace_mode``,
  so even if the skill had been allowed, the LLM would not have known
  ``stimulir_console.add_byok_credential`` existed.

Both gates have been fixed; these tests pin the new behaviour.
"""
from __future__ import annotations

from app.api.v1.engineering_chat import (
    _workspace_mode_allows_skill,
    _workspace_mode_allows_tool_intent_skill,
)


def _meta(skill_id: str, output_format: str = "tool_intents") -> dict[str, str]:
    return {"skill_id": skill_id, "output_format": output_format}


# ── hybrie_compute_admin should pass the workspace gate ────────────────


def test_hybrie_compute_admin_skill_passes_workspace_mode_gate():
    """Without this entry, "Add my OpenAI key" in a workspace thread
    falls through to bash/choreo_supervisor instead of emitting the
    add_byok_credential capability."""
    meta = _meta("hybrie_compute_admin")
    assert _workspace_mode_allows_tool_intent_skill(meta, "Add my OpenAI key for the team.") is True
    assert _workspace_mode_allows_skill(meta, "Add my OpenAI key for the team.") is True


def test_hybrie_compute_admin_passes_gate_regardless_of_phrasing():
    """The allowlist match is on skill_id alone — it should not be
    sensitive to the user message text."""
    meta = _meta("hybrie_compute_admin")
    for phrase in (
        "Issue HybrIE API key",
        "List my BYOK credentials",
        "Show this month's HybrIE usage",
        "Compare deployment modes",
        "Add my Anthropic key",
        "",  # even a blank message — once the skill matched, the gate doesn't reject
    ):
        assert _workspace_mode_allows_tool_intent_skill(meta, phrase) is True, phrase


# ── Existing allowlist members still pass (regression guard) ───────────


def test_existing_allowlist_skills_still_pass_workspace_mode_gate():
    for skill_id in (
        "engineering_integrations",
        "engineering_overview",
        "engineering_linear_sync",
        "code_review",
        "pr_triage",
        "calendar_invite",
    ):
        meta = _meta(skill_id)
        assert _workspace_mode_allows_tool_intent_skill(meta, "anything") is True, skill_id


# ── Unrelated tool-intent skills are still gated out ──────────────────


def test_unknown_tool_intent_skill_still_gated_out_unless_keyword_matches():
    """The allowlist is intentionally narrow — random tool-intent skills
    should not slip through. Only the integration-keyword fallback in
    the function can promote a non-allowlisted skill."""
    meta = _meta("some_random_skill")
    assert _workspace_mode_allows_tool_intent_skill(meta, "just chatting") is False


def test_non_tool_intent_skill_blocked_regardless_of_id():
    """The gate only considers ``output_format == 'tool_intents'``.
    A prose-format skill is rejected even with a known id."""
    meta = _meta("hybrie_compute_admin", output_format="prose")
    assert _workspace_mode_allows_tool_intent_skill(meta, "Add my OpenAI key") is False


def test_empty_meta_blocked():
    assert _workspace_mode_allows_tool_intent_skill(None, "Add my OpenAI key") is False
    assert _workspace_mode_allows_tool_intent_skill({}, "Add my OpenAI key") is False
