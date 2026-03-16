import inspect
import sys
import types
from unittest.mock import AsyncMock

import pytest

if "supabase" not in sys.modules:
    supabase_stub = types.ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

from app.services import bookkeeper_paid_match_v2 as pmv2
from app.services import bookkeeper_worker as bw


class _FakeStep:
    def __init__(self) -> None:
        self.runs: list[str] = []

    async def run(self, name, fn):  # noqa: ANN001
        self.runs.append(name)
        value = fn()
        if inspect.isawaitable(value):
            return await value
        return value

    def get_completed_steps(self):
        return list(self.runs)


def _task_data() -> dict:
    return {
        "id": "task-123",
        "business_profile_id": "24c7a1f8-485e-4053-ad69-5adacc95e6d1",
        "owner_user_id": "ec3dece1-11ad-4690-9a0d-3eb168959ca0",
        "provider": "xero",
        "attempt_count": 1,
        "max_attempts": 6,
        "extracted_data": {
            "amount": 90.0,
            "currency": "GBP",
            "contact_name": "Anthropic, PBC",
            "description": "Claude.ai Subscription San Francisco Usa",
            "reference": "TEST-REF-2",
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "accounting_publish": {
                "status": "published",
                "payment": {"status": "paid"},
            },
        },
    }


def test_should_use_paid_match_v2_when_enabled(monkeypatch):
    monkeypatch.setattr(pmv2.settings, "BOOKKEEPER_PAID_MATCH_V2_ENABLED", True)
    assert pmv2.should_use_paid_match_v2(_task_data(), "bank_reconciliation_paid_match") is True


def test_should_not_use_paid_match_v2_when_disabled(monkeypatch):
    monkeypatch.setattr(pmv2.settings, "BOOKKEEPER_PAID_MATCH_V2_ENABLED", False)
    assert pmv2.should_use_paid_match_v2(_task_data(), "bank_reconciliation_paid_match") is False


@pytest.mark.asyncio
async def test_run_paid_match_v2_approves_from_api_without_browser_verify(monkeypatch):
    step = _FakeStep()
    task_data = _task_data()
    emitted: list[tuple[object, dict]] = []

    async def _fake_emit_trace(task_id: str, event_type: object, payload: dict) -> None:
        emitted.append((event_type, payload))

    monkeypatch.setattr(bw, "_emit_trace", _fake_emit_trace)
    monkeypatch.setattr(bw, "_store_execution_timeline", AsyncMock())
    monkeypatch.setattr(bw, "_emit_bookkeeper_step_traces", AsyncMock())
    monkeypatch.setattr(
        pmv2,
        "_execute_paid_match_browser_step_v2",
        AsyncMock(
            return_value={
                "success": True,
                "reconciled": True,
                "history": [{"description": 'clicked a "OK" button'}],
                "evidence": {
                    "inline_reconcile_confirmed": True,
                    "verified_amount": "90.00",
                    "verified_vendor": "Anthropic, PBC",
                    "final_url": "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc",
                },
            }
        ),
    )
    monkeypatch.setattr(
        bw,
        "_verify_reconciliation_via_api",
        AsyncMock(
            return_value={
                "verified": True,
                "reason": "live_payment_is_reconciled",
                "available": True,
                "applicable": True,
                "provider": "xero",
                "target_transaction_id": None,
                "matched_transaction_id": "PAY-1",
            }
        ),
    )
    monkeypatch.setattr(bw, "_capture_recording", lambda result: {"url": "recording", "duration": 3})
    complete_task = AsyncMock()
    monkeypatch.setattr(bw, "_complete_task", complete_task)

    out = await pmv2.run_paid_match_v2(None, step, task_data)

    assert out["outcome"] == "approved"
    assert "bank-reconciliation-paid-match" in step.runs
    assert "verify-reconciliation-api" in step.runs
    assert "verify-reconciliation-browser" not in step.runs
    assert "verify-reconciliation" not in step.runs
    assert "verify-reconciliation-evidence" not in step.runs
    complete_task.assert_awaited_once()
    assert any(payload.get("gate") == "api_reconciliation_status" for _, payload in emitted)


@pytest.mark.asyncio
async def test_run_paid_match_v2_uses_evidence_fallback_without_browser_verify(monkeypatch):
    step = _FakeStep()
    task_data = _task_data()

    monkeypatch.setattr(bw, "_emit_trace", AsyncMock())
    monkeypatch.setattr(bw, "_store_execution_timeline", AsyncMock())
    monkeypatch.setattr(bw, "_emit_bookkeeper_step_traces", AsyncMock())
    monkeypatch.setattr(
        pmv2,
        "_execute_paid_match_browser_step_v2",
        AsyncMock(
            return_value={
                "success": True,
                "history": [{"description": 'clicked a "OK" button'}],
                "evidence": {
                    "inline_reconcile_confirmed": True,
                    "verified_amount": "90.00",
                    "verified_vendor": "Anthropic, PBC",
                    "final_url": "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc",
                },
            }
        ),
    )
    monkeypatch.setattr(
        bw,
        "_verify_reconciliation_via_api",
        AsyncMock(
            return_value={
                "verified": False,
                "reason": "live_payment_not_found",
                "available": True,
                "applicable": True,
            }
        ),
    )
    monkeypatch.setattr(
        bw,
        "_verify_reconciliation_evidence",
        AsyncMock(return_value={"verified": True, "reason": "inline_reconcile_confirmed", "amount_ok": True, "vendor_ok": True, "final_url": "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc"}),
    )
    monkeypatch.setattr(bw, "_capture_recording", lambda result: {"url": "recording", "duration": 3})
    complete_task = AsyncMock()
    monkeypatch.setattr(bw, "_complete_task", complete_task)

    out = await pmv2.run_paid_match_v2(None, step, task_data)

    assert out["outcome"] == "approved"
    assert "verify-reconciliation-api" in step.runs
    assert "verify-reconciliation-evidence" in step.runs
    assert "verify-reconciliation-browser" not in step.runs
    assert "verify-reconciliation" not in step.runs
    complete_task.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_paid_match_v2_marks_needs_context_on_auth_wall(monkeypatch):
    step = _FakeStep()
    task_data = _task_data()

    monkeypatch.setattr(bw, "_emit_trace", AsyncMock())
    monkeypatch.setattr(
        pmv2,
        "_execute_paid_match_browser_step_v2",
        AsyncMock(
            return_value={
                "success": False,
                "blocked_reason": "login_wall",
                "error": "Xero authentication required.",
                "auth_state": "unauthenticated",
                "history": [],
                "evidence": {},
                "auth_probe_final_url": "https://login.xero.com/identity/user/login",
            }
        ),
    )
    mark_needs_context = AsyncMock()
    monkeypatch.setattr(bw, "_mark_task_needs_context_takeover", mark_needs_context)
    monkeypatch.setattr(bw, "_emit_bookkeeper_step_traces", AsyncMock())

    out = await pmv2.run_paid_match_v2(None, step, task_data)

    assert out["outcome"] == "needs_context"
    assert "verify-reconciliation-api" not in step.runs
    assert "verify-reconciliation-browser" not in step.runs
    mark_needs_context.assert_awaited_once()
