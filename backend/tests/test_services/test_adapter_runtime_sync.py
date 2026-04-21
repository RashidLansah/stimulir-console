from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.models.adaptive_execution import AdapterManifest
from app.services.adapter_control_plane import AdapterSelectionResult, PEER_RUNTIME_MODE
from app.services.adapter_runtime_sync import ensure_selection_adapter_registered
from app.services.hybrie_d2l_client import HybrieD2LClient


@pytest.mark.asyncio
async def test_ensure_selection_adapter_registered_rehydrates_missing_runtime_adapter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    artifact_path = tmp_path / "adapter_model.safetensors"
    artifact_path.write_bytes(b"adapter")
    (tmp_path / "adapter_config.json").write_text(
        json.dumps(
            {
                "base_model_name_or_path": "Qwen/Qwen3-4B-Instruct-2507",
                "r": 16,
                "lora_alpha": 724.0773439350247,
                "target_modules": ["down_proj"],
            }
        ),
        encoding="utf-8",
    )

    manifest = AdapterManifest(
        id=uuid4(),
        internalization_pack_id=uuid4(),
        business_profile_id=uuid4(),
        scope_type="skill_adaptation_pack",
        scope_key="system:adaptive-loop-probe",
        base_skill_id="system:adaptive-loop-probe",
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        adapter_version=1776439369,
        artifact_uri=str(artifact_path),
        artifact_hash="sha256:deadbeef",
        adapter_id="adapter-123",
        status="active",
        validation_summary={},
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1/adapters/adapter-123":
            return httpx.Response(404, json={"error": {"message": "not found"}})
        if request.method == "POST" and request.url.path == "/v1/adapters":
            payload = json.loads(request.content.decode("utf-8"))
            assert payload["id"] == "adapter-123"
            assert payload["version"] == "1776439369"
            assert payload["base_model"] == "Qwen/Qwen3-4B-Instruct-2507"
            assert payload["rank"] == 16
            assert payload["alpha"] == pytest.approx(724.0773439350247)
            assert payload["target_modules"] == ["down_proj"]
            assert payload["artifact_ref"] == str(artifact_path)
            assert payload["checksum"] == "sha256:deadbeef"
            return httpx.Response(
                201,
                json={
                    "spec": {
                        "id": "adapter-123",
                        "version": "1776439369",
                        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
                        "rank": 16,
                        "alpha": 724.0773439350247,
                        "target_modules": ["down_proj"],
                        "artifact_ref": str(artifact_path),
                        "checksum": "sha256:deadbeef",
                        "created_at": "2026-04-19T09:00:00Z",
                    },
                    "backends": {},
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    client = HybrieD2LClient(
        base_url="http://primary.test",
        api_key="hybrie",
        transport=httpx.MockTransport(handler),
    )
    db = AsyncMock()
    db.flush = AsyncMock()

    monkeypatch.setattr(
        "app.services.adapter_runtime_sync.get_manifest_by_id",
        AsyncMock(return_value=manifest),
    )
    monkeypatch.setattr(
        "app.services.adapter_runtime_sync.resolve_peer_hybrie_base_url",
        AsyncMock(return_value="http://direct.test"),
    )

    selection = AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=manifest.business_profile_id,
        scope_type=manifest.scope_type,
        scope_key=manifest.scope_key,
        skill_id=manifest.base_skill_id,
        base_model_id=manifest.base_model_id,
        policy_id=uuid4(),
        manifest_id=manifest.id,
        adapter_id=manifest.adapter_id,
        artifact_uri=manifest.artifact_uri,
        artifact_hash=manifest.artifact_hash,
        runtime_mode=PEER_RUNTIME_MODE,
        runtime_context={"peer_execution": {"peer_id": "peer-123"}},
    )

    adapter = await ensure_selection_adapter_registered(
        db,
        selection=selection,
        client=client,
    )

    assert adapter.adapter_id == "adapter-123"
    assert (
        manifest.validation_summary["hybrie_internalize"]["register_spec"]["rank"] == 16
    )
    db.flush.assert_awaited()
