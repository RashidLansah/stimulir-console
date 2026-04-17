from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

from app.services import adaptive_execution_runtime as runtime
from app.services.adapter_control_plane import (
    AdapterSelectionResult,
    LOCAL_RUNTIME_MODE,
    PEER_RUNTIME_MODE,
    SCOPE_BUSINESS_PATTERN,
)
from app.services.workspace_peer_scheduler import WorkspacePeerExecutionPlan


@pytest.mark.asyncio
async def test_d2l_only_fails_closed_when_no_active_adapter_policy(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_RUNTIME_MODE", LOCAL_RUNTIME_MODE, raising=False)

    failed_selection = AdapterSelectionResult(
        selected=False,
        failure_code="missing_active_policy",
        failure_detail="No active adapter policy is configured for this business scope.",
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        runtime_mode=LOCAL_RUNTIME_MODE,
    )
    select_adapter_mock = AsyncMock(return_value=failed_selection)
    monkeypatch.setattr(runtime, "select_adapter", select_adapter_mock)

    with pytest.raises(runtime.AdaptiveExecutionSelectionError) as exc_info:
        await runtime.maybe_select_adaptive_execution(
            db,
            business_profile_id=business_profile_id,
            ops_domain="finance_ops",
            context={
                "platform_model_mode": runtime.PLATFORM_MODEL_MODE_D2L_ONLY,
            },
        )

    assert exc_info.value.failure_code == "missing_active_policy"
    assert "No active adapter policy" in exc_info.value.failure_detail
    select_adapter_mock.assert_awaited_once()
    request = select_adapter_mock.await_args.args[1]
    assert request.business_profile_id == business_profile_id
    assert request.scope_type == SCOPE_BUSINESS_PATTERN
    assert request.scope_key == str(business_profile_id)
    assert request.runtime_mode == LOCAL_RUNTIME_MODE


@pytest.mark.asyncio
async def test_adaptive_selection_prefers_admitted_workspace_peer(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_RUNTIME_MODE", LOCAL_RUNTIME_MODE, raising=False)

    selected = AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        policy_id=uuid4(),
        manifest_id=uuid4(),
        adapter_id="adapter-test-3",
        artifact_uri="hf://mount/adapters/test/3/adapter_model.safetensors",
        artifact_hash="sha256:deadbeef",
        runtime_mode=LOCAL_RUNTIME_MODE,
        runtime_context={},
    )
    monkeypatch.setattr(runtime, "select_adapter", AsyncMock(return_value=selected))
    monkeypatch.setattr(
        runtime,
        "select_workspace_peer_execution_plan",
        AsyncMock(
            return_value=WorkspacePeerExecutionPlan(
                peer_id="peer-remote-1",
                device_id=uuid4(),
                hostname="Remote GPU",
                compute_profile="hybrid_compute",
                workload="adaptive",
                execution_mode="cloud",
                runtime_mode=PEER_RUNTIME_MODE,
                allow_adapter_mount_access=True,
                allow_reciprocal_compute=False,
                available_memory_gb=64.0,
                available_gpu_memory_gb=48.0,
                cpu_logical_cores=16,
                score=999.0,
            )
        ),
    )

    result = await runtime.maybe_select_adaptive_execution(
        db,
        business_profile_id=business_profile_id,
        ops_domain="finance_ops",
        context={"platform_model_mode": runtime.PLATFORM_MODEL_MODE_D2L_ONLY},
    )

    assert result is not None
    assert result.runtime_mode == PEER_RUNTIME_MODE
    assert result.runtime_context["peer_execution"]["peer_id"] == "peer-remote-1"


@pytest.mark.asyncio
async def test_maybe_select_adaptive_execution_uses_inferred_skill_from_context(monkeypatch):
    business_profile_id = uuid4()
    db = AsyncMock()

    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_ENABLED", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_AUTO_SELECT_BUSINESS_PATTERNS", True, raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "Qwen/Qwen3-4B-Instruct-2507", raising=False)
    monkeypatch.setattr(runtime.settings, "ADAPTIVE_EXECUTION_RUNTIME_MODE", LOCAL_RUNTIME_MODE, raising=False)

    selected = AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=business_profile_id,
        scope_type=runtime.SCOPE_SKILL_ADAPTATION,
        scope_key="finance_task_status@1.4.0",
        skill_id="finance_task_status",
        skill_version="1.4.0",
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        policy_id=uuid4(),
        manifest_id=uuid4(),
        adapter_id="adapter-skill-1",
        artifact_uri="hf://mount/adapters/skill/1/adapter_model.safetensors",
        artifact_hash="sha256:cafebabe",
        runtime_mode=LOCAL_RUNTIME_MODE,
        runtime_context={},
    )
    select_adapter_mock = AsyncMock(return_value=selected)
    monkeypatch.setattr(runtime, "select_adapter", select_adapter_mock)
    monkeypatch.setattr(runtime, "select_workspace_peer_execution_plan", AsyncMock(return_value=None))

    result = await runtime.maybe_select_adaptive_execution(
        db,
        business_profile_id=business_profile_id,
        ops_domain="finance_ops",
        context={
            "adaptive_execution": True,
            "adaptive_scope_type": runtime.SCOPE_SKILL_ADAPTATION,
            "adaptive_skill_id": "finance_task_status",
            "adaptive_skill_version": "1.4.0",
        },
    )

    assert result is not None
    request = select_adapter_mock.await_args.args[1]
    assert request.skill_id == "finance_task_status"
    assert request.skill_version == "1.4.0"
    assert request.scope_type == runtime.SCOPE_SKILL_ADAPTATION
    assert request.scope_key == "finance_task_status@1.4.0"


def test_merge_adaptive_execution_context_uses_cloud_mode_for_peer_runtime():
    business_profile_id = uuid4()
    selection = AdapterSelectionResult(
        selected=True,
        failure_code=None,
        failure_detail=None,
        business_profile_id=business_profile_id,
        scope_type=SCOPE_BUSINESS_PATTERN,
        scope_key=str(business_profile_id),
        base_model_id="Qwen/Qwen3-4B-Instruct-2507",
        policy_id=uuid4(),
        manifest_id=uuid4(),
        adapter_id="adapter-test-3",
        artifact_uri="hf://mount/adapters/test/3/adapter_model.safetensors",
        artifact_hash="sha256:deadbeef",
        runtime_mode=PEER_RUNTIME_MODE,
        runtime_context={"peer_execution": {"peer_id": "peer-remote-1"}},
    )

    merged = runtime.merge_adaptive_execution_context(
        {"platform_model_mode": runtime.PLATFORM_MODEL_MODE_D2L_ONLY},
        selection,
    )

    assert merged["execution_mode"] == "cloud"
    assert merged["preferred_peer_id"] == "peer-remote-1"
    assert merged["_adaptive_execution"]["preferred_peer_id"] == "peer-remote-1"
