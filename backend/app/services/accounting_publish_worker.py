from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy import and_, or_, select, update

from app.core.config import settings
from app.core.database import get_async_session
from app.models.finance_documents import FinanceDocument
from app.models.integration import ConnectionSource, IntegrationConnection
from app.models.task import Task, TaskStatus, TaskType
from app.services import durable_sessions as ds
from app.services.choreo_runtime import choreo
from app.services.supabase_storage import supabase_storage_service
from app.services.tool_runtime.accounting_adapter import AccountingToolAdapter
from app.services.tool_runtime.base import ToolIntent
from app.services.tool_connection_state import sync_accounting_projection_from_tool_truth
from app.services.bookkeeper_constants import BookkeeperTerminalState

logger = logging.getLogger(__name__)

LEASE_DURATION_SECONDS = int(getattr(settings, "BOOKKEEPER_LEASE_DURATION_SECONDS", 600) or 600)
LEASE_HEARTBEAT_SECONDS = max(10, min(60, LEASE_DURATION_SECONDS // 4))
_publish_fork_ids: dict[str, UUID] = {}


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _to_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


def _next_sequence(extracted: dict[str, Any], key: str) -> int:
    raw = extracted.get(key)
    seq = 0
    if isinstance(raw, int):
        seq = raw
    elif isinstance(raw, str) and raw.isdigit():
        seq = int(raw)
    seq += 1
    extracted[key] = seq
    return seq


def _is_publish_endpoint_404(error_text: str) -> bool:
    lowered = _to_text(error_text).lower()
    if "404" not in lowered:
        return False
    return "/internal/publish/" in lowered or "internal/publish" in lowered


def _is_publish_upstream_error(error_text: str) -> bool:
    lowered = _to_text(error_text).lower()
    if not lowered:
        return False

    # Preserve original strong signal from adapter endpoint errors.
    has_internal_publish_path = "/internal/publish/" in lowered or "internal/publish" in lowered

    # Some wrappers normalize the error and drop the path segment.
    # Keep fallback deterministic when the failure still clearly belongs
    # to accounting publish execution.
    has_publish_context = has_internal_publish_path or any(
        marker in lowered
        for marker in (
            "accounting publish",
            "accounting-publish",
            "publish_invoice",
            "tool accounting failed",
        )
    )

    # Adapter errors include HTTP status snippets, but wrappers may emit either
    # "(502)" or "status code 502". Accept both forms.
    has_upstream_http_error = any(
        code in lowered
        for code in (
            "(500)",
            "(502)",
            "(503)",
            "(504)",
            "(401)",
            "(403)",
            "status code 500",
            "status code 502",
            "status code 503",
            "status code 504",
            "status code 401",
            "status code 403",
        )
    )

    indicators = (
        "failed to refresh",
        "failed to refresh xero token",
        "connect/token",
        "invalid_grant",
        "invalid_client",
        "oauth",
        "missing xero tenant_id",
        "no xero connection",
    )
    has_auth_or_provider_signal = any(token in lowered for token in indicators)

    if has_internal_publish_path and (has_upstream_http_error or has_auth_or_provider_signal):
        return True
    if has_publish_context and has_auth_or_provider_signal:
        return True
    # Last-resort: preserve fallback on explicit wrapped accounting tool HTTP failures.
    if "tool accounting failed" in lowered and has_upstream_http_error:
        return True
    return False


def _is_publish_auth_error(error_text: str) -> bool:
    lowered = _to_text(error_text).lower()
    if not lowered:
        return False
    return any(
        marker in lowered
        for marker in (
            "accounting_reauth_required:",
            "failed to refresh",
            "failed to refresh xero token",
            "connect/token",
            "invalid_grant",
            "invalid_client",
            "no xero connection",
            "no quickbooks connection",
            "no free_agent connection",
            "reauth_required",
        )
    )


def _bookkeeping_mode(extracted: Any) -> str:
    if not isinstance(extracted, dict):
        return "browser"
    raw = _to_text(extracted.get("bookkeeping_mode")).lower()
    if raw in {"api_publish", "api", "publish"}:
        return "api_publish"
    return "browser"


def _normalize_date(value: Any) -> str | None:
    text = _to_text(value)
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    if " " in text:
        text = text.split(" ", 1)[0]
    return text or None


def _first_line_description(line_items: Any) -> str | None:
    if not isinstance(line_items, list):
        return None
    for item in line_items:
        if not isinstance(item, dict):
            continue
        description = _to_text(item.get("description") or item.get("name"))
        if description:
            return description
    return None


def _collect_line_items(extracted: dict[str, Any]) -> list[dict[str, Any]]:
    raw = extracted.get("line_items")
    items: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            amount = _to_float(entry.get("amount") or entry.get("line_amount") or entry.get("line_total"))
            quantity = _to_float(entry.get("quantity") or entry.get("qty"))
            unit_amount = _to_float(entry.get("unit_amount") or entry.get("unit_price") or entry.get("price"))
            if amount is None and quantity is not None and unit_amount is not None:
                amount = quantity * unit_amount
            items.append(
                {
                    "description": _to_text(entry.get("description") or entry.get("name")) or None,
                    "amount": amount,
                    "quantity": quantity,
                    "unit_amount": unit_amount,
                    "account_code": _to_text(entry.get("account_code") or entry.get("account_category")) or None,
                    "tax_code": _to_text(entry.get("tax_code") or entry.get("tax_type")) or None,
                    "tax": _to_float(entry.get("tax")),
                }
            )
    if items:
        return items

    amount = _to_float(extracted.get("amount"))
    return [
        {
            "description": _to_text(extracted.get("description")) or None,
            "amount": amount,
            "quantity": 1.0 if amount is not None else None,
            "unit_amount": amount,
            "account_code": _to_text(extracted.get("account_code")) or None,
            "tax_code": _to_text(extracted.get("tax_code")) or None,
            "tax": _to_float(extracted.get("tax")),
        }
    ]


def _collect_evidence_document_ids(extracted: Any) -> list[str]:
    if not isinstance(extracted, dict):
        return []
    out: set[str] = set()

    def _push(value: Any) -> None:
        text = _to_text(value)
        if text:
            out.add(text)

    for key in ("input_document_id", "output_csv_document_id", "output_json_document_id"):
        _push(extracted.get(key))
    evidence = extracted.get("evidence_doc_ids")
    if isinstance(evidence, list):
        for value in evidence:
            _push(value)
    for key in ("matched_invoice", "invoice_details"):
        node = extracted.get(key)
        if not isinstance(node, dict):
            continue
        _push(node.get("document_id"))
        _push(node.get("doc_id"))
        _push(node.get("id"))
        nested = node.get("evidence_doc_ids")
        if isinstance(nested, list):
            for value in nested:
                _push(value)
    return sorted(out)


def _build_publish_payload(extracted: dict[str, Any]) -> dict[str, Any]:
    description = _to_text(extracted.get("description"))
    if not description:
        description = _first_line_description(extracted.get("line_items")) or ""
    invoice_date = _normalize_date(extracted.get("invoice_date") or extracted.get("date"))
    due_on = _normalize_date(extracted.get("due_on") or extracted.get("due_date")) or invoice_date

    payload: dict[str, Any] = {
        "vendor": _to_text(
            extracted.get("vendor")
            or extracted.get("vendor_name")
            or extracted.get("contact_name")
            or extracted.get("payee")
        )
        or None,
        "contact_id": _to_text(extracted.get("contact_id")) or None,
        "invoice_number": _to_text(extracted.get("invoice_number") or extracted.get("invoice_id")) or None,
        "reference": _to_text(extracted.get("reference")) or None,
        "invoice_date": invoice_date,
        "due_on": due_on,
        "amount": _to_float(extracted.get("amount")),
        "currency": (_to_text(extracted.get("currency") or extracted.get("currency_code")).upper() or None),
        "description": description or None,
        "account_code": _to_text(extracted.get("account_code")) or None,
        "account_name": _to_text(
            extracted.get("account_name")
            or extracted.get("category")
            or extracted.get("category_name")
        )
        or None,
        "tax": _to_float(extracted.get("tax")),
        "tax_code": _to_text(extracted.get("tax_code") or extracted.get("tax_type")) or None,
        "vat_number": _to_text(extracted.get("vat_number") or extracted.get("vat_no") or extracted.get("tax_number"))
        or None,
        "line_items": _collect_line_items(extracted),
        "evidence_document_ids": _collect_evidence_document_ids(extracted),
    }
    return payload


def _is_admin_test_injection(extracted: dict[str, Any]) -> bool:
    source = _to_text(extracted.get("source")).lower()
    return bool(extracted.get("is_test_data")) or source in {
        "admin_test_injection",
        "admin_manual_injection",
    }


def _normalize_bank_account_for_provider(
    *,
    provider: str,
    extracted: dict[str, Any],
    bank_account: str | None,
) -> str | None:
    normalized = _to_text(bank_account) or None
    if provider == "xero" and _is_admin_test_injection(extracted):
        if not normalized or normalized == "Test Bank Account":
            return str(getattr(settings, "XERO_ADMIN_TEST_DEFAULT_BANK_ACCOUNT", "Mettle") or "Mettle")
    return normalized


def _normalize_publish_payload_for_provider(
    *,
    provider: str,
    extracted: dict[str, Any],
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = dict(payload)
    payment = dict(normalized.get("payment") or {}) if isinstance(normalized.get("payment"), dict) else None

    if provider == "xero":
        # Xero validates tax type against the chart-of-accounts default.
        # Keep task/UI tax data for auditability, but let Xero infer bill tax
        # from the account's configured default tax type.
        normalized.pop("tax_code", None)
        for item in normalized.get("line_items") or []:
            if isinstance(item, dict):
                item.pop("tax_code", None)
                item.pop("tax_type", None)

    if payment is not None:
        bank_account = _normalize_bank_account_for_provider(
            provider=provider,
            extracted=extracted,
            bank_account=payment.get("bank_account"),
        )
        if bank_account:
            payment["bank_account"] = bank_account
        else:
            payment.pop("bank_account", None)
        normalized["payment"] = payment

    return normalized


def _payment_requested(payload: dict[str, Any]) -> bool:
    payment = payload.get("payment")
    if isinstance(payment, dict):
        return bool(payment.get("mark_paid", True))
    return bool(payload.get("mark_paid"))


def _existing_paid_payment(prepared: dict[str, Any]) -> dict[str, Any] | None:
    payment = prepared.get("existing_payment")
    if not isinstance(payment, dict):
        return None
    if _to_text(payment.get("status")).lower() != "paid":
        return None
    return dict(payment)


def _has_account_routing(payload: dict[str, Any]) -> bool:
    if _to_text(payload.get("account_code")):
        return True
    for item in payload.get("line_items") or []:
        if isinstance(item, dict) and _to_text(item.get("account_code")):
            return True
    return False


def _payment_status(result: dict[str, Any]) -> str | None:
    payment = result.get("payment")
    if not isinstance(payment, dict):
        return None
    return _to_text(payment.get("status")).lower() or None


def _count_uploaded_attachments(result: dict[str, Any]) -> tuple[int, int]:
    uploaded = 0
    failed = 0
    for entry in result.get("attachments") or []:
        if not isinstance(entry, dict):
            continue
        status = _to_text(entry.get("status")).lower()
        if status == "uploaded":
            uploaded += 1
        elif status:
            failed += 1
    return uploaded, failed


def _build_publish_trace_payload(prepared: dict[str, Any]) -> dict[str, Any]:
    payload = prepared.get("payload") if isinstance(prepared.get("payload"), dict) else {}
    payment = prepared.get("payment") if isinstance(prepared.get("payment"), dict) else {}
    return {
        "step": "accounting_publish_prepare",
        "provider": prepared.get("provider"),
        "vendor": payload.get("vendor"),
        "invoice_number": payload.get("invoice_number"),
        "account_code": payload.get("account_code"),
        "bank_account": payment.get("bank_account"),
        "attachments_requested": len(payload.get("attachments") or []),
        "payment_requested": bool(payment),
    }


async def _build_attachment_payload(
    *,
    business_profile_id: str,
    document_ids: list[str],
) -> list[dict[str, Any]]:
    attachments: list[dict[str, Any]] = []
    unique_ids: list[UUID] = []
    seen: set[UUID] = set()
    for raw in document_ids:
        try:
            doc_id = UUID(str(raw))
        except Exception:
            continue
        if doc_id in seen:
            continue
        seen.add(doc_id)
        unique_ids.append(doc_id)
    if not unique_ids:
        return attachments

    async with get_async_session() as db:
        result = await db.execute(
            select(FinanceDocument).where(
                FinanceDocument.business_profile_id == UUID(str(business_profile_id)),
                FinanceDocument.id.in_(unique_ids),
            )
        )
        docs = result.scalars().all()

    for doc in docs:
        signed_url = await supabase_storage_service.create_signed_url(
            bucket=doc.bucket,
            key=doc.storage_key,
            expires_in_seconds=max(300, min(int(getattr(settings, "FINANCE_DOCUMENTS_SIGNED_URL_TTL_SECONDS", 900) or 900), 3600)),
            download=True,
        )
        access_url = signed_url or supabase_storage_service.build_public_object_url(bucket=doc.bucket, key=doc.storage_key)
        if not access_url:
            continue
        attachments.append(
            {
                "document_id": str(doc.id),
                "url": access_url,
                "filename": os.path.basename(doc.storage_key or "") or f"{doc.id}",
                "content_type": doc.content_type or "application/octet-stream",
                "kind": doc.document_kind,
            }
        )
    return attachments


def _build_payment_payload(extracted: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any] | None:
    amount = _to_float(extracted.get("amount"))
    bank_account = _to_text(extracted.get("bank_account"))
    payment_date = _normalize_date(extracted.get("date") or extracted.get("invoice_date"))
    if amount is None or not bank_account:
        return None
    return {
        "mark_paid": True,
        "amount": amount,
        "payment_date": payment_date,
        "bank_account": bank_account,
        "reference": _to_text(payload.get("reference") or payload.get("invoice_number")) or None,
    }


def _idempotency_fingerprint(
    *,
    task_id: str,
    provider: str,
    owner_user_id: str,
    payload: dict[str, Any],
) -> str:
    digest_payload = {
        "task_id": task_id,
        "provider": provider,
        "owner_user_id": owner_user_id,
        "invoice_number": payload.get("invoice_number"),
        "reference": payload.get("reference"),
        "amount": payload.get("amount"),
        "currency": payload.get("currency"),
        "invoice_date": payload.get("invoice_date"),
        "vendor": payload.get("vendor"),
    }
    encoded = json.dumps(digest_payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:24]


async def _emit_trace(task_id: str, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
    try:
        task_uuid = UUID(str(task_id))
    except Exception:
        return

    try:
        async with get_async_session() as db:
            fork_id = _publish_fork_ids.get(task_id)
            fork = await ds.get_fork(db, fork_id=fork_id) if fork_id else None
            if not fork:
                fork = await ds.get_latest_fork(db, session_id=task_uuid)
                if not fork:
                    fork = await ds.create_fork(
                        db,
                        session_id=task_uuid,
                        created_by="accounting-publish-worker",
                        reason="accounting_publish",
                    )
                    await db.flush()
                _publish_fork_ids[task_id] = fork.id

            await ds.append_event(
                db,
                session_id=task_uuid,
                fork_id=fork.id,
                event_type=event_type,
                payload=payload or {},
                actor_type="worker",
                actor_id="accounting-publish-worker",
            )
            await db.commit()
    except Exception:
        logger.exception("Failed to append durable trace event for task_id=%s event=%s", task_id, event_type)


async def _resolve_task_connection_context(task: Task) -> tuple[str | None, str | None]:
    provider = None
    owner_user_id = None

    extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
    provider = _to_text(extracted.get("accounting_provider") or extracted.get("provider")).lower() or None
    owner_user_id = _to_text(
        extracted.get("accounting_connection_owner_user_id")
        or extracted.get("source_connection_user_id")
        or extracted.get("source_connection_owner_user_id")
    ) or None

    if task.source_connection_id:
        async with get_async_session() as db:
            connection = await db.get(IntegrationConnection, task.source_connection_id)
            if connection:
                connection_source = _to_text(connection.source).lower() or ConnectionSource.LEGACY.value
                if (
                    connection_source == ConnectionSource.TRUELAYER.value
                    and provider
                    and provider in {"xero", "quickbooks", "free_agent"}
                ):
                    owner_user_id = owner_user_id or (str(connection.connected_by) if connection.connected_by else None)
                else:
                    provider = _to_text(connection.provider).lower() or provider
                    owner_user_id = str(connection.connected_by) if connection.connected_by else owner_user_id

    return provider, owner_user_id


async def _load_publish_task(task_id: str) -> Optional[Dict[str, Any]]:
    async with get_async_session() as db:
        now = datetime.utcnow()
        try:
            await db.execute(
                update(Task)
                .where(
                    and_(
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        Task.status == TaskStatus.LEASED.value,
                        Task.lease_id.is_not(None),
                        or_(
                            Task.lease_expires_at.is_(None),
                            Task.lease_expires_at < now,
                        ),
                    )
                )
                .values(
                    status=TaskStatus.BOOKKEEPING.value,
                    lease_id=None,
                    leased_by=None,
                    leased_at=None,
                    lease_expires_at=None,
                )
            )
            await db.commit()

            result = await db.execute(
                select(Task)
                .where(
                    and_(
                        Task.id == UUID(task_id),
                        Task.task_type == TaskType.BOOKKEEPING.value,
                        or_(Task.status == TaskStatus.BOOKKEEPING.value, Task.status == TaskStatus.LEASED.value),
                        Task.attempt_count < Task.max_attempts,
                        Task.deleted_at.is_(None),
                    )
                )
                .with_for_update(skip_locked=True)
            )
            task = result.scalar_one_or_none()
            if not task:
                return None

            extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
            if _bookkeeping_mode(extracted) != "api_publish":
                logger.info("Task %s is not in api_publish mode; skipping accounting publish worker", task_id)
                return None

            task.status = TaskStatus.LEASED.value
            task.lease_id = uuid.uuid4()
            task.leased_by = "accounting-publish-worker"
            task.leased_at = now
            task.lease_expires_at = now + timedelta(seconds=LEASE_DURATION_SECONDS)
            task.attempt_count += 1
            task.last_attempt_at = now
            await db.commit()
            await db.refresh(task)

            provider, owner_user_id = await _resolve_task_connection_context(task)

            return {
                "id": str(task.id),
                "business_profile_id": str(task.business_profile_id),
                "source_connection_id": str(task.source_connection_id) if task.source_connection_id else None,
                "attempt_count": int(task.attempt_count or 0),
                "max_attempts": int(task.max_attempts or 0),
                "provider": provider,
                "owner_user_id": owner_user_id,
                "extracted_data": extracted,
            }
        except Exception:
            await db.rollback()
            logger.exception("Failed loading accounting publish task %s", task_id)
            return None


def _start_task_lease_heartbeat(task_id: str, leased_by: str) -> asyncio.Task:
    async def _heartbeat() -> None:
        try:
            while True:
                await asyncio.sleep(LEASE_HEARTBEAT_SECONDS)
                async with get_async_session() as db:
                    now = datetime.utcnow()
                    result = await db.execute(
                        update(Task)
                        .where(
                            and_(
                                Task.id == UUID(task_id),
                                Task.status == TaskStatus.LEASED.value,
                                Task.leased_by == leased_by,
                            )
                        )
                        .values(
                            lease_expires_at=now + timedelta(seconds=LEASE_DURATION_SECONDS),
                        )
                    )
                    await db.commit()
                    if result.rowcount == 0:
                        return
        except asyncio.CancelledError:
            return

    return asyncio.create_task(_heartbeat())


async def _mark_publish_running(
    task_id: str,
    *,
    idempotency_key: str,
    provider: str,
    payload: dict[str, Any],
) -> None:
    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            return
        extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        publish_meta = dict(extracted.get("accounting_publish") or {})
        publish_meta.update(
            {
                "status": "running",
                "provider": provider,
                "mode": "api_publish",
                "idempotency_key": idempotency_key,
                "last_started_at": datetime.utcnow().isoformat(),
                "payload_preview": {
                    "vendor": payload.get("vendor"),
                    "invoice_number": payload.get("invoice_number"),
                    "reference": payload.get("reference"),
                    "amount": payload.get("amount"),
                    "currency": payload.get("currency"),
                },
            }
        )
        extracted["accounting_publish"] = publish_meta
        task.extracted_data = extracted
        await db.commit()


async def _prepare_publish_request(task_data: Dict[str, Any]) -> Dict[str, Any]:
    task_id = _to_text(task_data.get("id"))
    business_profile_id = _to_text(task_data.get("business_profile_id"))
    extracted = dict(task_data.get("extracted_data") or {})
    provider = _to_text(task_data.get("provider")).lower()
    owner_user_id = _to_text(task_data.get("owner_user_id"))

    if not provider:
        raise RuntimeError("Missing accounting provider for publish")
    if provider not in {"xero", "quickbooks", "free_agent"}:
        raise RuntimeError(f"Unsupported accounting provider for publish: {provider}")
    if not owner_user_id:
        raise RuntimeError("Missing connection owner user_id for publish")

    async with get_async_session() as db:
        tool_status = await sync_accounting_projection_from_tool_truth(
            db,
            business_profile_id=business_profile_id,
            provider=provider,
            owner_user_id=owner_user_id,
        )
    if tool_status.status != "connected":
        reason = tool_status.last_error or f"{provider} connection requires reauthentication"
        raise RuntimeError(f"ACCOUNTING_REAUTH_REQUIRED:{reason}")

    payload = _build_publish_payload(extracted)
    payload["attachments"] = await _build_attachment_payload(
        business_profile_id=business_profile_id,
        document_ids=list(payload.get("evidence_document_ids") or []),
    )
    payment_payload = _build_payment_payload(extracted, payload)
    if payment_payload:
        payment_payload = _normalize_publish_payload_for_provider(
            provider=provider,
            extracted=extracted,
            payload={"payment": payment_payload},
        ).get("payment")
    publish_payload = dict(payload)
    if payment_payload and provider == "xero":
        publish_payload["publish_status"] = "AUTHORISED"
    publish_payload = _normalize_publish_payload_for_provider(
        provider=provider,
        extracted=extracted,
        payload=publish_payload,
    )
    if not _has_account_routing(publish_payload):
        raise RuntimeError("Missing account code for accounting publish")
    idempotency_key = _to_text((extracted.get("accounting_publish") or {}).get("idempotency_key"))
    if not idempotency_key:
        idempotency_key = _idempotency_fingerprint(
            task_id=task_id,
            provider=provider,
            owner_user_id=owner_user_id,
            payload=payload,
        )

    existing_publish = extracted.get("accounting_publish")
    existing_payment = (
        dict(existing_publish.get("payment"))
        if isinstance(existing_publish, dict) and isinstance(existing_publish.get("payment"), dict)
        else None
    )
    if isinstance(existing_publish, dict):
        if (
            _to_text(existing_publish.get("idempotency_key")) == idempotency_key
            and _to_text(existing_publish.get("provider_record_id"))
        ):
            replay_result = {
                "published": True,
                "idempotent_replay": True,
                "provider": provider,
                "provider_record_id": _to_text(existing_publish.get("provider_record_id")),
                "reference": _to_text(existing_publish.get("reference")) or None,
                "idempotency_key": idempotency_key,
                "attachments": existing_publish.get("attachments"),
                "payment": existing_payment,
            }
            return {
                "task_id": task_id,
                "business_profile_id": business_profile_id,
                "provider": provider,
                "owner_user_id": owner_user_id,
                "payload": publish_payload,
                "payment": payment_payload,
                "idempotency_key": idempotency_key,
                "idempotent_replay": True,
                "replay_result": replay_result,
                "existing_payment": existing_payment,
            }

    return {
        "task_id": task_id,
        "business_profile_id": business_profile_id,
        "provider": provider,
        "owner_user_id": owner_user_id,
        "payload": publish_payload,
        "payment": payment_payload,
        "idempotency_key": idempotency_key,
        "existing_payment": existing_payment,
    }


async def _execute_publish(prepared: Dict[str, Any]) -> Dict[str, Any]:
    task_id = _to_text(prepared.get("task_id"))
    provider = _to_text(prepared.get("provider")).lower()
    owner_user_id = _to_text(prepared.get("owner_user_id"))
    business_profile_id = _to_text(prepared.get("business_profile_id"))
    payload = dict(prepared.get("payload") or {})
    idempotency_key = _to_text(prepared.get("idempotency_key"))
    replay_result = prepared.get("replay_result")

    if bool(prepared.get("idempotent_replay")) and isinstance(replay_result, dict):
        return replay_result

    await _mark_publish_running(
        task_id,
        idempotency_key=idempotency_key,
        provider=provider,
        payload=payload,
    )

    adapter = AccountingToolAdapter()
    intent = ToolIntent(
        tool="accounting",
        operation="publish_invoice",
        args={
            "business_profile_id": business_profile_id,
            "provider": provider,
            "payload": payload,
            "idempotency_key": idempotency_key,
        },
    )
    response = await adapter.execute(intent, actor_user_id=owner_user_id)
    result = response.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Accounting publish returned an invalid response")
    if not bool(result.get("published")):
        raise RuntimeError(f"Accounting publish failed: {result}")
    provider_record_id = _to_text(result.get("provider_record_id"))
    if not provider_record_id:
        raise RuntimeError("Accounting publish succeeded without provider record id")
    result["idempotency_key"] = idempotency_key
    result["payload_preview"] = {
        "vendor": payload.get("vendor"),
        "invoice_number": payload.get("invoice_number"),
        "reference": payload.get("reference"),
        "amount": payload.get("amount"),
        "currency": payload.get("currency"),
    }
    return result


async def _execute_payment(prepared: Dict[str, Any], publish_result: Dict[str, Any]) -> Dict[str, Any]:
    existing_payment = _existing_paid_payment(prepared)
    if existing_payment:
        existing_payment.setdefault("attempted", True)
        existing_payment["replayed"] = True
        return existing_payment

    payment_payload = prepared.get("payment")
    if not isinstance(payment_payload, dict) or not payment_payload:
        return {"attempted": False, "status": "skipped"}

    provider_record_id = _to_text(publish_result.get("provider_record_id"))
    if not provider_record_id:
        raise RuntimeError("Accounting payment requires provider record id")

    provider = _to_text(prepared.get("provider")).lower()
    owner_user_id = _to_text(prepared.get("owner_user_id"))
    business_profile_id = _to_text(prepared.get("business_profile_id"))
    idempotency_key = _to_text(prepared.get("idempotency_key"))

    adapter = AccountingToolAdapter()
    intent = ToolIntent(
        tool="accounting",
        operation="apply_payment",
        args={
            "business_profile_id": business_profile_id,
            "provider": provider,
            "provider_record_id": provider_record_id,
            "payload": payment_payload,
            "idempotency_key": f"{idempotency_key}:payment" if idempotency_key else None,
        },
    )
    response = await adapter.execute(intent, actor_user_id=owner_user_id)
    result = response.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Accounting payment returned an invalid response")
    status = _to_text(result.get("status")).lower()
    if status != "paid":
        raise RuntimeError(
            f"Accounting publish did not complete paid-state reconciliation (status={status or 'missing'})"
        )
    return result


async def _store_payment_result(task_id: str, payment_result: Dict[str, Any]) -> None:
    async with get_async_session() as db:
        task_result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = task_result.scalar_one_or_none()
        if not task:
            return

        extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        publish_meta = dict(extracted.get("accounting_publish") or {})
        publish_meta["payment"] = payment_result
        if _to_text(payment_result.get("status")).lower() == "paid":
            publish_meta["payment_applied_at"] = datetime.utcnow().isoformat()
        extracted["accounting_publish"] = publish_meta
        task.extracted_data = extracted
        await db.commit()


async def _store_publish_result(
    task_id: str,
    publish_result: Dict[str, Any],
    *,
    payment_requested: bool,
) -> None:
    async with get_async_session() as db:
        task_result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = task_result.scalar_one_or_none()
        if not task:
            return

        extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        publish_meta = dict(extracted.get("accounting_publish") or {})
        publish_meta.update(
            {
                "status": "published_pending_payment" if payment_requested else "published",
                "mode": "api_publish",
                "provider": _to_text(publish_result.get("provider")).lower() or publish_meta.get("provider"),
                "provider_record_id": _to_text(publish_result.get("provider_record_id")) or None,
                "reference": _to_text(publish_result.get("reference")) or None,
                "idempotency_key": _to_text(publish_result.get("idempotency_key")) or publish_meta.get("idempotency_key"),
                "published_at": datetime.utcnow().isoformat(),
                "attachments": publish_result.get("attachments"),
                "result": publish_result,
            }
        )
        extracted["accounting_publish"] = publish_meta
        task.extracted_data = extracted
        await db.commit()


async def _complete_task(task_id: str, publish_result: Dict[str, Any]) -> Dict[str, Any]:
    async with get_async_session() as db:
        task_result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = task_result.scalar_one_or_none()
        if not task:
            return {"status": "missing"}

        extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        original_task_type = _to_text(extracted.get("original_task_type"))
        restored_task_type = (
            original_task_type
            if original_task_type and original_task_type != TaskType.BOOKKEEPING.value
            else TaskType.RECONCILIATION.value
        )

        publish_attempt_count = int(task.attempt_count or 0)
        publish_meta = dict(extracted.get("accounting_publish") or {})
        publish_meta.update(
            {
                "status": "published",
                "mode": "api_publish",
                "provider": _to_text(publish_result.get("provider")).lower() or publish_meta.get("provider"),
                "provider_record_id": _to_text(publish_result.get("provider_record_id")) or None,
                "reference": _to_text(publish_result.get("reference")) or None,
                "idempotency_key": _to_text(publish_result.get("idempotency_key")) or publish_meta.get("idempotency_key"),
                "published_at": datetime.utcnow().isoformat(),
                "publish_attempt_count": publish_attempt_count,
                "attachments": publish_result.get("attachments"),
                "payment": publish_result.get("payment"),
                "result": publish_result,
            }
        )
        extracted["accounting_publish"] = publish_meta

        # Backward-compatibility fields used by existing timelines and detail panels.
        extracted["bookkeeper_result"] = {
            "mode": "api_publish",
            "publish": publish_result,
        }
        extracted["bookkeeper_processed_at"] = datetime.utcnow().isoformat()
        extracted["bookkeeper_publish_success"] = True
        extracted.pop("bookkeeper_error", None)
        extracted.pop("bookkeeper_error_meta", None)
        extracted["bookkeeping_mode"] = "browser"

        # Continue through browser reconciliation after API publish success.
        if bool(getattr(settings, "ACCOUNTING_PUBLISH_CHAIN_BROWSER_RECONCILIATION", True)):
            enqueue_seq = _next_sequence(extracted, "bookkeeping_enqueue_seq")
            extracted["bookkeeper_terminal_state"] = BookkeeperTerminalState.PUBLISHED_API_PENDING_BROWSER_RECONCILIATION
            task.status = TaskStatus.BOOKKEEPING.value
            task.task_type = TaskType.BOOKKEEPING.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            task.completed_at = None
            task.attempt_count = 0
            task.last_attempt_at = None
            task.max_attempts = max(
                int(task.max_attempts or 0),
                int(getattr(settings, "BOOKKEEPER_TASK_MAX_ATTEMPTS", 6) or 6),
            )
            task.extracted_data = extracted
            await db.commit()
            return {
                "status": "handoff_browser",
                "bookkeeping_enqueue_seq": int(enqueue_seq),
                "restored_task_type": restored_task_type,
            }

        # Optional legacy mode: API publish is terminal completion.
        task.status = TaskStatus.APPROVED.value
        task.task_type = restored_task_type
        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        task.completed_at = datetime.utcnow()
        extracted["bookkeeper_success"] = True
        extracted["bookkeeper_terminal_state"] = BookkeeperTerminalState.PUBLISHED_RECONCILIATION_API
        task.extracted_data = extracted
        await db.commit()
        return {"status": "completed"}


async def _handle_publish_failure(task_id: str, error: str) -> Dict[str, Any]:
    async with get_async_session() as db:
        result = await db.execute(select(Task).where(Task.id == UUID(task_id)))
        task = result.scalar_one_or_none()
        if not task:
            return {"status": "missing"}

        extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
        publish_meta = dict(extracted.get("accounting_publish") or {})

        if _is_publish_auth_error(error):
            owner_user_id = (
                _to_text(extracted.get("source_connection_user_id"))
                or _to_text(extracted.get("source_connection_owner_user_id"))
                or None
            )
            provider = _to_text(extracted.get("accounting_provider") or extracted.get("provider")).lower() or None
            if provider and owner_user_id:
                await sync_accounting_projection_from_tool_truth(
                    db,
                    business_profile_id=task.business_profile_id,
                    provider=provider,
                    owner_user_id=owner_user_id,
                )
            publish_meta.update(
                {
                    "status": BookkeeperTerminalState.REAUTH_REQUIRED,
                    "mode": "api_publish",
                    "last_error": error[:500],
                    "retryable": False,
                    "failed_at": datetime.utcnow().isoformat(),
                }
            )
            extracted["accounting_publish"] = publish_meta
            extracted["bookkeeper_error"] = error[:500]
            extracted["bookkeeper_error_meta"] = {
                "blocked_reason": BookkeeperTerminalState.REAUTH_REQUIRED,
                "attempt_count": int(task.attempt_count or 0),
                "retryable": False,
                "captured_at": datetime.utcnow().isoformat(),
            }
            extracted["reauth_required"] = True
            extracted["reauth_handoff_required"] = True
            extracted["needs_context_reason"] = (
                "Accounting connection requires reauthentication before publish can continue. "
                f"Reason: {error[:200]}"
            )
            extracted["bookkeeper_terminal_state"] = BookkeeperTerminalState.REAUTH_REQUIRED
            task.status = TaskStatus.NEEDS_CONTEXT.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            task.last_error = error[:500]
            task.last_error_at = datetime.utcnow()
            task.extracted_data = extracted
            await db.commit()
            return {
                "status": BookkeeperTerminalState.REAUTH_REQUIRED,
                "attempt_count": int(task.attempt_count or 0),
                "max_attempts": int(task.max_attempts or 0),
                "retryable": False,
            }

        endpoint_missing_fallback = bool(getattr(settings, "ACCOUNTING_PUBLISH_FALLBACK_TO_BROWSER_ON_ENDPOINT_404", True)) and _is_publish_endpoint_404(error)
        upstream_error_fallback = bool(getattr(settings, "ACCOUNTING_PUBLISH_FALLBACK_TO_BROWSER_ON_UPSTREAM_ERROR", True)) and _is_publish_upstream_error(error)
        fallback_reason: str | None = None
        if endpoint_missing_fallback:
            fallback_reason = "accounting_publish_endpoint_missing"
        elif upstream_error_fallback:
            fallback_reason = "accounting_publish_upstream_unavailable"

        if fallback_reason:
            enqueue_seq = _next_sequence(extracted, "bookkeeping_enqueue_seq")
            extracted["bookkeeping_mode"] = "browser"
            extracted["bookkeeper_terminal_state"] = BookkeeperTerminalState.API_PUBLISH_FALLBACK_BROWSER
            fallback_status = (
                "skipped_endpoint_missing_fallback_browser"
                if fallback_reason == "accounting_publish_endpoint_missing"
                else "skipped_upstream_error_fallback_browser"
            )
            publish_meta.update(
                {
                    "status": fallback_status,
                    "mode": "api_publish",
                    "last_error": error[:500],
                    "fallback_mode": "browser",
                    "fallback_reason": fallback_reason,
                    "failed_at": datetime.utcnow().isoformat(),
                }
            )
            extracted["accounting_publish"] = publish_meta
            extracted["bookkeeper_error"] = error[:500]
            extracted["bookkeeper_error_meta"] = {
                "blocked_reason": fallback_reason,
                "fallback_mode": "browser",
                "captured_at": datetime.utcnow().isoformat(),
            }
            task.status = TaskStatus.BOOKKEEPING.value
            task.task_type = TaskType.BOOKKEEPING.value
            task.lease_id = None
            task.leased_by = None
            task.leased_at = None
            task.lease_expires_at = None
            task.last_error = error[:500]
            task.last_error_at = datetime.utcnow()
            task.attempt_count = 0
            task.last_attempt_at = None
            task.max_attempts = max(
                int(task.max_attempts or 0),
                int(getattr(settings, "BOOKKEEPER_TASK_MAX_ATTEMPTS", 6) or 6),
            )
            task.extracted_data = extracted
            await db.commit()

            from app.services.bookkeeper_worker import emit_bookkeeping_event

            await emit_bookkeeping_event(
                task_id=str(task.id),
                business_profile_id=str(task.business_profile_id) if task.business_profile_id else None,
                enqueue_seq=int(enqueue_seq),
            )
            return {
                "status": "fallback_browser",
                "attempt_count": int(task.attempt_count or 0),
                "max_attempts": int(task.max_attempts or 0),
                "retryable": True,
                "bookkeeping_enqueue_seq": int(enqueue_seq),
            }

        retryable = bool(task.attempt_count < task.max_attempts)
        enqueue_seq = 0
        if retryable:
            enqueue_seq = _next_sequence(extracted, "accounting_publish_enqueue_seq")
            task.status = TaskStatus.BOOKKEEPING.value
        else:
            task.status = TaskStatus.FAILED.value

        task.lease_id = None
        task.leased_by = None
        task.leased_at = None
        task.lease_expires_at = None
        task.last_error = error[:500]
        task.last_error_at = datetime.utcnow()

        publish_meta.update(
            {
                "status": "retrying" if retryable else "failed",
                "mode": "api_publish",
                "last_error": error[:500],
                "attempt_count": int(task.attempt_count or 0),
                "max_attempts": int(task.max_attempts or 0),
                "retryable": retryable,
                "failed_at": datetime.utcnow().isoformat(),
            }
        )
        extracted["accounting_publish"] = publish_meta
        extracted["bookkeeper_error"] = error[:500]
        extracted["bookkeeper_error_meta"] = {
            "blocked_reason": "accounting_publish_failed",
            "attempt_count": int(task.attempt_count or 0),
            "retryable": retryable,
            "captured_at": datetime.utcnow().isoformat(),
        }
        task.extracted_data = extracted
        await db.commit()

        if retryable and task.business_profile_id:
            await emit_accounting_publish_event(
                task_id=str(task.id),
                business_profile_id=str(task.business_profile_id),
                enqueue_seq=enqueue_seq,
            )

        return {
            "status": "retrying" if retryable else "failed",
            "attempt_count": int(task.attempt_count or 0),
            "max_attempts": int(task.max_attempts or 0),
            "retryable": retryable,
        }


async def _emit_browser_bookkeeping_handoff(
    *,
    task_id: str,
    business_profile_id: str | None,
    enqueue_seq: int,
) -> None:
    from app.services.bookkeeper_worker import emit_bookkeeping_event

    await emit_bookkeeping_event(
        task_id=task_id,
        business_profile_id=business_profile_id,
        enqueue_seq=int(enqueue_seq),
    )


@choreo.function(
    "publish-reconciliation-to-accounting",
    trigger="reconciliation.publish_needed",
    retries=0,
    timeout=int(getattr(settings, "ACCOUNTING_PUBLISH_CHOREO_TIMEOUT_SECONDS", 300) or 300),
    concurrency=int(getattr(settings, "ACCOUNTING_PUBLISH_CHOREO_CONCURRENCY", 10) or 10),
)
async def publish_reconciliation_to_accounting(ctx, step):
    task_id = _to_text(ctx.data.get("task_id"))
    if not task_id:
        return {"outcome": "skipped", "reason": "missing_task_id"}

    heartbeat_task: Optional[asyncio.Task] = None
    try:
        task_data = await step.run("load-task", lambda: _load_publish_task(task_id))
        if not task_data:
            return {"outcome": "skipped", "reason": "task_not_loadable"}

        heartbeat_task = _start_task_lease_heartbeat(task_id, "accounting-publish-worker")

        try:
            async with get_async_session() as db:
                publish_fork = await ds.create_fork(
                    db,
                    session_id=UUID(task_id),
                    created_by="accounting-publish-worker",
                    reason="accounting_publish",
                )
                await db.commit()
                _publish_fork_ids[task_id] = publish_fork.id
        except Exception:
            logger.exception("Failed to create accounting publish fork task_id=%s", task_id)

        await _emit_trace(
            task_id,
            ds.DurableSessionEventTypes.TASK_LEASED,
            {"worker_id": "accounting-publish-worker", "task_type": "bookkeeping", "mode": "api_publish"},
        )
        await _emit_trace(task_id, ds.DurableSessionEventTypes.STEP_STARTED, {"step": "accounting_publish"})

        prepared_publish = await step.run(
            "prepare-accounting-publish",
            lambda: _prepare_publish_request(task_data),
        )
        await _emit_trace(
            task_id,
            ds.DurableSessionEventTypes.STEP_COMPLETED,
            _build_publish_trace_payload(prepared_publish),
        )

        publish_result = await step.run("accounting-publish", lambda: _execute_publish(prepared_publish))
        uploaded_attachments, failed_attachments = _count_uploaded_attachments(publish_result)
        await _emit_trace(
            task_id,
            ds.DurableSessionEventTypes.STEP_COMPLETED,
            {
                "step": "accounting_publish",
                "provider": publish_result.get("provider"),
                "provider_record_id": publish_result.get("provider_record_id"),
                "attachments_uploaded": uploaded_attachments,
                "attachments_failed": failed_attachments,
                "payment_status": _payment_status(publish_result),
            },
        )
        await step.run(
            "store-accounting-publish",
            lambda: _store_publish_result(
                task_id,
                publish_result,
                payment_requested=bool(prepared_publish.get("payment")),
            ),
        )

        combined_result = dict(publish_result)
        payment_result: Dict[str, Any] | None = None
        if prepared_publish.get("payment"):
            payment_result = await step.run(
                "accounting-apply-payment",
                lambda: _execute_payment(prepared_publish, publish_result),
            )
            await step.run(
                "store-accounting-payment",
                lambda: _store_payment_result(task_id, payment_result),
            )
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.STEP_COMPLETED,
                {
                    "step": "accounting_apply_payment",
                    "provider": publish_result.get("provider"),
                    "provider_record_id": publish_result.get("provider_record_id"),
                    "payment_status": _to_text(payment_result.get("status")).lower() or None,
                    "payment_record_id": _to_text(payment_result.get("provider_record_id")) or None,
                    "bank_account": _to_text((prepared_publish.get("payment") or {}).get("bank_account")) or None,
                },
            )
            combined_result["payment"] = payment_result

        completion_result = await step.run("complete-task", lambda: _complete_task(task_id, combined_result))
        await _emit_trace(
            task_id,
            ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
            {
                "gate": "accounting_publish_api",
                "provider": combined_result.get("provider"),
                "provider_record_id": combined_result.get("provider_record_id"),
                "payment_status": _payment_status(combined_result),
            },
        )
        if isinstance(completion_result, dict) and completion_result.get("status") == "handoff_browser":
            enqueue_seq = int(completion_result.get("bookkeeping_enqueue_seq") or 0)
            await step.run(
                "enqueue-browser-reconciliation",
                lambda: _emit_browser_bookkeeping_handoff(
                    task_id=task_id,
                    business_profile_id=_to_text(task_data.get("business_profile_id")) or None,
                    enqueue_seq=enqueue_seq,
                ),
            )
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.STEP_COMPLETED,
                {
                    "step": "accounting_publish_handoff",
                    "next_mode": "browser",
                    "enqueue_seq": enqueue_seq,
                },
            )
            return {
                "outcome": "handoff_browser",
                "task_id": task_id,
                "provider": combined_result.get("provider"),
                "provider_record_id": combined_result.get("provider_record_id"),
                "bookkeeping_enqueue_seq": enqueue_seq,
            }
        return {
            "outcome": "completed",
            "task_id": task_id,
            "provider": combined_result.get("provider"),
            "provider_record_id": combined_result.get("provider_record_id"),
            "payment_status": _payment_status(combined_result),
        }
    except Exception as exc:
        error_text = str(exc)[:500]
        await _emit_trace(
            task_id,
            ds.DurableSessionEventTypes.STEP_FAILED,
            {"step": "accounting_publish", "error": error_text},
        )
        failure = await _handle_publish_failure(task_id, error_text)
        if failure.get("status") == "fallback_browser":
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.RECONCILIATION_GATE_PASSED,
                {"gate": "accounting_publish_fallback_browser", "error": error_text},
            )
            return {
                "outcome": "handoff_browser_fallback",
                "task_id": task_id,
                "error": error_text,
                "failure": failure,
            }
        if failure.get("status") == "failed":
            await _emit_trace(
                task_id,
                ds.DurableSessionEventTypes.RECONCILIATION_GATE_FAILED,
                {"gate": "accounting_publish_api", "error": error_text, "terminal": True},
            )
        return {
            "outcome": "failed",
            "task_id": task_id,
            "error": error_text,
            "failure": failure,
        }
    finally:
        if heartbeat_task and not heartbeat_task.done():
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except Exception:
                pass


async def emit_accounting_publish_event(
    task_id: str,
    business_profile_id: Optional[str],
    *,
    enqueue_seq: Optional[int] = None,
    db=None,
) -> None:
    if enqueue_seq is None and db is not None:
        try:
            task = await db.get(Task, UUID(str(task_id)))
            extracted = (task.extracted_data or {}) if task and isinstance(task.extracted_data, dict) else {}
            raw = extracted.get("accounting_publish_enqueue_seq")
            if isinstance(raw, int):
                enqueue_seq = raw
            elif isinstance(raw, str) and raw.isdigit():
                enqueue_seq = int(raw)
        except Exception:
            enqueue_seq = None
    if enqueue_seq is None:
        enqueue_seq = 0

    await choreo.send(
        "reconciliation.publish_needed",
        {
            "task_id": task_id,
            "business_profile_id": business_profile_id,
            "triggered_at": datetime.utcnow().isoformat(),
            "enqueue_seq": int(enqueue_seq),
        },
        idempotency_key=f"accounting_publish:{task_id}:{int(enqueue_seq)}",
    )
