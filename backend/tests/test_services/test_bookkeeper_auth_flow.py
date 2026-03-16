import sys
import types
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.services.bookkeeper_browser_agent import BookkeeperBrowserAgent
from app.services.bookkeeper_prompts import _derive_statement_search_hint, _enforce_prompt_guardrails
from app.services.bookkeeper_worker import (
    _classify_blocked_reason,
    _compute_context_quality,
    _emit_bookkeeper_step_traces,
    _resolve_reconciliation_step_name,
    _should_run_browser_verification,
    _select_bookkeeper_retry_model,
    decide_xero_login_policy,
)
from app.services import bookkeeper_worker as bw


class _SessionCtx:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return False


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


def test_paid_match_prompt_contract_forbids_create_form_entry():
    prompt = _enforce_prompt_guardrails(
        "bank_reconciliation_paid_match",
        "Base prompt",
        {
            "xero_email": "demo@example.com",
            "xero_password": "secret",
            "has_stored_cookies": "true",
            "auth_state": "authenticated",
            "allow_login": "false",
            "published_paid_match_ready": "true",
            "statement_search_hint": "claude",
        },
    )

    assert "If the exact matched payment row is visible and the OK button is visible, click OK immediately." in prompt
    assert "Do NOT type into account code, contact, description, tax, or create-form fields" in prompt
    assert "Do NOT switch to Create unless no exact paid match row exists" in prompt
    assert "Do NOT open or rely on Find & Match" in prompt
    assert "Preferred first search query for this line: `claude`." in prompt


def test_paid_match_search_hint_prefers_short_distinctive_merchant_token():
    assert _derive_statement_search_hint("Claude.ai Subscription San Francisco Usa") == "claude"


@pytest.mark.asyncio
async def test_paid_match_step_traces_suppress_generic_fill_steps(monkeypatch):
    emitted: list[tuple[object, dict]] = []

    async def _fake_emit_trace(task_id: str, event_type: object, payload: dict) -> None:
        emitted.append((event_type, payload))

    monkeypatch.setattr(bw, "_emit_trace", _fake_emit_trace)

    await _emit_bookkeeper_step_traces(
        "task-123",
        [
            {
                "description": 'Selected account code 463 for the row and then clicked a "OK" button',
            }
        ],
        {
            "published_paid_match_ready": True,
            "reconciliation_mode": "paid_match_ok",
        },
    )

    step_events = {(event_type, payload.get("step_name")) for event_type, payload in emitted}
    assert (bw.ds.DurableSessionEventTypes.STEP_SKIPPED, "filled_account_code") in step_events
    assert (bw.ds.DurableSessionEventTypes.STEP_SKIPPED, "filled_description") in step_events
    assert (bw.ds.DurableSessionEventTypes.STEP_COMPLETED, "clicked_ok") in step_events


def test_paid_match_step_selected_after_publish_and_payment():
    task_data = {
        "extracted_data": {
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "paid"},
            },
        }
    }

    assert _resolve_reconciliation_step_name(task_data) == "bank_reconciliation_paid_match"


def test_standard_step_selected_without_paid_publish_handoff():
    task_data = {
        "extracted_data": {
            "bookkeeper_terminal_state": "bookkeeping",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "pending"},
            },
        }
    }

    assert _resolve_reconciliation_step_name(task_data) == "bank_reconciliation"


def test_paid_match_skips_browser_verification_fallback():
    task_data = {
        "extracted_data": {
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "paid"},
            },
        }
    }

    assert _should_run_browser_verification(task_data, "bank_reconciliation_paid_match") is False


def test_standard_reconciliation_keeps_browser_verification_fallback():
    task_data = {
        "extracted_data": {
            "bookkeeper_terminal_state": "bookkeeping",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "pending"},
            },
        }
    }

    assert _should_run_browser_verification(task_data, "bank_reconciliation") is True


def test_policy_blocks_login_nav_when_authenticated():
    reason = BookkeeperBrowserAgent()._classify_blocked_reason("policy_login_blocked", {})  # noqa: SLF001
    assert reason == "policy_login_blocked"


def test_browser_start_timeout_maps_to_infra_unavailable():
    reason = BookkeeperBrowserAgent()._classify_blocked_reason(  # noqa: SLF001
        "BrowserStartEvent timed out after 30.0s and interrupted any processing of 1 child events",
        {},
    )
    assert reason == "infra_unavailable"


def test_worker_classifies_auth_probe_timeout_as_infra_unavailable():
    reason = _classify_blocked_reason("infra_unavailable: auth probe exceeded 8.0s")
    assert reason == "infra_unavailable"


def test_paid_match_warmup_only_applies_to_first_authenticated_paid_match_attempt():
    agent = BookkeeperBrowserAgent()
    should_warm = agent._should_apply_paid_match_warmup(  # noqa: SLF001
        expected={"published_paid_match_ready": True, "reconciliation_mode": "paid_match_ok"},
        auth_state="authenticated",
        attempt_index=0,
    )
    should_not_warm = agent._should_apply_paid_match_warmup(  # noqa: SLF001
        expected={"published_paid_match_ready": True, "reconciliation_mode": "paid_match_ok"},
        auth_state="authenticated",
        attempt_index=1,
    )
    assert should_warm is True
    assert should_not_warm is False


def test_paid_match_zero_trajectory_gets_same_attempt_supplemental_retry():
    agent = BookkeeperBrowserAgent()
    should_retry = agent._should_retry_zero_trajectory(  # noqa: SLF001
        formatted={
            "success": False,
            "history": [],
            "evidence": {},
            "blocked_reason": "timeout",
        },
        expected={"published_paid_match_ready": True, "reconciliation_mode": "paid_match_ok"},
        attempt_index=0,
    )
    should_not_retry = agent._should_retry_zero_trajectory(  # noqa: SLF001
        formatted={
            "success": False,
            "history": [{"description": "opened page"}],
            "evidence": {},
            "blocked_reason": "timeout",
        },
        expected={"published_paid_match_ready": True, "reconciliation_mode": "paid_match_ok"},
        attempt_index=0,
    )
    assert should_retry is True
    assert should_not_retry is False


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


@pytest.mark.asyncio
async def test_execute_prefers_takeover_storage_state_over_cookie_fallback(monkeypatch):
    monkeypatch.setattr(bw, "_ensure_xero_credentials", lambda: None)

    stored_task = SimpleNamespace(
        id=uuid4(),
        extracted_data={},
    )
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: stored_task)),
        commit=AsyncMock(),
    )
    monkeypatch.setattr(bw, "get_async_session", lambda: _SessionCtx(session))
    monkeypatch.setattr(bw, "_emit_trace", AsyncMock())

    fallback_context_mock = AsyncMock(side_effect=AssertionError("fallback context should not be used"))
    monkeypatch.setattr(bw, "_get_browser_context", fallback_context_mock)

    from app.services import bookkeeper_browser_agent as bba

    seen: dict = {}

    async def _fake_probe_auth(*, task_id: str, storage_state: dict):
        seen["probe_storage_state"] = storage_state
        return {"authenticated": True, "final_url": "https://go.xero.com/app/!rV3f8/dashboard"}

    async def _fake_execute(*, storage_state: dict, **kwargs):
        seen["execute_storage_state"] = storage_state
        seen["execute_model"] = kwargs.get("model")
        return {
            "success": True,
            "result": {"reconciled": True, "amount_reconciled": "18.56", "method": "match"},
            "history": [],
        }

    monkeypatch.setattr(bba.bookkeeper_browser_agent, "probe_auth", _fake_probe_auth)
    monkeypatch.setattr(bba.bookkeeper_browser_agent, "execute", _fake_execute)

    task_data = {
        "id": str(uuid4()),
        "business_profile_id": str(uuid4()),
        "extracted_data": {
            "bookkeeper_takeover_storage_state": {
                "cookies": [{"name": "sid", "value": "x", "domain": ".xero.com", "path": "/"}],
                "origins": [{"origin": "https://go.xero.com", "localStorage": [{"name": "k", "value": "v"}]}],
            },
            "bookkeeper_takeover_storage_state_at": datetime.utcnow().isoformat(),
        },
    }

    out = await bw._execute_browser_step(task_data, "bank_reconciliation")

    assert out["success"] is True
    assert out["bookkeeper_auth_handoff_source"] == "storage_state"
    assert seen["execute_model"] == "MiniMaxAI/MiniMax-M2.1"
    assert fallback_context_mock.await_count == 0
    assert isinstance(seen["probe_storage_state"].get("origins"), list)
    assert isinstance(seen["execute_storage_state"].get("origins"), list)


def test_retry_model_selection_uses_primary_before_tail_retries(monkeypatch):
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_PRIMARY_MODEL", "MiniMaxAI/MiniMax-M2.1")
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_SECONDARY_MODEL", "zai-org/GLM-4.7-FP8")
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_SECONDARY_START_ATTEMPT", 5)

    selected = _select_bookkeeper_retry_model({"attempt_count": 4}, phase="execute")
    assert selected == "MiniMaxAI/MiniMax-M2.1"


def test_retry_model_selection_switches_to_secondary_on_tail_retries(monkeypatch):
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_PRIMARY_MODEL", "MiniMaxAI/MiniMax-M2.1")
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_SECONDARY_MODEL", "zai-org/GLM-4.7-FP8")
    monkeypatch.setattr(bw.settings, "BOOKKEEPER_RETRY_SECONDARY_START_ATTEMPT", 5)

    selected = _select_bookkeeper_retry_model({"attempt_count": 5}, phase="execute")
    assert selected == "zai-org/GLM-4.7-FP8"
