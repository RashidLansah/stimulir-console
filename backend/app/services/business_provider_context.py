from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, Dict, List
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance_oauth import FinanceOAuthConnection
from app.models.integration import ConnectionStatus
from app.services.google_workspace import get_google_workspace_config, google_workspace_status_payload
from app.services.finance_integrations.attio_client import AttioClientError, get_business_attio_client
from app.services.finance_integrations.stripe_client import (
    BusinessStripeClient,
    StripeBalanceSnapshot,
    StripeChargeSummary,
    StripeDataClientError,
    StripeInvoiceSummary,
    get_business_stripe_client,
)

logger = logging.getLogger(__name__)


def _merge_business_lifecycle_state(summary: str, *, provider: str, state: str | None) -> str:
    states: Dict[str, str] = {}
    for segment in str(summary or "").split("|"):
        left, sep, right = segment.strip().partition("=")
        if not sep:
            continue
        provider_key = left.strip().lower()
        state_value = right.strip().lower()
        if provider_key and state_value:
            states[provider_key] = state_value
    if state:
        states[provider] = state
    elif provider in states:
        del states[provider]
    if not states:
        return "none"
    ordered_providers = ["stripe", "attio", "google_workspace"]
    seen: set[str] = set()
    ordered = [provider_key for provider_key in ordered_providers if provider_key in states and not (provider_key in seen or seen.add(provider_key))]
    ordered.extend(sorted(provider_key for provider_key in states.keys() if provider_key not in seen))
    return " | ".join(f"{provider_key}={states[provider_key]}" for provider_key in ordered)


def _prompt_mentions_revenue(prompt: str) -> bool:
    text = str(prompt or "").strip().lower()
    if not text:
        return False
    return any(
        token in text
        for token in (
            "stripe",
            "revenue",
            "billing",
            "billed",
            "collected",
            "collections",
            "invoice",
            "invoices",
            "payment",
            "payments",
            "cash",
            "arr",
            "mrr",
        )
    )


def _prompt_mentions_crm(prompt: str) -> bool:
    text = str(prompt or "").strip().lower()
    if not text:
        return False
    return any(
        token in text
        for token in (
            "attio",
            "crm",
            "customer",
            "customers",
            "account",
            "accounts",
            "company",
            "companies",
            "lead",
            "leads",
            "contact",
            "contacts",
            "pipeline",
            "follow-up",
            "follow up",
            "outreach",
        )
    )


def _context_company_candidate(context: Dict[str, Any]) -> str | None:
    for key in (
        "company_name",
        "company",
        "vendor_name",
        "vendor",
        "customer_name",
        "lead_company",
        "author_company",
        "company_domain",
        "domain",
        "company_url",
        "website",
    ):
        value = str(context.get(key) or "").strip()
        if value:
            return value
    return None


async def _load_connected_business_provider_connections(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
) -> List[FinanceOAuthConnection]:
    result = await db.execute(
        select(FinanceOAuthConnection).where(
            FinanceOAuthConnection.business_profile_id == business_profile_id,
            FinanceOAuthConnection.status == ConnectionStatus.ACTIVE.value,
            FinanceOAuthConnection.enabled.is_(True),
        )
    )
    return list(result.scalars().all())


def _format_connected_business_providers(connections: List[FinanceOAuthConnection]) -> str:
    if not connections:
        return "none"

    lines: List[str] = []
    for connection in sorted(connections, key=lambda item: str(item.provider or "")):
        provider = str(connection.provider or "").strip() or "unknown"
        slot = "revenue" if provider == "stripe" else "crm" if provider == "attio" else "business"
        capabilities = {
            "stripe": "revenue,billing,invoices,balance",
            "attio": "crm,companies,accounts,tasks",
        }.get(provider, "connected")
        label = (
            str(connection.external_account_name or "").strip()
            or str(connection.external_workspace_name or "").strip()
            or str(connection.external_account_id or "").strip()
            or str(connection.external_workspace_id or "").strip()
            or "connected"
        )
        mode = "live" if connection.is_livemode else "test"
        lines.append(
            f"- provider={provider}; slot={slot}; status=connected; label={label}; mode={mode}; capabilities={capabilities}"
        )
    return "\n".join(lines)


def _build_business_integration_lifecycle_summary(connections: List[FinanceOAuthConnection]) -> str:
    if not connections:
        return "none"
    states: Dict[str, str] = {}
    for connection in connections:
        provider = str(connection.provider or "").strip().lower()
        if provider:
            states[provider] = "connected"
    return " | ".join(f"{provider}={state}" for provider, state in sorted(states.items()))


def _month_start(month_key: str | None) -> datetime:
    raw = str(month_key or "").strip()
    if re.match(r"^\d{4}-\d{2}$", raw):
        year = int(raw[:4])
        month = int(raw[5:7])
        return datetime(year, month, 1, tzinfo=UTC)
    now = datetime.now(UTC)
    return datetime(now.year, now.month, 1, tzinfo=UTC)


def _pick_primary_currency(
    *,
    charges: List[StripeChargeSummary],
    invoices: List[StripeInvoiceSummary],
    balance: StripeBalanceSnapshot,
) -> str:
    totals: Dict[str, int] = {}
    for invoice in invoices:
        totals[invoice.currency] = totals.get(invoice.currency, 0) + int(invoice.total or 0)
    for charge in charges:
        totals[charge.currency] = totals.get(charge.currency, 0) + int(charge.amount_captured or charge.amount or 0)
    for currency, amount in balance.available.items():
        totals[currency] = totals.get(currency, 0) + int(amount or 0)
    for currency, amount in balance.pending.items():
        totals[currency] = totals.get(currency, 0) + int(amount or 0)
    if not totals:
        return "USD"
    return max(totals.items(), key=lambda item: item[1])[0]


async def _build_stripe_prompt_snapshot(
    *,
    client: BusinessStripeClient,
    month_key: str | None,
) -> Dict[str, Any] | None:
    start_at = _month_start(month_key)
    invoices = await client.list_recent_invoices(start_at=start_at, limit=40)
    charges = await client.list_recent_charges(start_at=start_at, limit=40)
    balance = await client.retrieve_balance()
    if not invoices and not charges:
        return None

    currency = _pick_primary_currency(charges=charges, invoices=invoices, balance=balance)
    month_label = start_at.strftime("%Y-%m")
    billed = sum(
        int(invoice.total or 0)
        for invoice in invoices
        if invoice.currency == currency and invoice.created_at.strftime("%Y-%m") == month_label
    )
    collected = sum(
        int(charge.amount_captured or charge.amount or 0)
        for charge in charges
        if charge.currency == currency and charge.created_at.strftime("%Y-%m") == month_label
    )
    available_balance = int(balance.available.get(currency) or 0)
    open_invoices = sorted(
        [
            invoice
            for invoice in invoices
            if invoice.currency == currency and int(invoice.amount_remaining or 0) > 0
        ],
        key=lambda item: item.due_at or item.created_at,
        reverse=True,
    )[:3]
    return {
        "provider": "stripe",
        "month_key": month_label,
        "currency": currency,
        "monthly_billed_minor": billed,
        "monthly_collected_minor": collected,
        "available_balance_minor": available_balance,
        "open_invoices": [
            {
                "customer": invoice.customer_name or invoice.invoice_id,
                "status": invoice.status,
                "amount_remaining_minor": int(invoice.amount_remaining or 0),
                "invoice_id": invoice.invoice_id,
            }
            for invoice in open_invoices
        ],
    }


async def _build_attio_prompt_snapshot(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    context: Dict[str, Any],
) -> Dict[str, Any] | None:
    company_candidate = _context_company_candidate(context)
    if not company_candidate:
        return None

    client = await get_business_attio_client(db, business_profile_id=business_profile_id)
    company = await client.lookup_company(company_candidate)
    tasks = await client.list_company_tasks(record_id=company.record_id, limit=3)
    return {
        "provider": "attio",
        "company": {
            "name": company.name,
            "domain": company.domain,
            "record_id": company.record_id,
        },
        "recent_tasks": [
            {
                "title": task.title,
                "is_completed": task.is_completed,
                "deadline_at": task.deadline_at.isoformat() if task.deadline_at else None,
                "task_id": task.task_id,
            }
            for task in tasks
        ],
    }


async def augment_business_provider_prompt_context(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    context: Dict[str, Any] | None,
    user_prompt: str,
    current_user: dict[str, Any] | None = None,
) -> Dict[str, Any]:
    ctx: Dict[str, Any] = dict(context or {})
    connections = await _load_connected_business_provider_connections(
        db=db,
        business_profile_id=business_profile_id,
    )
    ctx["connected_business_providers"] = _format_connected_business_providers(connections)
    ctx["integration_lifecycle_summary"] = _build_business_integration_lifecycle_summary(connections)
    google_workspace_status: Dict[str, Any] | None = None
    owner_user_id = str((current_user or {}).get("id") or "").strip()
    if owner_user_id:
        try:
            google_workspace_row = await get_google_workspace_config(
                db,
                business_profile_id=business_profile_id,
                owner_user_id=UUID(owner_user_id),
            )
            google_workspace_status = google_workspace_status_payload(google_workspace_row)
            if bool(google_workspace_status.get("connected")):
                email = str(google_workspace_status.get("connected_email") or "").strip()
                status_value = str(google_workspace_status.get("status") or "").strip() or "ready"
                suffix = f" ({email})" if email else ""
                existing = str(ctx.get("connected_business_providers") or "").strip()
                google_line = f"- provider=google_workspace; slot=workspace; status={status_value}; label=Google Workspace{suffix}; mode=user; capabilities=gmail,calendar,sheets,docs"
                if existing and existing != "none":
                    ctx["connected_business_providers"] = f"{existing}\n{google_line}"
                else:
                    ctx["connected_business_providers"] = google_line
        except Exception:
            google_workspace_status = None

    google_workspace_lifecycle = None
    if isinstance(google_workspace_status, dict):
        if bool(google_workspace_status.get("connected")):
            google_workspace_lifecycle = "connected" if bool(google_workspace_status.get("ready")) else str(google_workspace_status.get("status") or "").strip().lower() or "needs_reconnect"
        else:
            raw_status = str(google_workspace_status.get("status") or "").strip().lower()
            if raw_status and raw_status != "not_connected":
                google_workspace_lifecycle = raw_status

    ctx["integration_lifecycle_summary"] = _merge_business_lifecycle_state(
        str(ctx.get("integration_lifecycle_summary") or ""),
        provider="google_workspace",
        state=google_workspace_lifecycle,
    )
    if not connections and not isinstance(google_workspace_status, dict):
        return ctx

    snapshots: List[Dict[str, Any]] = []
    statuses: List[str] = []
    providers = {str(connection.provider or "").strip(): connection for connection in connections}

    authoritative_status: Dict[str, Any] = {
        "stripe": {
            "tool_status": "connected" if "stripe" in providers else "not_connected",
            "lifecycle": "connected" if "stripe" in providers else "not_connected",
        },
        "attio": {
            "tool_status": "connected" if "attio" in providers else "not_connected",
            "lifecycle": "connected" if "attio" in providers else "not_connected",
        },
    }
    if isinstance(google_workspace_status, dict):
        authoritative_status["google_workspace"] = {
            "tool_status": "connected" if bool(google_workspace_status.get("connected")) else "not_connected",
            "lifecycle": google_workspace_lifecycle or "not_connected",
            "connected_email": google_workspace_status.get("connected_email"),
            "missing_scopes": google_workspace_status.get("missing_scopes") or [],
            "status": google_workspace_status.get("status"),
        }
    ctx["authoritative_connection_status"] = json.dumps(authoritative_status, indent=2)

    if "stripe" in providers and _prompt_mentions_revenue(user_prompt):
        try:
            stripe_snapshot = await _build_stripe_prompt_snapshot(
                client=await get_business_stripe_client(db, business_profile_id=business_profile_id),
                month_key=str(ctx.get("month_key") or ctx.get("monthKey") or "").strip() or None,
            )
            if stripe_snapshot:
                snapshots.append(stripe_snapshot)
            else:
                statuses.append("stripe_connected_no_visible_revenue_data")
        except StripeDataClientError as exc:
            logger.info(
                "Business provider stripe snapshot unavailable business_profile_id=%s reason=%s",
                business_profile_id,
                exc.message,
            )
            statuses.append(f"stripe_error:{exc.message}")

    if "attio" in providers and (_prompt_mentions_crm(user_prompt) or bool(_context_company_candidate(ctx))):
        try:
            attio_snapshot = await _build_attio_prompt_snapshot(
                db=db,
                business_profile_id=business_profile_id,
                context=ctx,
            )
            if attio_snapshot:
                snapshots.append(attio_snapshot)
            elif _context_company_candidate(ctx):
                statuses.append("attio_connected_no_company_match")
        except AttioClientError as exc:
            logger.info(
                "Business provider attio snapshot unavailable business_profile_id=%s reason=%s",
                business_profile_id,
                exc.message,
            )
            statuses.append(f"attio_error:{exc.message}")

    if snapshots:
        ctx["live_business_provider_snapshot"] = json.dumps({"providers": snapshots}, indent=2)
    if statuses:
        ctx["live_business_provider_snapshot_status"] = " | ".join(statuses)
    return ctx
