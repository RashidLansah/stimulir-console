import pytest

from app.services.bookkeeper_browser_agent import BookkeeperBrowserAgent
from app.services import bookkeeper_worker as bw
from app.services.bookkeeper_worker import (
    _evaluate_api_reconciliation_rows,
    _evaluate_live_xero_payment_rows,
    _verify_reconciliation,
    _verify_reconciliation_evidence,
)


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
async def test_evidence_gate_approves_when_inline_reconcile_confirmed():
    task_data = {"extracted_data": {"amount": 90.00}}
    result = {
        "evidence": {
            "final_url": "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc",
            "inline_reconcile_confirmed": True,
            "verified_amount": "90.00",
            "verified_vendor": "Anthropic, PBC",
        }
    }

    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is True
    assert out["reason"] == "inline_reconcile_confirmed"


@pytest.mark.asyncio
async def test_evidence_gate_does_not_approve_from_preclick_inline_match_only():
    task_data = {"extracted_data": {"amount": 90.00}}
    result = {
        "evidence": {
            "final_url": "https://go.xero.com/BankRec/BankRec.aspx?accountID=abc",
            "matched_statement_visible": True,
            "ok_button_visible": True,
            "verified_amount": "90.00",
            "verified_vendor": "Anthropic, PBC",
        }
    }

    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is False
    assert out["reason"] == "not_in_reconciled_list"


@pytest.mark.asyncio
async def test_evidence_gate_does_not_approve_from_history_text_alone():
    task_data = {"extracted_data": {"amount": 18.56, "contact_name": "Supabase"}}
    result = {
        "history": [
            {
                "description": "navigated to reconciled transactions page",
                "url": "https://go.xero.com/app/!abc/bank-rec/reconciled-transactions",
            },
            {
                "description": (
                    "First check if the Supabase transaction is already reconciled. "
                    "If it is, mark success and continue. Amount: 18.56. Verdict: Success."
                ),
                "url": "https://go.xero.com/app/!abc/bank-rec/reconciled-transactions",
            },
        ],
        "evidence": {},
    }
    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is False
    assert out["reason"] == "missing_evidence"


@pytest.mark.asyncio
async def test_evidence_gate_does_not_infer_from_tentative_history_only():
    task_data = {"extracted_data": {"amount": 18.56, "contact_name": "Supabase"}}
    result = {
        "history": [
            {
                "description": "Need to check if transaction is already reconciled",
                "url": "https://go.xero.com/app/!abc/bank-rec/reconciled-transactions",
            }
        ],
        "evidence": {},
    }
    out = await _verify_reconciliation_evidence(task_data, result)
    assert out["verified"] is False
    assert out["reason"] == "missing_evidence"


@pytest.mark.asyncio
async def test_verify_reconciliation_rejects_inferred_method_without_vendor_fields():
    task_data = {"extracted_data": {"amount": 18.56}}
    result = {
        "reconciled": True,
        "amount_reconciled": "18.56",
        "method": "inferred_success_missing_output",
    }
    out = await _verify_reconciliation(task_data, result)
    assert out["verified"] is False
    assert "No vendor or account code" in str(out.get("error"))


def test_api_reconciliation_rows_detect_reconciled_transaction():
    out = _evaluate_api_reconciliation_rows(
        "TX-123",
        [
            {
                "provider_transaction_id": "tx-123",
                "is_reconciled": True,
            }
        ],
    )
    assert out["verified"] is True
    assert out["matched"] is True
    assert out["reason"] == "api_is_reconciled"


def test_api_reconciliation_rows_detect_not_reconciled_transaction():
    out = _evaluate_api_reconciliation_rows(
        "TX-123",
        [
            {
                "id": "TX-123",
                "raw": {"IsReconciled": False},
            }
        ],
    )
    assert out["verified"] is False
    assert out["matched"] is True
    assert out["reconciled"] is False
    assert out["reason"] == "api_not_reconciled"


def test_live_payment_rows_accept_latest_non_deleted_reconciled_payment():
    context = {
        "invoice_id": "8D4C9D54-8B5F-4D23-A9C6-2C0D45737505",
        "invoice_number": "2317-3913-2530",
        "reference": "TEST-REF-2",
        "vendor": "Anthropic, PBC",
        "amount": 90.00,
    }

    out = _evaluate_live_xero_payment_rows(
        context,
        [
            {
                "PaymentID": "29cf9336-3cd9-4fca-993c-22128c042773",
                "Status": "DELETED",
                "IsReconciled": False,
                "Amount": 90.0,
                "Date": "2026-03-16T09:00:00Z",
                "Invoice": {
                    "InvoiceID": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                    "InvoiceNumber": "2317-3913-2530",
                    "Reference": "TEST-REF-2",
                    "Contact": {"Name": "Anthropic, PBC"},
                },
            },
            {
                "PaymentID": "dee08337-7a67-455d-a8d4-0d66f1d4cd71",
                "Status": "AUTHORISED",
                "IsReconciled": True,
                "Amount": 90.0,
                "Date": "2026-03-16T09:05:00Z",
                "Invoice": {
                    "InvoiceID": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                    "InvoiceNumber": "2317-3913-2530",
                    "Reference": "TEST-REF-2",
                    "Contact": {"Name": "Anthropic, PBC"},
                },
            },
        ],
    )
    assert out["verified"] is True
    assert out["reason"] == "live_payment_is_reconciled"
    assert out["matched_payment_id"] == "DEE08337-7A67-455D-A8D4-0D66F1D4CD71"


@pytest.mark.asyncio
async def test_verify_reconciliation_via_api_uses_live_invoice_when_transaction_id_missing(monkeypatch):
    async def _fake_fetch_live_xero_invoice(**kwargs):
        assert kwargs["invoice_id"] == "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505"
        return {
            "available": True,
            "applicable": True,
            "verified": False,
            "reason": "live_invoice_fetched",
            "rows": [
                {
                    "InvoiceID": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                    "InvoiceNumber": "2317-3913-2530",
                    "Reference": "TEST-REF-2",
                    "Contact": {"Name": "Anthropic, PBC"},
                    "Payments": [
                        {
                            "PaymentID": "29cf9336-3cd9-4fca-993c-22128c042773",
                            "Status": "DELETED",
                            "IsReconciled": False,
                            "Amount": 90.0,
                            "Date": "2026-03-16T09:00:00Z",
                            "Invoice": {
                                "InvoiceID": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                                "InvoiceNumber": "2317-3913-2530",
                                "Reference": "TEST-REF-2",
                                "Contact": {"Name": "Anthropic, PBC"},
                            },
                        },
                        {
                            "PaymentID": "dee08337-7a67-455d-a8d4-0d66f1d4cd71",
                            "Status": "AUTHORISED",
                            "IsReconciled": True,
                            "Amount": 90.0,
                            "Date": "2026-03-16T09:05:00Z",
                            "Invoice": {
                                "InvoiceID": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                                "InvoiceNumber": "2317-3913-2530",
                                "Reference": "TEST-REF-2",
                                "Contact": {"Name": "Anthropic, PBC"},
                            },
                        },
                    ],
                }
            ],
        }

    monkeypatch.setattr(bw, "_fetch_live_xero_invoice", _fake_fetch_live_xero_invoice)

    task_data = {
        "provider": "xero",
        "owner_user_id": "ec3dece1-11ad-4690-9a0d-3eb168959ca0",
        "business_profile_id": "24c7a1f8-485e-4053-ad69-5adacc95e6d1",
        "extracted_data": {
            "amount": 90.0,
            "reference": "TEST-REF-2",
            "contact_name": "Anthropic, PBC",
            "invoice_number": "2317-3913-2530",
            "accounting_publish": {
                "provider_record_id": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                "status": "published",
                "payment": {
                    "provider_record_id": "29cf9336-3cd9-4fca-993c-22128c042773",
                    "status": "paid",
                },
            },
        },
    }

    out = await bw._verify_reconciliation_via_api(task_data, {})
    assert out["verified"] is True
    assert out["reason"] == "live_payment_is_reconciled"
    assert out["matched_payment_id"] == "DEE08337-7A67-455D-A8D4-0D66F1D4CD71"
    assert out["target_transaction_id"] is None


def test_extract_task_transaction_id_ignores_synthetic_admin_ids():
    task_data = {
        "extracted_data": {
            "source": "admin_test_injection",
            "is_test_data": True,
            "xero_transaction_id": "TEST-24222884",
            "provider_transaction_id": "",
            "bank_transaction_id": "",
        }
    }
    reconciliation_result = {}

    out = bw._extract_task_transaction_id(task_data, reconciliation_result)
    assert out is None


def test_extract_task_transaction_id_keeps_real_admin_provider_ids():
    task_data = {
        "extracted_data": {
            "source": "admin_test_injection",
            "is_test_data": True,
            "xero_transaction_id": "0fcb0f09-7a70-4e4e-b911-11b8c9c11d30",
        }
    }
    reconciliation_result = {}

    out = bw._extract_task_transaction_id(task_data, reconciliation_result)
    assert out == "0FCB0F09-7A70-4E4E-B911-11B8C9C11D30"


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


@pytest.mark.asyncio
async def test_verification_step_treats_endpoint_mismatch_as_non_fatal(monkeypatch):
    seen: dict = {}

    async def _fake_verify_reconciliation(**kwargs):
        seen["model"] = kwargs.get("model")
        return {
            "verified": False,
            "found_transaction": None,
            "error": 'Browser service returned 400: {"detail":"verify-reconciliation is only available on the bookkeeper-browser-service"}',
        }

    monkeypatch.setattr(
        "app.services.bookkeeper_browser_agent.bookkeeper_browser_agent.verify_reconciliation",
        _fake_verify_reconciliation,
    )

    task_data = {
        "id": "task-1",
        "attempt_count": 1,
        "extracted_data": {"contact_name": "Acme", "amount": "49.99", "currency": "GBP"},
    }
    out = await bw._execute_verification_step(task_data, {"_storage_state": {"cookies": [], "origins": []}})
    assert out["verified"] is False
    assert out["skipped"] is True
    assert out["non_fatal_error"] is True
    assert seen["model"] == "MiniMaxAI/MiniMax-M2.1"


@pytest.mark.asyncio
async def test_verification_step_raises_for_other_verification_errors(monkeypatch):
    async def _fake_verify_reconciliation(**kwargs):
        return {
            "verified": False,
            "found_transaction": None,
            "error": "Browser service returned 500: internal failure",
        }

    monkeypatch.setattr(
        "app.services.bookkeeper_browser_agent.bookkeeper_browser_agent.verify_reconciliation",
        _fake_verify_reconciliation,
    )

    task_data = {
        "id": "task-2",
        "extracted_data": {"contact_name": "Acme", "amount": "49.99", "currency": "GBP"},
    }
    with pytest.raises(RuntimeError):
        await bw._execute_verification_step(task_data, {"_storage_state": {"cookies": [], "origins": []}})


@pytest.mark.asyncio
async def test_verification_step_switches_to_secondary_model_on_tail_retry(monkeypatch):
    seen: dict = {}

    async def _fake_verify_reconciliation(**kwargs):
        seen["model"] = kwargs.get("model")
        return {"verified": False, "found_transaction": None, "skipped": True}

    monkeypatch.setattr(
        "app.services.bookkeeper_browser_agent.bookkeeper_browser_agent.verify_reconciliation",
        _fake_verify_reconciliation,
    )

    task_data = {
        "id": "task-3",
        "attempt_count": 5,
        "extracted_data": {"contact_name": "Acme", "amount": "49.99", "currency": "GBP"},
    }
    out = await bw._execute_verification_step(task_data, {"_storage_state": {"cookies": [], "origins": []}})
    assert out["verified"] is False
    assert seen["model"] == "zai-org/GLM-4.7-FP8"
