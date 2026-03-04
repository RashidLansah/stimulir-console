from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.finance_documents import FinanceDocument, IngestionRun
from app.models.task import Task
from app.services.finance_documents import DocumentCreateInput, create_finance_document
from app.services.growth_llm import get_growth_llm
from app.services.prompt_assembly import assemble_prompt
from app.services.prompt_manager import PromptManager

logger = logging.getLogger(__name__)

_KNOWN_CURRENCIES = {"USD", "GBP", "EUR", "SGD", "AUD", "CAD"}
_CURRENCY_BY_SYMBOL = {"$": "USD", "£": "GBP", "€": "EUR"}
_MAIL_INVOICE_TERMS = (
    "invoice",
    "receipt",
    "credit note",
    "bill",
    "payment due",
    "payment received",
    "tax invoice",
)
_AMOUNT_CURRENCY_PATTERN = re.compile(
    r"(?:(?P<currency>usd|gbp|eur|sgd|aud|cad)\s*|(?P<symbol>[$£€])\s*)(?P<amount>[0-9]{1,6}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)|(?P<decimal>[0-9]{1,6}\.[0-9]{2})",
    re.IGNORECASE,
)
_FX_RATIO_HINTS: dict[tuple[str, str], tuple[float, float]] = {
    ("GBP", "USD"): (1.10, 1.45),
    ("USD", "GBP"): (0.68, 0.95),
    ("EUR", "USD"): (1.00, 1.30),
    ("USD", "EUR"): (0.75, 1.00),
}
_PLANNER_VERSION = "ingestion-mail-planner-v2"
_PLANNER_PERSONA = "forensic_invoice_retrieval_managed"
_PLANNER_PROMPT_KEY = "finance_ingestion_mail_query_planner"
_PLANNER_PROMPT_LABEL = "production"
_MAX_PLANNED_QUERIES = 4
_MAX_PLANNER_RETRY_ROUNDS = 3
_ACCOUNTING_INVOICE_MATCH_THRESHOLD = 0.55


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _to_text(value: Any) -> str:
    return str(value or "").strip()


def _infer_content_type(filename: str, storage_key: str, url: str, declared: str) -> str:
    raw = _to_text(declared).lower()
    if raw and raw != "application/octet-stream":
        return raw

    for candidate in (filename, storage_key, url):
        guess, _ = mimetypes.guess_type(_to_text(candidate))
        if guess:
            return guess

    return "application/octet-stream"


def _extract_match_text_and_attachments(match: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    attachments = [att for att in (match.get("attachments") or []) if isinstance(att, dict)]
    text_parts = [_to_text(match.get("subject")), _to_text(match.get("snippet"))]
    for att in attachments:
        filename = _to_text(att.get("filename"))
        if filename:
            text_parts.append(filename)
    return " ".join([part for part in text_parts if part]).strip(), attachments


def _mail_match_relevance(
    *,
    extracted: dict[str, Any],
    provider: str,
    match: dict[str, Any],
) -> dict[str, Any]:
    raw_text, attachments = _extract_match_text_and_attachments(match)
    invoice_like = _is_invoice_like_text(raw_text)
    parsed_candidates = _extract_amount_currency_candidates(raw_text)

    expected_amount = _to_float(extracted.get("amount"))
    expected_currency = _normalize_currency(extracted.get("currency"))
    expected_vendor = _sanitize_query_token(
        extracted.get("vendor_name")
        or extracted.get("vendor")
        or extracted.get("contact_name")
        or extracted.get("description"),
        max_words=10,
    ).lower()
    expected_ref_tokens = _collect_reference_tokens(extracted)

    lowered_text = raw_text.lower()
    normalized_text_token = _normalize_reference_token(raw_text)
    reference_match = bool(
        expected_ref_tokens
        and any(token and token in normalized_text_token for token in expected_ref_tokens)
    )

    vendor_match = False
    if expected_vendor:
        if expected_vendor in lowered_text:
            vendor_match = True
        else:
            expected_vendor_tokens = {
                token for token in re.split(r"\W+", expected_vendor) if len(token) >= 4
            }
            if expected_vendor_tokens:
                observed_tokens = {
                    token for token in re.split(r"\W+", lowered_text) if len(token) >= 4
                }
                vendor_match = bool(expected_vendor_tokens.intersection(observed_tokens))

    has_any_attachment = bool(attachments)
    has_pdf_attachment = False
    for att in attachments:
        filename = _to_text(att.get("filename")).lower()
        content_type = _to_text(att.get("content_type")).lower()
        if filename.endswith(".pdf") or content_type == "application/pdf":
            has_pdf_attachment = True
            break

    match_exact = False
    match_near = False
    match_fx = False
    candidate_amounts: list[float] = []
    fx_instances: list[dict[str, Any]] = []

    for observed_amount, observed_currency in parsed_candidates:
        candidate_amounts.append(round(observed_amount, 2))
        if expected_amount is not None and expected_amount > 0:
            relative_gap = abs(observed_amount - expected_amount) / expected_amount
            same_currency = (
                observed_currency is None
                or expected_currency is None
                or observed_currency == expected_currency
            )
            if same_currency and abs(observed_amount - expected_amount) <= 0.01:
                match_exact = True
            elif same_currency and relative_gap <= 0.35:
                match_near = True

            if _is_plausible_fx_amount(
                expected_amount=expected_amount,
                observed_amount=observed_amount,
                expected_currency=expected_currency,
                observed_currency=observed_currency,
            ):
                match_fx = True
                fx_instances.append(
                    {
                        "provider": provider,
                        "provider_message_id": _to_text(match.get("provider_message_id")) or None,
                        "subject": _to_text(match.get("subject"))[:200] or None,
                        "expected_currency": expected_currency,
                        "observed_currency": observed_currency,
                        "expected_amount": round(expected_amount, 2),
                        "observed_amount": round(observed_amount, 2),
                        "relative_gap": round(relative_gap, 4),
                    }
                )

    # Relevance gate:
    # - strong signals: exact amount, FX plausible amount, or explicit reference token.
    # - if amount exists on the task, require corroboration (not just invoice-like + PDF).
    # - if amount is missing, allow invoice-like + vendor/pdf fallback.
    has_expected_amount = bool(expected_amount is not None and expected_amount > 0)
    if has_expected_amount:
        relevant = bool(
            (
                match_exact
                and (invoice_like or vendor_match or has_pdf_attachment or reference_match)
            )
            or (
                match_fx
                and (invoice_like or vendor_match or has_pdf_attachment or reference_match)
            )
            or reference_match
            or (match_near and (invoice_like or vendor_match))
        )
    else:
        relevant = bool(
            reference_match
            or (invoice_like and (vendor_match or has_pdf_attachment))
        )

    return {
        "relevant": relevant,
        "invoice_like": invoice_like,
        "reference_match": reference_match,
        "vendor_match": vendor_match,
        "match_exact": match_exact,
        "match_near": match_near,
        "match_fx": match_fx,
        "has_any_attachment": has_any_attachment,
        "has_pdf_attachment": has_pdf_attachment,
        "attachments": attachments,
        "candidate_amounts": candidate_amounts,
        "fx_instances": fx_instances,
    }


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


def _sanitize_query_token(value: Any, *, max_words: int = 8) -> str:
    text = _to_text(value)
    if not text:
        return ""
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[\"'`]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split(" ")
    if len(words) > max_words:
        text = " ".join(words[:max_words])
    return text


def _normalize_date_hint(value: Any) -> str | None:
    parsed = _parse_date_like(value)
    if not parsed:
        return None
    return parsed.date().isoformat()


def _parse_date_like(value: Any) -> datetime | None:
    raw = _to_text(value)
    if not raw:
        return None

    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        pass

    trimmed = raw[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(trimmed, fmt).replace(tzinfo=UTC)
        except Exception:
            continue
    return None


def _build_mail_planner_context(extracted: dict[str, Any]) -> dict[str, Any]:
    vendor = (
        extracted.get("vendor_name")
        or extracted.get("vendor")
        or extracted.get("contact_name")
        or extracted.get("description")
    )
    reference = extracted.get("reference")
    description = extracted.get("description")
    amount = _parse_amount_value(extracted.get("amount"))
    currency = _normalize_currency(extracted.get("currency"))
    date_hint = _normalize_date_hint(extracted.get("date"))
    provider_hint = _to_text(extracted.get("provider")).lower() or None
    transaction_ref = (
        _to_text(extracted.get("provider_transaction_id"))
        or _to_text(extracted.get("xero_transaction_id"))
        or None
    )
    return {
        "vendor": _sanitize_query_token(vendor, max_words=8) or None,
        "reference": _sanitize_query_token(reference, max_words=6) or None,
        "description": _sanitize_query_token(description, max_words=10) or None,
        "amount": round(amount, 2) if amount is not None else None,
        "currency": currency,
        "date": date_hint,
        "provider_hint": provider_hint,
        "transaction_ref": transaction_ref,
    }


def _planner_date_window(context: dict[str, Any]) -> tuple[str | None, str | None]:
    base = _parse_date_like(context.get("date"))
    if not base:
        return None, None
    start = (base - timedelta(days=3)).date().strftime("%Y/%m/%d")
    end = (base + timedelta(days=3)).date().strftime("%Y/%m/%d")
    return start, end


def _normalize_planner_queries(raw: Any) -> list[dict[str, str | None]]:
    payload = raw
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return []
    if not isinstance(payload, dict):
        return []

    queries_raw = payload.get("queries")
    if not isinstance(queries_raw, list):
        return []

    deduped: list[dict[str, str | None]] = []
    seen: set[str] = set()
    for item in queries_raw:
        query = ""
        reason = ""
        date_from: str | None = None
        date_to: str | None = None
        if isinstance(item, str):
            query = item
        elif isinstance(item, dict):
            query = _to_text(
                item.get("query")
                or item.get("search_query")
                or item.get("gmail_query")
                or item.get("q")
            )
            reason = _to_text(item.get("reason"))
            date_from = _to_text(item.get("date_from") or item.get("from_date") or item.get("after")) or None
            date_to = _to_text(item.get("date_to") or item.get("to_date") or item.get("before")) or None
        query = re.sub(r"\s+", " ", _to_text(query))
        if not query:
            continue
        key = query.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(
            {
                "query": query,
                "reason": reason or "llm_planned",
                "date_from": date_from,
                "date_to": date_to,
            }
        )
        if len(deduped) >= _MAX_PLANNED_QUERIES:
            break
    return deduped


def _extract_date_hints_from_query_text(query: str) -> tuple[str | None, str | None]:
    text = _to_text(query)
    if not text:
        return None, None

    after_match = re.search(r"(?:^|\s)after:(\d{4}/\d{2}/\d{2})\b", text, re.IGNORECASE)
    before_match = re.search(r"(?:^|\s)before:(\d{4}/\d{2}/\d{2})\b", text, re.IGNORECASE)
    date_from = after_match.group(1) if after_match else None
    date_to = before_match.group(1) if before_match else None
    return date_from, date_to


async def _build_mail_query_plan(
    db: AsyncSession,
    *,
    extracted: dict[str, Any],
    task_summary: str,
    prior_attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    context = _build_mail_planner_context(extracted)
    date_from, date_to = _planner_date_window(context)
    planner_request = {
        "task_summary": _to_text(task_summary),
        "context": context,
        "date_window": {"date_from": date_from, "date_to": date_to},
        "prior_attempts": prior_attempts or [],
        "max_queries": _MAX_PLANNED_QUERIES,
    }

    manager = PromptManager(db)
    rendered_task_prompt = await manager.load_and_render(
        _PLANNER_PROMPT_KEY,
        {
            "planner_request_json": json.dumps(planner_request, ensure_ascii=True, indent=2),
            "max_queries": str(_MAX_PLANNED_QUERIES),
        },
        label=_PLANNER_PROMPT_LABEL,
    )
    if not rendered_task_prompt:
        return {
            "ok": False,
            "error_code": "missing_prompt",
            "error": f"Missing required prompt '{_PLANNER_PROMPT_KEY}' (label={_PLANNER_PROMPT_LABEL})",
            "planner_context": context,
        }

    try:
        system_prompt = await assemble_prompt(
            db,
            "finance_ops",
            variables={
                "workspace_domain": "finance_ops",
                "persona_focus": "finance ingestion query planning",
                "persona_goal": "find supplier invoice evidence with low false positives",
                "persona_mode": "execution",
                "persona_selection_reason": "finance ingestion planner",
                "preferred_artifact_type": "none",
                "require_artifact": "false",
                "artifact_policy": "no_artifact_generation",
                "tool_tags": "mailcli,finance_ingestion",
                "quality_requirements": "return strict JSON query plan only",
            },
            runtime_context={
                "operation_type": "finance_ingestion_mail_query_planner",
                "response_format": "json_only",
                "max_queries": _MAX_PLANNED_QUERIES,
            },
        )
    except Exception as exc:
        return {
            "ok": False,
            "error_code": "prompt_assembly_failed",
            "error": str(exc),
            "planner_context": context,
            "task_prompt": rendered_task_prompt,
        }

    # Release the DB connection before the LLM network call so concurrent
    # ingestion runs do not hold pool slots while waiting on external I/O.
    await db.commit()

    llm = get_growth_llm()
    if not llm.is_configured():
        return {
            "ok": False,
            "error_code": "llm_not_configured",
            "error": "LLM runtime not configured for ingestion query planner",
            "planner_context": context,
            "task_prompt": rendered_task_prompt,
        }

    llm_result = await llm.generate(
        prompt=rendered_task_prompt,
        system_prompt=system_prompt,
        temperature=0.2,
        max_tokens=1500,
        response_format="json",
    )
    if not llm_result.get("success"):
        return {
            "ok": False,
            "error_code": "llm_error",
            "error": _to_text(llm_result.get("message") or llm_result.get("error")) or "planner LLM error",
            "planner_context": context,
            "task_prompt": rendered_task_prompt,
            "llm_meta": {
                "model": llm_result.get("model"),
                "provider": llm_result.get("provider"),
            },
        }

    planned_queries = _normalize_planner_queries(llm_result.get("content"))
    if not planned_queries:
        return {
            "ok": False,
            "error_code": "invalid_planner_output",
            "error": "Planner returned no usable queries",
            "planner_context": context,
            "task_prompt": rendered_task_prompt,
            "llm_meta": {
                "model": llm_result.get("model"),
                "provider": llm_result.get("provider"),
            },
            "raw_output": llm_result.get("content"),
        }

    return {
        "ok": True,
        "plan": {
            "version": _PLANNER_VERSION,
            "persona": _PLANNER_PERSONA,
            "mode": "managed_prompt_llm",
            "context": context,
            "prompt": rendered_task_prompt,
            "queries": planned_queries,
            "primary_query": _to_text(planned_queries[0].get("query")),
            "llm_meta": {
                "model": llm_result.get("model"),
                "provider": llm_result.get("provider"),
                "usage": llm_result.get("usage"),
                "latency_ms": llm_result.get("latency_ms"),
            },
        },
    }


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


def _normalize_currency(value: Any) -> str | None:
    raw = _to_text(value).upper()
    if not raw:
        return None
    if raw in _KNOWN_CURRENCIES:
        return raw
    if raw in _CURRENCY_BY_SYMBOL:
        return _CURRENCY_BY_SYMBOL[raw]
    for code in _KNOWN_CURRENCIES:
        if code in raw:
            return code
    return None


def _parse_amount_value(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = _to_text(raw)
    if not text:
        return None
    cleaned = re.sub(r"[^0-9.,-]", "", text).replace(",", "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def _normalize_reference_token(value: Any) -> str:
    text = _to_text(value).upper()
    if not text:
        return ""
    return re.sub(r"[^A-Z0-9]", "", text)


def _collect_reference_tokens(extracted: dict[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for key in ("reference", "provider_transaction_id", "xero_transaction_id"):
        token = _normalize_reference_token(extracted.get(key))
        if len(token) >= 4:
            tokens.add(token)
    return tokens


def _parse_iso_date(value: Any) -> datetime | None:
    raw = _to_text(value)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed
    except Exception:
        pass
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").replace(tzinfo=UTC)
    except Exception:
        return None


def _extract_invoice_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []

    direct = payload.get("invoices")
    if isinstance(direct, list):
        return [row for row in direct if isinstance(row, dict)]
    direct = payload.get("Invoices")
    if isinstance(direct, list):
        return [row for row in direct if isinstance(row, dict)]

    nested_data = payload.get("data")
    if isinstance(nested_data, dict):
        rows = _extract_invoice_rows(nested_data)
        if rows:
            return rows
    if isinstance(nested_data, list):
        return [row for row in nested_data if isinstance(row, dict)]
    return []


def _extract_invoice_contact_name(row: dict[str, Any]) -> str | None:
    for key in ("contact_name", "contactName", "supplier_name", "vendor_name"):
        val = _to_text(row.get(key))
        if val:
            return val
    contact = row.get("contact") or row.get("Contact")
    if isinstance(contact, dict):
        for key in ("name", "Name"):
            val = _to_text(contact.get(key))
            if val:
                return val
    return None


def _normalize_accounting_invoice_row(row: dict[str, Any], *, provider: str) -> dict[str, Any] | None:
    invoice_id = _to_text(
        row.get("id")
        or row.get("invoice_id")
        or row.get("invoiceId")
        or row.get("InvoiceID")
    )
    invoice_number = _to_text(
        row.get("invoice_number")
        or row.get("invoiceNumber")
        or row.get("InvoiceNumber")
        or row.get("number")
        or row.get("Number")
    )
    reference = _to_text(row.get("reference") or row.get("Reference"))
    amount = _parse_amount_value(
        row.get("amount")
        or row.get("total")
        or row.get("Total")
        or row.get("amount_due")
        or row.get("AmountDue")
        or row.get("sub_total")
        or row.get("SubTotal")
    )
    currency = _normalize_currency(
        row.get("currency")
        or row.get("currency_code")
        or row.get("currencyCode")
        or row.get("CurrencyCode")
    )
    invoice_date = _to_text(
        row.get("invoice_date")
        or row.get("date")
        or row.get("DateString")
        or row.get("Date")
    )
    due_date = _to_text(row.get("due_date") or row.get("DueDate"))
    status = _to_text(row.get("status") or row.get("Status"))
    contact_name = _extract_invoice_contact_name(row)

    if not (invoice_id or invoice_number or reference or amount is not None):
        return None

    return {
        "provider": provider,
        "invoice_id": invoice_id or None,
        "invoice_number": invoice_number or None,
        "reference": reference or None,
        "amount_found": round(amount, 2) if amount is not None else None,
        "currency": currency,
        "invoice_date": invoice_date or None,
        "due_date": due_date or None,
        "status": status or None,
        "vendor_name": contact_name,
    }


def _score_accounting_invoice_match(
    *,
    extracted: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []

    ref_tokens = _collect_reference_tokens(extracted)
    candidate_refs = {
        _normalize_reference_token(candidate.get("invoice_number")),
        _normalize_reference_token(candidate.get("reference")),
        _normalize_reference_token(candidate.get("invoice_id")),
    }
    candidate_refs.discard("")
    if ref_tokens and ref_tokens.intersection(candidate_refs):
        score += 0.55
        reasons.append("reference_match")

    expected_amount = _parse_amount_value(extracted.get("amount"))
    candidate_amount = _parse_amount_value(candidate.get("amount_found"))
    expected_currency = _normalize_currency(extracted.get("currency"))
    candidate_currency = _normalize_currency(candidate.get("currency"))
    if expected_amount is not None and candidate_amount is not None and expected_amount > 0:
        same_currency = (
            expected_currency is None
            or candidate_currency is None
            or expected_currency == candidate_currency
        )
        if same_currency and abs(expected_amount - candidate_amount) <= 0.01:
            score += 0.25
            reasons.append("amount_exact")
        elif same_currency and abs(expected_amount - candidate_amount) / expected_amount <= 0.35:
            score += 0.12
            reasons.append("amount_near")
        elif _is_plausible_fx_amount(
            expected_amount=expected_amount,
            observed_amount=candidate_amount,
            expected_currency=expected_currency,
            observed_currency=candidate_currency,
        ):
            score += 0.10
            reasons.append("amount_fx")

    expected_vendor = _sanitize_query_token(
        extracted.get("vendor_name")
        or extracted.get("vendor")
        or extracted.get("contact_name")
        or extracted.get("description"),
        max_words=10,
    ).lower()
    candidate_vendor = _sanitize_query_token(candidate.get("vendor_name"), max_words=10).lower()
    if expected_vendor and candidate_vendor:
        if expected_vendor in candidate_vendor or candidate_vendor in expected_vendor:
            score += 0.12
            reasons.append("vendor_match")
        else:
            expected_tokens = {
                token for token in re.split(r"\W+", expected_vendor) if len(token) >= 4
            }
            candidate_tokens = {
                token for token in re.split(r"\W+", candidate_vendor) if len(token) >= 4
            }
            if expected_tokens.intersection(candidate_tokens):
                score += 0.08
                reasons.append("vendor_token_match")

    expected_date = _parse_iso_date(extracted.get("date"))
    candidate_date = _parse_iso_date(candidate.get("invoice_date") or candidate.get("due_date"))
    if expected_date and candidate_date:
        day_gap = abs((expected_date.date() - candidate_date.date()).days)
        if day_gap <= 7:
            score += 0.08
            reasons.append("date_close")
        elif day_gap <= 31:
            score += 0.04
            reasons.append("date_near")

    status = _to_text(candidate.get("status")).lower()
    if status in {"authorised", "authorized", "paid", "submitted"}:
        score += 0.02
        reasons.append("status_active")

    return round(min(score, 0.99), 2), reasons


def _match_accounting_invoice_rows(
    *,
    rows: list[dict[str, Any]],
    extracted: dict[str, Any],
    provider: str,
) -> dict[str, Any]:
    scored: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        candidate = _normalize_accounting_invoice_row(row, provider=provider)
        if not candidate:
            continue
        match_score, reasons = _score_accounting_invoice_match(
            extracted=extracted,
            candidate=candidate,
        )
        scored.append(
            {
                **candidate,
                "match_score": match_score,
                "match_reasons": reasons,
                "source": "accounting_sync",
            }
        )

    scored.sort(
        key=lambda item: (
            float(item.get("match_score") or 0.0),
            _to_text(item.get("invoice_date") or item.get("due_date")),
        ),
        reverse=True,
    )
    top_candidates = scored[:3]
    best = top_candidates[0] if top_candidates else None
    matched = bool(best and float(best.get("match_score") or 0.0) >= _ACCOUNTING_INVOICE_MATCH_THRESHOLD)
    return {
        "matched": matched,
        "best_match": best if matched else None,
        "candidates": top_candidates,
    }


def _extract_amount_currency_candidates(text: str) -> list[tuple[float, str | None]]:
    if not text:
        return []
    out: list[tuple[float, str | None]] = []
    seen: set[tuple[float, str | None]] = set()
    for found in _AMOUNT_CURRENCY_PATTERN.finditer(text):
        amount_text = found.group("amount") or found.group("decimal")
        if not amount_text:
            continue
        parsed = _parse_amount_value(amount_text)
        if parsed is None:
            continue
        currency = _normalize_currency(found.group("currency") or found.group("symbol"))
        key = (round(parsed, 2), currency)
        if key in seen:
            continue
        seen.add(key)
        out.append((key[0], key[1]))
    return out


def _is_invoice_like_text(text: str) -> bool:
    lowered = text.lower()
    return any(term in lowered for term in _MAIL_INVOICE_TERMS)


def _is_plausible_fx_amount(
    *,
    expected_amount: float | None,
    observed_amount: float | None,
    expected_currency: str | None,
    observed_currency: str | None,
) -> bool:
    if (
        expected_amount is None
        or observed_amount is None
        or expected_amount <= 0
        or not expected_currency
        or not observed_currency
        or expected_currency == observed_currency
    ):
        return False
    ratio = observed_amount / expected_amount
    low, high = _FX_RATIO_HINTS.get((expected_currency, observed_currency), (0.5, 2.0))
    return low <= ratio <= high


def _summarize_mail_provider_matches(
    *,
    extracted: dict[str, Any],
    provider: str,
    matches: list[dict[str, Any]],
) -> dict[str, Any]:
    candidate_amounts: list[float] = []
    fx_instances: list[dict[str, Any]] = []
    fx_seen: set[str] = set()

    total_matches = 0
    total_attachments = 0
    relevant_matches = 0
    relevant_attachments = 0
    amount_exact_matches = 0
    amount_near_matches = 0

    for match in matches:
        if not isinstance(match, dict):
            continue
        total_matches += 1
        assessment = _mail_match_relevance(
            extracted=extracted,
            provider=provider,
            match=match,
        )
        attachments = assessment["attachments"]
        total_attachments += len(attachments)

        if assessment["match_exact"]:
            amount_exact_matches += 1
        if assessment["match_near"]:
            amount_near_matches += 1

        if assessment["relevant"]:
            relevant_matches += 1
            relevant_attachments += len(attachments)
            for amount in assessment["candidate_amounts"]:
                candidate_amounts.append(round(float(amount), 2))
            for fx in assessment["fx_instances"]:
                key = "|".join(
                    [
                        _to_text(fx.get("provider")),
                        _to_text(fx.get("provider_message_id")),
                        _to_text(fx.get("observed_currency")),
                        _to_text(fx.get("observed_amount")),
                    ]
                )
                if key in fx_seen:
                    continue
                fx_seen.add(key)
                fx_instances.append(fx)

    deduped_candidate_amounts: list[float] = []
    seen_amounts: set[float] = set()
    for amount in candidate_amounts:
        rounded = round(float(amount), 2)
        if rounded in seen_amounts:
            continue
        seen_amounts.add(rounded)
        deduped_candidate_amounts.append(rounded)

    return {
        "matches": total_matches,
        "attachments": total_attachments,
        "relevant_matches": relevant_matches,
        "relevant_attachments": relevant_attachments,
        "amount_exact_matches": amount_exact_matches,
        "amount_near_matches": amount_near_matches,
        "candidate_amounts": deduped_candidate_amounts[:10],
        "fx_instances": fx_instances[:10],
    }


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
    amount_exact_matches = 0
    amount_near_matches = 0
    fx_instances: list[dict[str, Any]] = []
    candidate_amounts: list[float] = []
    fx_seen: set[str] = set()
    for data in provider_meta.values():
        if not isinstance(data, dict):
            continue
        try:
            if "relevant_matches" in data:
                total_matches += int(data.get("relevant_matches") or 0)
            else:
                total_matches += int(data.get("matches") or 0)
        except Exception:
            pass
        try:
            if "relevant_attachments" in data:
                total_attachments += int(data.get("relevant_attachments") or 0)
            else:
                total_attachments += int(data.get("attachments") or 0)
        except Exception:
            pass
        try:
            amount_exact_matches += int(data.get("amount_exact_matches") or 0)
        except Exception:
            pass
        try:
            amount_near_matches += int(data.get("amount_near_matches") or 0)
        except Exception:
            pass
        raw_candidate_amounts = data.get("candidate_amounts")
        if isinstance(raw_candidate_amounts, list):
            for amount in raw_candidate_amounts:
                parsed = _parse_amount_value(amount)
                if parsed is not None:
                    candidate_amounts.append(round(parsed, 2))
        raw_fx_instances = data.get("fx_instances")
        if isinstance(raw_fx_instances, list):
            for fx in raw_fx_instances:
                if not isinstance(fx, dict):
                    continue
                key = "|".join(
                    [
                        _to_text(fx.get("provider")),
                        _to_text(fx.get("provider_message_id")),
                        _to_text(fx.get("observed_currency")),
                        _to_text(fx.get("observed_amount")),
                    ]
                )
                if key in fx_seen:
                    continue
                fx_seen.add(key)
                fx_instances.append(fx)

    deduped_candidate_amounts: list[float] = []
    seen_amounts: set[float] = set()
    for amount in candidate_amounts:
        rounded = round(float(amount), 2)
        if rounded in seen_amounts:
            continue
        seen_amounts.add(rounded)
        deduped_candidate_amounts.append(rounded)

    accounting_meta = result_meta.get("accounting") if isinstance(result_meta.get("accounting"), dict) else {}
    doc_meta = result_meta.get("doccli") if isinstance(result_meta.get("doccli"), dict) else {}

    accounting_matched = bool(accounting_meta.get("matched") or accounting_meta.get("invoice_matched"))
    doc_found = bool(doc_meta.get("found"))
    explicit_invoice_details = None
    for key in ("matched_invoice", "invoice_details"):
        candidate = extracted.get(key)
        if isinstance(candidate, dict) and candidate:
            explicit_invoice_details = candidate
            break
    invoice_details = explicit_invoice_details or _extract_invoice_details(extracted)
    has_invoice_details = bool(explicit_invoice_details)

    invoice_found = bool(has_invoice_details or total_attachments > 0 or total_matches > 0)
    invoice_extracted = bool(
        has_invoice_details
        or amount_exact_matches > 0
        or amount_near_matches > 0
        or (fx_instances and total_matches > 0)
        or accounting_matched
    )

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
    if amount_exact_matches > 0:
        confidence += 0.08
    elif amount_near_matches > 0:
        confidence += 0.04
    if fx_instances:
        confidence += 0.03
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
    if amount_exact_matches > 0:
        reason_bits.append("amount_exact")
    elif amount_near_matches > 0:
        reason_bits.append("amount_near")
    if fx_instances:
        reason_bits.append("fx_signal")
    decision_reason = ",".join(reason_bits) if reason_bits else "no_evidence"

    if invoice_extracted and (has_invoice_details or amount_exact_matches > 0):
        match_quality = "exact"
    elif fx_instances:
        match_quality = "currency_adjusted"
    elif invoice_found:
        match_quality = "near"
    else:
        match_quality = "no_match"
    tags: list[str] = []
    if invoice_found:
        tags.append("invoice_found")
    if invoice_extracted:
        tags.append("auto_matched")
    if amount_exact_matches > 0:
        tags.append("amount_verified")
    if fx_instances:
        tags.append("currency_adjusted_match")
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
        "candidate_amounts": deduped_candidate_amounts[:5],
        "fx_instances": fx_instances[:5],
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
        "candidate_amounts": deduped_candidate_amounts[:5],
        "fx_instances": fx_instances[:5],
        "aggregated_result": aggregated_result,
    }


def _normalize_ts(date_value: Any, *, end_of_day: bool = False) -> int | None:
    parsed = _parse_date_like(date_value)
    if parsed is None:
        return None
    normalized = datetime(parsed.year, parsed.month, parsed.day, tzinfo=UTC)
    if end_of_day:
        normalized = normalized.replace(hour=23, minute=59, second=59)
    return int(normalized.timestamp())


def _extract_bucket_key_from_storage_url(url: str) -> tuple[str | None, str | None]:
    value = _to_text(url)
    if not value:
        return None, None
    try:
        parsed = urlparse(value)
    except Exception:
        return None, None

    path = unquote(_to_text(parsed.path))
    markers = (
        "/storage/v1/object/public/",
        "/storage/v1/object/sign/",
        "/storage/v1/object/authenticated/",
    )
    suffix = ""
    for marker in markers:
        if marker in path:
            suffix = path.split(marker, 1)[1]
            break

    if not suffix:
        return None, None

    bucket, sep, key = suffix.partition("/")
    bucket = bucket.strip()
    key = key.strip()
    if not sep or not bucket or not key:
        return None, None
    return bucket, key


async def _ensure_mail_attachment_document(
    db: AsyncSession,
    *,
    task: Task,
    provider: str,
    provider_message_id: str | None,
    attachment: dict[str, Any],
) -> str | None:
    existing_doc_id = _to_text(attachment.get("document_id"))
    if existing_doc_id:
        return existing_doc_id

    bucket = _to_text(attachment.get("bucket"))
    key = _to_text(attachment.get("key")) or _to_text(attachment.get("storage_key"))
    url = _to_text(attachment.get("url"))
    if (not bucket or not key) and url:
        parsed_bucket, parsed_key = _extract_bucket_key_from_storage_url(url)
        if not bucket:
            bucket = _to_text(parsed_bucket)
        if not key:
            key = _to_text(parsed_key)

    if not bucket or not key:
        return None

    existing_res = await db.execute(
        select(FinanceDocument).where(
            FinanceDocument.bucket == bucket,
            FinanceDocument.storage_key == key,
        )
    )
    existing_doc = existing_res.scalar_one_or_none()
    if existing_doc:
        return str(existing_doc.id)

    size_raw = attachment.get("size_bytes")
    if size_raw is None:
        size_raw = attachment.get("size")
    try:
        size_bytes = int(size_raw or 0)
    except Exception:
        size_bytes = 0

    filename = _to_text(attachment.get("filename")) or key.split("/")[-1]
    content_type = _infer_content_type(
        filename=filename,
        storage_key=key,
        url=url,
        declared=_to_text(attachment.get("content_type")),
    )
    source_ref = {
        "provider": provider,
        "provider_message_id": provider_message_id,
        "filename": filename,
        "url": url,
    }

    doc = await create_finance_document(
        db,
        DocumentCreateInput(
            business_profile_id=task.business_profile_id,
            task_id=task.id,
            bucket=bucket,
            storage_key=key,
            document_kind="invoice_attachment",
            content_type=content_type,
            size_bytes=max(size_bytes, 0),
            source="mailcli_search",
            source_ref=source_ref,
        ),
    )
    return str(doc.id)


async def _delete_task_scoped_attachment_if_unrelated(
    *,
    task_id: UUID,
    attachment: dict[str, Any],
) -> bool:
    bucket = _to_text(attachment.get("bucket"))
    key = _to_text(attachment.get("key")) or _to_text(attachment.get("storage_key"))
    url = _to_text(attachment.get("url"))
    if (not bucket or not key) and url:
        parsed_bucket, parsed_key = _extract_bucket_key_from_storage_url(url)
        if not bucket:
            bucket = _to_text(parsed_bucket)
        if not key:
            key = _to_text(parsed_key)

    if not bucket or not key:
        return False

    task_prefix = f"tool-artifacts/{task_id}/"
    normalized_key = key.lstrip("/")
    if not normalized_key.startswith(task_prefix):
        return False

    from app.services.supabase_storage import supabase_storage_service

    deleted = await supabase_storage_service.delete_object(bucket=bucket, key=key)
    if deleted:
        logger.info("Dropped unrelated attachment object bucket=%s key=%s task_id=%s", bucket, key, task_id)
    return deleted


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
        "max_results": 15,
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
        if resp.status_code in {401, 403}:
            return {
                "provider": provider,
                "status": "needs_reauth",
                "blocked_reason": "login_wall",
                "error": (resp.text or f"http_{resp.status_code}")[:500],
                "matches": [],
            }
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            return {"provider": provider, "status": "invalid_response", "matches": []}
        return payload
    except Exception as exc:
        logger.warning("Mail ingestion search failed provider=%s error=%s", provider, exc)
        error_text = str(exc)
        lowered = error_text.lower()
        auth_failure = any(
            token in lowered
            for token in (
                "401",
                "403",
                "unauthorized",
                "forbidden",
                "auth",
                "authentication",
                "login",
                "sign in",
                "session expired",
                "invalid_grant",
                "token expired",
            )
        )
        if auth_failure:
            return {
                "provider": provider,
                "status": "needs_reauth",
                "blocked_reason": "login_wall",
                "error": error_text[:500],
                "matches": [],
            }
        return {"provider": provider, "status": "error", "error": error_text[:500], "matches": []}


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

    matched_bank_row: dict[str, Any] | None = None
    invoice_match: dict[str, Any] | None = None
    invoice_candidates: list[dict[str, Any]] = []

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
            rows = []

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
                matched_bank_row = row
                break
    except Exception as exc:
        logger.warning("Accounting ingestion context failed provider=%s error=%s", provider, exc)
        matched_bank_row = None

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            invoices_resp = await client.get(
                f"{base}/internal/data/invoices",
                headers=_accounting_headers(),
                params={
                    "business_profile_id": business_profile_id,
                    "provider": provider,
                },
            )
        if invoices_resp.status_code < 400:
            invoice_rows = _extract_invoice_rows(invoices_resp.json())
            invoice_match_result = _match_accounting_invoice_rows(
                rows=invoice_rows,
                extracted=extracted,
                provider=provider,
            )
            if invoice_match_result.get("matched"):
                invoice_match = invoice_match_result.get("best_match")
            invoice_candidates = invoice_match_result.get("candidates") or []
    except Exception as exc:
        logger.warning("Accounting invoice sync failed provider=%s error=%s", provider, exc)

    if not matched_bank_row and not invoice_match and not invoice_candidates:
        return None

    return {
        "provider": provider,
        "matched": bool(matched_bank_row),
        "match": matched_bank_row,
        "invoice_matched": bool(invoice_match),
        "invoice_match": invoice_match,
        "invoice_candidates": invoice_candidates,
    }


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
    # Persist run-start state and release DB connection before slow external
    # I/O (mail/accounting/doc/LLM) to improve multi-task scalability.
    await db.commit()

    evidence_doc_ids = _extract_existing_doc_ids(extracted)
    result_meta: dict[str, Any] = {
        "mail": {"providers": {}, "query": None, "queries": [], "planner": {}},
        "accounting": {"provider": None, "matched": False, "invoice_matched": False},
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
                result_meta["accounting"]["matched"] = bool(ctx.get("matched"))
                result_meta["accounting"]["invoice_matched"] = bool(ctx.get("invoice_matched"))
                invoice_match = ctx.get("invoice_match") if isinstance(ctx.get("invoice_match"), dict) else None
                if invoice_match:
                    extracted["accounting_invoice_context"] = invoice_match
                    existing_invoice = extracted.get("matched_invoice")
                    if not isinstance(existing_invoice, dict) or not existing_invoice:
                        extracted["matched_invoice"] = {
                            **invoice_match,
                            "source": "accounting_sync",
                            "evidence_doc_ids": evidence_doc_ids[:5],
                        }
                    if not isinstance(extracted.get("invoice_details"), dict):
                        extracted["invoice_details"] = {
                            **invoice_match,
                            "source": "accounting_sync",
                            "evidence_doc_ids": evidence_doc_ids[:5],
                        }
                invoice_candidates = ctx.get("invoice_candidates")
                if isinstance(invoice_candidates, list) and invoice_candidates:
                    result_meta["accounting"]["invoice_candidates"] = invoice_candidates

        from_ts = _normalize_ts(extracted.get("date"))
        to_ts = _normalize_ts(extracted.get("date"), end_of_day=True)
        result_meta["mail"]["from_ts"] = from_ts
        result_meta["mail"]["to_ts"] = to_ts
        planner_feedback: list[dict[str, Any]] = []
        planner_queries: list[dict[str, str | None]] = []
        planner_meta: dict[str, Any] = {}
        planner_error: dict[str, Any] | None = None
        seen_planned_queries: set[str] = set()
        provider_state: dict[str, dict[str, Any]] = {
            provider_name: {
                "merged_matches": [],
                "seen_match_keys": set(),
                "query_attempts": [],
                "status": "idle",
            }
            for provider_name in ("gmail", "outlook")
        }

        for round_idx in range(_MAX_PLANNER_RETRY_ROUNDS):
            planner_round = await _build_mail_query_plan(
                db,
                extracted=extracted,
                task_summary=_to_text(task.summary),
                prior_attempts=planner_feedback,
            )
            if not bool(planner_round.get("ok")):
                planner_error = {
                    "round": round_idx + 1,
                    "error_code": _to_text(planner_round.get("error_code")) or "planner_failed",
                    "error": _to_text(planner_round.get("error")) or "planner failed",
                }
                if planner_round.get("raw_output") is not None:
                    planner_error["raw_output"] = planner_round.get("raw_output")
                break

            planner = planner_round.get("plan") if isinstance(planner_round.get("plan"), dict) else {}
            planner_meta = planner
            candidate_steps = planner.get("queries") if isinstance(planner.get("queries"), list) else []
            next_step: dict[str, str | None] | None = None
            for raw_step in candidate_steps:
                if not isinstance(raw_step, dict):
                    continue
                planned_query = _to_text(raw_step.get("query"))
                if not planned_query:
                    continue
                query_key = planned_query.lower()
                if query_key in seen_planned_queries:
                    continue
                seen_planned_queries.add(query_key)
                next_step = {
                    "query": planned_query,
                    "reason": _to_text(raw_step.get("reason")) or "llm_planned",
                    "date_from": _to_text(raw_step.get("date_from")) or None,
                    "date_to": _to_text(raw_step.get("date_to")) or None,
                }
                break

            if not next_step:
                planner_error = {
                    "round": round_idx + 1,
                    "error_code": "no_new_queries",
                    "error": "planner produced no new query candidates",
                }
                break

            planner_queries.append(next_step)
            round_matches = 0
            round_new_matches = 0
            provider_names = ("gmail", "outlook")
            query_text = _to_text(next_step.get("query"))
            query_date_from, query_date_to = _extract_date_hints_from_query_text(query_text)
            effective_date_from = _to_text(next_step.get("date_from")) or query_date_from
            effective_date_to = _to_text(next_step.get("date_to")) or query_date_to
            step_from_ts = _normalize_ts(effective_date_from) if effective_date_from else from_ts
            step_to_ts = (
                _normalize_ts(effective_date_to, end_of_day=True)
                if effective_date_to
                else to_ts
            )

            # Run provider searches in parallel so one slow provider doesn't
            # block the entire ingestion round for this task.
            provider_results = await asyncio.gather(
                *[
                    _mail_search(
                        business_profile_id=business_profile_id,
                        provider=provider_name,
                        query=query_text,
                        from_ts=step_from_ts,
                        to_ts=step_to_ts,
                    )
                    for provider_name in provider_names
                ],
                return_exceptions=True,
            )

            for provider_name, provider_result in zip(provider_names, provider_results):
                provider_slot = provider_state[provider_name]
                if isinstance(provider_result, Exception):
                    search_payload = {
                        "provider": provider_name,
                        "status": "error",
                        "error": str(provider_result)[:500],
                        "matches": [],
                    }
                elif isinstance(provider_result, dict):
                    search_payload = provider_result
                else:
                    search_payload = {
                        "provider": provider_name,
                        "status": "invalid_response",
                        "matches": [],
                    }
                provider_slot["status"] = (
                    search_payload.get("status") if isinstance(search_payload, dict) else "unknown"
                )
                step_matches = search_payload.get("matches") if isinstance(search_payload, dict) else []
                if not isinstance(step_matches, list):
                    step_matches = []
                new_matches = 0
                for match in step_matches:
                    if not isinstance(match, dict):
                        continue
                    match_key = "|".join(
                        [
                            _to_text(match.get("provider_message_id")),
                            _to_text(match.get("subject")),
                            _to_text(match.get("received_at")),
                        ]
                    ).strip("|")
                    if not match_key:
                        match_key = str(hash(str(match)))
                    seen_match_keys = provider_slot["seen_match_keys"]
                    if match_key in seen_match_keys:
                        continue
                    seen_match_keys.add(match_key)
                    provider_slot["merged_matches"].append(match)
                    new_matches += 1

                round_matches += len(step_matches)
                round_new_matches += new_matches
                provider_slot["query_attempts"].append(
                    {
                        "round": round_idx + 1,
                        "query": query_text,
                        "reason": _to_text(next_step.get("reason")) or "llm_planned",
                        "date_from": effective_date_from,
                        "date_to": effective_date_to,
                        "from_ts": step_from_ts,
                        "to_ts": step_to_ts,
                        "status": provider_slot["status"],
                        "matches": len(step_matches),
                        "new_matches": new_matches,
                        "error": _to_text(search_payload.get("error")) or None,
                        "blocked_reason": _to_text(search_payload.get("blocked_reason")) or None,
                    }
                )

            planner_feedback.append(
                {
                    "round": round_idx + 1,
                    "query": _to_text(next_step.get("query")),
                    "matches": round_matches,
                    "new_matches": round_new_matches,
                }
            )
            if round_new_matches > 0:
                break

        result_meta["mail"]["query"] = (
            _to_text(planner_queries[0].get("query")) if planner_queries else None
        )
        result_meta["mail"]["queries"] = planner_queries
        result_meta["mail"]["planner"] = {
            "version": planner_meta.get("version"),
            "persona": planner_meta.get("persona"),
            "mode": planner_meta.get("mode"),
            "context": planner_meta.get("context"),
            "prompt": planner_meta.get("prompt"),
            "llm_meta": planner_meta.get("llm_meta"),
            "attempt_rounds": len(planner_feedback),
            "max_rounds": _MAX_PLANNER_RETRY_ROUNDS,
        }
        if planner_error:
            result_meta["mail"]["planner_error"] = planner_error

        for provider_name in ("gmail", "outlook"):
            provider_slot = provider_state[provider_name]
            merged_matches = provider_slot["merged_matches"]
            query_attempts = provider_slot["query_attempts"]
            provider_summary = _summarize_mail_provider_matches(
                extracted=extracted,
                provider=provider_name,
                matches=merged_matches,
            )
            doc_evidence_attachments = 0
            for match in merged_matches:
                if not isinstance(match, dict):
                    continue
                match_assessment = _mail_match_relevance(
                    extracted=extracted,
                    provider=provider_name,
                    match=match,
                )
                provider_message_id = _to_text(match.get("provider_message_id")) or None
                attachments = match_assessment["attachments"]
                if not match_assessment["relevant"]:
                    for att in attachments:
                        if not isinstance(att, dict):
                            continue
                        try:
                            await _delete_task_scoped_attachment_if_unrelated(task_id=task.id, attachment=att)
                        except Exception as cleanup_exc:
                            logger.debug(
                                "Ignored attachment cleanup error task_id=%s provider=%s error=%s",
                                task.id,
                                provider_name,
                                cleanup_exc,
                            )
                    continue

                for att in attachments:
                    if not isinstance(att, dict):
                        continue
                    doc_id = _to_text(att.get("document_id"))
                    if not doc_id:
                        doc_id = await _ensure_mail_attachment_document(
                            db,
                            task=task,
                            provider=provider_name,
                            provider_message_id=provider_message_id,
                            attachment=att,
                        )
                        if doc_id:
                            att["document_id"] = doc_id
                    if doc_id:
                        evidence_doc_ids.append(str(doc_id))
                        doc_evidence_attachments += 1

            result_meta["mail"]["providers"][provider_name] = {
                "status": (
                    provider_slot["status"]
                    if query_attempts
                    else ("planner_failed" if planner_error else "idle")
                ),
                "matches": provider_summary["matches"],
                "attachments": provider_summary["attachments"],
                "relevant_matches": provider_summary["relevant_matches"],
                "relevant_attachments": provider_summary["relevant_attachments"],
                "amount_exact_matches": provider_summary["amount_exact_matches"],
                "amount_near_matches": provider_summary["amount_near_matches"],
                "candidate_amounts": provider_summary["candidate_amounts"],
                "fx_instances": provider_summary["fx_instances"],
                "doc_evidence_attachments": doc_evidence_attachments,
                "dropped_matches": max(
                    0,
                    int(provider_summary["matches"]) - int(provider_summary["relevant_matches"]),
                ),
                "dropped_attachments": max(
                    0,
                    int(provider_summary["attachments"]) - int(provider_summary["relevant_attachments"]),
                ),
                "query_attempts": query_attempts,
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
            "candidate_amounts": decision.get("candidate_amounts") or [],
            "fx_instances": decision.get("fx_instances") or [],
            "aggregated_result": decision["aggregated_result"],
        }

        status = "completed" if (decision["invoice_found"] or result_meta["accounting"]["matched"]) else "no_match"
        extracted["ingestion_status"] = status
        extracted["ingestion_run_id"] = str(run.id)
        extracted["evidence_doc_ids"] = evidence_doc_ids
        extracted["ingestion_result_meta"] = result_meta
        extracted["ingestion_confidence_score"] = decision["confidence_score"]
        extracted["ingestion_invoice_found"] = decision["invoice_found"]
        extracted["ingestion_invoice_extracted"] = decision["invoice_extracted"]
        extracted["ingestion_skip_research"] = decision["skip_research"]
        extracted["ingestion_decision_reason"] = decision["decision_reason"]
        extracted["ingestion_candidate_amounts"] = decision.get("candidate_amounts") or []
        extracted["ingestion_fx_instances"] = decision.get("fx_instances") or []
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
