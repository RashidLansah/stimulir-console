import asyncio
from datetime import timedelta

import pytest

from app.services.worker_runtime.interactive_session_runtime import InteractiveSessionRuntime
from app.services.worker_runtime.types import ActionState, SessionState, UpstreamHealth


class _FakeInteractiveAdapter:
    name = "fake-interactive"

    def __init__(self) -> None:
        self.terminated_sessions: list[str] = []
        self.stream_mode: str = "normal"

    async def health(self, force: bool = False) -> UpstreamHealth:
        return UpstreamHealth(healthy=True)

    async def create_session(
        self,
        user_id: str,
        chat_session_id: str,
        cwd: str,
        execution_target: str = "cloud",
        permission_profile: str = "default",
        permission_mode: str = "bypass",
        client_platform: str = "desktop",
    ) -> SessionState:
        return SessionState(
            id="dev-1",
            user_id=user_id,
            chat_session_id=chat_session_id,
            sandbox_session_id="sandbox-1",
            working_directory=cwd,
            execution_target=execution_target,
            permission_profile=permission_profile,
            client_platform=client_platform,
            status="ready",
            environment={"workingDirectory": cwd, "runtimes": {}},
        )

    async def execute_action(self, session: SessionState, action: ActionState) -> None:
        action.output = "COMMAND:\npwd\nEXIT_CODE:\n0\nSTDOUT:\n/workspace\nSTDERR:\n\nSTATUS:\nok"
        action.exit_code = 0

    async def stream_events(self, sandbox_session_id: str, prompt: str, timeout_s: int):
        if self.stream_mode == "empty":
            if False:
                yield {}  # pragma: no cover
            return
        yield {"type": "turn.started", "data": {}}
        yield {"type": "item.delta", "data": {"item_id": "item-1", "delta": "COMMAND:\npwd\n"}}
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "item_id": "item-1",
                    "content": [{"type": "text", "text": "EXIT_CODE:\n0\nSTATUS:\nok"}],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def keepalive(self, session: SessionState) -> None:
        session.expires_at = session.expires_at + timedelta(minutes=30)

    async def terminate(self, session: SessionState) -> None:
        self.terminated_sessions.append(session.id)


@pytest.mark.asyncio
async def test_runtime_create_session_and_execute_action() -> None:
    adapter = _FakeInteractiveAdapter()
    runtime = InteractiveSessionRuntime(adapter)

    created = await runtime.create_session("user-1", "chat-1", "/workspace")
    assert created["session"]["id"] == "dev-1"

    queue = await runtime.subscribe("user-1", "dev-1")

    action = ActionState(
        id="act-1",
        session_id="dev-1",
        type="run_command",
        params={"command": "pwd"},
    )
    response = await runtime.execute_action("user-1", "dev-1", action)
    assert response["status"] == "queued"

    for _ in range(40):
        state = await runtime.get_action("user-1", "act-1")
        if state["status"] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.01)

    final = await runtime.get_action("user-1", "act-1")
    assert final["status"] == "completed"

    event_types = []
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), timeout=0.05)
        except asyncio.TimeoutError:
            break
        event_types.append(event["type"])
    assert "action_start" in event_types
    assert "action_complete" in event_types


@pytest.mark.asyncio
async def test_stream_turn_dedupes_item_completed_after_delta() -> None:
    adapter = _FakeInteractiveAdapter()
    runtime = InteractiveSessionRuntime(adapter)

    session = SessionState(
        id="dev-2",
        user_id="user-1",
        chat_session_id="chat-2",
        sandbox_session_id="sandbox-1",
        working_directory="/workspace",
        status="ready",
    )
    runtime.sessions[session.id] = session

    action = ActionState(id="act-2", session_id=session.id, type="run_command", params={})

    await runtime.stream_turn(session, action, "<prompt/>", timeout_seconds=2)

    assert "COMMAND:" in action.output
    # item.completed text should be ignored because the same item already emitted item.delta
    assert "EXIT_CODE:" not in action.output


@pytest.mark.asyncio
async def test_stream_turn_requires_completion_or_output() -> None:
    adapter = _FakeInteractiveAdapter()
    adapter.stream_mode = "empty"
    runtime = InteractiveSessionRuntime(adapter)

    session = SessionState(
        id="dev-3",
        user_id="user-3",
        chat_session_id="chat-3",
        sandbox_session_id="sandbox-1",
        working_directory="/workspace",
        status="ready",
    )
    runtime.sessions[session.id] = session

    action = ActionState(id="act-3", session_id=session.id, type="run_command", params={})

    with pytest.raises(RuntimeError, match="did not emit a completed turn"):
        await runtime.stream_turn(session, action, "<prompt/>", timeout_seconds=2)
