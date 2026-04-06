from __future__ import annotations

import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import adaptive_execution_generation_worker as worker
from app.services.hybrie_d2l_client import HybrieAdapterRecord, HybrieD2LInternalizeResult


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _FakeSession:
    def __init__(self, rows):
        self._rows = list(rows)
        self.commit = AsyncMock()
        self.rollback = AsyncMock()

    async def execute(self, _query):
        if not self._rows:
            raise AssertionError("unexpected execute call")
        return _FakeResult(self._rows.pop(0))


class _SessionFactory:
    def __init__(self, sessions):
        self._sessions = list(sessions)

    def __call__(self):
        if not self._sessions:
            raise AssertionError("unexpected session request")
        session = self._sessions.pop(0)

        @asynccontextmanager
        async def _ctx():
            yield session

        return _ctx()


@pytest.mark.asyncio
async def test_process_adapter_generation_job_success(monkeypatch):
    job_id = uuid4()
    pack_id = uuid4()
    manifest_id = uuid4()
    policy_id = uuid4()

    pack = SimpleNamespace(
        id=pack_id,
        title="BCME business pattern pack",
        summary="Compiled pack",
        scope_type="business_pattern_pack",
        scope_key="business-1",
        base_skill_id=None,
        base_skill_version=None,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        pack_version=3,
        promotion_reason="compiled from reflections",
        quality_score=0.91,
        source_kind="business_pattern_aggregate",
        compiled_input={"summary": "hello"},
        source_refs=[{"source_type": "business_pattern", "source_id": "bp-1", "role": "source"}],
        status="approved",
    )
    job = SimpleNamespace(
        id=job_id,
        status="queued",
        runtime_policy={"selection_mode": "exact_business_scope", "requires_adapter": True},
        internalization_pack_id=pack_id,
    )

    first_session = _FakeSession([(job, pack)])
    second_session = _FakeSession([(job, pack)])
    monkeypatch.setattr(worker, "get_async_session", _SessionFactory([first_session, second_session]))

    mark_running = AsyncMock()
    mark_validated = AsyncMock()
    promote = AsyncMock(return_value=SimpleNamespace(id=policy_id))
    mark_succeeded = AsyncMock()
    register_manifest = AsyncMock(return_value=SimpleNamespace(id=manifest_id))

    monkeypatch.setattr(worker, "mark_generation_job_running", mark_running)
    monkeypatch.setattr(worker, "mark_manifest_validated", mark_validated)
    monkeypatch.setattr(worker, "promote_manifest", promote)
    monkeypatch.setattr(worker, "mark_generation_job_succeeded", mark_succeeded)
    monkeypatch.setattr(worker, "register_adapter_manifest", register_manifest)

    client = SimpleNamespace(
        internalize_document=AsyncMock(
            return_value=HybrieD2LInternalizeResult(
                adapter_id="d2l-bcme-123",
                adapter_version="1775107000",
                model="Qwen/Qwen3-4B-Instruct-2507",
                doc_sha256="abc",
                target_modules=["down_proj"],
                expires_at="2026-04-06T12:00:00Z",
                backends=[{"backend": "local-d2l", "state": "loaded", "error": None}],
                chat_hints={"adapter_id": "d2l-bcme-123"},
            )
        ),
        get_adapter=AsyncMock(
            return_value=HybrieAdapterRecord(
                adapter_id="d2l-bcme-123",
                adapter_version="1775107000",
                base_model="Qwen/Qwen3-4B-Instruct-2507",
                rank=16,
                alpha=32.0,
                target_modules=["down_proj"],
                artifact_ref="/Users/tosi-n/hybrie-mounts/d2l/d2l-bcme-123/adapter_model.safetensors",
                checksum="sha256:deadbeef",
                created_at="2026-04-06T10:00:00Z",
                backend_states={"local-d2l": {"state": "loaded"}},
                raw={},
            )
        ),
    )

    result = await worker.process_adapter_generation_job(job_id, client=client)

    assert result["processed"] is True
    assert result["manifest_id"] == str(manifest_id)
    mark_running.assert_awaited_once()
    register_manifest.assert_awaited_once()
    mark_validated.assert_awaited_once()
    promote.assert_awaited_once()
    mark_succeeded.assert_awaited_once_with(second_session, job_id=job_id, manifest_id=manifest_id)
    assert first_session.commit.await_count == 1
    assert second_session.commit.await_count == 1
    register_kwargs = register_manifest.await_args.kwargs
    assert register_kwargs["artifact_uri"].endswith("adapter_model.safetensors")
    assert register_kwargs["artifact_hash"] == "sha256:deadbeef"
