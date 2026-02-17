from datetime import datetime
from typing import Any, Dict
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import get_current_user
from app.core.database import get_async_session, get_db
from app.models.notification import NotificationType
from app.models.user import SignupStatus, User
from app.services.avatar_sync import avatar_sync_service
from app.api.v1.notifications import create_notification
from app.core.config import settings
from pydantic import BaseModel
from fastapi import BackgroundTasks

logger = logging.getLogger(__name__)

router = APIRouter()


class UserSync(BaseModel):
    id: str
    email: str
    full_name: str | None = None
    avatar_url: str | None = None


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    avatar_url: str | None
    is_superadmin: bool
    signup_status: str
    signup_business_name: str | None
    signup_industry: str | None
    signup_job_role: str | None
    signup_requested_at: datetime | None
    approval_requested_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    approval_notes: str | None
    created_at: datetime
    updated_at: datetime | None

    class Config:
        from_attributes = True


def _extract_signup_metadata(metadata: Dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    business_name = metadata.get("signup_business_name") or metadata.get("business_name")
    industry = metadata.get("signup_industry") or metadata.get("industry")
    job_role = metadata.get("signup_job_role") or metadata.get("job_role")

    return (
        str(business_name).strip() if isinstance(business_name, str) else None,
        str(industry).strip() if isinstance(industry, str) else None,
        str(job_role).strip() if isinstance(job_role, str) else None,
    )


def _normalize_signup_field(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip()
    return cleaned or None


async def _request_signup_admin_review(db: AsyncSession, user: User) -> None:
    """Queue one-time approval request notifications for all superadmins."""
    if user.approval_requested_at is not None:
        return

    result = await db.execute(select(User).where(User.is_superadmin.is_(True)))
    superadmins = result.scalars().all()

    if not superadmins:
        logger.info("No superadmins found to notify for signup request user_id=%s", user.id)
        return

    user.approval_requested_at = datetime.utcnow()

    for admin in superadmins:
        if admin.id == user.id:
            continue
        try:
            await create_notification(
                db=db,
                user_id=admin.id,
                notification_type=NotificationType.USER_SIGNUP_APPROVAL_REQUESTED.value,
                title="New user signup waiting for approval",
                message=f"{user.email} requested access to Stimulir.",
                data={
                    "signup_user_id": str(user.id),
                    "signup_email": user.email,
                    "signup_business_name": user.signup_business_name,
                    "signup_industry": user.signup_industry,
                    "signup_job_role": user.signup_job_role,
                    "signup_requested_at": user.signup_requested_at.isoformat() if user.signup_requested_at else None,
                    "app_url": str(settings.APP_BASE_URL).rstrip("/"),
                    "admin_url": "/admin/signup-requests",
                },
            )
        except Exception as exc:
            logger.warning(
                "Failed to queue signup request notification for admin=%s user=%s: %s",
                admin.id,
                user.id,
                exc,
            )


async def _sync_avatar_background(user_id: uuid.UUID, original_url: str):
    """Background task to sync avatar to Supabase Storage."""
    try:
        cached_url = await avatar_sync_service.sync_avatar(user_id, original_url)
        if cached_url:
            async with get_async_session() as db:
                result = await db.execute(select(User).where(User.id == user_id))
                user = result.scalar_one_or_none()
                if user:
                    user.avatar_url = cached_url
                    user.avatar_synced_at = datetime.utcnow()
                    await db.commit()
                    logger.info("Avatar cached for user %s", user_id)
    except Exception as e:
        logger.exception("Failed to sync avatar for user %s: %s", user_id, e)


@router.post("/sync", response_model=UserOut)
async def sync_user(
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Syncs the authenticated Supabase user to the local database.
    Creates the user if they don't exist, or updates them if they do.
    Also caches avatar to Supabase Storage to avoid Google CDN rate limiting.
    """
    user_id = uuid.UUID(current_user["id"])
    email = current_user["email"]

    # Extract metadata from Supabase token
    metadata = current_user.get("metadata", {}) or {}
    full_name = metadata.get("full_name") or metadata.get("name")
    original_avatar_url = metadata.get("avatar_url") or metadata.get("picture")
    signup_business_name, signup_industry, signup_job_role = _extract_signup_metadata(metadata)

    # Check if user exists
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()

    should_sync_avatar = False

    if db_user:
        # Update existing user
        db_user.email = email
        db_user.full_name = full_name
        db_user.updated_at = datetime.utcnow()

        # Check if avatar needs syncing
        should_sync_avatar = avatar_sync_service.should_sync_avatar(
            original_avatar_url=original_avatar_url,
            current_original_url=db_user.original_avatar_url,
            avatar_synced_at=db_user.avatar_synced_at,
        )

        # Update original URL tracking
        db_user.original_avatar_url = original_avatar_url

        # If no cached avatar yet, use original temporarily
        if not db_user.avatar_url and original_avatar_url:
            db_user.avatar_url = original_avatar_url

        if signup_business_name is not None:
            db_user.signup_business_name = signup_business_name
            db_user.signup_requested_at = db_user.signup_requested_at or datetime.utcnow()
        if signup_industry is not None:
            db_user.signup_industry = signup_industry
        if signup_job_role is not None:
            db_user.signup_job_role = signup_job_role

        if db_user.signup_status is None:
            db_user.signup_status = (
                SignupStatus.APPROVED.value
                if db_user.is_superadmin
                else SignupStatus.PENDING_APPROVAL.value
            )

        if db_user.signup_status == SignupStatus.PENDING_APPROVAL.value and db_user.signup_requested_at is None:
            db_user.signup_requested_at = datetime.utcnow()
    else:
        # Create new user
        is_first_user = (await db.execute(select(func.count(User.id)))).scalar() == 0
        signup_status = (
            SignupStatus.APPROVED.value if is_first_user else SignupStatus.PENDING_APPROVAL.value
        )

        db_user = User(
            id=user_id,
            email=email,
            full_name=full_name,
            avatar_url=original_avatar_url,
            original_avatar_url=original_avatar_url,
            is_superadmin=is_first_user,
            signup_status=signup_status,
            signup_business_name=_normalize_signup_field(signup_business_name),
            signup_industry=_normalize_signup_field(signup_industry),
            signup_job_role=_normalize_signup_field(signup_job_role),
            signup_requested_at=datetime.utcnow() if signup_status == SignupStatus.PENDING_APPROVAL.value else None,
        )
        if is_first_user:
            db_user.approved_at = datetime.utcnow()
        db.add(db_user)
        should_sync_avatar = bool(original_avatar_url)

    # Only notify superadmins once we have the minimum context needed to review.
    # This prevents OAuth users (Google) from triggering an incomplete approval request
    # before they fill in business details.
    has_required_signup_details = bool(
        (db_user.signup_business_name or "").strip()
        and (db_user.signup_industry or "").strip()
        and (db_user.signup_job_role or "").strip()
    )
    if (
        has_required_signup_details
        and db_user.signup_status == SignupStatus.PENDING_APPROVAL.value
        and db_user.approval_requested_at is None
    ):
        await _request_signup_admin_review(db, db_user)

    await db.commit()
    await db.refresh(db_user)

    # Sync avatar in background (don't block the response)
    if should_sync_avatar and original_avatar_url:
        background_tasks.add_task(_sync_avatar_background, user_id, original_avatar_url)

    return db_user


@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current authenticated user from local DB"""
    user_id = uuid.UUID(current_user["id"])
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()

    if not db_user:
        # If not found locally but authenticated, we should probably sync
        # But for now, 404
        raise HTTPException(status_code=404, detail="User not found in local DB. Please sync.")

    return db_user
