"""
Agent-Ping integration API.

- POST /agent-ping/inbound: inbound webhook from Agent-Ping
- POST /agent-ping/media/upload: upload inbound media to Supabase
- GET /agent-ping/sessions: proxy sessions
- GET /agent-ping/sessions/{session_key}: proxy session
- GET /agent-ping/sessions/{session_key}/messages: proxy messages
- GET /agent-ping/channels/whatsapp/status: proxy WhatsApp runtime status
- POST /agent-ping/channels/whatsapp/link: request WhatsApp pairing QR
- POST /agent-ping/channels/whatsapp/logout: clear WhatsApp linked-device auth
- POST /agent-ping/channels/slack/install/start: start business-scoped Slack workspace install
- GET /agent-ping/channels/slack/oauth/callback: complete Slack OAuth install
- GET /agent-ping/channels/slack/installations: list Slack workspaces bound to a business
- POST /agent-ping/internal/communication/resolve-route: resolve business routing for inbound channel traffic
- GET/PUT/DELETE /agent-ping/internal/communication/channel-state/{provider}/{account_key}: encrypted DB-backed channel auth state
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import RedirectResponse
from starlette.responses import Response
from typing import Any, Dict, Optional
import logging
import os
from datetime import datetime
from urllib.parse import urlencode
from uuid import UUID
import secrets

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.database import get_async_session, get_db
from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.api.v1.business_settings import check_business_owner_access
from app.services.agent_ping_client import AgentPingClient
from app.models.communication import CommunicationOAuthState, CommunicationRouteLink
from app.services.supabase_storage import supabase_storage_service
from app.services.agent_ping_bridge import handle_inbound
from app.services.communication_channels import (
    clear_channel_state_payload,
    find_conflicting_workspace_route,
    list_business_workspace_installations,
    read_channel_state_payload,
    resolve_communication_route,
    upsert_channel_state_payload,
    upsert_communication_route_link,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _require_token(request: Request):
    token = request.headers.get("X-Agent-Ping-Token")
    if settings.AGENT_PING_TOKEN and token != settings.AGENT_PING_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid Agent-Ping token")


def _current_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


def _slack_callback_url() -> str:
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    return f"{origin}/api/v1/agent-ping/channels/slack/oauth/callback"


def _has_slack_runtime_config() -> bool:
    signing_secret = str(os.getenv("SLACK_SIGNING_SECRET", "")).strip()
    bot_token = str(os.getenv("SLACK_BOT_TOKEN", "")).strip()
    has_oauth_client = bool(settings.SLACK_CLIENT_ID and settings.SLACK_CLIENT_SECRET)
    return bool(signing_secret and (bot_token or has_oauth_client))


def _has_telegram_runtime_config() -> bool:
    return bool(str(os.getenv("TELEGRAM_BOT_TOKEN", "")).strip())


def _has_teams_runtime_config() -> bool:
    app_id = str(os.getenv("TEAMS_APP_ID", "")).strip()
    app_password = str(os.getenv("TEAMS_APP_PASSWORD", "")).strip()
    certificate_key = str(os.getenv("TEAMS_CERTIFICATE_PRIVATE_KEY", "")).strip()
    federated_client = str(os.getenv("TEAMS_FEDERATED_CLIENT_ID", "")).strip()
    return bool(app_id and (app_password or certificate_key or federated_client))


def _has_whatsapp_runtime_config() -> bool:
    provider_mode = str(os.getenv("WHATSAPP_PROVIDER_MODE", "")).strip().lower()
    if provider_mode == "baileys":
        return True
    return bool(
        str(os.getenv("WHATSAPP_ACCESS_TOKEN", "")).strip()
        and str(os.getenv("WHATSAPP_APP_SECRET", "")).strip()
        and str(os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")).strip()
        and str(os.getenv("WHATSAPP_VERIFY_TOKEN", "")).strip()
    )


def _normalize_telegram_username(raw: str) -> str | None:
    value = str(raw or "").strip()
    if not value:
        return None
    return value if value.startswith("@") else f"@{value}"


def _local_channel_identities() -> Dict[str, Any]:
    teams_app_id = str(os.getenv("TEAMS_APP_ID", "")).strip() or None
    teams_tenant_id = str(os.getenv("TEAMS_APP_TENANT_ID", "")).strip() or None
    teams_install_url = (
        f"https://teams.microsoft.com/l/app/{teams_app_id}"
        f"{f'?tenantId={teams_tenant_id}' if teams_tenant_id else ''}"
        if teams_app_id
        else None
    )
    whatsapp_number = str(os.getenv("WHATSAPP_BUSINESS_NUMBER", "")).strip() or None
    return {
        "slack": {
            "provider": "slack",
            "label": "Slack username",
            "value": str(os.getenv("SLACK_BOT_DISPLAY_NAME", "stimulir")).strip() or None,
            "configured": _has_slack_runtime_config(),
        },
        "teams": {
            "provider": "teams",
            "label": "Teams app",
            "value": str(os.getenv("TEAMS_BOT_DISPLAY_NAME", "stimulir")).strip() or None,
            "configured": _has_teams_runtime_config(),
            "app_id": teams_app_id,
            "tenant_id": teams_tenant_id,
            "install_url": teams_install_url if _has_teams_runtime_config() else None,
        },
        "telegram": {
            "provider": "telegram",
            "label": "Stimulir username",
            "value": _normalize_telegram_username(os.getenv("TELEGRAM_BOT_USERNAME", "stimulirbot")),
            "configured": _has_telegram_runtime_config(),
        },
        "whatsapp": {
            "provider": "whatsapp",
            "label": "Stimulir number",
            "value": whatsapp_number,
            "configured": _has_whatsapp_runtime_config(),
        },
    }


def _frontend_callback_redirect(
    *,
    provider: str,
    ok: bool,
    business_profile_id: str | None = None,
    return_to: str | None = None,
    error: str | None = None,
) -> str:
    origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "http://localhost:5174").rstrip("/")
    params = {
        "provider": provider,
        "status": "success" if ok else "error",
        "source": "agent_ping",
    }
    if business_profile_id:
        params["business_profile_id"] = business_profile_id
    if return_to:
        params["return_to"] = return_to
    if error:
        params["error"] = error[:200]
    return f"{origin}/integrations/callback?{urlencode(params)}"


async def _consume_communication_oauth_state(
    db,
    *,
    provider: str,
    state: str,
) -> CommunicationOAuthState:
    if not state:
        raise HTTPException(status_code=400, detail="Missing state")
    result = await db.execute(select(CommunicationOAuthState).where(CommunicationOAuthState.state == state))
    row = result.scalar_one_or_none()
    if not row or row.provider != provider:
        raise HTTPException(status_code=400, detail="Invalid state")
    if row.expires_at and row.expires_at < datetime.utcnow():
        await db.execute(delete(CommunicationOAuthState).where(CommunicationOAuthState.id == row.id))
        await db.commit()
        raise HTTPException(status_code=400, detail="State expired")
    await db.execute(delete(CommunicationOAuthState).where(CommunicationOAuthState.id == row.id))
    await db.commit()
    return row


class CommunicationRouteResolveRequest(BaseModel):
    channel: str = Field(..., min_length=1)
    account_id: Optional[str] = None
    peer_id: Optional[str] = None
    thread_id: Optional[str] = None
    text: Optional[str] = None
    sender_name: Optional[str] = None


class CommunicationRouteResolveResponse(BaseModel):
    business_profile_id: Optional[str] = None
    user_id: Optional[str] = None
    agent_id: Optional[str] = None
    route_link_id: Optional[str] = None
    score: int = 0
    contact_id: Optional[str] = None
    contact_display_name: Optional[str] = None


class CommunicationChannelStateUpdateRequest(BaseModel):
    state: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None
    status: Optional[str] = None
    connected_identity: Optional[str] = None
    linked_at: Optional[datetime] = None
    disconnected_at: Optional[datetime] = None
    last_error: Optional[str] = None


class SlackInstallStartRequest(BaseModel):
    return_to: Optional[str] = Field(default=None, max_length=1024)


class SlackInstallStartResponse(BaseModel):
    auth_url: str
    state: str


class SlackInstallationOut(BaseModel):
    provider: str
    team_id: str
    team_name: Optional[str] = None
    status: str
    connected_identity: Optional[str] = None
    linked_at: Optional[datetime] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    ownership_scope: str = "workspace"
    user_id: Optional[str] = None
    connected_by_email: Optional[str] = None


@router.post("/channels/slack/events")
async def proxy_slack_events(request: Request):
    """Proxy Slack event subscriptions to the execution engine.

    This allows a single ngrok tunnel on the backend port to handle
    both API requests and Slack events. In production, Slack events
    go directly to the execution engine.
    """
    import httpx

    body = await request.body()
    content_type = request.headers.get("content-type", "application/json")

    # Handle Slack URL verification challenge
    if content_type == "application/json":
        try:
            payload = await request.json()
            if payload.get("type") == "url_verification":
                return {"challenge": payload.get("challenge", "")}
        except Exception:
            pass

    # Forward to execution engine
    execution_engine_url = str(
        getattr(settings, "EXECUTION_ENGINE_BASE_URL", "") or "http://execution-engine:8091"
    ).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{execution_engine_url}/v1/channels/slack/events",
                content=body,
                headers={
                    "content-type": content_type,
                    "x-slack-signature": request.headers.get("x-slack-signature", ""),
                    "x-slack-request-timestamp": request.headers.get("x-slack-request-timestamp", ""),
                },
            )
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type"))
    except Exception as exc:
        logger.error("Failed to proxy Slack event to execution engine: %s", exc)
        return {"ok": False, "error": str(exc)[:200]}


@router.post("/commands/slack")
async def handle_slack_slash_command(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Handle Slack slash commands (/domain, /new, /sessions, /help, /stimulir).

    Slack sends application/x-www-form-urlencoded with:
    - command: the slash command (e.g., "/domain" or "/stimulir")
    - text: everything after the command
    - user_id, team_id, channel_id, response_url, trigger_id
    """
    form = await request.form()
    command = str(form.get("command") or "").strip().lower()
    text = str(form.get("text") or "").strip()
    team_id = str(form.get("team_id") or "").strip()

    from app.services.agent_ping_bridge import (
        DOMAIN_ALIASES,
        DOMAIN_LABELS,
        parse_command,
        _list_recent_sessions,
    )

    # Resolve business profile from team_id
    from app.models.communication import CommunicationRouteLink
    route_result = await db.execute(
        select(CommunicationRouteLink).where(
            CommunicationRouteLink.provider == "slack",
            CommunicationRouteLink.account_id == team_id,
            CommunicationRouteLink.enabled.is_(True),
        ).limit(1)
    )
    route = route_result.scalar_one_or_none()
    bp_id = route.business_profile_id if route else None

    # Handle /stimulir as a catch-all: "/stimulir domain finance" → command="/domain", arg="finance"
    if command == "/stimulir":
        sub_command, sub_arg, _ = parse_command(f"/{text}" if text else "/help")
        command = sub_command or "/help"
        text = sub_arg or ""

    # Normalize direct slash commands: /domain, /new, /sessions, /help
    if command in ("/domain",):
        domain_key = DOMAIN_ALIASES.get(text.lower())
        if not domain_key:
            return {"response_type": "ephemeral", "text": f"Unknown domain '{text}'. Valid: finance, engineering, growth"}

        # Update route link domain
        if route:
            try:
                from sqlalchemy import update
                await db.execute(
                    update(CommunicationRouteLink).where(
                        CommunicationRouteLink.id == route.id,
                    ).values(ops_domain=domain_key)
                )
                await db.commit()
            except Exception:
                pass

        label = DOMAIN_LABELS.get(domain_key, domain_key)
        return {
            "response_type": "in_channel",
            "text": f"Switched to *{label}* workspace. I'll now focus on {label.lower()} tasks and operations.",
        }

    if command in ("/new",):
        domain_key = DOMAIN_ALIASES.get(text.lower()) if text else None
        label = DOMAIN_LABELS.get(domain_key, "current") if domain_key else "current"

        # Close running sessions for this team+channel
        if bp_id:
            try:
                from app.models.agent_trace import AgentChat
                old_result = await db.execute(
                    select(AgentChat).where(
                        AgentChat.communication_provider == "slack",
                        AgentChat.business_profile_id == bp_id,
                        AgentChat.status == "running",
                    )
                )
                for old_chat in old_result.scalars().all():
                    old_chat.complete(success=True)
                if domain_key and route:
                    from sqlalchemy import update
                    await db.execute(
                        update(CommunicationRouteLink).where(
                            CommunicationRouteLink.id == route.id,
                        ).values(ops_domain=domain_key)
                    )
                await db.commit()
            except Exception:
                pass

        return {
            "response_type": "in_channel",
            "text": f"Started a new {label} session. What would you like to work on?",
        }

    if command in ("/sessions",):
        sessions = []
        if bp_id:
            sessions = await _list_recent_sessions(
                db, business_profile_id=bp_id, provider="slack",
            )
        if not sessions:
            return {"response_type": "ephemeral", "text": "No recent sessions found."}
        lines = ["*Recent sessions:*"]
        for i, s in enumerate(sessions, 1):
            lines.append(f"{i}. {s['title']} — `{s['id']}`")
        return {"response_type": "ephemeral", "text": "\n".join(lines)}

    if command in ("/help", "/stimulir"):
        return {
            "response_type": "ephemeral",
            "text": (
                "*Available commands:*\n"
                "`/domain <finance|engineering|growth>` — Switch workspace domain\n"
                "`/new [domain]` — Start a fresh session\n"
                "`/sessions` — List recent sessions\n"
                "`/help` — Show this help\n\n"
                "Or use `/stimulir <command>` as a catch-all."
            ),
        }

    # Unknown command
    return {
        "response_type": "ephemeral",
        "text": f"Unknown command `{command}`. Try `/help` for available commands.",
    }


@router.post("/inbound")
async def inbound_message(request: Request, background_tasks: BackgroundTasks):
    _require_token(request)
    payload = await request.json()
    background_tasks.add_task(_handle_inbound_async, payload)
    return {"status": "accepted", "inbound_id": payload.get("inbound_id")}


async def _handle_inbound_async(payload: Dict[str, Any]) -> None:
    async with get_async_session() as db:
        try:
            await handle_inbound(db, payload)
        except Exception as e:
            logger.exception(f"Agent-Ping inbound handling failed: {e}")


@router.post("/media/upload")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    channel: str = Form(""),
    session_key: str = Form(""),
    source_id: Optional[str] = Form(None),
):
    _require_token(request)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="No file data")

    url = await supabase_storage_service.upload_generic(
        file_name=file.filename or "file",
        file_data=data,
        content_type=file.content_type or "application/octet-stream",
        folder_prefix="agent-ping-media",
    )
    if not url:
        raise HTTPException(status_code=500, detail="Upload failed")

    return {"url": url, "channel": channel, "session_key": session_key, "source_id": source_id}


@router.post("/internal/communication/resolve-route", response_model=CommunicationRouteResolveResponse)
async def resolve_internal_communication_route(
    body: CommunicationRouteResolveRequest,
    request: Request,
):
    _require_token(request)
    contact_id: Optional[str] = None
    contact_display_name: Optional[str] = None
    async with get_async_session() as db:
        resolved = await resolve_communication_route(
            db,
            provider=body.channel,
            account_id=body.account_id,
            peer_id=body.peer_id,
            thread_id=body.thread_id,
            text=body.text,
        )

        # Auto-populate contact from inbound identity
        if resolved.business_profile_id and body.peer_id:
            try:
                from app.services.business_contacts import ensure_contact_for_identity
                from uuid import UUID as _UUID
                contact = await ensure_contact_for_identity(
                    db,
                    business_profile_id=_UUID(resolved.business_profile_id),
                    provider=body.channel,
                    account_id=body.account_id,
                    peer_id=body.peer_id,
                    sender_name=body.sender_name,
                    route_link_id=_UUID(resolved.route_link_id) if resolved.route_link_id else None,
                )
                if contact:
                    contact_id = str(contact.id)
                    contact_display_name = contact.display_name
            except Exception as exc:
                logger.warning("Contact auto-population failed: %s", exc)

        await db.commit()
    return CommunicationRouteResolveResponse(
        business_profile_id=resolved.business_profile_id,
        user_id=resolved.user_id,
        agent_id=resolved.agent_id,
        route_link_id=resolved.route_link_id,
        score=resolved.score,
        contact_id=contact_id,
        contact_display_name=contact_display_name,
    )


@router.get("/internal/communication/channel-state/{provider}/{account_key}")
async def get_internal_channel_state(provider: str, account_key: str, request: Request):
    _require_token(request)
    async with get_async_session() as db:
        return await read_channel_state_payload(db, provider=provider, account_key=account_key)


@router.put("/internal/communication/channel-state/{provider}/{account_key}")
async def put_internal_channel_state(
    provider: str,
    account_key: str,
    body: CommunicationChannelStateUpdateRequest,
    request: Request,
):
    _require_token(request)
    async with get_async_session() as db:
        await upsert_channel_state_payload(
            db,
            provider=provider,
            account_key=account_key,
            state=body.state,
            metadata=body.metadata,
            status=body.status,
            connected_identity=body.connected_identity,
            linked_at=body.linked_at,
            disconnected_at=body.disconnected_at,
            last_error=body.last_error,
        )
        await db.commit()
        return await read_channel_state_payload(db, provider=provider, account_key=account_key)


@router.delete("/internal/communication/channel-state/{provider}/{account_key}")
async def delete_internal_channel_state(provider: str, account_key: str, request: Request):
    _require_token(request)
    async with get_async_session() as db:
        await clear_channel_state_payload(db, provider=provider, account_key=account_key)
        await db.commit()
    return {"status": "cleared", "provider": provider, "account_key": account_key}


@router.post("/channels/slack/install/start", response_model=SlackInstallStartResponse)
async def start_slack_install(
    body: SlackInstallStartRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if not settings.SLACK_CLIENT_ID or not settings.SLACK_CLIENT_SECRET:
        raise HTTPException(status_code=400, detail="Slack OAuth client is not configured")

    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=request.headers.get("X-Business-Profile-Id"),
        body_business_profile_id=request.query_params.get("business_profile_id"),
        required=True,
        context="slack install start",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required for slack install")
    await check_business_owner_access(db, scope.business_profile_id, current_user["id"])

    state_token = secrets.token_urlsafe(32)
    db.add(
        CommunicationOAuthState(
            state=state_token,
            provider="slack",
            business_profile_id=scope.business_profile_id,
            created_by=_current_user_uuid(current_user),
            return_to=body.return_to,
        )
    )
    await db.commit()

    params = {
        "client_id": settings.SLACK_CLIENT_ID,
        "scope": settings.SLACK_OAUTH_SCOPES,
        "redirect_uri": _slack_callback_url(),
        "state": state_token,
    }
    auth_url = f"https://slack.com/oauth/v2/authorize?{urlencode(params)}"
    return SlackInstallStartResponse(auth_url=auth_url, state=state_token)


@router.get("/sessions/communication-history")
async def list_communication_session_history(
    request: Request,
    domain: Optional[str] = None,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """List communication adapter sessions (Slack/WhatsApp/Telegram) as chat history.

    Returns sessions in the same format as regular chat history for merging in the frontend sidebar.
    """
    scope = await resolve_authorized_business_scope(
        db=db, current_user=current_user, request=request,
        x_business_profile_id=request.headers.get("X-Business-Profile-Id"),
        required=False, context="communication session history",
    )
    bp_id = scope.business_profile_id if scope else None

    from sqlalchemy import select
    from app.models.agent_trace import AgentChat, AgentMessage

    query = select(AgentChat).where(
        AgentChat.communication_session_key.isnot(None),
    )
    if bp_id:
        query = query.where(AgentChat.business_profile_id == bp_id)
    if domain:
        # Filter by domain via business_operation join
        from app.models.business_operation import BusinessOperation
        query = query.join(BusinessOperation, AgentChat.business_operation_id == BusinessOperation.id, isouter=True).where(
            BusinessOperation.domain.ilike(f"%{domain}%")
        )

    query = query.order_by(AgentChat.created_at.desc()).limit(min(limit, 50))
    result = await db.execute(query)
    chats = result.scalars().all()

    sessions = []
    for chat in chats:
        # Count messages
        msg_result = await db.execute(
            select(AgentMessage).where(AgentMessage.chat_id == chat.id).limit(1)
        )
        has_messages = msg_result.scalar_one_or_none() is not None

        sessions.append({
            "id": str(chat.id),
            "title": chat.title or f"{(chat.communication_provider or 'chat').title()} conversation",
            "provider": chat.communication_provider,
            "communication_session_key": chat.communication_session_key,
            "status": chat.status,
            "context_type": chat.context_type,
            "has_messages": has_messages,
            "created_at": chat.created_at.isoformat() if chat.created_at else None,
            "completed_at": chat.completed_at.isoformat() if chat.completed_at else None,
        })

    return {"sessions": sessions, "count": len(sessions)}


@router.get("/channels/slack/installations", response_model=list[SlackInstallationOut])
async def list_slack_installations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=request.headers.get("X-Business-Profile-Id"),
        body_business_profile_id=request.query_params.get("business_profile_id"),
        required=True,
        context="slack installation list",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required for slack installation list")

    rows = await list_business_workspace_installations(
        db,
        provider="slack",
        business_profile_id=scope.business_profile_id,
    )
    return [
        SlackInstallationOut(
            provider=row.provider,
            team_id=row.account_id,
            team_name=row.team_name,
            status=row.status,
            connected_identity=row.connected_identity,
            linked_at=row.linked_at,
            metadata=dict(row.metadata or {}),
            ownership_scope=getattr(row, "ownership_scope", None) or "workspace",
            user_id=getattr(row, "user_id", None),
            connected_by_email=getattr(row, "connected_by_email", None),
        )
        for row in rows
    ]


@router.get("/channels/slack/oauth/callback")
async def slack_oauth_callback(
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    provider = "slack"
    state_row: CommunicationOAuthState | None = None
    if state:
        try:
            state_row = await _consume_communication_oauth_state(db, provider=provider, state=state)
        except Exception as exc:
            if error:
                return RedirectResponse(
                    _frontend_callback_redirect(provider=provider, ok=False, error=error_description or error)
                )
            return RedirectResponse(
                _frontend_callback_redirect(provider=provider, ok=False, error=str(exc))
            )

    business_profile_id = str(state_row.business_profile_id) if state_row else None
    return_to = str(state_row.return_to or "").strip() or None if state_row else None

    if error:
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error=error_description or error,
            )
        )
    if not code:
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error="missing_code",
            )
        )
    if state_row is None:
        return RedirectResponse(
            _frontend_callback_redirect(provider=provider, ok=False, error="invalid_state")
        )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://slack.com/api/oauth.v2.access",
                data={
                    "client_id": settings.SLACK_CLIENT_ID,
                    "client_secret": settings.SLACK_CLIENT_SECRET,
                    "code": code,
                    "redirect_uri": _slack_callback_url(),
                },
                headers={"Accept": "application/json"},
            )
        resp.raise_for_status()
        token_payload = resp.json()
    except Exception as exc:
        logger.warning("Slack OAuth token exchange failed: %s", exc)
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error="token_exchange_failed",
            )
        )

    team_id = str(token_payload.get("team", {}).get("id") or "").strip()
    team_name = str(token_payload.get("team", {}).get("name") or "").strip() or None
    bot_token = str(token_payload.get("access_token") or "").strip()
    bot_user_id = str(token_payload.get("bot_user_id") or "").strip() or None
    if not token_payload.get("ok") or not team_id or not bot_token:
        logger.warning("Slack OAuth response missing required fields: %s", token_payload)
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error=str(token_payload.get("error") or "missing_access_token_or_team"),
            )
        )

    # Check if this Slack workspace is already linked to a DIFFERENT business
    conflicting = await find_conflicting_workspace_route(
        db,
        provider="slack",
        account_id=team_id,
        business_profile_id=state_row.business_profile_id,
    )
    if conflicting is not None:
        # Workspace belongs to another business — block
        await upsert_channel_state_payload(
            db,
            provider="slack",
            account_key=team_id,
            state={"botToken": bot_token, "botUserId": bot_user_id, "teamName": team_name},
            metadata={"team_id": team_id, "team_name": team_name, "scope": token_payload.get("scope")},
            status="connected",
            connected_identity=bot_user_id,
            linked_at=datetime.utcnow(),
            disconnected_at=None,
            last_error=None,
        )
        await db.commit()
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error="workspace_already_linked_to_another_business",
            )
        )
    # Same business, different user — allowed (user-scoped connection)

    _connecting_user_id = state_row.created_by if hasattr(state_row, "created_by") else None
    if not _connecting_user_id:
        # All communication adapter connections require a user — reject anonymous installs
        await db.commit()
        return RedirectResponse(
            _frontend_callback_redirect(
                provider=provider,
                ok=False,
                business_profile_id=business_profile_id,
                return_to=return_to,
                error="user_authentication_required",
            )
        )
    await upsert_channel_state_payload(
        db,
        provider="slack",
        account_key=team_id,
        state={"botToken": bot_token, "botUserId": bot_user_id, "teamName": team_name},
        metadata={"team_id": team_id, "team_name": team_name, "scope": token_payload.get("scope")},
        status="connected",
        connected_identity=bot_user_id,
        linked_at=datetime.utcnow(),
        disconnected_at=None,
        last_error=None,
        business_profile_id=state_row.business_profile_id,
        user_id=_connecting_user_id,
        ownership_scope="user",
    )
    await upsert_communication_route_link(
        db,
        provider="slack",
        business_profile_id=state_row.business_profile_id,
        account_id=team_id,
        peer_id=None,
        thread_id=None,
        user_id=_connecting_user_id,
        agent_id="main",
        priority=10,
        enabled=True,
        metadata={"team_id": team_id, "team_name": team_name, "source": "slack_oauth"},
    )
    await db.commit()

    # Sync workspace members in the background (non-blocking)
    try:
        from app.services.slack_member_sync import sync_slack_workspace_members
        synced = await sync_slack_workspace_members(
            db,
            bot_token=bot_token,
            team_id=team_id,
            business_profile_id=state_row.business_profile_id,
        )
        await db.commit()
        logger.info("Synced %d Slack members for team %s after OAuth", synced, team_id)
    except Exception as exc:
        logger.warning("Failed to sync Slack members after OAuth: %s", exc)

    return RedirectResponse(
        _frontend_callback_redirect(
            provider=provider,
            ok=True,
            business_profile_id=business_profile_id,
            return_to=return_to,
        )
    )


@router.get("/sessions")
async def list_sessions(current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    return await client.list_sessions()


@router.get("/sessions/{session_key}")
async def get_session(session_key: str, current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    return await client.get_session(session_key)


@router.get("/sessions/{session_key}/messages")
async def get_messages(session_key: str, current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    return await client.get_messages(session_key)


@router.get("/channels/identities")
async def get_channel_identities(current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    try:
        return await client.get_channel_identities()
    except httpx.HTTPStatusError as exc:
        if exc.response is not None and exc.response.status_code != 404:
            raise
        logger.warning("Agent-ping identities endpoint unavailable; serving local fallback")
        return _local_channel_identities()
    except Exception:
        logger.warning("Agent-ping identities request failed; serving local fallback", exc_info=True)
        return _local_channel_identities()


@router.post("/messages/send")
async def send_message(request: Request, current_user: dict = Depends(deps.get_current_user)):
    payload = await request.json()
    client = AgentPingClient()
    return await client.send_message(
        session_key=payload.get("session_key"),
        text=payload.get("text"),
        attachments=payload.get("attachments"),
        channel=payload.get("channel"),
        account_id=payload.get("account_id"),
        peer_id=payload.get("peer_id"),
        reply_to=payload.get("reply_to"),
    )


@router.get("/channels/whatsapp/status")
async def get_whatsapp_status(current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    return await client.get_whatsapp_status()


@router.get("/channels/{provider}/connection-status")
async def get_channel_connection_status(
    provider: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Check the current user's ownership status for a communication channel.

    Returns whether the user has a connected channel and the ownership scope.
    """
    scope = await resolve_authorized_business_scope(request, db, current_user)
    user_id = _current_user_uuid(current_user)

    # Find the user's route links for this provider
    from app.services.communication_channels import list_business_workspace_installations, check_channel_ownership
    installations = await list_business_workspace_installations(
        db, provider=provider, business_profile_id=scope.business_profile_id,
    )

    results = []
    for inst in installations:
        ownership = await check_channel_ownership(
            db, provider=provider, account_key=inst.account_id, current_user_id=user_id,
        )
        results.append({
            "account_id": inst.account_id,
            "team_name": inst.team_name,
            **ownership,
        })

    # Also check for user-scoped installations not in the business list
    user_installations = await list_business_workspace_installations(
        db, provider=provider, business_profile_id=scope.business_profile_id, user_id=user_id,
    )
    seen = {r["account_id"] for r in results}
    for inst in user_installations:
        if inst.account_id not in seen:
            results.append({
                "account_id": inst.account_id,
                "team_name": inst.team_name,
                "owned": True,
                "status": inst.status,
                "owner_user_id": str(user_id),
                "ownership_scope": "user",
            })

    return {"provider": provider, "connections": results}


@router.post("/channels/slack/disconnect")
async def disconnect_slack(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Disconnect the current user's Slack route from this business profile.

    This is user-level: removes the route link for this user only.
    The workspace connection (bot token, channel state) stays intact.
    Workspace-level revoke is superadmin-only via the overlord.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=request.headers.get("X-Business-Profile-Id"),
        required=True,
        context="slack disconnect",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id required")

    user_id = _current_user_uuid(current_user)

    # Disable route links owned by this user for this business
    from sqlalchemy import and_
    result = await db.execute(
        select(CommunicationRouteLink).where(
            and_(
                CommunicationRouteLink.provider == "slack",
                CommunicationRouteLink.business_profile_id == scope.business_profile_id,
                CommunicationRouteLink.enabled.is_(True),
                CommunicationRouteLink.user_id == user_id,
            )
        )
    )
    links = result.scalars().all()

    # If no user-scoped links, disable the business-level route link instead
    # (the one created during OAuth install with user_id=NULL)
    if not links:
        result = await db.execute(
            select(CommunicationRouteLink).where(
                and_(
                    CommunicationRouteLink.provider == "slack",
                    CommunicationRouteLink.business_profile_id == scope.business_profile_id,
                    CommunicationRouteLink.enabled.is_(True),
                )
            )
        )
        links = result.scalars().all()

    disabled_count = 0
    disconnected_channel_states = 0
    disconnected_account_ids: set[str] = set()
    for link in links:
        link.enabled = False
        disabled_count += 1
        if link.account_id:
            disconnected_account_ids.add(str(link.account_id).strip().lower())
        # Disconnect user-scoped channel state
        if link.user_id and link.account_id:
            try:
                from app.services.communication_channels import get_channel_state
                user_state = await get_channel_state(
                    db, provider="slack", account_key=link.account_id, user_id=link.user_id
                )
                if user_state and user_state.status == "connected":
                    user_state.status = "disconnected"
                    user_state.disconnected_at = datetime.utcnow()
                    disconnected_channel_states += 1
            except Exception:
                pass

    # Also disconnect workspace-level channel states for the same account_ids
    for account_id in disconnected_account_ids:
        try:
            from app.services.communication_channels import get_channel_state
            ws_state = await get_channel_state(
                db, provider="slack", account_key=account_id, user_id=None
            )
            if ws_state and ws_state.status == "connected":
                ws_state.status = "disconnected"
                ws_state.disconnected_at = datetime.utcnow()
                disconnected_channel_states += 1
        except Exception:
            pass

    await db.commit()
    return {"status": "disconnected", "routes_disabled": disabled_count, "channel_states_disconnected": disconnected_channel_states}


@router.post("/channels/whatsapp/claim")
async def claim_whatsapp_connection(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Bind a WhatsApp device pairing to the current user after linking.

    Called after the QR code / device pairing completes. Creates or updates the
    channel state and route link with user ownership.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=request.headers.get("X-Business-Profile-Id"),
        required=True,
        context="whatsapp claim",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id required")

    body = await request.json()
    account_key = str(body.get("account_key") or body.get("phone_number_id") or "").strip()
    if not account_key:
        raise HTTPException(status_code=400, detail="account_key or phone_number_id required")

    user_id = _current_user_uuid(current_user)

    await upsert_channel_state_payload(
        db,
        provider="whatsapp",
        account_key=account_key,
        state=None,
        status="connected",
        connected_identity=account_key,
        linked_at=datetime.utcnow(),
        business_profile_id=scope.business_profile_id,
        user_id=user_id,
        ownership_scope="user",
    )
    await upsert_communication_route_link(
        db,
        provider="whatsapp",
        business_profile_id=scope.business_profile_id,
        account_id=account_key,
        user_id=user_id,
        agent_id="main",
        priority=10,
        enabled=True,
        metadata={"source": "whatsapp_claim", "claimed_by": str(user_id)},
    )
    await db.commit()
    return {"status": "claimed", "provider": "whatsapp", "account_key": account_key, "user_id": str(user_id)}


@router.post("/channels/whatsapp/link")
async def start_whatsapp_link(request: Request, current_user: dict = Depends(deps.get_current_user)):
    payload = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    client = AgentPingClient()
    return await client.start_whatsapp_link(force=bool(payload.get("force")))


@router.post("/channels/whatsapp/logout")
async def logout_whatsapp(current_user: dict = Depends(deps.get_current_user)):
    client = AgentPingClient()
    return await client.logout_whatsapp()
