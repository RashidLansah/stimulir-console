from app.api.v1 import integrations


def test_truelayer_provider_available_is_independent_of_encryption_key(monkeypatch):
    monkeypatch.setattr(integrations.truelayer_service, "available", lambda: True)
    monkeypatch.setattr(integrations, "has_configured_key", lambda: False)

    assert integrations._truelayer_provider_available() is True
    assert integrations._truelayer_runtime_ready() is False


def test_truelayer_runtime_unavailable_detail_for_missing_credentials(monkeypatch):
    monkeypatch.setattr(integrations.truelayer_service, "available", lambda: False)
    monkeypatch.setattr(integrations, "has_configured_key", lambda: True)

    detail = integrations._truelayer_runtime_unavailable_detail()
    assert "TRUELAYER_CLIENT_ID" in detail
    assert "TRUELAYER_CLIENT_SECRET" in detail


def test_truelayer_runtime_unavailable_detail_for_missing_encryption_key(monkeypatch):
    monkeypatch.setattr(integrations.truelayer_service, "available", lambda: True)
    monkeypatch.setattr(integrations, "has_configured_key", lambda: False)

    detail = integrations._truelayer_runtime_unavailable_detail()
    assert "INTEGRATION_ENCRYPTION_KEY" in detail
