from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.services import internal_slack_notify


@pytest.mark.asyncio
async def test_get_bot_token_reads_stimulir_workspace_state(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _SessionContext:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            return None

    async def fake_read_channel_state_payload(db, *, provider: str, account_key: str):
        captured["provider"] = provider
        captured["account_key"] = account_key
        return {"state": {"botToken": "xoxb-stimulir-test"}}

    monkeypatch.setattr("app.core.database.get_async_session", lambda: _SessionContext())
    monkeypatch.setattr(
        "app.services.communication_channels.read_channel_state_payload",
        fake_read_channel_state_payload,
    )

    token = await internal_slack_notify._get_bot_token()

    assert token == "xoxb-stimulir-test"
    assert captured == {
        "provider": "slack",
        "account_key": internal_slack_notify.STIMULIR_SLACK_TEAM_ID.lower(),
    }


@pytest.mark.asyncio
async def test_post_to_customer_success_skips_outside_production(monkeypatch) -> None:
    token_mock = AsyncMock(return_value="xoxb-should-not-send")

    monkeypatch.setattr(internal_slack_notify.settings, "ENVIRONMENT", "development", raising=False)
    monkeypatch.setattr(internal_slack_notify, "_get_bot_token", token_mock)

    sent = await internal_slack_notify.post_to_customer_success(text="hello")

    assert sent is False
    token_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_post_to_customer_success_posts_to_customer_success_channel_in_production(monkeypatch) -> None:
    token_mock = AsyncMock(return_value="xoxb-prod-token")
    captured: dict[str, object] = {}

    class _Response:
        def json(self) -> dict[str, object]:
            return {"ok": True}

    class _AsyncClient:
        def __init__(self, *, timeout: float):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, url: str, *, json: dict[str, object], headers: dict[str, str]):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return _Response()

    monkeypatch.setattr(internal_slack_notify.settings, "ENVIRONMENT", "production", raising=False)
    monkeypatch.setattr(internal_slack_notify, "_get_bot_token", token_mock)
    monkeypatch.setattr(internal_slack_notify.httpx, "AsyncClient", _AsyncClient)

    sent = await internal_slack_notify.post_to_customer_success(text="hello")

    assert sent is True
    token_mock.assert_awaited_once()
    assert captured["url"] == "https://slack.com/api/chat.postMessage"
    assert captured["headers"] == {"Authorization": "Bearer xoxb-prod-token"}
    assert captured["json"] == {
        "channel": internal_slack_notify.CUSTOMER_SUCCESS_CHANNEL,
        "text": "hello",
    }
