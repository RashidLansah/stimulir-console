import base64
import hashlib
import json
import logging
import time
from collections import OrderedDict
from supabase import create_client, Client
from app.core.config import settings
from typing import Any, Optional
import os
from types import SimpleNamespace

logger = logging.getLogger(__name__)

# --- Verified-token cache -----------------------------------------------
# Every authenticated request used to call Supabase's /auth/v1/user over
# HTTP (~200-300ms per call) just to re-derive the same user dict. On the
# homepage that's 10+ auth round-trips per refresh, plus continuous
# polling from /worker/status, /devices/hybrie/peers, etc. — easily
# several seconds of pure auth RTT on top of every page.
#
# We cache successful verifications keyed by SHA-256 of the JWT. TTL is
# capped at 60s AND by the JWT's own `exp` claim (minus 5s jitter) so a
# cached entry cannot outlive the token itself. Revoked tokens get picked
# up within at most 60s — identical to what Supabase's own session cache
# does client-side, but avoids the cross-region HTTP hop.
# ------------------------------------------------------------------------
_TOKEN_CACHE_MAX_TTL_SECONDS = 60
_TOKEN_CACHE_MAX_ENTRIES = 4096


class _TokenCache:
    """Small LRU + TTL cache for verified JWT → user dict.

    Thread-safety: CPython dict / OrderedDict ops are atomic for single
    key reads/writes under the GIL, and FastAPI request handlers don't
    share state across the single event-loop thread, so no explicit lock
    is needed for the usage here.
    """

    def __init__(self) -> None:
        self._entries: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8", errors="ignore")).hexdigest()

    def get(self, token: str) -> Optional[dict]:
        k = self._key(token)
        entry = self._entries.get(k)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= time.monotonic():
            self._entries.pop(k, None)
            return None
        self._entries.move_to_end(k)
        return value

    def set(self, token: str, value: dict, ttl_seconds: float) -> None:
        ttl_seconds = min(max(ttl_seconds, 0.0), _TOKEN_CACHE_MAX_TTL_SECONDS)
        if ttl_seconds <= 0:
            return
        k = self._key(token)
        self._entries[k] = (time.monotonic() + ttl_seconds, value)
        self._entries.move_to_end(k)
        while len(self._entries) > _TOKEN_CACHE_MAX_ENTRIES:
            self._entries.popitem(last=False)

    def invalidate(self, token: str) -> None:
        self._entries.pop(self._key(token), None)

    def clear(self) -> None:
        self._entries.clear()


# Module-level singleton. FastAPI constructs a new `AuthService` per request
# (deps.py uses `auth_service: AuthService = Depends()`), so an instance-scoped
# cache would be reset on every request and never hit. Keeping the cache at
# module scope means all per-request AuthService instances share it.
_TOKEN_CACHE = _TokenCache()

# Snapshot settings values at import time so tests can intentionally override
# `config_module.settings.*` and have those overrides take precedence over env.
_ORIG_SUPABASE_URL = (getattr(settings, "SUPABASE_URL", "") or "").strip()
_ORIG_SUPABASE_SERVICE_ROLE_KEY = (getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()


def _decode_jwt_payload_unverified(token: str) -> dict[str, Any]:
    """Decode the payload section of a JWT without verifying the signature.

    We only use this to extract Supabase-specific claims (``aal``, ``amr``)
    that are present in the JWT but not surfaced by the ``get_user`` admin
    endpoint.  The token has *already* been verified by ``get_user`` at this
    point, so skipping verification here is safe.
    """
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        payload_b64 = parts[1]
        # JWT uses base64url encoding -- add padding if necessary
        padding = 4 - len(payload_b64) % 4
        if padding != 4:
            payload_b64 += "=" * padding
        payload_bytes = base64.urlsafe_b64decode(payload_b64)
        return json.loads(payload_bytes)
    except Exception:
        return {}


class AuthService:
    def __init__(self):
        self._init_error: Optional[str] = None
        self.supabase: Optional[Client] = None
        # Share the module-level cache (see _TOKEN_CACHE above).
        self._token_cache = _TOKEN_CACHE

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
        """Verify Supabase JWT token.

        Hot path: hits `_token_cache` and returns in microseconds. Cold
        path: calls Supabase's admin `get_user` over HTTP, caches the
        result capped by the JWT's own `exp` (with 5s safety margin) or
        60s, whichever is sooner.
        """
        if not self.supabase:
            return None

        cached = self._token_cache.get(token)
        if cached is not None:
            return cached

        try:
            user = self.supabase.auth.get_user(token)
            if not user or not user.user:
                return None

            # Extract MFA-related claims (aal, amr) from the JWT payload.
            # These are standard Supabase claims not surfaced by the admin
            # get_user endpoint. The token is already verified above so
            # unverified decode is safe.
            jwt_payload = _decode_jwt_payload_unverified(token)

            # Build list of serialisable factor dicts from the user object.
            factors_raw: list[dict[str, Any]] = []
            if user.user.factors:
                for f in user.user.factors:
                    factors_raw.append({
                        "id": f.id,
                        "friendly_name": f.friendly_name,
                        "factor_type": f.factor_type,
                        "status": f.status,
                    })

            result = {
                "id": user.user.id,
                "email": user.user.email,
                "metadata": user.user.user_metadata,
                "last_sign_in_at": getattr(user.user, "last_sign_in_at", None),
                "auth_created_at": getattr(user.user, "created_at", None),
                # MFA fields
                "aal": jwt_payload.get("aal", "aal1"),
                "amr": jwt_payload.get("amr", []),
                "factors": factors_raw,
            }

            # Cap TTL by the JWT's exp claim so we never serve a cached
            # entry for an expired token. 5s safety margin absorbs clock
            # skew between backend and Supabase.
            exp = jwt_payload.get("exp")
            if isinstance(exp, (int, float)):
                ttl = max(0.0, float(exp) - time.time() - 5.0)
            else:
                ttl = _TOKEN_CACHE_MAX_TTL_SECONDS
            self._token_cache.set(token, result, ttl)
            return result
        except Exception:
            # Invalidate on failure so a subsequent refresh doesn't keep
            # hitting a stale cache entry if the token is getting rotated.
            self._token_cache.invalidate(token)
            return None

    async def get_current_user(self, token: str):
        """Get current user from token"""
        return await self.verify_token(token)
