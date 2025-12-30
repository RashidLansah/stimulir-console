import asyncio
import sys
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import AsyncSessionLocal
from app.models.user import User, ProfileMember, UserRole
from app.models.task import BusinessProfile

async def promote_user(email: str):
    async with AsyncSessionLocal() as session:
        # 1. Find the user
        result = await session.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        
        if not user:
            print(f"❌ User with email {email} not found in database.")
            print("Please sign in to the application once first to sync your account.")
            return

        # 2. Make Superadmin
        user.is_superadmin = True
        print(f"✅ User {email} promoted to Superadmin.")

        # 3. Link to all existing businesses as OWNER
        result = await session.execute(select(BusinessProfile))
        profiles = result.scalars().all()
        
        for profile in profiles:
            # Check if already a member
            m_result = await session.execute(
                select(ProfileMember).where(
                    ProfileMember.profile_id == profile.id,
                    ProfileMember.user_id == user.id
                )
            )
            if not m_result.scalar_one_or_none():
                membership = ProfileMember(
                    profile_id=profile.id,
                    user_id=user.id,
                    role=UserRole.OWNER.value
                )
                session.add(membership)
                print(f"🔗 Linked to business: {profile.name} as OWNER")

        await session.commit()
        print("\n✨ All set! Please refresh your browser.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python app/scripts/promote_user.py <email>")
    else:
        email = sys.argv[1]
        asyncio.run(promote_user(email))

