from __future__ import annotations

import json
import os

import httpx
import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services.hybrie_d2l_client import (
    HybrieD2LClient,
    HybrieD2LError,
    resolve_peer_hybrie_base_url,
)


@pytest.mark.asyncio
async def test_internalize_and_get_adapter_round_trip():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/d2l/internalize":
            assert request.headers["X-Hybrie-Preferred-Peer-Id"] == "peer-123"
            assert json.loads(request.content.decode("utf-8"))["execution_mode"] == "dispatch"
            payload = {
                "adapter_id": "adapter-123",
                "adapter_version": "1775106428",
                "model": "Qwen/Qwen3-4B-Instruct-2507",
                "doc_sha256": "abc123",
                "target_modules": ["down_proj"],
                "expires_at": "2026-04-06T12:00:00Z",
                "backends": [{"backend": "local-d2l", "state": "loaded", "error": None}],
                "chat_hints": {"model": "Qwen/Qwen3-4B-Instruct-2507", "adapter_id": "adapter-123"},
            }
            return httpx.Response(201, json=payload)
        if request.method == "GET" and request.url.path == "/v1/adapters/adapter-123":
            payload = {
                "spec": {
                    "id": "adapter-123",
                    "version": "1775106428",
                    "base_model": "Qwen/Qwen3-4B-Instruct-2507",
                    "rank": 16,
                    "alpha": 32.0,
                    "target_modules": ["down_proj"],
                    "artifact_ref": "/Users/tosi-n/hybrie-mounts/adapters/adapter_model.safetensors",
                    "checksum": "sha256:deadbeef",
                    "created_at": "2026-04-06T10:00:00Z",
                },
                "backends": {
                    "local-d2l": {
                        "backend": "local-d2l",
                        "state": "loaded",
                        "slot": 0,
                        "pinned": False,
                        "last_error": None,
                        "loaded_at": "2026-04-06T10:01:00Z",
                        "last_used_at": None,
                    }
                },
            }
            return httpx.Response(200, json=payload)
        return httpx.Response(404, json={"error": {"message": "not found"}})

    client = HybrieD2LClient(
        base_url="http://testserver",
        api_key="hybrie",
        transport=httpx.MockTransport(handler),
    )

    internalized = await client.internalize_document(
        document_text="hello",
        name="test-pack",
        session_key="job:1",
        ttl_seconds=60,
        execution_mode="dispatch",
        preferred_peer_id="peer-123",
    )
    assert internalized.adapter_id == "adapter-123"
    assert internalized.target_modules == ["down_proj"]
    assert internalized.chat_hints["adapter_id"] == "adapter-123"

    adapter = await client.get_adapter("adapter-123")
    assert adapter.adapter_id == "adapter-123"
    assert adapter.artifact_ref.endswith("adapter_model.safetensors")
    assert adapter.checksum == "sha256:deadbeef"
    assert adapter.backend_states["local-d2l"]["state"] == "loaded"


@pytest.mark.asyncio
async def test_internalize_raises_on_error_payload():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"error": {"type": "backend_unavailable", "message": "bridge unavailable"}},
        )

    client = HybrieD2LClient(
        base_url="http://testserver",
        api_key="hybrie",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(HybrieD2LError) as exc_info:
        await client.internalize_document(document_text="hello")

    assert "bridge unavailable" in str(exc_info.value)


@pytest.mark.asyncio
async def test_resolve_peer_hybrie_base_url_matches_node_id():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v1/node-id":
            return httpx.Response(404, json={})
        if request.url.host == "primary.test":
            return httpx.Response(200, json={"node_id": "peer-other"})
        if request.url.host == "direct.test":
            return httpx.Response(200, json={"node_id": "peer-123"})
        return httpx.Response(500, json={})

    base_url = await resolve_peer_hybrie_base_url(
        peer_id="peer-123",
        candidates=["http://primary.test", "http://direct.test"],
        transport=httpx.MockTransport(handler),
    )

    assert base_url == "http://direct.test"
