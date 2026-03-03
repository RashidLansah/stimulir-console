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


@pytest.mark.asyncio
async def test_acp_stream_classifies_reasoning_content_without_text_leak(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"reasoning_content":[{"type":"text","text":"step 1"}]}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","text":"final answer"}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [event for event in events if event.get("type") == "reasoning_delta"]
    text_deltas = [event for event in events if event.get("type") == "item.delta"]

    assert reasoning_deltas
    assert any("step 1" in str((event.get("data") or {}).get("reasoning") or "") for event in reasoning_deltas)
    assert any("final answer" in str((event.get("data") or {}).get("delta") or "") for event in text_deltas)
    assert not any("step 1" in str((event.get("data") or {}).get("delta") or "") for event in text_deltas)


@pytest.mark.asyncio
async def test_acp_stream_classifies_root_wrapped_reasoning_without_text_leak(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                'data: {"type":"message","data":{"chunk":{"type":"reasoning","content":"root step"}}}',
                "",
                'data: {"type":"message","data":{"chunk":{"type":"text","content":"root final"}}}',
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [event for event in events if event.get("type") == "reasoning_delta"]
    text_deltas = [event for event in events if event.get("type") == "item.delta"]

    assert any("root step" in str((event.get("data") or {}).get("reasoning") or "") for event in reasoning_deltas)
    assert any("root final" in str((event.get("data") or {}).get("delta") or "") for event in text_deltas)
    assert not any("root step" in str((event.get("data") or {}).get("delta") or "") for event in text_deltas)


@pytest.mark.asyncio
async def test_acp_stream_dedupes_text_deltas_from_nested_envelope_paths(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"hello "}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"hello world"}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert "".join(text_deltas) == "hello world"


@pytest.mark.asyncio
async def test_acp_stream_ignores_non_stream_prompt_payload_echo(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/prompt","params":'
                    '{"prompt":[{"type":"text","text":"System: do not leak this prompt"}]}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Visible answer only."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]
    joined = "".join(text_deltas)
    assert "Visible answer only." in joined
    assert "do not leak this prompt" not in joined


@pytest.mark.asyncio
async def test_acp_stream_filters_reasoning_text_when_replayed_as_content(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"reasoning","content":"The user is asking me to summarize 5 tasks accurately."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"The user is asking me to summarize 5 tasks accurately."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Final summary: 5 tasks in view."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [str((event.get("data") or {}).get("reasoning") or "") for event in events if event.get("type") == "reasoning_delta"]
    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert any("summarize 5 tasks accurately" in item for item in reasoning_deltas)
    assert text_deltas == ["Final summary: 5 tasks in view."]


@pytest.mark.asyncio
async def test_acp_stream_trims_leading_reasoning_prefix_from_content_snapshot(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"reasoning","content":"I should summarize the five tasks."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"I should summarize the five tasks."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"I should summarize the five tasks. Final answer: 5 tasks in view."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]
    joined = "".join(text_deltas)

    assert "Final answer: 5 tasks in view." in joined
    assert "I should summarize the five tasks." not in joined


@pytest.mark.asyncio
async def test_acp_stream_preserves_markdown_newlines_when_trimming_reasoning_prefix(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"reasoning","content":"I should summarize the five tasks."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"I should summarize the five tasks.\\n\\n| Task | Amount |\\n| --- | --- |\\n| Apple | £49.99 |"}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]
    joined = "".join(text_deltas)

    assert "I should summarize the five tasks." not in joined
    assert "\n\n| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |" in joined


@pytest.mark.asyncio
async def test_acp_stream_completed_snapshot_keeps_richer_markdown_structure(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"| Task | Amount | | --- | --- | | Apple | £49.99 |"}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"| Task | Amount |\\n| --- | --- |\\n| Apple | £49.99 |"}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    completed_events = [event for event in events if event.get("type") == "item.completed"]
    assert len(completed_events) == 1
    final_text = (
        ((completed_events[0].get("data") or {}).get("item") or {})
        .get("content", [{}])[0]
        .get("text", "")
    )
    assert "| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |" in final_text


@pytest.mark.asyncio
async def test_acp_stream_preserves_quoted_prefix_as_content_when_not_explicit_reasoning(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"\\"The user wants me to summarize the task list.\\""}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Summary: 5 tasks in view."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [
        str((event.get("data") or {}).get("reasoning") or "")
        for event in events
        if event.get("type") == "reasoning_delta"
    ]
    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert reasoning_deltas == []
    assert text_deltas == ['"The user wants me to summarize the task list."', "Summary: 5 tasks in view."]


@pytest.mark.asyncio
async def test_acp_stream_preserves_tokenized_prefix_as_content_when_not_explicit_reasoning(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"The user "}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"wants me "}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"to summarize 5 tasks."}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Final summary: 5 tasks in view."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [str((event.get("data") or {}).get("reasoning") or "") for event in events if event.get("type") == "reasoning_delta"]
    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert reasoning_deltas == []
    assert "".join(text_deltas) == "The user wants me to summarize 5 tasks.Final summary: 5 tasks in view."


@pytest.mark.asyncio
async def test_acp_stream_preserves_short_prefix_when_not_explicit_reasoning(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Let me think."}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    reasoning_deltas = [str((event.get("data") or {}).get("reasoning") or "") for event in events if event.get("type") == "reasoning_delta"]
    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert reasoning_deltas == []
    assert text_deltas == ["Let me think."]


@pytest.mark.asyncio
async def test_acp_stream_emits_short_non_reasoning_prefix_without_extra_delay(monkeypatch):
    service = SandboxAgentService()
    monkeypatch.setattr(settings, "SANDBOX_AGENT_BASE_URL", "http://sandbox-agent:2468")

    async def fake_acp_call(*args, **kwargs):
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(service, "_acp_call", fake_acp_call)

    class _FakeStreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aread(self):
            return b""

        async def aiter_lines(self):
            payloads = [
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"Status: "}}}'
                ),
                "",
                (
                    'data: {"jsonrpc":"2.0","method":"session/update","params":'
                    '{"chunk":{"type":"text","delta":"ok"}}}'
                ),
                "",
            ]
            for line in payloads:
                yield line

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

    monkeypatch.setattr("app.services.sandbox_agent_service.httpx.AsyncClient", _FakeAsyncClient)

    events = [
        event
        async for event in service._iter_stream_events(
            sandbox_session_id="acp:server-1:session-1",
            prompt="hello",
            timeout_seconds=5,
        )
    ]

    text_deltas = [str((event.get("data") or {}).get("delta") or "") for event in events if event.get("type") == "item.delta"]

    assert text_deltas[:2] == ["Status: ", "ok"]
