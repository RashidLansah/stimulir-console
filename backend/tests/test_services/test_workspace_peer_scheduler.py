from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.models.device import Device, DeviceRole
from app.models.peer_admission import PeerAdmission, PeerAdmissionStatus
from app.services import workspace_peer_scheduler as scheduler


class _AllResult:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _ExecuteResult:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


@pytest.mark.asyncio
async def test_select_workspace_peer_execution_plan_accepts_adapter_runtime_ready_key():
    business_profile_id = uuid4()
    now = datetime.now(timezone.utc)

    native_device = Device(
        id=uuid4(),
        user_id=uuid4(),
        business_profile_id=business_profile_id,
        peer_id="peer-native-compat-1",
        hostname="Native Adapter Runtime",
        role=DeviceRole.DESKTOP.value,
        active=True,
        has_gpu=True,
        has_adapter_runtime=False,
        has_embedded_llm=False,
        total_memory_gb=64,
        capabilities_json={
            "memory": {"freeBytes": 48 * 1024 ** 3},
            "gpu": {"availableVramBytes": 40 * 1024 ** 3},
            "cpu": {"logicalCores": 16},
            "adaptive_compute": {"adapterRuntimeReady": True},
        },
    )
    native_device.last_seen_at = now - timedelta(seconds=10)
    native_device.registered_at = now - timedelta(minutes=5)

    native_admission = PeerAdmission(
        id=uuid4(),
        device_id=native_device.id,
        business_profile_id=business_profile_id,
        requested_by_user_id=uuid4(),
        approved_by_user_id=uuid4(),
        peer_id=native_device.peer_id,
        peer_label="Native Adapter Runtime",
        peer_role="desktop",
        compute_profile="hybrid_compute",
        status=PeerAdmissionStatus.ADMITTED.value,
        allow_inference_execution=True,
        allow_adapter_generation=True,
        allow_adapter_mount_access=True,
        allow_reciprocal_compute=False,
    )

    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(native_admission, native_device)]))
    )

    plan = await scheduler.select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode="d2l_only",
    )

    assert plan is not None
    assert plan.peer_id == native_device.peer_id
    assert plan.runtime_mode == "peer_gpu"


@pytest.mark.asyncio
async def test_select_workspace_peer_execution_plan_prefers_gpu_ready_adaptive_peer():
    business_profile_id = uuid4()
    now = datetime.now(timezone.utc)

    adaptive_device = Device(
        id=uuid4(),
        user_id=uuid4(),
        business_profile_id=business_profile_id,
        peer_id="peer-adaptive-1",
        hostname="Remote Adaptive",
        role=DeviceRole.DESKTOP.value,
        active=True,
        has_gpu=True,
        has_d2l_bridge=True,
        has_embedded_llm=False,
        total_memory_gb=64,
        capabilities_json={
            "memory": {"freeBytes": 48 * 1024 ** 3},
            "gpu": {"availableVramBytes": 40 * 1024 ** 3},
            "cpu": {"logicalCores": 16},
        },
    )
    adaptive_device.last_seen_at = now - timedelta(seconds=20)
    adaptive_device.registered_at = now - timedelta(minutes=5)

    inference_only_device = Device(
        id=uuid4(),
        user_id=uuid4(),
        business_profile_id=business_profile_id,
        peer_id="peer-inference-1",
        hostname="Remote Inference",
        role=DeviceRole.DESKTOP.value,
        active=True,
        has_gpu=True,
        has_d2l_bridge=False,
        has_embedded_llm=False,
        total_memory_gb=64,
        capabilities_json={
            "memory": {"freeBytes": 32 * 1024 ** 3},
            "gpu": {"availableVramBytes": 24 * 1024 ** 3},
            "cpu": {"logicalCores": 12},
        },
    )
    inference_only_device.last_seen_at = now - timedelta(seconds=15)
    inference_only_device.registered_at = now - timedelta(minutes=5)

    adaptive_admission = PeerAdmission(
        id=uuid4(),
        device_id=adaptive_device.id,
        business_profile_id=business_profile_id,
        requested_by_user_id=uuid4(),
        approved_by_user_id=uuid4(),
        peer_id=adaptive_device.peer_id,
        peer_label="Remote Adaptive",
        peer_role="desktop",
        compute_profile="hybrid_compute",
        status=PeerAdmissionStatus.ADMITTED.value,
        allow_inference_execution=True,
        allow_adapter_generation=True,
        allow_adapter_mount_access=True,
        allow_reciprocal_compute=False,
    )
    inference_admission = PeerAdmission(
        id=uuid4(),
        device_id=inference_only_device.id,
        business_profile_id=business_profile_id,
        requested_by_user_id=uuid4(),
        approved_by_user_id=uuid4(),
        peer_id=inference_only_device.peer_id,
        peer_label="Remote Inference",
        peer_role="desktop",
        compute_profile="overflow_inference",
        status=PeerAdmissionStatus.ADMITTED.value,
        allow_inference_execution=True,
        allow_adapter_generation=False,
        allow_adapter_mount_access=False,
        allow_reciprocal_compute=False,
    )

    db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [
                    (adaptive_admission, adaptive_device),
                    (inference_admission, inference_only_device),
                ]
            )
        )
    )

    plan = await scheduler.select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode="d2l_only",
    )

    assert plan is not None
    assert plan.peer_id == adaptive_device.peer_id
    assert plan.allow_adapter_mount_access is True
    assert plan.execution_mode == "local"
    assert plan.runtime_mode == "peer_gpu"


@pytest.mark.asyncio
async def test_select_workspace_peer_execution_plan_accepts_native_adaptive_readiness_without_bridge_flag():
    business_profile_id = uuid4()
    now = datetime.now(timezone.utc)

    native_device = Device(
        id=uuid4(),
        user_id=uuid4(),
        business_profile_id=business_profile_id,
        peer_id="peer-native-1",
        hostname="Native Adaptive",
        role=DeviceRole.DESKTOP.value,
        active=True,
        has_gpu=True,
        has_d2l_bridge=False,
        has_embedded_llm=False,
        total_memory_gb=64,
        capabilities_json={
            "memory": {"freeBytes": 48 * 1024 ** 3},
            "gpu": {"availableVramBytes": 40 * 1024 ** 3},
            "cpu": {"logicalCores": 16},
            "adaptive_compute": {"d2lReady": True},
        },
    )
    native_device.last_seen_at = now - timedelta(seconds=10)
    native_device.registered_at = now - timedelta(minutes=5)

    native_admission = PeerAdmission(
        id=uuid4(),
        device_id=native_device.id,
        business_profile_id=business_profile_id,
        requested_by_user_id=uuid4(),
        approved_by_user_id=uuid4(),
        peer_id=native_device.peer_id,
        peer_label="Native Adaptive",
        peer_role="desktop",
        compute_profile="hybrid_compute",
        status=PeerAdmissionStatus.ADMITTED.value,
        allow_inference_execution=True,
        allow_adapter_generation=True,
        allow_adapter_mount_access=True,
        allow_reciprocal_compute=False,
    )

    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(native_admission, native_device)]))
    )

    plan = await scheduler.select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode="d2l_only",
    )

    assert plan is not None
    assert plan.peer_id == native_device.peer_id
    assert plan.runtime_mode == "peer_gpu"


@pytest.mark.asyncio
async def test_select_workspace_peer_execution_plan_returns_none_when_only_offline_or_ineligible_peers_exist():
    business_profile_id = uuid4()
    now = datetime.now(timezone.utc)

    device = Device(
        id=uuid4(),
        user_id=uuid4(),
        business_profile_id=business_profile_id,
        peer_id="peer-offline-1",
        hostname="Offline Peer",
        role=DeviceRole.DESKTOP.value,
        active=True,
        has_gpu=False,
        has_d2l_bridge=False,
        has_embedded_llm=False,
        total_memory_gb=16,
    )
    device.last_seen_at = now - timedelta(minutes=10)
    device.registered_at = now - timedelta(minutes=20)

    admission = PeerAdmission(
        id=uuid4(),
        device_id=device.id,
        business_profile_id=business_profile_id,
        requested_by_user_id=uuid4(),
        approved_by_user_id=uuid4(),
        peer_id=device.peer_id,
        peer_label="Offline Peer",
        peer_role="desktop",
        compute_profile="overflow_inference",
        status=PeerAdmissionStatus.ADMITTED.value,
        allow_inference_execution=True,
        allow_adapter_generation=False,
        allow_adapter_mount_access=False,
        allow_reciprocal_compute=False,
    )

    db = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(admission, device)]))
    )

    plan = await scheduler.select_workspace_peer_execution_plan(
        db,
        business_profile_id=business_profile_id,
        platform_model_mode="d2l_only",
    )

    assert plan is None
