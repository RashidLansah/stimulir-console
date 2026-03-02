from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.notification import Notification
from app.models.notification import NotificationType
from app.models.notification_delivery import (
    NotificationChannel,
    NotificationEndpoint,
    NotificationOutbox,
    NotificationOutboxStatus,
    NotificationPreference,
)

logger = logging.getLogger(__name__)

_MANDATORY_EMAIL_NOTIFICATION_TYPES = {
    NotificationType.USER_SIGNUP_APPROVAL_REQUESTED.value,
    NotificationType.ADMIN_SIGNUP_REVIEW_REMINDER.value,
}


async def get_or_create_notification_preference(
    db: AsyncSession,
    user_id,
) -> NotificationPreference:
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
    await db.flush()
    return preference


def _build_payload(notification: Notification) -> dict:
    return {
        "notification_id": str(notification.id),
        "type": notification.type,
        "title": notification.title,
        "message": notification.message or "",
        "priority": notification.priority,
        "task_id": str(notification.task_id) if notification.task_id else None,
        "context_request_id": str(notification.context_request_id) if notification.context_request_id else None,
        "created_at": notification.created_at.isoformat() if notification.created_at else None,
        "data": notification.data or {},
    }


async def _enqueue_outbox_item(
    db: AsyncSession,
    notification: Notification,
    channel: NotificationChannel,
    endpoint: Optional[NotificationEndpoint],
    dedupe_suffix: str,
) -> bool:
    dedupe_key = f"{notification.id}:{channel.value}:{dedupe_suffix}"
    existing = await db.execute(
        select(NotificationOutbox.id).where(NotificationOutbox.dedupe_key == dedupe_key)
    )
    if existing.scalar_one_or_none():
        return False

    outbox = NotificationOutbox(
        notification_id=notification.id,
        user_id=notification.user_id,
        endpoint_id=endpoint.id if endpoint else None,
        channel=channel.value,
        status=NotificationOutboxStatus.PENDING.value,
        dedupe_key=dedupe_key,
        payload=_build_payload(notification),
        attempt_count=0,
        max_attempts=settings.NOTIFICATION_DISPATCHER_MAX_ATTEMPTS,
        next_attempt_at=datetime.utcnow(),
    )
    db.add(outbox)
    await db.flush()
    return True


async def enqueue_notification_for_delivery(
    db: AsyncSession,
    notification: Notification,
) -> int:
    """Create durable outbox rows for a newly created in-app notification."""
    preference = await get_or_create_notification_preference(db, notification.user_id)
    created = 0

    active_endpoints = []
    if preference.push_enabled:
        result = await db.execute(
            select(NotificationEndpoint).where(
                and_(
                    NotificationEndpoint.user_id == notification.user_id,
                    NotificationEndpoint.is_active.is_(True),
                    NotificationEndpoint.channel == NotificationChannel.APNS.value,
                )
            )
        )
        active_endpoints = list(result.scalars().all())

    for endpoint in active_endpoints:
        created += int(
            await _enqueue_outbox_item(
                db=db,
                notification=notification,
                channel=NotificationChannel.APNS,
                endpoint=endpoint,
                dedupe_suffix=str(endpoint.id),
            )
        )

    should_force_email = notification.type in _MANDATORY_EMAIL_NOTIFICATION_TYPES
    if (
        should_force_email
        or (
            created == 0
            and settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK
            and preference.email_fallback_enabled
        )
    ):
        created += int(
            await _enqueue_outbox_item(
                db=db,
                notification=notification,
                channel=NotificationChannel.EMAIL,
                endpoint=None,
                dedupe_suffix="fallback",
            )
        )

    return created


async def enqueue_email_fallback_for_outbox(
    db: AsyncSession,
    outbox: NotificationOutbox,
) -> bool:
    """Queue email fallback for a failed APNS outbox item."""
    if outbox.channel != NotificationChannel.APNS.value:
        return False
    if not settings.NOTIFICATION_DISPATCHER_ENABLE_EMAIL_FALLBACK:
        return False

    notification_result = await db.execute(
        select(Notification).where(Notification.id == outbox.notification_id)
    )
    notification = notification_result.scalar_one_or_none()
    if not notification:
        return False

    preference = await get_or_create_notification_preference(db, notification.user_id)
    if not preference.email_fallback_enabled:
        return False

    return await _enqueue_outbox_item(
        db=db,
        notification=notification,
        channel=NotificationChannel.EMAIL,
        endpoint=None,
        dedupe_suffix=f"fallback:{outbox.id}",
    )
