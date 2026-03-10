from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import settings

ATTIO_AUTHORIZE_URL = "https://app.attio.com/authorize"
ATTIO_TOKEN_URL = "https://app.attio.com/oauth/token"
ATTIO_INTROSPECT_URL = "https://app.attio.com/oauth/introspect"
ATTIO_REVOKE_URL = "https://app.attio.com/oauth/revoke"


class AttioOAuthError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: dict[str, Any] | None = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


def build_authorize_url(*, state: str, redirect_uri: str) -> str:
    if not settings.ATTIO_OAUTH_CLIENT_ID or not settings.ATTIO_OAUTH_CLIENT_SECRET:
        raise AttioOAuthError("Attio OAuth client not configured")

    query = {
        "client_id": settings.ATTIO_OAUTH_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{ATTIO_AUTHORIZE_URL}?{urlencode(query)}"


async def exchange_code_for_tokens(*, code: str, redirect_uri: str) -> dict[str, Any]:
    if not code:
        raise AttioOAuthError("Missing OAuth code")
    if not settings.ATTIO_OAUTH_CLIENT_ID or not settings.ATTIO_OAUTH_CLIENT_SECRET:
        raise AttioOAuthError("Attio OAuth client not configured")

    payload = {
        "grant_type": "authorization_code",
        "client_id": settings.ATTIO_OAUTH_CLIENT_ID,
        "client_secret": settings.ATTIO_OAUTH_CLIENT_SECRET,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(ATTIO_TOKEN_URL, data=payload, headers=headers)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AttioOAuthError(
            "Attio token exchange failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc
    data = _safe_json(response)
    if not isinstance(data.get("access_token"), str) or not str(data.get("access_token") or "").strip():
        raise AttioOAuthError("Attio token exchange did not return an access token", details=data)
    return data


async def introspect_access_token(*, access_token: str) -> dict[str, Any]:
    if not access_token:
        raise AttioOAuthError("Missing access token")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(ATTIO_INTROSPECT_URL, headers=headers)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AttioOAuthError(
            "Attio token introspection failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc
    return _safe_json(response)


async def revoke_access_token(*, access_token: str) -> None:
    if not access_token:
        return
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(ATTIO_REVOKE_URL, headers=headers)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise AttioOAuthError(
            "Attio token revoke failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    return {}
