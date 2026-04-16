"""
API endpoints for browser context requests.

These endpoints are used by:
- Backend worker: Creates context requests when executing browser-mode tasks
- Extension: Polls for pending requests and provides context

This is different from /context endpoints which are for manual context provision.
"""
import hashlib
import time
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_
from app.core.database import get_db
from app.core.config import settings
from app.api import deps, rbac
from app.api.business_scope import resolve_authorized_business_scope
from app.models.browser_context import (
    BrowserContextRequest,
    BrowserContextRequestStatus,
    BrowserContextAuditLog,
    PreAuthorizedDomain,
    StoredBrowserContext,
)
from app.models.task import Task, TaskStatus, TaskType
from app.models.context import ContextRequest, ContextType
from app.services.crypto import ContextCrypto
from app.services.storage_state import normalize_cookies_for_playwright
from pydantic import BaseModel, Field
from typing import List, Optional, Iterable
from datetime import datetime, timedelta
from uuid import UUID
from urllib.parse import urlencode, urlparse, urlunparse
import uuid
import logging
import httpx

logger = logging.getLogger(__name__)

router = APIRouter()

# Configuration
CONTEXT_REQUEST_TTL_SECONDS = 300  # 5 minutes


# --- /push dedupe cache -------------------------------------------------
# The Stimulir Browser extension fires `browser-context/push` on every
# cookie-change event in the user's browser. Under normal browsing that's
# sub-second bursts of 10+ identical payloads (same 371 cookies each) in a
# few seconds, each one doing a SELECT + JSONB UPDATE + COMMIT against
# stored_browser_contexts. This saturates the DB pool and blocks unrelated
# requests (e.g. a chat stream POST queuing 6-8s behind the spam).
#
# Fix: hash the incoming payload; if it matches the last hash we wrote for
# this (profile, provider) pair in the last 60s, return 200 immediately
# without hitting the DB. Managed-auth pushes carry different cookie sets
# per run so their hash will never collide with the extension's broad
# jar — they bypass the cache naturally.
#
# The cache is process-local. In a multi-replica deployment each replica
# will independently dedupe its own share of extension pings, which is
# still a ~Nx reduction in DB writes where N = replica count.
# ------------------------------------------------------------------------
_PUSH_DEDUPE_TTL_SECONDS = 60.0
_PUSH_DEDUPE_MAX_ENTRIES = 1024

# key = (business_profile_id, provider_or_none) -> (hash, monotonic_ts)
_push_dedupe_cache: "dict[tuple[uuid.UUID, str | None], tuple[str, float]]" = {}


def _compute_push_hash(
    cookies: List[dict],
    user_agent: Optional[str],
    merged_domains: List[str],
) -> str:
    """Stable SHA-256 of the semantically-meaningful parts of a push.

    Fields that matter for the stored row: sorted cookie tuples (domain,
    path, name, value), user_agent, and the sorted domain allowlist. We
    intentionally ignore transient fields (expires, sameSite) that flap
    without changing what the agent needs to replay.
    """
    hasher = hashlib.sha256()
    sorted_cookies = sorted(
        (c for c in cookies if isinstance(c, dict)),
        key=lambda c: (
            str(c.get("domain", "")),
            str(c.get("path", "/")),
            str(c.get("name", "")),
        ),
    )
    for c in sorted_cookies:
        hasher.update(str(c.get("domain", "")).encode("utf-8", "replace"))
        hasher.update(b"\x1e")  # record separator
        hasher.update(str(c.get("path", "/")).encode("utf-8", "replace"))
        hasher.update(b"\x1e")
        hasher.update(str(c.get("name", "")).encode("utf-8", "replace"))
        hasher.update(b"\x1e")
        hasher.update(str(c.get("value", "")).encode("utf-8", "replace"))
        hasher.update(b"\x1f")  # unit separator
    hasher.update(b"\x1d")  # group separator
    hasher.update(str(user_agent or "").encode("utf-8", "replace"))
    hasher.update(b"\x1d")
    for d in sorted(merged_domains):
        hasher.update(str(d).encode("utf-8", "replace"))
        hasher.update(b"\x1e")
    return hasher.hexdigest()


def _push_dedupe_evict_stale(now_ts: float) -> None:
    """Opportunistic eviction — called only when the cache grows past cap."""
    cutoff = now_ts - _PUSH_DEDUPE_TTL_SECONDS
    stale_keys = [k for k, (_h, ts) in _push_dedupe_cache.items() if ts < cutoff]
    for k in stale_keys:
        _push_dedupe_cache.pop(k, None)


class CreateBrowserContextRequest(BaseModel):
    """Request to create a new browser context request (called by backend worker)."""
    task_id: UUID
    business_profile_id: UUID
    domains: List[str]  # e.g., [".google.com", ".slack.com"]
    storage_types: List[str] = Field(default_factory=lambda: ["cookies", "localStorage"])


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
    context_metadata: dict = Field(default_factory=dict)  # tabs, history (not sensitive)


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
    domains: List[str] = Field(default_factory=list)
    cookie_count: int = 0
    local_storage_count: int = 0
    history_count: int = 0
    tab_count: int = 0
    decline_reason: Optional[str] = None


class TakeoverStartResponse(BaseModel):
    request_id: UUID
    takeover_session_id: str
    status: str
    expires_at: datetime
    viewer_url: Optional[str] = None
    viewer_url_desktop: Optional[str] = None
    viewer_url_mobile: Optional[str] = None
    agent_auth_session_id: Optional[str] = None


class TakeoverCompleteRequest(BaseModel):
    context_metadata: dict = Field(default_factory=dict)


class TakeoverCompleteResponse(BaseModel):
    request_id: UUID
    status: str
    resumed: bool


async def _emit_task_durable_event(
    *,
    db: AsyncSession,
    task_id: UUID,
    event_type: str,
    payload: Optional[dict] = None,
    key_suffix: Optional[str] = None,
) -> None:
    """Best-effort durable event append for takeover lifecycle observability."""
    try:
        from app.services import durable_sessions as ds

        fork = await ds.get_latest_fork(db, session_id=task_id)
        if not fork:
            fork = await ds.create_fork(
                db,
                session_id=task_id,
                created_by="browser-context-api",
                reason="takeover_lifecycle",
            )
        await ds.append_event(
            db,
            session_id=task_id,
            fork_id=fork.id,
            event_type=event_type,
            actor_type="system",
            actor_id="browser-context-api",
            idempotency_key=f"takeover:{task_id}:{event_type}:{key_suffix or 'default'}",
            payload=payload or {},
        )
    except Exception as exc:
        logger.warning("Failed to append durable takeover event %s for task %s: %s", event_type, task_id, exc)


async def _has_fresh_stored_context(db: AsyncSession, business_profile_id: UUID) -> bool:
    result = await db.execute(
        select(StoredBrowserContext).where(
            StoredBrowserContext.business_profile_id == business_profile_id
        )
    )
    stored = result.scalar_one_or_none()
    if not stored or not stored.cookies:
        return False

    updated_at = getattr(stored, "updated_at", None)
    if not updated_at:
        return False
    ttl_seconds = int(getattr(settings, "BOOKKEEPER_AUTH_PROBE_TTL_SECONDS", 300))
    return (datetime.utcnow() - updated_at).total_seconds() <= ttl_seconds


_SUPPORTED_MANAGED_AUTH_PROVIDERS = {"xero", "google"}
_PROVIDER_COOKIE_DOMAIN_TOKENS = {
    "xero": ("xero.com",),
    "google": ("google.com", "gmail.com"),
}
_PROVIDER_SEED_DOMAINS = {
    "xero": [".xero.com", "login.xero.com", "go.xero.com"],
    "google": [".google.com", "mail.google.com", "calendar.google.com"],
}
_PROVIDER_DISPLAY_NAMES = {
    "xero": "Xero",
    "google": "Google",
}


def _provider_display_name(provider: str) -> str:
    return _PROVIDER_DISPLAY_NAMES.get(provider, provider.title())


def _provider_cookie_tokens(provider: str) -> tuple[str, ...]:
    return _PROVIDER_COOKIE_DOMAIN_TOKENS.get(provider, tuple())


def _provider_seed_domains(provider: str) -> list[str]:
    return list(_PROVIDER_SEED_DOMAINS.get(provider, []))


def _cookie_host(cookie: dict) -> str:
    domain = str(cookie.get("domain") or "").strip().lower()
    if domain:
        return domain.lstrip(".")
    raw_url = str(cookie.get("url") or "").strip()
    if raw_url:
        try:
            return (urlparse(raw_url).hostname or "").lower()
        except Exception:
            return ""
    return ""

def _extract_agent_auth_session_id(viewer_url: str) -> str:
    raw = str(viewer_url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        parts = [part for part in str(parsed.path or "").split("/") if part]
        if len(parts) >= 2 and parts[0] == "sessions":
            return str(parts[1]).strip()
    except Exception:
        return ""
    return ""


def _build_agent_auth_viewer_url(base_url: str, session_id: str) -> Optional[str]:
    base = str(base_url or "").strip().rstrip("/")
    sid = str(session_id or "").strip()
    if not base or not sid:
        return None
    return f"{base}/sessions/{sid}"


def _build_agent_auth_novnc_url(base_url: str) -> Optional[str]:
    base = str(base_url or "").strip()
    if not base:
        return None
    try:
        parsed = urlparse(base)
        hostname = str(parsed.hostname or "").strip()
        if not hostname:
            return None
        scheme = parsed.scheme or "https"
        novnc_port = int(getattr(settings, "AGENT_AUTH_NOVNC_PUBLIC_PORT", 6083) or 6083)
        default_port = 443 if scheme == "https" else 80
        netloc = hostname if novnc_port == default_port else f"{hostname}:{novnc_port}"
        query = urlencode(
            {
                "autoconnect": "true",
                "reconnect": "true",
                "resize": "remote",
                "path": "websockify",
                "host": hostname,
                "port": str(novnc_port),
            }
        )
        return urlunparse((scheme, netloc, "/vnc.html", "", query, ""))
    except Exception:
        return None


def _normalize_client_platform(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"desktop", "mobile", "web"}:
        return raw
    return "web"


def _select_agent_auth_service_url(client_platform: str) -> str:
    if client_platform == "desktop":
        preferred = str(settings.AGENT_AUTH_SERVICE_URL_DESKTOP or "").strip()
        if preferred:
            return preferred
    if client_platform == "mobile":
        preferred = str(settings.AGENT_AUTH_SERVICE_URL_MOBILE or "").strip()
        if preferred:
            return preferred
    return str(settings.AGENT_AUTH_SERVICE_URL or "").strip()


def _select_agent_auth_public_url(client_platform: str) -> str:
    if client_platform == "desktop":
        preferred = str(settings.AGENT_AUTH_DESKTOP_PUBLIC_URL or "").strip()
        if preferred:
            return preferred
    if client_platform == "mobile":
        preferred = str(settings.AGENT_AUTH_MOBILE_PUBLIC_URL or "").strip()
        if preferred:
            return preferred
    return str(settings.AGENT_AUTH_PUBLIC_URL or "").strip()


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


def _is_provider_cookie(cookie: dict, provider: str) -> bool:
    host = _cookie_host(cookie)
    if not host:
        return False
    tokens = _provider_cookie_tokens(provider)
    return any(token in host for token in tokens)


def _cookie_key(cookie: dict) -> tuple[str, str, str]:
    return (
        str(cookie.get("name") or ""),
        str(cookie.get("domain") or ""),
        str(cookie.get("path") or "/"),
    )


def _merge_provider_cookies(existing_raw: list, refreshed_raw: list, provider: str) -> list:
    """Merge refreshed provider-scoped cookies into a mixed-provider cookie jar."""
    existing = [dict(c) for c in (existing_raw or []) if isinstance(c, dict)]
    refreshed = [dict(c) for c in (refreshed_raw or []) if isinstance(c, dict)]

    kept_non_provider = [c for c in existing if not _is_provider_cookie(c, provider)]
    merged_by_key: dict[tuple[str, str, str], dict] = {}
    for cookie in kept_non_provider:
        merged_by_key[_cookie_key(cookie)] = cookie
    for cookie in refreshed:
        merged_by_key[_cookie_key(cookie)] = cookie
    return list(merged_by_key.values())


def _iter_domains(domains: Optional[Iterable[str]]) -> list[str]:
    return [str(domain).lower().strip() for domain in (domains or []) if str(domain).strip()]


def _infer_managed_auth_provider(
    *,
    task: Optional[Task],
    context_request: BrowserContextRequest,
    metadata: Optional[dict] = None,
) -> str:
    meta = metadata or {}
    task_type = str(getattr(task, "task_type", "") or "").strip().lower()
    explicit = str(meta.get("managed_auth_provider") or "").strip().lower()
    if explicit in _SUPPORTED_MANAGED_AUTH_PROVIDERS:
        # Research worker (bank_transaction) should use Gmail managed-auth flow.
        # Ignore stale persisted "xero" values from older runs.
        if not (task_type == TaskType.BANK_TRANSACTION.value and explicit == "xero"):
            return explicit

    # Research tasks are Gmail-first by design.
    # Do this early to avoid xero/accounting hints hijacking auth provider.
    if task_type == TaskType.BANK_TRANSACTION.value:
        return "google"

    if explicit in _SUPPORTED_MANAGED_AUTH_PROVIDERS:
        return explicit

    if task_type in {TaskType.BOOKKEEPING.value, TaskType.RECONCILIATION.value}:
        return "xero"

    domains = _iter_domains(getattr(context_request, "domains", None))
    if any("google.com" in domain or "gmail.com" in domain for domain in domains):
        return "google"
    if any("xero.com" in domain for domain in domains):
        return "xero"

    if task_type == TaskType.BANK_TRANSACTION.value:
        return "google"

    return "xero"


def _is_definitive_login_wall(provider: str, blocked_reason: Optional[str], final_url: Optional[str]) -> bool:
    reason = str(blocked_reason or "").strip().lower()
    if reason in {"login_wall", "policy_login_blocked", "waf_block", "mfa_required", "invalid_credentials"}:
        return True

    final = str(final_url or "").strip().lower()
    if provider == "xero":
        return "login.xero.com" in final and "/identity/user/login" in final
    if provider == "google":
        return "accounts.google.com" in final or "/signin" in final
    return False


async def _resume_task_from_takeover(task: Task, db: AsyncSession) -> Optional[dict]:
    """Resume a task after manual takeover has completed.

    IMPORTANT: This function must not emit Choreo events directly.
    Takeover completion also refreshes StoredBrowserContext in the same DB transaction.
    If we emit before commit, Choreo can start a run that reads stale context and immediately
    re-enters the auth-wall handoff loop.
    """
    now_iso = datetime.utcnow().isoformat()
    existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
    raw_tags = list(getattr(task, "tags", None) or [])
    filtered_tags = [tag for tag in raw_tags if str(tag).strip().lower() != "needs_reauth"]
    if filtered_tags != raw_tags:
        task.tags = filtered_tags

    # Auth-wall takeover should not consume a bookkeeping attempt. We currently bump attempt_count
    # during leasing inside the bookkeeper worker; when that run terminates into takeover, the
    # task can hit max_attempts and become "not loadable" even after a successful session refresh.
    #
    # We treat takeover completion as providing fresh context and credit back one attempt *only*
    # for tasks that were explicitly waiting on reauth.
    was_reauth_handoff = bool(existing.get("reauth_handoff_required"))
    already_credited = bool(existing.get("bookkeeper_takeover_attempt_credit_applied_at"))
    if task.task_type == TaskType.BOOKKEEPING.value and not already_credited:
        # Primary case: this task was explicitly waiting on reauth.
        should_credit = was_reauth_handoff
        # Recovery case: takeover was completed previously but the task is still stuck at max_attempts.
        # This can happen if older code consumed an attempt on auth-wall and later resume presses
        # didn't requeue (or the worker skipped as "not loadable").
        if not should_credit:
            if (
                isinstance(task.attempt_count, int)
                and isinstance(task.max_attempts, int)
                and task.attempt_count >= task.max_attempts
                and existing.get("takeover_completed_at")
            ):
                should_credit = True

        if should_credit and isinstance(task.attempt_count, int) and task.attempt_count > 0:
            task.attempt_count = max(0, task.attempt_count - 1)
            existing["bookkeeper_takeover_attempt_credit_applied_at"] = now_iso

    existing["reauth_handoff_required"] = False
    existing["auth_state"] = "authenticated"
    existing["takeover_completed_at"] = now_iso
    existing["auth_profile_state"] = "healthy"
    existing["auth_probe_at"] = now_iso
    for stale_key in (
        "blocked_reason",
        "needs_context_reason",
        "auth_blocked",
        "reauth_required",
        "auth_reauth_retry_exhausted",
        "auth_reauth_retry_count",
        "reauth_reason",
        "reauth_detected_at",
        "last_reauth_attempt_count",
    ):
        existing.pop(stale_key, None)
    task.extracted_data = existing

    task.lease_id = None
    task.leased_by = None
    task.leased_at = None
    task.lease_expires_at = None

    event: Optional[dict] = None
    if settings.CHOREO_ENABLED:
        task.status = TaskStatus.LEASED.value
        if task.task_type == TaskType.BOOKKEEPING.value:
            # IMPORTANT: resuming after takeover must create a *new* Choreo run.
            # If we reuse the same enqueue_seq, Choreo dedupes the event and the task
            # will sit forever in the queued leased lane (status='leased' AND lease_id IS NULL).
            raw = existing.get("bookkeeping_enqueue_seq")
            seq = 0
            if isinstance(raw, int):
                seq = raw
            elif isinstance(raw, str) and raw.isdigit():
                seq = int(raw)
            seq += 1
            existing["bookkeeping_enqueue_seq"] = seq
            task.extracted_data = existing

            event = {
                "kind": "bookkeeping",
                "task_id": str(task.id),
                "business_profile_id": str(task.business_profile_id),
                "enqueue_seq": int(seq),
            }
        else:
            # IMPORTANT: same as bookkeeping, research resumes must emit a fresh
            # idempotency key or Choreo will dedupe and leave task queued forever.
            raw = existing.get("research_enqueue_seq")
            seq = 0
            if isinstance(raw, int):
                seq = raw
            elif isinstance(raw, str) and raw.isdigit():
                seq = int(raw)
            seq += 1
            existing["research_enqueue_seq"] = seq
            existing["research_last_enqueued_at"] = now_iso
            task.extracted_data = existing
            event = {
                "kind": "research",
                "task_id": str(task.id),
                "business_profile_id": str(task.business_profile_id),
                "enqueue_seq": int(seq),
            }
    else:
        task.status = TaskStatus.PENDING.value
    return event


@router.post("/", response_model=CreateBrowserContextResponse)
async def create_browser_context_request(
    request_data: CreateBrowserContextRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Create a new browser context request.

    Called by the backend worker when executing a browser-mode task.
    Generates an RSA key pair for context encryption.
    """
    business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=request_data.business_profile_id,
        db=db,
        current_user=current_user,
        context="browser context request creation",
    )

    # Verify task exists and belongs to business profile
    result = await db.execute(
        select(Task).where(
            and_(
                Task.id == request_data.task_id,
                Task.business_profile_id == business_profile_id
            )
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Verify user has access to business profile
    role = await rbac.get_user_role_in_profile(business_profile_id, current_user, db)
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
        business_profile_id=business_profile_id,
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
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get all pending browser context requests for a business profile.

    Called by the extension to find requests that need context.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="browser context pending list",
    )
    # Verify user has access to business profile
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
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
                BrowserContextRequest.business_profile_id == resolved_business_profile_id,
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

    # If this context request was triggered by an agent input flow, resume the task
    agent_request_result = await db.execute(
        select(ContextRequest).where(
            and_(
                ContextRequest.browser_context_request_id == context_request.id,
                ContextRequest.request_type == ContextType.AGENT_INPUT.value
            )
        )
    )
    agent_input_request = agent_request_result.scalar_one_or_none()
    if agent_input_request:
        task = await db.get(Task, context_request.task_id)
        if task:
            existing_data = task.extracted_data or {}
            existing_data["resume_context_request_id"] = str(context_request.id)
            task.extracted_data = existing_data
            # Resume the agent pipeline. In Choreo mode, "leased + no lease_id"
            # represents the queued-for-agent lane; in legacy mode, "pending"
            # represents the worker queue.
            if settings.CHOREO_ENABLED:
                task.status = TaskStatus.LEASED.value
                try:
                    from app.services.choreo_worker import emit_research_event
                    await emit_research_event(str(task.id), str(context_request.business_profile_id), db=db)
                except Exception as e:
                    logger.warning(f"Failed to requeue Choreo research after context provision for task {task.id}: {e}")
            else:
                task.status = TaskStatus.PENDING.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None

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


@router.post("/{request_id}/takeover/start", response_model=TakeoverStartResponse)
async def start_takeover(
    request_id: UUID,
    x_stimulir_client_platform: Optional[str] = Header(default=None, alias="X-Stimulir-Client-Platform"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Start manual takeover for a context request."""
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()
    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    now = datetime.utcnow()
    metadata = dict(context_request.context_metadata or {})
    existing_takeover_session = str(metadata.get("takeover_session_id") or "").strip()
    takeover_completed_at = metadata.get("takeover_completed_at")
    existing_viewer_url = str(metadata.get("agent_auth_viewer_url") or "").strip()
    existing_viewer_url_desktop = str(metadata.get("agent_auth_viewer_url_desktop") or "").strip()
    existing_viewer_url_mobile = str(metadata.get("agent_auth_viewer_url_mobile") or "").strip()
    existing_agent_auth_session_id = str(metadata.get("agent_auth_session_id") or "").strip()
    client_platform = _normalize_client_platform(x_stimulir_client_platform)
    configured_public_url = _select_agent_auth_public_url(client_platform)
    metadata_public_url = str(metadata.get("agent_auth_public_url") or "").strip()
    selected_service_url = str(metadata.get("agent_auth_service_url") or "").strip() or _select_agent_auth_service_url(
        client_platform
    )
    selected_public_url = configured_public_url or metadata_public_url
    if not existing_agent_auth_session_id and existing_viewer_url:
        existing_agent_auth_session_id = _extract_agent_auth_session_id(existing_viewer_url)
    if existing_agent_auth_session_id:
        rebuilt_primary_url = _build_agent_auth_viewer_url(selected_public_url, existing_agent_auth_session_id) or ""
        if rebuilt_primary_url:
            existing_viewer_url = rebuilt_primary_url
        elif not existing_viewer_url:
            existing_viewer_url = ""

        desktop_public_url = _select_agent_auth_public_url("desktop") or selected_public_url
        mobile_public_url = _select_agent_auth_public_url("mobile") or selected_public_url
        existing_viewer_url_desktop = (
            _build_agent_auth_viewer_url(desktop_public_url, existing_agent_auth_session_id)
            or existing_viewer_url_desktop
            or existing_viewer_url
        )
        existing_viewer_url_mobile = (
            _build_agent_auth_novnc_url(mobile_public_url)
            or existing_viewer_url_mobile
            or existing_viewer_url
        )

    task = await db.get(Task, context_request.task_id)
    provider = _infer_managed_auth_provider(
        task=task,
        context_request=context_request,
        metadata=metadata,
    )
    metadata["managed_auth_provider"] = provider

    idempotent_takeover = (
        context_request.status == BrowserContextRequestStatus.NEEDS_REAUTH.value
        and existing_takeover_session
        and not takeover_completed_at
        and context_request.expires_at
        and context_request.expires_at >= now
    )

    # Idempotent start: reuse an in-flight session only if the managed-auth session
    # still exists. This avoids returning stale viewer_url/session IDs after service restarts.
    if idempotent_takeover:
        can_reuse_existing = True
        service_url = selected_service_url
        if service_url:
            if existing_agent_auth_session_id:
                try:
                    async with httpx.AsyncClient(timeout=6.0) as client:
                        probe = await client.get(
                            f"{service_url.rstrip('/')}/sessions/{existing_agent_auth_session_id}/status"
                        )
                        if probe.status_code == 200:
                            try:
                                probe_payload = probe.json()
                            except Exception:
                                probe_payload = {}
                            existing_provider = str((probe_payload or {}).get("provider") or "").strip().lower()
                            can_reuse_existing = existing_provider == provider
                            if not can_reuse_existing:
                                logger.info(
                                    "takeover/start request_id=%s provider mismatch on existing managed-auth session "
                                    "(existing=%s inferred=%s); creating a fresh session",
                                    request_id,
                                    existing_provider or "unknown",
                                    provider,
                                )
                        else:
                            can_reuse_existing = False
                except Exception:
                    can_reuse_existing = False
            else:
                can_reuse_existing = False

        if can_reuse_existing:
            return TakeoverStartResponse(
                request_id=request_id,
                takeover_session_id=existing_takeover_session,
                status=context_request.status,
                expires_at=context_request.expires_at,
                viewer_url=existing_viewer_url or None,
                viewer_url_desktop=existing_viewer_url_desktop or None,
                viewer_url_mobile=existing_viewer_url_mobile or None,
                agent_auth_session_id=existing_agent_auth_session_id or None,
            )

        logger.info(
            "takeover/start request_id=%s stale managed-auth session detected; creating a fresh session",
            request_id,
        )
        metadata.pop("agent_auth_session_id", None)
        metadata.pop("agent_auth_viewer_url", None)
        metadata.pop("agent_auth_viewer_url_desktop", None)
        metadata.pop("agent_auth_viewer_url_mobile", None)
        metadata.pop("agent_auth_service_url", None)
        metadata.pop("agent_auth_public_url", None)

    # If the request expired, re-activate it instead of hard-failing.
    # This keeps the flow robust when the UI user returns after the TTL.
    if context_request.expires_at and context_request.expires_at < now:
        context_request.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
        context_request.expires_at = now + timedelta(seconds=CONTEXT_REQUEST_TTL_SECONDS)

    takeover_session_id = str(uuid.uuid4())
    expires_at = now + timedelta(seconds=CONTEXT_REQUEST_TTL_SECONDS)
    context_request.status = BrowserContextRequestStatus.NEEDS_REAUTH.value
    context_request.expires_at = expires_at
    context_request.decline_reason = "manual_takeover_in_progress"
    metadata["takeover_session_id"] = takeover_session_id
    metadata["takeover_started_at"] = now.isoformat()

    # Start a managed auth session (hosted interactive browser) when configured.
    agent_auth_session_id: Optional[str] = None
    viewer_url: Optional[str] = None
    viewer_url_desktop: Optional[str] = None
    viewer_url_mobile: Optional[str] = None
    try:
        service_url = selected_service_url
        if service_url:
            seed_cookies: list[dict] = []
            stored = None
            try:
                stored_res = await db.execute(
                    select(StoredBrowserContext).where(
                        StoredBrowserContext.business_profile_id == context_request.business_profile_id
                    )
                )
                stored = stored_res.scalar_one_or_none()
                if stored and stored.cookies:
                    seed_cookies = stored.cookies
            except Exception:
                # Best-effort seed only; takeover still works without it.
                seed_cookies = []

            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{service_url.rstrip('/')}/sessions",
                    json={
                        "provider": provider,
                        "business_profile_id": str(context_request.business_profile_id),
                        "cookies": seed_cookies,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
                agent_auth_session_id = str(payload.get("session_id") or "").strip() or None
                payload_viewer_url = str(payload.get("viewer_url") or "").strip() or None
                if agent_auth_session_id:
                    viewer_url = _build_agent_auth_viewer_url(
                        selected_public_url,
                        agent_auth_session_id,
                    ) or payload_viewer_url
                else:
                    viewer_url = payload_viewer_url
                viewer_url_desktop = str(payload.get("viewer_url_desktop") or "").strip() or viewer_url
                viewer_url_mobile = (
                    _build_agent_auth_novnc_url(_select_agent_auth_public_url("mobile") or selected_public_url)
                    or str(payload.get("viewer_url_mobile") or "").strip()
                    or viewer_url
                )
                if agent_auth_session_id:
                    metadata["agent_auth_session_id"] = agent_auth_session_id
                    metadata["agent_auth_service_url"] = service_url
                if selected_public_url:
                    metadata["agent_auth_public_url"] = selected_public_url
                if viewer_url:
                    metadata["agent_auth_viewer_url"] = viewer_url
                if viewer_url_desktop:
                    metadata["agent_auth_viewer_url_desktop"] = viewer_url_desktop
                if viewer_url_mobile:
                    metadata["agent_auth_viewer_url_mobile"] = viewer_url_mobile
    except Exception as exc:
        logger.warning("Managed auth session start failed for request %s: %s", request_id, exc)

    context_request.context_metadata = metadata

    if task:
        existing = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        existing["reauth_handoff_required"] = True
        existing["auth_state"] = "unauthenticated"
        existing["blocked_reason"] = existing.get("blocked_reason") or "login_wall"
        existing["needs_context_reason"] = (
            f"Session refresh required to access {_provider_display_name(provider)}. "
            "Start takeover to refresh your session."
        )
        existing["takeover_session_id"] = takeover_session_id
        existing["reauth_requested_at"] = now.isoformat()
        existing["auth_profile_state"] = "blocked"
        existing["managed_auth_provider"] = provider
        if agent_auth_session_id:
            existing["agent_auth_session_id"] = agent_auth_session_id
        if selected_service_url:
            existing["agent_auth_service_url"] = selected_service_url
        if selected_public_url:
            existing["agent_auth_public_url"] = selected_public_url
        if viewer_url:
            existing["agent_auth_viewer_url"] = viewer_url
        if viewer_url_desktop:
            existing["agent_auth_viewer_url_desktop"] = viewer_url_desktop
        if viewer_url_mobile:
            existing["agent_auth_viewer_url_mobile"] = viewer_url_mobile
        task.extracted_data = existing
        # Unify all human intervention under NEEDS_CONTEXT (auth takeover is a context request).
        task.status = TaskStatus.NEEDS_CONTEXT.value
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        await _emit_task_durable_event(
            db=db,
            task_id=task.id,
            event_type="TAKEOVER_REQUIRED",
            key_suffix=str(request_id),
            payload={
                "task_id": str(task.id),
                "request_id": str(request_id),
                "blocked_reason": existing.get("blocked_reason") or "login_wall",
            },
        )

    await db.commit()

    return TakeoverStartResponse(
        request_id=request_id,
        takeover_session_id=takeover_session_id,
        status=BrowserContextRequestStatus.NEEDS_REAUTH.value,
        expires_at=expires_at,
        viewer_url=viewer_url,
        viewer_url_desktop=viewer_url_desktop,
        viewer_url_mobile=viewer_url_mobile,
        agent_auth_session_id=agent_auth_session_id,
    )


@router.post("/{request_id}/takeover/complete", response_model=TakeoverCompleteResponse)
async def complete_takeover(
    request_id: UUID,
    payload: TakeoverCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """Complete manual takeover and resume automation."""
    result = await db.execute(
        select(BrowserContextRequest).where(BrowserContextRequest.id == request_id)
    )
    context_request = result.scalar_one_or_none()
    if not context_request:
        raise HTTPException(status_code=404, detail="Context request not found")

    role = await rbac.get_user_role_in_profile(context_request.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    now = datetime.utcnow()
    metadata = dict(context_request.context_metadata or {})
    already_completed = bool(
        context_request.status == BrowserContextRequestStatus.PROVIDED.value
        and metadata.get("takeover_completed_at")
    )

    # If a managed auth session exists, pull cookies from it and upsert into StoredBrowserContext.
    # This makes takeover mobile/desktop friendly without relying on the extension.
    metadata = dict(context_request.context_metadata or {})
    payload_context_metadata = dict(payload.context_metadata or {})
    task_for_handoff = await db.get(Task, context_request.task_id)
    provider = _infer_managed_auth_provider(
        task=task_for_handoff,
        context_request=context_request,
        metadata={**metadata, **payload_context_metadata},
    )
    payload_context_metadata["managed_auth_provider"] = provider

    handoff_source = str(payload_context_metadata.get("auth_handoff_source") or "").strip().lower()
    local_snapshot_handoff = bool(payload_context_metadata.get("context_refreshed")) and handoff_source in {
        "desktop_local_session",
        "mobile_native_session",
    }

    agent_auth_session_id = str(
        metadata.get("agent_auth_session_id")
        or payload_context_metadata.get("agent_auth_session_id")
        or ""
    ).strip()
    if not agent_auth_session_id and task_for_handoff and isinstance(task_for_handoff.extracted_data, dict):
        agent_auth_session_id = str(
            task_for_handoff.extracted_data.get("agent_auth_session_id") or ""
        ).strip()

    # If takeover is already marked complete, allow "Resume automation" to be pressed again
    # without re-calling the managed auth service; the goal is to requeue Choreo deterministically.
    fresh_takeover_storage_state: Optional[dict] = None
    if agent_auth_session_id and not already_completed and not local_snapshot_handoff:
        try:
            service_url = str(
                metadata.get("agent_auth_service_url")
                or payload_context_metadata.get("agent_auth_service_url")
                or settings.AGENT_AUTH_SERVICE_URL
                or ""
            ).strip()
            if service_url:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(
                        f"{service_url.rstrip('/')}/sessions/{agent_auth_session_id}/complete"
                    )
                    resp.raise_for_status()
                    auth_payload = resp.json()

                authenticated = bool(auth_payload.get("authenticated"))
                blocked_reason = auth_payload.get("blocked_reason")
                raw_storage_state = auth_payload.get("storage_state")
                storage_state_payload = dict(raw_storage_state) if isinstance(raw_storage_state, dict) else {}
                cookies = storage_state_payload.get("cookies")
                if not isinstance(cookies, list):
                    cookies = auth_payload.get("cookies") or []
                origins = storage_state_payload.get("origins")
                if not isinstance(origins, list):
                    origins = []
                normalized_cookies = normalize_cookies_for_playwright(
                    cookies if isinstance(cookies, list) else []
                )
                storage_state = {"cookies": normalized_cookies, "origins": origins}
                fresh_takeover_storage_state = storage_state
                probe_payload: Optional[dict] = None

                if not authenticated:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"{_provider_display_name(provider)} session is still unauthenticated "
                            f"({blocked_reason or 'unknown'}). Complete login then retry."
                        ),
                    )

                # Hard gate: validate the session with the same deterministic probe the
                # worker uses. This prevents false-positive takeovers that would immediately
                # bounce back to login and loop NEEDS_CONTEXT.
                probe_service_url = ""
                if provider == "xero":
                    probe_service_url = (settings.BOOKKEEPER_BROWSER_SERVICE_URL or "").strip()
                elif provider == "google":
                    probe_service_url = (settings.RESEARCH_BROWSER_SERVICE_URL or "").strip()

                if probe_service_url:
                    probe_timeout_s = float(
                        getattr(settings, "BOOKKEEPER_AUTH_PROBE_TIMEOUT_SECONDS", 20.0) or 20.0
                    )
                    try:
                        async with httpx.AsyncClient(timeout=probe_timeout_s) as client:
                            probe_resp = await client.post(
                                f"{probe_service_url.rstrip('/')}/probe-auth",
                                json={
                                    "provider": provider,
                                    "task_id": str(context_request.task_id),
                                    "storage_state": storage_state,
                                },
                            )
                            probe_resp.raise_for_status()
                            probe_payload = probe_resp.json() if probe_resp.content else {}
                    except HTTPException:
                        raise
                    except Exception as exc:
                        # Google probe support in browser-service is best-effort.
                        # If probe infra is unavailable or returns unsupported-provider,
                        # persist refreshed storage_state and let research worker re-probe.
                        if provider == "google":
                            logger.warning(
                                "complete_takeover google_probe_soft_fail request_id=%s error=%s",
                                request_id,
                                exc,
                            )
                            payload_context_metadata["probe_gate_soft_fail"] = True
                            payload_context_metadata["probe_gate_error"] = str(exc)[:300]
                            probe_payload = {}
                        else:
                            raise HTTPException(
                                status_code=502,
                                detail=(
                                    f"Unable to validate refreshed {_provider_display_name(provider)} "
                                    f"session (probe failed): {exc}"
                                ),
                            )

                    probe_authenticated = bool((probe_payload or {}).get("authenticated"))
                    probe_final_url = (probe_payload or {}).get("final_url")
                    probe_blocked_reason = (probe_payload or {}).get("blocked_reason")
                    if not probe_authenticated:
                        definitive_login_wall = _is_definitive_login_wall(
                            provider,
                            probe_blocked_reason,
                            str(probe_final_url or ""),
                        )
                        if definitive_login_wall:
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    "Refreshed session is still unauthenticated "
                                    f"({probe_blocked_reason or 'login_wall'}). Complete login and retry."
                                ),
                            )
                        # Soft-fail only for non-definitive probe outcomes (infra/timeouts/ambiguous).
                        logger.warning(
                            "complete_takeover probe_gate_soft_fail request_id=%s "
                            "probe_final_url=%s blocked_reason=%s — "
                            "continuing; worker will re-probe with grace period",
                            request_id,
                            probe_final_url,
                            probe_blocked_reason or "unknown",
                        )
                        payload_context_metadata["probe_gate_soft_fail"] = True
                        payload_context_metadata["probe_gate_blocked_reason"] = probe_blocked_reason
                        payload_context_metadata["probe_gate_final_url"] = probe_final_url

                # Upsert stored cookies for this profile.
                now = datetime.utcnow()
                stored_res = await db.execute(
                    select(StoredBrowserContext).where(
                        StoredBrowserContext.business_profile_id == context_request.business_profile_id
                    )
                )
                stored = stored_res.scalar_one_or_none()
                seed_domains = _provider_seed_domains(provider)
                if stored:
                    # Preserve non-provider cookies so one provider's takeover refresh
                    # does not clobber sessions for other providers.
                    merged = _merge_provider_cookies(
                        stored.cookies or [],
                        normalized_cookies,
                        provider,
                    )
                    stored.cookies = normalize_cookies_for_playwright(merged)
                    stored.domains = list({*(stored.domains or []), *seed_domains})
                    stored.updated_at = now
                    stored.refresh_requested = False
                    stored.refresh_requested_at = None
                    stored.refresh_reason = None
                    stored.refresh_domains = []
                else:
                    stored = StoredBrowserContext(
                        business_profile_id=context_request.business_profile_id,
                        cookies=normalized_cookies,
                        domains=seed_domains,
                        created_by=UUID(current_user["id"]) if current_user and current_user.get("id") else None,
                        updated_by=UUID(current_user["id"]) if current_user and current_user.get("id") else None,
                    )
                    db.add(stored)

                # Mark metadata so resume path is allowed even if extension did nothing.
                payload_context_metadata["context_refreshed"] = True
                # Prefer the deterministic bookkeeper probe URL if available.
                payload_context_metadata["auth_probe_final_url"] = (
                    (probe_payload or {}).get("final_url") if probe_payload else auth_payload.get("final_url")
                )
                payload_context_metadata["auth_probe_at"] = now.isoformat()
                payload_context_metadata["auth_handoff_source"] = "storage_state"
                payload_context_metadata["auth_probe_provider"] = provider
                if provider == "xero":
                    payload_context_metadata["bookkeeper_auth_handoff_source"] = "storage_state"
                if provider == "google":
                    payload_context_metadata["research_auth_handoff_source"] = "storage_state"
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Managed auth session complete failed for request %s: %s", request_id, exc)
    elif local_snapshot_handoff:
        logger.info(
            "takeover/complete request_id=%s using local snapshot handoff (%s); skipping managed-auth service complete",
            request_id,
            handoff_source or "unknown",
        )

    has_fresh_context = await _has_fresh_stored_context(db, context_request.business_profile_id)
    provided_context_refreshed = bool(payload_context_metadata.get("context_refreshed"))
    has_request_context = bool(context_request.encrypted_context)
    # Strict freshness gate only on first completion. Subsequent "Resume automation" presses
    # should still requeue Choreo even if the stored cookies are older than the short probe TTL;
    # the bookkeeper worker will probe deterministically and re-request takeover if needed.
    if not already_completed:
        if not (has_fresh_context or provided_context_refreshed or has_request_context):
            logger.warning(
                "takeover_complete_rejected_no_fresh_context request_id=%s agent_auth_session_id=%s "
                "has_fresh_context=%s provided_context_refreshed=%s has_request_context=%s",
                request_id,
                bool(agent_auth_session_id),
                has_fresh_context,
                provided_context_refreshed,
                has_request_context,
            )
            raise HTTPException(
                status_code=400,
                detail="Fresh browser context not detected. Refresh session context before resuming automation.",
            )

    if not already_completed:
        merged_metadata = dict(context_request.context_metadata or {})
        merged_metadata.update(payload_context_metadata)
        if agent_auth_session_id and not merged_metadata.get("agent_auth_session_id"):
            merged_metadata["agent_auth_session_id"] = agent_auth_session_id
        merged_metadata["managed_auth_provider"] = provider
        merged_metadata["takeover_completed_at"] = now.isoformat()
        context_request.context_metadata = merged_metadata
        context_request.status = BrowserContextRequestStatus.PROVIDED.value
        context_request.provided_at = now
        context_request.decline_reason = None

    resumed = False
    pending_choreo_event: Optional[dict] = None
    task = await db.get(Task, context_request.task_id)
    if task:
        if task.task_type == TaskType.BOOKKEEPING.value and isinstance(fresh_takeover_storage_state, dict):
            extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            extracted["bookkeeper_takeover_storage_state"] = fresh_takeover_storage_state
            extracted["bookkeeper_takeover_storage_state_at"] = now.isoformat()
            extracted["bookkeeper_auth_handoff_source"] = "storage_state"
            extracted["managed_auth_provider"] = provider
            task.extracted_data = extracted
        elif task.task_type == TaskType.BANK_TRANSACTION.value and isinstance(fresh_takeover_storage_state, dict):
            extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            extracted["research_takeover_storage_state"] = fresh_takeover_storage_state
            extracted["research_takeover_storage_state_at"] = now.isoformat()
            extracted["research_auth_handoff_source"] = "storage_state"
            extracted["managed_auth_provider"] = provider
            task.extracted_data = extracted

        await _emit_task_durable_event(
            db=db,
            task_id=task.id,
            event_type="TAKEOVER_COMPLETED",
            key_suffix=str(request_id),
            payload={
                "task_id": str(task.id),
                "request_id": str(request_id),
            },
        )
        pending_choreo_event = await _resume_task_from_takeover(task, db)
        await _emit_task_durable_event(
            db=db,
            task_id=task.id,
            event_type="AUTOMATION_RESUMED",
            key_suffix=str(request_id),
            payload={
                "task_id": str(task.id),
                "request_id": str(request_id),
            },
        )
        resumed = True

    await db.commit()

    # Emit Choreo event only after the updated StoredBrowserContext + task extracted_data
    # are committed, so the bookkeeper worker doesn't race and read stale cookies.
    if resumed and settings.CHOREO_ENABLED and pending_choreo_event:
        try:
            if pending_choreo_event.get("kind") == "bookkeeping":
                from app.services.bookkeeper_worker import emit_bookkeeping_event

                await emit_bookkeeping_event(
                    pending_choreo_event["task_id"],
                    pending_choreo_event["business_profile_id"],
                    enqueue_seq=int(pending_choreo_event.get("enqueue_seq") or 0),
                )
            elif pending_choreo_event.get("kind") == "research":
                from app.services.choreo_worker import emit_research_event

                await emit_research_event(
                    pending_choreo_event["task_id"],
                    pending_choreo_event["business_profile_id"],
                    db=db,
                    enqueue_seq=int(pending_choreo_event.get("enqueue_seq") or 0),
                )
        except Exception as exc:
            logger.warning(
                "Failed to emit choreo event after takeover commit for task %s: %s",
                str(context_request.task_id),
                exc,
            )

    return TakeoverCompleteResponse(
        request_id=request_id,
        status=context_request.status,
        resumed=resumed,
    )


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


# =============================================================================
# PRE-AUTHORIZED DOMAINS (Silent Context)
# =============================================================================

class PreAuthorizedDomainOut(BaseModel):
    """Pre-authorized domain output model."""
    id: UUID
    domain_pattern: str
    reason: Optional[str]
    integration_type: Optional[str]
    connection_id: Optional[str]
    is_active: bool
    created_at: datetime


class PreAuthorizedDomainCreate(BaseModel):
    """Request to create a pre-authorized domain."""
    domain_pattern: str  # e.g., ".google.com"
    reason: Optional[str] = None
    integration_type: Optional[str] = None
    connection_id: Optional[str] = None


class SilentContextRequest(BaseModel):
    """A pending context request that can be auto-provided (matches pre-authorized domains)."""
    id: UUID
    task_id: UUID
    business_profile_id: UUID
    domains: List[str]
    storage_types: List[str]
    public_key: str
    expires_at: datetime
    # Which pre-authorized domains this matches
    matched_domains: List[str]


class SilentContextRequestsResponse(BaseModel):
    """Response for silent context requests."""
    requests: List[SilentContextRequest]


@router.get("/pre-authorized", response_model=List[PreAuthorizedDomainOut])
async def list_pre_authorized_domains(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    List all pre-authorized domains for a business profile.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="pre-authorized domain list",
    )
    # Verify user has access
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    result = await db.execute(
        select(PreAuthorizedDomain)
        .where(
            and_(
                PreAuthorizedDomain.business_profile_id == resolved_business_profile_id,
                PreAuthorizedDomain.is_active
            )
        )
        .order_by(PreAuthorizedDomain.created_at.desc())
    )
    domains = result.scalars().all()

    return [
        PreAuthorizedDomainOut(
            id=d.id,
            domain_pattern=d.domain_pattern,
            reason=d.reason,
            integration_type=d.integration_type,
            connection_id=d.connection_id,
            is_active=d.is_active,
            created_at=d.created_at,
        )
        for d in domains
    ]


@router.post("/pre-authorized", response_model=PreAuthorizedDomainOut)
async def create_pre_authorized_domain(
    domain_data: PreAuthorizedDomainCreate,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Create a new pre-authorized domain for silent context provision.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="pre-authorized domain creation",
    )
    # Verify user has access (only owners/accountants can modify)
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role or role not in ["owner", "accountant"]:
        raise HTTPException(status_code=403, detail="Only owners and accountants can manage pre-authorized domains")

    # Check if domain already exists
    result = await db.execute(
        select(PreAuthorizedDomain)
        .where(
            and_(
                PreAuthorizedDomain.business_profile_id == resolved_business_profile_id,
                PreAuthorizedDomain.domain_pattern == domain_data.domain_pattern,
                PreAuthorizedDomain.is_active
            )
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=400, detail="Domain is already pre-authorized")

    # Create new pre-authorized domain
    domain = PreAuthorizedDomain(
        business_profile_id=resolved_business_profile_id,
        domain_pattern=domain_data.domain_pattern,
        reason=domain_data.reason,
        integration_type=domain_data.integration_type,
        connection_id=domain_data.connection_id,
    )
    db.add(domain)
    await db.commit()
    await db.refresh(domain)

    logger.info(f"Pre-authorized domain created: {domain_data.domain_pattern} for profile {resolved_business_profile_id}")

    return PreAuthorizedDomainOut(
        id=domain.id,
        domain_pattern=domain.domain_pattern,
        reason=domain.reason,
        integration_type=domain.integration_type,
        connection_id=domain.connection_id,
        is_active=domain.is_active,
        created_at=domain.created_at,
    )


@router.delete("/pre-authorized/{domain_id}")
async def disable_pre_authorized_domain(
    domain_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Disable a pre-authorized domain.
    """
    result = await db.execute(
        select(PreAuthorizedDomain).where(PreAuthorizedDomain.id == domain_id)
    )
    domain = result.scalar_one_or_none()

    if not domain:
        raise HTTPException(status_code=404, detail="Pre-authorized domain not found")

    # Verify user has access
    role = await rbac.get_user_role_in_profile(domain.business_profile_id, current_user, db)
    if not role or role not in ["owner", "accountant"]:
        raise HTTPException(status_code=403, detail="Only owners and accountants can manage pre-authorized domains")

    domain.is_active = False
    domain.disabled_at = datetime.utcnow()
    await db.commit()

    logger.info(f"Pre-authorized domain disabled: {domain.domain_pattern}")

    return {"status": "disabled", "domain_id": str(domain_id)}


def domain_matches_pattern(domain: str, pattern: str) -> bool:
    """
    Check if a domain matches a pattern.
    Pattern examples:
    - ".google.com" matches "mail.google.com", "calendar.google.com", "google.com"
    - "mail.google.com" matches only "mail.google.com"
    """
    domain = domain.lower().strip()
    pattern = pattern.lower().strip()

    if pattern.startswith("."):
        # Wildcard match - domain must end with pattern or equal pattern without leading dot
        suffix = pattern[1:]  # Remove leading dot
        return domain == suffix or domain.endswith(pattern)
    else:
        # Exact match
        return domain == pattern


@router.get("/pending-silent", response_model=SilentContextRequestsResponse)
async def get_pending_silent_context_requests(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get pending context requests that match pre-authorized domains.

    The extension can auto-provide context for these without user prompt.
    This enables "silent" context provision for trusted domains like Google.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="silent browser context pending list",
    )
    # Verify user has access
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    now = datetime.utcnow()

    # Get pre-authorized domains for this profile
    auth_result = await db.execute(
        select(PreAuthorizedDomain)
        .where(
            and_(
                PreAuthorizedDomain.business_profile_id == resolved_business_profile_id,
                PreAuthorizedDomain.is_active
            )
        )
    )
    pre_authorized = auth_result.scalars().all()

    if not pre_authorized:
        return SilentContextRequestsResponse(requests=[])

    # Get pending context requests
    req_result = await db.execute(
        select(BrowserContextRequest)
        .where(
            and_(
                BrowserContextRequest.business_profile_id == resolved_business_profile_id,
                BrowserContextRequest.status == BrowserContextRequestStatus.PENDING.value,
                BrowserContextRequest.expires_at > now
            )
        )
        .order_by(BrowserContextRequest.created_at.asc())
    )
    pending_requests = req_result.scalars().all()

    # Filter requests where ALL domains match pre-authorized patterns
    silent_requests = []
    for req in pending_requests:
        matched_domains = []
        all_domains_authorized = True

        for req_domain in req.domains:
            domain_authorized = False
            for auth_domain in pre_authorized:
                if domain_matches_pattern(req_domain, auth_domain.domain_pattern):
                    matched_domains.append(req_domain)
                    domain_authorized = True
                    break
            if not domain_authorized:
                all_domains_authorized = False
                break

        if all_domains_authorized and matched_domains:
            silent_requests.append(
                SilentContextRequest(
                    id=req.id,
                    task_id=req.task_id,
                    business_profile_id=req.business_profile_id,
                    domains=req.domains,
                    storage_types=req.storage_types,
                    public_key=req.public_key,
                    expires_at=req.expires_at,
                    matched_domains=matched_domains,
                )
            )

    return SilentContextRequestsResponse(requests=silent_requests)


# =============================================================================
# SIMPLE DIRECT PUSH (Precision-style - no complexity)
# =============================================================================

class DirectPushCookiesRequest(BaseModel):
    """Simple request to push cookies directly - like Precision does."""
    cookies: List[dict]  # Chrome cookie objects
    domains: List[str] = Field(default_factory=list)  # Which domains these cookies are for
    provider: Optional[str] = None
    user_agent: Optional[str] = None


class DirectPushResponse(BaseModel):
    """Response from direct cookie push."""
    success: bool
    cookie_count: int
    domains: List[str]
    message: str


class StoredCookiesResponse(BaseModel):
    """Response with stored cookies for a domain."""
    cookies: List[dict]
    stored_at: Optional[datetime]
    domains: List[str]


class RefreshStatusResponse(BaseModel):
    """Response indicating if cookies need to be refreshed."""
    refresh_requested: bool
    refresh_reason: Optional[str] = None
    refresh_domains: List[str] = []
    refresh_requested_at: Optional[datetime] = None


@router.post("/push", response_model=DirectPushResponse)
async def push_cookies_direct(
    push_data: DirectPushCookiesRequest,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    SIMPLE: Push cookies directly from extension to backend.

    This is the Precision-style approach - no polling, no requests, no RSA.
    Extension just pushes cookies and backend stores them for later use.

    The research worker can then retrieve these stored cookies directly.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="browser context direct push",
    )
    from app.models.browser_context import StoredBrowserContext

    # Verify user has access
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    user_id = UUID(current_user["id"])
    now = datetime.utcnow()
    requested_provider = str(push_data.provider or "").strip().lower()
    provider = requested_provider if requested_provider in _SUPPORTED_MANAGED_AUTH_PROVIDERS else None
    normalized_cookies = normalize_cookies_for_playwright(push_data.cookies)
    seed_domains = _provider_seed_domains(provider) if provider else []
    requested_domains = _iter_domains(push_data.domains)
    merged_domains = list({*requested_domains, *seed_domains})

    # Fast-path dedupe: if the extension just sent us the identical cookie
    # jar for this (profile, provider) pair within the last minute, skip
    # the DB round-trip and return. See module-level comment for rationale.
    payload_hash = _compute_push_hash(normalized_cookies, push_data.user_agent, merged_domains)
    dedupe_key = (resolved_business_profile_id, provider)
    now_ts = time.monotonic()
    cached = _push_dedupe_cache.get(dedupe_key)
    if cached is not None:
        cached_hash, cached_ts = cached
        if cached_hash == payload_hash and (now_ts - cached_ts) < _PUSH_DEDUPE_TTL_SECONDS:
            logger.debug(
                "Direct push deduped (same payload, profile=%s provider=%s)",
                resolved_business_profile_id,
                provider or "none",
            )
            return DirectPushResponse(
                success=True,
                cookie_count=len(push_data.cookies),
                domains=merged_domains,
                message=f"Deduped {len(push_data.cookies)} cookies for {len(merged_domains)} domains",
            )

    # Upsert stored context for this business profile
    result = await db.execute(
        select(StoredBrowserContext).where(
            StoredBrowserContext.business_profile_id == resolved_business_profile_id
        )
    )
    stored_context = result.scalar_one_or_none()

    if stored_context:
        # Update existing.
        # If provider is present, preserve non-provider cookies so one auth refresh
        # doesn't clobber sessions for other providers.
        if provider:
            merged_cookie_jar = _merge_provider_cookies(
                stored_context.cookies or [],
                normalized_cookies,
                provider,
            )
            stored_context.cookies = normalize_cookies_for_playwright(merged_cookie_jar)
            stored_context.domains = list({*(stored_context.domains or []), *merged_domains})
        else:
            stored_context.cookies = normalized_cookies
            stored_context.domains = merged_domains
        stored_context.user_agent = push_data.user_agent
        stored_context.updated_at = now
        stored_context.updated_by = user_id
        # Clear refresh flag - fresh cookies provided
        stored_context.refresh_requested = False
        stored_context.refresh_requested_at = None
        stored_context.refresh_reason = None
        stored_context.refresh_domains = []
    else:
        # Create new
        stored_context = StoredBrowserContext(
            business_profile_id=resolved_business_profile_id,
            cookies=normalized_cookies,
            domains=merged_domains,
            user_agent=push_data.user_agent,
            created_by=user_id,
            updated_by=user_id,
        )
        db.add(stored_context)

    await db.commit()

    # Record what we just persisted so future identical pings can be
    # deduped before they round-trip to the DB.
    _push_dedupe_cache[dedupe_key] = (payload_hash, now_ts)
    if len(_push_dedupe_cache) > _PUSH_DEDUPE_MAX_ENTRIES:
        _push_dedupe_evict_stale(now_ts)

    logger.info(
        "Direct push: %s cookies for %s (provider=%s profile %s)",
        len(push_data.cookies),
        merged_domains,
        provider or "none",
        resolved_business_profile_id,
    )

    return DirectPushResponse(
        success=True,
        cookie_count=len(push_data.cookies),
        domains=merged_domains,
        message=f"Stored {len(push_data.cookies)} cookies for {len(merged_domains)} domains"
    )


@router.get("/stored", response_model=StoredCookiesResponse)
async def get_stored_cookies(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Get stored cookies for a business profile.

    Used by the research worker to get cookies without waiting for extension.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="stored browser context read",
    )
    from app.models.browser_context import StoredBrowserContext

    # Verify user has access
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    result = await db.execute(
        select(StoredBrowserContext).where(
            StoredBrowserContext.business_profile_id == resolved_business_profile_id
        )
    )
    stored_context = result.scalar_one_or_none()

    if not stored_context:
        return StoredCookiesResponse(
            cookies=[],
            stored_at=None,
            domains=[]
        )

    return StoredCookiesResponse(
        cookies=stored_context.cookies or [],
        stored_at=stored_context.updated_at,
        domains=stored_context.domains or []
    )


@router.get("/refresh-status", response_model=RefreshStatusResponse)
async def get_cookie_refresh_status(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user)
):
    """
    Check if the backend is requesting a cookie refresh.

    Called by extension to see if cookies have expired and need to be refreshed.
    The worker sets refresh_requested=True when it detects auth failures.
    """
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="browser context refresh status",
    )
    from app.models.browser_context import StoredBrowserContext

    # Verify user has access
    role = await rbac.get_user_role_in_profile(resolved_business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    result = await db.execute(
        select(StoredBrowserContext).where(
            StoredBrowserContext.business_profile_id == resolved_business_profile_id
        )
    )
    stored_context = result.scalar_one_or_none()

    if not stored_context:
        return RefreshStatusResponse(
            refresh_requested=False,
            refresh_reason=None,
            refresh_domains=[],
            refresh_requested_at=None
        )

    return RefreshStatusResponse(
        refresh_requested=stored_context.refresh_requested or False,
        refresh_reason=stored_context.refresh_reason,
        refresh_domains=stored_context.refresh_domains or [],
        refresh_requested_at=stored_context.refresh_requested_at
    )
