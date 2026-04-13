"""Unit tests for the tutor planner service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.tutor_planner import (
    FEATURES,
    _COMPLETION_CHECKS,
    _FEATURE_BY_KEY,
    _match_route,
    plan_tutor_directive,
)


# ---------------------------------------------------------------------------
# Route matching
# ---------------------------------------------------------------------------


class TestRouteMatching:
    def test_exact_match(self):
        assert _match_route("/profiles", "/profiles") is True

    def test_wildcard_match(self):
        assert _match_route("/ops/*/chat", "/ops/finance/chat") is True

    def test_wildcard_mismatch_segment_count(self):
        assert _match_route("/ops/*/chat", "/ops/finance/chat/extra") is False

    def test_no_match(self):
        assert _match_route("/ops/*/chat", "/settings") is False

    def test_different_segments(self):
        assert _match_route("/ops/*/chat", "/ops/finance/tasks") is False


# ---------------------------------------------------------------------------
# Feature registry integrity
# ---------------------------------------------------------------------------


class TestFeatureRegistry:
    def test_feature_count(self):
        assert len(FEATURES) == 10

    def test_all_features_in_lookup(self):
        for f in FEATURES:
            assert f.key in _FEATURE_BY_KEY

    def test_priorities_unique(self):
        priorities = [f.priority for f in FEATURES]
        assert len(priorities) == len(set(priorities))

    def test_completion_checks_cover_db_backed_features(self):
        expected = {
            "profile_confirm",
            "integration_connect",
            "team_invite",
            "workflow_approval",
            "workspace_access",
            "first_task",
        }
        assert set(_COMPLETION_CHECKS.keys()) == expected


# ---------------------------------------------------------------------------
# Completion signal checks
# ---------------------------------------------------------------------------


class TestCompletionChecks:
    def test_profile_confirm(self):
        assert _COMPLETION_CHECKS["profile_confirm"]({"profile_confirmed": True}) is True
        assert _COMPLETION_CHECKS["profile_confirm"]({"profile_confirmed": False}) is False
        assert _COMPLETION_CHECKS["profile_confirm"]({}) is False

    def test_integration_connect(self):
        assert _COMPLETION_CHECKS["integration_connect"]({"has_integrations": True}) is True
        assert _COMPLETION_CHECKS["integration_connect"]({"has_integrations": False}) is False

    def test_team_invite(self):
        assert _COMPLETION_CHECKS["team_invite"]({"team_size": 2}) is True
        assert _COMPLETION_CHECKS["team_invite"]({"team_size": 1}) is False
        assert _COMPLETION_CHECKS["team_invite"]({"team_size": 0}) is False

    def test_first_task(self):
        assert _COMPLETION_CHECKS["first_task"]({"task_count": 1}) is True
        assert _COMPLETION_CHECKS["first_task"]({"task_count": 0}) is False

    def test_workspace_access(self):
        assert _COMPLETION_CHECKS["workspace_access"]({"active_domains": ["finance", "growth"]}) is True
        assert _COMPLETION_CHECKS["workspace_access"]({"active_domains": ["finance"]}) is False
        assert _COMPLETION_CHECKS["workspace_access"]({"active_domains": []}) is False


# ---------------------------------------------------------------------------
# Planner logic (no LLM call needed for these cases)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestPlanTutorDirective:
    async def test_session_budget_exhausted(self):
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=3,
        )
        assert result is None

    async def test_single_candidate_returned_directly(self):
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "profile_confirm"
        assert result["targetId"] == "workspace.prompt.confirm-business-profile"
        assert "instruction" in result
        assert "spoken_hint" in result
        assert "conversation_context" in result

    async def test_completion_signal_skips_feature(self):
        """Profile already confirmed -> skip profile_confirm.
        integration_connect needs prereq (completions >= 1) but proficiency_map
        is empty, so no candidates remain."""
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": True},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is None

    async def test_prerequisite_met_returns_next(self):
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 1,
                    "tutor_shown_count": 0,
                    "tutor_dismissed_count": 0,
                }
            },
            business_state={"profile_confirmed": True, "has_integrations": False},
            available_targets=["workspace.prompt.connect-first-integration"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "integration_connect"

    async def test_mastered_feature_skipped(self):
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 3,
                    "tutor_shown_count": 5,
                    "tutor_dismissed_count": 0,
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is None

    async def test_no_matching_targets(self):
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": False},
            available_targets=["nonexistent.target"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is None

    async def test_wrong_route(self):
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/settings/general",
            session_directive_count=0,
        )
        assert result is None

    async def test_best_target_picked_from_available(self):
        """When multiple targetIds exist, pick the first one in available_targets."""
        result = await plan_tutor_directive(
            proficiency_map={},
            business_state={"profile_confirmed": False},
            available_targets=[
                "profile.editor.tab.general",
                "workspace.prompt.confirm-business-profile",
            ],
            route="/profiles",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "profile_confirm"
        # The feature's targetIds are ordered: workspace.prompt..., setup.business..., profile.editor...
        # The first one found in available_targets should be workspace.prompt...
        assert result["targetId"] == "workspace.prompt.confirm-business-profile"

    async def test_profiles_route_team_invite(self):
        """On /profiles with profile confirmed, team_invite should be offered."""
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 1,
                    "tutor_shown_count": 0,
                    "tutor_dismissed_count": 0,
                }
            },
            business_state={
                "profile_confirmed": True,
                "has_integrations": False,
                "team_size": 1,
            },
            available_targets=["profile.editor.tab.team"],
            route="/profiles",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "team_invite"

    # -----------------------------------------------------------------------
    # Dismissed-feature exponential backoff
    # -----------------------------------------------------------------------

    async def test_dismissed_recent_skipped(self):
        """Feature dismissed 2+ times with recent last_shown should be skipped.

        dismissed_count=2 -> cooldown = 2^2 = 4 hours.
        Last shown 1 hour ago -> still within cooldown -> skip.
        """
        now = datetime.now(timezone.utc)
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 0,
                    "tutor_shown_count": 3,
                    "tutor_dismissed_count": 2,
                    "last_tutor_shown_at": now - timedelta(hours=1),
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is None

    async def test_dismissed_old_enough_not_skipped(self):
        """Feature dismissed 2 times but last shown 5 hours ago should NOT be skipped.

        dismissed_count=2 -> cooldown = 2^2 = 4 hours.
        Last shown 5 hours ago -> past cooldown -> allow.
        """
        now = datetime.now(timezone.utc)
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 0,
                    "tutor_shown_count": 3,
                    "tutor_dismissed_count": 2,
                    "last_tutor_shown_at": now - timedelta(hours=5),
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "profile_confirm"

    async def test_dismissed_once_not_subject_to_backoff(self):
        """dismissed_count=1 (< 2) should NOT trigger the backoff rule."""
        now = datetime.now(timezone.utc)
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 0,
                    "tutor_shown_count": 2,
                    "tutor_dismissed_count": 1,
                    "last_tutor_shown_at": now - timedelta(minutes=5),
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "profile_confirm"

    async def test_dismissed_with_iso_string_timestamp(self):
        """Backoff logic should handle last_tutor_shown_at as an ISO string too."""
        now = datetime.now(timezone.utc)
        recent_iso = (now - timedelta(hours=1)).isoformat()
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 0,
                    "tutor_shown_count": 3,
                    "tutor_dismissed_count": 2,
                    "last_tutor_shown_at": recent_iso,
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is None

    async def test_dismissed_with_none_timestamp_not_skipped(self):
        """dismissed_count >= 2 but last_tutor_shown_at is None -> don't skip."""
        result = await plan_tutor_directive(
            proficiency_map={
                "profile_confirm": {
                    "completions": 0,
                    "tutor_shown_count": 0,
                    "tutor_dismissed_count": 3,
                    "last_tutor_shown_at": None,
                }
            },
            business_state={"profile_confirmed": False},
            available_targets=["workspace.prompt.confirm-business-profile"],
            route="/ops/finance/chat",
            session_directive_count=0,
        )
        assert result is not None
        assert result["feature_key"] == "profile_confirm"
