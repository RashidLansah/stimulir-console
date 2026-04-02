"""
Plaid Open Banking API client.

Runs alongside the existing TrueLayer integration. Admins toggle between
providers via PlatformIntegrationSetting rows. Token persistence uses the
same AES-256-GCM envelope as TrueLayer (integration_crypto.py).

Plaid's API is exclusively POST-based and authenticates via client_id/secret
in the request body (no Bearer token). This module wraps the Link Token,
Public Token Exchange, Accounts, Transactions Sync, and Item lifecycle
endpoints.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class PlaidError(Exception):
    """Raised when a Plaid API call fails."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_type: str | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.message = message
        self.status_code = status_code
        self.error_type = error_type
        self.error_code = error_code
        self.details = details or {}
        super().__init__(message)


_ENV_BASE_URLS: dict[str, str] = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}


class PlaidService:
    """Plaid API client wrapper."""

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------

    @property
    def client_id(self) -> str:
        return str(getattr(settings, "PLAID_CLIENT_ID", "") or "").strip()

    @property
    def secret(self) -> str:
        return str(getattr(settings, "PLAID_CLIENT_SECRET", "") or "").strip()

    @property
    def env(self) -> str:
        raw = str(getattr(settings, "PLAID_ENV", "sandbox") or "sandbox").strip().lower()
        return raw if raw in _ENV_BASE_URLS else "sandbox"

    @property
    def base_url(self) -> str:
        return _ENV_BASE_URLS.get(self.env, _ENV_BASE_URLS["sandbox"])

    def available(self) -> bool:
        """Provider visibility gate: are client credentials configured?"""
        return bool(self.client_id and self.secret)

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
        }

    def _auth_body(self) -> dict[str, str]:
        """Common auth fields included in every Plaid request body."""
        return {
            "client_id": self.client_id,
            "secret": self.secret,
        }

    def _webhook_url(self, override: str | None = None) -> str:
        if override:
            return override
        configured = str(getattr(settings, "PLAID_WEBHOOK_URL", "") or "").strip()
        if configured:
            return configured
        origin = (getattr(settings, "BACKEND_PUBLIC_ORIGIN", "") or "http://localhost:8000").rstrip("/")
        return f"{origin}/api/v1/webhooks/plaid"

    # ------------------------------------------------------------------
    # Error handling
    # ------------------------------------------------------------------

    @staticmethod
    def _raise_for_plaid_error(resp: httpx.Response) -> None:
        """Parse Plaid-style error envelope and raise PlaidError."""
        if resp.is_success:
            return
        try:
            body = resp.json()
        except Exception:
            body = {}
        error_type = body.get("error_type", "")
        error_code = body.get("error_code", "")
        error_message = body.get("error_message", resp.text)
        display_message = body.get("display_message") or error_message
        logger.warning(
            "Plaid API error status=%s type=%s code=%s msg=%s",
            resp.status_code,
            error_type,
            error_code,
            error_message,
        )
        raise PlaidError(
            message=display_message,
            status_code=resp.status_code,
            error_type=error_type,
            error_code=error_code,
            details=body,
        )

    # ------------------------------------------------------------------
    # Link Token
    # ------------------------------------------------------------------

    async def create_link_token(
        self,
        *,
        client_user_id: str,
        products: list[str] | None = None,
        country_codes: list[str] | None = None,
        webhook_url: str | None = None,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        """Create a link_token for initializing Plaid Link on the frontend.

        When *access_token* is provided the token is created in **update mode**
        (re-authentication flow) and the ``products`` field is omitted.
        """
        payload: dict[str, Any] = {
            **self._auth_body(),
            "user": {"client_user_id": client_user_id},
            "client_name": "Stimulir",
            "language": str(getattr(settings, "PLAID_LANGUAGE", "en") or "en"),
            "country_codes": country_codes or str(getattr(settings, "PLAID_COUNTRY_CODES", "GB IE") or "GB IE").split(),
        }

        wh = self._webhook_url(webhook_url)
        if wh:
            payload["webhook"] = wh

        redirect_uri = str(getattr(settings, "PLAID_REDIRECT_URI", "") or "").strip()
        if redirect_uri:
            payload["redirect_uri"] = redirect_uri

        if access_token:
            # Update mode: re-authentication on an existing Item.
            payload["access_token"] = access_token
        else:
            payload["products"] = products or str(
                getattr(settings, "PLAID_PRODUCTS", "auth transactions") or "auth transactions"
            ).split()

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/link/token/create",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    # ------------------------------------------------------------------
    # Public Token Exchange
    # ------------------------------------------------------------------

    async def exchange_public_token(self, public_token: str) -> dict[str, Any]:
        """Exchange a public_token from Plaid Link for an access_token + item_id."""
        payload = {
            **self._auth_body(),
            "public_token": public_token,
        }
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/item/public_token/exchange",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            data = resp.json()
            return {
                "access_token": data["access_token"],
                "item_id": data["item_id"],
            }

    # ------------------------------------------------------------------
    # Item lifecycle
    # ------------------------------------------------------------------

    async def get_item(self, access_token: str) -> dict[str, Any]:
        """Get Item metadata (institution, products, consent status)."""
        payload = {**self._auth_body(), "access_token": access_token}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/item/get",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    async def get_accounts(self, access_token: str) -> dict[str, Any]:
        """Get accounts linked to an Item."""
        payload = {**self._auth_body(), "access_token": access_token}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/accounts/get",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    async def get_institution(self, institution_id: str) -> dict[str, Any]:
        """Get institution metadata by ID."""
        payload = {
            **self._auth_body(),
            "institution_id": institution_id,
            "country_codes": str(
                getattr(settings, "PLAID_COUNTRY_CODES", "GB IE") or "GB IE"
            ).split(),
        }
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/institutions/get_by_id",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    async def remove_item(self, access_token: str) -> dict[str, Any]:
        """Revoke access to an Item (disconnect)."""
        payload = {**self._auth_body(), "access_token": access_token}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/item/remove",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    # ------------------------------------------------------------------
    # Transactions (cursor-based sync)
    # ------------------------------------------------------------------

    async def sync_transactions(
        self,
        access_token: str,
        cursor: str | None = None,
        count: int = 500,
    ) -> dict[str, Any]:
        """Cursor-based transaction sync.

        Returns ``added``, ``modified``, ``removed``, ``next_cursor``,
        ``has_more``.
        """
        payload: dict[str, Any] = {
            **self._auth_body(),
            "access_token": access_token,
            "count": count,
        }
        if cursor:
            payload["cursor"] = cursor
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{self.base_url}/transactions/sync",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    async def sync_transactions_all(
        self,
        access_token: str,
        cursor: str | None = None,
        count: int = 500,
    ) -> dict[str, Any]:
        """Drain all pages of transactions/sync into aggregated lists.

        Returns the same shape as a single ``sync_transactions`` call but with
        all pages folded in and ``has_more`` always ``False``.
        """
        added: list[dict] = []
        modified: list[dict] = []
        removed: list[dict] = []
        current_cursor = cursor

        while True:
            page = await self.sync_transactions(access_token, cursor=current_cursor, count=count)
            added.extend(page.get("added") or [])
            modified.extend(page.get("modified") or [])
            removed.extend(page.get("removed") or [])
            current_cursor = page.get("next_cursor")
            if not page.get("has_more"):
                break

        return {
            "added": added,
            "modified": modified,
            "removed": removed,
            "next_cursor": current_cursor,
            "has_more": False,
        }

    async def get_transactions(
        self,
        access_token: str,
        *,
        start_date: date,
        end_date: date,
        count: int = 500,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Date-window transaction fetch for manual month-scoped syncs."""
        payload: dict[str, Any] = {
            **self._auth_body(),
            "access_token": access_token,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "options": {
                "count": count,
                "offset": offset,
            },
        }
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{self.base_url}/transactions/get",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()

    async def get_transactions_all(
        self,
        access_token: str,
        *,
        start_date: date,
        end_date: date,
        count: int = 500,
    ) -> dict[str, Any]:
        """Drain all pages of transactions/get into one aggregated response."""
        transactions: list[dict[str, Any]] = []
        total_transactions = 0
        offset = 0

        while True:
            page = await self.get_transactions(
                access_token,
                start_date=start_date,
                end_date=end_date,
                count=count,
                offset=offset,
            )
            batch = list(page.get("transactions") or [])
            transactions.extend(batch)
            total_transactions = int(page.get("total_transactions") or len(transactions))
            offset += len(batch)
            if not batch or offset >= total_transactions:
                break

        return {
            "transactions": transactions,
            "total_transactions": total_transactions,
        }

    # ------------------------------------------------------------------
    # Sandbox helpers
    # ------------------------------------------------------------------

    async def sandbox_create_public_token(
        self,
        institution_id: str = "ins_109508",
        initial_products: list[str] | None = None,
    ) -> str:
        """Sandbox only: create a public_token without the Link UI for testing."""
        if self.env != "sandbox":
            raise PlaidError("sandbox_create_public_token only works in sandbox mode")
        payload = {
            **self._auth_body(),
            "institution_id": institution_id,
            "initial_products": initial_products or str(
                getattr(settings, "PLAID_PRODUCTS", "auth transactions") or "auth transactions"
            ).split(),
        }
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/sandbox/public_token/create",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()["public_token"]

    async def sandbox_reset_login(self, access_token: str) -> dict[str, Any]:
        """Sandbox only: force an Item into a LOGIN_REQUIRED error state."""
        if self.env != "sandbox":
            raise PlaidError("sandbox_reset_login only works in sandbox mode")
        payload = {**self._auth_body(), "access_token": access_token}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/sandbox/item/reset_login",
                json=payload,
                headers=self._headers(),
            )
            self._raise_for_plaid_error(resp)
            return resp.json()


# Module-level singleton (same pattern as truelayer_service).
plaid_service = PlaidService()
