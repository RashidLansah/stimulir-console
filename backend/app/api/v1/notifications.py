"""
Notifications API for human review and context flows.

Endpoints:
- GET /notifications - List notifications for current user
- GET /notifications/unread-count - Get count of unread notifications
- POST /notifications/{id}/read - Mark notification as read
- POST /notifications/mark-all-read - Mark all notifications as read
- DELETE /notifications/{id} - Delete a notification
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, func, update
from app.core.database import get_db
from app.api import deps
from app.models.notification import Notification, NotificationPriority
from app.models.user import ProfileMember
from app.services.notification_delivery import enqueue_notification_for_delivery
from app.services.continuation import build_continuation_context
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from uuid import UUID
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


class NotificationOut(BaseModel):
    """Notification output model."""
    id: UUID
    type: str
    title: str
    message: Optional[str]
    priority: str
    task_id: Optional[UUID]
    context_request_id: Optional[UUID]
    business_profile_id: Optional[UUID]
    data: dict
    is_read: bool
    created_at: datetime

    class Config:
        from_attributes = True


class NotificationListResponse(BaseModel):
    """Response for notification list."""
    notifications: List[NotificationOut]
    total_count: int
    unread_count: int


class UnreadCountResponse(BaseModel):
    """Response for unread count."""
    count: int


class CreateNotificationRequest(BaseModel):
    """Request to create a notification (internal use)."""
    user_id: UUID
    business_profile_id: Optional[UUID] = None
    type: str
    title: str
    message: Optional[str] = None
    priority: str = NotificationPriority.NORMAL.value
    task_id: Optional[UUID] = None
    context_request_id: Optional[UUID] = None
    data: dict = {}

class NotificationOpenResponse(BaseModel):
    status: str
    notification_id: str
    deep_link_path: str
    continuation_context: dict


@router.get("/", response_model=NotificationListResponse)
async def list_notifications(
    business_profile_id: Optional[UUID] = None,
    unread_only: bool = False,
    limit: int = Query(default=50, le=100),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List notifications for the current user.

    Optionally filter by business profile and read status.
    """
    user_id = UUID(current_user["id"])

    # Build query
    conditions = [Notification.user_id == user_id]

    if business_profile_id:
        conditions.append(Notification.business_profile_id == business_profile_id)

    if unread_only:
        conditions.append(Notification.is_read.is_(False))

    # Get total and unread counts
    total_result = await db.execute(
        select(func.count(Notification.id)).where(
            Notification.user_id == user_id
        )
    )
    total_count = total_result.scalar() or 0

    unread_result = await db.execute(
        select(func.count(Notification.id)).where(
            and_(
                Notification.user_id == user_id,
                Notification.is_read.is_(False)
            )
        )
    )
    unread_count = unread_result.scalar() or 0

    # Get notifications
    result = await db.execute(
        select(Notification)
        .where(and_(*conditions))
        .order_by(Notification.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    notifications = result.scalars().all()

    return NotificationListResponse(
        notifications=[
            NotificationOut(
                id=n.id,
                type=n.type,
                title=n.title,
                message=n.message,
                priority=n.priority,
                task_id=n.task_id,
                context_request_id=n.context_request_id,
                business_profile_id=n.business_profile_id,
                data=n.data or {},
                is_read=n.is_read,
                created_at=n.created_at,
            )
            for n in notifications
        ],
        total_count=total_count,
        unread_count=unread_count,
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
async def get_unread_count(
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get count of unread notifications for the current user.
    """
    user_id = UUID(current_user["id"])

    conditions = [
        Notification.user_id == user_id,
        Notification.is_read.is_(False)
    ]

    if business_profile_id:
        conditions.append(Notification.business_profile_id == business_profile_id)

    result = await db.execute(
        select(func.count(Notification.id)).where(and_(*conditions))
    )
    count = result.scalar() or 0

    return UnreadCountResponse(count=count)


@router.post("/{notification_id}/read")
async def mark_notification_read(
    notification_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Mark a notification as read.
    """
    user_id = UUID(current_user["id"])

    result = await db.execute(
        select(Notification).where(
            and_(
                Notification.id == notification_id,
                Notification.user_id == user_id
            )
        )
    )
    notification = result.scalar_one_or_none()

    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = datetime.utcnow()
        await db.commit()

    return {"status": "read", "notification_id": str(notification_id)}

@router.post("/{notification_id}/open", response_model=NotificationOpenResponse)
async def open_notification(
    notification_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Resume from a notification.

    Marks the notification as read and returns a canonical deep-link path plus
    a continuation context payload for cross-device continuation.
    """
    user_id = UUID(current_user["id"])
    result = await db.execute(
        select(Notification).where(
            and_(
                Notification.id == notification_id,
                Notification.user_id == user_id,
            )
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = datetime.utcnow()
        await db.commit()

    data = notification.data or {}
    continuation = data.get("continuation_context") if isinstance(data, dict) else None
    deep_link_path = None
    if isinstance(data, dict):
        deep_link_path = data.get("deep_link_path")
    if not deep_link_path and notification.task_id:
        inferred_domain = None
        if isinstance(continuation, dict):
            inferred_domain = continuation.get("ops_domain")
        if inferred_domain in {"finance", "engineering", "growth"}:
            deep_link_path = f"/ops/{inferred_domain}/context/{notification.task_id}"
        else:
            deep_link_path = f"/ops/finance/context/{notification.task_id}"
    if not deep_link_path:
        deep_link_path = "/"

    if not isinstance(continuation, dict):
        continuation = {
            "task_id": str(notification.task_id) if notification.task_id else None,
            "business_profile_id": str(notification.business_profile_id) if notification.business_profile_id else None,
            "ops_domain": "finance",
            "latest_status": "",
            "last_actor": None,
            "next_recommended_action": "view",
            "deep_link_path": deep_link_path,
        }

    logger.info(
        "continuation_opened user=%s notification_id=%s task_id=%s",
        str(user_id),
        str(notification_id),
        str(notification.task_id) if notification.task_id else None,
    )

    return NotificationOpenResponse(
        status="opened",
        notification_id=str(notification_id),
        deep_link_path=str(deep_link_path),
        continuation_context=continuation,
    )


@router.post("/mark-all-read")
async def mark_all_notifications_read(
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Mark all notifications as read for the current user.
    """
    user_id = UUID(current_user["id"])

    conditions = [
        Notification.user_id == user_id,
        Notification.is_read.is_(False)
    ]

    if business_profile_id:
        conditions.append(Notification.business_profile_id == business_profile_id)

    await db.execute(
        update(Notification)
        .where(and_(*conditions))
        .values(is_read=True, read_at=datetime.utcnow())
    )
    await db.commit()

    return {"status": "all_read"}


class ClearAllResponse(BaseModel):
    """Response for clear all notifications."""
    status: str
    deleted_count: int


@router.delete("/clear-all", response_model=ClearAllResponse)
async def clear_all_notifications(
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Delete all notifications for the current user.

    Optionally filter by business profile to only clear notifications
    for a specific business.
    """
    from sqlalchemy import delete as sql_delete

    user_id = UUID(current_user["id"])

    conditions = [Notification.user_id == user_id]

    if business_profile_id:
        conditions.append(Notification.business_profile_id == business_profile_id)

    # Count before deleting
    count_result = await db.execute(
        select(func.count(Notification.id)).where(and_(*conditions))
    )
    deleted_count = count_result.scalar() or 0

    # Delete all matching notifications
    await db.execute(
        sql_delete(Notification).where(and_(*conditions))
    )
    await db.commit()

    logger.info(f"Cleared {deleted_count} notifications for user {user_id}")

    return ClearAllResponse(status="cleared", deleted_count=deleted_count)


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Delete a notification.
    """
    user_id = UUID(current_user["id"])

    result = await db.execute(
        select(Notification).where(
            and_(
                Notification.id == notification_id,
                Notification.user_id == user_id
            )
        )
    )
    notification = result.scalar_one_or_none()

    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")

    await db.delete(notification)
    await db.commit()

    return {"status": "deleted", "notification_id": str(notification_id)}


# =============================================================================
# Internal functions for creating notifications from events
# =============================================================================

async def create_notification(
    db: AsyncSession,
    user_id: UUID,
    notification_type: str,
    title: str,
    message: Optional[str] = None,
    priority: str = NotificationPriority.NORMAL.value,
    business_profile_id: Optional[UUID] = None,
    task_id: Optional[UUID] = None,
    context_request_id: Optional[UUID] = None,
    data: Optional[dict] = None,
) -> Notification:
    """
    Create a notification for a user.

    This is an internal function used by services to create notifications.
    """
    # v1 continuation metadata is stored in Notification.data so mobile/web can deep-link
    # even if push delivery is delayed.
    hydrated_data = dict(data or {})
    if task_id and isinstance(hydrated_data, dict):
        hydrated_data.setdefault("target_type", "task")
        hydrated_data.setdefault("target_id", str(task_id))
        hydrated_data.setdefault("deep_link_path", f"/ops/finance/context/{task_id}")

    notification = Notification(
        user_id=user_id,
        business_profile_id=business_profile_id,
        type=notification_type,
        title=title,
        message=message,
        priority=priority,
        task_id=task_id,
        context_request_id=context_request_id,
        data=hydrated_data,
    )
    db.add(notification)
    await db.flush()
    await db.refresh(notification)

    # Best-effort: attach a full continuation context card if task is present.
    if task_id:
        try:
            from app.models.task import Task

            task_result = await db.execute(select(Task).where(Task.id == task_id))
            task = task_result.scalar_one_or_none()
            if task:
                ctx = build_continuation_context(task)
                existing = notification.data or {}
                if isinstance(existing, dict):
                    existing["continuation_context"] = ctx.to_dict()
                    existing.setdefault("deep_link_path", ctx.deep_link_path)
                    existing.setdefault("target_type", "task")
                    existing.setdefault("target_id", str(task_id))
                    notification.data = existing
                    await db.flush()
        except Exception:
            # Continuation is best-effort; do not break notification creation.
            pass

    enqueued = await enqueue_notification_for_delivery(db, notification)
    await db.commit()

    logger.info(
        "Notification created: type=%s, user=%s, outbox_enqueued=%s",
        notification_type,
        user_id,
        enqueued,
    )
    return notification


async def notify_profile_members(
    db: AsyncSession,
    business_profile_id: UUID,
    notification_type: str,
    title: str,
    message: Optional[str] = None,
    priority: str = NotificationPriority.NORMAL.value,
    task_id: Optional[UUID] = None,
    context_request_id: Optional[UUID] = None,
    data: Optional[dict] = None,
    exclude_user_id: Optional[UUID] = None,
) -> List[Notification]:
    """
    Create notifications for all members of a business profile.

    Useful for notifying the team about new tasks, context requests, etc.
    """
    # Get all profile members
    result = await db.execute(
        select(ProfileMember.user_id).where(
            ProfileMember.profile_id == business_profile_id
        )
    )
    member_ids = result.scalars().all()

    notifications = []
    for user_id in member_ids:
        if exclude_user_id and user_id == exclude_user_id:
            continue

        notification = await create_notification(
            db=db,
            user_id=user_id,
            notification_type=notification_type,
            title=title,
            message=message,
            priority=priority,
            business_profile_id=business_profile_id,
            task_id=task_id,
            context_request_id=context_request_id,
            data=data or {},
        )
        notifications.append(notification)

    return notifications
