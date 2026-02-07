import logging
from supabase import create_client, Client
from app.core.config import settings
from typing import Optional

logger = logging.getLogger(__name__)

class AuthService:
    def __init__(self):
        self._init_error: Optional[str] = None
        self.supabase: Optional[Client] = None

        # Misconfig here previously caused request-time 500s for every authed endpoint.
        # Fail closed (treat as "not authenticated") but do not crash the request.
        supabase_url = getattr(settings, "SUPABASE_URL", "") or ""
        service_key = getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "") or ""

        if not supabase_url or not service_key:
            self._init_error = "Supabase auth not configured (missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY)"
            logger.error(self._init_error)
            return

        try:
            self.supabase = create_client(supabase_url, service_key)
        except Exception as e:
            self._init_error = f"Failed to initialize Supabase client: {e}"
            logger.exception(self._init_error)
            self.supabase = None

    @property
    def is_configured(self) -> bool:
        return self.supabase is not None and self._init_error is None

    @property
    def init_error(self) -> Optional[str]:
        return self._init_error
    
    async def verify_token(self, token: str) -> Optional[dict]:
        """Verify Supabase JWT token"""
        if not self.supabase:
            return None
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
