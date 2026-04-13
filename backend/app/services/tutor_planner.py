"""LLM-powered tutor planner service.

Takes the user's proficiency map, current business state, and available
tutor targets on the page, then decides what to teach next.  Uses hard
pre-filtering rules first and only calls Claude Haiku when 2+ candidates
remain after filtering.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Anthropic API constants
# ---------------------------------------------------------------------------

_ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_MODEL = "claude-haiku-4-5-20251001"
_ANTHROPIC_VERSION = "2023-06-01"
_ANTHROPIC_TIMEOUT = 10.0  # seconds - Haiku is fast; keep tight

# ---------------------------------------------------------------------------
# Server-side mirror of the frontend feature registry
# ---------------------------------------------------------------------------

_CHAT_WORKSPACE = "/ops/*/chat"
_PROFILES = "/profiles"


class _TutorFeature:
    """Lightweight server-side representation of a tutor feature."""

    __slots__ = (
        "key",
        "label",
        "category",
        "version",
        "priority",
        "completion_signal",
        "routes",
        "target_ids",
        "instruction",
        "spoken_hint",
        "conversation_context",
        "prerequisite_keys",
    )

    def __init__(
        self,
        *,
        key: str,
        label: str,
        category: str,
        version: int,
        priority: int,
        completion_signal: str,
        routes: list[str],
        target_ids: list[str],
        instruction: str,
        spoken_hint: str,
        conversation_context: str,
        prerequisite_keys: list[str] | None = None,
    ) -> None:
        self.key = key
        self.label = label
        self.category = category
        self.version = version
        self.priority = priority
        self.completion_signal = completion_signal
        self.routes = routes
        self.target_ids = target_ids
        self.instruction = instruction
        self.spoken_hint = spoken_hint
        self.conversation_context = conversation_context
        self.prerequisite_keys = prerequisite_keys or []


# The feature list mirrors frontend/desktop/src/lib/tutor/feature-registry.ts
# exactly.  Keep these in sync when the frontend registry changes.
FEATURES: list[_TutorFeature] = [
    _TutorFeature(
        key="profile_confirm",
        label="Confirm business profile",
        category="onboarding",
        version=1,
        priority=1,
        completion_signal="profile metadata.setup_draft is false",
        routes=[_CHAT_WORKSPACE, _PROFILES],
        target_ids=[
            "workspace.prompt.confirm-business-profile",
            "setup.business_profile.confirm_button",
            "profile.editor.tab.general",
        ],
        instruction="Confirm your business profile to get started.",
        spoken_hint="Let's get your profile confirmed so the workspace knows who you are.",
        conversation_context=(
            "The user needs to confirm their business profile. This is the very first "
            "onboarding step. They should review the pre-filled business name and industry, "
            "correct anything that looks off, then press the confirm button. Once confirmed "
            "the profile exits draft mode and unlocks the rest of the setup flow."
        ),
    ),
    _TutorFeature(
        key="integration_connect",
        label="Connect first integration",
        category="integrations",
        version=1,
        priority=2,
        completion_signal="at least one active integration",
        routes=[_CHAT_WORKSPACE, _PROFILES],
        target_ids=[
            "workspace.prompt.connect-first-integration",
            "setup.integrations.section",
            "profile.editor.tab.integrations",
        ],
        instruction="Connect your first integration to pull in live data.",
        spoken_hint=(
            "Now let's connect an integration -- this is how your workspace pulls in "
            "real data from tools like Xero or Stripe."
        ),
        conversation_context=(
            "The user should connect at least one external integration (e.g. Xero, "
            "QuickBooks, Stripe, Attio). Integrations are managed via OAuth through Nango. "
            "They can start from the workspace prompt card or from the Integrations tab "
            "inside the profile editor. Once one connection is active this step is complete."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="team_invite",
        label="Invite first team member",
        category="team",
        version=1,
        priority=3,
        completion_signal="profile members > 1",
        routes=[_PROFILES],
        target_ids=[
            "profile.editor.tab.team",
            "profile.team.invite_form",
        ],
        instruction="Invite a team member to collaborate on this workspace.",
        spoken_hint="You can invite teammates so they can review tasks and collaborate with you here.",
        conversation_context=(
            "The user should invite at least one other person to the business profile. "
            "Team members can be added from the Team tab in the profile editor. Each member "
            "receives an email invitation and can be assigned a role (owner, admin, or member). "
            "The step completes when the profile has more than one member."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="workflow_approval",
        label="Configure approval rules",
        category="workflows",
        version=1,
        priority=4,
        completion_signal="approval_workflows.requires_approval is set",
        routes=[_PROFILES],
        target_ids=[
            "profile.editor.tab.workflows",
            "profile.workflows.approval_toggle",
        ],
        instruction="Set up approval rules so tasks need sign-off before they run.",
        spoken_hint=(
            "Approval rules let you decide which actions need a human thumbs-up "
            "before the agent runs them."
        ),
        conversation_context=(
            "The user should configure their approval workflow settings. This is done from "
            "the Workflows tab in the profile editor. Toggling 'requires_approval' on ensures "
            "that certain task types are held for human review before the agent executes them. "
            "This step completes once the approval toggle has been explicitly set."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="workspace_access",
        label="Enable AI workspace domains",
        category="workflows",
        version=1,
        priority=5,
        completion_signal="at least one non-default domain enabled",
        routes=[_PROFILES],
        target_ids=["profile.workflows.workspace_access"],
        instruction="Enable the workspace domains your team needs -- finance, engineering, or growth.",
        spoken_hint=(
            "Pick which workspace domains to turn on. Each one gives the agent a "
            "different set of tools and context."
        ),
        conversation_context=(
            "The user can enable or disable AI workspace domains (finance, engineering, growth) "
            "from the Workflows tab. By default only one domain is active. Enabling additional "
            "domains unlocks domain-specific tools, prompts, and task types. The step completes "
            "when at least one non-default domain has been explicitly enabled."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="first_task",
        label="Run first task from workspace",
        category="tasks",
        version=1,
        priority=6,
        completion_signal="task count > 0",
        routes=[_CHAT_WORKSPACE],
        target_ids=[
            "workspace.prompt.run-first-task",
            "setup.enter_workspace.button",
        ],
        instruction="Kick off your first task to see the agent in action.",
        spoken_hint=(
            "Time to run your first task. Pick one of the suggested prompts or describe "
            "what you need and the agent will take it from there."
        ),
        conversation_context=(
            "The user should create and run their first task from the workspace. They can "
            "click a suggested prompt card or type a request directly into the chat composer. "
            "The agent will create a task, execute it (possibly with browser automation), and "
            "present results for review. The step completes when the business profile has at "
            "least one task."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="composer_chat",
        label="Send first chat message",
        category="workspace",
        version=1,
        priority=7,
        completion_signal="user has sent at least 1 message",
        routes=[_CHAT_WORKSPACE],
        target_ids=["workspace.chat.composer"],
        instruction="Type a message in the composer to start a conversation with the agent.",
        spoken_hint="Go ahead and type something in the chat. The agent is ready to help with whatever you need.",
        conversation_context=(
            "The user should send their first message through the workspace chat composer. "
            "This can be a question, a task request, or just a greeting. The composer supports "
            "rich input including file attachments and voice. The step completes once any "
            "message has been sent."
        ),
        prerequisite_keys=["profile_confirm"],
    ),
    _TutorFeature(
        key="first_artifact",
        label="Generate or export first artifact",
        category="workspace",
        version=1,
        priority=8,
        completion_signal="user has generated 1+ artifact",
        routes=[_CHAT_WORKSPACE],
        target_ids=["workspace.artifact.pane"],
        instruction="Generate an artifact -- a report, document, or export -- from the workspace.",
        spoken_hint=(
            "Ask the agent to create something you can export, like a report or a document. "
            "It will show up in the artifact pane on the right."
        ),
        conversation_context=(
            "The user should trigger the creation of at least one artifact. Artifacts are "
            "generated when the agent produces structured output such as reports, spreadsheets, "
            "documents, or code. They appear in the artifact pane to the right of the chat. "
            "The user can also export them. The step completes when the user has generated "
            "at least one artifact."
        ),
        prerequisite_keys=["composer_chat"],
    ),
    _TutorFeature(
        key="govern_mode",
        label="Use the Govern tab",
        category="workspace",
        version=1,
        priority=9,
        completion_signal="user has toggled to govern mode 1+ times",
        routes=[_CHAT_WORKSPACE],
        target_ids=["desktop.header.govern_tab"],
        instruction="Switch to Govern mode to review and manage agent actions.",
        spoken_hint=(
            "Try switching to Govern mode. That is where you review what the agent has done "
            "and approve or reject its actions."
        ),
        conversation_context=(
            "The user should switch to the Govern tab at least once. Govern mode shows a "
            "task feed where the user can review, approve, or reject agent-executed actions. "
            "It provides audit trails and session replays. The toggle is in the desktop header. "
            "The step completes when the user has switched to govern mode at least once."
        ),
        prerequisite_keys=["composer_chat"],
    ),
    _TutorFeature(
        key="domain_switch",
        label="Switch between workspace domains",
        category="workspace",
        version=1,
        priority=10,
        completion_signal="user has used 2+ domains",
        routes=[_CHAT_WORKSPACE],
        target_ids=[
            "desktop.header.domain_selector",
            "business.switcher.domain",
        ],
        instruction="Switch to a different workspace domain to explore what each one offers.",
        spoken_hint=(
            "Try switching between domains -- finance, engineering, or growth. Each one "
            "gives the agent a different toolkit."
        ),
        conversation_context=(
            "The user should switch between at least two workspace domains (finance, "
            "engineering, growth). The domain selector is in the desktop header and also "
            "available in the business switcher. Each domain scopes the agent to different "
            "tools, integrations, and task types. The step completes when the user has "
            "accessed at least two different domains."
        ),
        prerequisite_keys=["workspace_access"],
    ),
]

_FEATURE_BY_KEY: dict[str, _TutorFeature] = {f.key: f for f in FEATURES}

# ---------------------------------------------------------------------------
# Completion-signal evaluation
# ---------------------------------------------------------------------------
# Hard-coded checks that mirror the human-readable completionSignal strings.
# Features without a DB-backed signal (composer_chat, first_artifact,
# govern_mode, domain_switch) are not represented here -- they rely on the
# proficiency `completions` counter reaching 3 instead.

_COMPLETION_CHECKS: dict[str, Callable[[dict[str, Any]], bool]] = {
    "profile_confirm": lambda s: s.get("profile_confirmed", False) is True,
    "integration_connect": lambda s: s.get("has_integrations", False) is True,
    "team_invite": lambda s: (s.get("team_size", 0) or 0) > 1,
    "workflow_approval": lambda s: s.get("has_approval_workflow", False) is True,
    "workspace_access": lambda s: len(s.get("active_domains", []) or []) > 1,
    "first_task": lambda s: (s.get("task_count", 0) or 0) > 0,
}

# ---------------------------------------------------------------------------
# Route matching (mirrors frontend matchRoute)
# ---------------------------------------------------------------------------


def _match_route(pattern: str, route: str) -> bool:
    """Segment-level route match where ``*`` is a single-segment wildcard."""
    if pattern == route:
        return True
    pattern_parts = pattern.split("/")
    route_parts = route.split("/")
    if len(pattern_parts) != len(route_parts):
        return False
    return all(
        seg == "*" or seg == route_parts[i]
        for i, seg in enumerate(pattern_parts)
    )


def _feature_matches_route(feature: _TutorFeature, route: str) -> bool:
    normalized = route.rstrip("/") or "/"
    return any(_match_route(p, normalized) for p in feature.routes)


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------


async def _pick_via_llm(
    candidates: list[_TutorFeature],
    proficiency_map: dict[str, dict[str, Any]],
    business_state: dict[str, Any],
    route: str,
) -> _TutorFeature:
    """Call Claude Haiku to rank candidates and pick the best one.

    Falls back to the highest-priority (lowest number) candidate on any
    LLM error to avoid blocking the tutor flow.
    """
    api_key = settings.ANTHROPIC_API_KEY
    if not api_key:
        logger.warning("tutor_planner: ANTHROPIC_API_KEY not set; falling back to priority order")
        return candidates[0]

    # Build the candidate list for the prompt.
    candidate_lines: list[str] = []
    for feat in candidates:
        prof = proficiency_map.get(feat.key, {})
        shown = prof.get("tutor_shown_count", 0)
        dismissed = prof.get("tutor_dismissed_count", 0)
        completed = prof.get("completions", 0)
        candidate_lines.append(
            f"- {feat.key}: {feat.label} "
            f"(priority {feat.priority}, shown {shown}x, dismissed {dismissed}x, completed {completed}x)"
        )

    integrations_count = 1 if business_state.get("has_integrations") else 0
    prompt = (
        "You are a tutor for the Stimulir platform. Pick the single most helpful "
        "feature to teach this user right now.\n\n"
        f"Current state:\n"
        f"- Route: {route}\n"
        f"- Profile confirmed: {'yes' if business_state.get('profile_confirmed') else 'no'}\n"
        f"- Integrations connected: {integrations_count}\n"
        f"- Team size: {business_state.get('team_size', 0)}\n"
        f"- Tasks completed: {business_state.get('task_count', 0)}\n\n"
        f"Candidates (by priority):\n"
        + "\n".join(candidate_lines)
        + "\n\n"
        "Rules:\n"
        "- Prefer lower priority number (more fundamental features first)\n"
        "- Prefer features never shown over those dismissed\n"
        "- If user dismissed a feature recently, pick something else\n"
        "- Return ONLY the feature_key, nothing else."
    )

    try:
        async with httpx.AsyncClient(timeout=_ANTHROPIC_TIMEOUT) as client:
            resp = await client.post(
                _ANTHROPIC_API_URL,
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": _ANTHROPIC_VERSION,
                    "content-type": "application/json",
                },
                json={
                    "model": _ANTHROPIC_MODEL,
                    "max_tokens": 64,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            data = resp.json()

            # Extract the text from the response content blocks.
            chosen_key = ""
            for block in data.get("content", []):
                if block.get("type") == "text":
                    chosen_key = block["text"].strip()
                    break

            # Validate the LLM picked one of the candidates.
            candidate_keys = {f.key for f in candidates}
            if chosen_key in candidate_keys:
                return _FEATURE_BY_KEY[chosen_key]

            logger.warning(
                "tutor_planner: LLM returned unknown key %r; falling back to priority",
                chosen_key,
            )
    except Exception:
        logger.exception("tutor_planner: LLM call failed; falling back to priority order")

    return candidates[0]


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


async def plan_tutor_directive(
    *,
    proficiency_map: dict[str, dict[str, Any]],
    business_state: dict[str, Any],
    available_targets: list[str],
    route: str,
    session_directive_count: int = 0,
) -> dict[str, Any] | None:
    """Decide the next tutor directive to show the user.

    Returns a directive dict ready to be sent to the frontend, or ``None``
    if no directive should be shown right now.
    """
    # Session budget check.
    if session_directive_count >= 3:
        return None

    now = datetime.now(timezone.utc)
    available_set = set(available_targets)
    candidates: list[_TutorFeature] = []

    for feature in FEATURES:
        # 1. At least one targetId must be present on the page.
        if not any(tid in available_set for tid in feature.target_ids):
            continue

        # 2. Feature must be relevant to the current route.
        if not _feature_matches_route(feature, route):
            continue

        prof = proficiency_map.get(feature.key, {})
        completions = prof.get("completions", 0)
        dismissed = prof.get("tutor_dismissed_count", 0)

        # 3. User already knows this feature.
        if completions >= 3:
            continue

        # 4. Exponential backoff on dismissed features.
        if dismissed >= 2:
            last_shown_raw = prof.get("last_tutor_shown_at")
            if last_shown_raw is not None:
                if isinstance(last_shown_raw, str):
                    try:
                        last_shown = datetime.fromisoformat(last_shown_raw)
                    except ValueError:
                        last_shown = None
                elif isinstance(last_shown_raw, datetime):
                    last_shown = last_shown_raw
                else:
                    last_shown = None

                if last_shown is not None:
                    cooldown = timedelta(hours=2 ** dismissed)
                    if now - last_shown < cooldown:
                        continue

        # 5. Check prerequisite completion.
        prerequisites_met = True
        for prereq_key in feature.prerequisite_keys:
            prereq_prof = proficiency_map.get(prereq_key, {})
            if prereq_prof.get("completions", 0) < 1:
                prerequisites_met = False
                break
        if not prerequisites_met:
            continue

        # 6. Skip if completion signal already satisfied by business state.
        check_fn = _COMPLETION_CHECKS.get(feature.key)
        if check_fn is not None and check_fn(business_state):
            continue

        candidates.append(feature)

    # Sort candidates by priority (ascending = most fundamental first).
    candidates.sort(key=lambda f: f.priority)

    if not candidates:
        return None

    # 0 or 1 candidate: no LLM needed.
    if len(candidates) == 1:
        chosen = candidates[0]
    else:
        chosen = await _pick_via_llm(candidates, proficiency_map, business_state, route)

    # Pick the first targetId that is present on the page.
    best_target = next(
        (tid for tid in chosen.target_ids if tid in available_set),
        chosen.target_ids[0],
    )

    return {
        "feature_key": chosen.key,
        "targetId": best_target,
        "instruction": chosen.instruction,
        "spoken_hint": chosen.spoken_hint,
        "conversation_context": chosen.conversation_context,
    }
