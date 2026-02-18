import asyncio

import pytest

from app.core.config import settings
from app.services.sandbox_agent_service import (
    DevActionState,
    DevSessionState,
    SandboxAgentService,
    SandboxAgentUnavailableError,
    UpstreamHealth,
)


@pytest.mark.asyncio
async def test_create_session_sends_default_sandbox_payload(monkeypatch):
    service = SandboxAgentService()

    monkeypatch.setattr(settings, "ENGINEERING_OPS_ENABLED", True)
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")
    monkeypatch.setattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT", "opencode")
    monkeypatch.setattr(settings, "SANDBOX_AGENT_DEFAULT_MODEL", "hybrie-token-factory/moonshotai/Kimi-K2.5")
    monkeypatch.setattr(settings, "SANDBOX_AGENT_DEFAULT_PERMISSION_MODE", "bypass")
    monkeypatch.setattr(settings, "SANDBOX_AGENT_DEFAULT_AGENT_MODE", "build")

    calls: list[dict] = []

    async def fake_health(force: bool) -> UpstreamHealth:
        return UpstreamHealth(healthy=True, agents=["opencode"])

    async def fake_request_json(method, path, payload, expected_statuses, timeout_seconds=None, allow_empty=False):
        calls.append({"method": method, "path": path, "payload": payload})
        if method == "POST" and path.endswith("?agent=opencode"):
            return {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}}
        if method == "POST" and path.startswith("/v1/acp/"):
            env = payload or {}
            if env.get("method") == "session/new":
                return {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "ses_test_1"}}
            return {"jsonrpc": "2.0", "id": env.get("id"), "result": {}}
        return {}

    monkeypatch.setattr(service, "_check_upstream_health", fake_health)
    monkeypatch.setattr(service, "_request_json", fake_request_json)

    response = await service.create_session(
        user_id="user-1",
        chat_session_id="chat-1",
        working_directory="/workspace",
    )

    session = response["session"]
    assert session["id"].startswith("dev-")
    assert any(call["path"].endswith("?agent=opencode") for call in calls)
    assert any((call["payload"] or {}).get("method") == "session/new" for call in calls)


@pytest.mark.asyncio
async def test_run_command_stream_maps_to_output_and_completion_events(monkeypatch):
    service = SandboxAgentService()

    monkeypatch.setattr(settings, "ENGINEERING_OPS_ENABLED", True)
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_health(force: bool) -> UpstreamHealth:
        return UpstreamHealth(healthy=True, agents=["opencode"])

    async def fake_request_json(method, path, payload, expected_statuses, timeout_seconds=None, allow_empty=False):
        if method == "POST" and path.endswith("?agent=opencode"):
            return {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}}
        if method == "POST" and path.startswith("/v1/acp/"):
            env = payload or {}
            if env.get("method") == "session/new":
                return {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "ses_test_2"}}
            return {"jsonrpc": "2.0", "id": env.get("id"), "result": {}}
        return {}

    async def fake_stream_events(_sandbox_session_id: str, _prompt: str, timeout_seconds=None):
        yield {"type": "turn.started", "data": {}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "COMMAND:\npwd\n"}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "EXIT_CODE:\n0\n"}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "STDOUT:\n/workspace\nSTDERR:\n\nSTATUS:\nok\n"}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(service, "_check_upstream_health", fake_health)
    monkeypatch.setattr(service, "_request_json", fake_request_json)
    monkeypatch.setattr(service, "_iter_stream_events", fake_stream_events)

    created = await service.create_session(
        user_id="user-1",
        chat_session_id="chat-1",
        working_directory="/workspace",
    )
    session_id = created["session"]["id"]

    queue = await service.subscribe("user-1", session_id)
    execute_response = await service.execute_action(
        user_id="user-1",
        session_id=session_id,
        action_type="run_command",
        params={"command": "pwd"},
    )
    action_id = execute_response["actionId"]

    for _ in range(50):
        action = await service.get_action("user-1", action_id)
        if action["status"] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.01)

    final_action = await service.get_action("user-1", action_id)
    assert final_action["status"] == "completed"
    assert "COMMAND:" in (final_action.get("output") or "")
    assert final_action.get("exitCode") == 0

    event_types = []
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), timeout=0.05)
        except asyncio.TimeoutError:
            break
        event_types.append(event["type"])

    assert "action_start" in event_types
    assert "action_output" in event_types
    assert "action_complete" in event_types


@pytest.mark.asyncio
async def test_create_session_fails_fast_when_upstream_unavailable(monkeypatch):
    service = SandboxAgentService()

    monkeypatch.setattr(settings, "ENGINEERING_OPS_ENABLED", True)
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_health(force: bool) -> UpstreamHealth:
        return UpstreamHealth(healthy=False, reason="upstream offline")

    monkeypatch.setattr(service, "_check_upstream_health", fake_health)

    with pytest.raises(SandboxAgentUnavailableError):
        await service.create_session(
            user_id="user-1",
            chat_session_id="chat-1",
            working_directory="/workspace",
        )


@pytest.mark.asyncio
async def test_capabilities_reports_missing_config_as_offline(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "ENGINEERING_OPS_ENABLED", True)
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "")

    capabilities = await service.get_capabilities()

    assert capabilities["enabled"] is False
    assert capabilities["availabilityState"] == "offline"
    assert capabilities["errorCode"] == "MISSING_CONFIG"
    assert capabilities["retryable"] is False


@pytest.mark.asyncio
async def test_task_handoff_action_executes_and_completes(monkeypatch):
    service = SandboxAgentService()

    monkeypatch.setattr(settings, "ENGINEERING_OPS_ENABLED", True)
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_health(force: bool) -> UpstreamHealth:
        return UpstreamHealth(healthy=True, agents=["opencode"])

    async def fake_request_json(method, path, payload, expected_statuses, timeout_seconds=None, allow_empty=False):
        if method == "POST" and path.endswith("?agent=opencode"):
            return {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1}}
        if method == "POST" and path.startswith("/v1/acp/"):
            env = payload or {}
            if env.get("method") == "session/new":
                return {"jsonrpc": "2.0", "id": 2, "result": {"sessionId": "ses_test_3"}}
            return {"jsonrpc": "2.0", "id": env.get("id"), "result": {}}
        return {}

    async def fake_stream_events(_sandbox_session_id: str, _prompt: str, timeout_seconds=None):
        yield {"type": "turn.started", "data": {}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "HANDOFF_ACK: accepted\n"}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "NEXT_STEPS:\n- inspect repo\n"}}
        yield {"type": "turn.ended", "data": {}}

    monkeypatch.setattr(service, "_check_upstream_health", fake_health)
    monkeypatch.setattr(service, "_request_json", fake_request_json)
    monkeypatch.setattr(service, "_iter_stream_events", fake_stream_events)

    created = await service.create_session(
        user_id="user-1",
        chat_session_id="chat-1",
        working_directory="/workspace",
    )
    session_id = created["session"]["id"]

    execute_response = await service.execute_action(
        user_id="user-1",
        session_id=session_id,
        action_type="task_handoff",
        params={
            "task_id": "task-123",
            "summary": "Implement API endpoint",
            "status": "leased",
            "lane": "executing",
        },
    )
    action_id = execute_response["actionId"]

    for _ in range(50):
        action = await service.get_action("user-1", action_id)
        if action["status"] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.01)

    final_action = await service.get_action("user-1", action_id)
    assert final_action["status"] == "completed"
    assert "HANDOFF_ACK" in (final_action.get("output") or "")


@pytest.mark.asyncio
async def test_stream_turn_handles_top_level_delta_and_turn_end() -> None:
    service = SandboxAgentService()
    session = DevSessionState(
        id="dev-test-session",
        user_id="user-1",
        chat_session_id="chat-1",
        sandbox_session_id="sandbox-1",
        working_directory="/workspace",
        status="executing",
    )
    action = DevActionState(
        id="act-1",
        session_id=session.id,
        type="run_command",
        params={"command": "pwd"},
        status="executing",
    )
    service._sessions[session.id] = session

    async def fake_iter_stream_events(_sandbox_session_id: str, _prompt: str, timeout_seconds=None):
        yield {"type": "turn.started", "session_id": "sandbox-1"}
        yield {"type": "item.delta", "delta": "COMMAND:\npwd\n"}
        yield {
            "type": "item.completed",
            "item": {
                "item_id": "item-1",
                "content": [{"type": "text", "text": "EXIT_CODE:\n0\nSTATUS:\nok"}],
            },
        }
        yield {"type": "turn.ended", "status": "completed"}

    service._iter_stream_events = fake_iter_stream_events  # type: ignore[method-assign]

    await service._stream_turn(session, action, "<prompt/>")

    assert "COMMAND:" in action.output
    assert "EXIT_CODE" in action.output


@pytest.mark.asyncio
async def test_stream_turn_requires_completion_or_output() -> None:
    service = SandboxAgentService()
    session = DevSessionState(
        id="dev-test-session-2",
        user_id="user-2",
        chat_session_id="chat-2",
        sandbox_session_id="sandbox-2",
        working_directory="/workspace",
        status="executing",
    )
    action = DevActionState(
        id="act-2",
        session_id=session.id,
        type="run_command",
        params={"command": "pwd"},
        status="executing",
    )
    service._sessions[session.id] = session

    async def fake_iter_stream_events(_sandbox_session_id: str, _prompt: str, timeout_seconds=None):
        if False:
            yield {}

    service._iter_stream_events = fake_iter_stream_events  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="did not emit a completed turn"):
        await service._stream_turn(session, action, "<prompt/>")
