from __future__ import annotations

import asyncio

import pytest

from app.services.chat_run_service import ChatRunStreamIdleTimeout, _iter_streaming_response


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
