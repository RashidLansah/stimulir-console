"""Pin the two-layer stream timeout contract for the coding-runtime SSE client.

Background:
    The Pi-via-Agent-OS pipeline can stall in two distinct shapes:

      1. Total wall-clock blown (`httpx.Timeout` catches this).
      2. Socket open, bytes stop flowing (`httpx.Timeout` MISSES this — the
         transport considers the connection healthy and the iterator just
         never yields a next line).

    The second shape produces our "Pi completed the Agent OS turn without
    visible output" failure mode. Without an idle-gap timeout, we wait for
    the outer total (~15 min) before surfacing anything to the user.

    Borrowing tradewatch's pattern: wrap each ``__anext__`` with
    ``asyncio.wait_for(..., timeout=idle_seconds)``. Catches stalls in
    ~60s and raises a clear ``CodingRuntimeClientError`` so the
    orchestrator's existing except branch surfaces it as a stream-failure
    event.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any
from unittest.mock import patch

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services.coding_runtime_client import (  # noqa: E402
    CodingRuntimeClient,
    CodingRuntimeClientError,
)


class _StallingLineStream:
    """Async-iterable that yields a couple of lines then stalls forever.

    Mirrors the failure shape: socket open, bytes-then-silence. ``__anext__``
    sleeps past the test's idle threshold so the wrapper's ``wait_for`` is
    the only thing that can break the iteration.
    """

    def __init__(self, lines_before_stall: list[str], stall_seconds: float = 10.0) -> None:
        self._iter = iter(lines_before_stall)
        self._stall_seconds = stall_seconds

    def __aiter__(self) -> "_StallingLineStream":
        return self

    async def __anext__(self) -> str:
        try:
            return next(self._iter)
        except StopIteration:
            # Sleep past any plausible idle timeout the test will set.
            await asyncio.sleep(self._stall_seconds)
            raise StopAsyncIteration


class _StreamResponse:
    """Minimal stand-in for ``httpx.Response`` that the SSE iterator
    consumes. Only ``status_code`` + ``aiter_lines()`` are touched."""

    def __init__(self, lines: list[str], status_code: int = 200, stall_seconds: float = 10.0) -> None:
        self.status_code = status_code
        self._stream = _StallingLineStream(lines, stall_seconds=stall_seconds)

    def aiter_lines(self) -> _StallingLineStream:
        return self._stream

    async def aread(self) -> bytes:
        return b""


class _FakeStreamCtx:
    def __init__(self, response: _StreamResponse) -> None:
        self._response = response

    async def __aenter__(self) -> _StreamResponse:
        return self._response

    async def __aexit__(self, *_args: Any) -> None:
        return None


class _FakeAsyncClient:
    """Stand-in for ``httpx.AsyncClient`` whose ``stream`` returns the
    fake response. The real client's connection / TCP behaviour is
    irrelevant — we exercise the iterator wrapper, not httpx."""

    def __init__(self, response: _StreamResponse) -> None:
        self._response = response

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, *_args: Any) -> None:
        return None

    def stream(self, *_args: Any, **_kwargs: Any) -> _FakeStreamCtx:
        return _FakeStreamCtx(self._response)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idle_timeout_raises_when_stream_stops_emitting():
    """Two lines arrive, then the stream sits idle. The idle guard must
    raise after ~0.2s (test threshold) — not wait for the outer total."""
    client = CodingRuntimeClient(base_url="http://test-runtime.local")
    response = _StreamResponse(
        lines=[
            'data: {"type":"session.started"}',
            'data: {"type":"turn.started"}',
        ],
        stall_seconds=5.0,
    )

    with patch("httpx.AsyncClient", return_value=_FakeAsyncClient(response)):
        events: list[Any] = []
        with pytest.raises(CodingRuntimeClientError) as excinfo:
            async for event in client.stream_events(
                "sess-stall",
                idle_timeout_seconds=0.2,
            ):
                events.append(event)

        # The two pre-stall events made it through.
        assert len(events) == 2
        # The error message names the failure mode so the orchestrator's
        # surface text is informative, not generic.
        msg = str(excinfo.value).lower()
        assert "idle" in msg
        assert "0s" in msg or "0.0s" in msg or "0.2s" in msg.replace("  ", " ")
        assert "sess-stall" in str(excinfo.value)


@pytest.mark.asyncio
async def test_idle_timeout_off_when_set_to_zero():
    """idle_timeout_seconds=0 disables the guard (legacy behaviour).
    With no guard, a stall would hang — so we shorten the stall and
    just verify the loop yields pre-stall events then exits cleanly
    when StopAsyncIteration arrives."""
    client = CodingRuntimeClient(base_url="http://test-runtime.local")
    response = _StreamResponse(
        lines=[
            'data: {"type":"session.started"}',
        ],
        # Short stall — when idle guard is OFF, StopAsyncIteration fires
        # after the sleep and the iterator exits cleanly.
        stall_seconds=0.05,
    )

    with patch("httpx.AsyncClient", return_value=_FakeAsyncClient(response)):
        events: list[Any] = []
        async for event in client.stream_events(
            "sess-no-guard",
            idle_timeout_seconds=0,
        ):
            events.append(event)

        # The pre-stall event came through; no error raised.
        assert len(events) == 1
        assert events[0]["type"] == "session.started"


@pytest.mark.asyncio
async def test_idle_timeout_defaults_to_60_when_settings_missing():
    """When ``CODE_RUNTIME_STREAM_IDLE_SECONDS`` is unset, the resolver
    falls back to 60s. Pins the safe default so a future config-schema
    refactor that drops the field still gets a working guard."""
    client = CodingRuntimeClient(base_url="http://test-runtime.local")
    assert client._resolve_idle_timeout(None) == 60.0


@pytest.mark.asyncio
async def test_idle_timeout_caller_override_wins_over_settings():
    """Caller-provided override takes precedence over the ambient setting."""
    client = CodingRuntimeClient(base_url="http://test-runtime.local")
    # Even if settings says 60, an explicit caller override wins.
    assert client._resolve_idle_timeout(2.5) == 2.5
    # Including the "disable" override.
    assert client._resolve_idle_timeout(0) == 0.0


@pytest.mark.asyncio
async def test_stream_completes_normally_when_data_keeps_flowing():
    """Smoke: with no stall, the iterator yields every event and exits."""
    client = CodingRuntimeClient(base_url="http://test-runtime.local")
    response = _StreamResponse(
        lines=[
            'data: {"type":"session.started"}',
            'data: {"type":"item.delta","data":{"delta":"hello"}}',
            'data: {"type":"turn.ended"}',
        ],
        stall_seconds=0.01,
    )

    with patch("httpx.AsyncClient", return_value=_FakeAsyncClient(response)):
        events: list[Any] = []
        async for event in client.stream_events(
            "sess-normal",
            idle_timeout_seconds=1.0,
        ):
            events.append(event)

        types = [e["type"] for e in events]
        assert types == ["session.started", "item.delta", "turn.ended"]
