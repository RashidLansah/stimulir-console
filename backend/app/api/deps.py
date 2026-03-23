import json
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.future import select

from app.core.auth import AuthService
from app.core.cache import TTL_SHORT, cache_delete, cache_get, cache_set
from app.core.database import get_async_session
from app.models.user import SignupStatus, User


_UNAPPROVED_ALLOWED_PATH_PREFIXES = (
    "/api/v1/users/sync",
    "/api/v1/users/me",
    "/api/v1/admin/signup-actions/",
    "/api/v1/notification-endpoints/",
    "/api/v1/notification-preferences/",
)

_LOCAL_USER_CACHE_TTL_SECONDS = 30.0
_LOCAL_USER_CACHE_MAX_ENTRIES = 512


@dataclass(frozen=True)
class _LocalUserSnapshot:
    id: UUID
    signup_status: str | None
    is_superadmin: bool


_local_user_cache: OrderedDict[str, tuple[float, _LocalUserSnapshot | None]] = OrderedDict()


def _local_user_cache_key(user: dict) -> str | None:
    raw_id = str(user.get("id") or "").strip().lower()
    email = str(user.get("email") or "").strip().lower()
    if raw_id:
        return f"id:{raw_id}"
    if email:
        return f"email:{email}"
    return None


def _read_cached_local_user(key: str | None) -> _LocalUserSnapshot | None | object:
    if not key:
        return None
    now = monotonic()
    cached = _local_user_cache.get(key)
    if not cached:
        return None
    expires_at, value = cached
    if expires_at < now:
        _local_user_cache.pop(key, None)
        return None
    _local_user_cache.move_to_end(key)
    return value if value is not None else _CACHE_MISS


def _write_cached_local_user(key: str | None, value: _LocalUserSnapshot | None) -> None:
    if not key:
        return
    _local_user_cache[key] = (monotonic() + _LOCAL_USER_CACHE_TTL_SECONDS, value)
    _local_user_cache.move_to_end(key)
    while len(_local_user_cache) > _LOCAL_USER_CACHE_MAX_ENTRIES:
        _local_user_cache.popitem(last=False)


_CACHE_MISS = object()

# Sentinel stored in Redis to distinguish "DB returned no user" from
# "key not in cache".  Stored as a plain string, not JSON.
_REDIS_NULL_SENTINEL = "__null__"


def _snapshot_to_json(snap: _LocalUserSnapshot) -> str:
    """Serialize snapshot for Redis string storage."""
    return json.dumps({
        "id": str(snap.id),
        "signup_status": snap.signup_status,
        "is_superadmin": snap.is_superadmin,
    })


def _json_to_snapshot(raw: str) -> _LocalUserSnapshot | None:
    """Deserialize a Redis-cached JSON string back to a snapshot."""
    try:
        d = json.loads(raw)
        if not isinstance(d, dict):
            return None
        return _LocalUserSnapshot(
            id=UUID(d["id"]),
            signup_status=d.get("signup_status"),
            is_superadmin=bool(d.get("is_superadmin", False)),
        )
    except Exception:
        return None


async def _resolve_local_user(user: dict) -> _LocalUserSnapshot | None:
    cache_key = _local_user_cache_key(user)

    # --- L1: in-process cache (fast path, no I/O) ---
    cached = _read_cached_local_user(cache_key)
    if cached is _CACHE_MISS:
        return None
    if cached is not None:
        return cached

    # --- L2: Redis cache (shared across workers) ---
    if cache_key:
        redis_key = f"user:{cache_key}"
        redis_raw = await cache_get(redis_key)
        if redis_raw is not None:
            if redis_raw == _REDIS_NULL_SENTINEL:
                _write_cached_local_user(cache_key, None)
                return None
            snap = _json_to_snapshot(redis_raw)
            if snap is not None:
                _write_cached_local_user(cache_key, snap)
                return snap

    # --- L3: Database ---
    raw_id = user.get("id")
    email = str(user.get("email") or "").strip().lower()

    async with get_async_session() as db:
        local_user: User | None = None
        if raw_id:
            try:
                user_id = UUID(str(raw_id))
                result = await db.execute(select(User).where(User.id == user_id))
                local_user = result.scalar_one_or_none()
            except Exception:
                local_user = None

        if local_user is None and email:
            by_email = await db.execute(select(User).where(func.lower(User.email) == email))
            local_user = by_email.scalar_one_or_none()

        if local_user is None:
            _write_cached_local_user(cache_key, None)
            if cache_key:
                await cache_set(f"user:{cache_key}", _REDIS_NULL_SENTINEL, ttl=TTL_SHORT)
            return None

        snapshot = _LocalUserSnapshot(
            id=local_user.id,
            signup_status=str(local_user.signup_status) if local_user.signup_status is not None else None,
            is_superadmin=bool(getattr(local_user, "is_superadmin", False)),
        )
        _write_cached_local_user(cache_key, snapshot)
        if cache_key:
            await cache_set(f"user:{cache_key}", _snapshot_to_json(snapshot), ttl=TTL_SHORT)
        return snapshot


async def invalidate_user_cache(user_id: str | UUID, email: str | None = None) -> None:
    """Invalidate both in-process and Redis caches for a user.

    Call this when user data changes (signup approval, superadmin toggle, etc.).
    """
    uid = str(user_id).strip().lower()
    if uid:
        id_key = f"id:{uid}"
        _local_user_cache.pop(id_key, None)
        await cache_delete(f"user:{id_key}")
    if email:
        email_key = f"email:{email.strip().lower()}"
        _local_user_cache.pop(email_key, None)
        await cache_delete(f"user:{email_key}")


def _path_allows_unapproved(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in _UNAPPROVED_ALLOWED_PATH_PREFIXES)


async def _enforce_signup_approval(
    path: str,
    user: dict,
    *,
    local_user: _LocalUserSnapshot | None = None,
) -> None:
    if _path_allows_unapproved(path):
        return

    if local_user is None:
        local_user = await _resolve_local_user(user)

    if local_user is None:
        raise HTTPException(
            status_code=403,
            detail="Account not synced yet. Please complete sign-in onboarding.",
        )

    if local_user.signup_status != SignupStatus.APPROVED.value:
        raise HTTPException(
            status_code=403,
            detail="Account pending approval. Complete onboarding or wait for admin approval.",
        )


async def get_current_user(
    request: Request,
    authorization: str = Header(None),
    auth_service: AuthService = Depends(),
):
    if not auth_service.is_configured:
        # Make misconfiguration obvious instead of surfacing as a generic 500.
        raise HTTPException(status_code=503, detail=auth_service.init_error or "Auth service not configured")

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")

    token = authorization.split(" ")[1]
    user = await auth_service.get_current_user(token)

    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Normalize token UUID to local DB UUID when environments were cloned and
    # auth provider IDs diverged but email is stable.
    local_user = await _resolve_local_user(user)
    if local_user is not None:
        normalized = dict(user)
        normalized["id"] = str(local_user.id)
        # Runtime access checks (workspace/worker/feature) read this flag from
        # current_user. Source it from local DB to avoid stale/missing JWT claim data.
        normalized["is_superadmin"] = bool(getattr(local_user, "is_superadmin", False))
        user = normalized

    await _enforce_signup_approval(
        request.url.path,
        user,
        local_user=local_user,
    )
    return user


async def get_current_user_from_token(
    request: Request,
    token: str,
    auth_service: AuthService = Depends(),
):
    if not auth_service.is_configured:
        raise HTTPException(status_code=503, detail=auth_service.init_error or "Auth service not configured")

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    user = await auth_service.get_current_user(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")

    local_user = await _resolve_local_user(user)
    if local_user is not None:
        normalized = dict(user)
        normalized["id"] = str(local_user.id)
        normalized["is_superadmin"] = bool(getattr(local_user, "is_superadmin", False))
        user = normalized

    await _enforce_signup_approval(
        request.url.path,
        user,
        local_user=local_user,
    )

    return user
