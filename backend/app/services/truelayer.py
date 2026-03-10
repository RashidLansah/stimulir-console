from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class TrueLayerError(Exception):
    def __init__(self, message: str, status_code: int | None = None, details: dict[str, Any] | None = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class TrueLayerService:
    def _normalized_env(self) -> str:
        env = str(getattr(settings, "TRUELAYER_ENV", "sandbox") or "sandbox").strip().lower()
        return "live" if env == "live" else "sandbox"

    @property
    def auth_base_url(self) -> str:
        configured = str(getattr(settings, "TRUELAYER_AUTH_BASE_URL", "") or "").strip()
        if configured:
            return configured.rstrip("/")
        host = "auth.truelayer.com" if self._normalized_env() == "live" else "auth.truelayer-sandbox.com"
        return f"https://{host}"

    @property
    def api_base_url(self) -> str:
        configured = str(getattr(settings, "TRUELAYER_API_BASE_URL", "") or "").strip()
        if configured:
            return configured.rstrip("/")
        host = "api.truelayer.com" if self._normalized_env() == "live" else "api.truelayer-sandbox.com"
        return f"https://{host}"

    @property
    def client_id(self) -> str:
        return str(getattr(settings, "TRUELAYER_CLIENT_ID", "") or "").strip()

    @property
    def client_secret(self) -> str:
        return str(getattr(settings, "TRUELAYER_CLIENT_SECRET", "") or "").strip()

    def available(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def callback_url(self) -> str:
        configured = str(getattr(settings, "TRUELAYER_REDIRECT_URI", "") or "").strip()
        if configured:
            return configured.rstrip("/")
        origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
        return f"{origin}/api/v1/integrations/truelayer/callback"

    @staticmethod
    def _append_query_params(url: str, params: dict[str, str]) -> str:
        parsed = urlparse(url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query.update({key: value for key, value in params.items() if value})
        return urlunparse(parsed._replace(query=urlencode(query)))

    def callback_url_with_state(self, state: str) -> str:
        return self._append_query_params(self.callback_url(), {"state": state})

    def _resolve_providers(self) -> str:
        raw = str(getattr(settings, "TRUELAYER_PROVIDERS", "") or "").strip()
        env = self._normalized_env()
        default = "uk-ob-all" if env == "live" else "uk-cs-mock"
        if not raw or raw.upper() == "REPLACE_ME":
            return default

        tokens: list[str] = []
        seen: set[str] = set()
        for token in raw.replace(",", " ").split():
            part = token.strip()
            if not part or part in seen:
                continue
            seen.add(part)
            tokens.append(part)

        if not tokens:
            return default

        # Sandbox apps frequently have no institution coverage for uk-ob-all.
        # Use the deterministic mock provider unless a concrete provider list is supplied.
        if env == "sandbox" and tokens == ["uk-ob-all"]:
            return "uk-cs-mock"

        return " ".join(tokens)

    def authorize_url(self, *, state: str) -> str:
        if not self.available():
            raise TrueLayerError("TrueLayer client credentials are not configured")

        scope = " ".join(
            part.strip()
            for part in str(getattr(settings, "TRUELAYER_SCOPES", "") or "").split()
            if part.strip()
        ) or "info accounts balance transactions offline_access"

        providers = self._resolve_providers()
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.callback_url(),
            "scope": scope,
            "state": state,
            "providers": providers,
        }
        return f"{self.auth_base_url}/?{urlencode(query)}"

    async def exchange_code(self, *, code: str) -> Dict[str, Any]:
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.callback_url(),
                "code": code,
            }
        )

    async def refresh_access_token(self, *, refresh_token: str) -> Dict[str, Any]:
        return await self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": refresh_token,
            }
        )

    async def exchange_extension_code(self, *, exchange_code: str, redirect_uri: str | None = None) -> Dict[str, Any]:
        first_error: TrueLayerError | None = None
        attempts = (
            {
                "grant_type": "exchange_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "exchange_code": exchange_code,
            },
            {
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": redirect_uri or self.callback_url(),
                "code": exchange_code,
            },
        )
        for payload in attempts:
            try:
                return await self._token_request(payload)
            except TrueLayerError as exc:
                if first_error is None:
                    first_error = exc
                continue
        raise first_error or TrueLayerError("TrueLayer extension token exchange failed")

    async def extend_connection(
        self,
        *,
        refresh_token: str,
        redirect_uri: str,
        user_full_name: str,
        user_email: str | None,
        user_has_reconfirmed_consent: bool,
        access_token: str | None = None,
    ) -> Dict[str, Any]:
        if not self.available():
            raise TrueLayerError("TrueLayer client credentials are not configured")

        payload: dict[str, Any] = {
            "refresh_token": refresh_token,
            "redirect_uri": redirect_uri,
            "user_has_reconfirmed_consent": bool(user_has_reconfirmed_consent),
            "user": {
                "name": user_full_name,
            },
        }
        if user_email:
            payload["user"]["email"] = user_email

        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"

        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                response = await client.post(
                    f"{self.api_base_url}/connections/extend",
                    json=payload,
                    headers=headers,
                )
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text if exc.response is not None else str(exc)
                logger.warning("TrueLayer extend connection failed status=%s detail=%s", exc.response.status_code, detail)
                raise TrueLayerError(
                    "TrueLayer connection extension failed",
                    status_code=exc.response.status_code,
                    details={"response": detail},
                ) from exc
            except Exception as exc:
                raise TrueLayerError(f"TrueLayer connection extension failed: {exc}") from exc

    async def _token_request(self, data: Dict[str, str]) -> Dict[str, Any]:
        if not self.available():
            raise TrueLayerError("TrueLayer client credentials are not configured")
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                response = await client.post(
                    f"{self.auth_base_url}/connect/token",
                    data=data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text if exc.response is not None else str(exc)
                logger.warning("TrueLayer token request failed status=%s detail=%s", exc.response.status_code, detail)
                raise TrueLayerError(
                    "TrueLayer token exchange failed",
                    status_code=exc.response.status_code,
                    details={"response": detail},
                ) from exc
            except Exception as exc:
                raise TrueLayerError(f"TrueLayer token exchange failed: {exc}") from exc

    async def get_me(self, *, access_token: str) -> Dict[str, Any]:
        return await self._get_json("/data/v1/me", access_token=access_token)

    async def get_accounts(self, *, access_token: str) -> Dict[str, Any]:
        return await self._get_json("/data/v1/accounts", access_token=access_token)

    async def get_account_transactions(
        self,
        *,
        access_token: str,
        account_id: str,
        from_date: date | str | None = None,
        to_date: date | str | None = None,
    ) -> Dict[str, Any]:
        params: dict[str, str] = {}
        if from_date:
            params["from"] = from_date.isoformat() if isinstance(from_date, date) else str(from_date)
        if to_date:
            params["to"] = to_date.isoformat() if isinstance(to_date, date) else str(to_date)
        return await self._get_json(
            f"/data/v1/accounts/{account_id}/transactions",
            access_token=access_token,
            params=params or None,
        )

    async def _get_json(
        self,
        path: str,
        *,
        access_token: str,
        params: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                response = await client.get(f"{self.api_base_url}{path}", headers=headers, params=params)
                response.raise_for_status()
                return response.json()
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text if exc.response is not None else str(exc)
                logger.warning("TrueLayer API request failed path=%s status=%s detail=%s", path, exc.response.status_code, detail)
                raise TrueLayerError(
                    f"TrueLayer request failed for {path}",
                    status_code=exc.response.status_code,
                    details={"response": detail, "path": path},
                ) from exc
            except Exception as exc:
                raise TrueLayerError(f"TrueLayer request failed for {path}: {exc}") from exc

    @staticmethod
    def token_expiry_from_payload(payload: Dict[str, Any], *, now: Optional[datetime] = None) -> Optional[datetime]:
        expires_in = payload.get("expires_in")
        if expires_in in (None, ""):
            return None
        try:
            lifetime_seconds = int(expires_in)
        except (TypeError, ValueError):
            return None
        current_time = now or datetime.utcnow()
        return current_time + timedelta(seconds=max(0, lifetime_seconds))

    @staticmethod
    def build_frontend_redirect(
        frontend_redirect_uri: str | None,
        *,
        ok: bool,
        error: str | None = None,
        connection_id: str | None = None,
    ) -> str:
        fallback_origin = (getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "http://localhost:5174").rstrip("/")
        base = str(frontend_redirect_uri or "").strip() or f"{fallback_origin}/integrations/callback"

        parsed = urlparse(base)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query["provider"] = "truelayer"
        query["status"] = "success" if ok else "error"
        if connection_id:
            query["connection_id"] = connection_id
        if error:
            query["error"] = error[:200]
        return urlunparse(parsed._replace(query=urlencode(query)))


truelayer_service = TrueLayerService()
