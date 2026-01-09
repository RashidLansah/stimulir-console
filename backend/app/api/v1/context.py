"""
API endpoints for context requests and responses.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.api import deps
from app.models.context import ContextRequest, ContextResponse, ContextRequestStatus, ContextType
from app.models.task import Task
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from uuid import UUID

router = APIRouter()


# Pydantic models
class ContextRequestCreate(BaseModel):
    task_id: UUID
    request_type: str = "note"
    message: str
    requested_fields: List[str] = []


class ContextResponseCreate(BaseModel):
    request_id: UUID
    context_type: str = "note"
    title: str
    content: Optional[str] = None
    url: Optional[str] = None
    file_url: Optional[str] = None
    file_name: Optional[str] = None
    file_type: Optional[str] = None
    metadata: dict = {}
    source: str = "manual"


class ContextResponseOut(BaseModel):
    id: UUID
    request_id: UUID
    provided_by: Optional[UUID]
    context_type: str
    title: str
    content: Optional[str]
    url: Optional[str]
    file_url: Optional[str]
    file_name: Optional[str]
    source: str
    created_at: datetime

    class Config:
        from_attributes = True


class ContextRequestOut(BaseModel):
    id: UUID
    task_id: UUID
    requested_by: Optional[UUID]
    request_type: str
    message: str
    requested_fields: List[str]
    status: str
    created_at: datetime
    fulfilled_at: Optional[datetime]
    responses: List[ContextResponseOut] = []
    # Agent GUI Protocol fields
    input_schema: Optional[dict] = None
    requested_by_agent: bool = False
    agent_context: Optional[dict] = None

    class Config:
        from_attributes = True


@router.post("/requests/", response_model=ContextRequestOut)
async def create_context_request(
    request_data: ContextRequestCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Create a new context request for a task.
    This also updates the task status to 'needs_context'.
    """
    # Verify task exists
    result = await db.execute(select(Task).where(Task.id == request_data.task_id))
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # Create context request
    context_request = ContextRequest(
        task_id=request_data.task_id,
        requested_by=UUID(current_user["id"]),
        request_type=request_data.request_type,
        message=request_data.message,
        requested_fields=request_data.requested_fields,
        status=ContextRequestStatus.PENDING.value
    )
    db.add(context_request)
    
    # Update task status to needs_context
    task.status = "needs_context"
    
    await db.commit()
    await db.refresh(context_request)
    
    return context_request


@router.get("/requests/task/{task_id}", response_model=List[ContextRequestOut])
async def get_task_context_requests(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get all context requests for a task, including responses."""
    result = await db.execute(
        select(ContextRequest)
        .where(ContextRequest.task_id == task_id)
        .options(selectinload(ContextRequest.responses))
        .order_by(ContextRequest.created_at.desc())
    )
    requests = result.scalars().all()
    return requests


@router.get("/requests/{request_id}", response_model=ContextRequestOut)
async def get_context_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Get a specific context request with its responses."""
    result = await db.execute(
        select(ContextRequest)
        .where(ContextRequest.id == request_id)
        .options(selectinload(ContextRequest.responses))
    )
    context_request = result.scalar_one_or_none()
    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")
    return context_request


@router.post("/responses/", response_model=ContextResponseOut)
async def create_context_response(
    response_data: ContextResponseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Add a context response to a request.
    This can be called by team members or the browser extension.
    """
    # Verify request exists
    result = await db.execute(
        select(ContextRequest).where(ContextRequest.id == response_data.request_id)
    )
    context_request = result.scalar_one_or_none()
    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")
    
    # Create response
    context_response = ContextResponse(
        request_id=response_data.request_id,
        provided_by=UUID(current_user["id"]),
        context_type=response_data.context_type,
        title=response_data.title,
        content=response_data.content,
        url=response_data.url,
        file_url=response_data.file_url,
        file_name=response_data.file_name,
        file_type=response_data.file_type,
        metadata_=response_data.metadata,
        source=response_data.source
    )
    db.add(context_response)
    
    # Update request status to fulfilled
    context_request.status = ContextRequestStatus.FULFILLED.value
    context_request.fulfilled_at = datetime.utcnow()
    
    await db.commit()
    await db.refresh(context_response)
    
    return context_response


@router.delete("/requests/{request_id}")
async def cancel_context_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Cancel a context request."""
    result = await db.execute(
        select(ContextRequest).where(ContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()
    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")
    
    context_request.status = ContextRequestStatus.CANCELLED.value
    await db.commit()
    
    return {"status": "cancelled"}


@router.get("/types")
async def get_context_types():
    """Get available context types for UI dropdowns."""
    return {
        "request_types": [
            {"value": "email", "label": "Email Correspondence"},
            {"value": "calendar", "label": "Calendar Event"},
            {"value": "document", "label": "Document/Receipt"},
            {"value": "screenshot", "label": "Screenshot"},
            {"value": "note", "label": "Additional Notes"},
            {"value": "link", "label": "URL/Link"},
        ],
        "response_types": [
            {"value": "email", "label": "Email", "icon": "mail"},
            {"value": "calendar", "label": "Calendar Event", "icon": "calendar"},
            {"value": "document", "label": "Document", "icon": "file-text"},
            {"value": "screenshot", "label": "Screenshot", "icon": "image"},
            {"value": "note", "label": "Note", "icon": "message-square"},
            {"value": "link", "label": "Link", "icon": "link"},
            {"value": "browser_session", "label": "Browser Session", "icon": "globe"},
        ]
    }

