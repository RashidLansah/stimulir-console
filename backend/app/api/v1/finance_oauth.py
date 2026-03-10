from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.api.v1.business_settings import check_business_owner_access
from app.core.config import settings
from app.core.database import get_db
from app.models.finance_oauth import FinanceOAuthConnection, FinanceOAuthState
from app.models.integration import ConnectionStatus
from app.services.business_oauth_secrets import (
    delete_secret,
    get_secret_payload,
    put_secret,
    update_secret,
)
from app.services.finance_integrations.attio_oauth import (
    AttioOAuthError,
    build_authorize_url as build_attio_authorize_url,
    exchange_code_for_tokens,
    introspect_access_token,
    revoke_access_token,
)
from app.services.finance_integrations.stripe_connect_oauth import (
    StripeConnectOAuthError,
    build_authorize_url as build_stripe_authorize_url,
    deauthorize_connected_account,
    exchange_code_for_tokens as exchange_stripe_code_for_tokens,
    retrieve_connected_account,
)

logger = logging.getLogger(__name__)
router = APIRouter()

Provider = Literal["attio", "stripe"]
PROVIDER_SLOT: dict[str, str] = {
    "attio": "crm",
    "stripe": "revenue",
}
SLOT_PROVIDERS: dict[str, tuple[str, ...]] = {
    "crm": ("attio",),
    "revenue": ("stripe",),
}


class OAuthStartResponse(BaseModel):
    auth_url: str
    state: str


class OAuthStartRequest(BaseModel):
    redirect_uri: str | None = Field(default=None, max_length=1024)


class FinanceOAuthConnectionOut(BaseModel):
    id: UUID
    business_profile_id: UUID
    provider: str
    status: str
    enabled: bool
    scopes: list[str] = Field(default_factory=list)
    owner_user_id: UUID | None = None
    external_account_id: str | None = None
    external_account_name: str | None = None
    external_workspace_id: str | None = None
    external_workspace_name: str | None = None
    is_livemode: bool | None = None
    access_token_expires_at: datetime | None = None
    refresh_token_expires_at: datetime | None = None
    last_validated_at: datetime | None = None
    last_error: str | None = None
    connected_at: datetime
    disconnected_at: datetime | None = None
    updated_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


def _current_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


def _callback_url(provider: str) -> str:
    origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
    return f"{origin}/api/v1/finance-oauth/callback/{provider}"


def _frontend_callback_redirect(
    provider: str,
    *,
    ok: bool,
    business_profile_id: UUID | str | None = None,
    error: Optional[str] = None,
) -> str:
    origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "http://localhost:5174").rstrip("/")
    params = {
        "provider": provider,
        "source": "finance_oauth",
        "status": "success" if ok else "error",
    }
    if business_profile_id:
        params["business_profile_id"] = str(business_profile_id)
    if error:
        params["error"] = error[:200]
    return f"{origin}/integrations/callback?{urlencode(params)}"


def _is_allowed_post_auth_redirect(redirect_uri: str | None) -> bool:
    target = str(redirect_uri or "").strip()
    if not target:
        return False
    try:
        parsed = urlparse(target)
    except Exception:
        return False
    if parsed.scheme == "stimulir":
        return True
    if parsed.scheme not in {"http", "https"}:
        return False
    allowed_origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "").strip().rstrip("/")
    if not allowed_origin:
        return False
    try:
        allowed = urlparse(allowed_origin)
    except Exception:
        return False
    return parsed.scheme == allowed.scheme and parsed.netloc == allowed.netloc


def _redirect_with_params(base_url: str, params: dict[str, str]) -> str:
    parsed = urlparse(base_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update({key: value for key, value in params.items() if value})
    return urlunparse(parsed._replace(query=urlencode(query)))


def _post_auth_redirect(
    provider: str,
    *,
    ok: bool,
    business_profile_id: UUID | str | None = None,
    error: Optional[str] = None,
    redirect_uri: str | None = None,
) -> str:
    params = {
        "provider": provider,
        "source": "finance_oauth",
        "status": "success" if ok else "error",
    }
    if business_profile_id:
        params["business_profile_id"] = str(business_profile_id)
    if error:
        params["error"] = error[:200]
    if _is_allowed_post_auth_redirect(redirect_uri):
        return _redirect_with_params(str(redirect_uri), params)
    return _frontend_callback_redirect(
        provider,
        ok=ok,
        business_profile_id=business_profile_id,
        error=error,
    )


def _split_scopes(raw_scope: Any) -> list[str]:
    if isinstance(raw_scope, (list, tuple)):
        return [str(value).strip() for value in raw_scope if str(value).strip()]
    if isinstance(raw_scope, str):
        return [part for part in raw_scope.replace(",", " ").split() if part]
    return []


def _epoch_to_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    except Exception:
        return None


def _coerce_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    return None


def _attio_connection_metadata(
    *,
    token_payload: dict[str, Any],
    introspection: dict[str, Any],
) -> tuple[list[str], str | None, str | None, str | None, str | None, datetime | None, dict[str, Any]]:
    workspace = introspection.get("workspace") if isinstance(introspection.get("workspace"), dict) else {}
    resource_owner = introspection.get("resource_owner") if isinstance(introspection.get("resource_owner"), dict) else {}
    authorized_by = introspection.get("authorized_by_workspace_member")
    if not isinstance(authorized_by, dict):
        authorized_by = {}

    scopes = _split_scopes(introspection.get("scope")) or _split_scopes(settings.ATTIO_OAUTH_SCOPES)
    workspace_id = str(workspace.get("id") or "").strip() or None
    workspace_name = (
        str(workspace.get("name") or "").strip()
        or str(workspace.get("slug") or "").strip()
        or None
    )
    account_id = str(resource_owner.get("id") or "").strip() or None
    account_name = (
        str(authorized_by.get("email_address") or "").strip()
        or str(resource_owner.get("email_address") or "").strip()
        or None
    )
    expires_at = _epoch_to_datetime(introspection.get("exp"))
    metadata = {
        "workspace": workspace,
        "resource_owner": resource_owner,
        "authorized_by_workspace_member": authorized_by,
        "token_type": token_payload.get("token_type"),
        "scope": introspection.get("scope") or token_payload.get("scope") or settings.ATTIO_OAUTH_SCOPES,
        "iat": introspection.get("iat"),
        "exp": introspection.get("exp"),
    }
    return scopes, workspace_id, workspace_name, account_id, account_name, expires_at, metadata


def _attio_secret_payload(
    *,
    token_payload: dict[str, Any],
    introspection: dict[str, Any],
) -> dict[str, Any]:
    return {
        "provider": "attio",
        "access_token": token_payload.get("access_token"),
        "token_type": token_payload.get("token_type"),
        "scope": introspection.get("scope") or token_payload.get("scope") or settings.ATTIO_OAUTH_SCOPES,
        "workspace": introspection.get("workspace"),
        "resource_owner": introspection.get("resource_owner"),
        "authorized_by_workspace_member": introspection.get("authorized_by_workspace_member"),
        "issued_at": introspection.get("iat"),
        "expires_at": introspection.get("exp"),
    }


def _stripe_connection_metadata(
    *,
    token_payload: dict[str, Any],
    account_payload: dict[str, Any],
) -> tuple[list[str], str | None, str | None, bool | None, dict[str, Any]]:
    business_profile = account_payload.get("business_profile") if isinstance(account_payload.get("business_profile"), dict) else {}
    settings_payload = account_payload.get("settings") if isinstance(account_payload.get("settings"), dict) else {}
    dashboard = settings_payload.get("dashboard") if isinstance(settings_payload.get("dashboard"), dict) else {}
    company = account_payload.get("company") if isinstance(account_payload.get("company"), dict) else {}

    scopes = _split_scopes(token_payload.get("scope")) or _split_scopes(settings.STRIPE_CONNECT_SCOPES)
    account_id = str(token_payload.get("stripe_user_id") or account_payload.get("id") or "").strip() or None
    account_name = (
        str(business_profile.get("name") or "").strip()
        or str(company.get("name") or "").strip()
        or str(dashboard.get("display_name") or "").strip()
        or str(account_payload.get("email") or "").strip()
        or account_id
    )
    livemode = _coerce_bool(token_payload.get("livemode"))
    metadata = {
        "scope": token_payload.get("scope") or settings.STRIPE_CONNECT_SCOPES,
        "token_type": token_payload.get("token_type"),
        "stripe_publishable_key": token_payload.get("stripe_publishable_key"),
        "stripe_user_id": token_payload.get("stripe_user_id"),
        "livemode": token_payload.get("livemode"),
        "account": account_payload,
    }
    return scopes, account_id, account_name, livemode, metadata


def _stripe_secret_payload(
    *,
    token_payload: dict[str, Any],
    account_payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "provider": "stripe",
        "access_token": token_payload.get("access_token"),
        "refresh_token": token_payload.get("refresh_token"),
        "token_type": token_payload.get("token_type"),
        "scope": token_payload.get("scope") or settings.STRIPE_CONNECT_SCOPES,
        "stripe_user_id": token_payload.get("stripe_user_id"),
        "stripe_publishable_key": token_payload.get("stripe_publishable_key"),
        "livemode": token_payload.get("livemode"),
        "account": account_payload,
    }


async def _consume_state(db: AsyncSession, provider: str, state: str) -> FinanceOAuthState:
    if not state:
        raise HTTPException(status_code=400, detail="Missing state")
    result = await db.execute(select(FinanceOAuthState).where(FinanceOAuthState.state == state))
    row = result.scalar_one_or_none()
    if not row or row.provider != provider:
        raise HTTPException(status_code=400, detail="Invalid state")
    if row.expires_at and row.expires_at < datetime.utcnow():
        await db.execute(delete(FinanceOAuthState).where(FinanceOAuthState.id == row.id))
        await db.commit()
        raise HTTPException(status_code=400, detail="State expired")
    await db.execute(delete(FinanceOAuthState).where(FinanceOAuthState.id == row.id))
    await db.commit()
    return row


async def _get_active_connection(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> FinanceOAuthConnection | None:
    result = await db.execute(
        select(FinanceOAuthConnection).where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.provider == provider,
            FinanceOAuthConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    return result.scalar_one_or_none()


async def _get_reusable_connection(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> FinanceOAuthConnection | None:
    active = await _get_active_connection(
        db,
        business_profile_id=business_profile_id,
        provider=provider,
    )
    if active is not None:
        return active

    result = await db.execute(
        select(FinanceOAuthConnection)
        .where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.provider == provider,
        )
        .order_by(
            desc(FinanceOAuthConnection.updated_at),
            desc(FinanceOAuthConnection.created_at),
        )
    )
    return result.scalars().first()


async def _get_conflicting_slot_connection(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> FinanceOAuthConnection | None:
    slot = PROVIDER_SLOT.get(provider)
    if not slot:
        return None
    slot_providers = tuple(value for value in SLOT_PROVIDERS.get(slot, ()) if value != provider)
    if not slot_providers:
        return None
    result = await db.execute(
        select(FinanceOAuthConnection).where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.provider.in_(slot_providers),
            FinanceOAuthConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    return result.scalar_one_or_none()


async def _ensure_slot_available(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
) -> None:
    conflict = await _get_conflicting_slot_connection(
        db,
        business_profile_id=business_profile_id,
        provider=provider,
    )
    if conflict is None:
        return
    slot = PROVIDER_SLOT.get(provider, "integration")
    raise HTTPException(
        status_code=409,
        detail=(
            f"{conflict.provider.title()} already occupies the {slot} slot for this business. "
            f"Disconnect it before connecting {provider.title()}."
        ),
    )


def _as_connection_out(connection: FinanceOAuthConnection) -> FinanceOAuthConnectionOut:
    return FinanceOAuthConnectionOut.model_validate(
        {
            "id": connection.id,
            "business_profile_id": connection.business_profile_id,
            "provider": connection.provider,
            "status": connection.status,
            "enabled": bool(connection.enabled),
            "scopes": list(connection.scopes or []),
            "owner_user_id": connection.owner_user_id,
            "external_account_id": connection.external_account_id,
            "external_account_name": connection.external_account_name,
            "external_workspace_id": connection.external_workspace_id,
            "external_workspace_name": connection.external_workspace_name,
            "is_livemode": connection.is_livemode,
            "access_token_expires_at": connection.access_token_expires_at,
            "refresh_token_expires_at": connection.refresh_token_expires_at,
            "last_validated_at": connection.last_validated_at,
            "last_error": connection.last_error,
            "connected_at": connection.connected_at,
            "disconnected_at": connection.disconnected_at,
            "updated_at": connection.updated_at,
            "metadata": connection.metadata_json or {},
        }
    )


@router.get("/{business_profile_id}/connections", response_model=list[FinanceOAuthConnectionOut])
async def list_finance_oauth_connections(
    business_profile_id: UUID,
    request: Request,
    provider: Provider | None = Query(default=None),
    include_disconnected: bool = Query(default=False),
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> list[FinanceOAuthConnectionOut]:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        required=True,
        context="finance oauth list connections",
    )
    assert scope is not None

    query = select(FinanceOAuthConnection).where(
        FinanceOAuthConnection.business_profile_id == scope.business_profile_id
    )
    if provider:
        query = query.where(FinanceOAuthConnection.provider == provider)
    if not include_disconnected:
        query = query.where(FinanceOAuthConnection.status != ConnectionStatus.DISCONNECTED.value)
    query = query.order_by(desc(FinanceOAuthConnection.updated_at))

    result = await db.execute(query)
    return [_as_connection_out(row) for row in result.scalars().all()]


@router.post("/{business_profile_id}/{provider}/start", response_model=OAuthStartResponse)
async def start_finance_oauth(
    business_profile_id: UUID,
    provider: Provider,
    request: Request,
    payload: OAuthStartRequest | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> OAuthStartResponse:
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"finance oauth start for {provider}",
    )
    await check_business_owner_access(db, resolved_business_profile_id, current_user["id"])
    await _ensure_slot_available(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
    )

    created_by = _current_user_uuid(current_user)
    state_token = secrets.token_urlsafe(32)
    row = FinanceOAuthState(
        state=state_token,
        provider=provider,
        business_profile_id=resolved_business_profile_id,
        created_by=created_by,
        redirect_uri=(payload.redirect_uri.strip() if payload and payload.redirect_uri else None),
    )
    db.add(row)
    await db.commit()

    try:
        if provider == "attio":
            auth_url = build_attio_authorize_url(
                state=state_token,
                redirect_uri=_callback_url(provider),
            )
        else:
            auth_url = build_stripe_authorize_url(
                state=state_token,
                redirect_uri=_callback_url(provider),
            )
    except (AttioOAuthError, StripeConnectOAuthError) as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc

    return OAuthStartResponse(auth_url=auth_url, state=state_token)


@router.get("/callback/{provider}")
async def finance_oauth_callback(
    provider: Provider,
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    if error:
        redirect_uri = None
        business_profile_id: UUID | None = None
        if state:
            try:
                oauth_state = await _consume_state(db, provider, state)
                redirect_uri = oauth_state.redirect_uri
                business_profile_id = oauth_state.business_profile_id
            except Exception:
                redirect_uri = None
        return RedirectResponse(
            _post_auth_redirect(
                provider,
                ok=False,
                business_profile_id=business_profile_id,
                error=error_description or error,
                redirect_uri=redirect_uri,
            )
        )
    if not code:
        return RedirectResponse(_post_auth_redirect(provider, ok=False, error="missing_code"))

    business_profile_id: UUID | None = None
    redirect_uri: str | None = None
    try:
        oauth_state = await _consume_state(db, provider, state or "")
        business_profile_id = oauth_state.business_profile_id
        owner_user_id = oauth_state.created_by
        redirect_uri = oauth_state.redirect_uri
        if not owner_user_id:
            return RedirectResponse(
                _post_auth_redirect(
                    provider,
                    ok=False,
                    business_profile_id=business_profile_id,
                    error="invalid_state_owner",
                    redirect_uri=redirect_uri,
                )
            )
    except Exception as exc:
        return RedirectResponse(_post_auth_redirect(provider, ok=False, error=str(exc)))

    try:
        await _ensure_slot_available(
            db,
            business_profile_id=business_profile_id,
            provider=provider,
        )
        if provider == "attio":
            token_payload = await exchange_code_for_tokens(
                code=code,
                redirect_uri=_callback_url(provider),
            )
            access_token = str(token_payload.get("access_token") or "").strip()
            introspection = await introspect_access_token(access_token=access_token)
            (
                scopes,
                workspace_id,
                workspace_name,
                account_id,
                account_name,
                access_token_expires_at,
                metadata,
            ) = _attio_connection_metadata(token_payload=token_payload, introspection=introspection)
            secret_payload = _attio_secret_payload(
                token_payload=token_payload,
                introspection=introspection,
            )
            refresh_token_expires_at = None
            is_livemode = None
        else:
            token_payload = await exchange_stripe_code_for_tokens(code=code)
            access_token = str(token_payload.get("access_token") or "").strip()
            account_payload = await retrieve_connected_account(access_token=access_token)
            scopes, account_id, account_name, is_livemode, metadata = _stripe_connection_metadata(
                token_payload=token_payload,
                account_payload=account_payload,
            )
            workspace_id = None
            workspace_name = None
            access_token_expires_at = None
            refresh_token_expires_at = None
            secret_payload = _stripe_secret_payload(
                token_payload=token_payload,
                account_payload=account_payload,
            )

        connection = await _get_reusable_connection(
            db,
            business_profile_id=business_profile_id,
            provider=provider,
        )
        if (
            connection is not None
            and connection.status != ConnectionStatus.DISCONNECTED.value
            and connection.secret_name
        ):
            secret_ref = update_secret(
                secret_name=connection.secret_name,
                payload=secret_payload,
                description=f"Business-scoped OAuth credentials for {provider} ({business_profile_id})",
            )
        else:
            secret_ref = put_secret(
                provider=provider,
                business_profile_id=business_profile_id,
                payload=secret_payload,
            )

        now = datetime.utcnow()
        if connection is None:
            connection = FinanceOAuthConnection(
                business_profile_id=business_profile_id,
                provider=provider,
                connected_at=now,
                created_at=now,
            )
            db.add(connection)
        elif connection.status == ConnectionStatus.DISCONNECTED.value or connection.connected_at is None:
            connection.connected_at = now

        connection.status = ConnectionStatus.ACTIVE.value
        connection.enabled = True
        connection.owner_user_id = owner_user_id
        connection.scopes = scopes
        connection.external_account_id = account_id
        connection.external_account_name = account_name
        connection.external_workspace_id = workspace_id
        connection.external_workspace_name = workspace_name
        connection.is_livemode = is_livemode
        connection.secret_name = secret_ref.name
        connection.secret_arn = secret_ref.arn
        connection.access_token_expires_at = access_token_expires_at
        connection.refresh_token_expires_at = refresh_token_expires_at
        connection.last_validated_at = now
        connection.last_error = None
        connection.metadata_json = metadata
        connection.disconnected_at = None

        await db.commit()
    except AttioOAuthError as exc:
        logger.warning("Attio OAuth callback failed: %s", exc.message)
        return RedirectResponse(
            _post_auth_redirect(
                provider,
                ok=False,
                business_profile_id=business_profile_id,
                error=exc.message,
                redirect_uri=redirect_uri,
            )
        )
    except StripeConnectOAuthError as exc:
        logger.warning("Stripe Connect OAuth callback failed: %s", exc.message)
        return RedirectResponse(
            _post_auth_redirect(
                provider,
                ok=False,
                business_profile_id=business_profile_id,
                error=exc.message,
                redirect_uri=redirect_uri,
            )
        )
    except Exception as exc:
        logger.exception("Unexpected finance OAuth callback failure for %s", provider)
        return RedirectResponse(
            _post_auth_redirect(
                provider,
                ok=False,
                business_profile_id=business_profile_id,
                error=str(exc),
                redirect_uri=redirect_uri,
            )
        )

    return RedirectResponse(
        _post_auth_redirect(
            provider,
            ok=True,
            business_profile_id=business_profile_id,
            redirect_uri=redirect_uri,
        )
    )


@router.delete("/{business_profile_id}/connections/{provider}", response_model=FinanceOAuthConnectionOut)
async def disconnect_finance_oauth_connection(
    business_profile_id: UUID,
    provider: Provider,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> FinanceOAuthConnectionOut:
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context=f"finance oauth disconnect for {provider}",
    )
    await check_business_owner_access(db, resolved_business_profile_id, current_user["id"])

    connection = await _get_active_connection(
        db,
        business_profile_id=resolved_business_profile_id,
        provider=provider,
    )
    if connection is None:
        raise HTTPException(status_code=404, detail="Connection not found")

    if provider == "attio" and connection.secret_name:
        try:
            secret_payload = get_secret_payload(secret_name=connection.secret_name)
            access_token = str(secret_payload.get("access_token") or "").strip()
            if access_token:
                await revoke_access_token(access_token=access_token)
        except AttioOAuthError as exc:
            logger.warning("Attio revoke failed during disconnect: %s", exc.message)
        except Exception:
            logger.exception("Unexpected error revoking Attio token during disconnect")
    elif provider == "stripe":
        try:
            connected_account_id = str(connection.external_account_id or "").strip()
            if not connected_account_id and connection.secret_name:
                secret_payload = get_secret_payload(secret_name=connection.secret_name)
                connected_account_id = str(secret_payload.get("stripe_user_id") or "").strip()
            if connected_account_id:
                await deauthorize_connected_account(connected_account_id=connected_account_id)
        except StripeConnectOAuthError as exc:
            logger.warning("Stripe deauthorize failed during disconnect: %s", exc.message)
        except Exception:
            logger.exception("Unexpected error deauthorizing Stripe Connect during disconnect")

    if connection.secret_name:
        try:
            delete_secret(
                secret_name=connection.secret_name,
                force_delete_without_recovery=True,
            )
        except Exception:
            logger.exception("Failed to schedule deletion for business OAuth secret %s", connection.secret_name)

    connection.status = ConnectionStatus.DISCONNECTED.value
    connection.enabled = False
    connection.last_error = None
    connection.disconnected_at = datetime.utcnow()
    await db.commit()
    await db.refresh(connection)
    return _as_connection_out(connection)
