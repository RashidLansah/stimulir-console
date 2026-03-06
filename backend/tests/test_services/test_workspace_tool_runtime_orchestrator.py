from __future__ import annotations

import json
from typing import AsyncGenerator
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.workspace_tool_runtime_orchestrator import WorkspaceToolRuntimeOrchestrator


def _parse_sse_line(line: str) -> dict:
    prefix = "data: "
    assert line.startswith(prefix)
    return json.loads(line[len(prefix) :].strip())


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_stream_chat_turn_falls_back_to_direct_llm_on_sandbox_error_in_auto_mode(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "error",
            "data": {"message": "No model output received (usage.totalTokens=0)."},
        }

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "Fallback answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-1"),
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_direct_llm_events",
        fake_iter_direct_llm_events,
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "auto",
        "sandbox_execution_intent": True,
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    lines: list[str] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        lines.append(line)

    payloads = [_parse_sse_line(line) for line in lines]

    assert any(p.get("type") == "content" and p.get("content") == "Fallback answer" for p in payloads)
    assert any(p.get("type") == "phase" and p.get("phase") == "finalizing" for p in payloads)
    assert not any(p.get("type") == "error" and p.get("error_code") == "sandbox_prompt_failed" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_uses_direct_llm_first_in_auto_without_execution_intent(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_direct_llm_events(*, prompt: str, system_prompt: str | None):
        yield {"type": "item.delta", "data": {"delta": "Direct auto answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def unexpected_sandbox_source(**kwargs):
        raise AssertionError("sandbox stream should not be used when auto has no execution intent")
        yield  # pragma: no cover

    ensure_session_mock = AsyncMock(side_effect=AssertionError("sandbox session should not be created"))

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        unexpected_sandbox_source,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        ensure_session_mock,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_direct_llm_events",
        fake_iter_direct_llm_events,
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "auto",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "analyzing" for p in payloads)
    assert any(p.get("type") == "content" and p.get("content") == "Direct auto answer" for p in payloads)
    assert not any(p.get("type") == "error" and p.get("error_code") == "sandbox_session_error" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_keeps_sandbox_error_in_force_mode(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "error",
            "data": {"message": "No model output received (usage.totalTokens=0)."},
        }

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-force"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "sandbox_prompt_failed" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_writing_phase_before_content(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "Hello from sandbox"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-2"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    writing_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "writing"), -1)
    content_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "content"), -1)
    analyzing_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "analyzing"), -1)
    assert analyzing_idx != -1
    assert writing_idx != -1
    assert content_idx != -1
    assert analyzing_idx < writing_idx
    assert writing_idx < content_idx
    assert not any(p.get("type") == "status" and p.get("status") == "starting" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_reasoning_phase_before_writing(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "reasoning_start", "data": {}}
        yield {"type": "reasoning_delta", "data": {"reasoning": "planning"}}
        yield {"type": "item.delta", "data": {"delta": "final answer"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-phase"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "summarize pending tasks"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    reasoning_phase_idx = next(
        (i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "reasoning"),
        -1,
    )
    writing_phase_idx = next(
        (i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "writing"),
        -1,
    )

    assert reasoning_phase_idx != -1
    assert writing_phase_idx != -1
    assert reasoning_phase_idx < writing_phase_idx


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_validating_artifact_phase_on_artifact_markup(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "item.delta",
            "data": {"delta": '<antArtifact identifier="a1" type="text/markdown" title="T">'},
        }
        yield {"type": "item.delta", "data": {"delta": "artifact body"}}
        yield {"type": "item.delta", "data": {"delta": "</antArtifact>"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-3"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "create markdown artifact"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "validating_artifact" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_detects_split_artifact_marker_without_writing_phase(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "<ant"}}
        yield {"type": "item.delta", "data": {"delta": "Artifact identifier=\"a1\" type=\"text/markdown\" title=\"T\">"}}
        yield {"type": "item.delta", "data": {"delta": "artifact body"}}
        yield {"type": "item.delta", "data": {"delta": "</antArtifact>"}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-3b"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "create markdown artifact"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "validating_artifact" for p in payloads)
    assert not any(p.get("type") == "phase" and p.get("phase") == "writing" for p in payloads)


@pytest.mark.asyncio
async def test_stream_chat_turn_does_not_duplicate_completed_text_after_deltas(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "hello"}}
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "item_id": "item-1",
                    "content": [{"type": "text", "text": "hello"}],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-4"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    content_payloads = [p for p in payloads if p.get("type") == "content"]
    assert len(content_payloads) == 1
    assert content_payloads[0].get("content") == "hello"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_richer_completed_snapshot_when_formatting_improves(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "item.delta", "data": {"delta": "| Task | Amount | | --- | --- | | Apple | £49.99 |"}}
        yield {
            "type": "item.completed",
            "data": {
                "item": {
                    "item_id": "item-1",
                    "content": [{"type": "text", "text": "| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |"}],
                }
            },
        }
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-4b"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    content_payloads = [p for p in payloads if p.get("type") == "content"]
    assert len(content_payloads) == 2
    assert content_payloads[-1].get("content") == "| Task | Amount |\n| --- | --- |\n| Apple | £49.99 |"


@pytest.mark.asyncio
async def test_stream_chat_turn_emits_error_when_turn_ends_without_content(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {"type": "reasoning_start", "data": {}}
        yield {"type": "reasoning_delta", "data": {"reasoning": "thinking..."}}
        yield {"type": "reasoning_done", "data": {}}
        yield {"type": "turn.ended", "data": {}}

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    monkeypatch.setattr(
        "app.services.workspace_tool_runtime_orchestrator.sandbox_agent_service.iter_prompt_events",
        fake_iter_prompt_events,
    )
    monkeypatch.setattr(
        orchestrator,
        "_iter_events_with_idle_timeout",
        fake_iter_events_with_idle_timeout,
    )
    monkeypatch.setattr(
        orchestrator,
        "_ensure_sandbox_session",
        AsyncMock(return_value="sandbox-session-5"),
    )

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "force",
    }
    messages = [{"role": "user", "content": "hi"}]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context=context,
        messages=messages,
        system_prompt=None,
        db=db,
        current_user=current_user,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "sandbox_no_content" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_rejects_missing_membership_for_business_profile(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def should_not_be_called(*args, **kwargs):
        raise AssertionError("Direct LLM lane should not run when tenant access fails")

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", should_not_be_called)

    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(uuid4()),  # Business exists
        _ScalarOneResult(False),    # User not superadmin
        _ScalarOneResult(None),     # No membership row
    ]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="finance",
        context={"business_profile_id": str(uuid4()), "sandbox_enabled": True, "sandbox_mode": "auto"},
        messages=[{"role": "user", "content": "summarize"}],
        system_prompt=None,
        db=db,
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "error" and p.get("error_code") == "forbidden" for p in payloads)
    assert payloads[-1].get("type") == "done"


@pytest.mark.asyncio
async def test_stream_chat_turn_rejects_unknown_business_profile(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def should_not_be_called(*args, **kwargs):
        raise AssertionError("Direct LLM lane should not run when profile is missing")

    monkeypatch.setattr(orchestrator, "_iter_direct_llm_events", should_not_be_called)

    db = AsyncMock()
    db.execute.side_effect = [
        _ScalarOneResult(None),  # Business missing
    ]

    payloads: list[dict] = []
    async for line in orchestrator.stream_chat_turn(
        domain="engineering",
        context={"business_profile_id": str(uuid4()), "sandbox_enabled": True, "sandbox_mode": "auto"},
        messages=[{"role": "user", "content": "status"}],
        system_prompt=None,
        db=db,
        current_user={"id": str(uuid4())},
    ):
        payloads.append(_parse_sse_line(line))

    assert any(
        p.get("type") == "error" and p.get("error_code") == "business_profile_not_found"
        for p in payloads
    )
    assert payloads[-1].get("type") == "done"
