from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.chat_run_service import ChatRunStreamIdleTimeout, _iter_streaming_response, _reap_stale_chat_runs


class _SlowResponse:
    def __init__(self, delay_seconds: float) -> None:
        self.body_iterator = self._iterate(delay_seconds)

    async def _iterate(self, delay_seconds: float):
        await asyncio.sleep(delay_seconds)
        yield b"data: {\"type\":\"done\"}\n\n"


@pytest.mark.asyncio
async def test_iter_streaming_response_raises_when_stream_stalls() -> None:
    response = _SlowResponse(delay_seconds=0.05)

    with pytest.raises(ChatRunStreamIdleTimeout):
        async for _ in _iter_streaming_response(response, idle_timeout_seconds=0.001):
            pass


@pytest.mark.asyncio
async def test_reap_stale_chat_runs_cancels_queued_and_fails_running() -> None:
    stale_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    queued = MagicMock()
    queued.id = uuid4()
    queued.status = "queued"
    queued.updated_at = stale_at
    running = MagicMock()
    running.id = uuid4()
    running.status = "running"
    running.updated_at = stale_at

    scalars = MagicMock()
    scalars.all = MagicMock(return_value=[queued, running])
    result = MagicMock()
    result.scalars = MagicMock(return_value=scalars)

    fake_db = AsyncMock()
    fake_db.execute = AsyncMock(return_value=result)
    fake_db.scalar = AsyncMock(return_value=0)
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()

    reaped = await _reap_stale_chat_runs(fake_db, internal_session_key="user:chat-stale")

    assert reaped == 2
    assert queued.status == "cancelled"
    assert queued.error_message == "Queued chat run expired before execution."
    assert running.status == "failed"
    assert running.error_message == "Chat run stalled without stream activity."
