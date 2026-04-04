from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest

from app.api.v1 import engineering_oauth


def test_provider_redirect_uri_uses_explicit_provider_setting(monkeypatch):
    monkeypatch.setattr(
        engineering_oauth.settings,
        "GITHUB_OAUTH_REDIRECT_URI",
        "https://api.dev.stimulir.com/api/v1/engineering-oauth/callback/github_mcp",
        raising=False,
    )
    monkeypatch.setattr(
        engineering_oauth.settings,
        "BACKEND_PUBLIC_ORIGIN",
        "https://example.ngrok-free.app",
        raising=False,
    )

    redirect_uri = engineering_oauth._provider_redirect_uri("github_mcp")

    assert redirect_uri == "https://api.dev.stimulir.com/api/v1/engineering-oauth/callback/github_mcp"


def test_provider_redirect_uri_falls_back_to_backend_public_origin(monkeypatch):
    monkeypatch.setattr(engineering_oauth.settings, "LINEAR_OAUTH_REDIRECT_URI", "", raising=False)
    monkeypatch.setattr(
        engineering_oauth.settings,
        "BACKEND_PUBLIC_ORIGIN",
        "https://example.ngrok-free.app",
        raising=False,
    )

    redirect_uri = engineering_oauth._provider_redirect_uri("linear_mcp")

    assert redirect_uri == "https://example.ngrok-free.app/api/v1/engineering-oauth/callback/linear_mcp"


@pytest.mark.asyncio
async def test_finalize_invocation_from_oauth_callback_marks_card_complete():
    invocation = SimpleNamespace(
        id=uuid4(),
        scope={"businessProfileId": str(uuid4())},
        args={},
        status="running",
        completed_at=None,
        error=None,
        result={
            "success": True,
            "cards": [
                {
                    "cardId": "integration:linear_mcp:test",
                    "type": "integration_connect",
                    "status": "awaiting_external",
                    "title": "Connect Linear",
                    "payload": {
                        "provider": "linear_mcp",
                        "authUrl": "https://linear.test/oauth",
                    },
                }
            ],
        },
    )
    db = AsyncMock()

    await engineering_oauth._finalize_invocation_from_oauth_callback(
        db,
        invocation=invocation,
        provider="linear_mcp",
        success=True,
        source="engineering_oauth",
        business_profile_id=str(invocation.scope["businessProfileId"]),
        connection_id="cfg-123",
    )

    card = invocation.result["cards"][0]
    assert invocation.status == "completed"
    assert card["status"] == "complete"
    assert card["payload"]["connectionId"] == "cfg-123"
    assert invocation.result["data"]["oauth"]["provider"] == "linear_mcp"
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_start_oauth_linear_forces_provider_consent(monkeypatch):
    business_profile_id = uuid4()
    user_id = uuid4()
    db = AsyncMock()
    db.add = Mock()

    monkeypatch.setattr(engineering_oauth, "has_configured_key", lambda: True)
    monkeypatch.setattr(
        engineering_oauth,
        "_resolve_required_business_profile_id",
        AsyncMock(return_value=business_profile_id),
    )
    monkeypatch.setattr(engineering_oauth, "_get_or_create_config", AsyncMock())
    monkeypatch.setattr(engineering_oauth.secrets, "token_urlsafe", lambda _n: "state-token")
    monkeypatch.setattr(engineering_oauth.settings, "LINEAR_OAUTH_CLIENT_ID", "linear-client", raising=False)
    monkeypatch.setattr(engineering_oauth.settings, "LINEAR_OAUTH_CLIENT_SECRET", "linear-secret", raising=False)
    monkeypatch.setattr(engineering_oauth.settings, "LINEAR_OAUTH_SCOPES", "read,write", raising=False)
    monkeypatch.setattr(
        engineering_oauth.settings,
        "LINEAR_OAUTH_REDIRECT_URI",
        "https://api.dev.stimulir.com/api/v1/engineering-oauth/callback/linear_mcp",
        raising=False,
    )

    response = await engineering_oauth.start_oauth(
        business_profile_id=business_profile_id,
        provider="linear_mcp",
        request=SimpleNamespace(),
        x_business_profile_id=str(business_profile_id),
        db=db,
        current_user={"id": str(user_id)},
    )

    parsed = urlparse(response.auth_url)
    query = parse_qs(parsed.query)
    assert parsed.netloc == "linear.app"
    assert parsed.path == "/oauth/authorize"
    assert query["prompt"] == ["consent"]
