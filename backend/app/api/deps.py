from fastapi import Depends, HTTPException, Header
from app.core.auth import AuthService

async def get_current_user(
    authorization: str = Header(None),
    auth_service: AuthService = Depends()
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
