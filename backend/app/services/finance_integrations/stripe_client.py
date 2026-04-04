from __future__ import annotations
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.integration import ConnectionStatus
from app.services.finance_integrations.token_reader import get_connection_token_payload

STRIPE_API_BASE = "https://api.stripe.com/v1"


class StripeDataClientError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, details: dict[str, Any] | None = None):
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


@dataclass(frozen=True)
class StripeChargeSummary:
    charge_id: str
    amount: int
    amount_captured: int
    currency: str
    created_at: datetime
    status: str
    paid: bool
    customer_name: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class StripeInvoiceSummary:
    invoice_id: str
    total: int
    amount_paid: int
    amount_remaining: int
    currency: str
    status: str
    billing_reason: str | None
    created_at: datetime
    due_at: datetime | None = None
    customer_name: str | None = None
    hosted_invoice_url: str | None = None


@dataclass(frozen=True)
class StripeBalanceSnapshot:
    available: dict[str, int]
    pending: dict[str, int]
    livemode: bool | None


class BusinessStripeClient:
    def __init__(
        self,
        *,
        access_token: str,
        connected_account_id: str | None = None,
        use_connected_account_header: bool = False,
    ) -> None:
        self._access_token = access_token
        self._connected_account_id = connected_account_id
        self._use_connected_account_header = use_connected_account_header

    async def list_recent_charges(
        self,
        *,
        start_at: datetime | None = None,
        limit: int = 100,
    ) -> list[StripeChargeSummary]:
        rows = await self._list_collection(
            "/charges",
            params=_created_params(start_at),
            limit=limit,
        )
        charges: list[StripeChargeSummary] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            created_at = _datetime_from_unix(row.get("created"))
            if created_at is None:
                continue
            charge_id = str(row.get("id") or "").strip()
            if not charge_id:
                continue
            billing_details = row.get("billing_details") if isinstance(row.get("billing_details"), dict) else {}
            charges.append(
                StripeChargeSummary(
                    charge_id=charge_id,
                    amount=int(row.get("amount") or 0),
                    amount_captured=int(row.get("amount_captured") or row.get("amount") or 0),
                    currency=str(row.get("currency") or "").strip().upper() or "USD",
                    created_at=created_at,
                    status=str(row.get("status") or "").strip() or "unknown",
                    paid=bool(row.get("paid")),
                    customer_name=str(billing_details.get("name") or row.get("customer") or "").strip() or None,
                    description=str(row.get("description") or "").strip() or None,
                )
            )
        return charges

    async def list_recent_invoices(
        self,
        *,
        start_at: datetime | None = None,
        limit: int = 100,
    ) -> list[StripeInvoiceSummary]:
        rows = await self._list_collection(
            "/invoices",
            params=_created_params(start_at),
            limit=limit,
        )
        invoices: list[StripeInvoiceSummary] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            created_at = _datetime_from_unix(row.get("created"))
            if created_at is None:
                continue
            invoice_id = str(row.get("id") or "").strip()
            if not invoice_id:
                continue
            customer_name = str(
                row.get("customer_name")
                or (row.get("customer_shipping") or {}).get("name")
                or row.get("customer")
                or ""
            ).strip() or None
            invoices.append(
                StripeInvoiceSummary(
                    invoice_id=invoice_id,
                    total=int(row.get("total") or 0),
                    amount_paid=int(row.get("amount_paid") or 0),
                    amount_remaining=int(row.get("amount_remaining") or 0),
                    currency=str(row.get("currency") or "").strip().upper() or "USD",
                    status=str(row.get("status") or "").strip() or "unknown",
                    billing_reason=str(row.get("billing_reason") or "").strip() or None,
                    created_at=created_at,
                    due_at=_datetime_from_unix(row.get("due_date")),
                    customer_name=customer_name,
                    hosted_invoice_url=str(row.get("hosted_invoice_url") or "").strip() or None,
                )
            )
        return invoices

    async def retrieve_balance(self) -> StripeBalanceSnapshot:
        async with httpx.AsyncClient(base_url=STRIPE_API_BASE, timeout=20.0) as client:
            response = await client.get("/balance", headers=self._headers)
        _raise_for_status(response, message="Stripe balance lookup failed")
        payload = _safe_json(response)
        return StripeBalanceSnapshot(
            available=_currency_amount_map(payload.get("available")),
            pending=_currency_amount_map(payload.get("pending")),
            livemode=payload.get("livemode") if isinstance(payload.get("livemode"), bool) else None,
        )

    async def _list_collection(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        limit: int,
    ) -> list[dict[str, Any]]:
        target = max(1, min(limit, 250))
        collected: list[dict[str, Any]] = []
        starting_after: str | None = None

        async with httpx.AsyncClient(base_url=STRIPE_API_BASE, timeout=20.0) as client:
            while len(collected) < target:
                page_params = dict(params or {})
                page_params["limit"] = min(100, target - len(collected))
                if starting_after:
                    page_params["starting_after"] = starting_after

                response = await client.get(path, params=page_params, headers=self._headers)
                _raise_for_status(response, message=f"Stripe collection lookup failed for {path}")
                payload = _safe_json(response)
                rows = payload.get("data")
                if not isinstance(rows, list) or not rows:
                    break

                for row in rows:
                    if isinstance(row, dict):
                        collected.append(row)
                    if len(collected) >= target:
                        break

                if not payload.get("has_more"):
                    break

                last_row = rows[-1] if rows else None
                starting_after = str((last_row or {}).get("id") or "").strip() if isinstance(last_row, dict) else ""
                if not starting_after:
                    break

        return collected[:target]

    @property
    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
        }
        if self._use_connected_account_header and self._connected_account_id:
            headers["Stripe-Account"] = self._connected_account_id
        return headers


async def get_business_stripe_client(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> BusinessStripeClient:
    result = await db.execute(
        select(FinanceOAuthConnection).where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.provider == "stripe",
            FinanceOAuthConnection.status == ConnectionStatus.ACTIVE.value,
            FinanceOAuthConnection.enabled.is_(True),
        )
    )
    connection = result.scalar_one_or_none()
    if connection is None:
        raise StripeDataClientError("Stripe is not connected for this business", status_code=400)

    payload = get_connection_token_payload(connection)
    connected_account_id = (
        str(payload.get("stripe_user_id") or "").strip()
        or str(connection.external_account_id or "").strip()
        or None
    )
    access_token = str(payload.get("access_token") or "").strip()
    use_connected_account_header = False
    if not access_token:
        access_token = (
            str(settings.STRIPE_API_KEY or "").strip()
            or str(settings.STRIPE_CONNECT_SECRET_API_KEY or "").strip()
        )
        use_connected_account_header = bool(access_token and connected_account_id)
    if not access_token:
        raise StripeDataClientError("Stripe connection is missing an access token", status_code=400)

    return BusinessStripeClient(
        access_token=access_token,
        connected_account_id=connected_account_id,
        use_connected_account_header=use_connected_account_header,
    )


def _created_params(start_at: datetime | None) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if start_at is not None:
        params["created[gte]"] = int(start_at.replace(tzinfo=UTC).timestamp())
    return params


def _currency_amount_map(raw: object) -> dict[str, int]:
    amounts: dict[str, int] = {}
    if not isinstance(raw, list):
        return amounts
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        currency = str(entry.get("currency") or "").strip().upper()
        if not currency:
            continue
        amounts[currency] = amounts.get(currency, 0) + int(entry.get("amount") or 0)
    return amounts


def _datetime_from_unix(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=UTC).replace(tzinfo=None)
    except Exception:
        return None


def _raise_for_status(response: httpx.Response, *, message: str) -> None:
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise StripeDataClientError(
            message,
            status_code=exc.response.status_code,
            details=_safe_json(exc.response),
        ) from exc


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    return {}
