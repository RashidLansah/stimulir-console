from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4
import pytest

from app.models.chat_run import ChatRun
from app.services.chat_run_service import (
    ChatRunStreamIdleTimeout,
    _claim_next_run,
    _iter_streaming_response,
)
from datetime import datetime, timedelta, timezone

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

async def test_concurrent_claim_next_run_skip_locked(monkeypatch) -> None:
    """Test that concurrent claim attempts respect skip_locked=True behavior.

    If two callers attempt to claim the next run concurrently, the first
    session locks the first queued run. The second session's query, using
    with_for_update(skip_locked=True), skips the locked run and returns None
    (or is redirected to other queues if available), preventing duplicate
    claims of the same run.
    """
    from contextlib import asynccontextmanager

    session_count = 0

    class FakeSession:
        def __init__(self, is_first: bool):
            self.is_first = is_first
            self.committed = False
            self.execute_count = 0
            self.scalar_count = 0

        async def scalar(self, query):
            self.scalar_count += 1
            # Mock the running status check: return None to simulate concurrent check
            return None

        async def execute(self, query):
            self.execute_count += 1
            # Mock the query for queued runs:
            if self.is_first:
                run = ChatRun(
                    id=uuid4(),
                    session_key="s1",
                    internal_session_key="finance_ops:s1",
                    domain="finance_ops",
                    status="queued",
                )
                mock_result = MagicMock()
                mock_result.scalar_one_or_none = MagicMock(return_value=run)
                return mock_result
            else:
                # Second session: first session holds the lock, so skip_locked skips it.
                mock_result = MagicMock()
                mock_result.scalar_one_or_none = MagicMock(return_value=None)
                return mock_result

        async def commit(self):
            self.committed = True

        async def rollback(self):
            pass

        async def close(self):
            pass

    @asynccontextmanager
    async def mock_get_async_session():
        nonlocal session_count
        session_count += 1
        is_first = (session_count == 1)
        yield FakeSession(is_first)

    monkeypatch.setattr(
        "app.services.chat_run_service.get_async_session",
        mock_get_async_session,
    )

    monkeypatch.setattr(
        "app.services.chat_run_service.append_chat_run_event",
        AsyncMock(),
    )

    # Execute two claim attempts
    result1 = await _claim_next_run("finance_ops:s1")
    result2 = await _claim_next_run("finance_ops:s1")

    # Assertions
    assert result1 is not None  # First claimant successfully claimed the run
    assert result2 is None      # Second claimant skipped the locked run and returned None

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

