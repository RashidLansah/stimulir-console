from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.v1.notifications import create_notification
from app.core.config import settings
from app.models.notification import NotificationType
from app.models.notification_delivery import NotificationChannel, NotificationOutbox, NotificationOutboxStatus
from app.models.signup_action_token import SignupActionToken, SignupActionType
from app.models.user import SignupStatus, User
from app.services.notification_dispatcher import process_outbox_item

logger = logging.getLogger(__name__)


def has_required_signup_details(user: User) -> bool:
    return bool(
        (user.signup_business_name or "").strip()
        and (user.signup_industry or "").strip()
        and (user.signup_job_role or "").strip()
    )


def get_missing_signup_fields(user: User) -> list[str]:
    missing: list[str] = []
    if not (user.signup_business_name or "").strip():
        missing.append("business_name")
    if not (user.signup_industry or "").strip():
        missing.append("industry")
    if not (user.signup_job_role or "").strip():
        missing.append("job_role")
    return missing


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def build_signup_action_url(raw_token: str, action: SignupActionType) -> str:
    base = (settings.BACKEND_PUBLIC_ORIGIN or "").strip().rstrip("/")
    return f"{base}/api/v1/admin/signup-actions/{raw_token}/{action.value}"


def details_reminder_due(user: User, now: datetime | None = None) -> bool:
    if user.signup_status != SignupStatus.PENDING_APPROVAL.value:
        return False
    if user.signup_requested_at is None:
        return False
    if has_required_signup_details(user):
        return False

    now = now or datetime.utcnow()
    reminder_count = int(user.details_reminder_count or 0)

    first_days = max(1, int(getattr(settings, "SIGNUP_DETAILS_REMINDER_FIRST_DAYS", 2)))
    second_days = max(first_days + 1, int(getattr(settings, "SIGNUP_DETAILS_REMINDER_SECOND_DAYS", 5)))

    if reminder_count <= 0:
        return now >= (user.signup_requested_at + timedelta(days=first_days))
    if reminder_count == 1:
        return now >= (user.signup_requested_at + timedelta(days=second_days))
    return False


def admin_review_nudge_due(user: User, now: datetime | None = None) -> bool:
    if user.signup_status != SignupStatus.PENDING_APPROVAL.value:
        return False
    if user.approval_requested_at is None:
        return False
    if not has_required_signup_details(user):
        return False

    now = now or datetime.utcnow()
    nudge_count = int(user.admin_nudge_count or 0)
    max_count = max(0, int(getattr(settings, "SIGNUP_ADMIN_NUDGE_MAX_COUNT", 3)))
    if nudge_count >= max_count:
        return False

    first_after_hours = max(1, int(getattr(settings, "SIGNUP_ADMIN_NUDGE_AFTER_HOURS", 48)))
    if nudge_count == 0:
        return now >= (user.approval_requested_at + timedelta(hours=first_after_hours))

    last_nudged = user.admin_last_nudged_at or user.approval_requested_at
    return now >= (last_nudged + timedelta(hours=24))


async def create_signup_action_token(
    db: AsyncSession,
    *,
    signup_user_id: uuid.UUID,
    admin_user_id: uuid.UUID | None,
    action: SignupActionType,
    ttl_hours: int | None = None,
) -> str:
    hours = ttl_hours if ttl_hours is not None else int(getattr(settings, "SIGNUP_ACTION_TOKEN_TTL_HOURS", 72))
    expires_at = datetime.utcnow() + timedelta(hours=max(1, hours))
    raw_token = secrets.token_urlsafe(32)

    db.add(
        SignupActionToken(
            token_hash=_hash_token(raw_token),
            action=action.value,
            signup_user_id=signup_user_id,
            admin_user_id=admin_user_id,
            expires_at=expires_at,
        )
    )
    await db.flush()
    return raw_token


async def consume_signup_action_token(
    db: AsyncSession,
    *,
    raw_token: str,
    action: SignupActionType,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[SignupActionToken | None, str | None]:
    token_hash = _hash_token(raw_token)
    result = await db.execute(
        select(SignupActionToken)
        .where(SignupActionToken.token_hash == token_hash)
        .with_for_update()
    )
    token = result.scalar_one_or_none()
    if token is None:
        return None, "invalid_token"
    if token.action != action.value:
        return None, "action_mismatch"
    if token.used_at is not None:
        return None, "token_already_used"
    if token.expires_at < datetime.utcnow():
        return None, "token_expired"

    token.used_at = datetime.utcnow()
    token.used_by_user_id = actor_user_id
    return token, None


async def queue_admin_signup_review_notifications(
    db: AsyncSession,
    user: User,
    *,
    reminder: bool = False,
) -> int:
    if user.signup_status != SignupStatus.PENDING_APPROVAL.value:
        return 0
    if not has_required_signup_details(user):
        return 0
    if not reminder and user.approval_requested_at is not None:
        return 0

    result = await db.execute(select(User).where(User.is_superadmin.is_(True)))
    superadmins = result.scalars().all()
    if not superadmins:
        return 0

    now = datetime.utcnow()
    if not reminder:
        user.approval_requested_at = now

    sent = 0
    for admin in superadmins:
        if admin.id == user.id:
            continue

        approve_token = await create_signup_action_token(
            db,
            signup_user_id=user.id,
            admin_user_id=admin.id,
            action=SignupActionType.APPROVE,
        )
        reject_token = await create_signup_action_token(
            db,
            signup_user_id=user.id,
            admin_user_id=admin.id,
            action=SignupActionType.REJECT,
        )

        title = "Pending signup still needs approval" if reminder else "New user signup waiting for approval"
        message = (
            f"{user.email} is still waiting for approval."
            if reminder
            else f"{user.email} requested access to Stimulir."
        )
        notification_type = (
            NotificationType.ADMIN_SIGNUP_REVIEW_REMINDER.value
            if reminder
            else NotificationType.USER_SIGNUP_APPROVAL_REQUESTED.value
        )

        try:
            notification = await create_notification(
                db=db,
                user_id=admin.id,
                notification_type=notification_type,
                title=title,
                message=message,
                data={
                    "signup_user_id": str(user.id),
                    "signup_email": user.email,
                    "signup_business_name": user.signup_business_name,
                    "signup_industry": user.signup_industry,
                    "signup_job_role": user.signup_job_role,
                    "signup_requested_at": user.signup_requested_at.isoformat() if user.signup_requested_at else None,
                    "approval_requested_at": user.approval_requested_at.isoformat() if user.approval_requested_at else None,
                    "approve_url": build_signup_action_url(approve_token, SignupActionType.APPROVE),
                    "reject_url": build_signup_action_url(reject_token, SignupActionType.REJECT),
                    "app_url": str(settings.APP_BASE_URL).rstrip("/"),
                    "admin_url": "/admin/users",
                },
            )
            await _dispatch_signup_review_email_outbox_now(db, notification_id=getattr(notification, "id", None))
            sent += 1
        except Exception as exc:
            logger.warning(
                "Failed to queue admin signup review notification admin=%s user=%s reminder=%s error=%s",
                admin.id,
                user.id,
                reminder,
                exc,
            )
    if reminder and sent > 0:
        user.admin_nudge_count = int(user.admin_nudge_count or 0) + 1
        user.admin_last_nudged_at = now
    return sent


async def _dispatch_signup_review_email_outbox_now(
    db: AsyncSession,
    *,
    notification_id: uuid.UUID | None,
) -> None:
    if not notification_id:
        return

    outbox_result = await db.execute(
        select(NotificationOutbox.id).where(
            NotificationOutbox.notification_id == notification_id,
            NotificationOutbox.channel == NotificationChannel.EMAIL.value,
            NotificationOutbox.status.in_(
                [
                    NotificationOutboxStatus.PENDING.value,
                    NotificationOutboxStatus.FAILED.value,
                ]
            ),
        )
    )
    outbox_ids = list(outbox_result.scalars().all())
    for outbox_id in outbox_ids:
        try:
            await process_outbox_item(outbox_id)
        except Exception as exc:
            logger.warning(
                "Failed to process signup review email outbox id=%s notification_id=%s error=%s",
                outbox_id,
                notification_id,
                exc,
            )


async def queue_signup_details_reminder(db: AsyncSession, user: User) -> bool:
    if user.signup_status != SignupStatus.PENDING_APPROVAL.value:
        return False
    missing = get_missing_signup_fields(user)
    if not missing:
        return False

    reminder_time = datetime.utcnow()

    try:
        await create_notification(
            db=db,
            user_id=user.id,
            notification_type=NotificationType.USER_SIGNUP_DETAILS_REMINDER.value,
            title="Complete your signup details to continue",
            message="Add your business details so your signup can be reviewed.",
            data={
                "signup_status": user.signup_status,
                "missing_fields": missing,
                "details_url": "/signup/details",
                "app_url": str(settings.APP_BASE_URL).rstrip("/"),
            },
        )
        user.details_reminder_count = int(user.details_reminder_count or 0) + 1
        user.details_last_reminder_at = reminder_time
        return True
    except Exception as exc:
        logger.warning("Failed to queue signup details reminder for user=%s: %s", user.id, exc)
        return False


def signup_action_error_message(code: str | None) -> str:
    mapping: dict[str, str] = {
        "invalid_token": "This approval link is invalid.",
        "action_mismatch": "This action link does not match the requested action.",
        "token_already_used": "This approval link has already been used.",
        "token_expired": "This approval link has expired.",
    }
    return mapping.get(code or "", "Unable to process this approval link.")
