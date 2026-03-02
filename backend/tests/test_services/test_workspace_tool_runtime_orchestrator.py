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


@pytest.mark.asyncio
async def test_stream_chat_turn_falls_back_to_llm_on_sandbox_error_event_in_auto_mode(monkeypatch):
    orchestrator = WorkspaceToolRuntimeOrchestrator()

    async def fake_iter_prompt_events(**kwargs) -> AsyncGenerator[dict, None]:
        yield {
            "type": "error",
            "data": {"message": "No model output received (usage.totalTokens=0)."},
        }

    async def fake_iter_events_with_idle_timeout(*, source, idle_timeout_seconds):
        async for event in source:
            yield event

    async def fake_llm_fallback():
        yield "data: " + json.dumps({"type": "content", "content": "LLM fallback response"}) + "\n\n"
        yield "data: " + json.dumps({"type": "done"}) + "\n\n"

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

    db = AsyncMock()
    current_user = {"id": str(uuid4())}
    context = {
        "business_profile_id": str(uuid4()),
        "sandbox_enabled": True,
        "sandbox_mode": "auto",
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
        llm_fallback_factory=fake_llm_fallback,
    ):
        lines.append(line)

    payloads = [_parse_sse_line(line) for line in lines]

    assert any(p.get("type") == "phase" and p.get("phase") == "sandbox_fallback" for p in payloads)
    assert any(p.get("type") == "content" and p.get("content") == "LLM fallback response" for p in payloads)
    assert payloads[-1].get("type") == "done"
    assert not any(p.get("error_code") == "sandbox_prompt_failed" for p in payloads)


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
        llm_fallback_factory=None,
    ):
        payloads.append(_parse_sse_line(line))

    writing_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "phase" and p.get("phase") == "writing"), -1)
    content_idx = next((i for i, p in enumerate(payloads) if p.get("type") == "content"), -1)
    assert writing_idx != -1
    assert content_idx != -1
    assert writing_idx < content_idx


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
        llm_fallback_factory=None,
    ):
        payloads.append(_parse_sse_line(line))

    assert any(p.get("type") == "phase" and p.get("phase") == "validating_artifact" for p in payloads)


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
        llm_fallback_factory=None,
    ):
        payloads.append(_parse_sse_line(line))

    content_payloads = [p for p in payloads if p.get("type") == "content"]
    assert len(content_payloads) == 1
    assert content_payloads[0].get("content") == "hello"
