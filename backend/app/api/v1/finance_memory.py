from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import authorize_business_profile_access_or_superadmin
from app.api.v1.business_settings import (
    KNOWLEDGE_MEMORY_FEATURE_KEY,
    ensure_business_ai_feature_accessible,
)
from app.core.config import settings
from app.core.database import get_db
from app.services.autonomy_heartbeat_service import AutonomyHeartbeatService
from app.services.daily_notes_service import DailyNotesService
from app.services.memory_projection_dispatcher import (
    dispatch_pending_memory_projections,
    emit_memory_projection_dispatch_event,
)
from app.services.memory_query_service import MemoryQueryService

router = APIRouter()


class DailyBriefRefreshResponse(BaseModel):
    success: bool
    daily_note_id: str
    title: str
    summary: str
    freshness_status: str


class FinancePulseRunResponse(BaseModel):
    success: bool
    heartbeat_run_id: str
    status: str
    summary: str | None = None


class MemoryProjectionDispatchResponse(BaseModel):
    success: bool
    mode: str
    processed: int = 0


class RebuildResponse(BaseModel):
    success: bool
    business_profile_id: str
    counts: dict


class ReplayResponse(BaseModel):
    success: bool
    replayed: int


class DeadLetterItem(BaseModel):
    id: str
    entity_type: str
    entity_id: str
    idempotency_key: str
    attempt_count: int
    last_error: str | None = None
    updated_at: str | None = None


class DeadLetterResponse(BaseModel):
    success: bool
    items: list[DeadLetterItem]
    total: int


async def superadmin_only(current_user: dict = Depends(deps.get_current_user)) -> dict:
    if not bool(current_user.get("is_superadmin")):
        raise HTTPException(status_code=403, detail="Superadmin access required")
    return current_user


@router.post("/{business_profile_id}/daily-brief/refresh", response_model=DailyBriefRefreshResponse)
async def refresh_daily_brief(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )
    note = await DailyNotesService(db).refresh_finance_daily_note(business_profile_id=business_profile_id)
    return DailyBriefRefreshResponse(
        success=True,
        daily_note_id=str(note.id),
        title=str(note.title),
        summary=str(note.summary),
        freshness_status=str(note.freshness_status),
    )


@router.post("/{business_profile_id}/finance-pulse/run", response_model=FinancePulseRunResponse)
async def run_finance_pulse(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )
    run = await AutonomyHeartbeatService(db).run_finance_heartbeat(
        business_profile_id=business_profile_id,
        reason="manual",
    )
    await db.commit()
    if settings.CHOREO_ENABLED:
        try:
            await emit_memory_projection_dispatch_event(batch_size=10)
        except Exception:
            pass
    return FinancePulseRunResponse(
        success=True,
        heartbeat_run_id=str(run.id),
        status=str(run.status),
        summary=str(run.summary) if run.summary is not None else None,
    )


@router.post("/projector/dispatch", response_model=MemoryProjectionDispatchResponse)
async def dispatch_memory_projector(
    request: Request,
    batch_size: int = Query(default=10, ge=1, le=100, alias="batchSize"),
    x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token"),
    current_user: dict = Depends(superadmin_only),
):
    _ = request
    _ = current_user
    if x_internal_token and settings.AGENT_PING_TOKEN and x_internal_token != settings.AGENT_PING_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid internal token")

    if settings.CHOREO_ENABLED:
        await emit_memory_projection_dispatch_event(batch_size=batch_size)
        return MemoryProjectionDispatchResponse(success=True, mode="choreo", processed=0)

    processed = await dispatch_pending_memory_projections(batch_size=batch_size)
    return MemoryProjectionDispatchResponse(success=True, mode="direct", processed=processed)


@router.post("/{business_profile_id}/rebuild", response_model=RebuildResponse)
async def rebuild_finance_memory(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    from app.services.finance_semantic_projection import sync_finance_semantic_memory
    from app.services.pattern_learning_service import sync_business_patterns_to_memory

    semantic_counts = await sync_finance_semantic_memory(db, business_profile_id=business_profile_id)
    pattern_counts = await sync_business_patterns_to_memory(db, business_profile_id=business_profile_id)
    await db.commit()
    combined = {**semantic_counts, **pattern_counts}

    if settings.CHOREO_ENABLED:
        try:
            await emit_memory_projection_dispatch_event(batch_size=50)
        except Exception:
            pass

    return RebuildResponse(
        success=True,
        business_profile_id=str(business_profile_id),
        counts=combined,
    )


@router.post("/projector/replay", response_model=ReplayResponse)
async def replay_dead_letter_projections(
    request: Request,
    current_user: dict = Depends(superadmin_only),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import update
    from app.models.daily_memory import MemoryProjectionOutbox, MemoryProjectionStatus

    result = await db.execute(
        update(MemoryProjectionOutbox)
        .where(MemoryProjectionOutbox.status.in_([
            MemoryProjectionStatus.DEAD.value,
            MemoryProjectionStatus.FAILED.value,
        ]))
        .values(
            status=MemoryProjectionStatus.PENDING.value,
            attempt_count=0,
            last_error=None,
            next_attempt_at=None,
        )
    )
    await db.commit()
    replayed = result.rowcount or 0

    if settings.CHOREO_ENABLED and replayed:
        try:
            await emit_memory_projection_dispatch_event(batch_size=50)
        except Exception:
            pass

    return ReplayResponse(success=True, replayed=replayed)


@router.get("/projector/dead-letter", response_model=DeadLetterResponse)
async def list_dead_letter_items(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict = Depends(superadmin_only),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func, select
    from app.models.daily_memory import MemoryProjectionOutbox, MemoryProjectionStatus

    total_result = await db.execute(
        select(func.count()).select_from(MemoryProjectionOutbox).where(
            MemoryProjectionOutbox.status == MemoryProjectionStatus.DEAD.value,
        )
    )
    total = int(total_result.scalar_one() or 0)

    items_result = await db.execute(
        select(MemoryProjectionOutbox)
        .where(MemoryProjectionOutbox.status == MemoryProjectionStatus.DEAD.value)
        .order_by(MemoryProjectionOutbox.updated_at.desc())
        .limit(limit)
    )
    items = []
    for row in items_result.scalars().all():
        items.append(DeadLetterItem(
            id=str(row.id),
            entity_type=str(row.entity_type),
            entity_id=str(row.entity_id),
            idempotency_key=str(row.idempotency_key),
            attempt_count=int(row.attempt_count or 0),
            last_error=str(row.last_error) if row.last_error else None,
            updated_at=row.updated_at.isoformat() if row.updated_at else None,
        ))

    return DeadLetterResponse(success=True, items=items, total=total)


@router.post("/{business_profile_id}/query/evidence-path")
async def query_evidence_path(
    business_profile_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db, business_profile_id=business_profile_id, current_user=current_user,
    )
    body = await request.json()
    result = await MemoryQueryService().get_evidence_path(
        business_profile_id=str(business_profile_id),
        pattern_id=body.get("pattern_id"),
        source_id=body.get("source_id"),
    )
    return {"success": True, **result}


@router.post("/{business_profile_id}/query/similar-transactions")
async def query_similar_transactions(
    business_profile_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db, business_profile_id=business_profile_id, current_user=current_user,
    )
    body = await request.json()
    entity_id = str(body.get("entity_id") or "").strip()
    if not entity_id:
        raise HTTPException(status_code=400, detail="entity_id required")
    result = await MemoryQueryService().get_similar_transactions(
        business_profile_id=str(business_profile_id),
        entity_id=entity_id,
        limit=int(body.get("limit") or 10),
    )
    return {"success": True, **result}


@router.post("/{business_profile_id}/query/profile-patterns")
async def query_profile_patterns(
    business_profile_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db, business_profile_id=business_profile_id, current_user=current_user,
    )
    await ensure_business_ai_feature_accessible(
        db,
        business_profile_id,
        current_user,
        KNOWLEDGE_MEMORY_FEATURE_KEY,
        detail="Memory is disabled for this business",
    )
    body = await request.json()
    await MemoryQueryService().get_finance_prompt_context(
        business_profile_id=str(business_profile_id),
    )
    # Also query patterns directly from hybrie-memory
    import httpx
    base_url = str(settings.HYBRIE_MEMORY_URL or "").strip().rstrip("/")
    patterns = []
    if base_url:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                res = await client.post(
                    f"{base_url}/v1/query/profile-patterns",
                    json={
                        "business_profile_id": str(business_profile_id),
                        "pattern_type": body.get("pattern_type"),
                        "limit": body.get("limit", 10),
                    },
                )
                if res.is_success:
                    patterns = res.json().get("patterns", [])
        except Exception:
            pass
    return {"success": True, "patterns": patterns}


@router.get("/{business_profile_id}/query/knowledge-summary")
async def query_knowledge_summary(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db, business_profile_id=business_profile_id, current_user=current_user,
    )
    await ensure_business_ai_feature_accessible(
        db,
        business_profile_id,
        current_user,
        KNOWLEDGE_MEMORY_FEATURE_KEY,
        detail="Memory is disabled for this business",
    )
    result = await MemoryQueryService().get_knowledge_summary(
        business_profile_id=str(business_profile_id),
    )

    # Auto-seed: if graph is empty, trigger a rebuild in the background
    if result.get("total_nodes", 0) == 0:
        import asyncio
        asyncio.create_task(_auto_seed_if_empty(business_profile_id))
    return {"success": True, **result}


async def _auto_seed_if_empty(business_profile_id: UUID) -> None:
    """Background: rebuild and dispatch memory projections for a profile with an empty graph."""
    import logging
    logger = logging.getLogger(__name__)
    try:
        from app.core.database import get_async_session
        from app.services.finance_semantic_projection import sync_finance_semantic_memory
        from app.services.pattern_learning_service import sync_business_patterns_to_memory
        from app.services.memory_projection_dispatcher import dispatch_pending_memory_projections

        async with get_async_session() as session:
            semantic = await sync_finance_semantic_memory(session, business_profile_id=business_profile_id)
            patterns = await sync_business_patterns_to_memory(session, business_profile_id=business_profile_id)
            await session.commit()

        total = sum(semantic.values()) + sum(patterns.values())
        if total:
            await dispatch_pending_memory_projections(batch_size=50)
            logger.info("Auto-seed completed for profile=%s: %s items", business_profile_id, total)
    except Exception as exc:
        logger.warning("Auto-seed failed for profile=%s: %s", business_profile_id, exc)
