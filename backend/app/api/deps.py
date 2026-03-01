from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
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


def _path_allows_unapproved(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in _UNAPPROVED_ALLOWED_PATH_PREFIXES)


async def _enforce_signup_approval(path: str, user: dict) -> None:
    if _path_allows_unapproved(path):
        return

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

    await _enforce_signup_approval(request.url.path, user)
    return user


async def get_current_user_from_token(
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

    return user
