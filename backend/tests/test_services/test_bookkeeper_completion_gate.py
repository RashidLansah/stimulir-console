import pytest

from app.services.bookkeeper_browser_agent import BookkeeperBrowserAgent
from app.services.bookkeeper_worker import _verify_reconciliation, _verify_reconciliation_evidence


@pytest.mark.asyncio
async def test_evidence_gate_approves_when_reconciled_list_verified():
    task_data = {"extracted_data": {"amount": 18.56}}
    result = {
        "evidence": {
            "final_url": "https://go.xero.com/app/!rV3f8/bank-rec/reconciled-transactions/abc",
            "reconciled_list_url": "https://go.xero.com/app/!rV3f8/bank-rec/reconciled-transactions/abc",
            "verified_in_reconciled_list": True,
            "verified_amount": "18.56",
            "verified_vendor": "Supabase",
        }
    }

    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is True
    assert out["reason"] == "reconciled_list_verified"


@pytest.mark.asyncio
async def test_evidence_gate_rejects_on_amount_mismatch():
    task_data = {"extracted_data": {"amount": 18.56}}
    result = {
        "evidence": {
            "final_url": "https://go.xero.com/app/!rV3f8/bank-rec/reconciled-transactions/abc",
            "reconciled_list_url": "https://go.xero.com/app/!rV3f8/bank-rec/reconciled-transactions/abc",
            "verified_in_reconciled_list": True,
            "verified_amount": "18.54",
            "verified_vendor": "Supabase",
        }
    }

    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is False
    assert out["reason"] == "amount_mismatch"


@pytest.mark.asyncio
async def test_verify_reconciliation_allows_inferred_method_without_vendor_fields():
    task_data = {"extracted_data": {"amount": 18.56}}
    result = {
        "reconciled": True,
        "amount_reconciled": "18.56",
        "method": "inferred_success_missing_output",
    }
    out = await _verify_reconciliation(task_data, result)
    assert out["verified"] is True


def test_success_true_never_sets_policy_login_blocked():
    agent = BookkeeperBrowserAgent()
    formatted = agent._format_result(  # noqa: SLF001
        {
            "success": True,
            "output": {"policy_login_xero_observed": True, "policy_urls": ["https://login.xero.com/identity/user/login"]},
            "history": [],
            "evidence": {"final_url": "https://go.xero.com/app/!rV3f8/dashboard"},
        }
    )
    assert formatted["success"] is True
    assert formatted.get("blocked_reason") is None
