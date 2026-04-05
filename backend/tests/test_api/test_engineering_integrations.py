from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.api.v1 import engineering_integrations


@pytest.mark.asyncio
async def test_revoke_linear_oauth_token_uses_configured_client(monkeypatch):
    calls: list[dict[str, object]] = []

    class FakeResponse:
        status_code = 200
        text = "ok"

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, data=None, headers=None):
            calls.append({"url": url, "data": data, "headers": headers})
            return FakeResponse()

    monkeypatch.setattr(engineering_integrations.settings, "LINEAR_OAUTH_CLIENT_ID", "linear-client", raising=False)
    monkeypatch.setattr(engineering_integrations.settings, "LINEAR_OAUTH_CLIENT_SECRET", "linear-secret", raising=False)
    monkeypatch.setattr(engineering_integrations.httpx, "AsyncClient", lambda timeout=20.0: FakeClient())

    await engineering_integrations._revoke_linear_oauth_token("token-123")

    assert calls == [
        {
            "url": "https://api.linear.app/oauth/revoke",
            "data": {
                "token": "token-123",
                "token_type_hint": "access_token",
                "client_id": "linear-client",
                "client_secret": "linear-secret",
            },
            "headers": {"Accept": "application/json"},
        }
    ]


@pytest.mark.asyncio
async def test_disconnect_engineering_integration_revokes_and_clears_state(monkeypatch):
    business_profile_id = uuid4()
    owner_user_id = uuid4()
    row = SimpleNamespace(
        provider="linear_mcp",
        enabled=True,
        auth_type="oauth",
        token_encrypted="encrypted-token",
        config={"oauth": {"raw": {"scope": "read,write"}}},
        last_error="boom",
        last_validated_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    result = SimpleNamespace(scalar_one_or_none=lambda: row)
    db = AsyncMock()
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    revoke_mock = AsyncMock()
    cleanup_mock = AsyncMock()
    monkeypatch.setattr(
        engineering_integrations,
        "_resolve_required_business_profile_id",
        AsyncMock(return_value=business_profile_id),
    )
    monkeypatch.setattr(engineering_integrations, "_current_user_uuid", lambda current_user: owner_user_id)
    monkeypatch.setattr(engineering_integrations, "decrypt_secret", lambda value: "plain-token")
    monkeypatch.setattr(engineering_integrations, "_revoke_provider_token", revoke_mock)
    monkeypatch.setattr(engineering_integrations, "_cleanup_provider_state", cleanup_mock)

    response = await engineering_integrations.disconnect_engineering_integration(
        business_profile_id=business_profile_id,
        provider="linear_mcp",
        request=SimpleNamespace(),
        x_business_profile_id=str(business_profile_id),
        db=db,
        current_user={"id": str(owner_user_id)},
    )

    revoke_mock.assert_awaited_once_with("linear_mcp", "plain-token")
    cleanup_mock.assert_awaited_once_with(
        db,
        business_profile_id=business_profile_id,
        provider="linear_mcp",
    )
    assert row.enabled is False
    assert row.token_encrypted is None
    assert row.last_error is None
    assert row.last_validated_at is None
    assert "disconnected_at" in row.config["oauth"]
    assert "raw" not in row.config["oauth"]
    assert response.has_token is False
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(row)
