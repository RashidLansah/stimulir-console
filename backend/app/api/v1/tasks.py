import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Header
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.database import get_db, get_async_session
from app.core.config import settings
from app.api import deps, rbac
from app.api.business_scope import (
    resolve_authorized_business_scope,
)
# WebSocket deprecated - replaced by lease-based worker loop (polling)
# from app.api.websocket import broadcast_task_created, broadcast_task_updated, broadcast_task_deleted
from sqlalchemy import cast, String, or_, literal
from app.models.task import Task, TaskStatus, TaskType
from app.models.integration import IntegrationConnection
from app.models.user import ProfileMember
from pydantic import BaseModel, field_validator
from typing import List, Optional, Any
from datetime import datetime, timedelta
from uuid import UUID
import math
import logging

from app.services import durable_sessions as ds
from app.services.continuation import build_continuation_context
from app.services.audit_mode import infer_task_audit_domain, resolve_audit_mode_for_new_task
from app.services.autumn import AutumnError, autumn_service
from app.services.autumn_customer_provisioning import ensure_customer_default_plan
from app.services.confidence_scale import normalize_confidence_to_percent
from app.api.v1.business_profiles import _resolve_current_user_id
from app.services.posthog_client import get_posthog_client, identify_context, new_context

# Heavy keys inside Task.extracted_data that we strip from list/stream queries
# to keep Supabase pooler egress low. Detail endpoints still return the full
# extracted_data (they're 1 row per call). See docs/egress.md.
_HEAVY_EXTRACTED_KEYS = (
    "executor_plan",
    "durable_session_metadata",
    "execution_timeline",
    "raw_data",
    "browser_session",
)


def _trimmed_extracted_data_column():
    """Return a SQL expression that strips heavy keys from Task.extracted_data.

    Uses PostgreSQL's ``jsonb - text`` operator, which removes a key from a
    JSONB object. Chaining multiple ``-`` operators strips each key in turn.

    Falls back to the raw column on non-PostgreSQL dialects (e.g. SQLite in
    tests), where the ``-`` operator isn't defined and egress is not a
    concern anyway.
    """
    from app.core.database import engine as _engine

    is_postgres = _engine.dialect.name == "postgresql"
    if not is_postgres:
        return Task.extracted_data.label("extracted_data")
    expr = Task.extracted_data
    for key in _HEAVY_EXTRACTED_KEYS:
        expr = expr.op("-")(literal(key))
    return expr.label("extracted_data")

router = APIRouter()
logger = logging.getLogger(__name__)
_MISSING = object()


def _collect_evidence_document_ids(extracted: Any) -> set[str]:
    """
    Collect document IDs from task extracted_data fields used by finance ingestion.
    """
    if not isinstance(extracted, dict):
        return set()

    out: set[str] = set()

    def _push(value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if text:
            out.add(text)

    for key in ("input_document_id", "output_csv_document_id", "output_json_document_id"):
        _push(extracted.get(key))

    evidence = extracted.get("evidence_doc_ids")
    if isinstance(evidence, list):
        for value in evidence:
            _push(value)

    for key in ("matched_invoice", "invoice_details"):
        node = extracted.get(key)
        if not isinstance(node, dict):
            continue
        _push(node.get("document_id"))
        _push(node.get("doc_id"))
        _push(node.get("id"))
        nested = node.get("evidence_doc_ids")
        if isinstance(nested, list):
            for value in nested:
                _push(value)

    return out


def _parse_uuid_safe(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except Exception:
        return None


def _provider_uses_tool_source(provider: str) -> bool:
    provider_key = str(provider or "").strip().lower()
    if provider_key == "xero":
        source = str(getattr(settings, "ACCOUNTING_XERO_SOURCE", "accountingcli") or "accountingcli").strip().lower()
        return source in {"tool", "tool_accounting", "accountingcli"}
    if provider_key == "quickbooks":
        source = str(getattr(settings, "ACCOUNTING_PROVIDER_QUICKBOOKS_SOURCE", "accountingcli") or "accountingcli").strip().lower()
        return source in {"tool", "tool_accounting", "accountingcli"}
    if provider_key == "free_agent":
        source = str(getattr(settings, "ACCOUNTING_PROVIDER_FREE_AGENT_SOURCE", "accountingcli") or "accountingcli").strip().lower()
        return source in {"tool", "tool_accounting", "accountingcli"}
    return False


def task_to_dict(task: Task) -> dict:
    """Convert a Task model to a dictionary for WebSocket broadcast"""
    return {
        "id": str(task.id),
        "task_type": task.task_type,
        "summary": task.summary,
        "status": task.status,
        "confidence_score": task.confidence_score,
        "extracted_data": task.extracted_data,
        "business_profile_id": str(task.business_profile_id) if task.business_profile_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "verified_at": task.verified_at.isoformat() if task.verified_at else None,
        "verified_by": str(task.verified_by) if task.verified_by else None,
        "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
        "source_status": task.source_status or "active",
        "source_task_id": str(task.source_task_id) if task.source_task_id else None,
        "origin_kind": task.origin_kind,
        "origin_id": str(task.origin_id) if task.origin_id else None,
        "tags": task.tags or [],
    }

class TaskBase(BaseModel):
    task_type: str
    summary: str
    status: str
    confidence_score: Optional[float] = None
    extracted_data: dict
    business_profile_id: Optional[UUID] = None

class TaskCreate(TaskBase):
    pass

class BrowserExecution(BaseModel):
    """Browser agent execution details"""
    sessionId: Optional[str] = None
    startedAt: Optional[str] = None
    completedAt: Optional[str] = None
    result: Optional[str] = None  # success, partial, failed, needs_context
    contextGathered: Optional[dict] = None
    error: Optional[str] = None


class TaskUpdate(BaseModel):
    status: Optional[str] = None
    verified_at: Optional[Any] = None  # Accept any, we'll convert
    verified_by: Optional[UUID] = None
    confidenceScore: Optional[float] = None  # Allow updating confidence from browser
    browserExecution: Optional[BrowserExecution] = None  # Browser agent execution data
    tags: Optional[List[str]] = None  # Task tags (e.g., needs_context, auto_matched)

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


class TaskDetailsUpdate(BaseModel):
    summary: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    vendor: Optional[str] = None
    category: Optional[str] = None
    date: Optional[str] = None
    description: Optional[str] = None
    invoice_number: Optional[str] = None
    due_on: Optional[str] = None
    tax: Optional[Any] = None
    tax_code: Optional[str] = None
    vat_number: Optional[str] = None

    @field_validator('amount')
    @classmethod
    def validate_amount(cls, v):
        if v is None:
            return None
        if not math.isfinite(v):
            raise ValueError("amount must be a finite number")
        return v

class TaskOut(TaskBase):
    id: UUID
    created_at: datetime
    verified_at: Optional[datetime]
    verified_by: Optional[UUID]
    source_connection_id: Optional[UUID] = None
    source_status: Optional[str] = "active"
    source_task_id: Optional[UUID] = None  # Task lineage (reconciliation -> bank_transaction)
    origin_kind: Optional[str] = None
    origin_id: Optional[UUID] = None
    tags: Optional[List[str]] = []  # Task classification tags
    execution_mode: Optional[str] = None  # 'api' or 'browser'
    session_recording_url: Optional[str] = None  # URL to Supabase recording
    session_recording_duration: Optional[float] = None  # Duration in seconds
    leased_by: Optional[str] = None  # Which worker has the lease (e.g., 'bookkeeper-worker', 'research-worker')

    class Config:
        from_attributes = True


class ReleaseLeaseResponse(BaseModel):
    success: bool
    task_id: str
    new_status: str
    enqueue_seq: int
    message: str


class TaskContinuationOut(BaseModel):
    task_id: str
    business_profile_id: Optional[str] = None
    ops_domain: str
    latest_status: str
    last_actor: Optional[str] = None
    next_recommended_action: str
    deep_link_path: str


def _normalize_optional_string(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    trimmed = value.strip()
    if trimmed == "":
        return None
    return trimmed


def _set_or_clear_string_aliases(
    extracted: dict[str, Any],
    value: Optional[str],
    keys: tuple[str, ...],
) -> None:
    if value is None:
        for key in keys:
            extracted.pop(key, None)
        return
    for key in keys:
        extracted[key] = value


def _set_or_clear_json_aliases(
    extracted: dict[str, Any],
    value: Any,
    keys: tuple[str, ...],
) -> None:
    if value is None:
        for key in keys:
            extracted.pop(key, None)
        return
    for key in keys:
        extracted[key] = value


def _apply_invoice_container_overrides(
    extracted: dict[str, Any],
    *,
    vendor: Any = _MISSING,
    category: Any = _MISSING,
    date: Any = _MISSING,
    description: Any = _MISSING,
    invoice_number: Any = _MISSING,
    due_on: Any = _MISSING,
    tax_value: Any = _MISSING,
    tax_code: Any = _MISSING,
    vat_number: Any = _MISSING,
) -> None:
    for key in ("invoice_details", "matched_invoice", "accounting_invoice_context"):
        node = extracted.get(key)
        if not isinstance(node, dict):
            continue

        updated = dict(node)
        if vendor is not _MISSING:
            if vendor is None:
                for alias in ("vendor_name", "contact_name", "supplier_name", "payee"):
                    updated.pop(alias, None)
            else:
                updated["vendor_name"] = vendor
                updated["contact_name"] = vendor

        if category is not _MISSING:
            if category is None:
                for alias in ("category", "category_name", "account_name", "account_category_name"):
                    updated.pop(alias, None)
            else:
                updated["category"] = category
                updated["category_name"] = category
                updated["account_name"] = category
                updated["account_category_name"] = category

        if date is not _MISSING:
            if date is None:
                for alias in ("date", "invoice_date", "dated_on"):
                    updated.pop(alias, None)
            else:
                updated["date"] = date
                updated["invoice_date"] = date

        if description is not _MISSING:
            if description is None:
                updated.pop("description", None)
                line_items = updated.get("line_items")
                if isinstance(line_items, list):
                    for item in line_items:
                        if isinstance(item, dict):
                            item.pop("description", None)
            else:
                updated["description"] = description
                line_items = updated.get("line_items")
                if isinstance(line_items, list) and line_items:
                    first = line_items[0]
                    if isinstance(first, dict):
                        first["description"] = description

        if invoice_number is not _MISSING:
            if invoice_number is None:
                for alias in ("invoice_number", "invoice_id"):
                    updated.pop(alias, None)
            else:
                updated["invoice_number"] = invoice_number

        if due_on is not _MISSING:
            if due_on is None:
                for alias in ("due_on", "due_date"):
                    updated.pop(alias, None)
            else:
                updated["due_on"] = due_on
                updated["due_date"] = due_on

        if tax_value is not _MISSING:
            if tax_value is None:
                updated.pop("tax", None)
            else:
                updated["tax"] = tax_value

        if tax_code is not _MISSING:
            if tax_code is None:
                for alias in ("tax_code", "tax_type"):
                    updated.pop(alias, None)
            else:
                updated["tax_code"] = tax_code
                updated["tax_type"] = tax_code

        if vat_number is not _MISSING:
            if vat_number is None:
                for alias in ("vat_number", "vat_no", "tax_number"):
                    updated.pop(alias, None)
            else:
                updated["vat_number"] = vat_number
                updated["vat_no"] = vat_number
                updated["tax_number"] = vat_number

        extracted[key] = updated


def _raise_autumn_http_error(exc: AutumnError) -> None:
    detail: dict[str, Any] = {"message": exc.message}
    if exc.details is not None:
        detail["provider_error"] = exc.details
    raise HTTPException(status_code=exc.status_code, detail=detail)


def _check_allowed(check_data: dict[str, Any]) -> bool:
    allowed = check_data.get("allowed")
    return isinstance(allowed, bool) and allowed

@router.get("/", response_model=List[TaskOut])
async def read_tasks(
    request: Request,
    skip: int = 0,
    limit: int = 100,
    business_profile_id: Optional[UUID] = None,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Read tasks. If business_profile_id is provided, checks membership.
    Otherwise, returns tasks from profiles the user belongs to.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=False,
        context="tasks list",
    )
    resolved_business_profile_id = scope.business_profile_id if scope else None
    user_id = UUID(current_user["id"])
    is_superadmin = bool(current_user.get("is_superadmin"))

    # Base query for memberships
    user_profile_ids: list[UUID] = []
    if not is_superadmin:
        membership_query = select(ProfileMember.profile_id).where(ProfileMember.user_id == user_id)
        result = await db.execute(membership_query)
        user_profile_ids = result.scalars().all()

    if resolved_business_profile_id:
        if not is_superadmin and resolved_business_profile_id not in user_profile_ids:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

        query = select(Task).where(
            Task.business_profile_id == resolved_business_profile_id,
            Task.deleted_at.is_(None),  # Exclude soft-deleted tasks
        )
    elif is_superadmin:
        query = select(Task).where(
            Task.deleted_at.is_(None),
        )
    else:
        query = select(Task).where(
            Task.business_profile_id.in_(user_profile_ids),
            Task.deleted_at.is_(None),
        )

    result = await db.execute(query.offset(skip).limit(limit).order_by(Task.confidence_score.desc()))
    tasks = result.scalars().all()
    return tasks


@router.get("/events")
async def stream_task_events(
    request: Request,
    business_profile_id: UUID,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    token: str = Query(...),
    since: Optional[datetime] = None,
    poll_interval_ms: int = Query(default=3000, ge=500, le=10_000),
    current_user: dict = Depends(deps.get_current_user_from_token),
):
    """
    SSE stream for task updates scoped to a business profile.

    Used by desktop/mobile clients to invalidate task caches without full polling loops.
    """
    async with get_async_session() as auth_db:
        scope = await resolve_authorized_business_scope(
            db=auth_db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            required=True,
            context="task event stream",
        )
        if scope is None:
            raise HTTPException(status_code=500, detail="Missing business scope")
        resolved_business_profile_id = scope.business_profile_id
        if not bool(current_user.get("is_superadmin")):
            user_id = await _resolve_current_user_id(current_user, auth_db)
            member_result = await auth_db.execute(
                select(ProfileMember).where(
                    ProfileMember.profile_id == resolved_business_profile_id,
                    ProfileMember.user_id == user_id,
                )
            )
            member = member_result.scalar_one_or_none()
            if not member:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Enforce a server-side minimum poll interval so older clients cannot
    # unintentionally overload DB with very fast task-event polling.
    poll_seconds = max(3.0, float(poll_interval_ms) / 1000.0)
    initial_cursor = since or datetime.utcnow()
    heartbeat_interval = timedelta(seconds=10)

    def _encode_sse(event: str, payload: dict[str, Any]) -> str:
        return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"

    async def event_stream():
        cursor = initial_cursor
        heartbeat_due_at = datetime.utcnow() + heartbeat_interval
        yield _encode_sse(
            "ready",
            {
                "business_profile_id": str(resolved_business_profile_id),
                "cursor": cursor.isoformat(),
            },
        )
        while True:
            if await request.is_disconnected():
                break

            now = datetime.utcnow()
            # Egress optimisation: SSE consumers (DesktopSplitView, MobileTasks)
            # treat ``task_event`` as a refetch signal and ignore the payload.
            # We therefore only fetch the columns required to identify the
            # change and skip the heavy ``extracted_data`` JSONB.
            async with get_async_session() as poll_db:
                changed_result = await poll_db.execute(
                    select(
                        Task.id,
                        Task.task_type,
                        Task.status,
                        Task.deleted_at,
                    )
                    .where(
                        Task.business_profile_id == resolved_business_profile_id,
                        or_(
                            Task.created_at >= cursor,
                            Task.verified_at >= cursor,
                            Task.completed_at >= cursor,
                            Task.deleted_at >= cursor,
                            Task.leased_at >= cursor,
                            Task.last_attempt_at >= cursor,
                            Task.last_error_at >= cursor,
                        ),
                    )
                    .order_by(Task.created_at.desc())
                    .limit(100)
                )
                changed_rows = changed_result.all()
            emitted = 0

            for row in changed_rows:
                event_type = "task_deleted" if row.deleted_at and row.deleted_at >= cursor else "task_updated"
                payload = {
                    "id": str(row.id),
                    "task_type": row.task_type,
                    "status": row.status,
                    "event_type": event_type,
                    "cursor": now.isoformat(),
                }
                yield _encode_sse("task_event", payload)
                emitted += 1

            if emitted == 0 and now >= heartbeat_due_at:
                heartbeat_due_at = now + heartbeat_interval
                yield _encode_sse(
                    "heartbeat",
                    {
                        "business_profile_id": str(resolved_business_profile_id),
                        "cursor": now.isoformat(),
                    },
                )

            cursor = now
            await asyncio.sleep(poll_seconds)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=headers)


@router.get("/{task_id}/continuation", response_model=TaskContinuationOut)
async def get_task_continuation(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Return a normalized continuation payload for cross-device continuation.
    """
    result = await db.execute(select(Task).where(Task.id == task_id))
    task = result.scalars().first()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")

    ctx = build_continuation_context(task)
    return TaskContinuationOut(**ctx.to_dict())

@router.post("/", response_model=TaskOut)
async def create_task(
    task: TaskCreate,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=task.business_profile_id,
        required=True,
        context="task creation",
    )
    payload = task.model_dump()
    payload["business_profile_id"] = scope.business_profile_id if scope else None
    business_profile_id = payload.get("business_profile_id")
    if business_profile_id:
        customer_id = str(business_profile_id)
        check_payload = {
            "customer_id": customer_id,
            "feature_id": "tasks_per_agent",
            "required_balance": 1,
        }
        try:
            check_data = await autumn_service.check_feature(check_payload)
        except AutumnError as exc:
            if exc.status_code != 404:
                _raise_autumn_http_error(exc)
            check_data = {}

        if not _check_allowed(check_data):
            try:
                await ensure_customer_default_plan(
                    customer_id=customer_id,
                    customer_name=None,
                    customer_email=None,
                )
                check_data = await autumn_service.check_feature(check_payload)
            except AutumnError as exc:
                _raise_autumn_http_error(exc)

            if not _check_allowed(check_data):
                message = str(check_data.get("message") or "Task limit reached for this billing plan")
                raise HTTPException(status_code=403, detail=message)

    if business_profile_id:
        domain = infer_task_audit_domain(payload.get("task_type"), payload.get("extracted_data"))
        payload["audit_mode_preference"] = await resolve_audit_mode_for_new_task(
            db,
            business_profile_id,
            domain,
        )
    db_task = Task(**payload)
    db.add(db_task)
    await db.commit()
    await db.refresh(db_task)

    # Track usage only after a successful task creation commit.
    if business_profile_id:
        try:
            await autumn_service.track_feature(
                {
                    "customer_id": str(business_profile_id),
                    "feature_id": "tasks_per_agent",
                    "value": 1,
                }
            )
        except AutumnError as exc:
            logger.warning(
                "Autumn track failed for tasks_per_agent customer_id=%s task_id=%s: %s",
                business_profile_id,
                db_task.id,
                exc.message,
            )

    # WebSocket deprecated - clients poll via worker loop instead
    # if db_task.business_profile_id:
    #     await broadcast_task_created(str(db_task.business_profile_id), task_to_dict(db_task))

    # PostHog analytics
    try:
        posthog = get_posthog_client()
        actor_id = str(current_user.get("id") or "")
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "task_created",
                properties={
                    "task_type": db_task.task_type,
                    "profile_id": str(db_task.business_profile_id) if db_task.business_profile_id else None,
                },
            )
    except Exception:
        logger.debug("PostHog capture failed in create_task", exc_info=True)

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
    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Not a member of this business profile")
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

    previous_status = db_task.status

    # Check permissions (Owner, Accountant, or Staff of the business)
    if db_task.business_profile_id:
        role = await rbac.get_user_role_in_profile(db_task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Permission denied")

    update_data = task_update.model_dump(exclude_unset=True)

    # Handle browser execution data separately
    browser_execution = update_data.pop('browserExecution', None)
    confidence_score = update_data.pop('confidenceScore', None)

    # Update confidence score if provided
    if confidence_score is not None:
        db_task.confidence_score = normalize_confidence_to_percent(confidence_score)

    # Merge browser execution data into extracted_data
    if browser_execution:
        existing_data = db_task.extracted_data or {}
        existing_browser = existing_data.get('browserExecution', {})
        # Merge new browser execution data with existing
        merged_browser = {**existing_browser, **{k: v for k, v in browser_execution.items() if v is not None}}
        existing_data['browserExecution'] = merged_browser
        db_task.extracted_data = existing_data

        # Update browser_session_id if provided
        if browser_execution.get('sessionId'):
            try:
                db_task.browser_session_id = UUID(browser_execution['sessionId'])
            except ValueError:
                pass  # Invalid UUID, ignore

    # Apply remaining standard updates
    for key, value in update_data.items():
        setattr(db_task, key, value)

    # EngineeringOps sync-back idempotency: bump a per-task sequence number on each status change.
    # This gives stable dedupe keys for the ops outbox (Linear sync-back).
    try:
        if db_task.status != previous_status and str(db_task.task_type or "").lower().startswith("engineering_"):
            extracted = db_task.extracted_data if isinstance(db_task.extracted_data, dict) else {}
            raw_seq = extracted.get("ops_sync_seq")
            seq = 0
            if isinstance(raw_seq, int):
                seq = raw_seq
            elif isinstance(raw_seq, str) and raw_seq.isdigit():
                seq = int(raw_seq)
            seq += 1
            extracted["ops_sync_seq"] = seq
            db_task.extracted_data = extracted
    except Exception:
        pass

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

    # Durable session: record status changes as human actions (best-effort).
    try:
        if db_task.status != previous_status:
            session_id = db_task.source_task_id or db_task.id
            extracted = db_task.extracted_data or {}
            ds_meta = extracted.get("durable_session", {}) if isinstance(extracted, dict) else {}
            fork_id = ds_meta.get("active_fork_id")
            fork = None
            if fork_id:
                try:
                    fork = await ds.get_fork(db, fork_id=UUID(str(fork_id)))
                except Exception:
                    fork = None
            if fork is None:
                fork = await ds.get_latest_fork(db, session_id=session_id)

            if fork:
                actor_id = current_user.get("email") or current_user.get("id")
                await ds.append_event(
                    db,
                    session_id=session_id,
                    fork_id=fork.id,
                    event_type=ds.DurableSessionEventTypes.TASK_STATUS_CHANGED,
                    actor_type="user",
                    actor_id=actor_id,
                    idempotency_key=f"status_change:{db_task.id}:{previous_status}:{db_task.status}:{db_task.updated_at.isoformat() if db_task.updated_at else ''}",
                    payload={
                        "task_id": str(db_task.id),
                        "from_status": previous_status,
                        "to_status": db_task.status,
                    },
                )
                await db.commit()
    except Exception:
        pass

    # EngineeringOps: enqueue Linear sync-back (best-effort).
    try:
        if db_task.status != previous_status and str(db_task.task_type or "").lower().startswith("engineering_"):
            from app.services.engineering_ops_sync import enqueue_linear_sync_for_task_status_change

            await enqueue_linear_sync_for_task_status_change(db, task=db_task, previous_status=previous_status)
            await db.commit()
    except Exception:
        pass

    # PostHog analytics — track human task verification decisions
    if db_task.status != previous_status and db_task.status in (
        TaskStatus.APPROVED.value,
        TaskStatus.REJECTED.value,
        TaskStatus.NEEDS_CONTEXT.value,
    ):
        try:
            posthog = get_posthog_client()
            actor_id = str(current_user.get("id") or "")
            with new_context():
                identify_context(actor_id)
                posthog.capture(
                    "task_verified",
                    properties={
                        "decision": db_task.status,
                        "task_type": db_task.task_type,
                        "profile_id": str(db_task.business_profile_id) if db_task.business_profile_id else None,
                        "confidence_score": db_task.confidence_score,
                    },
                )
        except Exception:
            logger.debug("PostHog capture failed in update_task", exc_info=True)

    # Trigger bookkeeper worker on high-confidence approval
    if (previous_status != TaskStatus.APPROVED.value and
        db_task.status == TaskStatus.APPROVED.value and
        db_task.confidence_score is not None and
        db_task.confidence_score >= 50 and
        db_task.task_type in (TaskType.INVOICE.value, TaskType.EXPENSE.value, TaskType.RECONCILIATION.value)):
        try:
            # Store original state for recovery on permanent failure.
            # IMPORTANT: Use full object reassignment (not in-place mutation) so SQLAlchemy
            # detects the change on Column(JSON) and persists it on commit.
            _base_extracted = dict(db_task.extracted_data) if isinstance(db_task.extracted_data, dict) else {}

            bookkeeping_mode = "browser"
            provider_name = str(_base_extracted.get("provider") or "").strip().lower() or None
            source_connection_owner_user_id: Optional[str] = None
            if (
                bool(getattr(settings, "ACCOUNTING_PUBLISH_ON_APPROVAL_ENABLED", True))
                and db_task.task_type == TaskType.RECONCILIATION.value
                and db_task.source_connection_id
            ):
                source_conn = await db.get(IntegrationConnection, db_task.source_connection_id)
                if source_conn:
                    provider_name = str(source_conn.provider or provider_name or "").strip().lower() or None
                    if source_conn.connected_by:
                        source_connection_owner_user_id = str(source_conn.connected_by)
                if (
                    provider_name
                    and source_connection_owner_user_id
                    and _provider_uses_tool_source(provider_name)
                ):
                    bookkeeping_mode = "api_publish"

            # Preserve original task type/status for recovery on permanent failure
            if not _base_extracted.get("original_task_type"):
                _base_extracted["original_task_type"] = db_task.task_type
            if not _base_extracted.get("original_status"):
                _base_extracted["original_status"] = db_task.status

            # Increment enqueue sequence so each approval emits a unique Choreo idempotency key
            seq_key = (
                "accounting_publish_enqueue_seq"
                if bookkeeping_mode == "api_publish"
                else "bookkeeping_enqueue_seq"
            )
            raw_seq = _base_extracted.get(seq_key)
            seq = 0
            if isinstance(raw_seq, int):
                seq = raw_seq
            elif isinstance(raw_seq, str) and raw_seq.isdigit():
                seq = int(raw_seq)
            seq += 1
            _base_extracted[seq_key] = seq
            _base_extracted["bookkeeping_mode"] = bookkeeping_mode
            if bookkeeping_mode == "api_publish":
                _base_extracted["bookkeeping_enqueue_seq"] = seq
                if provider_name:
                    _base_extracted["provider"] = provider_name
                if source_connection_owner_user_id:
                    _base_extracted["source_connection_user_id"] = source_connection_owner_user_id
                    _base_extracted["source_connection_owner_user_id"] = source_connection_owner_user_id
                publish_meta = dict(_base_extracted.get("accounting_publish") or {})
                publish_meta.update(
                    {
                        "status": "queued",
                        "mode": "api_publish",
                        "provider": provider_name,
                        "last_queued_at": datetime.utcnow().isoformat(),
                        "attempt_count": 0,
                    }
                )
                _base_extracted["accounting_publish"] = publish_meta

            # Full reassignment — SQLAlchemy detects this as a change and persists on commit
            db_task.extracted_data = _base_extracted
            # Transition task to bookkeeping
            target_max_attempts = int(
                getattr(
                    settings,
                    "ACCOUNTING_PUBLISH_TASK_MAX_ATTEMPTS" if bookkeeping_mode == "api_publish" else "BOOKKEEPER_TASK_MAX_ATTEMPTS",
                    6,
                )
                or 6
            )
            db_task.task_type = TaskType.BOOKKEEPING.value
            db_task.status = TaskStatus.BOOKKEEPING.value
            # Retry budget isolation:
            # entering bookkeeping must not inherit attempts consumed by previous
            # workers (research/ingestion/manual cycles). API publish and browser
            # bookkeeping each manage their own lifecycle from a fresh counter.
            db_task.attempt_count = 0
            db_task.last_attempt_at = None
            db_task.max_attempts = max(int(db_task.max_attempts or 0), target_max_attempts)
            await db.commit()
            await db.refresh(db_task)

            # Emit Choreo event to trigger bookkeeper worker
            from app.services.bookkeeper_worker import emit_bookkeeping_event
            await emit_bookkeeping_event(
                task_id=str(db_task.id),
                business_profile_id=str(db_task.business_profile_id) if db_task.business_profile_id else None,
                enqueue_seq=int(db_task.extracted_data.get(seq_key) or 0) if isinstance(db_task.extracted_data, dict) else 0,
                db=db,
            )
            # Commit outbox row so the dispatcher can deliver the event.
            await db.commit()
        except Exception as e:
            # Log error but don't fail the request
            import logging
            logging.getLogger(__name__).warning(f"Failed to trigger bookkeeper for task {db_task.id}: {e}")

    # WebSocket deprecated - clients poll via worker loop instead
    # if db_task.business_profile_id:
    #     await broadcast_task_updated(str(db_task.business_profile_id), task_to_dict(db_task))

    return db_task


@router.patch("/{task_id}/details", response_model=TaskOut)
async def patch_task_details(
    task_id: UUID,
    details_update: TaskDetailsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    result = await db.execute(select(Task).where(Task.id == task_id))
    db_task = result.scalars().first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    # Keep identical authorization semantics to task status updates.
    if db_task.business_profile_id:
        role = await rbac.get_user_role_in_profile(db_task.business_profile_id, current_user, db)
        if not role:
            raise HTTPException(status_code=403, detail="Permission denied")

    if db_task.status in {TaskStatus.LEASED.value, TaskStatus.BOOKKEEPING.value}:
        raise HTTPException(
            status_code=409,
            detail=f"Task details cannot be edited while status is '{db_task.status}'",
        )

    update_data = details_update.model_dump(exclude_unset=True)

    if "summary" in update_data:
        db_task.summary = _normalize_optional_string(update_data.get("summary"))

    extracted = dict(db_task.extracted_data) if isinstance(db_task.extracted_data, dict) else {}

    if "amount" in update_data:
        amount_value = update_data.get("amount")
        if amount_value is None:
            extracted.pop("amount", None)
        else:
            extracted["amount"] = amount_value

    currency = None
    if "currency" in update_data:
        currency = _normalize_optional_string(update_data.get("currency"))
        if currency is not None:
            currency = currency.upper()
        _set_or_clear_string_aliases(extracted, currency, ("currency", "currency_code", "currencyCode"))

    vendor = None
    if "vendor" in update_data:
        vendor = _normalize_optional_string(update_data.get("vendor"))
        _set_or_clear_string_aliases(
            extracted,
            vendor,
            ("vendor", "vendor_name", "contact_name", "supplier_name", "payee"),
        )

    category = None
    if "category" in update_data:
        category = _normalize_optional_string(update_data.get("category"))
        _set_or_clear_string_aliases(
            extracted,
            category,
            ("category", "category_name", "account_name", "account_category_name", "suggested_account"),
        )

    date_value = None
    if "date" in update_data:
        date_value = _normalize_optional_string(update_data.get("date"))
        _set_or_clear_string_aliases(extracted, date_value, ("date", "invoice_date", "dated_on"))

    description = None
    if "description" in update_data:
        description = _normalize_optional_string(update_data.get("description"))
        if description is None:
            extracted.pop("description", None)
        else:
            extracted["description"] = description
        line_items = extracted.get("line_items")
        if isinstance(line_items, list) and line_items:
            first = line_items[0]
            if isinstance(first, dict):
                if description is None:
                    first.pop("description", None)
                else:
                    first["description"] = description

    invoice_number = None
    if "invoice_number" in update_data:
        invoice_number = _normalize_optional_string(update_data.get("invoice_number"))
        _set_or_clear_string_aliases(extracted, invoice_number, ("invoice_number", "invoice_id"))

    due_on = None
    if "due_on" in update_data:
        due_on = _normalize_optional_string(update_data.get("due_on"))
        _set_or_clear_string_aliases(extracted, due_on, ("due_on", "due_date"))

    tax_code = None
    if "tax_code" in update_data:
        tax_code = _normalize_optional_string(update_data.get("tax_code"))
        _set_or_clear_string_aliases(extracted, tax_code, ("tax_code", "tax_type"))

    vat_number = None
    if "vat_number" in update_data:
        vat_number = _normalize_optional_string(update_data.get("vat_number"))
        _set_or_clear_string_aliases(extracted, vat_number, ("vat_number", "vat_no", "tax_number"))

    tax_value = None
    if "tax" in update_data:
        raw_tax = update_data.get("tax")
        if raw_tax is None:
            tax_value = None
        elif isinstance(raw_tax, (int, float)):
            if not math.isfinite(float(raw_tax)):
                raise HTTPException(status_code=422, detail="tax must be a finite number when numeric")
            tax_value = float(raw_tax)
        else:
            normalized_tax = _normalize_optional_string(str(raw_tax))
            if normalized_tax is None:
                tax_value = None
            else:
                try:
                    parsed_tax = float(normalized_tax)
                    if not math.isfinite(parsed_tax):
                        raise ValueError("non-finite tax")
                    tax_value = parsed_tax
                except ValueError:
                    tax_value = normalized_tax
        _set_or_clear_json_aliases(extracted, tax_value, ("tax",))

    _apply_invoice_container_overrides(
        extracted,
        vendor=vendor if "vendor" in update_data else _MISSING,
        category=category if "category" in update_data else _MISSING,
        date=date_value if "date" in update_data else _MISSING,
        description=description if "description" in update_data else _MISSING,
        invoice_number=invoice_number if "invoice_number" in update_data else _MISSING,
        due_on=due_on if "due_on" in update_data else _MISSING,
        tax_value=tax_value if "tax" in update_data else _MISSING,
        tax_code=tax_code if "tax_code" in update_data else _MISSING,
        vat_number=vat_number if "vat_number" in update_data else _MISSING,
    )

    db_task.extracted_data = extracted

    await db.commit()
    await db.refresh(db_task)
    return db_task


@router.patch("/{task_id}", response_model=TaskOut)
async def patch_task(
    task_id: UUID,
    task_update: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """PATCH endpoint for task updates (alias for PUT)"""
    return await update_task(task_id, task_update, db, current_user)


@router.post("/{task_id}/release-lease", response_model=ReleaseLeaseResponse)
async def release_task_lease(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Admin-only: clear an active lease and re-enqueue bookkeeping."""
    result = await db.execute(select(Task).where(Task.id == task_id))
    task = result.scalars().first()
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    # Check permissions (Owner, Accountant of the business)
    if task.business_profile_id:
        role = await rbac.get_user_role_in_profile(task.business_profile_id, current_user, db)
        if not role or role not in ["owner", "accountant"]:
            raise HTTPException(status_code=403, detail="Only owners and accountants can release leases")

    if task.task_type != TaskType.BOOKKEEPING.value:
        raise HTTPException(status_code=400, detail="Only bookkeeping tasks can be released")

    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    bookkeeping_mode = str(extracted.get("bookkeeping_mode") or "").strip().lower()
    seq_key = "accounting_publish_enqueue_seq" if bookkeeping_mode == "api_publish" else "bookkeeping_enqueue_seq"
    raw_seq = extracted.get(seq_key)
    seq = 0
    if isinstance(raw_seq, int):
        seq = raw_seq
    elif isinstance(raw_seq, str) and raw_seq.isdigit():
        seq = int(raw_seq)
    seq += 1
    extracted[seq_key] = seq
    if seq_key != "bookkeeping_enqueue_seq":
        # Keep legacy sequence present for UI/debug continuity.
        extracted["bookkeeping_enqueue_seq"] = seq
    extracted["bookkeeper_manual_release_at"] = datetime.utcnow().isoformat()

    # Clear lease + reset to runnable bookkeeping.
    task.status = TaskStatus.BOOKKEEPING.value
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None
    task.extracted_data = extracted
    await db.commit()

    from app.services.bookkeeper_worker import emit_bookkeeping_event

    await emit_bookkeeping_event(
        task_id=str(task.id),
        business_profile_id=str(task.business_profile_id) if task.business_profile_id else None,
        enqueue_seq=seq,
        db=db,
    )

    return ReleaseLeaseResponse(
        success=True,
        task_id=str(task.id),
        new_status=task.status,
        enqueue_seq=seq,
        message="Lease cleared and bookkeeping re-enqueued",
    )


@router.delete("/{task_id}", status_code=200)
async def delete_task(
    task_id: UUID,
    hard_delete: bool = False,
    cascade: bool = True,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Delete a task. By default, performs soft delete (sets deleted_at).
    Use hard_delete=true to permanently remove the task.
    With cascade=true (default), deleting a reconciliation also deletes its source
    bank_transaction, and deleting a bank_transaction also deletes its child reconciliation.
    """
    result = await db.execute(select(Task).where(Task.id == task_id))
    db_task = result.scalars().first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    # Store profile_id before potential deletion
    str(db_task.business_profile_id) if db_task.business_profile_id else None

    # Check permissions (Owner, Accountant of the business)
    if db_task.business_profile_id:
        role = await rbac.get_user_role_in_profile(db_task.business_profile_id, current_user, db)
        if not role or role not in ["owner", "accountant"]:
            raise HTTPException(status_code=403, detail="Only owners and accountants can delete tasks")

    # Collect all tasks to delete (for cascade)
    tasks_to_delete = [db_task]
    cascade_deleted = []

    if cascade:
        # If this is a reconciliation task, also delete source bank_transaction
        if db_task.task_type == TaskType.RECONCILIATION.value and db_task.source_task_id:
            source_result = await db.execute(
                select(Task).where(Task.id == db_task.source_task_id)
            )
            source_task = source_result.scalar_one_or_none()
            if source_task:
                tasks_to_delete.append(source_task)
                cascade_deleted.append(str(source_task.id))

        # If this is a bank_transaction, also delete child reconciliation tasks
        if db_task.task_type == TaskType.BANK_TRANSACTION.value:
            children_result = await db.execute(
                select(Task).where(Task.source_task_id == task_id)
            )
            children = children_result.scalars().all()
            for child in children:
                tasks_to_delete.append(child)
                cascade_deleted.append(str(child.id))

    task_ids_to_delete = {task.id for task in tasks_to_delete}

    # Clean up session recordings from Supabase for all tasks
    recordings_deleted = 0
    tool_artifacts_deleted = 0
    for task in tasks_to_delete:
        if task.session_recording_url:
            try:
                from app.services.supabase_storage import supabase_storage_service
                deleted = await supabase_storage_service.delete_recording(str(task.id))
                if deleted:
                    recordings_deleted += 1
                    import logging
                    logging.getLogger(__name__).info(f"Deleted recording for task {task.id}")
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Failed to delete recording for task {task.id}: {e}")

        try:
            from app.services.supabase_storage import RECORDINGS_BUCKET, supabase_storage_service
            tool_artifacts_deleted += await supabase_storage_service.delete_prefix(
                bucket=RECORDINGS_BUCKET,
                prefix=f"tool-artifacts/{task.id}/",
            )
        except Exception as e:
            logger.warning("Failed to delete tool-artifacts prefix for task %s: %s", task.id, e)

    # Clean up finance document blobs + metadata where safe.
    # Guardrail: keep docs referenced by other active tasks.
    from app.models.finance_documents import FinanceDocument
    from app.services.supabase_storage import supabase_storage_service

    docs_deleted = 0
    docs_unlinked = 0
    orphan_docs_deleted = 0
    doc_ids_from_tasks: set[UUID] = set()
    for task in tasks_to_delete:
        for raw_doc_id in _collect_evidence_document_ids(task.extracted_data):
            parsed = _parse_uuid_safe(raw_doc_id)
            if parsed is not None:
                doc_ids_from_tasks.add(parsed)

    linked_docs_res = await db.execute(
        select(FinanceDocument).where(FinanceDocument.task_id.in_(task_ids_to_delete))
    )
    linked_docs = linked_docs_res.scalars().all()
    for doc in linked_docs:
        doc_ids_from_tasks.add(doc.id)

    docs_to_consider: list[FinanceDocument] = list(linked_docs)
    linked_doc_ids = {doc.id for doc in linked_docs}
    remaining_doc_ids = [doc_id for doc_id in doc_ids_from_tasks if doc_id not in linked_doc_ids]
    if remaining_doc_ids:
        docs_res = await db.execute(
            select(FinanceDocument).where(FinanceDocument.id.in_(remaining_doc_ids))
        )
        docs_to_consider.extend(docs_res.scalars().all())

    for doc in docs_to_consider:
        doc_id_text = str(doc.id)

        # If this document still appears in any other active task payload, keep it.
        other_ref_res = await db.execute(
            select(Task.id)
            .where(
                Task.id.notin_(task_ids_to_delete),
                Task.deleted_at.is_(None),
                cast(Task.extracted_data, String).contains(doc_id_text),
            )
            .limit(1)
        )
        referenced_elsewhere = other_ref_res.scalar_one_or_none() is not None
        if referenced_elsewhere:
            # Ensure hard-delete won't violate FK.
            if doc.task_id in task_ids_to_delete:
                doc.task_id = None
                docs_unlinked += 1
            continue

        deleted = await supabase_storage_service.delete_object(bucket=doc.bucket, key=doc.storage_key)
        if deleted:
            await db.delete(doc)
            docs_deleted += 1
        else:
            logger.warning(
                "Failed to delete finance document object for task delete: doc_id=%s bucket=%s key=%s",
                doc_id_text,
                doc.bucket,
                doc.storage_key,
            )
            if doc.task_id in task_ids_to_delete:
                doc.task_id = None
                docs_unlinked += 1

    # Sweep historical orphan finance docs for this business profile
    # (task_id is null and no active task references the doc id).
    if db_task.business_profile_id:
        orphan_docs_res = await db.execute(
            select(FinanceDocument).where(
                FinanceDocument.business_profile_id == db_task.business_profile_id,
                FinanceDocument.task_id.is_(None),
            )
        )
        orphan_docs = orphan_docs_res.scalars().all()
        for doc in orphan_docs:
            doc_id_text = str(doc.id)
            active_ref_res = await db.execute(
                select(Task.id)
                .where(
                    Task.deleted_at.is_(None),
                    cast(Task.extracted_data, String).contains(doc_id_text),
                )
                .limit(1)
            )
            if active_ref_res.scalar_one_or_none() is not None:
                continue

            deleted = await supabase_storage_service.delete_object(bucket=doc.bucket, key=doc.storage_key)
            if deleted:
                await db.delete(doc)
                orphan_docs_deleted += 1
            else:
                logger.warning(
                    "Failed to delete orphan finance document object: doc_id=%s bucket=%s key=%s",
                    doc_id_text,
                    doc.bucket,
                    doc.storage_key,
                )

    if hard_delete:
        # Permanently delete all tasks
        for task in tasks_to_delete:
            await db.delete(task)
        await db.commit()

        cascade_msg = f" (+ {len(cascade_deleted)} related)" if cascade_deleted else ""
        return {
            "message": f"Task permanently deleted{cascade_msg}",
            "task_id": str(task_id),
            "recording_deleted": recordings_deleted > 0,
            "tool_artifacts_deleted": tool_artifacts_deleted,
            "documents_deleted": docs_deleted,
            "documents_unlinked": docs_unlinked,
            "orphan_documents_deleted": orphan_docs_deleted,
            "cascade_deleted": cascade_deleted,
            "total_deleted": len(tasks_to_delete)
        }
    else:
        # Soft delete - set deleted_at timestamp for all tasks
        now = datetime.utcnow()
        for task in tasks_to_delete:
            task.deleted_at = now
            # Clear recording URL on soft delete since we deleted the file
            if task.session_recording_url and recordings_deleted > 0:
                task.session_recording_url = None
                task.session_recording_duration = None
        await db.commit()

        cascade_msg = f" (+ {len(cascade_deleted)} related)" if cascade_deleted else ""
        return {
            "message": f"Task deleted{cascade_msg}",
            "task_id": str(task_id),
            "deleted_at": db_task.deleted_at.isoformat(),
            "recording_deleted": recordings_deleted > 0,
            "tool_artifacts_deleted": tool_artifacts_deleted,
            "documents_deleted": docs_deleted,
            "documents_unlinked": docs_unlinked,
            "orphan_documents_deleted": orphan_docs_deleted,
            "cascade_deleted": cascade_deleted,
            "total_deleted": len(tasks_to_delete)
        }
