from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_send_message_uses_adapter_runtime_for_slack(monkeypatch):
    from app.services.agent_ping_client import AgentPingClient

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json={"message_id": "m1", "status": "sent"})

    transport = httpx.MockTransport(handler)

    class _Client(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)

    client = AgentPingClient(
        base_url="http://execution-engine:8091",
        adapter_runtime_url="http://execution-engine:8092",
        token="t",
    )
    result = await client.send_message(
        session_key="s1",
        text="hello",
        attachments=[],
        channel="slack",
        account_id="T1",
        peer_id="D1",
        thread_id="171111.222",
    )

    assert result["status"] == "sent"
    assert calls == ["http://execution-engine:8092/internal/adapters/slack/send"]


@pytest.mark.asyncio
async def test_send_message_falls_back_to_agent_ping_for_non_slack(monkeypatch):
    from app.services.agent_ping_client import AgentPingClient

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json={"message_id": "m1", "status": "sent"})

    transport = httpx.MockTransport(handler)

    class _Client(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)

    client = AgentPingClient(
        base_url="http://execution-engine:8091",
        adapter_runtime_url="http://execution-engine:8092",
        token="t",
    )
    result = await client.send_message(
        session_key="s1",
        text="hello",
        attachments=[],
        channel="telegram",
        account_id="T1",
        peer_id="D1",
    )

    assert result["status"] == "sent"
    assert calls == ["http://execution-engine:8091/v1/messages/send"]
