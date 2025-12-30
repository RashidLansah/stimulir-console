from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional
import uuid

from app.core.database import get_db
from app.models.user import User, ProfileMember, UserRole
from app.api.deps import get_current_user

async def get_user_role_in_profile(
    profile_id: uuid.UUID,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Optional[str]:
    """Get the user's role in a specific business profile"""
    user_id = uuid.UUID(current_user["id"])
    
    # Check if user is superadmin (they have all permissions)
    result = await db.execute(select(User).where(User.id == user_id))
    db_user = result.scalar_one_or_none()
    if db_user and db_user.is_superadmin:
        return "superadmin"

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
    
    return None

def requires_role(allowed_roles: List[str]):
    """
    Dependency factory to restrict access based on roles.
    Includes support for global 'superadmin' role.
    """
    async def role_checker(
        profile_id: uuid.UUID,
        role: str = Depends(get_user_role_in_profile)
    ):
        if not role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not a member of this business profile"
            )
        
        if role == "superadmin":
            return True
            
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

