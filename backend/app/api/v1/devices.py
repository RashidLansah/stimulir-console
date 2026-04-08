"""Device registration and management for HybrIE p2p mesh."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_async_session
from app.models.device import Device
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter()


class DeviceRegisterRequest(BaseModel):
    peer_id: str = Field(..., min_length=1, max_length=128)
    hostname: Optional[str] = None
    role: str = Field(default="desktop")
    tailscale_ip: Optional[str] = None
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
        existing.tailscale_ip = body.tailscale_ip or existing.tailscale_ip
        existing.has_gpu = body.has_gpu
        existing.has_d2l_bridge = body.has_d2l_bridge
        existing.has_embedded_llm = body.has_embedded_llm
        existing.total_memory_gb = body.total_memory_gb
        existing.capabilities_json = body.capabilities
        existing.last_seen_at = datetime.utcnow()
        existing.active = True
        await db.commit()
        await db.refresh(existing)
        return _device_response(existing)

    device = Device(
        user_id=user.id,
        peer_id=body.peer_id,
        hostname=body.hostname,
        role=body.role,
        tailscale_ip=body.tailscale_ip,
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
