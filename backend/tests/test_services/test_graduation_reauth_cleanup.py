from app.models.task import Task
from app.services.graduation import (
    _clear_stale_reauth_state,
    _normalize_sync_fields_from_invoice_evidence,
)


def test_clear_stale_reauth_state_removes_reauth_tag_and_auth_markers():
    task = Task(
        task_type="bank_transaction",
        status="completed",
        tags=["needs_reauth", "auto_matched"],
        extracted_data={
            "auth_blocked": True,
            "reauth_required": True,
            "blocked_reason": "login_wall",
            "needs_context_reason": "Session refresh required",
            "managed_auth_provider": "google",
            "some_other_field": "keep-me",
        },
    )

    _clear_stale_reauth_state(task)

    assert task.tags == ["auto_matched"]
    assert task.extracted_data.get("some_other_field") == "keep-me"
    assert "auth_blocked" not in task.extracted_data
    assert "reauth_required" not in task.extracted_data
    assert "blocked_reason" not in task.extracted_data
    assert "needs_context_reason" not in task.extracted_data
    assert "managed_auth_provider" not in task.extracted_data
    assert task.extracted_data.get("auth_state") == "authenticated"
    assert task.extracted_data.get("auth_profile_state") == "healthy"
    assert task.extracted_data.get("reauth_handoff_required") is False


def test_clear_stale_reauth_state_is_safe_with_empty_values():
    task = Task(
        task_type="bank_transaction",
        status="completed",
        tags=None,
        extracted_data=None,
    )

    _clear_stale_reauth_state(task)

    assert task.tags in (None, [])
    assert task.extracted_data.get("auth_state") == "authenticated"
    assert task.extracted_data.get("auth_profile_state") == "healthy"
    assert task.extracted_data.get("reauth_handoff_required") is False


def test_normalize_sync_fields_from_invoice_evidence_projects_codes_from_root_line_items():
    source = {
        "category": "Software",
        "invoice_details": {
            "invoice_number": "2317-3913-2530",
            "vendor_name": "Anthropic, PBC",
        },
        "line_items": [
            {
                "description": "Claude.ai Max plan subscription",
                "amount": 90.0,
                "account_code": "463",
                "tax_type": "OUTPUT",
            }
        ],
        "ingestion_result_meta": {
            "accounting": {
                "account_code_catalog": [
                    {"code": "463", "name": "IT Software and Consumables"}
                ],
                "tax_code_catalog": [
                    {"code": "OUTPUT", "name": "Output VAT"}
                ],
            }
        },
    }

    normalized = _normalize_sync_fields_from_invoice_evidence(source)

    assert normalized["account_code"] == "463"
    assert normalized["tax_code"] == "OUTPUT"
    assert normalized["category"] == "IT Software and Consumables"
    assert normalized["account_name"] == "IT Software and Consumables"
    assert normalized["vendor"] == "Anthropic, PBC"
