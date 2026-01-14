from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
import uuid
from datetime import datetime
import logging

from app.core.database import get_db, get_async_session
from app.models.user import User
from app.api.deps import get_current_user
from app.services.avatar_sync import avatar_sync_service
from pydantic import BaseModel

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
    created_at: datetime
    updated_at: datetime | None

    class Config:
        from_attributes = True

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
                    logger.info(f"Avatar cached for user {user_id}")
    except Exception as e:
        logger.exception(f"Failed to sync avatar for user {user_id}: {e}")


@router.post("/sync", response_model=UserOut)
async def sync_user(
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Syncs the authenticated Supabase user to the local database.
    Creates the user if they don't exist, or updates them if they do.
    Also caches avatar to Supabase Storage to avoid Google CDN rate limiting.
    """
    user_id = uuid.UUID(current_user["id"])
    email = current_user["email"]

    # Extract metadata from Supabase token
    metadata = current_user.get("metadata", {})
    full_name = metadata.get("full_name") or metadata.get("name")
    original_avatar_url = metadata.get("avatar_url") or metadata.get("picture")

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
    else:
        # Create new user
        is_first_user = (await db.execute(select(func.count(User.id)))).scalar() == 0

        db_user = User(
            id=user_id,
            email=email,
            full_name=full_name,
            avatar_url=original_avatar_url,  # Use original initially
            original_avatar_url=original_avatar_url,
            is_superadmin=is_first_user
        )
        db.add(db_user)
        should_sync_avatar = bool(original_avatar_url)

    await db.commit()
    await db.refresh(db_user)

    # Sync avatar in background (don't block the response)
    if should_sync_avatar and original_avatar_url:
        background_tasks.add_task(_sync_avatar_background, user_id, original_avatar_url)

    return db_user

@router.get("/me", response_model=UserOut)
async def get_me(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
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

