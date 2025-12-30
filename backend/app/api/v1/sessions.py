from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime
import uuid

from app.core.database import get_db
from app.models.session import BrowserSession, SessionAction
from app.api import deps

router = APIRouter()

# Pydantic models for request/response
class ActionCreate(BaseModel):
    action_type: str
    timestamp: float
    description: Optional[str] = None
    element_selector: Optional[str] = None
    element_text: Optional[str] = None
    value: Optional[str] = None
    url: Optional[str] = None
    coordinates: Optional[dict] = None
    screenshot_url: Optional[str] = None

class ActionOut(ActionCreate):
    id: str

    class Config:
        from_attributes = True

class ScreenshotCreate(BaseModel):
    timestamp: float
    url: str

class NetworkRequestCreate(BaseModel):
    method: str
    url: str
    status: int
    duration: int
    size: int
    timestamp: float

class SessionCreate(BaseModel):
    task_id: Optional[str] = None
    business_profile_id: Optional[str] = None
    title: Optional[str] = None
    url: str
    browser_info: Optional[dict] = {}
    viewport: Optional[dict] = {}

class SessionUpdate(BaseModel):
    end_time: Optional[datetime] = None
    duration: Optional[int] = None
    actions: Optional[List[dict]] = None
    screenshots: Optional[List[dict]] = None
    network_requests: Optional[List[dict]] = None
    dom_snapshots: Optional[List[dict]] = None
    status: Optional[str] = None

class SessionOut(BaseModel):
    id: str
    task_id: Optional[str]
    business_profile_id: Optional[str]
    user_id: Optional[str]
    title: Optional[str]
    url: str
    start_time: datetime
    end_time: Optional[datetime]
    duration: Optional[int]
    actions: List[dict]
    screenshots: List[dict]
    network_requests: List[dict]
    browser_info: dict
    viewport: dict
    status: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# Routes
@router.post("/", response_model=SessionOut)
async def create_session(
    session: SessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Start a new browser session recording"""
    db_session = BrowserSession(
        id=uuid.uuid4(),
        task_id=uuid.UUID(session.task_id) if session.task_id else None,
        business_profile_id=uuid.UUID(session.business_profile_id) if session.business_profile_id else None,
        user_id=uuid.UUID(current_user["id"]) if current_user else None,
        title=session.title,
        url=session.url,
        browser_info=session.browser_info,
        viewport=session.viewport,
        status="recording",
        actions=[],
        screenshots=[],
        network_requests=[],
    )
    db.add(db_session)
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.get("/{session_id}", response_model=SessionOut)
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get a specific browser session by ID"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session

@router.get("/", response_model=List[SessionOut])
async def list_sessions(
    task_id: Optional[str] = None,
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db)
):
    """List browser sessions with optional filters"""
    query = select(BrowserSession)
    
    if task_id:
        query = query.where(BrowserSession.task_id == uuid.UUID(task_id))
    if status:
        query = query.where(BrowserSession.status == status)
    
    query = query.offset(skip).limit(limit).order_by(BrowserSession.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()

@router.put("/{session_id}", response_model=SessionOut)
async def update_session(
    session_id: str,
    session_update: SessionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Update a browser session (add actions, screenshots, complete, etc.)"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    db_session = result.scalar_one_or_none()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    update_data = session_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if value is not None:
            setattr(db_session, key, value)
    
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.post("/{session_id}/actions")
async def add_session_actions(
    session_id: str,
    actions: List[ActionCreate],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add actions to a browser session (batch endpoint for efficiency)"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    db_session = result.scalar_one_or_none()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    # Append new actions to existing ones
    existing_actions = db_session.actions or []
    new_actions = [action.model_dump() for action in actions]
    db_session.actions = existing_actions + new_actions
    
    await db.commit()
    return {"message": f"Added {len(actions)} actions to session"}

@router.post("/{session_id}/screenshots")
async def add_session_screenshots(
    session_id: str,
    screenshots: List[ScreenshotCreate],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Add screenshots to a browser session"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    db_session = result.scalar_one_or_none()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    existing_screenshots = db_session.screenshots or []
    new_screenshots = [ss.model_dump() for ss in screenshots]
    db_session.screenshots = existing_screenshots + new_screenshots
    
    await db.commit()
    return {"message": f"Added {len(screenshots)} screenshots to session"}

@router.post("/{session_id}/complete")
async def complete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Mark a browser session as complete"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    db_session = result.scalar_one_or_none()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    db_session.status = "completed"
    db_session.end_time = datetime.utcnow()
    
    # Calculate duration if not set
    if db_session.start_time and not db_session.duration:
        db_session.duration = int((db_session.end_time - db_session.start_time).total_seconds())
    
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.delete("/{session_id}")
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Delete a browser session"""
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == uuid.UUID(session_id))
    )
    db_session = result.scalar_one_or_none()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    await db.delete(db_session)
    await db.commit()
    return {"message": "Session deleted"}

