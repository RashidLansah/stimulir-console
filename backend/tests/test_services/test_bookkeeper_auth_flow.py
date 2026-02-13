import sys
import types

import pytest

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.services.bookkeeper_browser_agent import BookkeeperBrowserAgent
from app.services.bookkeeper_prompts import _enforce_prompt_guardrails
from app.services.bookkeeper_worker import _classify_blocked_reason, _compute_context_quality, decide_xero_login_policy


def test_preflight_sets_authenticated_with_valid_context():
    cookies = [
        {"domain": ".xero.com", "name": f"c{i}", "value": "v"} for i in range(50)
    ] + [{"domain": "go.xero.com", "name": "sid", "value": "1"}]

    score, reason = _compute_context_quality(
        cookies,
        context_age_seconds=60,
        required_domains=[".xero.com", "go.xero.com"],
    )

    assert score >= 70
    assert reason == "ok"


def test_auth_wall_maps_to_waf_block_and_needs_human():
    reason = _classify_blocked_reason("Access denied by Akamai challenge")
    assert reason == "waf_block"


def test_stale_context_requires_takeover():
    cookies = [{"domain": ".xero.com", "name": f"c{i}", "value": "v"} for i in range(10)]
    score, reason = _compute_context_quality(
        cookies,
        context_age_seconds=99999,
        required_domains=[".xero.com"],
    )

    assert score < 70
    assert reason in {"stale", "low_cookie_count"}


def test_prompt_contract_disallows_login_when_allow_login_false():
    prompt = _enforce_prompt_guardrails(
        "bank_reconciliation",
        "Base prompt",
        {
            "xero_email": "demo@example.com",
            "xero_password": "secret",
            "has_stored_cookies": "true",
            "auth_state": "authenticated",
            "allow_login": "false",
        },
    )

    assert "allow_login=false" in prompt
    assert "NEVER navigate to login.xero.com" in prompt


def test_policy_blocks_login_nav_when_authenticated():
    reason = BookkeeperBrowserAgent()._classify_blocked_reason("policy_login_blocked", {})  # noqa: SLF001
    assert reason == "policy_login_blocked"


def test_format_result_uses_structured_output_when_message_missing():
    agent = BookkeeperBrowserAgent()
    formatted = agent._format_result(  # noqa: SLF001
        {
            "success": False,
            "output": {
                "reconciled": False,
                "reauth_required": True,
                "notes": "Agent stuck at login page for multiple steps. Session cookies may be expired.",
            },
            "history": [],
        }
    )
    assert formatted["error"] == "Agent stuck at login page for multiple steps. Session cookies may be expired."
    assert formatted["blocked_reason"] == "login_wall"


def test_format_result_prefers_explicit_blocked_reason_from_output():
    agent = BookkeeperBrowserAgent()
    formatted = agent._format_result(  # noqa: SLF001
        {
            "success": False,
            "output": {
                "reconciled": False,
                "blocked_reason": "model_action_schema_error",
                "notes": "Validation failed for ActionModelUnion",
            },
        }
    )
    assert formatted["blocked_reason"] == "model_action_schema_error"
    assert "Validation failed" in formatted["error"]


def test_session_only_authenticated_probe_disallows_login():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="session_only",
        probe_authenticated=True,
        probe_blocked_reason=None,
        login_attempted=False,
    )
    assert auth_state == "authenticated"
    assert allow_login is False
    assert requires_handoff is False
    assert blocked_reason is None


def test_session_only_unauthenticated_probe_goes_to_runtime():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="session_only",
        probe_authenticated=False,
        probe_blocked_reason=None,
        login_attempted=False,
    )
    assert auth_state == "unauthenticated"
    assert allow_login is False
    assert requires_handoff is False
    assert blocked_reason is None


def test_session_only_unauthenticated_probe_explicit_block_reqs_handoff():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="session_only",
        probe_authenticated=False,
        probe_blocked_reason="login_wall",
        login_attempted=False,
    )
    assert auth_state == "unauthenticated"
    assert allow_login is False
    assert requires_handoff is True
    assert blocked_reason == "login_wall"


def test_controlled_login_mode_allows_single_login_attempt():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="controlled_login",
        probe_authenticated=False,
        probe_blocked_reason=None,
        login_attempted=False,
    )
    assert auth_state == "unauthenticated"
    assert allow_login is True
    assert requires_handoff is False
    assert blocked_reason is None


def test_one_login_attempt_then_needs_human():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="controlled_login",
        probe_authenticated=False,
        probe_blocked_reason=None,
        login_attempted=True,
    )
    assert auth_state == "unauthenticated"
    assert allow_login is False
    assert requires_handoff is True
    assert blocked_reason == "login_wall"


def test_probe_waf_fast_handoff():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="session_only",
        probe_authenticated=False,
        probe_blocked_reason="waf_block",
        login_attempted=False,
    )
    assert auth_state == "unauthenticated"
    assert allow_login is False
    assert requires_handoff is True
    assert blocked_reason == "waf_block"


def test_probe_error_does_not_force_handoff_in_session_only():
    auth_state, allow_login, requires_handoff, blocked_reason = decide_xero_login_policy(
        auth_mode="session_only",
        probe_authenticated=False,
        probe_blocked_reason=None,
        login_attempted=False,
        probe_error="probe_runtime_exception",
    )
    assert auth_state == "unknown"
    assert allow_login is False
    assert requires_handoff is False
    assert blocked_reason is None
