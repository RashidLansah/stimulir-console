from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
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


class _FakeUpdateResult:
    def __init__(self, rowcount: int):
        self.rowcount = rowcount


class _FakeExecuteSession:
    def __init__(self, result):
        self.result = result
        self.statement = None
        self.commit = AsyncMock()

    async def execute(self, query):
        self.statement = query
        return self.result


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
        business_profile_id=uuid4(),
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
    monkeypatch.setattr(worker, "resolve_peer_hybrie_base_url", AsyncMock(return_value=None))
    monkeypatch.setattr(worker, "select_workspace_peer_execution_plan", AsyncMock(return_value=None))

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
        push_conditioning=AsyncMock(return_value={"stored": True}),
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
    client.push_conditioning.assert_awaited_once()
    assert client.push_conditioning.await_args.kwargs["adapter_id"] == "d2l-bcme-123"
    assert client.push_conditioning.await_args.kwargs["scope_type"] == "business_pattern_pack"
    assert client.push_conditioning.await_args.kwargs["scope_key"] == "business-1"


@pytest.mark.asyncio
async def test_process_adapter_generation_job_prefers_direct_peer_runtime(monkeypatch):
    job_id = uuid4()
    pack_id = uuid4()
    manifest_id = uuid4()
    policy_id = uuid4()
    peer_plan = SimpleNamespace(
        peer_id="peer-123",
        runtime_mode="peer_gpu",
        as_metadata=lambda: {
            "peer_id": "peer-123",
            "device_id": str(uuid4()),
            "hostname": "Tosin",
            "compute_profile": "hybrid_compute",
            "workload": "adaptive",
            "execution_mode": "local",
            "runtime_mode": "peer_gpu",
            "allow_adapter_mount_access": True,
            "allow_reciprocal_compute": False,
            "available_memory_gb": 24.0,
            "available_gpu_memory_gb": 24.0,
            "cpu_logical_cores": 16,
            "score": 999.0,
        },
    )

    pack = SimpleNamespace(
        id=pack_id,
        business_profile_id=uuid4(),
        title="signal_search skill adaptation pack",
        summary="Compiled pack",
        scope_type="skill_adaptation_pack",
        scope_key="signal_search",
        base_skill_id="signal_search",
        base_skill_version=None,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        pack_version=1,
        promotion_reason="compiled from reflections",
        quality_score=0.88,
        source_kind="skill_reflection_aggregate",
        compiled_input={"summary": "hello"},
        source_refs=[],
        status="approved",
    )
    job = SimpleNamespace(
        id=job_id,
        status="queued",
        runtime_policy={"selection_mode": "semantic_skill", "requires_adapter": True},
        internalization_pack_id=pack_id,
    )

    first_session = _FakeSession([(job, pack)])
    second_session = _FakeSession([(job, pack)])
    monkeypatch.setattr(worker, "get_async_session", _SessionFactory([first_session, second_session]))
    monkeypatch.setattr(worker, "select_workspace_peer_execution_plan", AsyncMock(return_value=peer_plan))
    monkeypatch.setattr(worker, "resolve_peer_hybrie_base_url", AsyncMock(return_value="http://host.docker.internal:8001"))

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
        api_key="hybrie",
        timeout_seconds=1200.0,
        transport=None,
        internalize_document=AsyncMock(
            return_value=HybrieD2LInternalizeResult(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                model="Qwen/Qwen3-4B-Instruct-2507",
                doc_sha256="abc",
                target_modules=["down_proj"],
                expires_at="2026-04-06T12:00:00Z",
                backends=[{"backend": "local-d2l", "state": "loaded", "error": None}],
                chat_hints={"adapter_id": "signal-search-adapter"},
            )
        ),
        get_adapter=AsyncMock(
            return_value=HybrieAdapterRecord(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                base_model="Qwen/Qwen3-4B-Instruct-2507",
                rank=16,
                alpha=32.0,
                target_modules=["down_proj"],
                artifact_ref="/Users/tosi-n/.stimulir/hybrie/d2l/signal-search-adapter/adapter_model.safetensors",
                checksum="sha256:feedface",
                created_at="2026-04-06T10:00:00Z",
                backend_states={"local-d2l": {"state": "loaded"}},
                raw={},
            )
        ),
        push_conditioning=AsyncMock(return_value={"stored": True}),
    )

    direct_client = SimpleNamespace(
        internalize_document=AsyncMock(
            return_value=HybrieD2LInternalizeResult(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                model="Qwen/Qwen3-4B-Instruct-2507",
                doc_sha256="abc",
                target_modules=["down_proj"],
                expires_at="2026-04-06T12:00:00Z",
                backends=[{"backend": "local-d2l", "state": "loaded", "error": None}],
                chat_hints={"adapter_id": "signal-search-adapter"},
            )
        ),
        get_adapter=AsyncMock(
            return_value=HybrieAdapterRecord(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                base_model="Qwen/Qwen3-4B-Instruct-2507",
                rank=16,
                alpha=32.0,
                target_modules=["down_proj"],
                artifact_ref="/Users/tosi-n/.stimulir/hybrie/d2l/signal-search-adapter/adapter_model.safetensors",
                checksum="sha256:feedface",
                created_at="2026-04-06T10:00:00Z",
                backend_states={"local-d2l": {"state": "loaded"}},
                raw={},
            )
        ),
    )

    created_clients = []

    def _client_factory(**kwargs):
        created_clients.append(kwargs)
        return direct_client

    monkeypatch.setattr(worker, "HybrieD2LClient", _client_factory)

    result = await worker.process_adapter_generation_job(job_id, client=client)

    assert result["processed"] is True
    assert created_clients == [{
        "base_url": "http://host.docker.internal:8001",
        "api_key": "hybrie",
        "timeout_seconds": 1200.0,
        "transport": None,
    }]
    direct_client.internalize_document.assert_awaited_once()
    assert direct_client.internalize_document.await_args.kwargs["execution_mode"] == "local"
    assert direct_client.internalize_document.await_args.kwargs["preferred_peer_id"] is None
    assert job.runtime_policy["execution_mode"] == "direct"
    assert job.runtime_policy["peer_execution"]["hybrie_base_url"] == "http://host.docker.internal:8001"
    client.push_conditioning.assert_awaited_once()
    assert client.push_conditioning.await_args.kwargs["adapter_id"] == "signal-search-adapter"


@pytest.mark.asyncio
async def test_process_adapter_generation_job_uses_local_internalize_mode_for_peer_dispatch(monkeypatch):
    job_id = uuid4()
    pack_id = uuid4()
    manifest_id = uuid4()
    policy_id = uuid4()
    peer_plan = SimpleNamespace(
        peer_id="peer-123",
        runtime_mode="peer_gpu",
        as_metadata=lambda: {
            "peer_id": "peer-123",
            "device_id": str(uuid4()),
            "hostname": "Tosin",
            "compute_profile": "hybrid_compute",
            "workload": "adaptive",
            "execution_mode": "local",
            "runtime_mode": "peer_gpu",
            "allow_adapter_mount_access": True,
            "allow_reciprocal_compute": False,
            "available_memory_gb": 24.0,
            "available_gpu_memory_gb": 24.0,
            "cpu_logical_cores": 16,
            "score": 999.0,
        },
    )

    pack = SimpleNamespace(
        id=pack_id,
        business_profile_id=uuid4(),
        title="signal_search skill adaptation pack",
        summary="Compiled pack",
        scope_type="skill_adaptation_pack",
        scope_key="signal_search",
        base_skill_id="signal_search",
        base_skill_version=None,
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        pack_version=1,
        promotion_reason="compiled from reflections",
        quality_score=0.88,
        source_kind="skill_reflection_aggregate",
        compiled_input={"summary": "hello"},
        source_refs=[],
        status="approved",
    )
    job = SimpleNamespace(
        id=job_id,
        status="queued",
        runtime_policy={"selection_mode": "semantic_skill", "requires_adapter": True},
        internalization_pack_id=pack_id,
    )

    first_session = _FakeSession([(job, pack)])
    second_session = _FakeSession([(job, pack)])
    monkeypatch.setattr(worker, "get_async_session", _SessionFactory([first_session, second_session]))
    monkeypatch.setattr(worker, "select_workspace_peer_execution_plan", AsyncMock(return_value=peer_plan))
    monkeypatch.setattr(worker, "resolve_peer_hybrie_base_url", AsyncMock(return_value=None))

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
        api_key="hybrie",
        timeout_seconds=1200.0,
        transport=None,
        internalize_document=AsyncMock(
            return_value=HybrieD2LInternalizeResult(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                model="Qwen/Qwen3-4B-Instruct-2507",
                doc_sha256="abc",
                target_modules=["down_proj"],
                expires_at="2026-04-06T12:00:00Z",
                backends=[{"backend": "local-d2l", "state": "loaded", "error": None}],
                chat_hints={"adapter_id": "signal-search-adapter"},
            )
        ),
        get_adapter=AsyncMock(
            return_value=HybrieAdapterRecord(
                adapter_id="signal-search-adapter",
                adapter_version="1775108000",
                base_model="Qwen/Qwen3-4B-Instruct-2507",
                rank=16,
                alpha=32.0,
                target_modules=["down_proj"],
                artifact_ref="/Users/tosi-n/.stimulir/hybrie/d2l/signal-search-adapter/adapter_model.safetensors",
                checksum="sha256:feedface",
                created_at="2026-04-06T10:00:00Z",
                backend_states={"local-d2l": {"state": "loaded"}},
                raw={},
            )
        ),
        push_conditioning=AsyncMock(return_value={"stored": True}),
    )

    result = await worker.process_adapter_generation_job(job_id, client=client)

    assert result["processed"] is True
    client.internalize_document.assert_awaited_once()
    assert client.internalize_document.await_args.kwargs["execution_mode"] == "local"
    assert client.internalize_document.await_args.kwargs["preferred_peer_id"] == "peer-123"
    assert job.runtime_policy["execution_mode"] == "dispatch"
    assert job.runtime_policy["peer_execution"]["peer_id"] == "peer-123"


@pytest.mark.asyncio
async def test_expire_stale_failed_adapter_generation_jobs_marks_cancelled(monkeypatch):
    session = _FakeExecuteSession(_FakeUpdateResult(rowcount=2))
    monkeypatch.setattr(worker, "get_async_session", _SessionFactory([session]))
    monkeypatch.setattr(worker.settings, "ADAPTIVE_EXECUTION_FAILED_RETRY_TTL_HOURS", 24, raising=False)

    expired = await worker.expire_stale_failed_adapter_generation_jobs()

    assert expired == 2
    session.commit.assert_awaited_once()
    assert session.statement is not None
    compiled = session.statement.compile()
    params = compiled.params
    assert "failed" in params.values()
    assert "cancelled" in params.values()
    cutoff_values = [value for value in params.values() if isinstance(value, datetime)]
    assert cutoff_values
    assert any(value <= datetime.utcnow() - timedelta(hours=23, minutes=59) for value in cutoff_values)


@pytest.mark.asyncio
async def test_expire_stale_running_adapter_generation_jobs_marks_cancelled(monkeypatch):
    session = _FakeExecuteSession(_FakeUpdateResult(rowcount=1))
    monkeypatch.setattr(worker, "get_async_session", _SessionFactory([session]))
    monkeypatch.setattr(worker.settings, "ADAPTIVE_EXECUTION_GENERATION_TIMEOUT_SECONDS", 1200, raising=False)

    expired = await worker.expire_stale_running_adapter_generation_jobs()

    assert expired == 1
    session.commit.assert_awaited_once()
    assert session.statement is not None
    compiled = session.statement.compile()
    params = compiled.params
    assert "running" in params.values()
    assert "cancelled" in params.values()
    cutoff_values = [value for value in params.values() if isinstance(value, datetime)]
    assert cutoff_values
    assert any(value <= datetime.utcnow() - timedelta(minutes=19, seconds=50) for value in cutoff_values)
