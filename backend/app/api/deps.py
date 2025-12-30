from fastapi import Depends, HTTPException, Header
from app.core.auth import AuthService

async def get_current_user(
    authorization: str = Header(None),
    auth_service: AuthService = Depends()
):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = authorization.split(" ")[1]
    user = await auth_service.get_current_user(token)
    
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    return user

