"""Device registration and notification-backed peer admission flows."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import (
    authorize_business_profile_access_or_superadmin,
    resolve_authorized_business_scope,
)
from app.api.v1.notifications import create_notification, notify_profile_members
from app.core.database import get_db
from app.models.device import Device, DeviceRole
from app.models.notification import NotificationPriority, NotificationType
from app.models.peer_admission import (
    PeerAdmission,
    PeerAdmissionComputeProfile,
    PeerAdmissionStatus,
)
from app.services.hybrie_endpoints import resolve_hybrie_base_urls

logger = logging.getLogger(__name__)

router = APIRouter()


COMPUTE_PROFILE_LABELS: dict[str, str] = {
    PeerAdmissionComputeProfile.OVERFLOW_INFERENCE: "overflow inference",
    PeerAdmissionComputeProfile.ADAPTER_GENERATION: "adapter generation",
    PeerAdmissionComputeProfile.HYBRID_COMPUTE: "hybrid compute",
}
ADAPTIVE_COMPUTE_FEATURE_KEY = "adaptive_compute"
ADAPTIVE_COMPUTE_DISABLED_DETAIL = "Adaptive Compute is disabled for this business"


def _current_user_id(current_user: dict[str, Any] | Any) -> UUID:
    raw_id = getattr(current_user, "id", None)
    if raw_id is None and isinstance(current_user, dict):
        raw_id = current_user.get("id")
    try:
        return UUID(str(raw_id))
    except Exception as exc:  # pragma: no cover - defensive guard
        raise HTTPException(status_code=401, detail="Invalid authenticated user") from exc


def _current_user_email(current_user: dict[str, Any] | Any) -> str | None:
    raw_email = getattr(current_user, "email", None)
    if raw_email is None and isinstance(current_user, dict):
        raw_email = current_user.get("email")
    value = str(raw_email or "").strip()
    return value or None


def _current_user_name(current_user: dict[str, Any] | Any) -> str | None:
    raw_name = getattr(current_user, "full_name", None)
    if raw_name is None and isinstance(current_user, dict):
        raw_name = current_user.get("full_name")
    value = str(raw_name or "").strip()
    return value or None


async def _ensure_adaptive_compute_accessible(
    *,
    db: AsyncSession,
    business_profile_id: UUID | None,
    current_user: dict[str, Any],
) -> None:
    if business_profile_id is None:
        return

    # Imported lazily to avoid importing the broader business settings router at module load time.
    from app.api.v1.business_settings import ensure_business_ai_feature_accessible

    await ensure_business_ai_feature_accessible(
        db,
        business_profile_id,
        current_user,
        ADAPTIVE_COMPUTE_FEATURE_KEY,
        detail=ADAPTIVE_COMPUTE_DISABLED_DETAIL,
    )


def _coerce_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_online(last_seen: datetime | None) -> bool:
    normalized_last_seen = _coerce_utc(last_seen)
    if normalized_last_seen is None:
        return False
    age_seconds = (datetime.now(timezone.utc) - normalized_last_seen).total_seconds()
    return age_seconds < 120


def _role_value(role: str | Any | None) -> str:
    if hasattr(role, "value"):
        return str(role.value)
    return str(role or DeviceRole.DESKTOP.value)


def _device_response(device: Device) -> "DeviceResponse":
    return DeviceResponse(
        id=str(device.id),
        peer_id=device.peer_id,
        hostname=device.hostname,
        role=_role_value(device.role),
        active=bool(device.active),
        has_gpu=bool(device.has_gpu),
        has_adapter_runtime=bool(device.has_adapter_runtime),
        has_d2l_bridge=bool(device.has_adapter_runtime),
        has_embedded_llm=bool(device.has_embedded_llm),
        total_memory_gb=device.total_memory_gb,
        last_seen_at=device.last_seen_at.isoformat() if device.last_seen_at else None,
        registered_at=device.registered_at.isoformat() if device.registered_at else "",
    )


async def _forward_peer_to_hybrie(
    endpoint_id: str,
    hostname: str,
    role: str,
    has_adapter_runtime: bool,
    has_gpu: bool,
) -> None:
    if not endpoint_id:
        return
    last_error: Exception | None = None
    payload = {
        "endpoint_id": endpoint_id,
        "hostname": hostname or "",
        "role": role or DeviceRole.DESKTOP.value,
        "has_d2l_bridge": has_adapter_runtime,
        "has_gpu": has_gpu,
    }
    for base_url in resolve_hybrie_base_urls():
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(f"{base_url}/v1/peers/register", json=payload)
                response.raise_for_status()
                return
        except Exception as exc:  # pragma: no cover - best-effort side effect
            last_error = exc
    if last_error is not None:
        logger.warning("Failed to forward peer registration to HybrIE: %s", last_error)


async def _deactivate_superseded_desktop_peers(
    *,
    db: AsyncSession,
    user_id: UUID,
    current_peer_id: str,
    hostname: str | None,
    role: str,
) -> None:
    normalized_hostname = str(hostname or "").strip()
    if role != DeviceRole.DESKTOP.value or not normalized_hostname:
        return

    stale_result = await db.execute(
        select(Device).where(
            Device.user_id == user_id,
            Device.active.is_(True),
            Device.role == DeviceRole.DESKTOP.value,
            Device.hostname == normalized_hostname,
            Device.peer_id != current_peer_id,
        )
    )
    for stale_device in stale_result.scalars().all():
        stale_device.active = False


async def _infer_workspace_from_superseded_desktop_peer(
    *,
    db: AsyncSession,
    user_id: UUID,
    current_peer_id: str,
    hostname: str | None,
    role: str,
) -> UUID | None:
    normalized_hostname = str(hostname or "").strip()
    if role != DeviceRole.DESKTOP.value or not normalized_hostname:
        return None

    result = await db.execute(
        select(Device, PeerAdmission)
        .join(PeerAdmission, PeerAdmission.device_id == Device.id, isouter=True)
        .where(
            Device.user_id == user_id,
            Device.role == DeviceRole.DESKTOP.value,
            Device.hostname == normalized_hostname,
            Device.peer_id != current_peer_id,
        )
        .order_by(Device.registered_at.desc())
    )

    candidate_ids: list[UUID] = []
    seen: set[UUID] = set()
    for device, admission in result.all():
        candidate = None
        if (
            admission is not None
            and admission.status == PeerAdmissionStatus.ADMITTED.value
            and admission.business_profile_id is not None
        ):
            candidate = admission.business_profile_id
        elif device.business_profile_id is not None:
            candidate = device.business_profile_id
        if candidate is None or candidate in seen:
            continue
        seen.add(candidate)
        candidate_ids.append(candidate)

    if len(candidate_ids) == 1:
        return candidate_ids[0]
    return None


def _normalize_deep_link_path(path: str | None) -> str:
    value = str(path or "").strip()
    if not value:
        return "/"
    if not value.startswith("/"):
        value = f"/{value}"
    return value


def _compute_profile_label(value: str) -> str:
    return COMPUTE_PROFILE_LABELS.get(value, value.replace("_", " ").strip())


def _normalize_peer_id(peer_id: str | None) -> str:
    value = str(peer_id or "").strip()
    if not value:
        raise HTTPException(status_code=422, detail="peer_id is required")
    return value


def _peer_admission_policy_defaults(compute_profile: str) -> dict[str, bool]:
    normalized = str(compute_profile or "").strip() or PeerAdmissionComputeProfile.OVERFLOW_INFERENCE.value
    if normalized == PeerAdmissionComputeProfile.ADAPTER_GENERATION.value:
        return {
            "allow_inference_execution": False,
            "allow_adapter_generation": True,
            "allow_adapter_mount_access": True,
            "allow_reciprocal_compute": False,
        }
    if normalized == PeerAdmissionComputeProfile.HYBRID_COMPUTE.value:
        return {
            "allow_inference_execution": True,
            "allow_adapter_generation": True,
            "allow_adapter_mount_access": True,
            "allow_reciprocal_compute": False,
        }
    return {
        "allow_inference_execution": True,
        "allow_adapter_generation": False,
        "allow_adapter_mount_access": False,
        "allow_reciprocal_compute": False,
    }


def _device_capabilities(device: Device) -> dict[str, Any]:
    value = device.capabilities_json
    if isinstance(value, dict):
        return value
    return {}


def _memory_gb_from_bytes(value: Any) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if numeric <= 0:
        return None
    return round(numeric / (1024 ** 3), 1)


def _build_peer_capabilities(device: Device) -> dict[str, Any]:
    raw = _device_capabilities(device)
    memory = raw.get("memory") if isinstance(raw.get("memory"), dict) else {}
    gpu = raw.get("gpu") if isinstance(raw.get("gpu"), dict) else {}

    total_memory_gb = (
        _memory_gb_from_bytes(memory.get("totalBytes"))
        or (float(device.total_memory_gb) if device.total_memory_gb is not None else None)
        or 0.0
    )
    available_memory_gb = _memory_gb_from_bytes(memory.get("freeBytes")) or 0.0
    gpu_total_vram_gb = _memory_gb_from_bytes(gpu.get("totalVramBytes")) or 0.0
    gpu_available_vram_gb = _memory_gb_from_bytes(gpu.get("availableVramBytes")) or 0.0
    gpu_reserved_vram_gb = _memory_gb_from_bytes(gpu.get("reservedVramBytes"))

    return {
        "hasGpu": bool(device.has_gpu),
        "hasAdapterRuntime": bool(device.has_adapter_runtime),
        "hasD2lBridge": bool(device.has_adapter_runtime),
        "hasEmbeddedLlm": bool(device.has_embedded_llm),
        "hasConditioning": False,
        "totalMemoryGb": total_memory_gb,
        "availableMemoryGb": available_memory_gb,
        "gpuCount": int(gpu.get("count") or 0),
        "gpuTotalVramGb": gpu_total_vram_gb,
        "gpuAvailableVramGb": gpu_available_vram_gb,
        "gpuReservedVramGb": gpu_reserved_vram_gb,
        "unifiedMemory": bool(gpu.get("unifiedMemory")),
        "cpuLogicalCores": int(((raw.get("cpu") or {}) if isinstance(raw.get("cpu"), dict) else {}).get("logicalCores") or 0),
    }


def _build_peer_payload(device: Device) -> dict[str, Any]:
    last_seen = device.last_seen_at or device.registered_at
    return {
        "peerId": str(device.peer_id),
        "hostname": device.hostname or "Unknown",
        "role": _role_value(device.role),
        "status": "online" if _is_online(last_seen) else "offline",
        "capabilities": _build_peer_capabilities(device),
        "adapterCount": 0,
        "latencyMs": None,
        "lastSeen": last_seen.isoformat() if last_seen else None,
    }


def _infer_compute_profile_for_device(device: Device) -> str:
    if bool(device.has_gpu) and bool(device.has_adapter_runtime):
        return PeerAdmissionComputeProfile.HYBRID_COMPUTE.value
    if bool(device.has_adapter_runtime):
        return PeerAdmissionComputeProfile.ADAPTER_GENERATION.value
    return PeerAdmissionComputeProfile.OVERFLOW_INFERENCE.value


async def _sync_workspace_admission_for_device(
    *,
    db: AsyncSession,
    device: Device,
    business_profile_id: UUID | None,
    requested_by_user_id: UUID,
) -> PeerAdmission | None:
    if business_profile_id is None:
        return None

    result = await db.execute(
        select(PeerAdmission).where(
            PeerAdmission.business_profile_id == business_profile_id,
            PeerAdmission.peer_id == device.peer_id,
        )
    )
    admission = result.scalar_one_or_none()
    now = datetime.utcnow()
    if admission is None:
        policy = _peer_admission_policy_defaults(_infer_compute_profile_for_device(device))
        admission = PeerAdmission(
            device_id=device.id,
            business_profile_id=business_profile_id,
            requested_by_user_id=requested_by_user_id,
            approved_by_user_id=requested_by_user_id,
            peer_id=device.peer_id,
            peer_label=device.hostname or device.peer_id,
            peer_role=_role_value(device.role),
            compute_profile=_infer_compute_profile_for_device(device),
            status=PeerAdmissionStatus.ADMITTED.value,
            requested_at=now,
            reviewed_at=now,
            **policy,
        )
        db.add(admission)
        await db.flush()
        return admission

    admission.device_id = device.id
    admission.peer_label = device.hostname or admission.peer_label or device.peer_id
    admission.peer_role = _role_value(device.role)
    admission.peer_id = device.peer_id
    admission.compute_profile = admission.compute_profile or _infer_compute_profile_for_device(device)
    if admission.allow_inference_execution is None:  # pragma: no cover - defensive for pre-backfill rows
        policy = _peer_admission_policy_defaults(admission.compute_profile)
        admission.allow_inference_execution = policy["allow_inference_execution"]
        admission.allow_adapter_generation = policy["allow_adapter_generation"]
        admission.allow_adapter_mount_access = policy["allow_adapter_mount_access"]
        admission.allow_reciprocal_compute = policy["allow_reciprocal_compute"]
    admission.status = PeerAdmissionStatus.ADMITTED.value
    admission.approved_by_user_id = requested_by_user_id
    admission.reviewed_at = now
    return admission


class DeviceRegisterRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    peer_id: str = Field(..., min_length=1, max_length=128)
    hostname: str | None = None
    role: str = Field(default=DeviceRole.DESKTOP.value)
    endpoint_id: str | None = None
    business_profile_id: UUID | None = None
    has_gpu: bool = False
    has_adapter_runtime: bool = Field(
        default=False,
        validation_alias=AliasChoices("has_adapter_runtime", "has_d2l_bridge"),
    )
    has_embedded_llm: bool = False
    total_memory_gb: float | None = None
    capabilities: dict[str, Any] | None = None


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: str
    peer_id: str
    hostname: str | None
    role: str
    active: bool
    has_gpu: bool
    has_adapter_runtime: bool
    has_d2l_bridge: bool
    has_embedded_llm: bool
    total_memory_gb: float | None
    last_seen_at: str | None
    registered_at: str


class DeviceHeartbeatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    has_gpu: bool | None = None
    has_adapter_runtime: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("has_adapter_runtime", "has_d2l_bridge"),
    )
    has_embedded_llm: bool | None = None
    total_memory_gb: float | None = None


class PeerAdmissionRequest(BaseModel):
    business_profile_id: UUID | None = None
    peer_id: str = Field(..., min_length=1, max_length=128)
    peer_label: str = Field(..., min_length=1, max_length=120)
    peer_role: str = Field(default=DeviceRole.DESKTOP.value)
    compute_profile: PeerAdmissionComputeProfile = Field(
        default=PeerAdmissionComputeProfile.OVERFLOW_INFERENCE
    )
    note: str | None = Field(default=None, max_length=500)
    deep_link_path: str | None = None
    allow_inference_execution: bool | None = None
    allow_adapter_generation: bool | None = None
    allow_adapter_mount_access: bool | None = None
    allow_reciprocal_compute: bool | None = None


class PeerAdmissionResponse(BaseModel):
    status: str
    admission_id: str | None = None
    notifications_created: int
    peer_id: str
    peer_label: str
    compute_profile: str
    deep_link_path: str
    allow_inference_execution: bool
    allow_adapter_generation: bool
    allow_adapter_mount_access: bool
    allow_reciprocal_compute: bool


@router.post("/register", response_model=DeviceResponse)
async def register_device(
    request: Request,
    body: DeviceRegisterRequest,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = _current_user_id(current_user)
    role_value = _role_value(body.role)
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body.business_profile_id,
        required=False,
        context="device registration",
    )
    effective_business_profile_id = scope.business_profile_id if scope is not None else None
    if effective_business_profile_id is None:
        effective_business_profile_id = await _infer_workspace_from_superseded_desktop_peer(
            db=db,
            user_id=user_id,
            current_peer_id=body.peer_id,
            hostname=body.hostname,
            role=role_value,
        )
    await _ensure_adaptive_compute_accessible(
        db=db,
        business_profile_id=effective_business_profile_id,
        current_user=current_user,
    )

    existing_result = await db.execute(select(Device).where(Device.peer_id == body.peer_id))
    existing = existing_result.scalar_one_or_none()

    if existing:
        if str(existing.user_id) != str(user_id):
            raise HTTPException(status_code=403, detail="Device belongs to another user")
        existing.hostname = body.hostname or existing.hostname
        existing.role = role_value
        existing.endpoint_id = body.endpoint_id or existing.endpoint_id
        existing.business_profile_id = effective_business_profile_id or existing.business_profile_id
        existing.has_gpu = body.has_gpu
        existing.has_adapter_runtime = body.has_adapter_runtime
        existing.has_embedded_llm = body.has_embedded_llm
        existing.total_memory_gb = body.total_memory_gb
        existing.capabilities_json = body.capabilities
        existing.last_seen_at = datetime.utcnow()
        existing.active = True

        await _deactivate_superseded_desktop_peers(
            db=db,
            user_id=user_id,
            current_peer_id=existing.peer_id,
            hostname=existing.hostname,
            role=role_value,
        )

        await _sync_workspace_admission_for_device(
            db=db,
            device=existing,
            business_profile_id=existing.business_profile_id,
            requested_by_user_id=user_id,
        )
        await db.commit()
        await db.refresh(existing)

        await _forward_peer_to_hybrie(
            endpoint_id=existing.endpoint_id or "",
            hostname=existing.hostname or "",
            role=role_value,
            has_adapter_runtime=bool(existing.has_adapter_runtime),
            has_gpu=bool(existing.has_gpu),
        )
        return _device_response(existing)

    device = Device(
        user_id=user_id,
        business_profile_id=effective_business_profile_id,
        peer_id=body.peer_id,
        hostname=body.hostname,
        role=role_value,
        endpoint_id=body.endpoint_id,
        has_gpu=body.has_gpu,
        has_adapter_runtime=body.has_adapter_runtime,
        has_embedded_llm=body.has_embedded_llm,
        total_memory_gb=body.total_memory_gb,
        capabilities_json=body.capabilities,
        last_seen_at=datetime.utcnow(),
        active=True,
    )
    db.add(device)
    await db.flush()

    await _deactivate_superseded_desktop_peers(
        db=db,
        user_id=user_id,
        current_peer_id=device.peer_id,
        hostname=device.hostname,
        role=role_value,
    )

    await _sync_workspace_admission_for_device(
        db=db,
        device=device,
        business_profile_id=device.business_profile_id,
        requested_by_user_id=user_id,
    )
    await db.commit()
    await db.refresh(device)

    await _forward_peer_to_hybrie(
        endpoint_id=device.endpoint_id or "",
        hostname=device.hostname or "",
        role=role_value,
        has_adapter_runtime=bool(device.has_adapter_runtime),
        has_gpu=bool(device.has_gpu),
    )
    return _device_response(device)


@router.get("", response_model=list[DeviceResponse])
async def list_devices(
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = _current_user_id(current_user)
    result = await db.execute(
        select(Device)
        .where(Device.user_id == user_id, Device.active.is_(True))
        .order_by(Device.registered_at.desc())
    )
    return [_device_response(device) for device in result.scalars().all()]


@router.post("/{peer_id}/heartbeat", response_model=DeviceResponse)
async def device_heartbeat(
    peer_id: str,
    body: DeviceHeartbeatRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = _current_user_id(current_user)
    result = await db.execute(
        select(Device).where(Device.peer_id == peer_id, Device.user_id == user_id)
    )
    device = result.scalar_one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    await _ensure_adaptive_compute_accessible(
        db=db,
        business_profile_id=device.business_profile_id,
        current_user=current_user,
    )

    device.last_seen_at = datetime.utcnow()
    if body.has_gpu is not None:
        device.has_gpu = body.has_gpu
    if body.has_adapter_runtime is not None:
        device.has_adapter_runtime = body.has_adapter_runtime
    if body.has_embedded_llm is not None:
        device.has_embedded_llm = body.has_embedded_llm
    if body.total_memory_gb is not None:
        device.total_memory_gb = body.total_memory_gb

    await db.commit()
    await db.refresh(device)

    await _forward_peer_to_hybrie(
        endpoint_id=device.endpoint_id or "",
        hostname=device.hostname or "",
        role=_role_value(device.role),
        has_adapter_runtime=bool(device.has_adapter_runtime),
        has_gpu=bool(device.has_gpu),
    )
    return _device_response(device)


@router.delete("/{peer_id}")
async def deactivate_device(
    peer_id: str,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = _current_user_id(current_user)
    result = await db.execute(
        select(Device).where(Device.peer_id == peer_id, Device.user_id == user_id)
    )
    device = result.scalar_one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    device.active = False
    admission_result = await db.execute(
        select(PeerAdmission).where(
            PeerAdmission.peer_id == peer_id,
            PeerAdmission.status == PeerAdmissionStatus.ADMITTED.value,
        )
    )
    for admission in admission_result.scalars().all():
        admission.status = PeerAdmissionStatus.REVOKED.value
        admission.reviewed_at = datetime.utcnow()
    await db.commit()
    return {"status": "deactivated", "peer_id": peer_id}


@router.get("/hybrie/peers")
async def list_hybrie_peers(
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=False,
        context="device peer topology",
    )
    if scope is not None:
        await _ensure_adaptive_compute_accessible(
            db=db,
            business_profile_id=scope.business_profile_id,
            current_user=current_user,
        )
        result = await db.execute(
            select(Device)
            .join(PeerAdmission, PeerAdmission.device_id == Device.id)
            .where(
                PeerAdmission.business_profile_id == scope.business_profile_id,
                PeerAdmission.status == PeerAdmissionStatus.ADMITTED.value,
                Device.active.is_(True),
            )
            .order_by(Device.registered_at.desc())
        )
        devices = result.scalars().all()
    else:
        user_id = _current_user_id(current_user)
        result = await db.execute(
            select(Device)
            .where(Device.user_id == user_id, Device.active.is_(True))
            .order_by(Device.registered_at.desc())
        )
        devices = result.scalars().all()

    peers = [_build_peer_payload(device) for device in devices]

    return {"peers": peers, "p2p_enabled": len(peers) > 0}


@router.post("/admission-requests", response_model=PeerAdmissionResponse)
async def request_peer_admission(
    body: PeerAdmissionRequest,
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user_id = _current_user_id(current_user)
    normalized_peer_id = _normalize_peer_id(body.peer_id)
    normalized_label = body.peer_label.strip()
    normalized_role = _role_value(body.peer_role)
    deep_link_path = _normalize_deep_link_path(body.deep_link_path)
    compute_profile = str(
        body.compute_profile.value
        if isinstance(body.compute_profile, PeerAdmissionComputeProfile)
        else body.compute_profile or PeerAdmissionComputeProfile.OVERFLOW_INFERENCE.value
    ).strip()
    compute_profile_label = _compute_profile_label(compute_profile)
    note = str(body.note or "").strip() or None
    policy_defaults = _peer_admission_policy_defaults(compute_profile)
    allow_inference_execution = (
        body.allow_inference_execution
        if body.allow_inference_execution is not None
        else policy_defaults["allow_inference_execution"]
    )
    allow_adapter_generation = (
        body.allow_adapter_generation
        if body.allow_adapter_generation is not None
        else policy_defaults["allow_adapter_generation"]
    )
    allow_adapter_mount_access = (
        body.allow_adapter_mount_access
        if body.allow_adapter_mount_access is not None
        else policy_defaults["allow_adapter_mount_access"]
    )
    allow_reciprocal_compute = (
        body.allow_reciprocal_compute
        if body.allow_reciprocal_compute is not None
        else policy_defaults["allow_reciprocal_compute"]
    )

    profile_name: str | None = None
    profile_id: UUID | None = None
    if body.business_profile_id:
        profile = await authorize_business_profile_access_or_superadmin(
            db=db,
            business_profile_id=body.business_profile_id,
            current_user=current_user,
        )
        profile_id = body.business_profile_id
        profile_name = str(profile.name or "").strip() or None
        await _ensure_adaptive_compute_accessible(
            db=db,
            business_profile_id=profile_id,
            current_user=current_user,
        )

    device_result = await db.execute(select(Device).where(Device.peer_id == normalized_peer_id))
    device = device_result.scalar_one_or_none()
    admission: PeerAdmission | None = None
    if profile_id is not None:
        admission_result = await db.execute(
            select(PeerAdmission).where(
                PeerAdmission.business_profile_id == profile_id,
                PeerAdmission.peer_id == normalized_peer_id,
            )
        )
        admission = admission_result.scalar_one_or_none()
        if admission is None:
            admission = PeerAdmission(
                id=uuid4(),
                device_id=device.id if device else None,
                business_profile_id=profile_id,
                requested_by_user_id=user_id,
                approved_by_user_id=None,
                peer_id=normalized_peer_id,
                peer_label=normalized_label,
                peer_role=normalized_role,
                compute_profile=compute_profile,
                status=PeerAdmissionStatus.REQUESTED.value,
                note=note,
                deep_link_path=deep_link_path,
                requested_at=datetime.utcnow(),
                allow_inference_execution=allow_inference_execution,
                allow_adapter_generation=allow_adapter_generation,
                allow_adapter_mount_access=allow_adapter_mount_access,
                allow_reciprocal_compute=allow_reciprocal_compute,
            )
            db.add(admission)
        else:
            admission.device_id = device.id if device else admission.device_id
            admission.requested_by_user_id = user_id
            admission.peer_label = normalized_label
            admission.peer_role = normalized_role
            admission.compute_profile = compute_profile
            admission.note = note
            admission.deep_link_path = deep_link_path
            admission.requested_at = datetime.utcnow()
            admission.allow_inference_execution = allow_inference_execution
            admission.allow_adapter_generation = allow_adapter_generation
            admission.allow_adapter_mount_access = allow_adapter_mount_access
            admission.allow_reciprocal_compute = allow_reciprocal_compute
            if admission.status != PeerAdmissionStatus.ADMITTED.value:
                admission.status = PeerAdmissionStatus.REQUESTED.value
                admission.approved_by_user_id = None
                admission.reviewed_at = None
        await db.commit()
        await db.refresh(admission)

    requester_label = (
        _current_user_name(current_user)
        or _current_user_email(current_user)
        or "A teammate"
    )
    workspace_label = profile_name or "this workspace"
    role_label = normalized_role.replace("_", " ").strip()
    message = (
        f"{requester_label} requested a {role_label} peer for {compute_profile_label} in {workspace_label}."
    )
    if note:
        message = f"{message} Note: {note}"

    notification_data = {
        "target_type": "peer_admission_request",
        "deep_link_path": deep_link_path,
        "peer_admission_request": {
            "requested_by_user_id": str(user_id),
            "requested_by_label": requester_label,
            "admission_id": str(admission.id) if admission else None,
            "business_profile_id": str(body.business_profile_id) if body.business_profile_id else None,
            "business_profile_name": profile_name,
            "peer_id": normalized_peer_id,
            "peer_label": normalized_label,
            "peer_role": normalized_role,
            "compute_profile": compute_profile,
            "compute_profile_label": compute_profile_label,
            "note": note,
            "allow_inference_execution": allow_inference_execution,
            "allow_adapter_generation": allow_adapter_generation,
            "allow_adapter_mount_access": allow_adapter_mount_access,
            "allow_reciprocal_compute": allow_reciprocal_compute,
            "requested_at": datetime.utcnow().isoformat(),
        },
    }

    if body.business_profile_id:
        notifications = await notify_profile_members(
            db=db,
            business_profile_id=body.business_profile_id,
            notification_type=NotificationType.PEER_ADMISSION_REQUESTED.value,
            title="Peer admission requested",
            message=message,
            priority=NotificationPriority.HIGH.value,
            data=notification_data,
        )
    else:
        notification = await create_notification(
            db=db,
            user_id=user_id,
            notification_type=NotificationType.PEER_ADMISSION_REQUESTED.value,
            title="Peer admission requested",
            message=message,
            priority=NotificationPriority.HIGH.value,
            data=notification_data,
        )
        notifications = [notification]

    return PeerAdmissionResponse(
        status="requested",
        admission_id=str(admission.id) if admission else None,
        notifications_created=len(notifications),
        peer_id=normalized_peer_id,
        peer_label=normalized_label,
        compute_profile=compute_profile,
        deep_link_path=deep_link_path,
        allow_inference_execution=allow_inference_execution,
        allow_adapter_generation=allow_adapter_generation,
        allow_adapter_mount_access=allow_adapter_mount_access,
        allow_reciprocal_compute=allow_reciprocal_compute,
    )
