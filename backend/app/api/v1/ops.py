from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.v1.business_profiles import BusinessProfileOut, list_business_profiles
from app.api.v1.business_settings import BusinessAiAccessOut, get_business_ai_access
from app.api.v1.tasks import TaskOut
from app.core.database import get_db
from app.models.task import Task

router = APIRouter()


class OpsBootstrapTaskPageOut(BaseModel):
    skip: int
    limit: int
    returned: int
    total: int
    has_more: bool
    next_skip: Optional[int] = None
    items: List[TaskOut]


class OpsBootstrapOut(BaseModel):
    ops_domain: Literal["finance", "engineering", "growth"]
    month: Optional[str] = None
    fetched_at: datetime
    profiles: List[BusinessProfileOut]
    active_profile_id: Optional[UUID] = None
    ai_access: Optional[BusinessAiAccessOut] = None
    task_page: OpsBootstrapTaskPageOut


@router.get("/bootstrap", response_model=OpsBootstrapOut)
async def get_ops_bootstrap(
    ops_domain: Literal["finance", "engineering", "growth"] = "finance",
    month: Optional[str] = None,
    business_profile_id: Optional[UUID] = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Single bootstrap payload used by desktop/mobile startup.

    Returns:
    - current user's business profiles,
    - active profile (resolved from `business_profile_id` when provided, else first profile),
    - AI access for active profile,
    - first page of tasks for active profile.
    """
    profiles = await list_business_profiles(
        skip=0,
        limit=100,
        db=db,
        current_user=current_user,
    )

    profile_ids: set[UUID] = set()
    for row in profiles:
        raw_id = row.get("id")
        try:
            profile_ids.add(UUID(str(raw_id)))
        except Exception:
            continue

    if business_profile_id and business_profile_id not in profile_ids:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    active_profile_id: Optional[UUID] = business_profile_id
    if active_profile_id is None and profiles:
        try:
            active_profile_id = UUID(str(profiles[0].get("id")))
        except Exception:
            active_profile_id = None

    ai_access: Optional[BusinessAiAccessOut] = None
    task_items: List[Task] = []
    total_tasks = 0

    if active_profile_id is not None:
        ai_access = await get_business_ai_access(
            business_profile_id=active_profile_id,
            db=db,
            current_user=current_user,
        )

        task_filter = (
            Task.business_profile_id == active_profile_id,
            Task.deleted_at.is_(None),
        )
        total_result = await db.execute(select(func.count(Task.id)).where(*task_filter))
        total_tasks = int(total_result.scalar_one() or 0)

        page_result = await db.execute(
            select(Task)
            .where(*task_filter)
            .order_by(Task.confidence_score.desc())
            .offset(skip)
            .limit(limit)
        )
        task_items = page_result.scalars().all()

    returned = len(task_items)
    has_more = (skip + returned) < total_tasks
    next_skip = (skip + returned) if has_more else None

    return OpsBootstrapOut(
        ops_domain=ops_domain,
        month=month,
        fetched_at=datetime.utcnow(),
        profiles=profiles,
        active_profile_id=active_profile_id,
        ai_access=ai_access,
        task_page=OpsBootstrapTaskPageOut(
            skip=skip,
            limit=limit,
            returned=returned,
            total=total_tasks,
            has_more=has_more,
            next_skip=next_skip,
            items=task_items,
        ),
    )
