from __future__ import annotations

import base64
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import httpx
from jose import jwt

from app.core.config import settings

logger = logging.getLogger(__name__)


class GitHubAppError(RuntimeError):
    pass


def _load_private_key_pem() -> bytes:
    raw = (getattr(settings, "GITHUB_APP_PRIVATE_KEY_BASE64", "") or "").strip()
    if not raw:
        raise GitHubAppError("GITHUB_APP_PRIVATE_KEY_BASE64 is not configured")
    try:
        return base64.b64decode(raw)
    except Exception as exc:
        raise GitHubAppError("Failed to base64-decode GITHUB_APP_PRIVATE_KEY_BASE64") from exc


def _build_app_jwt() -> str:
    app_id = (getattr(settings, "GITHUB_APP_ID", "") or "").strip()
    if not app_id:
        raise GitHubAppError("GITHUB_APP_ID is not configured")
    now = datetime.utcnow()
    payload = {
        "iat": int((now - timedelta(seconds=5)).timestamp()),
        "exp": int((now + timedelta(minutes=9)).timestamp()),
        "iss": app_id,
    }
    key = _load_private_key_pem()
    return jwt.encode(payload, key, algorithm="RS256")


async def get_installation_token(*, installation_id: str, timeout_seconds: float = 15.0) -> Dict[str, Any]:
    """
    Exchange a GitHub App JWT for an installation access token.
    """
    inst = str(installation_id or "").strip()
    if not inst:
        raise GitHubAppError("installation_id is required")

    app_jwt = _build_app_jwt()
    headers = {
        "Authorization": f"Bearer {app_jwt}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "stimulir-console",
    }
    url = f"https://api.github.com/app/installations/{inst}/access_tokens"
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(url, headers=headers, json={})

    if resp.status_code >= 400:
        raise GitHubAppError(f"GitHub installation token request failed: HTTP {resp.status_code}: {resp.text[:300]}")

    data = resp.json()
    token = (data or {}).get("token")
    if not token:
        raise GitHubAppError("GitHub installation token response missing token")
    return data

