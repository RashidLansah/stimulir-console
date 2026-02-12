import logging
from supabase import create_client, Client
from app.core.config import settings
from typing import Optional
import os
from types import SimpleNamespace

logger = logging.getLogger(__name__)

# Snapshot settings values at import time so tests can intentionally override
# `config_module.settings.*` and have those overrides take precedence over env.
_ORIG_SUPABASE_URL = (getattr(settings, "SUPABASE_URL", "") or "").strip()
_ORIG_SUPABASE_SERVICE_ROLE_KEY = (getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()

class AuthService:
    def __init__(self):
        self._init_error: Optional[str] = None
        self.supabase: Optional[Client] = None

        # Misconfig here previously caused request-time 500s for every authed endpoint.
        # Fail closed (treat as "not authenticated") but do not crash the request.
        supabase_url_setting = (getattr(settings, "SUPABASE_URL", "") or "").strip()
        service_key_setting = (getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()

        settings_overridden = (
            supabase_url_setting != _ORIG_SUPABASE_URL
            or service_key_setting != _ORIG_SUPABASE_SERVICE_ROLE_KEY
        )
        orig_had_values = bool(_ORIG_SUPABASE_URL or _ORIG_SUPABASE_SERVICE_ROLE_KEY)
        # Only treat as "explicitly disabled" when Settings were *mutated* away from their
        # import-time baseline and set to empty. This prevents a stale/empty baseline from
        # suppressing env fallback in tests.
        explicitly_disabled = settings_overridden and orig_had_values and (not supabase_url_setting and not service_key_setting)

        # If tests (or runtime code) override Settings at runtime, treat those as authoritative.
        # Otherwise, allow env fallbacks (useful in tests that set env after Settings instantiation).
        if explicitly_disabled or settings_overridden:
            supabase_url = supabase_url_setting
            service_key = service_key_setting
        else:
            supabase_url = supabase_url_setting or (os.getenv("SUPABASE_URL", "") or "").strip()
            service_key = service_key_setting or (os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()

        if not supabase_url or not service_key:
            self._init_error = "Supabase auth not configured (missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY)"
            logger.error(self._init_error)
            # Best-effort: in some test scenarios Settings may be empty while env vars are present.
            # Only attempt env fallback when Settings were not explicitly overridden to disable auth.
            if not settings_overridden and not explicitly_disabled:
                env_url = (os.getenv("SUPABASE_URL", "") or "").strip()
                env_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()
                if env_url and env_key:
                    try:
                        self.supabase = create_client(env_url, env_key)
                        self._init_error = None
                        return
                    except Exception:
                        # Keep the original init_error and fall through.
                        self.supabase = None
            return

        try:
            client = create_client(supabase_url, service_key)
            # Some test suites stub `supabase.create_client` to return None.
            # Provide a minimal stub so callers can still patch `.auth.get_user`.
            if client is None:
                self._init_error = "Failed to initialize Supabase client: create_client returned None"
                self.supabase = SimpleNamespace(auth=SimpleNamespace(get_user=lambda *_args, **_kwargs: None))
                return
            self.supabase = client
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
