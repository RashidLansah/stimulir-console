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
