from __future__ import annotations

import base64
import json
import logging
import os
import re
from datetime import datetime, timezone
from email.message import EmailMessage
from functools import lru_cache
from html import escape as html_escape
from typing import Any, Mapping, Optional
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.secrets_loader import preload_secrets_into_env
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.services.grid_to_xlsx import (
    _extract_columns,
    _extract_record_rows,
    _extract_sheet_rows,
    grid_artifact_to_xlsx,
    parse_grid_artifact_payload,
)
from app.services.integration_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

GOOGLE_WORKSPACE_PROVIDER = "google_workspace"
_google_oauth_secrets_retry_attempted = False

GOOGLE_WORKSPACE_REQUIRED_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.file",
)
GOOGLE_WORKSPACE_DOC_EXPORT_SCOPES: tuple[str, ...] = ()
GOOGLE_SCOPE_IMPLICATIONS: dict[str, tuple[str, ...]] = {
    "https://www.googleapis.com/auth/gmail.readonly": (
        "https://mail.google.com/",
    ),
    "https://www.googleapis.com/auth/gmail.send": (
        "https://mail.google.com/",
    ),
    "https://www.googleapis.com/auth/calendar.events": (
        "https://www.googleapis.com/auth/calendar",
    ),
    "https://www.googleapis.com/auth/drive.file": (
        "https://www.googleapis.com/auth/drive",
    ),
}


class GoogleWorkspaceError(Exception):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class GoogleWorkspaceScopeError(GoogleWorkspaceError):
    """Raised when Google rejects a call with insufficient_scope / 403.

    Carries `missing_scopes` so the API layer can return a structured
    needs_reconnect payload to the client without re-fetching status.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 409,
        missing_scopes: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.missing_scopes: list[str] = list(missing_scopes or [])


@lru_cache(maxsize=1)
def _iana_timezone_lookup() -> dict[str, str]:
    from zoneinfo import available_timezones

    return {name.lower(): name for name in available_timezones()}


def _normalize_google_calendar_timezone(timezone_name: str | None) -> str | None:
    timezone_value = str(timezone_name or "").strip()
    if not timezone_value:
        return None
    canonical = _iana_timezone_lookup().get(timezone_value.lower())
    if canonical:
        return canonical
    try:
        return ZoneInfo(timezone_value).key
    except ZoneInfoNotFoundError:
        raise GoogleWorkspaceError(
            "Timezone must be a valid IANA timezone, for example Europe/London.",
            status_code=422,
        )


def _normalize_google_calendar_datetime(
    value: str,
    *,
    field_name: str,
    timezone_name: str | None,
) -> str:
    text = str(value or "").strip()
    if not text:
        raise GoogleWorkspaceError(
            f"{field_name} is required to create a calendar event.",
            status_code=422,
        )
    if "T" not in text and " " not in text:
        raise GoogleWorkspaceError(
            f"{field_name} must be an ISO datetime, for example 2026-04-22T17:00:00+01:00.",
            status_code=422,
        )
    parse_text = f"{text[:-1]}+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(parse_text)
    except ValueError as exc:
        raise GoogleWorkspaceError(
            f"{field_name} must be an ISO datetime, for example 2026-04-22T17:00:00+01:00.",
            status_code=422,
        ) from exc
    if parsed.tzinfo is None and not timezone_name:
        raise GoogleWorkspaceError(
            f"{field_name} must include a timezone offset or the event timezone must be set.",
            status_code=422,
        )
    return parsed.isoformat(timespec="seconds")


def normalize_google_calendar_event_args(raw_args: Mapping[str, Any] | None) -> dict[str, Any]:
    args = dict(raw_args or {})
    timezone_value: str | None = None
    if args.get("timezone"):
        try:
            timezone_value = _normalize_google_calendar_timezone(str(args.get("timezone") or ""))
        except GoogleWorkspaceError:
            timezone_value = None
        if timezone_value:
            args["timezone"] = timezone_value
    for field_name in ("start", "end"):
        if not args.get(field_name):
            continue
        try:
            args[field_name] = _normalize_google_calendar_datetime(
                str(args[field_name]),
                field_name=field_name.title(),
                timezone_name=timezone_value,
            )
        except GoogleWorkspaceError:
            pass
    return args


def google_oauth_client_id() -> str:
    return _config_value("GOOGLE_OAUTH_CLIENT_ID", "GMAIL_CLIENT_ID")


def google_oauth_client_secret() -> str:
    return _config_value("GOOGLE_OAUTH_CLIENT_SECRET", "GMAIL_CLIENT_SECRET")


def _config_value(*names: str) -> str:
    value = _read_config_value(*names)
    if value:
        return value

    _retry_google_oauth_secret_preload()
    return _read_env_value(*names)


def _read_config_value(*names: str) -> str:
    for name in names:
        value = getattr(settings, name, None)
        if value:
            return str(value).strip()
    return ""


def _read_env_value(*names: str) -> str:
    for name in names:
        env_value = os.getenv(name, "")
        if env_value:
            return str(env_value).strip()
    return ""


def _retry_google_oauth_secret_preload() -> None:
    global _google_oauth_secrets_retry_attempted
    if _google_oauth_secrets_retry_attempted:
        return
    use_aws_secrets_manager = bool(getattr(settings, "USE_AWS_SECRETS_MANAGER", False))
    if not use_aws_secrets_manager:
        use_aws_secrets_manager = os.getenv("USE_AWS_SECRETS_MANAGER", "").strip().lower() in {"1", "true", "yes", "on"}
    if not use_aws_secrets_manager:
        return
    _google_oauth_secrets_retry_attempted = True
    try:
        preload_secrets_into_env()
    except Exception:  # pragma: no cover - defensive retry path
        logger.exception("Google Workspace secret preload retry failed")


def google_capability_scopes() -> list[str]:
    """Return the required capability scopes for Google Workspace.

    `GOOGLE_WORKSPACE_REQUIRED_SCOPES` is the non-negotiable baseline — the
    env var `GOOGLE_OAUTH_SCOPES` may *extend* the set (e.g. opt-in to broader
    permissions) but never shrink below the required core. Previously the env
    var fully overrode the hardcoded tuple, which silently dropped newly added
    scopes (like `drive.file`) in environments whose env var pre-dated the
    change — the resulting token would 403 on Drive uploads and `missing_scopes`
    would falsely report an empty diff.
    """
    raw = str(settings.GOOGLE_OAUTH_SCOPES or "").strip()
    required = list(GOOGLE_WORKSPACE_REQUIRED_SCOPES)
    if not raw:
        return required
    env_parts = [part.strip() for part in re.split(r"[\s,]+", raw) if part.strip()]
    # Union (preserving order: required first, then any extra env entries).
    seen: set[str] = set(required)
    merged = list(required)
    for scope in env_parts:
        if scope not in seen:
            merged.append(scope)
            seen.add(scope)
    return merged


def google_oauth_scopes() -> list[str]:
    parts = list(google_capability_scopes())
    for scope in GOOGLE_WORKSPACE_DOC_EXPORT_SCOPES:
        if scope not in parts:
            parts.append(scope)
    return parts


def google_redirect_uri() -> str:
    configured = str(settings.GOOGLE_OAUTH_REDIRECT_URI or "").strip()
    if configured:
        return configured
    backend_origin = (str(getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000")).rstrip("/")
    return f"{backend_origin}/api/v1/engineering-oauth/callback/{GOOGLE_WORKSPACE_PROVIDER}"


def google_oauth_ready() -> bool:
    return bool(google_oauth_client_id() and google_oauth_client_secret())


def build_google_authorize_url(*, state: str, redirect_uri: Optional[str] = None) -> str:
    if not google_oauth_ready():
        raise GoogleWorkspaceError("Google OAuth client is not configured.", status_code=400)
    query = {
        "client_id": google_oauth_client_id(),
        "redirect_uri": redirect_uri or google_redirect_uri(),
        "response_type": "code",
        "state": state,
        "scope": " ".join(google_oauth_scopes()),
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(query)}"


async def exchange_google_code_for_tokens(*, code: str, redirect_uri: Optional[str] = None) -> dict[str, Any]:
    if not google_oauth_ready():
        raise GoogleWorkspaceError("Google OAuth client is not configured.", status_code=400)
    data = {
        "client_id": google_oauth_client_id(),
        "client_secret": google_oauth_client_secret(),
        "code": code,
        "redirect_uri": redirect_uri or google_redirect_uri(),
        "grant_type": "authorization_code",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://oauth2.googleapis.com/token",
            data=data,
            headers={"Accept": "application/json"},
        )
    _raise_for_google_error(response, default_status=502, default_message="Google token exchange failed.")
    return response.json()


async def refresh_google_access_token(refresh_token: str) -> dict[str, Any]:
    if not refresh_token:
        raise GoogleWorkspaceError("Google Workspace is not connected for this profile.", status_code=409)
    if not google_oauth_ready():
        raise GoogleWorkspaceError("Google OAuth client is not configured.", status_code=400)
    data = {
        "client_id": google_oauth_client_id(),
        "client_secret": google_oauth_client_secret(),
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://oauth2.googleapis.com/token",
            data=data,
            headers={"Accept": "application/json"},
        )
    _raise_for_google_error(
        response,
        default_status=409,
        default_message="Google Workspace authorization is invalid. Reconnect the integration and try again.",
    )
    return response.json()


async def revoke_google_token(token: str) -> None:
    if not token:
        return
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            "https://oauth2.googleapis.com/revoke",
            data={"token": token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if response.status_code not in {200, 400}:
        _raise_for_google_error(response, default_status=502, default_message="Google revoke failed.")


async def get_google_workspace_config(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
) -> Optional[EngineeringIntegrationConfig]:
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == GOOGLE_WORKSPACE_PROVIDER,
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
        )
    )
    return result.scalar_one_or_none()


async def get_or_create_google_workspace_config(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    created_by: Optional[UUID] = None,
) -> EngineeringIntegrationConfig:
    existing = await get_google_workspace_config(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    if existing is not None:
        return existing
    row = EngineeringIntegrationConfig(
        business_profile_id=business_profile_id,
        provider=GOOGLE_WORKSPACE_PROVIDER,
        enabled=False,
        auth_type="oauth",
        token_encrypted=None,
        config={},
        owner_user_id=owner_user_id,
        created_by=created_by,
    )
    db.add(row)
    await db.flush()
    return row


def granted_google_scopes(row: EngineeringIntegrationConfig | None) -> list[str]:
    if row is None:
        return []
    config = dict(row.config) if isinstance(row.config, dict) else {}
    oauth = dict(config.get("oauth")) if isinstance(config.get("oauth"), dict) else {}
    raw_scope = oauth.get("scope")
    if isinstance(raw_scope, list):
        return [str(item).strip() for item in raw_scope if str(item).strip()]
    if isinstance(raw_scope, str):
        return [scope.strip() for scope in re.split(r"[\s,]+", raw_scope) if scope.strip()]
    return []


def google_scope_metadata_available(row: EngineeringIntegrationConfig | None) -> bool:
    if row is None:
        return False
    config = row.config if isinstance(getattr(row, "config", None), dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
    if granted_google_scopes(row):
        return True
    for key in ("connected_email", "connected_at", "history_id", "token_type"):
        if str(oauth.get(key) or "").strip():
            return True
    return False


def google_connected_email(row: EngineeringIntegrationConfig | None) -> str | None:
    if row is None:
        return None
    config = dict(row.config) if isinstance(row.config, dict) else {}
    oauth = dict(config.get("oauth")) if isinstance(config.get("oauth"), dict) else {}
    value = str(oauth.get("connected_email") or "").strip()
    return value or None


def google_missing_scopes(row: EngineeringIntegrationConfig | None) -> list[str]:
    granted = set(granted_google_scopes(row))
    return [scope for scope in google_capability_scopes() if not _google_scope_satisfied(granted, scope)]


def google_missing_doc_export_scopes(row: EngineeringIntegrationConfig | None) -> list[str]:
    granted = set(granted_google_scopes(row))
    return [scope for scope in GOOGLE_WORKSPACE_DOC_EXPORT_SCOPES if not _google_scope_satisfied(granted, scope)]


def google_workspace_status_payload(row: EngineeringIntegrationConfig | None) -> dict[str, Any]:
    config = row.config if isinstance(getattr(row, "config", None), dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
    connected = bool(row and row.enabled and row.token_encrypted)
    scope_metadata_available = google_scope_metadata_available(row)
    missing_scopes = google_missing_scopes(row) if scope_metadata_available else []
    docs_export_missing_scopes = google_missing_doc_export_scopes(row) if scope_metadata_available else []
    ready = connected and scope_metadata_available and not missing_scopes
    docs_export_ready = ready and not docs_export_missing_scopes
    status = "ready" if ready else ("needs_reconnect" if connected and (missing_scopes or not scope_metadata_available) else "not_connected")
    return {
        "connected": connected,
        "ready": ready,
        "docs_export_ready": docs_export_ready,
        "status": status,
        "enabled": bool(getattr(row, "enabled", False)) if row else False,
        "has_refresh_token": bool(getattr(row, "token_encrypted", None)),
        "connection_scope": "user",
        "connected_email": google_connected_email(row),
        "scope_metadata_available": scope_metadata_available,
        "scopes": granted_google_scopes(row),
        "missing_scopes": missing_scopes,
        "docs_export_missing_scopes": docs_export_missing_scopes,
        "connected_at": oauth.get("connected_at"),
        "provider": GOOGLE_WORKSPACE_PROVIDER,
    }


async def store_google_workspace_oauth(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    token_payload: dict[str, Any],
) -> EngineeringIntegrationConfig:
    row = await get_or_create_google_workspace_config(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
        created_by=owner_user_id,
    )
    existing_refresh_token = decrypt_secret(row.token_encrypted) if row.token_encrypted else ""
    refresh_token = str(token_payload.get("refresh_token") or existing_refresh_token or "").strip()
    if not refresh_token:
        raise GoogleWorkspaceError(
            "Google did not return a refresh token. Reconnect with offline access enabled.",
            status_code=502,
        )

    profile = await fetch_gmail_profile_from_access_token(str(token_payload.get("access_token") or "").strip())
    row.enabled = True
    row.auth_type = "oauth"
    row.token_encrypted = encrypt_secret(refresh_token).value
    config = dict(row.config) if isinstance(row.config, dict) else {}
    oauth = dict(config.get("oauth")) if isinstance(config.get("oauth"), dict) else {}
    oauth.update(
        {
            "provider": GOOGLE_WORKSPACE_PROVIDER,
            "connected_at": datetime.now(timezone.utc).isoformat(),
            "connected_email": profile.get("emailAddress"),
            "history_id": profile.get("historyId"),
            "scope": str(token_payload.get("scope") or oauth.get("scope") or "").strip(),
            "token_type": str(token_payload.get("token_type") or oauth.get("token_type") or "").strip() or "Bearer",
        }
    )
    config["oauth"] = oauth
    row.config = config
    row.last_error = None
    row.last_validated_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    return row


async def ensure_google_workspace_access_token(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
) -> tuple[str, EngineeringIntegrationConfig]:
    row = await get_google_workspace_config(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    if row is None or not row.enabled or not row.token_encrypted:
        raise GoogleWorkspaceError(
            "Google Workspace is not connected for this workspace. Connect the integration first.",
            status_code=409,
        )
    refresh_token = decrypt_secret(row.token_encrypted)
    token_payload = await refresh_google_access_token(refresh_token)
    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise GoogleWorkspaceError(
            "Google Workspace authorization could not be refreshed. Reconnect the integration and try again.",
            status_code=409,
        )
    row = await backfill_google_workspace_oauth_metadata(
        db,
        row=row,
        access_token=access_token,
        token_payload=token_payload,
    )
    return access_token, row


async def fetch_gmail_profile_from_access_token(access_token: str) -> dict[str, Any]:
    if not access_token:
        raise GoogleWorkspaceError("Missing Google access token.", status_code=502)
    response = await _google_api_request(
        "GET",
        "https://gmail.googleapis.com/gmail/v1/users/me/profile",
        access_token=access_token,
    )
    return response


async def fetch_google_access_token_scopes(access_token: str) -> list[str]:
    if not access_token:
        return []
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                "https://www.googleapis.com/oauth2/v3/tokeninfo",
                params={"access_token": access_token},
                headers={"Accept": "application/json"},
            )
    except Exception:
        logger.exception("Failed to fetch Google tokeninfo for scope backfill")
        return []
    if response.status_code >= 400:
        logger.warning("Google tokeninfo scope backfill failed status=%s body=%s", response.status_code, response.text[:300])
        return []
    payload = response.json() if response.content else {}
    raw_scope = str(payload.get("scope") or "").strip() if isinstance(payload, dict) else ""
    return [scope.strip() for scope in re.split(r"[\s,]+", raw_scope) if scope.strip()]


async def backfill_google_workspace_oauth_metadata(
    db: AsyncSession,
    *,
    row: EngineeringIntegrationConfig,
    access_token: str,
    token_payload: dict[str, Any] | None = None,
) -> EngineeringIntegrationConfig:
    config = dict(row.config) if isinstance(row.config, dict) else {}
    oauth = dict(config.get("oauth")) if isinstance(config.get("oauth"), dict) else {}
    has_scopes = bool(granted_google_scopes(row))
    has_email = bool(str(oauth.get("connected_email") or "").strip())
    needs_metadata = not has_scopes or not has_email
    if not needs_metadata:
        return row

    changed = False
    scopes = [scope.strip() for scope in re.split(r"[\s,]+", str((token_payload or {}).get("scope") or "").strip()) if scope.strip()]
    if not scopes and not has_scopes:
        scopes = await fetch_google_access_token_scopes(access_token)
    if scopes:
        normalized_scope = " ".join(scopes)
        if str(oauth.get("scope") or "").strip() != normalized_scope:
            oauth["scope"] = normalized_scope
            changed = True

    if not has_email:
        try:
            profile = await fetch_gmail_profile_from_access_token(access_token)
        except GoogleWorkspaceError:
            profile = {}
        email_address = str(profile.get("emailAddress") or "").strip() if isinstance(profile, dict) else ""
        history_id = str(profile.get("historyId") or "").strip() if isinstance(profile, dict) else ""
        if email_address and str(oauth.get("connected_email") or "").strip() != email_address:
            oauth["connected_email"] = email_address
            changed = True
        if history_id and str(oauth.get("history_id") or "").strip() != history_id:
            oauth["history_id"] = history_id
            changed = True

    if not str(oauth.get("connected_at") or "").strip():
        oauth["connected_at"] = datetime.now(timezone.utc).isoformat()
        changed = True
    if not str(oauth.get("token_type") or "").strip():
        token_type = str((token_payload or {}).get("token_type") or "").strip() or "Bearer"
        oauth["token_type"] = token_type
        changed = True

    if not changed:
        return row

    config["oauth"] = oauth
    row.config = config
    row.updated_at = datetime.utcnow()
    await db.flush()
    return row


async def search_google_emails(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    query: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    params: dict[str, Any] = {
        "maxResults": max(1, min(int(limit or 10), 25)),
        "includeSpamTrash": False,
    }
    if str(query or "").strip():
        params["q"] = str(query).strip()
    listing = await _google_api_request(
        "GET",
        "https://gmail.googleapis.com/gmail/v1/users/me/messages",
        access_token=access_token,
        params=params,
    )
    messages = listing.get("messages") if isinstance(listing, dict) else []
    if not isinstance(messages, list) or not messages:
        return []

    results: list[dict[str, Any]] = []
    for message in messages[: params["maxResults"]]:
        message_id = str((message or {}).get("id") or "").strip()
        if not message_id:
            continue
        detail = await _google_api_request(
            "GET",
            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{message_id}",
            access_token=access_token,
            params={
                "format": "metadata",
                "metadataHeaders": ["From", "To", "Subject", "Date"],
            },
        )
        payload = detail.get("payload") if isinstance(detail, dict) else {}
        headers = payload.get("headers") if isinstance(payload, dict) else []
        header_map = {
            str(item.get("name") or "").strip().lower(): str(item.get("value") or "").strip()
            for item in headers or []
            if isinstance(item, dict)
        }
        results.append(
            {
                "id": message_id,
                "threadId": detail.get("threadId"),
                "snippet": detail.get("snippet"),
                "internalDate": detail.get("internalDate"),
                "subject": header_map.get("subject"),
                "from": header_map.get("from"),
                "to": header_map.get("to"),
                "date": header_map.get("date"),
            }
        )
    return results


async def send_google_email(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    to_emails: list[str],
    cc: Optional[list[str]] = None,
    bcc: Optional[list[str]] = None,
    subject: str,
    text_body: str,
    html_body: str | None = None,
    attachments: Optional[list[dict[str, str]]] = None,
) -> dict[str, Any]:
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )

    message = EmailMessage()
    to_header = ", ".join(str(item).strip() for item in to_emails if str(item).strip())
    if not to_header:
        raise GoogleWorkspaceError("At least one recipient email is required.", status_code=422)
    message["To"] = to_header
    if cc:
        message["Cc"] = ", ".join(str(item).strip() for item in cc if str(item).strip())
    if bcc:
        message["Bcc"] = ", ".join(str(item).strip() for item in bcc if str(item).strip())
    message["Subject"] = str(subject or "").strip()
    message.set_content(str(text_body or "").strip() or str(subject or "").strip())
    if str(html_body or "").strip():
        message.add_alternative(str(html_body).strip(), subtype="html")

    for attachment in attachments or []:
        filename = str((attachment or {}).get("filename") or "attachment").strip() or "attachment"
        content_type = str((attachment or {}).get("content_type") or "application/octet-stream").strip()
        content_base64 = str((attachment or {}).get("content_base64") or "").strip()
        if not content_base64:
            continue
        try:
            decoded = base64.b64decode(content_base64)
        except Exception as exc:
            raise GoogleWorkspaceError(f"Invalid attachment payload for {filename}: {exc}", status_code=422) from exc
        maintype, subtype = (content_type.split("/", 1) + ["octet-stream"])[:2]
        message.add_attachment(decoded, maintype=maintype, subtype=subtype, filename=filename)

    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    response = await _google_api_request(
        "POST",
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        access_token=access_token,
        json_body={"raw": raw_message},
    )
    return {
        "id": response.get("id"),
        "threadId": response.get("threadId"),
        "labelIds": response.get("labelIds") or [],
    }


async def list_google_calendar_events(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    query: str | None = None,
    time_min: str | None = None,
    time_max: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    params: dict[str, Any] = {
        "maxResults": max(1, min(int(limit or 10), 25)),
        "singleEvents": True,
    }
    if str(query or "").strip():
        params["q"] = str(query).strip()
    if str(time_min or "").strip():
        params["timeMin"] = str(time_min).strip()
        params["orderBy"] = "startTime"
    if str(time_max or "").strip():
        params["timeMax"] = str(time_max).strip()
    response = await _google_api_request(
        "GET",
        "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        access_token=access_token,
        params=params,
    )
    items = response.get("items") if isinstance(response, dict) else []
    if not isinstance(items, list):
        return []
    return [
        {
            "id": str(item.get("id") or "").strip(),
            "status": item.get("status"),
            "htmlLink": item.get("htmlLink"),
            "summary": item.get("summary"),
            "description": item.get("description"),
            "location": item.get("location"),
            "start": (item.get("start") or {}),
            "end": (item.get("end") or {}),
            "attendees": item.get("attendees") or [],
        }
        for item in items
        if isinstance(item, dict)
    ]


async def create_google_calendar_event(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    title: str,
    start: str,
    end: str,
    timezone_name: str | None = None,
    description: str | None = None,
    location: str | None = None,
    attendees: Optional[list[str]] = None,
) -> dict[str, Any]:
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    timezone_value = _normalize_google_calendar_timezone(timezone_name)
    start_value = _normalize_google_calendar_datetime(
        start,
        field_name="Start",
        timezone_name=timezone_value,
    )
    end_value = _normalize_google_calendar_datetime(
        end,
        field_name="End",
        timezone_name=timezone_value,
    )

    payload: dict[str, Any] = {
        "summary": str(title or "").strip(),
        "start": {
            "dateTime": start_value,
        },
        "end": {
            "dateTime": end_value,
        },
    }
    if timezone_value:
        payload["start"]["timeZone"] = timezone_value
        payload["end"]["timeZone"] = timezone_value
    if str(description or "").strip():
        payload["description"] = str(description).strip()
    if str(location or "").strip():
        payload["location"] = str(location).strip()
    clean_attendees = [str(item).strip() for item in (attendees or []) if str(item).strip()]
    if clean_attendees:
        payload["attendees"] = [{"email": item} for item in clean_attendees]

    response = await _google_api_request(
        "POST",
        "https://www.googleapis.com/calendar/v3/calendars/primary/events",
        access_token=access_token,
        json_body=payload,
    )
    return {
        "id": response.get("id"),
        "htmlLink": response.get("htmlLink"),
        "status": response.get("status"),
        "summary": response.get("summary"),
        "start": response.get("start"),
        "end": response.get("end"),
    }


async def publish_grid_artifact_to_google_sheet(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    artifact_title: str,
    artifact_content: str,
) -> dict[str, Any]:
    access_token, row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    filename, workbook_bytes = grid_artifact_to_xlsx(artifact_content, artifact_title)
    try:
        spreadsheet = await _google_drive_multipart_upload(
            access_token=access_token,
            metadata={
                "name": str(artifact_title or "Stimulir export").strip() or "Stimulir export",
                "mimeType": "application/vnd.google-apps.spreadsheet",
            },
            filename=filename,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_bytes=workbook_bytes,
        )
    except GoogleWorkspaceScopeError as exc:
        exc.missing_scopes = google_missing_scopes(row) or [
            "https://www.googleapis.com/auth/drive.file"
        ]
        raise
    spreadsheet_id = str(spreadsheet.get("id") or spreadsheet.get("spreadsheetId") or "").strip()
    if not spreadsheet_id:
        raise GoogleWorkspaceError("Google Sheets did not return a spreadsheet id.", status_code=502)
    sheets = _grid_artifact_to_sheet_payloads(artifact_content, artifact_title)

    return {
        "spreadsheet_id": spreadsheet_id,
        "url": str(spreadsheet.get("webViewLink") or spreadsheet.get("spreadsheetUrl") or f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"),
        "sheet_count": len(sheets),
    }


async def publish_document_artifact_to_google_doc(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
    artifact_title: str,
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_text: str | None = None,
    artifact_rendered_html: str | None = None,
) -> dict[str, Any]:
    access_token, row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    html_source = _artifact_html_for_google_doc_import(
        artifact_title=artifact_title,
        artifact_type=artifact_type,
        artifact_content=artifact_content,
        artifact_rendered_text=artifact_rendered_text,
        artifact_rendered_html=artifact_rendered_html,
    )
    try:
        document = await _google_drive_multipart_upload(
            access_token=access_token,
            metadata={
                "name": str(artifact_title or "Stimulir export").strip() or "Stimulir export",
                "mimeType": "application/vnd.google-apps.document",
            },
            filename="artifact.html",
            content_type="text/html",
            file_bytes=html_source.encode("utf-8"),
        )
    except GoogleWorkspaceScopeError as exc:
        exc.missing_scopes = google_missing_scopes(row) or [
            "https://www.googleapis.com/auth/drive.file"
        ]
        raise
    document_id = str(document.get("id") or "").strip()
    if not document_id:
        raise GoogleWorkspaceError("Google Docs did not return a document id.", status_code=502)

    return {
        "document_id": document_id,
        "url": str(document.get("webViewLink") or f"https://docs.google.com/document/d/{document_id}/edit"),
    }


async def _google_api_request(
    method: str,
    url: str,
    *,
    access_token: str,
    params: Optional[dict[str, Any]] = None,
    json_body: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
    if json_body is not None:
        headers["Content-Type"] = "application/json"
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.request(
            method,
            url,
            headers=headers,
            params=params,
            json=json_body,
        )
    _raise_for_google_error(response)
    if response.status_code == 204:
        return {}
    if not response.content:
        return {}
    return response.json()


def _raise_for_google_error(
    response: httpx.Response,
    *,
    default_status: int = 502,
    default_message: str = "Google Workspace request failed.",
) -> None:
    if response.status_code < 400:
        return
    message = default_message
    error_obj: Any = None
    try:
        payload = response.json()
        error_obj = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error_obj, dict):
            extracted = str(error_obj.get("message") or "").strip()
            if extracted:
                message = extracted
        elif isinstance(error_obj, str) and error_obj.strip():
            message = error_obj.strip()
    except Exception:
        body = (response.text or "").strip()
        if body:
            message = body[:500]
    if response.status_code in (401, 403) and _is_google_scope_error(response, error_obj):
        raise GoogleWorkspaceScopeError(
            message or "Google Workspace token is missing required scopes — please reconnect.",
            status_code=409,
        )
    raise GoogleWorkspaceError(message, status_code=response.status_code or default_status)


def _is_google_scope_error(response: httpx.Response, error_obj: Any) -> bool:
    """Detect Drive/Docs/Sheets responses that indicate the granted token lacks a required scope."""
    auth_header = response.headers.get("WWW-Authenticate", "")
    if "insufficient_scope" in auth_header.lower():
        return True
    if isinstance(error_obj, dict):
        status_value = str(error_obj.get("status") or "").upper()
        if status_value == "PERMISSION_DENIED":
            return True
        for detail in error_obj.get("details") or []:
            if not isinstance(detail, dict):
                continue
            reason = str(detail.get("reason") or "").lower()
            if reason in {"insufficientpermissions", "insufficient_scope"}:
                return True
        for err in error_obj.get("errors") or []:
            if isinstance(err, dict) and str(err.get("reason") or "").lower() in {
                "insufficientpermissions",
                "insufficient_scope",
            }:
                return True
        message = str(error_obj.get("message") or "").lower()
        if "insufficient" in message and "scope" in message:
            return True
    return False


def _google_scope_satisfied(granted: set[str], required: str) -> bool:
    if required in granted:
        return True
    for implied_scope in GOOGLE_SCOPE_IMPLICATIONS.get(required, ()):
        if implied_scope in granted:
            return True
    return False


async def _google_drive_multipart_upload(
    *,
    access_token: str,
    metadata: dict[str, Any],
    filename: str,
    content_type: str,
    file_bytes: bytes,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
    files = {
        "metadata": ("metadata.json", json.dumps(metadata), "application/json; charset=UTF-8"),
        "file": (filename, file_bytes, content_type),
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            "https://www.googleapis.com/upload/drive/v3/files",
            headers=headers,
            params={"uploadType": "multipart", "fields": "id,webViewLink,mimeType"},
            files=files,
        )
    _raise_for_google_error(response, default_message="Google Docs import failed.")
    if not response.content:
        return {}
    return response.json()


def _build_word_document_html(title: str, body_html: str) -> str:
    safe_title = html_escape(str(title or "Artifact"))
    return f"""<!DOCTYPE html>
<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word">
<head>
  <meta charset="utf-8" />
  <title>{safe_title}</title>
  <style>
    body {{ font-family: Georgia, 'Times New Roman', serif; color: #111827; margin: 28px; line-height: 1.45; }}
    h1,h2,h3,h4,h5,h6 {{ margin: 0 0 10px; }}
    p {{ margin: 0 0 10px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 12px 0; }}
    th, td {{ border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; vertical-align: top; }}
    code, pre {{ font-family: 'IBM Plex Mono', 'SFMono-Regular', Menlo, monospace; }}
    pre {{ white-space: pre-wrap; border: 1px solid #e5e7eb; padding: 10px; border-radius: 8px; }}
  </style>
</head>
<body>
  {body_html}
</body>
</html>"""


def _artifact_html_for_google_doc_import(
    *,
    artifact_title: str,
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_text: str | None = None,
    artifact_rendered_html: str | None = None,
) -> str:
    body_html = str(artifact_rendered_html or "").strip()
    if not body_html:
        text = _artifact_text_for_google_doc(
            artifact_type=artifact_type,
            artifact_content=artifact_content,
            artifact_rendered_text=artifact_rendered_text,
            artifact_rendered_html=artifact_rendered_html,
        )
        body_html = f"<pre>{html_escape(text)}</pre>" if text else "<p></p>"
    return _build_word_document_html(artifact_title, body_html)


def _escape_sheet_title(value: str) -> str:
    return str(value or "Sheet 1").replace("'", "''")


def _grid_artifact_to_sheet_payloads(artifact_content: str, artifact_title: str) -> list[dict[str, Any]]:
    raw = parse_grid_artifact_payload(artifact_content)
    if not isinstance(raw, dict):
        raise GoogleWorkspaceError("Spreadsheet artifact JSON is invalid.", status_code=422)

    model = raw.get("model") if isinstance(raw, dict) and isinstance(raw.get("model"), dict) else raw
    if not isinstance(model, dict):
        raise GoogleWorkspaceError("Spreadsheet artifact payload is missing a valid model.", status_code=422)

    kind = str(model.get("kind") or "record").strip().lower()
    if kind == "sheet":
        sheets = model.get("sheets") or model.get("tabs") or []
        if not isinstance(sheets, list) or not sheets:
            columns = _extract_columns(model)
            rows = _extract_sheet_rows(model, columns)
            return [
                {
                    "title": str(artifact_title or "Sheet 1").strip() or "Sheet 1",
                    "values": [_columns_to_headers(columns), *[_normalize_sheet_row(row) for row in rows]],
                }
            ]

        payloads: list[dict[str, Any]] = []
        for index, sheet in enumerate(sheets):
            if not isinstance(sheet, dict):
                continue
            columns = _extract_columns(sheet) or _extract_columns(model)
            rows = _extract_sheet_rows(sheet, columns)
            payloads.append(
                {
                    "title": str(sheet.get("name") or sheet.get("title") or f"Sheet {index + 1}").strip() or f"Sheet {index + 1}",
                    "values": [_columns_to_headers(columns), *[_normalize_sheet_row(row) for row in rows]],
                }
            )
        return payloads

    columns = _extract_columns(model)
    rows = _extract_record_rows(model, columns)
    return [
        {
            "title": str(artifact_title or "Sheet 1").strip() or "Sheet 1",
            "values": [_columns_to_headers(columns), *[_normalize_sheet_row(row) for row in rows]],
        }
    ]


def _columns_to_headers(columns: list[dict[str, Any]]) -> list[Any]:
    return [
        str(column.get("label") or column.get("header") or column.get("id") or f"Column {index + 1}")
        for index, column in enumerate(columns)
    ]


def _normalize_sheet_row(row: list[Any]) -> list[Any]:
    values: list[Any] = []
    for cell in row:
        if cell is None:
            values.append("")
        elif isinstance(cell, (int, float, bool)):
            values.append(cell)
        else:
            values.append(str(cell))
    return values


def _artifact_text_for_google_doc(
    *,
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_text: str | None = None,
    artifact_rendered_html: str | None = None,
) -> str:
    rendered_text = str(artifact_rendered_text or "").strip()
    if rendered_text:
        return rendered_text[:100000]

    rendered_html = str(artifact_rendered_html or "").strip()
    if rendered_html:
        return _strip_html(rendered_html)[:100000]

    raw_content = str(artifact_content or "").strip()
    if not raw_content:
        return ""

    normalized_type = str(artifact_type or "").strip().lower()
    if normalized_type == "text/html":
        return _strip_html(raw_content)[:100000]
    return raw_content[:100000]


def _strip_html(value: str) -> str:
    text = re.sub(r"<\s*br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote)\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    collapsed = re.sub(r"\n{3,}", "\n\n", text)
    return collapsed.strip()
