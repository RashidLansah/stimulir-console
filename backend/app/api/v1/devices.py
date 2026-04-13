"""Device registration and management for HybrIE p2p mesh."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import httpx

from app.api.deps import get_current_user
from app.core.database import get_async_session
from app.models.device import Device
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter()

HYBRIE_INTERNAL_URL = os.getenv("HYBRIE_INTERNAL_URL", "http://localhost:8001")


async def _forward_peer_to_hybrie(
    endpoint_id: str,
    hostname: str,
    role: str,
    has_d2l_bridge: bool,
    has_gpu: bool,
) -> None:
    """Forward a peer registration to cloud HybrIE so it can dispatch work."""
    if not endpoint_id:
        return
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{HYBRIE_INTERNAL_URL}/v1/peers/register",
                json={
                    "endpoint_id": endpoint_id,
                    "hostname": hostname or "",
                    "role": role or "desktop",
                    "has_d2l_bridge": has_d2l_bridge,
                    "has_gpu": has_gpu,
                },
            )
    except Exception as exc:
        logger.warning("Failed to forward peer registration to HybrIE: %s", exc)


class DeviceRegisterRequest(BaseModel):
    peer_id: str = Field(..., min_length=1, max_length=128)
    hostname: Optional[str] = None
    role: str = Field(default="desktop")
    endpoint_id: Optional[str] = None
    has_gpu: bool = False
    has_d2l_bridge: bool = False
    has_embedded_llm: bool = False
    total_memory_gb: Optional[float] = None
    capabilities: Optional[dict[str, Any]] = None


class DeviceResponse(BaseModel):
    id: str
    peer_id: str
    hostname: Optional[str]
    role: str
    active: bool
    has_gpu: bool
    has_d2l_bridge: bool
    has_embedded_llm: bool
    total_memory_gb: Optional[float]
    last_seen_at: Optional[str]
    registered_at: str

    class Config:
        from_attributes = True


class DeviceHeartbeatRequest(BaseModel):
    has_gpu: Optional[bool] = None
    has_d2l_bridge: Optional[bool] = None
    has_embedded_llm: Optional[bool] = None
    total_memory_gb: Optional[float] = None


def _device_response(device: Device) -> DeviceResponse:
    return DeviceResponse(
        id=str(device.id),
        peer_id=device.peer_id,
        hostname=device.hostname,
        role=device.role,
        active=device.active,
        has_gpu=device.has_gpu,
        has_d2l_bridge=device.has_d2l_bridge,
        has_embedded_llm=device.has_embedded_llm,
        total_memory_gb=device.total_memory_gb,
        last_seen_at=device.last_seen_at.isoformat() if device.last_seen_at else None,
        registered_at=device.registered_at.isoformat() if device.registered_at else "",
    )


@router.post("/register", response_model=DeviceResponse)
async def register_device(
    body: DeviceRegisterRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    result = await db.execute(
        select(Device).where(Device.peer_id == body.peer_id)
    )
    existing = result.scalar_one_or_none()

    if existing:
        existing.hostname = body.hostname or existing.hostname
        existing.role = body.role
        existing.endpoint_id = body.endpoint_id or existing.endpoint_id
        existing.has_gpu = body.has_gpu
        existing.has_d2l_bridge = body.has_d2l_bridge
        existing.has_embedded_llm = body.has_embedded_llm
        existing.total_memory_gb = body.total_memory_gb
        existing.capabilities_json = body.capabilities
        existing.last_seen_at = datetime.utcnow()
        existing.active = True
        await db.commit()
        await db.refresh(existing)

        # Forward to cloud HybrIE for peer discovery
        await _forward_peer_to_hybrie(
            endpoint_id=existing.endpoint_id or "",
            hostname=existing.hostname or "",
            role=existing.role,
            has_d2l_bridge=existing.has_d2l_bridge,
            has_gpu=existing.has_gpu,
        )

        return _device_response(existing)

    device = Device(
        user_id=user.id,
        peer_id=body.peer_id,
        hostname=body.hostname,
        role=body.role,
        endpoint_id=body.endpoint_id,
        has_gpu=body.has_gpu,
        has_d2l_bridge=body.has_d2l_bridge,
        has_embedded_llm=body.has_embedded_llm,
        total_memory_gb=body.total_memory_gb,
        capabilities_json=body.capabilities,
        last_seen_at=datetime.utcnow(),
        active=True,
    )
    db.add(device)
    await db.commit()
    await db.refresh(device)

    # Forward to cloud HybrIE for peer discovery
    await _forward_peer_to_hybrie(
        endpoint_id=device.endpoint_id or "",
        hostname=device.hostname or "",
        role=device.role,
        has_d2l_bridge=device.has_d2l_bridge,
        has_gpu=device.has_gpu,
    )

    return _device_response(device)


@router.get("", response_model=list[DeviceResponse])
async def list_devices(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    result = await db.execute(
        select(Device).where(Device.user_id == user.id, Device.active.is_(True))
    )
    return [_device_response(d) for d in result.scalars().all()]


@router.post("/{peer_id}/heartbeat", response_model=DeviceResponse)
async def device_heartbeat(
    peer_id: str,
    body: DeviceHeartbeatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    result = await db.execute(
        select(Device).where(Device.peer_id == peer_id, Device.user_id == user.id)
    )
    device = result.scalar_one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    device.last_seen_at = datetime.utcnow()
    if body.has_gpu is not None:
        device.has_gpu = body.has_gpu
    if body.has_d2l_bridge is not None:
        device.has_d2l_bridge = body.has_d2l_bridge
    if body.has_embedded_llm is not None:
        device.has_embedded_llm = body.has_embedded_llm
    if body.total_memory_gb is not None:
        device.total_memory_gb = body.total_memory_gb
    await db.commit()
    await db.refresh(device)

    # Forward heartbeat to cloud HybrIE to keep last_seen fresh
    await _forward_peer_to_hybrie(
        endpoint_id=device.endpoint_id or "",
        hostname=device.hostname or "",
        role=device.role or "desktop",
        has_d2l_bridge=device.has_d2l_bridge,
        has_gpu=device.has_gpu,
    )

    return _device_response(device)


@router.delete("/{peer_id}")
async def deactivate_device(
    peer_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    result = await db.execute(
        select(Device).where(Device.peer_id == peer_id, Device.user_id == user.id)
    )
    device = result.scalar_one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    device.active = False
    await db.commit()
    return {"status": "deactivated", "peer_id": peer_id}


@router.get("/hybrie/peers")
async def list_hybrie_peers(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Return peer topology for the current user's devices."""
    stmt = (
        select(Device)
        .where(
            Device.user_id == user["id"],
            Device.active.is_(True),
        )
        .order_by(Device.registered_at.desc())
    )
    result = await db.execute(stmt)
    devices = result.scalars().all()

    peers = []
    for d in devices:
        last_seen = d.last_seen_at or d.registered_at
        age_seconds = (datetime.utcnow() - last_seen).total_seconds() if last_seen else 999
        online = age_seconds < 120

        peers.append({
            "peerId": str(d.peer_id),
            "hostname": d.hostname or "Unknown",
            "role": d.role or "desktop",
            "status": "online" if online else "offline",
            "capabilities": {
                "hasGpu": d.has_gpu,
                "hasD2lBridge": d.has_d2l_bridge,
                "hasEmbeddedLlm": d.has_embedded_llm,
                "hasConditioning": False,
                "totalMemoryGb": d.total_memory_gb or 0,
                "availableMemoryGb": 0,
            },
            "adapterCount": 0,
            "latencyMs": None,
            "lastSeen": last_seen.isoformat() if last_seen else None,
        })

    return {"peers": peers, "p2p_enabled": len(peers) > 0}
