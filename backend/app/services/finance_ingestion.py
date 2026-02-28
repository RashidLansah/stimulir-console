from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.finance_documents import IngestionRun
from app.models.task import Task

logger = logging.getLogger(__name__)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _to_text(value: Any) -> str:
    return str(value or "").strip()


def _signature_for_task(task: Task, extracted: dict[str, Any]) -> str:
    pieces = [
        str(task.id),
        _to_text(extracted.get("provider")),
        _to_text(extracted.get("provider_transaction_id")),
        _to_text(extracted.get("xero_transaction_id")),
        _to_text(extracted.get("date")),
        _to_text(extracted.get("currency")),
        _to_text(extracted.get("amount")),
        _to_text(extracted.get("description")),
        _to_text(extracted.get("reference")),
        _to_text(extracted.get("doccli_job_id")),
    ]
    payload = "|".join(pieces)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _mail_headers() -> dict[str, str]:
    if not settings.MAILCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.MAILCLI_INTERNAL_API_KEY}


def _accounting_headers() -> dict[str, str]:
    if not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.ACCOUNTINGCLI_INTERNAL_API_KEY}


def _doc_headers() -> dict[str, str]:
    if not settings.DOCCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.DOCCLI_INTERNAL_API_KEY}


def _provider_for_accounting(extracted: dict[str, Any]) -> str | None:
    provider = _to_text(extracted.get("provider")).lower()
    if provider in {"xero", "quickbooks", "free_agent", "sage"}:
        return provider

    source = _to_text(extracted.get("source")).lower()
    if source.startswith("nango_xero"):
        return "xero"

    if extracted.get("xero_transaction_id"):
        return "xero"
    return None


def _mail_query(extracted: dict[str, Any]) -> str:
    tokens: list[str] = []
    for key in ("description", "vendor", "vendor_name", "contact_name", "reference"):
        val = _to_text(extracted.get(key))
        if val:
            tokens.append(val)
    amount = _to_text(extracted.get("amount"))
    if amount:
        tokens.append(amount)
    if not tokens:
        return "invoice OR receipt OR statement"
    return " OR ".join(tokens[:4])


def _extract_existing_doc_ids(extracted: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("input_document_id", "output_csv_document_id", "output_json_document_id"):
        v = extracted.get(key)
        if v:
            out.append(str(v))
    evidence = extracted.get("evidence_doc_ids")
    if isinstance(evidence, list):
        for item in evidence:
            if item:
                out.append(str(item))
    # dedupe stable
    deduped: list[str] = []
    seen: set[str] = set()
    for item in out:
        if item not in seen:
            deduped.append(item)
            seen.add(item)
    return deduped


def _extract_invoice_details(extracted: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("matched_invoice", "invoice_details"):
        candidate = extracted.get(key)
        if isinstance(candidate, dict) and candidate:
            return candidate

    details: dict[str, Any] = {}
    reference = _to_text(extracted.get("reference"))
    if reference:
        details["invoice_number"] = reference
    description = _to_text(extracted.get("description"))
    if description:
        details["description"] = description[:200]
    amount = extracted.get("amount")
    if amount is not None:
        details["amount_found"] = amount
    currency = _to_text(extracted.get("currency"))
    if currency:
        details["currency"] = currency
    return details or None


def _build_ingestion_decision(
    *,
    extracted: dict[str, Any],
    result_meta: dict[str, Any],
    evidence_doc_ids: list[str],
) -> dict[str, Any]:
    mail_meta = result_meta.get("mail") if isinstance(result_meta.get("mail"), dict) else {}
    provider_meta = mail_meta.get("providers") if isinstance(mail_meta.get("providers"), dict) else {}

    total_matches = 0
    total_attachments = 0
    for data in provider_meta.values():
        if not isinstance(data, dict):
            continue
        try:
            total_matches += int(data.get("matches") or 0)
        except Exception:
            pass
        try:
            total_attachments += int(data.get("attachments") or 0)
        except Exception:
            pass

    accounting_meta = result_meta.get("accounting") if isinstance(result_meta.get("accounting"), dict) else {}
    doc_meta = result_meta.get("doccli") if isinstance(result_meta.get("doccli"), dict) else {}

    accounting_matched = bool(accounting_meta.get("matched"))
    doc_found = bool(doc_meta.get("found"))
    invoice_details = _extract_invoice_details(extracted)
    has_invoice_details = bool(invoice_details)

    invoice_found = bool(has_invoice_details or total_attachments > 0 or total_matches > 0)
    invoice_extracted = bool(has_invoice_details or total_attachments > 0)

    confidence = 0.0
    if invoice_found:
        confidence += 0.40
    if invoice_extracted:
        confidence += 0.25
    if total_attachments >= 2:
        confidence += 0.10
    elif total_attachments == 1:
        confidence += 0.05
    if accounting_matched:
        confidence += 0.20
    if doc_found:
        confidence += 0.10
    if len(evidence_doc_ids) >= 3:
        confidence += 0.05
    confidence = round(min(confidence, 0.98), 2)

    skip_research = bool(invoice_found and invoice_extracted and confidence >= 0.75)
    reason_bits: list[str] = []
    if invoice_extracted:
        reason_bits.append("invoice_extracted")
    elif invoice_found:
        reason_bits.append("invoice_found")
    if accounting_matched:
        reason_bits.append("accounting_context")
    if doc_found:
        reason_bits.append("doccli_context")
    decision_reason = ",".join(reason_bits) if reason_bits else "no_evidence"

    match_quality = "exact" if invoice_extracted else ("near" if invoice_found else "no_match")
    tags: list[str] = []
    if invoice_found:
        tags.append("invoice_found")
    if invoice_extracted:
        tags.append("auto_matched")
    if accounting_matched:
        tags.append("context_found")
    if not invoice_found:
        tags.append("needs_context")

    aggregated_result = {
        "overall_confidence": confidence,
        "invoice_found": invoice_found,
        "context_found": accounting_matched,
        "calendar_event_found": False,
        "invoice_details": invoice_details,
        "context_details": extracted.get("accounting_context"),
        "event_details": None,
        "suggested_tags": sorted(set(tags)),
        "all_results": [],
        "match_quality": match_quality,
        "match_reason": decision_reason,
        "candidate_amounts": [],
        "source": "ingestion_agent",
    }

    return {
        "confidence_score": confidence,
        "invoice_found": invoice_found,
        "invoice_extracted": invoice_extracted,
        "skip_research": skip_research,
        "decision_reason": decision_reason,
        "mail_matches": total_matches,
        "mail_attachments": total_attachments,
        "aggregated_result": aggregated_result,
    }


def _normalize_ts(date_value: Any, *, end_of_day: bool = False) -> int | None:
    raw = _to_text(date_value)
    if not raw:
        return None
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.strptime(raw[:10], "%Y-%m-%d").replace(tzinfo=UTC)
            if end_of_day:
                parsed = parsed.replace(hour=23, minute=59, second=59)
        except Exception:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp())


async def _doccli_job_metadata(job_id: str) -> dict[str, Any] | None:
    if not settings.DOCCLI_URL:
        return None
    base = settings.DOCCLI_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(
                f"{base}/internal/bank-statement/jobs/{job_id}",
                headers=_doc_headers(),
            )
        if resp.status_code >= 400:
            return None
        payload = resp.json()
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


async def _mail_search(
    *,
    business_profile_id: str,
    provider: str,
    query: str,
    from_ts: int | None,
    to_ts: int | None,
) -> dict[str, Any]:
    if not settings.MAILCLI_URL:
        return {"provider": provider, "status": "skipped", "matches": []}
    base = settings.MAILCLI_URL.rstrip("/")
    body = {
        "business_profile_id": business_profile_id,
        "provider": provider,
        "query": query,
        "from_ts": from_ts,
        "to_ts": to_ts,
        "max_results": 5,
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{base}/internal/mail/search",
                headers=_mail_headers(),
                json=body,
            )
        if resp.status_code == 404:
            return {"provider": provider, "status": "unsupported", "matches": []}
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            return {"provider": provider, "status": "invalid_response", "matches": []}
        return payload
    except Exception as exc:
        logger.warning("Mail ingestion search failed provider=%s error=%s", provider, exc)
        return {"provider": provider, "status": "error", "error": str(exc), "matches": []}


async def _accounting_context(
    *,
    business_profile_id: str,
    provider: str,
    extracted: dict[str, Any],
) -> dict[str, Any] | None:
    if not settings.ACCOUNTINGCLI_URL or not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        return None
    base = settings.ACCOUNTINGCLI_URL.rstrip("/")
    params: dict[str, Any] = {
        "business_profile_id": business_profile_id,
        "provider": provider,
    }
    date_hint = _to_text(extracted.get("date"))
    if date_hint:
        params["since"] = date_hint[:10]

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.get(
                f"{base}/internal/data/bank-transactions",
                headers=_accounting_headers(),
                params=params,
            )
        resp.raise_for_status()
        rows = resp.json()
        if not isinstance(rows, list):
            return None

        provider_tx_id = _to_text(extracted.get("provider_transaction_id")) or _to_text(extracted.get("xero_transaction_id"))
        date = _to_text(extracted.get("date"))[:10]
        amount = _to_float(extracted.get("amount"))

        def _row_match(row: dict[str, Any]) -> bool:
            if provider_tx_id:
                row_id = _to_text(row.get("provider_transaction_id") or row.get("id"))
                if row_id and row_id == provider_tx_id:
                    return True
            row_date = _to_text(row.get("transaction_date") or row.get("date"))[:10]
            row_amount = _to_float(row.get("amount"))
            if date and row_date and date == row_date and amount is not None and row_amount is not None:
                return abs(row_amount - amount) < 0.0001
            return False

        for row in rows:
            if isinstance(row, dict) and _row_match(row):
                return {
                    "provider": provider,
                    "matched": True,
                    "match": row,
                }
    except Exception as exc:
        logger.warning("Accounting ingestion context failed provider=%s error=%s", provider, exc)
        return None
    return None


async def run_ingestion_for_task(db: AsyncSession, *, task_id: str, business_profile_id: str) -> dict[str, Any]:
    task_uuid = UUID(str(task_id))
    profile_uuid = UUID(str(business_profile_id))
    task_res = await db.execute(
        select(Task).where(
            Task.id == task_uuid,
            Task.business_profile_id == profile_uuid,
            Task.deleted_at.is_(None),
        )
    )
    task = task_res.scalars().first()
    if not task:
        return {"status": "not_found"}

    extracted = dict(task.extracted_data or {})
    signature = _signature_for_task(task, extracted)

    run_res = await db.execute(
        select(IngestionRun).where(
            IngestionRun.task_id == task.id,
            IngestionRun.input_signature == signature,
        )
    )
    run = run_res.scalars().first()
    now = datetime.utcnow()

    if run and run.status in {"completed", "no_match"}:
        run_meta = run.result_meta or {}
        decision = run_meta.get("decision") if isinstance(run_meta, dict) else {}
        if not isinstance(decision, dict):
            decision = {}
        return {
            "status": run.status,
            "ingestion_run_id": str(run.id),
            "task_extracted_data": extracted,
            "result_meta": run_meta,
            "confidence_score": float(decision.get("confidence_score") or extracted.get("ingestion_confidence_score") or 0.0),
            "skip_research": bool(decision.get("skip_research") or extracted.get("ingestion_skip_research")),
            "invoice_found": bool(decision.get("invoice_found") or extracted.get("ingestion_invoice_found")),
            "invoice_extracted": bool(decision.get("invoice_extracted") or extracted.get("ingestion_invoice_extracted")),
            "aggregated_result": decision.get("aggregated_result"),
        }

    if not run:
        run = IngestionRun(
            task_id=task.id,
            business_profile_id=profile_uuid,
            status="running",
            input_signature=signature,
            attempt=1,
            started_at=now,
            result_meta={},
        )
        db.add(run)
    else:
        run.status = "running"
        run.attempt = int(run.attempt or 0) + 1
        run.last_error = None
        run.started_at = now
        run.completed_at = None
        run.result_meta = {}
    await db.flush()

    evidence_doc_ids = _extract_existing_doc_ids(extracted)
    result_meta: dict[str, Any] = {
        "mail": {"providers": {}, "query": None},
        "accounting": {"provider": None, "matched": False},
        "doccli": {"job_id": None, "found": False},
    }

    try:
        doccli_job_id = _to_text(extracted.get("doccli_job_id"))
        if doccli_job_id:
            result_meta["doccli"]["job_id"] = doccli_job_id
            job_meta = await _doccli_job_metadata(doccli_job_id)
            if isinstance(job_meta, dict):
                csv_doc = job_meta.get("output_csv_document_id")
                json_doc = job_meta.get("output_json_document_id")
                for did in (csv_doc, json_doc):
                    if did:
                        evidence_doc_ids.append(str(did))
                if csv_doc or json_doc:
                    result_meta["doccli"]["found"] = True

        provider = _provider_for_accounting(extracted)
        if provider:
            result_meta["accounting"]["provider"] = provider
            ctx = await _accounting_context(
                business_profile_id=business_profile_id,
                provider=provider,
                extracted=extracted,
            )
            if ctx:
                extracted["accounting_context"] = ctx
                result_meta["accounting"]["matched"] = True

        query = _mail_query(extracted)
        result_meta["mail"]["query"] = query
        from_ts = _normalize_ts(extracted.get("date"))
        to_ts = _normalize_ts(extracted.get("date"), end_of_day=True)
        for provider_name in ("gmail", "outlook"):
            search_payload = await _mail_search(
                business_profile_id=business_profile_id,
                provider=provider_name,
                query=query,
                from_ts=from_ts,
                to_ts=to_ts,
            )
            matches = search_payload.get("matches") if isinstance(search_payload, dict) else []
            attachments_count = 0
            if isinstance(matches, list):
                for match in matches:
                    if not isinstance(match, dict):
                        continue
                    for att in match.get("attachments") or []:
                        if not isinstance(att, dict):
                            continue
                        doc_id = att.get("document_id")
                        if doc_id:
                            evidence_doc_ids.append(str(doc_id))
                            attachments_count += 1
            result_meta["mail"]["providers"][provider_name] = {
                "status": search_payload.get("status") if isinstance(search_payload, dict) else "unknown",
                "matches": len(matches) if isinstance(matches, list) else 0,
                "attachments": attachments_count,
            }

        deduped_ids: list[str] = []
        seen: set[str] = set()
        for item in evidence_doc_ids:
            if item and item not in seen:
                deduped_ids.append(item)
                seen.add(item)
        evidence_doc_ids = deduped_ids

        decision = _build_ingestion_decision(
            extracted=extracted,
            result_meta=result_meta,
            evidence_doc_ids=evidence_doc_ids,
        )
        result_meta["decision"] = {
            "confidence_score": decision["confidence_score"],
            "invoice_found": decision["invoice_found"],
            "invoice_extracted": decision["invoice_extracted"],
            "skip_research": decision["skip_research"],
            "decision_reason": decision["decision_reason"],
            "mail_matches": decision["mail_matches"],
            "mail_attachments": decision["mail_attachments"],
            "aggregated_result": decision["aggregated_result"],
        }

        status = "completed" if evidence_doc_ids or result_meta["accounting"]["matched"] else "no_match"
        extracted["ingestion_status"] = status
        extracted["ingestion_run_id"] = str(run.id)
        extracted["evidence_doc_ids"] = evidence_doc_ids
        extracted["ingestion_result_meta"] = result_meta
        extracted["ingestion_confidence_score"] = decision["confidence_score"]
        extracted["ingestion_invoice_found"] = decision["invoice_found"]
        extracted["ingestion_invoice_extracted"] = decision["invoice_extracted"]
        extracted["ingestion_skip_research"] = decision["skip_research"]
        extracted["ingestion_decision_reason"] = decision["decision_reason"]
        extracted["ingestion_aggregated_result"] = decision["aggregated_result"]

        task.extracted_data = extracted
        task.confidence_score = max(float(task.confidence_score or 0.0), float(decision["confidence_score"]))
        run.status = status
        run.completed_at = datetime.utcnow()
        run.result_meta = result_meta
        run.last_error = None
        await db.commit()

        return {
            "status": status,
            "ingestion_run_id": str(run.id),
            "task_extracted_data": extracted,
            "result_meta": result_meta,
            "confidence_score": decision["confidence_score"],
            "skip_research": decision["skip_research"],
            "invoice_found": decision["invoice_found"],
            "invoice_extracted": decision["invoice_extracted"],
            "aggregated_result": decision["aggregated_result"],
        }
    except Exception as exc:
        logger.error("Finance ingestion failed task_id=%s: %s", task_id, exc, exc_info=True)
        extracted["ingestion_status"] = "failed"
        extracted["ingestion_run_id"] = str(run.id)
        task.extracted_data = extracted
        run.status = "failed"
        run.last_error = str(exc)
        run.completed_at = datetime.utcnow()
        run.result_meta = result_meta
        await db.commit()
        return {
            "status": "failed",
            "ingestion_run_id": str(run.id),
            "error": str(exc),
            "task_extracted_data": extracted,
            "result_meta": result_meta,
        }
