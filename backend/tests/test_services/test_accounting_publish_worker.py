from app.services.accounting_publish_worker import (
    _is_publish_auth_error,
    _is_publish_upstream_error,
    _normalize_publish_payload_for_provider,
)


def test_publish_upstream_error_detects_internal_publish_http_failure() -> None:
    error = "Accounting API POST /internal/publish/xero failed (502): upstream unavailable"
    assert _is_publish_upstream_error(error) is True


def test_publish_upstream_error_detects_wrapped_xero_token_refresh_failure() -> None:
    error = (
        "accounting-publish failed: Tool accounting failed (502): "
        "Failed to refresh xero token: 400 Bad Request POST https://identity.xero.com/connect/token"
    )
    assert _is_publish_upstream_error(error) is True


def test_publish_auth_error_detects_wrapped_xero_token_refresh_failure() -> None:
    error = (
        "accounting-publish failed: Tool accounting failed (502): "
        "Failed to refresh xero token: 400 Bad Request POST https://identity.xero.com/connect/token"
    )
    assert _is_publish_auth_error(error) is True


def test_publish_upstream_error_does_not_match_validation_errors() -> None:
    error = "Missing connection owner user_id for publish"
    assert _is_publish_upstream_error(error) is False


def test_normalize_publish_payload_for_xero_omits_explicit_tax_code_and_maps_admin_test_bank_account() -> None:
    extracted = {
        "source": "admin_test_injection",
        "is_test_data": True,
    }
    payload = {
        "account_code": "463",
        "tax_code": "OUTPUT",
        "line_items": [
            {
                "description": "Claude.ai Max plan subscription",
                "amount": 90.0,
                "account_code": "463",
                "tax_code": "OUTPUT",
                "tax_type": "OUTPUT",
            }
        ],
        "payment": {
            "mark_paid": True,
            "amount": 90.0,
            "bank_account": "Test Bank Account",
        },
    }

    normalized = _normalize_publish_payload_for_provider(
        provider="xero",
        extracted=extracted,
        payload=payload,
    )

    assert "tax_code" not in normalized
    assert normalized["payment"]["bank_account"] == "Mettle"
    assert "tax_code" not in normalized["line_items"][0]
    assert "tax_type" not in normalized["line_items"][0]
