from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.notification_delivery import NotificationEndpoint

router = APIRouter()


class NotificationEndpointCreateRequest(BaseModel):
    platform: str = Field(..., description="ios | macos | web")
    channel: str = Field(default="apns", description="apns | email")
    token: str
    environment: str = Field(default="production", description="sandbox | production")
    business_profile_id: Optional[UUID] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class NotificationEndpointOut(BaseModel):
    id: UUID
    platform: str
    channel: str
    token: str
    environment: str
    business_profile_id: Optional[UUID]
    metadata: Dict[str, Any]
    is_active: bool
    endpoint_arn: Optional[str]
    last_seen_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


def _endpoint_to_out(endpoint: NotificationEndpoint) -> NotificationEndpointOut:
    return NotificationEndpointOut(
        id=endpoint.id,
        platform=endpoint.platform,
        channel=endpoint.channel,
        token=endpoint.token,
        environment=endpoint.environment,
        business_profile_id=endpoint.business_profile_id,
        metadata=endpoint.endpoint_metadata or {},
        is_active=endpoint.is_active,
        endpoint_arn=endpoint.endpoint_arn,
        last_seen_at=endpoint.last_seen_at,
        created_at=endpoint.created_at,
        updated_at=endpoint.updated_at,
    )


@router.post("/", response_model=NotificationEndpointOut)
async def register_notification_endpoint(
    request: NotificationEndpointCreateRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = UUID(current_user["id"])
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=request.business_profile_id,
        required=False,
        context="notification endpoint registration",
    )
    resolved_business_profile_id = scope.business_profile_id if scope else None

    existing_result = await db.execute(
        select(NotificationEndpoint).where(
            and_(
                NotificationEndpoint.user_id == user_id,
                NotificationEndpoint.channel == request.channel,
                NotificationEndpoint.token == request.token,
            )
        )
    )
    endpoint = existing_result.scalar_one_or_none()

    if endpoint:
        endpoint.platform = request.platform
        endpoint.environment = request.environment
        endpoint.business_profile_id = resolved_business_profile_id
        endpoint.endpoint_metadata = request.metadata
        endpoint.is_active = True
        endpoint.last_seen_at = datetime.utcnow()
    else:
        endpoint = NotificationEndpoint(
            user_id=user_id,
            business_profile_id=resolved_business_profile_id,
            platform=request.platform,
            channel=request.channel,
            token=request.token,
            environment=request.environment,
            endpoint_metadata=request.metadata,
            is_active=True,
            last_seen_at=datetime.utcnow(),
        )
        db.add(endpoint)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_result = await db.execute(
            select(NotificationEndpoint).where(
                and_(
                    NotificationEndpoint.user_id == user_id,
                    NotificationEndpoint.channel == request.channel,
                    NotificationEndpoint.token == request.token,
                )
            )
        )
        endpoint = existing_result.scalar_one_or_none()
        if endpoint is None:
            raise
        endpoint.platform = request.platform
        endpoint.environment = request.environment
        endpoint.business_profile_id = resolved_business_profile_id
        endpoint.endpoint_metadata = request.metadata
        endpoint.is_active = True
        endpoint.last_seen_at = datetime.utcnow()
        await db.commit()

    await db.refresh(endpoint)
    return _endpoint_to_out(endpoint)


@router.get("/", response_model=List[NotificationEndpointOut])
async def list_notification_endpoints(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = UUID(current_user["id"])
    result = await db.execute(
        select(NotificationEndpoint)
        .where(NotificationEndpoint.user_id == user_id)
        .order_by(NotificationEndpoint.updated_at.desc())
    )
    return [_endpoint_to_out(endpoint) for endpoint in result.scalars().all()]


@router.delete("/{endpoint_id}")
async def revoke_notification_endpoint(
    endpoint_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = UUID(current_user["id"])
    result = await db.execute(
        select(NotificationEndpoint).where(
            and_(
                NotificationEndpoint.id == endpoint_id,
                NotificationEndpoint.user_id == user_id,
            )
        )
    )
    endpoint = result.scalar_one_or_none()
    if not endpoint:
        raise HTTPException(status_code=404, detail="Notification endpoint not found")

    endpoint.is_active = False
    endpoint.updated_at = datetime.utcnow()
    await db.commit()

    return {"status": "revoked", "endpoint_id": str(endpoint_id)}
