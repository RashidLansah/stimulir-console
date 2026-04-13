from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlencode
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.services.grid_to_xlsx import _extract_columns, _extract_record_rows, _extract_sheet_rows
from app.services.integration_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

GOOGLE_WORKSPACE_PROVIDER = "google_workspace"

GOOGLE_WORKSPACE_REQUIRED_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/documents.readonly",
)


class GoogleWorkspaceError(Exception):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def google_oauth_client_id() -> str:
    return str(settings.GOOGLE_OAUTH_CLIENT_ID or settings.GMAIL_CLIENT_ID or "").strip()


def google_oauth_client_secret() -> str:
    return str(settings.GOOGLE_OAUTH_CLIENT_SECRET or settings.GMAIL_CLIENT_SECRET or "").strip()


def google_oauth_scopes() -> list[str]:
    raw = str(settings.GOOGLE_OAUTH_SCOPES or "").strip()
    if not raw:
        return list(GOOGLE_WORKSPACE_REQUIRED_SCOPES)
    parts = [part.strip() for part in re.split(r"[\s,]+", raw) if part.strip()]
    return parts or list(GOOGLE_WORKSPACE_REQUIRED_SCOPES)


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
        "include_granted_scopes": "true",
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
    config = row.config if isinstance(row.config, dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
    raw_scope = oauth.get("scope")
    if isinstance(raw_scope, list):
        return [str(item).strip() for item in raw_scope if str(item).strip()]
    if isinstance(raw_scope, str):
        return [scope.strip() for scope in re.split(r"[\s,]+", raw_scope) if scope.strip()]
    return []


def google_connected_email(row: EngineeringIntegrationConfig | None) -> str | None:
    if row is None:
        return None
    config = row.config if isinstance(row.config, dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
    value = str(oauth.get("connected_email") or "").strip()
    return value or None


def google_missing_scopes(row: EngineeringIntegrationConfig | None) -> list[str]:
    granted = set(granted_google_scopes(row))
    return [scope for scope in google_oauth_scopes() if scope not in granted]


def google_workspace_status_payload(row: EngineeringIntegrationConfig | None) -> dict[str, Any]:
    config = row.config if isinstance(getattr(row, "config", None), dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
    connected = bool(row and row.enabled and row.token_encrypted)
    return {
        "connected": connected,
        "enabled": bool(getattr(row, "enabled", False)) if row else False,
        "has_refresh_token": bool(getattr(row, "token_encrypted", None)),
        "connected_email": google_connected_email(row),
        "scopes": granted_google_scopes(row),
        "missing_scopes": google_missing_scopes(row),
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
    config = row.config if isinstance(row.config, dict) else {}
    oauth = config.get("oauth") if isinstance(config.get("oauth"), dict) else {}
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
    payload: dict[str, Any] = {
        "summary": str(title or "").strip(),
        "start": {
            "dateTime": str(start or "").strip(),
        },
        "end": {
            "dateTime": str(end or "").strip(),
        },
    }
    timezone_value = str(timezone_name or "").strip()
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
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    sheets = _grid_artifact_to_sheet_payloads(artifact_content, artifact_title)
    if not sheets:
        raise GoogleWorkspaceError("This artifact does not contain spreadsheet data that can be exported.", status_code=422)

    create_payload: dict[str, Any] = {
        "properties": {
            "title": str(artifact_title or "Stimulir export").strip() or "Stimulir export",
        }
    }
    if sheets:
        create_payload["sheets"] = [
            {"properties": {"title": sheet["title"][:100] or f"Sheet {index + 1}"}}
            for index, sheet in enumerate(sheets)
        ]

    spreadsheet = await _google_api_request(
        "POST",
        "https://sheets.googleapis.com/v4/spreadsheets",
        access_token=access_token,
        json_body=create_payload,
    )
    spreadsheet_id = str(spreadsheet.get("spreadsheetId") or "").strip()
    if not spreadsheet_id:
        raise GoogleWorkspaceError("Google Sheets did not return a spreadsheet id.", status_code=502)

    data = [
        {
            "range": f"'{_escape_sheet_title(sheet['title'])}'!A1",
            "majorDimension": "ROWS",
            "values": sheet["values"],
        }
        for sheet in sheets
    ]
    await _google_api_request(
        "POST",
        f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values:batchUpdate",
        access_token=access_token,
        json_body={
            "valueInputOption": "USER_ENTERED",
            "data": data,
        },
    )

    return {
        "spreadsheet_id": spreadsheet_id,
        "url": str(spreadsheet.get("spreadsheetUrl") or f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"),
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
    access_token, _row = await ensure_google_workspace_access_token(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
    )
    document = await _google_api_request(
        "POST",
        "https://docs.googleapis.com/v1/documents",
        access_token=access_token,
        json_body={"title": str(artifact_title or "Stimulir export").strip() or "Stimulir export"},
    )
    document_id = str(document.get("documentId") or "").strip()
    if not document_id:
        raise GoogleWorkspaceError("Google Docs did not return a document id.", status_code=502)

    text = _artifact_text_for_google_doc(
        artifact_type=artifact_type,
        artifact_content=artifact_content,
        artifact_rendered_text=artifact_rendered_text,
        artifact_rendered_html=artifact_rendered_html,
    )
    if text:
        await _google_api_request(
            "POST",
            f"https://docs.googleapis.com/v1/documents/{document_id}:batchUpdate",
            access_token=access_token,
            json_body={
                "requests": [
                    {
                        "insertText": {
                            "location": {"index": 1},
                            "text": text,
                        }
                    }
                ]
            },
        )

    return {
        "document_id": document_id,
        "url": f"https://docs.google.com/document/d/{document_id}/edit",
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
    try:
        payload = response.json()
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            extracted = str(error.get("message") or "").strip()
            if extracted:
                message = extracted
        elif isinstance(error, str) and error.strip():
            message = error.strip()
    except Exception:
        body = (response.text or "").strip()
        if body:
            message = body[:500]
    raise GoogleWorkspaceError(message, status_code=response.status_code or default_status)


def _escape_sheet_title(value: str) -> str:
    return str(value or "Sheet 1").replace("'", "''")


def _grid_artifact_to_sheet_payloads(artifact_content: str, artifact_title: str) -> list[dict[str, Any]]:
    try:
        raw = json.loads(artifact_content)
    except Exception as exc:
        raise GoogleWorkspaceError("Grid artifact JSON is invalid.", status_code=422) from exc

    model = raw.get("model") if isinstance(raw, dict) and isinstance(raw.get("model"), dict) else raw
    if not isinstance(model, dict):
        raise GoogleWorkspaceError("Grid artifact payload is missing a valid model.", status_code=422)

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
    return re.sub(r"\n{3,}", "\n\n", text).strip()
