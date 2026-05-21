"""Tests for the OpenAI-compatible inference proxy (P0.7).

Covers:
- 401 paths (missing + invalid bearer)
- 400 unknown model prefix
- 402 missing BYOK cred
- 501 Anthropic / Gemini / Mistral (P0.8)
- Non-streaming OpenAI happy path — proxy writes a usage_event with the
  reported tokens + computed cost
- Streaming OpenAI happy path — proxy returns text/event-stream and
  writes a usage_event after the stream ends
- GET /models filters by active BYOK credentials
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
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


# ===========================================================================
# Auth
# ===========================================================================


def test_chat_completions_rejects_missing_bearer():
    fake_db = AsyncMock()
    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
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
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_wrong"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 401
    body = resp.json()
    assert "Invalid or revoked API key" in body["error"]["message"]


# ===========================================================================
# Routing — unknown model + missing BYOK + unsupported provider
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
            "/api/v1/inference/v1/chat/completions",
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
            # First call: SELECT api_keys
            return _ScalarResult(api_key_row)
        # Second call: SELECT byok_credentials — none active.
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
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={"model": "gpt-4o-mini", "messages": []},
        )
    assert resp.status_code == 402, resp.text
    body = resp.json()
    assert body["error"]["type"] == "billing_required"
    assert "openai" in body["error"]["message"]


def test_chat_completions_501_for_anthropic_provider(monkeypatch):
    """Anthropic models pass the BYOK lookup (operator-visible) but the
    proxy returns 501 because the connector isn't implemented in P0.7."""
    fake_db = AsyncMock()
    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="anthropic")

    call_count = {"n": 0}

    async def _fake_execute(stmt):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return _ScalarResult(api_key_row)
        return _ScalarResult(byok_row)

    fake_db.execute = _fake_execute
    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )

    app = _build_app(fake_db)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/inference/v1/chat/completions",
            headers={"Authorization": "Bearer hyb_test"},
            json={"model": "claude-3-opus", "messages": []},
        )
    assert resp.status_code == 501, resp.text
    body = resp.json()
    assert body["error"]["type"] == "server_error"
    assert "anthropic" in body["error"]["message"]
    assert "P0.8" in body["error"]["message"]


# ===========================================================================
# Non-streaming happy path
# ===========================================================================


def test_chat_completions_non_streaming_happy_path(monkeypatch):
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="openai")

    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    select_count = {"n": 0}

    async def _fake_execute(stmt):
        sql = str(stmt).lower()
        if "update api_keys" in sql:
            return MagicMock()
        select_count["n"] += 1
        if select_count["n"] == 1:
            return _ScalarResult(api_key_row)
        return _ScalarResult(byok_row)

    fake_db.execute = _fake_execute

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
            "/api/v1/inference/v1/chat/completions",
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

    # Outbound: decrypted secret as bearer, org passthrough preserved.
    assert posted["headers"]["Authorization"] == "Bearer sk-real-vendor-key"
    assert posted["headers"].get("Openai-Organization") == "org-test"

    # Usage event written with the right values.
    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.provider == "openai"
    assert usage_event.model == "gpt-4o-mini"
    assert int(usage_event.input_tokens) == 1000
    assert int(usage_event.output_tokens) == 500
    assert usage_event.request_id == "chatcmpl-test123"
    assert usage_event.status == "success"
    # cost_gbp at gpt-4o-mini rates: 0.15 USD/M in + 0.60 USD/M out
    # = (1000/1e6 * 0.15 + 500/1e6 * 0.60) * 0.79
    # = (0.00015 + 0.00030) * 0.79
    # = 0.0003555 GBP -- ~0.000356 after Decimal rounding to 6 d.p.
    cost = float(usage_event.cost_gbp)
    assert 0.0003 < cost < 0.0004, f"unexpected cost_gbp {cost}"

    # Meter was dispatched.
    assert meter_mock.await_count == 1


# ===========================================================================
# Streaming happy path
# ===========================================================================


def test_chat_completions_streaming_happy_path(monkeypatch):
    fake_db = AsyncMock()
    fake_db.add = MagicMock()
    fake_db.flush = AsyncMock()
    fake_db.commit = AsyncMock()

    api_key_row = _fake_api_key_row()
    byok_row = _fake_byok_row(provider="openai")
    captured: dict[str, Any] = {}
    fake_db.add.side_effect = lambda row: captured.setdefault("usage_event", row)

    select_count = {"n": 0}

    async def _fake_execute(stmt):
        sql = str(stmt).lower()
        if "update api_keys" in sql:
            return MagicMock()
        select_count["n"] += 1
        if select_count["n"] == 1:
            return _ScalarResult(api_key_row)
        return _ScalarResult(byok_row)

    fake_db.execute = _fake_execute

    monkeypatch.setattr(
        inference_proxy_api.api_key_factory,
        "hash_api_key",
        lambda key: "fixed-hash",
    )
    _stub_decrypt(monkeypatch)
    _stub_meter(monkeypatch)

    # Build fake SSE event stream: a few content chunks then a final
    # chunk with stream_options.include_usage=True semantics — usage is
    # populated on the last event, then [DONE].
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
        # Terminating SSE: blank line + [DONE]
        yield (b"\n", None)
        yield (b"data: [DONE]\n\n", None)

    monkeypatch.setattr(inference_proxy_api, "_stream_openai_chat", _fake_stream)

    app = _build_app(fake_db)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/api/v1/inference/v1/chat/completions",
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

    # stream_options.include_usage was injected before forwarding.
    assert captured_body["body"]["stream_options"] == {"include_usage": True}

    # Customer saw all three chunks.
    assert b"chatcmpl-stream-1" in received
    assert b"[DONE]" in received

    # Usage event written after the stream completed.
    usage_event = captured["usage_event"]
    assert usage_event.mode == "byok"
    assert usage_event.model == "gpt-4o-mini"
    assert int(usage_event.input_tokens) == 200
    assert int(usage_event.output_tokens) == 80
    assert usage_event.request_id == "chatcmpl-stream-1"
    assert usage_event.status == "success"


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
        # Second call: SELECT DISTINCT byok_credentials.provider WHERE active.
        # Only openai → only openai models should be returned.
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
            "/api/v1/inference/v1/models",
            headers={"Authorization": "Bearer hyb_test"},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["object"] == "list"
    ids = {m["id"] for m in body["data"]}
    # All MODEL_RATES entries derive to openai → all should appear.
    assert "gpt-4o" in ids
    assert "gpt-4o-mini" in ids
    assert "o1" in ids
    # Every returned entry is owned_by openai (the only active provider).
    assert all(m["owned_by"] == "openai" for m in body["data"])
