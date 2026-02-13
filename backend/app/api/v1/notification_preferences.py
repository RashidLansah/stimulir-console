from datetime import datetime
from typing import Any, Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.database import get_db
from app.models.notification_delivery import NotificationPreference

router = APIRouter()


class NotificationPreferenceOut(BaseModel):
    push_enabled: bool
    email_fallback_enabled: bool
    quiet_hours: Dict[str, Any]
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class NotificationPreferenceUpdateRequest(BaseModel):
    push_enabled: Optional[bool] = None
    email_fallback_enabled: Optional[bool] = None
    quiet_hours: Optional[Dict[str, Any]] = Field(default=None)


async def _get_or_create_preference(db: AsyncSession, user_id: UUID) -> NotificationPreference:
    result = await db.execute(
        select(NotificationPreference).where(NotificationPreference.user_id == user_id)
    )
    preference = result.scalar_one_or_none()
    if preference:
        return preference

    preference = NotificationPreference(
        user_id=user_id,
        push_enabled=True,
        email_fallback_enabled=settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK,
        quiet_hours={},
    )
    db.add(preference)
    await db.commit()
    await db.refresh(preference)
    return preference


@router.get("/", response_model=NotificationPreferenceOut)
async def get_notification_preferences(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = UUID(current_user["id"])
    preference = await _get_or_create_preference(db, user_id)
    return preference


@router.put("/", response_model=NotificationPreferenceOut)
async def update_notification_preferences(
    request: NotificationPreferenceUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = UUID(current_user["id"])
    preference = await _get_or_create_preference(db, user_id)

    if request.push_enabled is not None:
        preference.push_enabled = request.push_enabled
    if request.email_fallback_enabled is not None:
        preference.email_fallback_enabled = request.email_fallback_enabled
    if request.quiet_hours is not None:
        preference.quiet_hours = request.quiet_hours
    preference.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(preference)
    return preference
