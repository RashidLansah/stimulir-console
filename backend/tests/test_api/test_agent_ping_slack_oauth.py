from __future__ import annotations

import sys
from datetime import datetime
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

if "supabase" not in sys.modules:
    supabase_stub = ModuleType("supabase")
    supabase_stub.create_client = lambda *args, **kwargs: None
    supabase_stub.Client = object
    sys.modules["supabase"] = supabase_stub

if "asyncpg" not in sys.modules:
    asyncpg_stub = ModuleType("asyncpg")
    asyncpg_stub.connect = lambda *args, **kwargs: None
    for name in [
        "Error",
        "Warning",
        "InterfaceError",
        "DatabaseError",
        "InternalServerError",
        "InvalidCachedStatementError",
        "PostgresError",
    ]:
        setattr(asyncpg_stub, name, type(name, (Exception,), {}))
    sys.modules["asyncpg"] = asyncpg_stub

from app.api import deps

TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


class _FakeDb:
    def __init__(self):
        self.added = []
        self.commits = 0

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        self.commits += 1


class _FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=None, response=None)  # type: ignore[arg-type]

    def json(self):
        return self._payload


class _SlackOauthClient:
    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, **kwargs):
        assert url == "https://slack.com/api/oauth.v2.access"
        return _FakeResponse(self.payload)


def _fake_user():
    return {"id": TEST_USER_ID, "email": "owner@example.com", "is_superadmin": False}


def _scope_for_test():
    return SimpleNamespace(business_profile_id=UUID(TEST_BP_ID), profile=None)


def _build_app(agent_ping_module, fake_db: _FakeDb | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(agent_ping_module.router, prefix="/api/v1/agent-ping")
    app.dependency_overrides[deps.get_current_user] = _fake_user
    if fake_db is not None:
        app.dependency_overrides[agent_ping_module.get_db] = lambda: fake_db
    return app


def test_start_slack_install_returns_oauth_url_and_persists_state(monkeypatch):
    from app.api.v1 import agent_ping

    fake_db = _FakeDb()
    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_ID", "12345.67890")
    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_SECRET", "super-secret")
    monkeypatch.setattr(agent_ping.settings, "BACKEND_PUBLIC_ORIGIN", "https://api.stimulir.com")
    monkeypatch.setattr(agent_ping, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(agent_ping, "check_business_owner_access", AsyncMock(return_value=None))

    app = _build_app(agent_ping, fake_db)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/agent-ping/channels/slack/install/start",
            headers={"Authorization": "Bearer test", "X-Business-Profile-Id": TEST_BP_ID},
            json={"return_to": "/business-profiles"},
        )

    assert response.status_code == 200
    payload = response.json()
    auth_url = payload["auth_url"]
    assert payload["state"]
    parsed = urlparse(auth_url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "slack.com"
    assert parsed.path == "/oauth/v2/authorize"
    assert query["client_id"] == ["12345.67890"]
    assert query["redirect_uri"] == ["https://api.stimulir.com/api/v1/agent-ping/channels/slack/oauth/callback"]
    assert query["state"] == [payload["state"]]
    assert fake_db.commits == 1
    assert len(fake_db.added) == 1
    state_row = fake_db.added[0]
    assert state_row.provider == "slack"
    assert str(state_row.business_profile_id) == TEST_BP_ID
    assert state_row.return_to == "/business-profiles"


def test_list_slack_installations_returns_business_scoped_rows(monkeypatch):
    from app.api.v1 import agent_ping

    linked_at = datetime(2026, 3, 22, 12, 30, 0)
    monkeypatch.setattr(agent_ping, "resolve_authorized_business_scope", AsyncMock(return_value=_scope_for_test()))
    monkeypatch.setattr(
        agent_ping,
        "list_business_workspace_installations",
        AsyncMock(
            return_value=[
                SimpleNamespace(
                    provider="slack",
                    account_id="T12345",
                    team_name="Acme Workspace",
                    status="connected",
                    connected_identity="U12345",
                    linked_at=linked_at,
                    metadata={"team_id": "T12345"},
                )
            ]
        ),
    )

    app = _build_app(agent_ping, _FakeDb())
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/agent-ping/channels/slack/installations",
            headers={"Authorization": "Bearer test", "X-Business-Profile-Id": TEST_BP_ID},
        )

    assert response.status_code == 200
    body = response.json()
    assert body == [
        {
            "provider": "slack",
            "team_id": "T12345",
            "team_name": "Acme Workspace",
            "status": "connected",
            "connected_identity": "U12345",
            "linked_at": linked_at.isoformat(),
            "metadata": {"team_id": "T12345"},
            "ownership_scope": "workspace",
            "user_id": None,
            "connected_by_email": None,
        }
    ]


def test_slack_oauth_callback_persists_installation_and_route(monkeypatch):
    from app.api.v1 import agent_ping

    fake_db = _FakeDb()
    state_row = SimpleNamespace(
        business_profile_id=UUID(TEST_BP_ID),
        return_to="/business-profiles",
        created_by=UUID(TEST_USER_ID),
    )
    upsert_state = AsyncMock()
    upsert_route = AsyncMock()

    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_ID", "12345.67890")
    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_SECRET", "super-secret")
    monkeypatch.setattr(agent_ping.settings, "BACKEND_PUBLIC_ORIGIN", "https://api.stimulir.com")
    monkeypatch.setattr(agent_ping.settings, "CONSOLE_PUBLIC_ORIGIN", "https://console.stimulir.com")
    monkeypatch.setattr(agent_ping, "_consume_communication_oauth_state", AsyncMock(return_value=state_row))
    monkeypatch.setattr(agent_ping, "find_conflicting_workspace_route", AsyncMock(return_value=None))
    monkeypatch.setattr(agent_ping, "upsert_channel_state_payload", upsert_state)
    monkeypatch.setattr(agent_ping, "upsert_communication_route_link", upsert_route)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: _SlackOauthClient(
            {
                "ok": True,
                "access_token": "xoxb-123",
                "bot_user_id": "U999",
                "team": {"id": "T999", "name": "Customer Workspace"},
                "scope": "chat:write,channels:history",
            }
        ),
    )

    app = _build_app(agent_ping, fake_db)
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/agent-ping/channels/slack/oauth/callback",
            params={"code": "oauth-code", "state": "state-token"},
            follow_redirects=False,
        )

    assert response.status_code in {302, 307}
    location = response.headers["location"]
    assert location.startswith("https://console.stimulir.com/integrations/callback?")
    assert "provider=slack" in location
    assert "status=success" in location
    assert TEST_BP_ID in location
    assert fake_db.commits == 1
    assert upsert_state.await_count == 1
    assert upsert_route.await_count == 1
    assert upsert_state.await_args.kwargs["provider"] == "slack"
    assert upsert_state.await_args.kwargs["account_key"] == "T999"
    assert upsert_state.await_args.kwargs["state"]["botToken"] == "xoxb-123"
    assert upsert_route.await_args.kwargs["provider"] == "slack"
    assert upsert_route.await_args.kwargs["account_id"] == "T999"
    assert str(upsert_route.await_args.kwargs["business_profile_id"]) == TEST_BP_ID


def test_slack_oauth_callback_rejects_workspace_conflict(monkeypatch):
    from app.api.v1 import agent_ping

    fake_db = _FakeDb()
    state_row = SimpleNamespace(business_profile_id=UUID(TEST_BP_ID), return_to=None)
    upsert_state = AsyncMock()
    upsert_route = AsyncMock()

    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_ID", "12345.67890")
    monkeypatch.setattr(agent_ping.settings, "SLACK_CLIENT_SECRET", "super-secret")
    monkeypatch.setattr(agent_ping.settings, "BACKEND_PUBLIC_ORIGIN", "https://api.stimulir.com")
    monkeypatch.setattr(agent_ping.settings, "CONSOLE_PUBLIC_ORIGIN", "https://console.stimulir.com")
    monkeypatch.setattr(agent_ping, "_consume_communication_oauth_state", AsyncMock(return_value=state_row))
    monkeypatch.setattr(agent_ping, "find_conflicting_workspace_route", AsyncMock(return_value=SimpleNamespace(id="other")))
    monkeypatch.setattr(agent_ping, "upsert_channel_state_payload", upsert_state)
    monkeypatch.setattr(agent_ping, "upsert_communication_route_link", upsert_route)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *args, **kwargs: _SlackOauthClient(
            {
                "ok": True,
                "access_token": "xoxb-123",
                "bot_user_id": "U999",
                "team": {"id": "T999", "name": "Customer Workspace"},
                "scope": "chat:write,channels:history",
            }
        ),
    )

    app = _build_app(agent_ping, fake_db)
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/agent-ping/channels/slack/oauth/callback",
            params={"code": "oauth-code", "state": "state-token"},
            follow_redirects=False,
        )

    assert response.status_code in {302, 307}
    location = response.headers["location"]
    assert "provider=slack" in location
    assert "status=error" in location
    assert "workspace_already_linked_to_another_business" in location
    assert upsert_state.await_count == 1
    assert upsert_route.await_count == 0
