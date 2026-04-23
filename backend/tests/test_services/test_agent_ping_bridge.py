from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest


TEST_USER_ID = "11111111-1111-1111-1111-111111111111"
TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


class _FakeDb:
    def __init__(self):
        self.commits = 0
        self.flushes = 0

    async def commit(self):
        self.commits += 1

    async def flush(self):
        self.flushes += 1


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
        return SimpleNamespace(json_response=None)

    async def log_assistant_message(self, _text: str):
        return SimpleNamespace(json_response=None)


@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        ("<@U999> <!channel> fix the failing build", "fix the failing build"),
        ("<@U999|stimulir> <!here> finance review invoice", "finance review invoice"),
        (" <!everyone> growth pipeline update ", "growth pipeline update"),
    ],
)
def test_strip_slack_user_mentions_removes_special_broadcast_mentions(raw_text, expected):
    from app.services import agent_ping_bridge

    assert agent_ping_bridge._strip_slack_user_mentions(raw_text) == expected


@pytest.mark.parametrize(
    ("raw_text", "expected_domain"),
    [
        (None, None),
        ("", None),
        ("pick up this task in the repo", None),
        ("finance fix the invoice task", "finance_ops"),
        ("growth check the current pipeline", "growth_ops"),
        ("engineering review the PR", "engineering_ops"),
        ("finance then engineering task", "finance_ops"),
    ],
)
def test_domain_from_message_text_handles_empty_and_explicit_domains(raw_text, expected_domain):
    from app.services import agent_ping_bridge

    assert agent_ping_bridge._domain_from_message_text(raw_text) == expected_domain


@pytest.mark.parametrize(
    ("ops_domain", "route_has_domain", "mentioned_domain", "text", "expected"),
    [
        ("engineering_ops", True, None, "<@U999> status update", True),
        ("finance_ops", True, None, "<@U999> fix the repo tests", False),
        ("finance_ops", True, "finance_ops", "<@U999> engineering fix the repo tests", False),
        ("finance_ops", False, None, "<@U999> fix the repo tests", True),
        ("finance_ops", False, "engineering_ops", "<@U999> review the PR", True),
        ("finance_ops", False, None, "<@U999> review the invoice", False),
    ],
)
def test_engineering_slack_channel_mention_precedence(
    ops_domain,
    route_has_domain,
    mentioned_domain,
    text,
    expected,
):
    from app.services import agent_ping_bridge

    assert (
        agent_ping_bridge._is_engineering_slack_channel_mention(
            provider="slack",
            peer_id="C123",
            peer_kind="channel",
            ops_domain=ops_domain,
            text=text,
            payload={"event_type": "app_mention"},
            route_has_domain=route_has_domain,
            mentioned_domain=mentioned_domain,
        )
        is expected
    )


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


@pytest.mark.asyncio
async def test_handle_inbound_routes_engineering_slack_channel_mentions_to_runtime(monkeypatch):
    from app.services import agent_ping_bridge

    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))
    runtime_handler = AsyncMock()
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(agent_ping_bridge, "_handle_engineering_slack_mention", runtime_handler)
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
            "peer_id": "C123",
            "peer_kind": "channel",
            "thread_id": "171111.222",
            "event_type": "app_mention",
            "text": "<@U999> in site repo implement quick actions",
        },
    )

    assert runtime_handler.await_count == 1
    kwargs = runtime_handler.await_args.kwargs
    assert kwargs["session_key"] == "agent:main:slack:channel:C123:thread:171111.222"
    assert kwargs["provider"] == "slack"
    assert kwargs["peer_id"] == "C123"
    assert kwargs["business_profile_id"] == UUID(TEST_BP_ID)
    assert fake_client.sent == []


@pytest.mark.asyncio
async def test_handle_inbound_unscoped_slack_route_uses_engineering_hint(monkeypatch):
    from app.services import agent_ping_bridge

    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333"))
    runtime_handler = AsyncMock()
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(agent_ping_bridge, "_handle_engineering_slack_mention", runtime_handler)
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
                    ops_domain=None,
                    metadata_json={},
                    user_id=UUID(TEST_USER_ID),
                    agent_id="main",
                    priority=25,
                ),
                UUID(TEST_BP_ID),
            )
        ),
    )

    await agent_ping_bridge.handle_inbound(
        _FakeDb(),
        {
            "provider": "slack",
            "account_id": "T999",
            "peer_id": "C123",
            "peer_kind": "channel",
            "thread_id": "171111.222",
            "event_type": "app_mention",
            "text": "<@U999> fix the repository tests",
        },
    )

    assert runtime_handler.await_count == 1
    assert runtime_handler.await_args.kwargs["business_profile_id"] == UUID(TEST_BP_ID)
    assert fake_client.sent == []


@pytest.mark.asyncio
async def test_handle_inbound_engineering_slack_requires_linked_sender(monkeypatch):
    from app.services import agent_ping_bridge

    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(
        id=UUID("33333333-3333-3333-3333-333333333333"),
        title=None,
        context_type="agent_ping",
    )
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "_find_or_create_comm_session", AsyncMock(return_value=existing_chat))
    monkeypatch.setattr(agent_ping_bridge, "_slack_sender_profile_member_user_id", AsyncMock(return_value=None))
    monkeypatch.setattr(
        agent_ping_bridge.workspace_tool_runtime_orchestrator,
        "stream_chat_turn",
        AsyncMock(side_effect=AssertionError("runtime should not start for an unlinked Slack sender")),
    )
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
            "team_id": "T999",
            "peer_id": "C123",
            "peer_kind": "channel",
            "thread_id": "171111.222",
            "event_type": "app_mention",
            "user": "U999",
            "text": "<@U999> fix the repository tests",
        },
    )

    assert fake_client.sent
    assert "Slack account is not linked" in str(fake_client.sent[0]["text"])
    assert existing_chat.context_type == "agent_ping"
    assert db.flushes == 0


@pytest.mark.asyncio
async def test_handle_inbound_slack_channel_mentions_include_continue_button(monkeypatch):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(
        id=UUID("33333333-3333-3333-3333-333333333333"),
        title=None,
        context_type="agent_ping",
    )
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(
        agent_ping_bridge,
        "GrowthLLMClient",
        lambda: SimpleNamespace(
            generate=AsyncMock(return_value={"success": True, "content": "Growth reply"})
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
                    ops_domain="growth_ops",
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
            "peer_id": "C123",
            "peer_kind": "channel",
            "thread_id": "171111.222",
            "event_type": "app_mention",
            "text": "<@U999> growth summarize current pipeline",
        },
    )

    assert fake_client.sent[0]["text"] == "Growth reply"
    blocks = fake_client.sent[0]["blocks"]
    assert blocks
    button = blocks[1]["elements"][0]
    assert button["text"]["text"] == "Continue in Stimulir"
    assert button["url"].startswith("http://localhost:5174/ops/growth/chat?")
    assert "session=33333333-3333-3333-3333-333333333333" in button["url"]
    assert existing_chat.context_type == "agent_ping_growth"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route_link", "text", "expected_path", "expected_context_type", "response_text"),
    [
        (
            SimpleNamespace(
                id=UUID("44444444-4444-4444-4444-444444444444"),
                ops_domain="growth_ops",
                metadata_json={},
                user_id=UUID(TEST_USER_ID),
                agent_id="main",
                priority=25,
            ),
            "<@U999> pick up this task for the pipeline",
            "/ops/growth/chat?",
            "agent_ping_growth",
            "Growth task reply",
        ),
        (
            None,
            "<@U999> finance fix this invoice task",
            "/ops/finance/chat?",
            "agent_ping_finance",
            "Finance task reply",
        ),
    ],
)
async def test_handle_inbound_slack_channel_mentions_respect_non_engineering_domains(
    monkeypatch,
    route_link,
    text,
    expected_path,
    expected_context_type,
    response_text,
):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    existing_chat = SimpleNamespace(
        id=UUID("33333333-3333-3333-3333-333333333333"),
        title=None,
        context_type="agent_ping",
    )
    runtime_handler = AsyncMock()
    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(agent_ping_bridge, "_handle_engineering_slack_mention", runtime_handler)
    monkeypatch.setattr(
        agent_ping_bridge,
        "GrowthLLMClient",
        lambda: SimpleNamespace(
            generate=AsyncMock(return_value={"success": True, "content": response_text})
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
                    route_link_id=getattr(route_link, "id", None),
                ),
                route_link,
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
            "peer_kind": "channel",
            "thread_id": "171111.222",
            "event_type": "app_mention",
            "text": text,
        },
    )

    assert runtime_handler.await_count == 0
    assert fake_client.sent[0]["text"] == response_text
    button = fake_client.sent[0]["blocks"][1]["elements"][0]
    assert button["text"]["text"] == "Continue in Stimulir"
    assert expected_path in button["url"]
    assert "session=33333333-3333-3333-3333-333333333333" in button["url"]
    assert existing_chat.context_type == expected_context_type


@pytest.mark.asyncio
async def test_engineering_slack_mention_streams_runtime_progress_and_final(monkeypatch):
    from app.services import agent_ping_bridge

    _FakeTraceLogger.instances.clear()
    fake_client = _FakeAgentPingClient()
    captured: dict[str, object] = {}

    async def fake_stream_chat_turn(**kwargs):
        captured.update(kwargs)
        events = [
            {"type": "runtime_selected", "runtime_label": "Code Runtime"},
            {"type": "runtime_checkpoint", "checkpoint": {"cwd": "/workspace/site"}},
            {"type": "tool_call_start", "tool_name": "read_file"},
            {"type": "item.delta", "data": {"delta": "STATUS: completed\n"}},
            {
                "type": "item.completed",
                "data": {
                    "item": {
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "STATUS: completed\n"
                                    "CHANGED_FILES:\n"
                                    "- docs/search-modal.tsx\n"
                                    "VERIFICATION:\n"
                                    "- npm test => passed"
                                ),
                            }
                        ]
                    }
                },
            },
            {"type": "done"},
        ]
        for event in events:
            yield f"data: {json.dumps(event)}\n\n"

    monkeypatch.setattr(agent_ping_bridge, "AgentPingClient", lambda: fake_client)
    monkeypatch.setattr(agent_ping_bridge, "ChatTraceLogger", _FakeTraceLogger)
    monkeypatch.setattr(
        agent_ping_bridge,
        "_resolve_slack_engineering_repo_hint",
        AsyncMock(return_value="Stimulir resolved the Slack repository reference to https://github.com/acme/site."),
    )
    monkeypatch.setattr(
        agent_ping_bridge,
        "_slack_sender_profile_member_user_id",
        AsyncMock(return_value=UUID(TEST_USER_ID)),
    )
    monkeypatch.setattr(
        agent_ping_bridge.workspace_tool_runtime_orchestrator,
        "stream_chat_turn",
        fake_stream_chat_turn,
    )

    db = _FakeDb()
    route_owner_id = "55555555-5555-5555-5555-555555555555"
    await agent_ping_bridge._handle_engineering_slack_mention(
        db,
        payload={"provider": "slack", "team_id": "T999", "user": "U999", "event_ts": "171111.222"},
        session_key="agent:main:slack:channel:C123:thread:171111.222",
        send_route={
            "channel": "slack",
            "account_id": "T999",
            "peer_id": "C123",
            "thread_id": "171111.222",
        },
        provider="slack",
        account_id="T999",
        peer_id="C123",
        thread_id="171111.222",
        text="<@U999> in site repo implement quick actions",
        attachments=[],
        business_profile_id=UUID(TEST_BP_ID),
        resolved_route=SimpleNamespace(user_id=route_owner_id, user_email="eric@example.com"),
        route_link=SimpleNamespace(user_id=UUID(route_owner_id)),
        comm_chat=SimpleNamespace(id=UUID("33333333-3333-3333-3333-333333333333")),
    )

    sent_texts = [str(message["text"]) for message in fake_client.sent]
    assert sent_texts[0].startswith("Starting an EngineeringOps code-runtime session")
    assert "Selected Code Runtime" in sent_texts[1]
    assert "Code-runtime session is ready" in sent_texts[2]
    assert "Running `read_file`" in sent_texts[3]
    assert "CHANGED_FILES" in sent_texts[-1]
    assert "docs/search-modal.tsx" in sent_texts[-1]
    assert fake_client.sent[0]["blocks"][1]["elements"][0]["text"]["text"] == "Continue in Stimulir"
    assert "session=33333333-3333-3333-3333-333333333333" in fake_client.sent[0]["blocks"][1]["elements"][0]["url"]
    assert fake_client.sent[-1]["blocks"][1]["elements"][0]["text"]["text"] == "Continue in Stimulir"

    assert captured["domain"] == "engineering"
    assert captured["current_user"] == {"id": TEST_USER_ID, "email": "eric@example.com"}
    context = captured["context"]
    assert isinstance(context, dict)
    assert context["chat_mode"] == "workspace"
    assert context["surface_mode"] == "slack"
    assert context["permission_mode"] == "bypass"
    assert context["slack_sender_profile_member_user_id"] == TEST_USER_ID
    assert str(context["sessionId"]).startswith("slack-eng:")
    prompt = captured["messages"][0]["content"]
    assert "<@U999>" not in prompt
    assert "Slack request: in site repo implement quick actions" in prompt
    assert "https://github.com/acme/site" in prompt
    assert "Developer Worker Runtime" in str(captured["system_prompt"])
    assert _FakeTraceLogger.instances
    assert db.flushes == 1
