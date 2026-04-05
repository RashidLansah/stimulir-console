from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


class _FakeDb:
    def __init__(self):
        self.commits = 0

    async def commit(self):
        self.commits += 1


class _FakeAgentPingClient:
    def __init__(self):
        self.sent: list[dict[str, object]] = []

    async def get_messages(self, _session_key: str):
        return []

    async def send_message(
        self,
        *,
        session_key: str,
        text: str,
        attachments: list[dict],
        channel=None,
        account_id=None,
        peer_id=None,
        thread_id=None,
        reply_to=None,
        blocks=None,
    ):
        self.sent.append(
            {
                "session_key": session_key,
                "text": text,
                "attachments": attachments,
                "channel": channel,
                "account_id": account_id,
                "peer_id": peer_id,
                "thread_id": thread_id,
                "reply_to": reply_to,
                "blocks": blocks,
            }
        )


class _FakeTraceLogger:
    instances: list["_FakeTraceLogger"] = []

    def __init__(self, *_args, **kwargs):
        self.kwargs = kwargs
        _FakeTraceLogger.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def log_user_message(self, _text: str):
        return None

    async def log_assistant_message(self, _text: str):
        return None


@pytest.mark.asyncio
async def test_handle_inbound_derives_slack_dm_session_key_and_replies(monkeypatch):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(
        agent_ping_bridge,
        "GrowthLLMClient",
        lambda: SimpleNamespace(generate=AsyncMock(return_value={"success": True, "content": "Hello back"})),
    )
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(
        agent_ping_bridge,
        "_resolve_inbound_route_context",
        AsyncMock(
            return_value=(
                SimpleNamespace(
                    business_profile_id=TEST_BP_ID,
                    user_id=TEST_USER_ID,
                    agent_id="main",
                    route_link_id=None,
                ),
                SimpleNamespace(
                    ops_domain="engineering_ops",
                    metadata_json={},
                    user_id=UUID(TEST_USER_ID),
                    agent_id="main",
                    priority=10,
                ),
                UUID(TEST_BP_ID),
            )
        ),
    )

    db = _FakeDb()
    await agent_ping_bridge.handle_inbound(
        db,
        {
            "provider": "slack",
            "account_id": "T999",
            "peer_id": "D123",
            "peer_kind": "dm",
            "text": "Hey there",
        },
    )

    assert fake_client.sent == [
        {
            "session_key": "agent:main:slack:dm:D123",
            "text": "Hello back",
            "attachments": [],
            "channel": "slack",
            "account_id": "T999",
            "peer_id": "D123",
            "thread_id": None,
            "reply_to": None,
            "blocks": None,
        }
    ]
    assert _FakeTraceLogger.instances
    assert _FakeTraceLogger.instances[0].kwargs["existing_chat"] is existing_chat
    assert _FakeTraceLogger.instances[0].kwargs["close_chat_on_complete"] is False


@pytest.mark.asyncio
async def test_handle_inbound_sanitizes_html_for_slack(monkeypatch):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(
        agent_ping_bridge,
        "GrowthLLMClient",
        lambda: SimpleNamespace(
            generate=AsyncMock(
                return_value={
                    "success": True,
                    "content": (
                        "Your month close is on track.\n\n"
                        '<div style="font-family:system-ui"><h2>Month Close</h2><ul><li>2 approved</li><li>5 pending</li></ul></div>'
                    ),
                }
            )
        ),
    )
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(
        agent_ping_bridge,
        "_resolve_inbound_route_context",
        AsyncMock(
            return_value=(
                SimpleNamespace(
                    business_profile_id=TEST_BP_ID,
                    user_id=TEST_USER_ID,
                    agent_id="main",
                    route_link_id=None,
                ),
                SimpleNamespace(
                    ops_domain="finance_ops",
                    metadata_json={},
                    user_id=UUID(TEST_USER_ID),
                    agent_id="main",
                    priority=25,
                ),
                UUID(TEST_BP_ID),
            )
        ),
    )

    db = _FakeDb()
    await agent_ping_bridge.handle_inbound(
        db,
        {
            "provider": "slack",
            "account_id": "T999",
            "peer_id": "D123",
            "peer_kind": "dm",
            "text": "What pending task do we have this month",
        },
    )

    assert len(fake_client.sent) == 1
    sent_text = str(fake_client.sent[0]["text"])
    assert "Month Close" in sent_text
    assert "- 2 approved" in sent_text
    assert "<div" not in sent_text
    assert "sendPrompt(" not in sent_text


@pytest.mark.asyncio
async def test_handle_inbound_derives_slack_dm_thread_session_key_and_replies(monkeypatch):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(
        agent_ping_bridge,
        "GrowthLLMClient",
        lambda: SimpleNamespace(generate=AsyncMock(return_value={"success": True, "content": "Hello back"})),
    )
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(
        agent_ping_bridge,
        "_resolve_inbound_route_context",
        AsyncMock(
            return_value=(
                SimpleNamespace(
                    business_profile_id=TEST_BP_ID,
                    user_id=TEST_USER_ID,
                    agent_id="main",
                    route_link_id=None,
                ),
                SimpleNamespace(
                    ops_domain="finance_ops",
                    metadata_json={},
                    user_id=UUID(TEST_USER_ID),
                    agent_id="main",
                    priority=25,
                ),
                UUID(TEST_BP_ID),
            )
        ),
    )

    db = _FakeDb()
    await agent_ping_bridge.handle_inbound(
        db,
        {
            "provider": "slack",
            "account_id": "T999",
            "peer_id": "D123",
            "peer_kind": "dm",
            "thread_id": "1775367569.727479",
            "text": "Hey there",
        },
    )

    assert fake_client.sent == [
        {
            "session_key": "agent:main:slack:dm:D123:thread:1775367569.727479",
            "text": "Hello back",
            "attachments": [],
            "channel": "slack",
            "account_id": "T999",
            "peer_id": "D123",
            "thread_id": "1775367569.727479",
            "reply_to": None,
            "blocks": None,
        }
    ]
    assert _FakeTraceLogger.instances
    assert _FakeTraceLogger.instances[0].kwargs["existing_chat"] is existing_chat
    assert _FakeTraceLogger.instances[0].kwargs["close_chat_on_complete"] is False


@pytest.mark.asyncio
async def test_handle_inbound_domain_command_creates_scoped_route_and_replies(monkeypatch):
    from app.services import agent_ping_bridge

    fake_client = _FakeAgentPingClient()
    ensure_route = AsyncMock(
        return_value=SimpleNamespace(
            ops_domain="engineering_ops",
            metadata_json={"ops_domain": "engineering_ops"},
            user_id=UUID(TEST_USER_ID),
            agent_id="main",
            priority=25,
        )
    )
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "_ensure_scoped_route_link", ensure_route)
    monkeypatch.setattr(
        agent_ping_bridge,
        "_resolve_inbound_route_context",
        AsyncMock(
            return_value=(
                SimpleNamespace(
                    business_profile_id=TEST_BP_ID,
                    user_id=TEST_USER_ID,
                    agent_id="main",
                    route_link_id=None,
                ),
                None,
                UUID(TEST_BP_ID),
            )
        ),
    )

    db = _FakeDb()
    await agent_ping_bridge.handle_inbound(
        db,
        {
            "provider": "slack",
            "account_id": "T999",
            "peer_id": "C123",
            "thread_id": "171111.222",
            "text": "!domain engineering",
        },
    )

    assert ensure_route.await_count == 1
    kwargs = ensure_route.await_args.kwargs
    assert str(kwargs["business_profile_id"]) == TEST_BP_ID
    assert kwargs["account_id"] == "T999"
    assert kwargs["peer_id"] == "C123"
    assert kwargs["thread_id"] == "171111.222"
    assert kwargs["ops_domain"] == "engineering_ops"
    assert db.commits == 1
    assert fake_client.sent == [
        {
            "session_key": "agent:main:slack:channel:C123:thread:171111.222",
            "text": "Switched to Engineering workspace. I'll now focus on engineering tasks and operations.",
            "attachments": [],
            "channel": "slack",
            "account_id": "T999",
            "peer_id": "C123",
            "thread_id": "171111.222",
            "reply_to": None,
            "blocks": None,
        }
    ]
