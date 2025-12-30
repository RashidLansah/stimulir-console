from supabase import create_client, Client
from app.core.config import settings
from typing import Optional

class AuthService:
    def __init__(self):
        self.supabase: Client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY
        )
    
    async def verify_token(self, token: str) -> Optional[dict]:
        """Verify Supabase JWT token"""
        try:
            user = self.supabase.auth.get_user(token)
            if not user or not user.user:
                return None
                
            return {
                "id": user.user.id,
                "email": user.user.email,
                "metadata": user.user.user_metadata
            }
        except Exception as e:
            # Log error in production
            return None
    
    async def get_current_user(self, token: str):
        """Get current user from token"""
        return await self.verify_token(token)
