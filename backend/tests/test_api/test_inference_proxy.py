"""Tests for the OpenAI-compatible inference proxy.

Covers:
- 401 paths (missing + invalid bearer)
- 400 unknown model prefix
- 402 missing BYOK cred
- 501 only for Anthropic tools+streaming combo (P0.8: real implementation
  exists for all other paths)
- OpenAI: non-streaming + streaming happy paths
- Anthropic: non-streaming + streaming happy paths, model dispatch, cost
- Google Gemini: non-streaming + streaming happy paths, model dispatch, cost
- Mistral: non-streaming + streaming happy paths, model dispatch, cost
- GET /models filters by active BYOK credentials
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, AsyncIterator
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import inference_proxy as inference_proxy_api
from app.core.database import get_db


TEST_BP_ID = "22222222-2222-2222-2222-222222222222"


# ---------------------------------------------------------------------------
# Tiny scalar-result shim mirroring the existing test_engineering_compute_platform.
# ---------------------------------------------------------------------------


class _ScalarResult:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _RowsResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


def _fake_api_key_row(api_key_id: UUID | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=api_key_id or uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        revoked_at=None,
    )


def _fake_byok_row(provider: str = "openai") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        business_profile_id=UUID(TEST_BP_ID),
        provider=provider,
        status="active",
        encrypted_secret=f"enc::{provider}",
        created_at=datetime.now(timezone.utc),
    )


def _build_app(fake_db: Any) -> FastAPI:
    app = FastAPI()
    app.include_router(inference_proxy_api.router, prefix="/api/v1")

    async def _fake_db_dep() -> Any:
        yield fake_db

    app.dependency_overrides[get_db] = _fake_db_dep
    return app


def _stub_meter(monkeypatch) -> AsyncMock:
    """Replace the hybrie_meter dispatch with an AsyncMock so the test
    DB stub doesn't have to mimic the Autumn write path.
    """
    mock = AsyncMock(return_value=SimpleNamespace(failed=0, metered=1))
    monkeypatch.setattr(
        inference_proxy_api.hybrie_meter,
        "track_hybrie_batch",
        mock,
    )
    return mock


def _stub_decrypt(monkeypatch, plaintext: str = "sk-real-vendor-key") -> None:
    monkeypatch.setattr(
        inference_proxy_api,
        "decrypt_secret",
        lambda enc: plaintext,
    )


def _build_byok_fake_db(api_key_row: SimpleNamespace, byok_row: SimpleNamespace) -> AsyncMock:
    """Build a fake DB session for the happy-path flow:
    - SELECT api_keys      → api_key_row
    - SELECT licenses      → None (no license; quota guard takes free-tier path)
    - SELECT count(usage)  → 0 (free-tier: 0 of 50 used today)
    - SELECT byok_credentials → byok_row
    - UPDATE api_keys (last_used) → MagicMock
    - add/flush/commit → tracked via the side-effect setter.

    The quota guard's free-tier path is permissive at 0/50 used, and
    enforcement mode defaults to ``headers_only`` so the guard never
    raises in tests — it just inserts the two extra SELECTs.
    """
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    async def _fake_execute(stmt):
        sql = str(stmt).lower()
        if "update api_keys" in sql:
            return MagicMock()
        if "from licenses" in sql:
            return _ScalarResult(None)
        if "count(" in sql and "usage_events" in sql:
            return _ScalarResult(0)
        if "from api_keys" in sql:
            return _ScalarResult(api_key_row)
        if "from byok_credentials" in sql:
            return _ScalarResult(byok_row)
        # Fallback for any other selects; should not be hit in current
        # tests but keeps the helper forgiving.
        return _ScalarResult(None)

    fake_db.execute = _fake_execute
    return fake_db


# ===========================================================================
# Auth
# ===========================================================================


def test_chat_completions_rejects_missing_bearer():
    fake_db = AsyncMock()
    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401
    body = resp.json()
    assert body["error"]["type"] == "authentication_error"


def test_chat_completions_rejects_invalid_bearer(monkeypatch):
    fake_db = AsyncMock()
    # SELECT api_keys finds nothing.
    fake_db.execute = AsyncMock(return_value=_ScalarResult(None))
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "no-match",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_wrong"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401
    body = resp.json()
    assert "Invalid or revoked API key" in body["error"]["message"]


# ===========================================================================
# Routing — unknown model + missing BYOK
# ===========================================================================


def test_chat_completions_400_on_unknown_model_prefix(monkeypatch):
    fake_db = AsyncMock()
    api_key_row = _fake_api_key_row()

    async def _fake_execute(stmt):
        return _ScalarResult(api_key_row)

    fake_db.execute = _fake_execute
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={"model": "llama-99-ultra", "messages": []},
        )
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["type"] == "invalid_request_error"
    assert body["error"].get("code") == "unknown_model"


def test_chat_completions_402_when_no_byok_credential(monkeypatch):
    fake_db = AsyncMock()
    api_key_row = _fake_api_key_row()

    call_count = {"n": 0}

    async def _fake_execute(stmt):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return _ScalarResult(api_key_row)
        return _ScalarResult(None)

    fake_db.execute = _fake_execute
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 402, resp.text
    body = resp.json()
    assert body["error"]["type"] == "billing_required"
    assert "openai" in body["error"]["message"]


def test_chat_completions_501_for_anthropic_tools_plus_streaming(monkeypatch):
    """The one remaining 501 case: Anthropic + tools + streaming is not yet
    implemented (the rest of Anthropic is fully wired)."""
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="anthropic")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "claude-haiku-4.5",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "get_weather",
                            "description": "Look up weather",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
            },
        )
    assert resp.status_code == 501, resp.text
    body = resp.json()
    assert body["error"]["type"] == "server_error"
    assert "tools" in body["error"]["message"].lower()


# ===========================================================================
# Model dispatch — provider routing
# ===========================================================================


def test_derive_provider_dispatch():
    assert inference_proxy_api._derive_provider("gpt-4o-mini") == "openai"
    assert inference_proxy_api._derive_provider("o1-preview") == "openai"
    assert inference_proxy_api._derive_provider("claude-haiku-4.5") == "anthropic"
    assert inference_proxy_api._derive_provider("claude-opus-4") == "anthropic"
    assert inference_proxy_api._derive_provider("gemini-2.5-flash") == "google_gemini"
    assert inference_proxy_api._derive_provider("mistral-small-3.2") == "mistral"
    assert inference_proxy_api._derive_provider("codestral-2.5") == "mistral"
    assert inference_proxy_api._derive_provider("pixtral-large-2.5") == "mistral"
    assert inference_proxy_api._derive_provider("llama-99") is None


# ===========================================================================
# Cost computation — per provider
# ===========================================================================


def test_compute_cost_gbp_anthropic_haiku_known_tokens():
    """1000 input + 500 output on claude-haiku-4.5:
    cost_usd = (1000/1e6 * 0.80) + (500/1e6 * 4.00)
             = 0.0008 + 0.0020 = 0.0028 USD
    cost_gbp = 0.0028 * 0.79 = 0.002212 GBP
    """
    cost = inference_proxy_api._compute_cost_gbp(
        "anthropic", "claude-haiku-4.5", 1000, 500
    )
    expected = Decimal(str(round((0.0008 + 0.0020) * 0.79, 6)))
    assert cost == expected


def test_compute_cost_gbp_gemini_flash_known_tokens():
    """500 input + 1000 output on gemini-2.5-flash."""
    cost = inference_proxy_api._compute_cost_gbp(
        "google_gemini", "gemini-2.5-flash", 500, 1000
    )
    expected_usd = (500 / 1e6 * 0.075) + (1000 / 1e6 * 0.30)
    expected = Decimal(str(round(expected_usd * 0.79, 6)))
    assert cost == expected


def test_compute_cost_gbp_mistral_small_known_tokens():
    """2000 input + 100 output on mistral-small-3.2."""
    cost = inference_proxy_api._compute_cost_gbp(
        "mistral", "mistral-small-3.2", 2000, 100
    )
    expected_usd = (2000 / 1e6 * 0.20) + (100 / 1e6 * 0.60)
    expected = Decimal(str(round(expected_usd * 0.79, 6)))
    assert cost == expected


# ===========================================================================
# OpenAI — non-streaming happy path (existing test, retained)
# ===========================================================================


def test_chat_completions_non_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="openai")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    meter_mock = _stub_meter(monkeypatch)

    upstream_payload = {
        "id": "chatcmpl-test123",
        "object": "chat.completion",
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "hi back"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 1000,
            "completion_tokens": 500,
            "total_tokens": 1500,
        },
    }
    posted: dict[str, Any] = {}

    async def _fake_post(body, headers):
        posted["body"] = body
        posted["headers"] = headers
        return httpx.Response(200, json=upstream_payload)

    monkeypatch.setattr(inference_proxy_api, "_post_openai_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={
                "Authorization": "Bearer hyb_test",
                "Openai-Organization": "org-test",
            },
            json={
                "model": "gpt-4o-mini",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == "chatcmpl-test123"
    assert body["usage"]["prompt_tokens"] == 1000

    assert posted["headers"]["Authorization"] == "Bearer sk-real-vendor-key"
    assert posted["headers"].get("Openai-Organization") == "org-test"

    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "openai"
    assert usage_event.model == "gpt-4o-mini"
    assert int(usage_event.input_tokens) == 1000
    assert int(usage_event.output_tokens) == 500
    assert usage_event.request_id == "chatcmpl-test123"
    assert usage_event.status == "success"
    cost = float(usage_event.cost_gbp)
    assert 0.0003 < cost < 0.0004, f"unexpected cost_gbp {cost}"

    assert meter_mock.await_count == 1


# ===========================================================================
# OpenAI — streaming happy path (existing test, retained)
# ===========================================================================


def test_chat_completions_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="openai")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    chunks = [
        {"id": "chatcmpl-stream-1", "object": "chat.completion.chunk", "choices": [{"delta": {"content": "hi"}}]},
        {"id": "chatcmpl-stream-1", "object": "chat.completion.chunk", "choices": [{"delta": {"content": " back"}}]},
        {
            "id": "chatcmpl-stream-1",
            "object": "chat.completion.chunk",
            "choices": [],
            "usage": {"prompt_tokens": 200, "completion_tokens": 80, "total_tokens": 280},
        },
    ]
    captured_body: dict[str, Any] = {}

    async def _fake_stream(body: dict[str, Any], headers: dict[str, str]) -> AsyncIterator[tuple[bytes, Any]]:
        captured_body["body"] = dict(body)
        for chunk in chunks:
            line = f"data: {json.dumps(chunk)}"
            yield ((line + "\n\n").encode("utf-8"), inference_proxy_api._parse_sse_data_line(line))
        yield (b"\n", None)
        yield (b"data: [DONE]\n\n", None)

    monkeypatch.setattr(inference_proxy_api, "_stream_openai_chat", _fake_stream)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gpt-4o-mini",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200, resp.read().decode()
            assert "text/event-stream" in resp.headers.get("content-type", "")
            received = b"".join(resp.iter_raw())

    assert captured_body["body"]["stream_options"] == {"include_usage": True}
    assert b"chatcmpl-stream-1" in received
    assert b"[DONE]" in received

    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.model == "gpt-4o-mini"
    assert int(usage_event.input_tokens) == 200
    assert int(usage_event.output_tokens) == 80
    assert usage_event.request_id == "chatcmpl-stream-1"
    assert usage_event.status == "success"


# ===========================================================================
# Anthropic — non-streaming happy path
# ===========================================================================


def test_chat_completions_anthropic_non_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="anthropic")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch, "anthropic-sk-real")
    meter_mock = _stub_meter(monkeypatch)

    upstream_payload = {
        "id": "msg_01ABC",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": "hello from claude"}],
        "model": "claude-haiku-4.5",
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 1000,
            "output_tokens": 500,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }
    posted: dict[str, Any] = {}

    async def _fake_post(body, headers):
        posted["body"] = body
        posted["headers"] = headers
        return httpx.Response(200, json=upstream_payload)

    monkeypatch.setattr(inference_proxy_api, "_post_anthropic_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "claude-haiku-4.5",
                "messages": [
                    {"role": "system", "content": "you are concise"},
                    {"role": "user", "content": "hi"},
                ],
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # OpenAI-shape response
    assert body["id"] == "chatcmpl-msg_01ABC"
    assert body["object"] == "chat.completion"
    assert body["model"] == "claude-haiku-4.5"
    assert body["choices"][0]["message"]["content"] == "hello from claude"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"]["prompt_tokens"] == 1000
    assert body["usage"]["completion_tokens"] == 500
    assert body["usage"]["total_tokens"] == 1500

    # Outbound: Anthropic auth header shape, system extracted to top-level
    assert posted["headers"]["x-api-key"] == "anthropic-sk-real"
    assert posted["headers"]["anthropic-version"] == "2023-06-01"
    assert posted["body"]["system"] == "you are concise"
    assert posted["body"]["max_tokens"] == inference_proxy_api.ANTHROPIC_DEFAULT_MAX_TOKENS
    assert posted["body"]["messages"] == [{"role": "user", "content": "hi"}]

    # Usage event
    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "anthropic"
    assert usage_event.model == "claude-haiku-4.5"
    assert int(usage_event.input_tokens) == 1000
    assert int(usage_event.output_tokens) == 500
    assert usage_event.status == "success"

    # Cost: 1000 input * 0.80/M + 500 output * 4.00/M = 0.0028 USD
    # → 0.0028 * 0.79 = 0.002212 GBP
    expected = Decimal(str(round((0.0008 + 0.0020) * 0.79, 6)))
    assert usage_event.cost_gbp == expected

    assert meter_mock.await_count == 1


# ===========================================================================
# Anthropic — streaming happy path
# ===========================================================================


def test_chat_completions_anthropic_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="anthropic")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_streamed",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-haiku-4.5",
                    "content": [],
                    "stop_reason": None,
                    "usage": {"input_tokens": 42, "output_tokens": 0},
                },
            },
        ),
        ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
        (
            "content_block_delta",
            {"index": 0, "delta": {"type": "text_delta", "text": "hello "}},
        ),
        (
            "content_block_delta",
            {"index": 0, "delta": {"type": "text_delta", "text": "world"}},
        ),
        ("content_block_stop", {"index": 0}),
        (
            "message_delta",
            {
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": 17},
            },
        ),
        ("message_stop", {}),
    ]

    async def _fake_stream(body, headers):
        for name, data in events:
            yield (name, data)

    monkeypatch.setattr(inference_proxy_api, "_stream_anthropic_raw", _fake_stream)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "claude-haiku-4.5",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200, resp.read().decode()
            assert "text/event-stream" in resp.headers.get("content-type", "")
            received = b"".join(resp.iter_raw()).decode("utf-8")

    # Customer sees OpenAI-shape chunks
    assert "chatcmpl-" in received
    assert "chat.completion.chunk" in received
    assert "hello " in received
    assert "world" in received
    assert "[DONE]" in received
    # Usage chunk should be present (Anthropic always emits final usage)
    assert "prompt_tokens" in received

    # Usage event written
    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "anthropic"
    assert usage_event.model == "claude-haiku-4.5"
    assert int(usage_event.input_tokens) == 42
    assert int(usage_event.output_tokens) == 17
    assert usage_event.status == "success"
    assert usage_event.request_id.startswith("chatcmpl-")


# ===========================================================================
# Anthropic — model dispatch routes to anthropic handler
# ===========================================================================


def test_anthropic_model_dispatches_to_anthropic_handler(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="anthropic")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    fake_db.add.side_effect = lambda row: None

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    posted: dict[str, Any] = {}

    async def _fake_post(body, headers):
        posted["called"] = True
        posted["body"] = body
        return httpx.Response(
            200,
            json={
                "id": "msg_x",
                "content": [{"type": "text", "text": "ok"}],
                "model": "claude-sonnet-4.5",
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    monkeypatch.setattr(inference_proxy_api, "_post_anthropic_chat", _fake_post)

    # Sentinel: ensure the OpenAI handler is never called.
    async def _should_not_call(*args, **kwargs):
        raise AssertionError("OpenAI handler called for claude model")

    monkeypatch.setattr(inference_proxy_api, "_post_openai_chat", _should_not_call)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "claude-sonnet-4.5",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    assert posted.get("called") is True
    assert posted["body"]["model"] == "claude-sonnet-4.5"


# ===========================================================================
# Google Gemini — non-streaming happy path
# ===========================================================================


def test_chat_completions_gemini_non_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="google_gemini")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch, "gemini-real-key")
    meter_mock = _stub_meter(monkeypatch)

    upstream_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": "hello "}, {"text": "from gemini"}],
                    "role": "model",
                },
                "finishReason": "STOP",
                "index": 0,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 12,
            "candidatesTokenCount": 8,
            "totalTokenCount": 20,
        },
        "modelVersion": "gemini-2.5-flash",
    }
    posted: dict[str, Any] = {}

    async def _fake_post(*, url, body, headers):
        posted["url"] = url
        posted["body"] = body
        posted["headers"] = headers
        return httpx.Response(200, json=upstream_payload)

    monkeypatch.setattr(inference_proxy_api, "_post_gemini_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gemini-2.5-flash",
                "messages": [
                    {"role": "system", "content": "you are gemini"},
                    {"role": "user", "content": "hi"},
                ],
                "temperature": 0.7,
                "max_tokens": 1024,
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # OpenAI-shape response
    assert body["id"].startswith("chatcmpl-")
    assert body["object"] == "chat.completion"
    assert body["model"] == "gemini-2.5-flash"
    assert body["choices"][0]["message"]["content"] == "hello from gemini"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"]["prompt_tokens"] == 12
    assert body["usage"]["completion_tokens"] == 8
    assert body["usage"]["total_tokens"] == 20

    # Outbound: URL contains ?key= but never logged anywhere
    assert "key=gemini-real-key" in posted["url"]
    assert "generateContent" in posted["url"]
    # Gemini auth is in URL only — no Authorization header.
    assert "Authorization" not in posted["headers"]
    # System extracted, generationConfig populated
    assert posted["body"]["systemInstruction"]["parts"][0]["text"] == "you are gemini"
    assert posted["body"]["generationConfig"]["temperature"] == 0.7
    assert posted["body"]["generationConfig"]["maxOutputTokens"] == 1024
    assert posted["body"]["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]

    # Usage event
    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "google_gemini"
    assert usage_event.model == "gemini-2.5-flash"
    assert int(usage_event.input_tokens) == 12
    assert int(usage_event.output_tokens) == 8
    assert usage_event.status == "success"

    assert meter_mock.await_count == 1


def test_chat_completions_gemini_http_error_does_not_leak_key(monkeypatch, caplog):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="google_gemini")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch, "gemini-real-key")
    _stub_meter(monkeypatch)

    async def _fake_post(*, url, body, headers):
        request = httpx.Request("POST", url)
        raise httpx.ConnectError(f"boom contacting {url}", request=request)

    monkeypatch.setattr(inference_proxy_api, "_post_gemini_chat", _fake_post)
    caplog.set_level(logging.WARNING, logger="app.api.v1.inference_proxy")

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gemini-2.5-flash",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 502, resp.text
    body = resp.json()
    assert body["error"]["type"] == "upstream_error"
    assert "gemini-real-key" not in body["error"]["message"]
    assert "?key=" not in body["error"]["message"]
    assert "gemini-real-key" not in caplog.text
    assert "?key=" not in caplog.text


# ===========================================================================
# Google Gemini — streaming happy path
# ===========================================================================


def test_chat_completions_gemini_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="google_gemini")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    chunks: list[dict[str, Any]] = [
        {
            "candidates": [
                {
                    "content": {"parts": [{"text": "hi "}], "role": "model"},
                    "finishReason": None,
                    "index": 0,
                }
            ],
            "modelVersion": "gemini-2.5-flash",
        },
        {
            "candidates": [
                {
                    "content": {"parts": [{"text": "there"}], "role": "model"},
                    "finishReason": None,
                    "index": 0,
                }
            ],
            "modelVersion": "gemini-2.5-flash",
        },
        {
            "candidates": [
                {
                    "content": {"parts": [], "role": "model"},
                    "finishReason": "STOP",
                    "index": 0,
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 7,
                "candidatesTokenCount": 4,
                "totalTokenCount": 11,
            },
            "modelVersion": "gemini-2.5-flash",
        },
    ]

    async def _fake_stream(*, url, body, headers):
        for chunk in chunks:
            yield chunk

    monkeypatch.setattr(inference_proxy_api, "_stream_gemini_raw", _fake_stream)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gemini-2.5-flash",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200, resp.read().decode()
            assert "text/event-stream" in resp.headers.get("content-type", "")
            received = b"".join(resp.iter_raw()).decode("utf-8")

    assert "chatcmpl-" in received
    assert "chat.completion.chunk" in received
    assert "hi " in received
    assert "there" in received
    assert "[DONE]" in received
    assert "prompt_tokens" in received

    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "google_gemini"
    assert usage_event.model == "gemini-2.5-flash"
    assert int(usage_event.input_tokens) == 7
    assert int(usage_event.output_tokens) == 4
    assert usage_event.status == "success"


# ===========================================================================
# Google Gemini — model dispatch
# ===========================================================================


def test_gemini_model_dispatches_to_gemini_handler(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="google_gemini")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    fake_db.add.side_effect = lambda row: None

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    posted: dict[str, Any] = {}

    async def _fake_post(*, url, body, headers):
        posted["called"] = True
        posted["url"] = url
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "ok"}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 1,
                    "candidatesTokenCount": 1,
                    "totalTokenCount": 2,
                },
                "modelVersion": "gemini-2.5-pro",
            },
        )

    monkeypatch.setattr(inference_proxy_api, "_post_gemini_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "gemini-2.5-pro",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    assert posted.get("called") is True
    assert "gemini-2.5-pro" in posted["url"]


# ===========================================================================
# Mistral — non-streaming happy path
# ===========================================================================


def test_chat_completions_mistral_non_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="mistral")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch, "mistral-sk-real")
    meter_mock = _stub_meter(monkeypatch)

    upstream_payload = {
        "id": "cmpl-mistral-1",
        "object": "chat.completion",
        "model": "mistral-small-3.2",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "hello"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 2000,
            "completion_tokens": 100,
            "total_tokens": 2100,
        },
    }
    posted: dict[str, Any] = {}

    async def _fake_post(body, headers):
        posted["body"] = body
        posted["headers"] = headers
        return httpx.Response(200, json=upstream_payload)

    monkeypatch.setattr(inference_proxy_api, "_post_mistral_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "mistral-small-3.2",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == "cmpl-mistral-1"
    assert body["usage"]["prompt_tokens"] == 2000

    # Outbound: bearer auth header
    assert posted["headers"]["Authorization"] == "Bearer mistral-sk-real"
    # Passthrough — body unchanged
    assert posted["body"]["model"] == "mistral-small-3.2"

    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "mistral"
    assert usage_event.model == "mistral-small-3.2"
    assert int(usage_event.input_tokens) == 2000
    assert int(usage_event.output_tokens) == 100
    assert usage_event.request_id == "cmpl-mistral-1"
    assert usage_event.status == "success"

    # Cost: 2000 input * 0.20/M + 100 output * 0.60/M
    expected_usd = (2000 / 1e6 * 0.20) + (100 / 1e6 * 0.60)
    expected = Decimal(str(round(expected_usd * 0.79, 6)))
    assert usage_event.cost_gbp == expected

    assert meter_mock.await_count == 1


# ===========================================================================
# Mistral — streaming happy path
# ===========================================================================


def test_chat_completions_mistral_streaming_happy_path(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="mistral")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    chunks = [
        {"id": "cmpl-mistral-stream", "object": "chat.completion.chunk", "choices": [{"delta": {"content": "hi"}}]},
        {"id": "cmpl-mistral-stream", "object": "chat.completion.chunk", "choices": [{"delta": {"content": " back"}}]},
        {
            "id": "cmpl-mistral-stream",
            "object": "chat.completion.chunk",
            "choices": [],
            "usage": {"prompt_tokens": 300, "completion_tokens": 90, "total_tokens": 390},
        },
    ]
    captured_body: dict[str, Any] = {}

    async def _fake_stream(body, headers):
        captured_body["body"] = dict(body)
        for chunk in chunks:
            line = f"data: {json.dumps(chunk)}"
            yield ((line + "\n\n").encode("utf-8"), inference_proxy_api._parse_sse_data_line(line))
        yield (b"\n", None)
        yield (b"data: [DONE]\n\n", None)

    monkeypatch.setattr(inference_proxy_api, "_stream_mistral_chat", _fake_stream)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "mistral-small-3.2",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        ) as resp:
            assert resp.status_code == 200, resp.read().decode()
            assert "text/event-stream" in resp.headers.get("content-type", "")
            received = b"".join(resp.iter_raw())

    # include_usage was injected
    assert captured_body["body"]["stream_options"] == {"include_usage": True}
    # Mistral SSE is passthrough — id appears verbatim
    assert b"cmpl-mistral-stream" in received
    assert b"[DONE]" in received

    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "mistral"
    assert usage_event.model == "mistral-small-3.2"
    assert int(usage_event.input_tokens) == 300
    assert int(usage_event.output_tokens) == 90
    assert usage_event.request_id == "cmpl-mistral-stream"
    assert usage_event.status == "success"


# ===========================================================================
# Mistral — model dispatch (also covers codestral-* and pixtral-*)
# ===========================================================================


def test_mistral_model_dispatches_to_mistral_handler(monkeypatch):
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="mistral")
    fake_db = _build_byok_fake_db(api_key_row, byok_row)
    fake_db.add.side_effect = lambda row: None

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    posted: dict[str, Any] = {}

    async def _fake_post(body, headers):
        posted["called"] = True
        posted["body"] = body
        return httpx.Response(
            200,
            json={
                "id": "cmpl-test",
                "object": "chat.completion",
                "model": "codestral-2.5",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    monkeypatch.setattr(inference_proxy_api, "_post_mistral_chat", _fake_post)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={
                "model": "codestral-2.5",
                "messages": [{"role": "user", "content": "code"}],
            },
        )

    assert resp.status_code == 200, resp.text
    assert posted.get("called") is True
    assert posted["body"]["model"] == "codestral-2.5"


# ===========================================================================
# GET /models
# ===========================================================================


def test_list_models_filters_by_active_byok_creds(monkeypatch):
    fake_db = AsyncMock()
    api_key_row = _fake_api_key_row()

    select_count = {"n": 0}

    async def _fake_execute(stmt):
        select_count["n"] += 1
        if select_count["n"] == 1:
            return _ScalarResult(api_key_row)
        # Only openai is active.
        return _RowsResult([("openai",)])

    fake_db.execute = _fake_execute
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/inference/models",
            headers={"Authorization": "Bearer hyb_test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["object"] == "list"
    ids = {m["id"] for m in body["data"]}
    assert "gpt-4o" in ids
    assert "gpt-4o-mini" in ids
    assert "o1" in ids
    # No Anthropic/Gemini/Mistral models — only openai is active.
    assert not any(m["id"].startswith("claude-") for m in body["data"])
    assert not any(m["id"].startswith("gemini-") for m in body["data"])
    assert not any(m["id"].startswith("mistral-") for m in body["data"])
    assert all(m["owned_by"] == "openai" for m in body["data"])


def test_list_models_includes_multiple_active_providers(monkeypatch):
    fake_db = AsyncMock()
    api_key_row = _fake_api_key_row()

    select_count = {"n": 0}

    async def _fake_execute(stmt):
        select_count["n"] += 1
        if select_count["n"] == 1:
            return _ScalarResult(api_key_row)
        return _RowsResult([("openai",), ("anthropic",), ("mistral",)])

    fake_db.execute = _fake_execute
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/inference/models",
            headers={"Authorization": "Bearer hyb_test"},
        )

    assert resp.status_code == 200
    body = resp.json()
    ids = {m["id"] for m in body["data"]}
    assert "gpt-4o-mini" in ids
    assert "claude-haiku-4.5" in ids
    assert "mistral-small-3.2" in ids
    # Gemini is not active → no Gemini models.
    assert "gemini-2.5-flash" not in ids
