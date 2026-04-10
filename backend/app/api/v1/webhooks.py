"""
Webhook utilities.

Generic provider webhook handling was removed from this API, but public webhook
receivers still live here when a provider needs an app-domain endpoint that
proxies into a tool-side service.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict

import httpx
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import cast, String, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.websocket import broadcast_task_created
from app.core.config import settings
from app.models.business_settings import BusinessSettings
from app.models.integration import IntegrationConnection
from app.models.task import SourceStatus, Task, TaskStatus, TaskType
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.tool_endpoint_resolver import resolve_tool_base_url

logger = logging.getLogger(__name__)
router = APIRouter()

DEPRECATED_PROVIDER_KEYS = {"sage", "meta"}
PROVIDER_DEFAULTS: Dict[str, Dict[str, bool]] = {
    "xero": {"enabled": True},
    "quickbooks": {"enabled": True},
    "free_agent": {"enabled": True},
    "truelayer": {"enabled": True},
    "plaid": {"enabled": True},
    "gmail": {"enabled": True},
    "outlook": {"enabled": False},
    "github_mcp": {"enabled": True},
    "linear_mcp": {"enabled": True},
    "notion_mcp": {"enabled": True},
}


def _default_provider_enabled(provider: str) -> bool:
    return bool(PROVIDER_DEFAULTS.get(provider, {}).get("enabled", False))


def task_to_broadcast_dict(task: Task) -> dict:
    return {
        "id": str(task.id),
        "task_type": task.task_type,
        "summary": task.summary,
        "status": task.status,
        "confidence_score": task.confidence_score,
        "extracted_data": task.extracted_data,
        "business_profile_id": str(task.business_profile_id) if task.business_profile_id else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "verified_at": task.verified_at.isoformat() if task.verified_at else None,
        "verified_by": str(task.verified_by) if task.verified_by else None,
        "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
        "source_status": task.source_status or "active",
    }


async def _business_integrations_enabled(db: AsyncSession, business_profile_id) -> bool:
    result = await db.execute(
        select(BusinessSettings.integrations_enabled).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    enabled_value = result.scalar_one_or_none()
    return True if enabled_value is None else bool(enabled_value)


def _normalize_provider_overrides(raw_value: Any) -> Dict[str, bool]:
    if not isinstance(raw_value, dict):
        return {}
    cleaned: Dict[str, bool] = {}
    for key, value in raw_value.items():
        provider = str(key).strip()
        if not provider or provider in DEPRECATED_PROVIDER_KEYS:
            continue
        cleaned[provider] = bool(value)
    return cleaned


async def _business_provider_enabled(db: AsyncSession, business_profile_id, provider: str) -> bool:
    result = await db.execute(
        select(BusinessSettings.integration_provider_overrides).where(
            BusinessSettings.business_profile_id == business_profile_id
        )
    )
    raw_value = result.scalar_one_or_none()
    overrides = _normalize_provider_overrides(raw_value)
    return overrides.get(provider, _default_provider_enabled(provider))


def _quickbooks_webhook_forward_headers(request: Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    signature = str(request.headers.get("intuit-signature") or "").strip()
    if signature:
        headers["intuit-signature"] = signature
    content_type = str(request.headers.get("content-type") or "").strip()
    if content_type:
        headers["content-type"] = content_type
    return headers


async def _forward_quickbooks_webhook(payload_bytes: bytes, headers: dict[str, str]) -> dict[str, Any]:
    base = resolve_tool_base_url(settings.ACCOUNTINGCLI_URL)
    api_key = str(settings.ACCOUNTINGCLI_INTERNAL_API_KEY or "").strip()
    if not base:
        raise HTTPException(status_code=503, detail="AccountingCLI is not configured")
    if not api_key:
        raise HTTPException(status_code=503, detail="ACCOUNTINGCLI_INTERNAL_API_KEY not configured")

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{base.rstrip('/')}/webhooks/quickbooks",
                content=payload_bytes,
                headers={
                    **headers,
                    "X-Internal-API-Key": api_key,
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"QuickBooks webhook forward failed: {exc}") from exc

    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        detail: Any
        try:
            detail = response.json()
        except ValueError:
            detail = response.text
        raise HTTPException(
            status_code=response.status_code,
            detail=f"QuickBooks webhook forward failed: {detail}",
        ) from exc

    try:
        payload = response.json()
        if isinstance(payload, dict):
            return payload
    except ValueError:
        pass
    return {"status": "ok"}


@router.post("/quickbooks")
async def handle_quickbooks_webhook(request: Request) -> dict[str, Any]:
    """
    Public QuickBooks webhook receiver.

    Intuit calls the API domain. The API forwards the raw signed request to
    accountingcli, which owns QuickBooks signature verification and idempotent
    forwarding.
    """
    payload_bytes = await request.body()
    logger.info(
        "QuickBooks webhook received: bytes=%s signature_present=%s",
        len(payload_bytes),
        bool(str(request.headers.get("intuit-signature") or "").strip()),
    )
    if payload_bytes:
        try:
            payload_json = json.loads(payload_bytes.decode("utf-8"))
        except Exception:
            payload_json = None
        if isinstance(payload_json, dict):
            notifications = payload_json.get("eventNotifications") or []
            first_realm = str(((notifications[0] if notifications else {}) or {}).get("realmId") or "").strip()
            if first_realm:
                logger.info("QuickBooks webhook realm=%s notifications=%s", first_realm, len(notifications))
    return await _forward_quickbooks_webhook(
        payload_bytes,
        _quickbooks_webhook_forward_headers(request),
    )


async def create_tasks_from_bank_transactions(db: AsyncSession, connection: IntegrationConnection) -> int:
    """Fetch bank transactions from the active accountingcli-backed provider and create tasks."""
    if connection.provider in DEPRECATED_PROVIDER_KEYS:
        logger.info(
            "Skipping task creation for deprecated integration provider=%s connection=%s",
            connection.provider,
            connection.id,
        )
        return 0

    if not bool(getattr(connection, "enabled", True)):
        logger.info(
            "Skipping task creation for disabled integration connection=%s business=%s",
            connection.id,
            connection.business_profile_id,
        )
        return 0

    if not await _business_integrations_enabled(db, connection.business_profile_id):
        logger.info(
            "Skipping task creation because business integrations are disabled connection=%s business=%s",
            connection.id,
            connection.business_profile_id,
        )
        return 0

    if not await _business_provider_enabled(db, connection.business_profile_id, connection.provider):
        logger.info(
            "Skipping task creation because provider is disabled for business connection=%s provider=%s",
            connection.id,
            connection.provider,
        )
        return 0

    if not _default_provider_enabled(connection.provider):
        logger.info(
            "Skipping task creation because provider is disabled at platform level connection=%s provider=%s",
            connection.id,
            connection.provider,
        )
        return 0

    source = str(getattr(connection, "source", "") or "").strip().lower()
    if source != "accountingcli":
        logger.info(
            "Skipping legacy integration sync task creation connection=%s provider=%s source=%s",
            connection.id,
            connection.provider,
            source or "unknown",
        )
        return 0

    owner_user_id = str(connection.connected_by or "").strip()
    if not owner_user_id:
        logger.info(
            "Skipping accountingcli sync task creation without connected owner connection=%s provider=%s",
            connection.id,
            connection.provider,
        )
        return 0

    base = resolve_tool_base_url(settings.ACCOUNTINGCLI_URL)
    api_key = str(settings.ACCOUNTINGCLI_INTERNAL_API_KEY or "").strip()
    if not base or not api_key:
        logger.warning("AccountingCLI is not configured; cannot fetch bank transactions for %s", connection.id)
        return 0

    tasks_created = 0
    created_tasks: list[Task] = []
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        connection.business_profile_id,
        "finance",
    )

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.get(
                f"{base.rstrip('/')}/internal/data/bank-transactions",
                headers={"X-Internal-API-Key": api_key},
                params={
                    "business_profile_id": str(connection.business_profile_id),
                    "provider": connection.provider,
                    "user_id": owner_user_id,
                },
            )
            response.raise_for_status()
            transactions = response.json()

        if not isinstance(transactions, list):
            transactions = []
        logger.info("Fetched %s bank transactions for connection %s", len(transactions), connection.id)

        for txn in transactions:
            if not isinstance(txn, dict):
                continue
            txn_id = txn.get("provider_transaction_id") or txn.get("id") or txn.get("url")
            if not txn_id:
                continue
            txn_id = str(txn_id)

            existing = await db.execute(
                select(Task).where(
                    Task.business_profile_id == connection.business_profile_id,
                    cast(Task.extracted_data["provider"], String) == connection.provider,
                    cast(Task.extracted_data["provider_transaction_id"], String) == txn_id,
                )
            )
            if existing.scalar_one_or_none():
                continue

            amount = txn.get("amount")
            currency = str(txn.get("currency") or "GBP")
            contact_name = str(txn.get("contact_name") or txn.get("counterparty") or "Unknown")
            bank_account_name = str(txn.get("bank_account_name") or txn.get("bank_account") or "") or None
            total_amount = float(amount or 0)
            direction = "payment" if total_amount < 0 else "receipt"
            summary = f"Review {connection.provider} {direction} {currency} {abs(total_amount):.2f} - {contact_name}"

            task = Task(
                task_type=TaskType.BANK_TRANSACTION.value,
                summary=summary,
                status=TaskStatus.LEASED.value,
                confidence_score=0.1,
                business_profile_id=connection.business_profile_id,
                source_connection_id=connection.id,
                source_status=SourceStatus.ACTIVE.value,
                audit_mode_preference=audit_mode_preference,
                extracted_data={
                    "provider": connection.provider,
                    "provider_transaction_id": txn_id,
                    "transaction_type": str(txn.get("transaction_type") or "UNKNOWN"),
                    "contact_name": contact_name,
                    "contact_id": txn.get("contact_id"),
                    "amount": total_amount,
                    "currency": currency,
                    "date": txn.get("transaction_date") or txn.get("date"),
                    "reference": txn.get("reference"),
                    "bank_account": bank_account_name,
                    "line_items": txn.get("line_items") or [],
                    "source": "accountingcli_sync",
                    "needs_context": True,
                    "raw_transaction": txn.get("raw") or txn,
                },
            )
            db.add(task)
            created_tasks.append(task)
            tasks_created += 1

        await db.flush()
        profile_id = str(connection.business_profile_id) if connection.business_profile_id else None
        if profile_id:
            for task in created_tasks:
                await db.refresh(task)
                await broadcast_task_created(profile_id, task_to_broadcast_dict(task))
                if settings.CHOREO_ENABLED and task.confidence_score < 50:
                    try:
                        from app.services.choreo_worker import emit_ingestion_event
                        await emit_ingestion_event(str(task.id), profile_id, db=db)
                    except Exception as exc:
                        logger.warning("Failed to enqueue ingestion event for task %s: %s", task.id, exc)

        logger.info(
            "Created %s tasks from bank transactions for business %s",
            tasks_created,
            connection.business_profile_id,
        )
        return tasks_created
    except Exception as exc:
        logger.error("Error creating tasks from bank transactions: %s", exc)
        return 0
