"""Tests for ``app.services.hybrie_inference_client``.

The client is a thin HTTP shim over HybrIE's OpenAI-compatible
``/v1/chat/completions`` endpoint. Tests inject an ``httpx.MockTransport``
so we exercise the real httpx code-path without a network round-trip.

Coverage:

- Happy path: request shape carries model/messages/max_tokens/temperature
  + parses the OpenAI-shape response into ``HybrieCompletionResult``.
- ``stream=True`` raises ``HybrieStreamingUnsupported`` before any HTTP.
- Upstream 5xx → ``HybrieInferenceError`` with status_code preserved.
- Upstream 4xx → ``HybrieInferenceError`` with status_code preserved.
- Connection-refused → ``HybrieInferenceError`` (STUB_MODE branch).
- Auth header carries the configured api_key.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services.hybrie_inference_client import (  # noqa: E402
    HybrieCompletionResult,
    HybrieInferenceClient,
    HybrieInferenceError,
    HybrieStreamingUnsupported,
)


def _build_client(handler) -> HybrieInferenceClient:
    """Build a client wired to a single MockTransport handler.

    Passing a single explicit base_url short-circuits the candidate
    walk so tests exercise the success/failure path deterministically.
    """
    return HybrieInferenceClient(
        base_url="http://testserver",
        api_key="hybrie-test-key",
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.asyncio
async def test_complete_sends_expected_payload_and_parses_response():
    captured: dict[str, Any] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/chat/completions"
        # Auth header must carry the configured api_key
        assert request.headers["Authorization"] == "Bearer hybrie-test-key"
        # Request id forwarded for tracing
        assert request.headers["X-Stimulir-Request-Id"] == "req-abc"
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-mi-1",
                "object": "chat.completion",
                "model": "hybrie-mid",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "hi from hybrie"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 34, "total_tokens": 46},
            },
        )

    client = _build_client(handler)
    result = await client.complete(
        model="hybrie-mid",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=512,
        temperature=0.4,
        stream=False,
        request_id="req-abc",
    )

    assert isinstance(result, HybrieCompletionResult)
    assert result.response_id == "chatcmpl-mi-1"
    assert result.content == "hi from hybrie"
    assert result.input_tokens == 12
    assert result.output_tokens == 34
    assert result.finish_reason == "stop"
    assert result.latency_ms >= 0

    body = captured["body"]
    assert body["model"] == "hybrie-mid"
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 512
    assert body["temperature"] == 0.4
    assert body["stream"] is False


@pytest.mark.asyncio
async def test_complete_handles_list_content_message():
    """HybrIE may return ``content`` as a list of {type, text} parts —
    we concat into a single string for OpenAI shape compatibility.
    """

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-mi-2",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "text", "text": "part one. "},
                                {"type": "text", "text": "part two."},
                            ],
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 5},
            },
        )

    client = _build_client(handler)
    result = await client.complete(
        model="hybrie-small",
        messages=[{"role": "user", "content": "x"}],
        request_id="req-list",
    )
    assert result.content == "part one. part two."


@pytest.mark.asyncio
async def test_complete_stream_true_raises_streaming_unsupported():
    """Streaming entry point on ``complete()`` is a defensive raise — the
    caller should use ``stream()``, which itself raises (for now).
    """

    async def handler(request: httpx.Request) -> httpx.Response:
        # We should never get here on stream=True
        pytest.fail("MockTransport should not be hit when stream=True is rejected")

    client = _build_client(handler)
    with pytest.raises(HybrieStreamingUnsupported):
        await client.complete(
            model="hybrie-mid",
            messages=[{"role": "user", "content": "x"}],
            stream=True,
            request_id="req-stream",
        )


@pytest.mark.asyncio
async def test_complete_5xx_raises_inference_error_with_status_code():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"error": {"message": "engine overloaded"}},
        )

    client = _build_client(handler)
    with pytest.raises(HybrieInferenceError) as ei:
        await client.complete(
            model="hybrie-mid",
            messages=[{"role": "user", "content": "x"}],
            request_id="req-5xx",
        )
    assert ei.value.status_code == 503
    assert "overloaded" in str(ei.value).lower() or "503" in str(ei.value)


@pytest.mark.asyncio
async def test_complete_4xx_raises_inference_error_with_status_code():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "bad model"}},
        )

    client = _build_client(handler)
    with pytest.raises(HybrieInferenceError) as ei:
        await client.complete(
            model="unknown",
            messages=[{"role": "user", "content": "x"}],
            request_id="req-4xx",
        )
    assert ei.value.status_code == 400


@pytest.mark.asyncio
async def test_complete_connect_refused_raises_inference_error_stub_mode():
    """When all base-URL candidates refuse the connection, the client
    surfaces a ``HybrieInferenceError`` so the proxy can return 502 +
    persist an error usage_event. This is the STUB_MODE branch."""

    async def handler(request: httpx.Request) -> httpx.Response:
        # MockTransport raising ConnectError → exercises the candidate
        # loop's fallthrough.
        raise httpx.ConnectError("connection refused (test stub)")

    client = _build_client(handler)
    with pytest.raises(HybrieInferenceError) as ei:
        await client.complete(
            model="hybrie-mid",
            messages=[{"role": "user", "content": "x"}],
            request_id="req-refused",
        )
    # No status_code on connection failures.
    assert ei.value.status_code is None
    assert "STUB_MODE" in str(ei.value) or "unreachable" in str(ei.value)


@pytest.mark.asyncio
async def test_stream_raises_streaming_unsupported():
    """Streaming entrypoint is wired but raises until the engine ships
    a streaming surface; the proxy returns 501 on this path."""

    async def handler(request: httpx.Request) -> httpx.Response:
        pytest.fail("stream() should raise before opening a transport")

    client = _build_client(handler)
    with pytest.raises(HybrieStreamingUnsupported):
        async for _ in client.stream(
            model="hybrie-mid",
            messages=[{"role": "user", "content": "x"}],
            request_id="req-stream-2",
        ):
            pytest.fail("no chunks expected")


@pytest.mark.asyncio
async def test_complete_omits_optional_params_when_none():
    """``max_tokens`` and ``temperature`` must not leak into the body
    when callers pass None — HybrIE defaults differ from vendor defaults
    and we don't want to override them silently.
    """
    captured: dict[str, Any] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "x",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": ""},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0},
            },
        )

    client = _build_client(handler)
    await client.complete(
        model="hybrie-mid",
        messages=[{"role": "user", "content": "x"}],
        request_id="req-opt",
    )
    body = captured["body"]
    assert "max_tokens" not in body
    assert "temperature" not in body
    assert body["stream"] is False
