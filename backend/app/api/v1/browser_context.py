"""
API endpoints for browser context requests.

These endpoints are used by:
- Backend worker: Creates context requests when executing browser-mode tasks
- Extension: Polls for pending requests and provides context

This is different from /context endpoints which are for manual context provision.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_
from app.core.database import get_db
from app.api import deps, rbac
from app.models.browser_context import BrowserContextRequest, BrowserContextRequestStatus, BrowserContextAuditLog
from fastapi import Request
from app.models.task import Task, BusinessProfile
from app.services.crypto import ContextCrypto
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
from uuid import UUID
import uuid
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

# Configuration
CONTEXT_REQUEST_TTL_SECONDS = 300  # 5 minutes


class CreateBrowserContextRequest(BaseModel):
    """Request to create a new browser context request (called by backend worker)."""
    task_id: UUID
    business_profile_id: UUID
    domains: List[str]  # e.g., [".google.com", ".slack.com"]
    storage_types: List[str] = ["cookies", "localStorage"]


class CreateBrowserContextResponse(BaseModel):
    """Response from creating a browser context request."""
    id: UUID
    task_id: UUID
    domains: List[str]
    storage_types: List[str]
    public_key: str  # For extension to encrypt context
    expires_at: datetime


class PendingContextRequest(BaseModel):
    """A pending context request for the extension to fulfill."""
    id: UUID
    task_id: UUID
    business_profile_id: UUID
    domains: List[str]
    storage_types: List[str]
    status: str
    public_key: str
    expires_at: datetime
    needs_reauth: bool = False
    reauth_message: Optional[str] = None


class ProvideContextRequest(BaseModel):
    """Request from extension to provide context."""
    encrypted_context: dict  # Encrypted cookies, localStorage
    context_metadata: dict = {}  # tabs, history (not sensitive)


class DeclineContextRequest(BaseModel):
    """Request from extension to decline providing context."""
    reason: str  # permissions_denied, user_declined, etc.


class PendingContextRequestsResponse(BaseModel):
    """Response wrapper for pending context requests."""
    requests: List[PendingContextRequest]


class BrowserContextAuditCreate(BaseModel):
    """Request from extension to log a context provision audit entry."""
    request_id: UUID
    task_id: UUID
    action: str  # context_provided, context_declined
    domains: List[str] = []
    cookie_count: int = 0
    local_storage_count: int = 0
    history_count: int = 0
    tab_count: int = 0
    decline_reason: Optional[str] = None


@router.post("/", response_model=CreateBrowserContextResponse)
async def create_browser_context_request(
    request_data: CreateBrowserContextRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Create a new browser context request.

    Called by the backend worker when executing a browser-mode task.
    Generates an RSA key pair for context encryption.
    """
    # Verify task exists and belongs to business profile
    result = await db.execute(
        select(Task).where(
            and_(
                Task.id == request_data.task_id,
                Task.business_profile_id == request_data.business_profile_id
            )
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Verify user has access to business profile
    role = await rbac.get_user_role_in_profile(request_data.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Generate RSA key pair for encryption
    crypto = ContextCrypto()
    logger.info(f"Generated RSA keypair for context request (task {request_data.task_id})")

    now = datetime.utcnow()
    expires_at = now + timedelta(seconds=CONTEXT_REQUEST_TTL_SECONDS)

    # Create the request with encrypted private key for storage
    context_request = BrowserContextRequest(
        task_id=request_data.task_id,
        business_profile_id=request_data.business_profile_id,
        domains=request_data.domains,
        storage_types=request_data.storage_types,
        public_key=crypto.public_key,
        private_key_encrypted=crypto.encrypted_private_key,
        status=BrowserContextRequestStatus.PENDING.value,
        expires_at=expires_at,
    )
    db.add(context_request)
    await db.commit()
    await db.refresh(context_request)

    return CreateBrowserContextResponse(
        id=context_request.id,
        task_id=context_request.task_id,
        domains=context_request.domains,
        storage_types=context_request.storage_types,
        public_key=crypto.public_key,
        expires_at=expires_at,
    )


@router.get("/pending", response_model=PendingContextRequestsResponse)
async def get_pending_context_requests(
    business_profile_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get all pending browser context requests for a business profile.

    Called by the extension to find requests that need context.
    """
    # Verify user has access to business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    now = datetime.utcnow()

    # First, expire any old requests
    await db.execute(
        BrowserContextRequest.__table__.update()
        .where(
            and_(
                BrowserContextRequest.status == BrowserContextRequestStatus.PENDING.value,
                BrowserContextRequest.expires_at < now
            )
        )
        .values(status=BrowserContextRequestStatus.EXPIRED.value)
    )
    await db.commit()

    # Get pending requests
    result = await db.execute(
        select(BrowserContextRequest)
        .where(
            and_(
                BrowserContextRequest.business_profile_id == business_profile_id,
                BrowserContextRequest.status.in_([
                    BrowserContextRequestStatus.PENDING.value,
                    BrowserContextRequestStatus.NEEDS_REAUTH.value
                ]),
                BrowserContextRequest.expires_at > now
            )
        )
        .order_by(BrowserContextRequest.created_at.asc())
    )
    requests = result.scalars().all()

    return PendingContextRequestsResponse(
        requests=[
            PendingContextRequest(
                id=req.id,
                task_id=req.task_id,
                business_profile_id=req.business_profile_id,
                domains=req.domains,
                storage_types=req.storage_types,
                status=req.status,
                public_key=req.public_key,
                expires_at=req.expires_at,
                needs_reauth=req.status == BrowserContextRequestStatus.NEEDS_REAUTH.value,
                reauth_message=req.decline_reason if req.status == BrowserContextRequestStatus.NEEDS_REAUTH.value else None,
            )
            for req in requests
        ]
    )


@router.post("/{request_id}/provide")
async def provide_context(
    request_id: UUID,
    context_data: ProvideContextRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Provide encrypted context for a request.

    Called by the extension after extracting cookies/localStorage.
    """
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()

    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    # Verify user has access
    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Check if request is still pending
    if context_request.status not in [
        BrowserContextRequestStatus.PENDING.value,
        BrowserContextRequestStatus.NEEDS_REAUTH.value
    ]:
        raise HTTPException(status_code=400, detail=f"Request is not pending, status: {context_request.status}")

    # Check if expired
    if context_request.expires_at and context_request.expires_at < datetime.utcnow():
        context_request.status = BrowserContextRequestStatus.EXPIRED.value
        await db.commit()
        raise HTTPException(status_code=400, detail="Context request has expired")

    # Store the encrypted context
    context_request.encrypted_context = context_data.encrypted_context
    context_request.context_metadata = context_data.context_metadata
    context_request.status = BrowserContextRequestStatus.PROVIDED.value
    context_request.provided_at = datetime.utcnow()

    await db.commit()

    return {"status": "provided", "request_id": str(request_id)}


@router.post("/{request_id}/decline")
async def decline_context_request(
    request_id: UUID,
    decline_data: DeclineContextRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Decline to provide context for a request.

    Called by the extension if user denies permission or declines consent.
    """
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()

    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    # Verify user has access
    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Update status
    context_request.status = BrowserContextRequestStatus.DECLINED.value
    context_request.decline_reason = decline_data.reason

    await db.commit()

    return {"status": "declined", "request_id": str(request_id)}


@router.get("/{request_id}")
async def get_context_request(
    request_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get a specific context request.

    Called by backend worker to check if context has been provided.
    """
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()

    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    # Verify user has access
    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    return {
        "id": str(context_request.id),
        "task_id": str(context_request.task_id),
        "status": context_request.status,
        "domains": context_request.domains,
        "storage_types": context_request.storage_types,
        "encrypted_context": context_request.encrypted_context if context_request.status == BrowserContextRequestStatus.PROVIDED.value else None,
        "context_metadata": context_request.context_metadata,
        "created_at": context_request.created_at.isoformat(),
        "expires_at": context_request.expires_at.isoformat() if context_request.expires_at else None,
        "provided_at": context_request.provided_at.isoformat() if context_request.provided_at else None,
        "decline_reason": context_request.decline_reason,
    }


@router.post("/{request_id}/mark-needs-reauth")
async def mark_needs_reauth(
    request_id: UUID,
    message: str = "Session may have expired, please re-authenticate",
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Mark a context request as needing re-authentication.

    Called by backend worker when browser-use detects auth failure.
    """
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()

    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    # Verify user has access
    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Extend expiry and mark as needs_reauth
    context_request.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
    context_request.decline_reason = message
    context_request.expires_at = datetime.utcnow() + timedelta(seconds=CONTEXT_REQUEST_TTL_SECONDS)
    context_request.encrypted_context = None  # Clear old context

    await db.commit()

    return {"status": "needs_reauth", "request_id": str(request_id)}


@router.post("/audit")
async def log_browser_context_audit(
    audit_data: BrowserContextAuditCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Log a browser context audit entry.

    Called by the extension after providing or declining context.
    Stores audit trail for security and compliance.
    """
    # Get the context request to verify it exists and get business_profile_id
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == audit_data.request_id)
    )
    context_request = result.scalar_one_or_none()

    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    # Verify user has access to the business profile
    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    # Create audit log entry
    audit_log = BrowserContextAuditLog(
        business_profile_id=context_request.business_profile_id,
        request_id=audit_data.request_id,
        task_id=audit_data.task_id,
        action=audit_data.action,
        domains=audit_data.domains,
        cookie_count=audit_data.cookie_count,
        local_storage_count=audit_data.local_storage_count,
        history_count=audit_data.history_count,
        tab_count=audit_data.tab_count,
        decline_reason=audit_data.decline_reason,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.add(audit_log)
    await db.commit()

    logger.info(f"Audit logged: request={audit_data.request_id}, action={audit_data.action}")

    return {"status": "logged", "request_id": str(audit_data.request_id)}
