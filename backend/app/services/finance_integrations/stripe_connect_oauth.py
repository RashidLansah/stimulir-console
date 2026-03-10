from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import settings

STRIPE_AUTHORIZE_URL = "https://connect.stripe.com/oauth/authorize"
STRIPE_TOKEN_URL = "https://connect.stripe.com/oauth/token"
STRIPE_DEAUTHORIZE_URL = "https://connect.stripe.com/oauth/deauthorize"
STRIPE_ACCOUNT_URL = "https://api.stripe.com/v1/account"


class StripeConnectOAuthError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: dict[str, Any] | None = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


def build_authorize_url(*, state: str, redirect_uri: str) -> str:
    client_id = (settings.STRIPE_CONNECT_CLIENT_ID or "").strip()
    secret_key = _secret_key()
    if not client_id or not secret_key:
        raise StripeConnectOAuthError("Stripe Connect OAuth is not configured")

    query = {
        "client_id": client_id,
        "response_type": "code",
        "scope": (settings.STRIPE_CONNECT_SCOPES or "read_write").strip() or "read_write",
        "state": state,
        "redirect_uri": redirect_uri,
    }
    return f"{STRIPE_AUTHORIZE_URL}?{urlencode(query)}"


async def exchange_code_for_tokens(*, code: str) -> dict[str, Any]:
    if not code:
        raise StripeConnectOAuthError("Missing OAuth code")

    secret_key = _secret_key()
    payload = {
        "grant_type": "authorization_code",
        "code": code,
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            STRIPE_TOKEN_URL,
            data=payload,
            headers=headers,
            auth=(secret_key, ""),
        )
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise StripeConnectOAuthError(
            "Stripe token exchange failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc

    data = _safe_json(response)
    if not isinstance(data.get("access_token"), str) or not str(data.get("access_token") or "").strip():
        raise StripeConnectOAuthError("Stripe token exchange did not return an access token", details=data)
    if not isinstance(data.get("stripe_user_id"), str) or not str(data.get("stripe_user_id") or "").strip():
        raise StripeConnectOAuthError("Stripe token exchange did not return a connected account id", details=data)
    return data


async def retrieve_connected_account(*, access_token: str) -> dict[str, Any]:
    if not access_token:
        raise StripeConnectOAuthError("Missing access token")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.get(STRIPE_ACCOUNT_URL, headers=headers)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise StripeConnectOAuthError(
            "Stripe account lookup failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc
    return _safe_json(response)


async def deauthorize_connected_account(*, connected_account_id: str) -> None:
    account_id = connected_account_id.strip()
    if not account_id:
        return

    client_id = (settings.STRIPE_CONNECT_CLIENT_ID or "").strip()
    secret_key = _secret_key()
    if not client_id or not secret_key:
        raise StripeConnectOAuthError("Stripe Connect OAuth is not configured")

    payload = {
        "client_id": client_id,
        "stripe_user_id": account_id,
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            STRIPE_DEAUTHORIZE_URL,
            data=payload,
            headers=headers,
            auth=(secret_key, ""),
        )
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise StripeConnectOAuthError(
            "Stripe deauthorize failed",
            status_code=exc.response.status_code,
            details=_safe_json(response),
        ) from exc


def _secret_key() -> str:
    return (
        (settings.STRIPE_CONNECT_SECRET_API_KEY or "").strip()
        or (settings.STRIPE_CONNECT_CLIENT_SECRET or "").strip()
    )


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    return {}
