from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Header, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import (
    resolve_authorized_business_scope,
)
from app.api.v1.business_profiles import BusinessProfileOut, list_business_profiles
from app.api.v1.business_settings import BusinessAiAccessOut, get_business_ai_access
from app.api.v1.tasks import TaskOut
from app.core.database import get_db
from app.models.growth import DemandSignal, GrowthLead, PipelineStage
from app.models.task import Task

router = APIRouter()


def _has_requested_business_scope(
    request: Request,
    x_business_profile_id: Optional[str],
    business_profile_id: Optional[UUID],
) -> bool:
    return bool(
        str(request.query_params.get("business_profile_id") or "").strip()
        or str(x_business_profile_id or "").strip()
        or str(business_profile_id or "").strip()
    )


def _should_ignore_bootstrap_scope_error(exc: HTTPException, *, has_requested_scope: bool) -> bool:
    if not has_requested_scope:
        return False
    return exc.status_code in {400, 403, 404, 409, 422}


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


class OpsHomeSnapshotBucketOut(BaseModel):
    key: str
    label: str
    count: int


class OpsHomeSnapshotPreviewOut(BaseModel):
    id: str
    title: str
    subtitle: Optional[str] = None
    status: str
    confidence: Optional[float] = None
    entity_type: Optional[str] = None


class OpsHomeSnapshotOut(BaseModel):
    ops_domain: Literal["finance", "engineering", "growth"]
    business_profile_id: UUID
    business_name: Optional[str] = None
    month: Optional[str] = None
    fetched_at: datetime
    headline_label: str
    headline_value: int
    buckets: List[OpsHomeSnapshotBucketOut]
    preview: Optional[OpsHomeSnapshotPreviewOut] = None


async def _resolve_bootstrap_profile(
    *,
    db: AsyncSession,
    current_user: dict,
    business_profile_id: Optional[UUID],
) -> tuple[List[BusinessProfileOut], Optional[UUID]]:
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

    return profiles, active_profile_id


@router.get("/bootstrap", response_model=OpsBootstrapOut)
async def get_ops_bootstrap(
    request: Request,
    ops_domain: Literal["finance", "engineering", "growth"] = "finance",
    month: Optional[str] = None,
    business_profile_id: Optional[UUID] = None,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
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
    has_requested_scope = _has_requested_business_scope(
        request,
        x_business_profile_id,
        business_profile_id,
    )
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            required=False,
            context="ops bootstrap",
        )
    except HTTPException as exc:
        if not _should_ignore_bootstrap_scope_error(exc, has_requested_scope=has_requested_scope):
            raise
        scope = None
    profiles, active_profile_id = await _resolve_bootstrap_profile(
        db=db,
        current_user=current_user,
        business_profile_id=scope.business_profile_id if scope else None,
    )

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


@router.get("/home-snapshot", response_model=OpsHomeSnapshotOut)
async def get_ops_home_snapshot(
    request: Request,
    ops_domain: Literal["finance", "engineering", "growth"] = "finance",
    month: Optional[str] = None,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="ops home snapshot",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    resolved_business_profile_id = scope.business_profile_id
    profile = scope.profile

    if ops_domain == "growth":
        signal_result = await db.execute(
            select(func.count(DemandSignal.id)).where(
                DemandSignal.business_profile_id == resolved_business_profile_id,
                DemandSignal.dismissed.is_(False),
                DemandSignal.stage == PipelineStage.SIGNAL.value,
            )
        )
        lead_rows = await db.execute(
            select(GrowthLead.stage, func.count(GrowthLead.id))
            .where(GrowthLead.business_profile_id == resolved_business_profile_id)
            .group_by(GrowthLead.stage)
        )
        lead_counts = {str(stage or ""): int(count or 0) for stage, count in lead_rows.all()}
        signal_count = int(signal_result.scalar_one() or 0)
        buckets = [
            OpsHomeSnapshotBucketOut(key="signal", label="Signals", count=signal_count),
            OpsHomeSnapshotBucketOut(
                key="qualified",
                label="Qualified",
                count=lead_counts.get(PipelineStage.QUALIFIED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="contacted",
                label="Contacted",
                count=lead_counts.get(PipelineStage.CONTACTED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="engaged",
                label="Engaged",
                count=lead_counts.get(PipelineStage.ENGAGED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="demo",
                label="Demo",
                count=lead_counts.get(PipelineStage.DEMO.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="converted",
                label="Converted",
                count=lead_counts.get(PipelineStage.CONVERTED.value, 0),
            ),
        ]
        headline_label = "Pipeline items"
        headline_value = sum(bucket.count for bucket in buckets)
        return OpsHomeSnapshotOut(
            ops_domain=ops_domain,
            business_profile_id=resolved_business_profile_id,
            business_name=profile.name,
            month=month,
            fetched_at=datetime.utcnow(),
            headline_label=headline_label,
            headline_value=headline_value,
            buckets=buckets,
            preview=None,
        )

    task_filters = (
        Task.business_profile_id == resolved_business_profile_id,
        Task.deleted_at.is_(None),
    )
    rows = await db.execute(
        select(Task.status, func.count(Task.id)).where(*task_filters).group_by(Task.status)
    )
    status_counts = {str(status or ""): int(count or 0) for status, count in rows.all()}
    queue_count = status_counts.get("pending", 0) + status_counts.get("needs_context", 0)
    active_count = status_counts.get("leased", 0) + status_counts.get("bookkeeping", 0)
    done_count = (
        status_counts.get("approved", 0)
        + status_counts.get("booked", 0)
        + status_counts.get("completed", 0)
    )
    issue_count = status_counts.get("rejected", 0) + status_counts.get("failed", 0)
    preview_result = await db.execute(
        select(Task)
        .where(*task_filters)
        .order_by(Task.confidence_score.desc().nullslast(), Task.created_at.desc())
        .limit(1)
    )
    preview_task = preview_result.scalar_one_or_none()
    preview = None
    if preview_task:
        preview = OpsHomeSnapshotPreviewOut(
            id=str(preview_task.id),
            title=str(preview_task.summary or "Untitled task"),
            subtitle=str(preview_task.task_type or "").replace("_", " ").title() or None,
            status=str(preview_task.status or "pending"),
            confidence=float(preview_task.confidence_score)
            if preview_task.confidence_score is not None
            else None,
            entity_type="task",
        )

    return OpsHomeSnapshotOut(
        ops_domain=ops_domain,
        business_profile_id=resolved_business_profile_id,
        business_name=profile.name,
        month=month,
        fetched_at=datetime.utcnow(),
        headline_label="Open work",
        headline_value=queue_count + active_count,
        buckets=[
            OpsHomeSnapshotBucketOut(key="queue", label="Queue", count=queue_count),
            OpsHomeSnapshotBucketOut(key="active", label="In Progress", count=active_count),
            OpsHomeSnapshotBucketOut(key="done", label="Done", count=done_count),
            OpsHomeSnapshotBucketOut(key="issues", label="Issues", count=issue_count),
        ],
        preview=preview,
    )
