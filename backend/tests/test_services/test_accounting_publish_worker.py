from app.services.accounting_publish_worker import _is_publish_upstream_error


def test_publish_upstream_error_detects_internal_publish_http_failure() -> None:
    error = "Accounting API POST /internal/publish/xero failed (502): upstream unavailable"
    assert _is_publish_upstream_error(error) is True


def test_publish_upstream_error_detects_wrapped_xero_token_refresh_failure() -> None:
    error = (
        "accounting-publish failed: Tool accounting failed (502): "
        "Failed to refresh xero token: 400 Bad Request POST https://identity.xero.com/connect/token"
    )
    assert _is_publish_upstream_error(error) is True


def test_publish_upstream_error_does_not_match_validation_errors() -> None:
    error = "Missing connection owner user_id for publish"
    assert _is_publish_upstream_error(error) is False
