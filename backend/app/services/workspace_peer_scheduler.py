from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import Device
from app.models.peer_admission import PeerAdmission, PeerAdmissionStatus
from app.services.adapter_control_plane import PEER_RUNTIME_MODE

PLATFORM_MODEL_MODE_D2L_ONLY = "d2l_only"
PLATFORM_MODEL_MODE_D2L_CHAIN = "d2l_chain"

PEER_WORKLOAD_INFERENCE = "inference"
PEER_WORKLOAD_ADAPTIVE = "adaptive"


@dataclass(frozen=True)
class WorkspacePeerExecutionPlan:
    peer_id: str
    device_id: UUID
    hostname: str | None
    compute_profile: str
    workload: str
    execution_mode: str
    runtime_mode: str
    allow_adapter_mount_access: bool
    allow_reciprocal_compute: bool
    available_memory_gb: float
    available_gpu_memory_gb: float
    cpu_logical_cores: int
    score: float

    def as_metadata(self) -> dict[str, Any]:
        return {
            "peer_id": self.peer_id,
            "device_id": str(self.device_id),
            "hostname": self.hostname,
            "compute_profile": self.compute_profile,
            "workload": self.workload,
            "execution_mode": self.execution_mode,
            "runtime_mode": self.runtime_mode,
            "allow_adapter_mount_access": self.allow_adapter_mount_access,
            "allow_reciprocal_compute": self.allow_reciprocal_compute,
            "available_memory_gb": self.available_memory_gb,
            "available_gpu_memory_gb": self.available_gpu_memory_gb,
            "cpu_logical_cores": self.cpu_logical_cores,
            "score": round(self.score, 3),
        }


def workload_for_platform_model_mode(platform_model_mode: str | None) -> str:
    normalized = str(platform_model_mode or "").strip().lower()
    if normalized in {
        PLATFORM_MODEL_MODE_D2L_ONLY,
        PLATFORM_MODEL_MODE_D2L_CHAIN,
    }:
        return PEER_WORKLOAD_ADAPTIVE
    return PEER_WORKLOAD_INFERENCE


async def select_workspace_peer_execution_plan(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    platform_model_mode: str | None,
    preferred_peer_id: str | None = None,
) -> WorkspacePeerExecutionPlan | None:
    workload = workload_for_platform_model_mode(platform_model_mode)
    result = await db.execute(
        select(PeerAdmission, Device)
        .join(Device, PeerAdmission.device_id == Device.id)
        .where(
            PeerAdmission.business_profile_id == business_profile_id,
            PeerAdmission.status == PeerAdmissionStatus.ADMITTED.value,
            Device.active.is_(True),
        )
    )

    normalized_preferred = str(preferred_peer_id or "").strip() or None
    best_plan: WorkspacePeerExecutionPlan | None = None
    best_score = float("-inf")

    for admission, device in result.all():
        plan = _build_execution_plan(
            admission=admission,
            device=device,
            workload=workload,
            preferred_peer_id=normalized_preferred,
        )
        if plan is None:
            continue
        if plan.score > best_score:
            best_score = plan.score
            best_plan = plan

    return best_plan


def _build_execution_plan(
    *,
    admission: PeerAdmission,
    device: Device,
    workload: str,
    preferred_peer_id: str | None,
) -> WorkspacePeerExecutionPlan | None:
    if not _is_online(device.last_seen_at or device.registered_at):
        return None

    adaptive_ready = _adaptive_compute_ready(device)

    if workload == PEER_WORKLOAD_ADAPTIVE:
        if not bool(admission.allow_adapter_generation):
            return None
        if not bool(admission.allow_adapter_mount_access):
            return None
        if not bool(device.has_gpu):
            return None
        if not adaptive_ready:
            return None
    else:
        if not bool(admission.allow_inference_execution):
            return None
        if not bool(device.has_gpu) and not bool(device.has_embedded_llm):
            return None

    available_memory_gb = _memory_gb_from_bytes(_capability_value(device, "memory", "freeBytes"))
    available_gpu_memory_gb = _memory_gb_from_bytes(_capability_value(device, "gpu", "availableVramBytes"))
    cpu_logical_cores = _int_capability_value(device, "cpu", "logicalCores")

    score = available_memory_gb
    score += available_gpu_memory_gb * 5.0
    score += float(cpu_logical_cores) * 0.5
    if device.has_gpu:
        score += 50.0
    if adaptive_ready:
        score += 25.0
    if preferred_peer_id and admission.peer_id == preferred_peer_id:
        score += 10_000.0

    return WorkspacePeerExecutionPlan(
        peer_id=admission.peer_id,
        device_id=device.id,
        hostname=device.hostname,
        compute_profile=admission.compute_profile,
        workload=workload,
        execution_mode="local",
        runtime_mode=PEER_RUNTIME_MODE,
        allow_adapter_mount_access=bool(admission.allow_adapter_mount_access),
        allow_reciprocal_compute=bool(admission.allow_reciprocal_compute),
        available_memory_gb=available_memory_gb,
        available_gpu_memory_gb=available_gpu_memory_gb,
        cpu_logical_cores=cpu_logical_cores,
        score=score,
    )


def _capability_value(device: Device, section: str, key: str) -> Any:
    capabilities = device.capabilities_json if isinstance(device.capabilities_json, dict) else {}
    subsection = capabilities.get(section)
    if not isinstance(subsection, dict):
        return None
    return subsection.get(key)


def _adaptive_compute_ready(device: Device) -> bool:
    value = _capability_value(device, "adaptive_compute", "adapterRuntimeReady")
    if isinstance(value, bool):
        return value
    value = _capability_value(device, "adaptive_compute", "d2lReady")
    if isinstance(value, bool):
        return value
    return bool(device.has_adapter_runtime)


def _memory_gb_from_bytes(value: Any) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    if numeric <= 0:
        return 0.0
    return round(numeric / (1024 ** 3), 2)


def _int_capability_value(device: Device, section: str, key: str) -> int:
    try:
        return int(_capability_value(device, section, key) or 0)
    except (TypeError, ValueError):
        return 0


def _is_online(last_seen: datetime | None) -> bool:
    if last_seen is None:
        return False
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    else:
        last_seen = last_seen.astimezone(timezone.utc)
    return (datetime.now(timezone.utc) - last_seen).total_seconds() < 120
