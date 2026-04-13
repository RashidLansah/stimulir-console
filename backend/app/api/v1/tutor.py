"""Tutor proficiency tracking and planning endpoints."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.business_settings import BusinessSettings
from app.models.integration import ConnectionStatus, IntegrationConnection
from app.models.task import BusinessProfile, Task
from app.models.tutor import UserFeatureProficiency
from app.models.user import ProfileMember
from app.services.tutor_planner import plan_tutor_directive

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class TutorEventType(str, Enum):
    SHOWN = "shown"
    FOLLOWED = "followed"
    DISMISSED = "dismissed"
    COMPLETED = "completed"


class TutorEventRequest(BaseModel):
    business_profile_id: UUID
    feature_key: str = Field(..., min_length=1, max_length=100)
    event: TutorEventType


class ProficiencyData(BaseModel):
    completions: int
    last_completed_at: Optional[str]
    tutor_shown_count: int
    tutor_followed_count: int
    tutor_dismissed_count: int
    registry_version: int


class ProficiencyResponse(BaseModel):
    proficiency: Dict[str, ProficiencyData]


class EventResponse(BaseModel):
    success: bool
    proficiency: ProficiencyData


class PlanRequest(BaseModel):
    business_profile_id: UUID
    route: str
    available_targets: list[str]
    session_directive_count: int = 0
    business_state: Optional[dict] = None  # if None, compute from DB


class PlanResponse(BaseModel):
    directive: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _proficiency_data(row: UserFeatureProficiency) -> ProficiencyData:
    return ProficiencyData(
        completions=row.completions,
        last_completed_at=row.last_completed_at.isoformat() if row.last_completed_at else None,
        tutor_shown_count=row.tutor_shown_count,
        tutor_followed_count=row.tutor_followed_count,
        tutor_dismissed_count=row.tutor_dismissed_count,
        registry_version=row.registry_version,
    )


def _proficiency_dict(row: UserFeatureProficiency) -> dict[str, Any]:
    """Return a plain dict representation for the planner service."""
    return {
        "completions": row.completions,
        "last_completed_at": row.last_completed_at.isoformat() if row.last_completed_at else None,
        "tutor_shown_count": row.tutor_shown_count,
        "tutor_followed_count": row.tutor_followed_count,
        "tutor_dismissed_count": row.tutor_dismissed_count,
        "last_tutor_shown_at": row.last_tutor_shown_at,
        "registry_version": row.registry_version,
    }


async def _compute_business_state(
    db: AsyncSession,
    profile_id: UUID,
) -> dict[str, Any]:
    """Derive business state from the database for the given profile."""

    # Profile metadata (setup_draft).
    profile_result = await db.execute(
        select(BusinessProfile).where(BusinessProfile.id == profile_id)
    )
    profile = profile_result.scalar_one_or_none()
    profile_metadata: dict = {}
    if profile is not None:
        profile_metadata = profile.metadata_ or {}

    profile_confirmed = (
        profile_metadata.get("setup_draft") is False
        or profile_metadata.get("onboarding_status") == "confirmed"
    )

    # Active integration count.
    integration_count_result = await db.execute(
        select(func.count(IntegrationConnection.id)).where(
            IntegrationConnection.business_profile_id == profile_id,
            IntegrationConnection.status == ConnectionStatus.ACTIVE.value,
        )
    )
    integration_count: int = integration_count_result.scalar() or 0

    # Team size (profile members).
    team_size_result = await db.execute(
        select(func.count(ProfileMember.id)).where(
            ProfileMember.profile_id == profile_id,
        )
    )
    team_size: int = team_size_result.scalar() or 0

    # Task count.
    task_count_result = await db.execute(
        select(func.count(Task.id)).where(
            Task.business_profile_id == profile_id,
        )
    )
    task_count: int = task_count_result.scalar() or 0

    # Approval workflow.
    has_approval_workflow = False
    if profile is not None:
        approval_cfg = profile.approval_workflows or {}
        has_approval_workflow = bool(approval_cfg.get("requires_approval"))

    # Active domains from business settings.
    active_domains: list[str] = []
    settings_result = await db.execute(
        select(BusinessSettings).where(
            BusinessSettings.business_profile_id == profile_id,
        )
    )
    biz_settings = settings_result.scalar_one_or_none()
    if biz_settings is not None:
        overrides = biz_settings.ai_workspace_overrides or {}
        active_domains = [
            domain
            for domain, cfg in overrides.items()
            if isinstance(cfg, dict) and cfg.get("enabled", False)
        ]

    return {
        "profile_confirmed": profile_confirmed,
        "has_integrations": integration_count > 0,
        "team_size": team_size,
        "task_count": task_count,
        "has_approval_workflow": has_approval_workflow,
        "active_domains": active_domains,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/proficiency", response_model=ProficiencyResponse)
async def get_proficiency(
    business_profile_id: UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Return all tutor proficiency records for the current user in a business profile."""
    user_id = UUID(current_user["id"])

    result = await db.execute(
        select(UserFeatureProficiency).where(
            UserFeatureProficiency.user_id == user_id,
            UserFeatureProficiency.business_profile_id == business_profile_id,
        )
    )
    rows = result.scalars().all()

    proficiency: Dict[str, ProficiencyData] = {}
    for row in rows:
        proficiency[row.feature_key] = _proficiency_data(row)

    return ProficiencyResponse(proficiency=proficiency)


@router.post("/event", response_model=EventResponse)
async def record_tutor_event(
    body: TutorEventRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Record a tutor event and upsert the proficiency record atomically."""
    user_id = UUID(current_user["id"])
    now = datetime.now(timezone.utc)

    # Build the base insert values
    insert_values: Dict[str, Any] = {
        "id": uuid4(),
        "user_id": user_id,
        "business_profile_id": body.business_profile_id,
        "feature_key": body.feature_key,
        "completions": 0,
        "tutor_shown_count": 0,
        "tutor_followed_count": 0,
        "tutor_dismissed_count": 0,
        "registry_version": 1,
        "created_at": now,
        "updated_at": now,
    }

    # Build the ON CONFLICT SET clause based on event type
    set_clause: Dict[str, Any] = {
        "updated_at": now,
    }

    if body.event == TutorEventType.SHOWN:
        insert_values["tutor_shown_count"] = 1
        insert_values["last_tutor_shown_at"] = now
        set_clause["tutor_shown_count"] = (
            UserFeatureProficiency.tutor_shown_count + 1
        )
        set_clause["last_tutor_shown_at"] = now
    elif body.event == TutorEventType.FOLLOWED:
        insert_values["tutor_followed_count"] = 1
        set_clause["tutor_followed_count"] = (
            UserFeatureProficiency.tutor_followed_count + 1
        )
    elif body.event == TutorEventType.DISMISSED:
        insert_values["tutor_dismissed_count"] = 1
        set_clause["tutor_dismissed_count"] = (
            UserFeatureProficiency.tutor_dismissed_count + 1
        )
    elif body.event == TutorEventType.COMPLETED:
        insert_values["completions"] = 1
        insert_values["last_completed_at"] = now
        set_clause["completions"] = (
            UserFeatureProficiency.completions + 1
        )
        set_clause["last_completed_at"] = now

    stmt = (
        insert(UserFeatureProficiency)
        .values(**insert_values)
        .on_conflict_do_update(
            constraint="uq_user_profile_feature",
            set_=set_clause,
        )
    )

    await db.execute(stmt)
    await db.commit()

    # Fetch the updated row to return
    result = await db.execute(
        select(UserFeatureProficiency).where(
            UserFeatureProficiency.user_id == user_id,
            UserFeatureProficiency.business_profile_id == body.business_profile_id,
            UserFeatureProficiency.feature_key == body.feature_key,
        )
    )
    row = result.scalar_one_or_none()

    if row is None:
        raise HTTPException(status_code=500, detail="Failed to upsert proficiency record")

    return EventResponse(
        success=True,
        proficiency=_proficiency_data(row),
    )


@router.post("/plan", response_model=PlanResponse)
async def plan_directive(
    body: PlanRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Plan the next tutor directive for the current user.

    Pre-filters features based on hard rules (route, targets, proficiency,
    prerequisites, completion signals) then optionally calls an LLM to
    pick the best candidate when multiple remain.
    """
    user_id = UUID(current_user["id"])

    # 1. Fetch proficiency map for this user + profile.
    prof_result = await db.execute(
        select(UserFeatureProficiency).where(
            UserFeatureProficiency.user_id == user_id,
            UserFeatureProficiency.business_profile_id == body.business_profile_id,
        )
    )
    proficiency_rows = prof_result.scalars().all()
    proficiency_map: dict[str, dict[str, Any]] = {
        row.feature_key: _proficiency_dict(row) for row in proficiency_rows
    }

    # 2. Compute or use provided business state.
    if body.business_state is not None:
        business_state = body.business_state
    else:
        business_state = await _compute_business_state(db, body.business_profile_id)

    # 3. Call the planner service.
    directive = await plan_tutor_directive(
        proficiency_map=proficiency_map,
        business_state=business_state,
        available_targets=body.available_targets,
        route=body.route,
        session_directive_count=body.session_directive_count,
    )

    return PlanResponse(directive=directive)


# ---------------------------------------------------------------------------
# Admin / Overlord endpoints
# ---------------------------------------------------------------------------


class TutorActivityUser(BaseModel):
    user_id: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    features: Dict[str, ProficiencyData]
    total_completions: int
    total_shown: int
    total_dismissed: int


class TutorActivityResponse(BaseModel):
    users: list[TutorActivityUser]


@router.get("/activity", response_model=TutorActivityResponse)
async def get_tutor_activity(
    business_profile_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Return tutor proficiency activity across all users (admin view)."""
    from app.models.user import User

    query = select(UserFeatureProficiency)
    if business_profile_id:
        query = query.where(
            UserFeatureProficiency.business_profile_id == business_profile_id
        )
    query = query.order_by(
        UserFeatureProficiency.user_id,
        UserFeatureProficiency.feature_key,
    )

    result = await db.execute(query)
    rows = result.scalars().all()

    # Group by user
    user_ids = list({row.user_id for row in rows})
    users_result = await db.execute(
        select(User).where(User.id.in_(user_ids))
    ) if user_ids else None
    user_map: Dict[str, Any] = {}
    if users_result:
        for u in users_result.scalars().all():
            user_map[str(u.id)] = u

    grouped: Dict[str, TutorActivityUser] = {}
    for row in rows:
        uid = str(row.user_id)
        if uid not in grouped:
            u = user_map.get(uid)
            grouped[uid] = TutorActivityUser(
                user_id=uid,
                email=getattr(u, "email", None) if u else None,
                display_name=getattr(u, "display_name", None) or getattr(u, "full_name", None) if u else None,
                features={},
                total_completions=0,
                total_shown=0,
                total_dismissed=0,
            )
        entry = grouped[uid]
        entry.features[row.feature_key] = _proficiency_data(row)
        entry.total_completions += row.completions
        entry.total_shown += row.tutor_shown_count
        entry.total_dismissed += row.tutor_dismissed_count

    return TutorActivityResponse(users=list(grouped.values()))
