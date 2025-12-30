from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
import uuid
from datetime import datetime

from app.core.database import get_db
from app.models.user import User
from app.api.deps import get_current_user
from pydantic import BaseModel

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

@router.post("/sync", response_model=UserOut)
async def sync_user(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Syncs the authenticated Supabase user to the local database.
    Creates the user if they don't exist, or updates them if they do.
    """
    user_id = uuid.UUID(current_user["id"])
    email = current_user["email"]
    
    # Extract metadata from Supabase token
    metadata = current_user.get("metadata", {})
    full_name = metadata.get("full_name") or metadata.get("name")
    avatar_url = metadata.get("avatar_url") or metadata.get("picture")

    # Check if user exists
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()

    if db_user:
        # Update existing user
        db_user.email = email
        db_user.full_name = full_name
        db_user.avatar_url = avatar_url
        db_user.updated_at = datetime.utcnow()
    else:
        # Create new user
        # Check if this is the first user or a special email to make superadmin
        is_first_user = (await db.execute(select(func.count(User.id)))).scalar() == 0
        
        db_user = User(
            id=user_id,
            email=email,
            full_name=full_name,
            avatar_url=avatar_url,
            is_superadmin=is_first_user # First user becomes superadmin for setup
        )
        db.add(db_user)

    await db.commit()
    await db.refresh(db_user)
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

