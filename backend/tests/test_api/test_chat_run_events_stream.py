from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.v1 import chat_runs


@pytest.mark.asyncio
async def test_stream_run_events_uses_short_lived_db_sessions(monkeypatch) -> None:
    user_id = uuid4()
    run_id = uuid4()
    event_id = uuid4()
    opened_sessions: list[object] = []
    auth_sessions: list[object] = []
    poll_sessions: list[object] = []

    @asynccontextmanager
    async def fake_async_session():
        session = object()
        opened_sessions.append(session)
        yield session

    async def fake_get_chat_run_for_user(session, *, run_id, user_id):
        auth_sessions.append(session)
        return SimpleNamespace(id=run_id, user_id=user_id)

    async def fake_list_chat_run_events(session, *, run_id, after_seq, limit):
        poll_sessions.append(session)
        return [
            SimpleNamespace(
                id=event_id,
                run_id=run_id,
                seq=1,
                event_type="completed",
                payload={"ok": True},
                created_at=datetime(2026, 5, 13, tzinfo=timezone.utc),
            )
        ]

    monkeypatch.setattr(chat_runs, "get_async_session", fake_async_session)
    monkeypatch.setattr(chat_runs, "get_chat_run_for_user", fake_get_chat_run_for_user)
    monkeypatch.setattr(chat_runs, "list_chat_run_events", fake_list_chat_run_events)

    response = await chat_runs.stream_run_events(
        run_id=run_id,
        after_seq=0,
        current_user={"id": str(user_id)},
    )
    chunks: list[str] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)

    assert len(opened_sessions) == 2
    assert auth_sessions == [opened_sessions[0]]
    assert poll_sessions == [opened_sessions[1]]
    assert auth_sessions[0] is not poll_sessions[0]
    payload = json.loads(chunks[0].split("data: ", 1)[1])
    assert payload["event_type"] == "completed"
    assert payload["payload"] == {"ok": True}
