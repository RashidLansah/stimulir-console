"""
API endpoints for context requests and responses.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import or_
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.core.config import settings
from app.api import deps
from app.models.context import ContextRequest, ContextResponse, ContextRequestStatus, ContextType
from app.models.task import Task, TaskStatus, TaskType
from app.models.user import ProfileMember
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus
from app.services.browser_context_rules import get_required_domains, get_required_storage_types
from app.services.crypto import ContextCrypto
from app.services.graduation import graduate_to_reconciliation
from app.services.sandbox_agent_service import sandbox_agent_service
from app.services.posthog_client import get_posthog_client
from posthog import new_context, identify_context
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
from uuid import UUID
import json

CONTEXT_WAIT_TIMEOUT_SECONDS = 300

router = APIRouter()


# Pydantic models
class ContextRequestCreate(BaseModel):
    task_id: Optional[UUID] = None
    chat_session_id: Optional[str] = None
    workspace_domain: Optional[str] = None
    business_profile_id: Optional[UUID] = None
    sandbox_session_id: Optional[str] = None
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
    task_id: Optional[UUID] = None
    chat_session_id: Optional[str] = None
    workspace_domain: Optional[str] = None
    business_profile_id: Optional[UUID] = None
    sandbox_session_id: Optional[str] = None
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
    input_response: Optional[dict] = None
    input_response_at: Optional[datetime] = None
    browser_context_request_id: Optional[UUID] = None

    class Config:
        from_attributes = True


@router.post("/requests/", response_model=ContextRequestOut)
async def create_context_request(
    request_data: ContextRequestCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Create a new context request for a task or chat session.
    Task-scoped requests update task status to 'needs_context'.
    """
    if not request_data.task_id and not (request_data.chat_session_id and request_data.chat_session_id.strip()):
        raise HTTPException(status_code=400, detail="Either task_id or chat_session_id is required")

    task: Optional[Task] = None
    if request_data.task_id:
        result = await db.execute(select(Task).where(Task.id == request_data.task_id))
        task = result.scalar_one_or_none()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

    # Create context request
    context_request = ContextRequest(
        task_id=request_data.task_id,
        chat_session_id=(request_data.chat_session_id or "").strip() or None,
        workspace_domain=(request_data.workspace_domain or "").strip() or None,
        business_profile_id=request_data.business_profile_id,
        sandbox_session_id=(request_data.sandbox_session_id or "").strip() or None,
        requested_by=UUID(current_user["id"]),
        request_type=request_data.request_type,
        message=request_data.message,
        requested_fields=request_data.requested_fields,
        status=ContextRequestStatus.PENDING.value
    )
    db.add(context_request)

    # Update task status to needs_context for task-scoped requests only
    if task is not None:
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


@router.get("/requests/chat/{chat_session_id}", response_model=List[ContextRequestOut])
async def get_chat_context_requests(
    chat_session_id: str,
    include_resolved: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Get context requests for a chat session."""
    chat_key = str(chat_session_id or "").strip()
    if not chat_key:
        return []
    user_uuid = UUID(current_user["id"])
    member_profiles_subquery = (
        select(ProfileMember.profile_id)
        .where(ProfileMember.user_id == user_uuid)
    )

    stmt = (
        select(ContextRequest)
        .where(
            ContextRequest.chat_session_id == chat_key,
            or_(
                ContextRequest.requested_by == user_uuid,
                ContextRequest.business_profile_id.is_(None),
                ContextRequest.business_profile_id.in_(member_profiles_subquery),
            ),
        )
        .options(selectinload(ContextRequest.responses))
        .order_by(ContextRequest.created_at.desc())
    )
    if not include_resolved:
        stmt = stmt.where(ContextRequest.status == ContextRequestStatus.PENDING.value)

    result = await db.execute(stmt)
    return result.scalars().all()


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

    # Agent input handling: store response + trigger resume or context fetch
    resume_task_id: Optional[str] = None
    resume_business_profile_id: Optional[str] = None
    if context_request.request_type == ContextType.AGENT_INPUT.value:
        input_response = _parse_agent_input_response(response_data)
        if input_response is not None:
            context_request.input_response = input_response
            context_request.input_response_at = datetime.utcnow()

        task = await db.get(Task, context_request.task_id) if context_request.task_id else None
        if task:
            action = input_response.get("action") if isinstance(input_response, dict) else None
            _record_agent_input_on_task(task, input_response, action)

            if action in {"skip_research", "skip"}:
                await db.flush()
                await _skip_research_and_graduate(db, task, input_response)
                await db.refresh(context_response)
                return context_response

            if action == "provide_context":
                context_request.browser_context_request_id = await _create_browser_context_request(db, task)
                _reset_task_pause(task)
            else:
                _reset_task_resume(task)
                # After commit, requeue the agent pipeline (Choreo) if enabled.
                resume_task_id = str(task.id)
                resume_business_profile_id = str(task.business_profile_id) if task.business_profile_id else None

    await db.commit()
    await db.refresh(context_response)

    try:
        posthog = get_posthog_client()
        actor_id = str(current_user.get("id") or "")
        with new_context():
            identify_context(actor_id)
            posthog.capture(
                "context_response_submitted",
                properties={
                    "request_type": context_request.request_type,
                    "action": response_data.action if hasattr(response_data, "action") else None,
                },
            )
    except Exception:
        pass

    # Developer Worker HITL: if this ContextRequest was created from sandbox-agent
    # /opencode question/permission, relay the response upstream (best-effort).
    try:
        if context_request.request_type == ContextType.AGENT_INPUT.value and context_request.requested_by_agent:
            ctx = context_request.agent_context if isinstance(context_request.agent_context, dict) else {}
            if ctx.get("source") == "developer_worker":
                kind = str(ctx.get("kind") or "").strip()
                upstream_id = str(ctx.get("upstream_request_id") or "").strip()
                acp_server_id = str(ctx.get("acp_server_id") or "").strip()
                if kind == "question" and upstream_id:
                    answer = None
                    if isinstance(context_request.input_response, dict):
                        answer = context_request.input_response.get("response") or context_request.input_response.get("answer")
                    if isinstance(answer, str) and answer.strip():
                        if acp_server_id:
                            await sandbox_agent_service.reply_acp_question(
                                server_id=acp_server_id,
                                question_id=upstream_id,
                                response=answer,
                            )
                        else:
                            await sandbox_agent_service.reply_opencode_question(question_id=upstream_id, response=answer)
                elif kind == "permission" and upstream_id:
                    decision = None
                    if isinstance(context_request.input_response, dict):
                        decision = context_request.input_response.get("decision") or context_request.input_response.get("status")
                    if isinstance(decision, str) and decision.strip():
                        if acp_server_id:
                            await sandbox_agent_service.reply_acp_permission(
                                server_id=acp_server_id,
                                permission_id=upstream_id,
                                decision=decision,
                            )
                        else:
                            await sandbox_agent_service.reply_opencode_permission(permission_id=upstream_id, decision=decision)
    except Exception:
        pass

    if settings.CHOREO_ENABLED and resume_task_id and resume_business_profile_id:
        try:
            from app.services.choreo_worker import emit_research_event
            await emit_research_event(resume_task_id, resume_business_profile_id, db=db)
        except Exception as e:
            # Best-effort: task is still queued-for-agent; requeue helps pick it up quickly.
            import logging
            logging.getLogger(__name__).warning(
                f"Failed to requeue Choreo research after agent input for task {resume_task_id}: {e}"
            )

    return context_response


def _parse_agent_input_response(response_data: ContextResponseCreate) -> Optional[dict]:
    if response_data.metadata:
        form_values = response_data.metadata.get("form_values")
        if isinstance(form_values, dict):
            return form_values

    if response_data.content:
        try:
            parsed = json.loads(response_data.content)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return parsed

    return None


def _record_agent_input_on_task(task: Task, input_response: Optional[dict], action: Optional[str]) -> None:
    existing_data = task.extracted_data or {}
    if input_response is not None:
        existing_data["last_agent_input"] = input_response
    if action:
        existing_data["last_agent_input_action"] = action
    existing_data["last_agent_input_at"] = datetime.utcnow().isoformat()
    task.extracted_data = existing_data


def _reset_task_pause(task: Task) -> None:
    task.status = TaskStatus.NEEDS_CONTEXT.value
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None


def _reset_task_resume(task: Task) -> None:
    # Resume the agent pipeline. In Choreo mode, queued-for-agent tasks are:
    #   status='leased' AND lease_id IS NULL
    # In legacy mode, 'pending' is the worker queue.
    task.status = TaskStatus.LEASED.value if settings.CHOREO_ENABLED else TaskStatus.PENDING.value
    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None


async def _create_browser_context_request(db: AsyncSession, task: Task) -> UUID:
    domains = get_required_domains(task)
    storage_types = get_required_storage_types(task)

    crypto = ContextCrypto()
    now = datetime.utcnow()

    context_request = BrowserContextRequest(
        task_id=task.id,
        business_profile_id=task.business_profile_id,
        domains=domains,
        storage_types=storage_types,
        public_key=crypto.public_key,
        private_key_encrypted=crypto.encrypted_private_key,
        status=BrowserContextRequestStatus.PENDING.value,
        expires_at=now + timedelta(seconds=CONTEXT_WAIT_TIMEOUT_SECONDS),
    )
    db.add(context_request)
    await db.flush()

    return context_request.id


async def _skip_research_and_graduate(db: AsyncSession, task: Task, input_response: Optional[dict]) -> None:
    if task.task_type == TaskType.BANK_TRANSACTION.value:
        research_results = {
            "overall_confidence": 0.2,
            "invoice_found": False,
            "context_found": False,
            "calendar_event_found": False,
            "suggested_tags": ["needs_context"],
            "skipped_by_user": True,
            "skip_reason": "user_requested",
            "agent_input": input_response or {},
        }
        await graduate_to_reconciliation(db, task, research_results)
        return

    existing_data = task.extracted_data or {}
    existing_data["research_skipped"] = True
    existing_data["agent_input"] = input_response or {}
    task.extracted_data = existing_data
    task.status = TaskStatus.NEEDS_CONTEXT.value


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
