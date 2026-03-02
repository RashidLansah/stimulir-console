from fastapi import Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional
import uuid

from app.core.database import get_db
from app.models.user import User, ProfileMember, UserRole
from app.api.deps import get_current_user


async def get_db_user(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve the authenticated app user from the local DB record."""
    user_id = uuid.UUID(current_user["id"])
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()
    if not db_user:
        email = str(current_user.get("email") or "").strip().lower()
        if email:
            by_email = await db.execute(select(User).where(func.lower(User.email) == email))
            db_user = by_email.scalar_one_or_none()
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user not found in local database",
        )
    return db_user


async def superadmin_only(
    db_user: User = Depends(get_db_user),
) -> User:
    """Explicit platform-admin gate. Does not imply tenant membership."""
    if not db_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires Superadmin privileges",
        )
    return db_user


async def get_user_role_in_profile(
    profile_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Optional[str]:
    """Get the user's role in a specific business profile"""
    user_id = uuid.UUID(current_user["id"])

    # Check for membership in the specific profile
    result = await db.execute(
        select(ProfileMember).where(
            ProfileMember.profile_id == profile_id,
            ProfileMember.user_id == user_id
        )
    )
    membership = result.scalar_one_or_none()

    if membership:
        return membership.role

    # Fallback for cross-environment clones where auth UUID differs but email matches.
    email = str(current_user.get("email") or "").strip().lower()
    if email:
        user_result = await db.execute(select(User).where(func.lower(User.email) == email))
        local_user = user_result.scalar_one_or_none()
        if local_user and local_user.id != user_id:
            fallback_membership_result = await db.execute(
                select(ProfileMember).where(
                    ProfileMember.profile_id == profile_id,
                    ProfileMember.user_id == local_user.id,
                )
            )
            fallback_membership = fallback_membership_result.scalar_one_or_none()
            if fallback_membership:
                return fallback_membership.role

    return None

def requires_role(allowed_roles: List[str], allow_superadmin: bool = False):
    """
    Dependency factory to restrict access based on roles.
    Tenant resources should default to membership-only authorization.
    """
    async def role_checker(
        profile_id: uuid.UUID,
        role: Optional[str] = Depends(get_user_role_in_profile),
        db_user: User = Depends(get_db_user),
    ):
        if not role:
            if allow_superadmin and db_user.is_superadmin:
                return True
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not a member of this business profile"
            )

        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' does not have permission for this action. Required: {allowed_roles}"
            )

        return True

    return role_checker

# Predefined role dependencies
verify_permission = requires_role([UserRole.OWNER.value, UserRole.ACCOUNTANT.value, UserRole.STAFF.value])
admin_permission = requires_role([UserRole.OWNER.value, UserRole.ACCOUNTANT.value])
owner_permission = requires_role([UserRole.OWNER.value])
