from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import get_db
from app.api import deps, rbac
from app.models.task import Task, TaskStatus, BusinessProfile
from app.models.user import ProfileMember, User
from pydantic import BaseModel, field_validator
from typing import List, Optional, Any
from datetime import datetime
from uuid import UUID

router = APIRouter()

class TaskBase(BaseModel):
    task_type: str
    summary: str
    status: str
    confidence_score: float
    extracted_data: dict
    business_profile_id: Optional[UUID] = None

class TaskCreate(TaskBase):
    pass

class TaskUpdate(BaseModel):
    status: Optional[str] = None
    verified_at: Optional[Any] = None  # Accept any, we'll convert
    verified_by: Optional[UUID] = None
    
    @field_validator('verified_at', mode='before')
    @classmethod
    def convert_verified_at(cls, v):
        """Convert timezone-aware datetime to naive UTC for PostgreSQL TIMESTAMP WITHOUT TIME ZONE"""
        if v is None:
            return None
        if isinstance(v, str):
            # Parse ISO string to datetime
            try:
                dt = datetime.fromisoformat(v.replace('Z', '+00:00'))
                # Return naive datetime in UTC
                return dt.replace(tzinfo=None)
            except ValueError:
                return None
        if isinstance(v, datetime):
            if v.tzinfo is not None:
                # Convert to UTC then remove tzinfo
                from datetime import timezone
                return v.astimezone(timezone.utc).replace(tzinfo=None)
            return v
        return None

class TaskOut(TaskBase):
    id: UUID
    created_at: datetime
    verified_at: Optional[datetime]
    verified_by: Optional[UUID]

    class Config:
        from_attributes = True

# GET tasks is public for now (for testing UI without auth)
@router.get("/", response_model=List[TaskOut])
async def read_tasks(
    skip: int = 0, 
    limit: int = 100, 
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Read tasks. If business_profile_id is provided, checks membership.
    Otherwise, returns tasks from all profiles the user belongs to.
    """
    user_id = UUID(current_user["id"])
    
    # Base query for memberships
    membership_query = select(ProfileMember.profile_id).where(ProfileMember.user_id == user_id)
    result = await db.execute(membership_query)
    user_profile_ids = result.scalars().all()

    if business_profile_id:
        if business_profile_id not in user_profile_ids:
            # Check if user is superadmin
            user_result = await db.execute(select(User).where(User.id == user_id))
            db_user = user_result.scalar_one_or_none()
            if not db_user or not db_user.is_superadmin:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")
        
        query = select(Task).where(Task.business_profile_id == business_profile_id)
    else:
        # Check if user is superadmin
        user_result = await db.execute(select(User).where(User.id == user_id))
        db_user = user_result.scalar_one_or_none()
        
        if db_user and db_user.is_superadmin:
            query = select(Task)
        else:
            query = select(Task).where(Task.business_profile_id.in_(user_profile_ids))

    result = await db.execute(query.offset(skip).limit(limit).order_by(Task.confidence_score.desc()))
    tasks = result.scalars().all()
    return tasks

@router.post("/", response_model=TaskOut)
async def create_task(
    task: TaskCreate, 
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    db_task = Task(**task.model_dump())
    db.add(db_task)
    await db.commit()
    await db.refresh(db_task)
    return db_task

@router.get("/{task_id}", response_model=TaskOut)
async def read_task(
    task_id: UUID, 
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    result = await db.execute(select(Task).where(Task.id == task_id))
    task = result.scalars().first()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task

@router.put("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: UUID, 
    task_update: TaskUpdate, 
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    result = await db.execute(select(Task).where(Task.id == task_id))
    db_task = result.scalars().first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # Check permissions (Owner, Accountant, or Staff of the business)
    if db_task.business_profile_id:
        role = await rbac.get_user_role_in_profile(db_task.business_profile_id, current_user, db)
        if not role:
             raise HTTPException(status_code=403, detail="Permission denied")
    
    update_data = task_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(db_task, key, value)
        
    # Automatically set verified_by if not provided
    if not db_task.verified_by:
        user_id = current_user.get("id")
        if user_id:
            try:
                db_task.verified_by = UUID(user_id)
            except ValueError:
                pass
        
    await db.commit()
    await db.refresh(db_task)
    return db_task
