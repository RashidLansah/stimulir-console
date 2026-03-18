import pytest

from app.services.bookkeeper_browser_agent import BookkeeperBrowserAgent
from app.services import bookkeeper_worker as bw
from app.services.bookkeeper_worker import (
    _evaluate_api_reconciliation_rows,
    _evaluate_live_xero_payment_rows,
)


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
    """
    get_payment 404s (deleted/voided payment) → get_invoice fallback finds
    the non-deleted reconciled payment and returns verified=True.
    """
    from app.services.tool_runtime.base import ToolRuntimeCapabilityError

    _INVOICE_PAYMENTS = [
        {
            "PaymentID": "29cf9336-3cd9-4fca-993c-22128c042773",
            "Status": "DELETED",
            "IsReconciled": False,
            "Amount": 90.0,
            "Date": "2026-03-16T09:00:00Z",
        },
        {
            "PaymentID": "dee08337-7a67-455d-a8d4-0d66f1d4cd71",
            "Status": "AUTHORISED",
            "IsReconciled": True,
            "Amount": 90.0,
            "Date": "2026-03-16T09:05:00Z",
        },
    ]

    async def _fake_adapter_execute(self, intent, *, actor_user_id):
        if intent.operation == "get_payment":
            # Simulate stored payment being voided/404 in Xero
            raise ToolRuntimeCapabilityError("Accounting API GET /internal/data/payments/29cf9336-... failed (404)")
        if intent.operation == "get_invoice":
            assert intent.args["invoice_id"] == "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505"
            return {
                "operation": "get_invoice",
                "provider": "xero",
                "result": {
                    "invoice_id": "8d4c9d54-8b5f-4d23-a9c6-2c0d45737505",
                    "invoice_number": "2317-3913-2530",
                    "status": "PAID",
                    "payments": _INVOICE_PAYMENTS,
                },
            }
        raise ToolRuntimeCapabilityError(f"unexpected operation: {intent.operation}")

    from app.services.tool_runtime import accounting_adapter as aa
    monkeypatch.setattr(aa.AccountingToolAdapter, "execute", _fake_adapter_execute)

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
