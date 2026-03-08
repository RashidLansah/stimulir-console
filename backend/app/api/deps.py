from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.future import select

from app.core.auth import AuthService
from app.core.database import get_async_session
from app.models.user import SignupStatus, User


_UNAPPROVED_ALLOWED_PATH_PREFIXES = (
    "/api/v1/users/sync",
    "/api/v1/users/me",
    "/api/v1/admin/signup-actions/",
    "/api/v1/notification-endpoints/",
    "/api/v1/notification-preferences/",
)


async def _resolve_local_user(user: dict) -> User | None:
    raw_id = user.get("id")
    email = str(user.get("email") or "").strip().lower()

    async with get_async_session() as db:
        local_user = None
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

        return local_user


def _path_allows_unapproved(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in _UNAPPROVED_ALLOWED_PATH_PREFIXES)


async def _enforce_signup_approval(
    path: str,
    user: dict,
    *,
    local_user: User | None = None,
) -> None:
    if _path_allows_unapproved(path):
        return

    if local_user is None:
        raw_id = user.get("id")
        if not raw_id:
            raise HTTPException(status_code=401, detail="Invalid token payload")

        try:
            user_id = UUID(str(raw_id))
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid token payload")

        async with get_async_session() as db:
            result = await db.execute(select(User).where(User.id == user_id))
            local_user = result.scalar_one_or_none()

            # When DB data is cloned across environments, the auth provider UUID may
            # differ while email stays stable. Fall back to email to avoid false 403s.
            if local_user is None:
                email = str(user.get("email") or "").strip().lower()
                if email:
                    by_email = await db.execute(select(User).where(func.lower(User.email) == email))
                    local_user = by_email.scalar_one_or_none()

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
