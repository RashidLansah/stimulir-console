from __future__ import annotations

import asyncio
import html
import hashlib
import json
import logging
import mimetypes
import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.integration import ConnectionStatus, NangoConnection
from app.models.finance_documents import FinanceDocument, IngestionRun
from app.models.task import Task
from app.services.confidence_scale import normalize_confidence_to_percent
from app.services.finance_documents import DocumentCreateInput, create_finance_document
from app.services.growth_llm import get_growth_llm
from app.services.nango import NangoError, nango_service
from app.services.prompt_assembly import assemble_prompt
from app.services.prompt_manager import PromptManager
from app.services.tool_endpoint_resolver import resolve_tool_base_url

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
_MAIL_INVOICE_NUMBER_PATTERNS = (
    re.compile(r"(?:invoice|receipt|credit(?:\s*note)?)[-_ ]+([A-Z0-9][A-Z0-9-]{3,})", re.IGNORECASE),
    re.compile(r"(?:invoice|receipt|credit(?:\s*note)?)[^A-Z0-9#]{0,16}#\s*([A-Z0-9][A-Z0-9-]{3,})", re.IGNORECASE),
    re.compile(
        r"(?:invoice|receipt|credit(?:\s*note)?)[^A-Z0-9]{0,8}(?:(?:number|no|ref|id)\b[^A-Z0-9]{0,6})?([A-Z0-9][A-Z0-9-]{3,})",
        re.IGNORECASE,
    ),
    re.compile(r"#\s*([A-Z0-9][A-Z0-9-]{4,})", re.IGNORECASE),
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
_MAIL_SEARCH_MAX_ATTEMPTS = 3
_MAIL_SEARCH_RETRY_BASE_SECONDS = 0.75
_ACCOUNTING_INVOICE_MATCH_THRESHOLD = 0.55
_ACCOUNT_CODE_ENDPOINT_CANDIDATES = (
    "/internal/data/account-codes",
    "/internal/data/accounts",
    "/internal/data/account-categories",
    "/internal/data/chart-of-accounts",
)
_TAX_CODE_ENDPOINT_CANDIDATES = (
    "/internal/data/tax-codes",
    "/internal/data/taxcodes",
    "/internal/data/tax-rates",
    "/internal/data/taxes",
)
_MAIL_TEXT_FIELD_CANDIDATES = (
    "body_text",
    "plain_text",
    "rendered_text",
    "text",
    "body",
    "preview",
    "body_html",
    "rendered_html",
    "html",
)
_TAX_AMOUNT_TEXT_PATTERNS = (
    re.compile(
        r"\b(?:tax|vat)\s*(?:amount)?\s*[:=-]?\s*((?:usd|gbp|eur|sgd|aud|cad|\$|£|€)?\s*[0-9]{1,6}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:total\s*tax|tax\s*total)\s*[:=-]?\s*((?:usd|gbp|eur|sgd|aud|cad|\$|£|€)?\s*[0-9]{1,6}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)",
        re.IGNORECASE,
    ),
)
_TAX_CODE_TEXT_PATTERN = re.compile(
    r"\b(?:tax|vat)\s*(?:code|type)\s*[:=#-]?\s*([A-Z0-9][A-Z0-9_-]{1,24})\b",
    re.IGNORECASE,
)
_DUE_DATE_TEXT_PATTERNS = (
    re.compile(
        r"\b(?:due\s*date|payment\s*due|due\s*on|due)\s*[:=#-]?\s*"
        r"([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        re.IGNORECASE,
    ),
)
_VAT_NUMBER_TEXT_PATTERNS = (
    re.compile(
        r"\b(?:VAT|GST|Tax)\s*(?:Number|No|#)\s*[:=#-]?\s*([A-Z]{2}[A-Z0-9]{6,14}|[A-Z0-9][A-Z0-9-]{6,24})\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:VAT|Tax)\s*[:=#-]\s*([A-Z]{2}[A-Z0-9]{6,14}|[A-Z0-9][A-Z0-9-]{6,24})\b",
        re.IGNORECASE,
    ),
)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _to_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_optional_uuid(value: Any) -> str | None:
    raw = _to_text(value)
    if not raw:
        return None
    try:
        return str(UUID(raw))
    except Exception:
        return None


def _resolve_mail_owner_user_id(*, extracted: dict[str, Any]) -> str | None:
    candidates: list[Any] = [
        extracted.get("mail_owner_user_id"),
        extracted.get("source_connection_user_id"),
        extracted.get("source_connection_owner_user_id"),
        extracted.get("owner_user_id"),
        extracted.get("user_id"),
        extracted.get("created_by_user_id"),
        extracted.get("requested_by_user_id"),
    ]
    mail_meta = extracted.get("mail")
    if isinstance(mail_meta, dict):
        candidates.extend(
            [
                mail_meta.get("owner_user_id"),
                mail_meta.get("user_id"),
            ]
        )
        owner_node = mail_meta.get("owner")
        if isinstance(owner_node, dict):
            candidates.append(owner_node.get("id"))

    accounting_context = extracted.get("accounting_context")
    if isinstance(accounting_context, dict):
        candidates.extend(
            [
                accounting_context.get("source_connection_user_id"),
                accounting_context.get("source_connection_owner_user_id"),
            ]
        )
        accounting_trace = accounting_context.get("trace")
        if isinstance(accounting_trace, dict):
            candidates.extend(
                [
                    accounting_trace.get("source_connection_user_id"),
                    accounting_trace.get("source_connection_owner_user_id"),
                    accounting_trace.get("owner_user_id"),
                ]
            )

    for candidate in candidates:
        normalized = _normalize_optional_uuid(candidate)
        if normalized:
            return normalized
    return None


def _infer_content_type(filename: str, storage_key: str, url: str, declared: str) -> str:
    raw = _to_text(declared).lower()
    if raw and raw != "application/octet-stream":
        return raw

    for candidate in (filename, storage_key, url):
        guess, _ = mimetypes.guess_type(_to_text(candidate))
        if guess:
            return guess

    return "application/octet-stream"


def _strip_html_to_text(raw_html: str) -> str:
    value = _to_text(raw_html)
    if not value:
        return ""
    text = re.sub(r"<\s*br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(
        r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote|table|thead|tbody|tfoot|ul|ol)\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_match_text_and_attachments(match: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    attachments = [att for att in (match.get("attachments") or []) if isinstance(att, dict)]
    text_parts = [_to_text(match.get("subject")), _to_text(match.get("snippet"))]
    sender = _to_text(
        match.get("from")
        or match.get("from_email")
        or match.get("sender")
        or match.get("sender_email")
    )
    if sender:
        text_parts.append(sender)
    for field in _MAIL_TEXT_FIELD_CANDIDATES:
        raw_value = _to_text(match.get(field))
        if not raw_value:
            continue
        normalized = _strip_html_to_text(raw_value) if "html" in field else raw_value
        normalized = normalized[:4000]
        if normalized:
            text_parts.append(normalized)
    for att in attachments:
        filename = _to_text(att.get("filename"))
        if filename:
            text_parts.append(filename)
    merged = " ".join([part for part in text_parts if part]).strip()
    return merged[:20000], attachments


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
            or (
                not parsed_candidates
                and invoice_like
                and vendor_match
                and (has_pdf_attachment or not has_any_attachment)
            )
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


def _parse_received_at_iso(value: Any) -> str | None:
    raw = _to_text(value)
    if not raw:
        return None
    try:
        stamp = float(raw)
    except Exception:
        return None
    # Mail payload commonly uses milliseconds.
    if stamp > 10_000_000_000:
        stamp = stamp / 1000.0
    try:
        return datetime.fromtimestamp(stamp, tz=UTC).isoformat()
    except Exception:
        return None


def _looks_like_invoice_number(value: Any) -> bool:
    token = _to_text(value).strip().upper()
    if len(token) < 4:
        return False
    if not re.fullmatch(r"[A-Z0-9-]+", token):
        return False
    has_digit = any(ch.isdigit() for ch in token)
    has_alpha = any(ch.isalpha() for ch in token)
    return has_digit and (has_alpha or "-" in token)


def _extract_invoice_number_from_text(raw_text: str) -> str | None:
    if not raw_text:
        return None
    for pattern in _MAIL_INVOICE_NUMBER_PATTERNS:
        for match in pattern.findall(raw_text):
            candidate = _to_text(match).upper()
            if _looks_like_invoice_number(candidate):
                return candidate
    return None


def _extract_invoice_number_from_match(match: dict[str, Any]) -> str | None:
    text, attachments = _extract_match_text_and_attachments(match)
    candidate = _extract_invoice_number_from_text(text)
    if candidate:
        return candidate

    for att in attachments:
        filename = _to_text(att.get("filename"))
        if not filename:
            continue
        filename_candidate = _extract_invoice_number_from_text(filename)
        if filename_candidate:
            return filename_candidate
    return None


def _extract_tax_amount_from_text(raw_text: str) -> float | None:
    text = _to_text(raw_text)
    if not text:
        return None
    for pattern in _TAX_AMOUNT_TEXT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        candidate = _to_text(match.group(1))
        parsed = _parse_amount_value(candidate)
        if parsed is not None:
            return round(parsed, 2)
    return None


def _extract_tax_code_from_text(raw_text: str) -> str | None:
    text = _to_text(raw_text)
    if not text:
        return None
    match = _TAX_CODE_TEXT_PATTERN.search(text)
    if not match:
        return None
    return _to_text(match.group(1)).upper() or None


def _extract_vat_number_from_text(raw_text: str) -> str | None:
    text = _to_text(raw_text)
    if not text:
        return None
    for pattern in _VAT_NUMBER_TEXT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        candidate = _to_text(match.group(1)).upper()
        if candidate:
            return candidate
    return None


def _parse_due_date_token(raw_value: str) -> str | None:
    candidate = _to_text(raw_value)
    if not candidate:
        return None
    cleaned = candidate.replace(",", " ").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%m-%d-%Y",
        "%d/%m/%y",
        "%m/%d/%y",
        "%d-%m-%y",
        "%m-%d-%y",
        "%b %d %Y",
        "%B %d %Y",
        "%d %b %Y",
        "%d %B %Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except Exception:
            continue
    parsed = _parse_date_like(cleaned)
    if parsed:
        return parsed.date().isoformat()
    return None


def _extract_due_date_from_text(raw_text: str) -> str | None:
    text = _to_text(raw_text)
    if not text:
        return None
    for pattern in _DUE_DATE_TEXT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        parsed = _parse_due_date_token(match.group(1))
        if parsed:
            return parsed
    return None


def _build_mail_invoice_details_candidate(
    *,
    extracted: dict[str, Any],
    match: dict[str, Any],
    relevance: dict[str, Any],
) -> dict[str, Any]:
    raw_text, _ = _extract_match_text_and_attachments(match)
    expected_amount = _to_float(extracted.get("amount"))
    expected_currency = _normalize_currency(extracted.get("currency"))
    candidate_amounts = relevance.get("candidate_amounts")
    selected_amount = None
    if isinstance(candidate_amounts, list) and candidate_amounts:
        scored = []
        for amount in candidate_amounts:
            parsed = _parse_amount_value(amount)
            if parsed is None:
                continue
            if expected_amount is not None:
                scored.append((abs(parsed - expected_amount), parsed))
            else:
                scored.append((0.0, parsed))
        if scored:
            scored.sort(key=lambda item: item[0])
            selected_amount = round(scored[0][1], 2)

    if selected_amount is None and expected_amount is not None:
        selected_amount = round(expected_amount, 2)

    invoice_number = _extract_invoice_number_from_match(match)
    vendor_name = (
        _to_text(extracted.get("vendor_name"))
        or _to_text(extracted.get("vendor"))
        or _to_text(extracted.get("contact_name"))
        or None
    )
    attachments = relevance.get("attachments")
    attachment_names: list[str] = []
    if isinstance(attachments, list):
        for item in attachments:
            if not isinstance(item, dict):
                continue
            name = _to_text(item.get("filename"))
            if name:
                attachment_names.append(name)

    details = {
        "email_subject": _to_text(match.get("subject")) or None,
        "email_date": _parse_received_at_iso(match.get("received_at")),
        "invoice_number": invoice_number,
        "amount_found": selected_amount,
        "currency": expected_currency,
        "vendor_name": vendor_name,
        "due_on": (
            _extract_due_date_from_text(raw_text)
            or _to_text(extracted.get("due_on") or extracted.get("due_date"))
            or None
        ),
        "category": _to_text(extracted.get("category")) or None,
        "category_name": (
            _to_text(extracted.get("category_name"))
            or _to_text(extracted.get("account_name"))
            or _to_text(extracted.get("account_category_name"))
            or None
        ),
        "account_code": _to_text(extracted.get("account_code")) or None,
        "account_name": _to_text(extracted.get("account_name")) or None,
        # Mail candidates should not rehydrate stale tax fields from older runs.
        "tax": _extract_tax_amount_from_text(raw_text),
        "tax_code": _extract_tax_code_from_text(raw_text) or None,
        "vat_number": _extract_vat_number_from_text(raw_text) or None,
        "attachments": attachment_names,
        "source": "mail_match",
    }
    if not details.get("amount_found"):
        details.pop("amount_found", None)
    return {k: v for k, v in details.items() if v not in (None, "", [])}


_MAIL_CANDIDATE_RESET_KEYS: set[str] = {
    "account_code",
    "account_category",
    "account_name",
    "category",
    "category_name",
    "account_category_name",
    "tax",
    "tax_code",
    "tax_type",
    "sales_tax_name",
    "tax_rate",
    "vat_number",
    "line_items",
    "lineItems",
    "LineItems",
    "description",
}

_MAIL_CANDIDATE_REPLACE_KEYS: set[str] = _MAIL_CANDIDATE_RESET_KEYS | {
    "invoice_number",
    "invoice_id",
    "reference",
    "vendor_name",
    "contact_name",
    "supplier_name",
    "payee",
    "amount",
    "amount_found",
    "currency",
    "due_on",
    "due_date",
    "email_subject",
    "email_date",
    "attachments",
    "source",
}


def _merge_invoice_details_with_mail_candidate(
    existing_details: dict[str, Any] | None,
    candidate: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(existing_details) if isinstance(existing_details, dict) else {}
    if not isinstance(candidate, dict):
        return merged

    # Drop non-authoritative fields when the mail candidate did not provide them.
    # This prevents stale values from previous runs from leaking into remapping.
    for key in _MAIL_CANDIDATE_RESET_KEYS:
        if key not in candidate:
            merged.pop(key, None)

    for key, value in candidate.items():
        if value in (None, "", []):
            continue
        if key in _MAIL_CANDIDATE_REPLACE_KEYS:
            merged[key] = value
            continue
        if key not in merged or _to_text(merged.get(key)) == "":
            merged[key] = value
    return merged


def _mail_invoice_candidate_score(relevance: dict[str, Any], details: dict[str, Any]) -> int:
    score = 0
    if bool(relevance.get("match_exact")):
        score += 6
    if bool(relevance.get("match_fx")):
        score += 5
    if bool(relevance.get("match_near")):
        score += 4
    if bool(relevance.get("reference_match")):
        score += 3
    if bool(relevance.get("invoice_like")):
        score += 2
    if bool(relevance.get("vendor_match")):
        score += 2
    if bool(relevance.get("has_pdf_attachment")):
        score += 2
    if _looks_like_invoice_number(details.get("invoice_number")):
        score += 3
    if details.get("amount_found") is not None:
        score += 1
    return score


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
    api_key = _to_text(settings.MAILCLI_INTERNAL_API_KEY)
    if not api_key and str(getattr(settings, "ENVIRONMENT", "development")).lower() in {
        "development",
        "dev",
        "local",
        "test",
    }:
        api_key = _to_text(os.getenv("MAILCLI_DEV_FALLBACK_INTERNAL_API_KEY", "mailcli-dev-token"))
    if not api_key:
        return {}
    return {"X-Internal-API-Key": api_key}


def _accounting_headers() -> dict[str, str]:
    if not settings.ACCOUNTINGCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.ACCOUNTINGCLI_INTERNAL_API_KEY}


def _doc_headers() -> dict[str, str]:
    if not settings.DOCCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.DOCCLI_INTERNAL_API_KEY}


def _provider_for_accounting(extracted: dict[str, Any]) -> str | None:
    provider = _to_text(extracted.get("accounting_provider") or extracted.get("provider")).lower()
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


def _is_placeholder_reference_token(value: Any) -> bool:
    token = _to_text(value).strip()
    if not token:
        return False
    lowered = token.lower()
    if lowered.startswith(("test-", "test_", "demo-", "demo_", "sample-", "sample_", "dummy-", "dummy_")):
        return True
    if lowered in {"test", "demo", "sample", "dummy", "example"}:
        return True
    return bool(re.match(r"^(?:test|demo|sample|dummy|example)[-_][a-z0-9][a-z0-9_-]{1,}$", lowered))


def _should_skip_planner_query(query: Any) -> bool:
    text = _to_text(query).strip().lower()
    if not text:
        return True
    # Ignore synthetic references that cause planner overfitting and misses.
    if re.search(r"\b(?:test|demo|sample|dummy|example)[-_][a-z0-9][a-z0-9_-]{1,}\b", text):
        return True
    return False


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
    if _is_placeholder_reference_token(reference):
        reference = None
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


def _should_reuse_cached_ingestion_run(run_status: Any, decision: dict[str, Any]) -> bool:
    status = _to_text(run_status).lower()
    if status == "completed":
        return True
    if status != "no_match":
        return False
    if bool(decision.get("mail_infra_error")) or bool(decision.get("mail_infra_hard_error")):
        return False
    return True


def _collect_account_code_catalog_from_extracted(extracted: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    accounting_context = extracted.get("accounting_context")
    if isinstance(accounting_context, dict):
        catalog = accounting_context.get("account_code_catalog")
        if isinstance(catalog, list):
            out.extend([entry for entry in catalog if isinstance(entry, dict)])

    ingestion_result_meta = extracted.get("ingestion_result_meta")
    if isinstance(ingestion_result_meta, dict):
        accounting_meta = ingestion_result_meta.get("accounting")
        if isinstance(accounting_meta, dict):
            catalog = accounting_meta.get("account_code_catalog")
            if isinstance(catalog, list):
                out.extend([entry for entry in catalog if isinstance(entry, dict)])

    return out


def _collect_tax_code_catalog_from_extracted(extracted: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    accounting_context = extracted.get("accounting_context")
    if isinstance(accounting_context, dict):
        catalog = accounting_context.get("tax_code_catalog")
        if isinstance(catalog, list):
            out.extend([entry for entry in catalog if isinstance(entry, dict)])

    ingestion_result_meta = extracted.get("ingestion_result_meta")
    if isinstance(ingestion_result_meta, dict):
        accounting_meta = ingestion_result_meta.get("accounting")
        if isinstance(accounting_meta, dict):
            catalog = accounting_meta.get("tax_code_catalog")
            if isinstance(catalog, list):
                out.extend([entry for entry in catalog if isinstance(entry, dict)])

    return out


def _extract_invoice_details(extracted: dict[str, Any]) -> dict[str, Any] | None:
    account_catalog = _collect_account_code_catalog_from_extracted(extracted)
    for key in ("invoice_details", "matched_invoice", "accounting_invoice_context"):
        candidate = extracted.get(key)
        if isinstance(candidate, dict) and candidate:
            details = dict(candidate)
            account_code = _to_text(
                details.get("account_code")
                or details.get("account_category")
            )
            if not account_code:
                account_code = _find_account_code_from_catalog(
                    _to_text(
                        details.get("category")
                        or details.get("category_name")
                        or details.get("account_name")
                        or details.get("accountName")
                        or details.get("account_category_name")
                    ),
                    account_catalog,
                )
            account_name = _to_text(
                details.get("account_name")
                or details.get("accountName")
                or details.get("account_category_name")
                or details.get("category_name")
                or details.get("general_ledger_name")
                or details.get("ledger_account_name")
            )
            if not account_name and account_code:
                account_name = _find_account_name_from_catalog(account_code, account_catalog) or ""
            if account_code:
                details["account_code"] = account_code
            if account_name:
                details["account_name"] = account_name
                details["category"] = account_name
                details["category_name"] = account_name
            return details

    details: dict[str, Any] = {}
    invoice_number = _to_text(extracted.get("invoice_number") or extracted.get("invoice_id"))
    if invoice_number:
        details["invoice_number"] = invoice_number
    reference = _to_text(extracted.get("reference"))
    if reference and "invoice_number" not in details:
        details["invoice_number"] = reference
    description = _to_text(extracted.get("description"))
    if description:
        details["description"] = description[:200]
    vendor_name = _to_text(
        extracted.get("vendor_name") or extracted.get("vendor") or extracted.get("contact_name")
    )
    if vendor_name:
        details["vendor_name"] = vendor_name
    amount = extracted.get("amount")
    if amount is not None:
        details["amount_found"] = amount
    currency = _to_text(extracted.get("currency"))
    if currency:
        details["currency"] = currency
    due_on = _to_text(extracted.get("due_on") or extracted.get("due_date"))
    if due_on:
        details["due_on"] = due_on
    account_code = _to_text(extracted.get("account_code") or extracted.get("account_category"))
    if account_code:
        details["account_code"] = account_code
    category_name = _to_text(extracted.get("category") or extracted.get("category_name"))
    if category_name:
        details["category"] = category_name
        details["category_name"] = category_name
    account_name = _to_text(
        extracted.get("account_name")
        or extracted.get("account_category_name")
        or extracted.get("category_name")
        or extracted.get("general_ledger_name")
        or extracted.get("ledger_account_name")
    )
    if not account_name and account_code:
        account_name = _find_account_name_from_catalog(account_code, account_catalog) or ""
    if account_name:
        details["account_name"] = account_name
        details["category"] = account_name
        details["category_name"] = account_name
    tax = extracted.get("tax")
    if tax is not None:
        details["tax"] = tax
    tax_code = _to_text(extracted.get("tax_code") or extracted.get("tax_type"))
    if tax_code:
        details["tax_code"] = tax_code
    vat_number = _to_text(
        extracted.get("vat_number")
        or extracted.get("vat_no")
        or extracted.get("tax_number")
    )
    if vat_number:
        details["vat_number"] = vat_number
    line_items = extracted.get("line_items")
    if isinstance(line_items, list) and line_items:
        details["line_items"] = line_items
        if "description" not in details:
            first_description = _first_invoice_line_description(line_items)
            if first_description:
                details["description"] = first_description[:200]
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


def _extract_rows_from_payload(payload: Any, *, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []

    for key in keys:
        direct = payload.get(key)
        if isinstance(direct, list):
            return [row for row in direct if isinstance(row, dict)]

    nested_data = payload.get("data")
    if isinstance(nested_data, dict):
        rows = _extract_rows_from_payload(nested_data, keys=keys)
        if rows:
            return rows
    if isinstance(nested_data, list):
        return [row for row in nested_data if isinstance(row, dict)]
    return []


def _normalize_account_code_catalog(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        code = _to_text(
            row.get("code")
            or row.get("Code")
            or row.get("account_code")
            or row.get("accountCode")
            or row.get("AccountCode")
            or row.get("nominal_code")
            or row.get("nominalCode")
            or row.get("ledger_account_id")
            or row.get("ledgerAccountId")
        )
        name = _to_text(
            row.get("name")
            or row.get("Name")
            or row.get("description")
            or row.get("account_name")
            or row.get("accountName")
            or row.get("display_name")
            or row.get("displayName")
            or row.get("title")
        )
        platform_record_id = _to_text(
            row.get("platform_record_id")
            or row.get("platformRecordId")
            or row.get("id")
            or row.get("url")
        )
        default_tax_code = _to_text(
            row.get("default_tax_code")
            or row.get("defaultTaxCode")
            or row.get("DefaultTaxCode")
            or row.get("tax_code")
            or row.get("taxCode")
            or row.get("TaxCode")
            or row.get("tax_type")
            or row.get("taxType")
            or row.get("TaxType")
        )
        default_tax_name = _to_text(
            row.get("default_tax_name")
            or row.get("defaultTaxName")
            or row.get("DefaultTaxName")
            or row.get("tax_name")
            or row.get("taxName")
            or row.get("TaxName")
        )
        default_tax_rate_raw = next(
            (
                value
                for value in (
                    row.get("default_tax_rate"),
                    row.get("defaultTaxRate"),
                    row.get("DefaultTaxRate"),
                    row.get("tax_rate"),
                    row.get("taxRate"),
                    row.get("TaxRate"),
                    row.get("effective_rate"),
                    row.get("effectiveRate"),
                    row.get("EffectiveRate"),
                )
                if value is not None
            ),
            None,
        )
        default_tax_rate = _parse_percent_value(default_tax_rate_raw)
        key = f"{code}|{platform_record_id}|{name}".strip("|").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "code": code or None,
                "name": name or None,
                "platform_record_id": platform_record_id or None,
                "default_tax_code": default_tax_code or None,
                "default_tax_name": default_tax_name or None,
                "default_tax_rate": round(default_tax_rate, 4) if default_tax_rate is not None else None,
                "raw": row,
            }
        )
    return out


def _parse_percent_value(value: Any) -> float | None:
    parsed = _parse_amount_value(value)
    if parsed is not None:
        return parsed
    text = _to_text(value).replace("%", "")
    if not text:
        return None
    try:
        return float(text)
    except Exception:
        return None


def _normalize_tax_code_catalog(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        code = _to_text(
            row.get("code")
            or row.get("Code")
            or row.get("tax_code")
            or row.get("taxCode")
            or row.get("TaxType")
            or row.get("tax_type")
            or row.get("taxType")
            or row.get("band")
        )
        name = _to_text(
            row.get("name")
            or row.get("Name")
            or row.get("description")
            or row.get("title")
            or row.get("display_name")
            or row.get("displayName")
            or row.get("tax_name")
            or row.get("taxName")
        )
        rate_raw = next(
            (
                value
                for value in (
                    row.get("rate"),
                    row.get("tax_rate"),
                    row.get("taxRate"),
                    row.get("effective_rate"),
                    row.get("effectiveRate"),
                    row.get("EffectiveRate"),
                    row.get("display_tax_rate"),
                    row.get("displayTaxRate"),
                    row.get("DisplayTaxRate"),
                    row.get("percentage"),
                    row.get("Rate"),
                    row.get("RateValue"),
                )
                if value is not None
            ),
            None,
        )
        rate = _parse_percent_value(rate_raw)
        platform_record_id = _to_text(
            row.get("platform_record_id")
            or row.get("platformRecordId")
            or row.get("id")
            or row.get("url")
        )
        key = f"{code}|{platform_record_id}|{name}|{rate}".strip("|").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "code": code or None,
                "name": name or None,
                "rate": round(float(rate), 4) if rate is not None else None,
                "platform_record_id": platform_record_id or None,
                "raw": row,
            }
        )
    return out


def _normalize_token(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _to_text(value).lower())


def _find_account_code_from_catalog(raw_value: Any, account_codes: list[dict[str, Any]]) -> str | None:
    token = _normalize_token(raw_value)
    if not token:
        return None
    for entry in account_codes:
        code = _to_text(entry.get("code"))
        platform_record_id = _to_text(entry.get("platform_record_id"))
        name = _to_text(entry.get("name"))
        if token in {
            _normalize_token(code),
            _normalize_token(platform_record_id),
            _normalize_token(name),
        }:
            return code or None
    return None


def _find_account_name_from_catalog(raw_value: Any, account_codes: list[dict[str, Any]]) -> str | None:
    token = _normalize_token(raw_value)
    if not token:
        return None
    for entry in account_codes:
        code = _to_text(entry.get("code"))
        platform_record_id = _to_text(entry.get("platform_record_id"))
        name = _to_text(entry.get("name"))
        if token in {
            _normalize_token(code),
            _normalize_token(platform_record_id),
            _normalize_token(name),
        }:
            return name or None
    return None


def _find_account_catalog_entry(raw_value: Any, account_codes: list[dict[str, Any]]) -> dict[str, Any] | None:
    token = _normalize_token(raw_value)
    if not token:
        return None
    for entry in account_codes:
        code = _to_text(entry.get("code"))
        platform_record_id = _to_text(entry.get("platform_record_id"))
        name = _to_text(entry.get("name"))
        if token in {
            _normalize_token(code),
            _normalize_token(platform_record_id),
            _normalize_token(name),
        }:
            return entry
    return None


def _find_tax_code_from_catalog(raw_value: Any, tax_codes: list[dict[str, Any]]) -> str | None:
    token = _normalize_token(raw_value)
    if not token:
        return None
    for entry in tax_codes:
        code = _to_text(entry.get("code"))
        platform_record_id = _to_text(entry.get("platform_record_id"))
        name = _to_text(entry.get("name"))
        if token in {
            _normalize_token(code),
            _normalize_token(platform_record_id),
            _normalize_token(name),
        }:
            return code or None
    return None


def _find_tax_name_from_catalog(raw_value: Any, tax_codes: list[dict[str, Any]]) -> str | None:
    token = _normalize_token(raw_value)
    if not token:
        return None
    for entry in tax_codes:
        code = _to_text(entry.get("code"))
        platform_record_id = _to_text(entry.get("platform_record_id"))
        name = _to_text(entry.get("name"))
        if token in {
            _normalize_token(code),
            _normalize_token(platform_record_id),
            _normalize_token(name),
        }:
            return name or None
    return None


def _resolve_tax_rate_for_code(tax_code: str | None, tax_codes: list[dict[str, Any]]) -> float | None:
    if not tax_code:
        return None
    token = _normalize_token(tax_code)
    if not token:
        return None
    for entry in tax_codes:
        code_token = _normalize_token(entry.get("code"))
        id_token = _normalize_token(entry.get("platform_record_id"))
        name_token = _normalize_token(entry.get("name"))
        if token in {code_token, id_token, name_token}:
            rate = _parse_percent_value(entry.get("rate"))
            if rate is not None:
                return round(rate, 4)
    return None


def _is_expense_friendly_tax_code(entry: dict[str, Any]) -> bool:
    code = _to_text(entry.get("code")).upper()
    name = _to_text(entry.get("name")).upper()
    token = f"{code} {name}"
    if "OUTPUT" in token or "SALES" in token:
        return False
    return True


def _pick_tax_code_from_catalog(
    *,
    tax_codes: list[dict[str, Any]],
    tax_value: float | None,
    amount_value: float | None,
) -> str | None:
    if not tax_codes:
        return None

    implied_rate: float | None = None
    if tax_value is not None and amount_value is not None and abs(amount_value) > 0.01:
        implied_rate = round(abs(tax_value) / abs(amount_value) * 100.0, 4)

    def _score(entry: dict[str, Any]) -> float:
        code = _to_text(entry.get("code")).upper()
        name = _to_text(entry.get("name")).upper()
        token = f"{code} {name}"
        rate = _parse_percent_value(entry.get("rate"))

        score = 0.0
        if _is_expense_friendly_tax_code(entry):
            score += 2.0
        if "INPUT" in token:
            score += 1.0
        if "NONE" in token or "NO VAT" in token or "EXEMPT" in token:
            score += 1.0
        if "OUTPUT" in token or "SALES" in token:
            score -= 2.5

        if implied_rate is not None and rate is not None:
            score -= abs(rate - implied_rate) / 20.0
            if abs(rate - implied_rate) <= 0.25:
                score += 3.0
            elif abs(rate - implied_rate) <= 1.0:
                score += 1.5
        elif tax_value is None or abs(tax_value) <= 0.0001:
            if rate is not None and abs(rate) <= 0.01:
                score += 2.0
            if "NONE" in token or "ZERO" in token or "EXEMPT" in token:
                score += 1.0

        return score

    ranked = sorted(
        (
            (_score(entry), _to_text(entry.get("code")), entry)
            for entry in tax_codes
            if _to_text(entry.get("code"))
        ),
        key=lambda item: item[0],
        reverse=True,
    )
    if not ranked:
        return None
    best_score, best_code, _ = ranked[0]
    if implied_rate is not None and best_score < 0.5:
        return None
    if implied_rate is None and best_score < 0.0:
        return None
    return best_code or None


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


def _extract_invoice_line_items(row: dict[str, Any]) -> list[dict[str, Any]]:
    for key in (
        "line_items",
        "lineItems",
        "LineItems",
        "bill_items",
        "billItems",
        "BillItems",
        "invoice_lines",
        "invoiceLines",
        "InvoiceLines",
        "Line",
    ):
        value = row.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _first_non_empty_text(values: list[Any]) -> str | None:
    for value in values:
        text = _to_text(value)
        if text:
            return text
    return None


def _extract_account_code(
    row: dict[str, Any],
    line_items: list[dict[str, Any]],
    account_codes: list[dict[str, Any]] | None = None,
) -> str | None:
    account_codes = account_codes or []
    direct = _first_non_empty_text(
        [
            row.get("account_code"),
            row.get("accountCode"),
            row.get("AccountCode"),
            row.get("account_category"),
            row.get("accountCategory"),
            row.get("AccountCategory"),
            row.get("ledger_account_id"),
            row.get("ledgerAccountId"),
            row.get("nominal_code"),
            row.get("nominalCode"),
        ]
    )
    if not direct and account_codes:
        direct = _find_account_code_from_catalog(
            _first_non_empty_text(
                [
                    row.get("category"),
                    row.get("Category"),
                    row.get("account_category"),
                    row.get("accountCategory"),
                    row.get("description"),
                ]
            ),
            account_codes,
        )
    if direct:
        return direct

    for item in line_items:
        item_code = _first_non_empty_text(
            [
                item.get("account_code"),
                item.get("accountCode"),
                item.get("AccountCode"),
                item.get("account_category"),
                item.get("accountCategory"),
                item.get("AccountCategory"),
                item.get("ledger_account_id"),
                item.get("ledgerAccountId"),
                item.get("nominal_code"),
                item.get("nominalCode"),
            ]
        )
        if not item_code and account_codes:
            item_code = _find_account_code_from_catalog(
                _first_non_empty_text(
                    [
                        item.get("category"),
                        item.get("Category"),
                        item.get("account_category"),
                        item.get("accountCategory"),
                        item.get("description"),
                    ]
                ),
                account_codes,
            )
        if item_code:
            return item_code
    return None


def _extract_account_name(
    row: dict[str, Any],
    line_items: list[dict[str, Any]],
    *,
    account_code: str | None = None,
    account_codes: list[dict[str, Any]] | None = None,
) -> str | None:
    account_codes = account_codes or []
    account_code_token = _normalize_token(account_code)

    def _clean_name(value: Any) -> str | None:
        text = _to_text(value)
        if not text:
            return None
        token = _normalize_token(text)
        if token and token == account_code_token:
            return None
        return text

    direct = _first_non_empty_text(
        [
            row.get("account_name"),
            row.get("accountName"),
            row.get("AccountName"),
            row.get("account_category_name"),
            row.get("accountCategoryName"),
            row.get("AccountCategoryName"),
            row.get("category_name"),
            row.get("categoryName"),
            row.get("CategoryName"),
            row.get("general_ledger_name"),
            row.get("generalLedgerName"),
            row.get("ledger_account_name"),
            row.get("ledgerAccountName"),
            row.get("name"),
        ]
    )
    cleaned_direct = _clean_name(direct)
    if cleaned_direct:
        return cleaned_direct

    if account_codes:
        mapped_from_row = _find_account_name_from_catalog(
            _first_non_empty_text(
                [
                    row.get("account_code"),
                    row.get("accountCode"),
                    row.get("AccountCode"),
                    row.get("account_category"),
                    row.get("accountCategory"),
                    row.get("AccountCategory"),
                    row.get("category"),
                    row.get("Category"),
                ]
            ),
            account_codes,
        )
        cleaned_mapped_from_row = _clean_name(mapped_from_row)
        if cleaned_mapped_from_row:
            return cleaned_mapped_from_row

    for item in line_items:
        item_name = _first_non_empty_text(
            [
                item.get("account_name"),
                item.get("accountName"),
                item.get("AccountName"),
                item.get("account_category_name"),
                item.get("accountCategoryName"),
                item.get("AccountCategoryName"),
                item.get("category_name"),
                item.get("categoryName"),
                item.get("CategoryName"),
                item.get("general_ledger_name"),
                item.get("generalLedgerName"),
                item.get("ledger_account_name"),
                item.get("ledgerAccountName"),
                item.get("name"),
                item.get("description"),
            ]
        )
        cleaned_item_name = _clean_name(item_name)
        if cleaned_item_name:
            return cleaned_item_name

        if account_codes:
            mapped_from_item = _find_account_name_from_catalog(
                _first_non_empty_text(
                    [
                        item.get("account_code"),
                        item.get("accountCode"),
                        item.get("AccountCode"),
                        item.get("account_category"),
                        item.get("accountCategory"),
                        item.get("AccountCategory"),
                        item.get("category"),
                        item.get("Category"),
                    ]
                ),
                account_codes,
            )
            cleaned_mapped_from_item = _clean_name(mapped_from_item)
            if cleaned_mapped_from_item:
                return cleaned_mapped_from_item

    if account_codes and account_code:
        mapped_from_code = _find_account_name_from_catalog(account_code, account_codes)
        cleaned_mapped_from_code = _clean_name(mapped_from_code)
        if cleaned_mapped_from_code:
            return cleaned_mapped_from_code

    return None


def _extract_tax_value(row: dict[str, Any], line_items: list[dict[str, Any]]) -> float | None:
    direct = _parse_amount_value(
        row.get("tax")
        or row.get("tax_amount")
        or row.get("taxAmount")
        or row.get("TaxAmount")
        or row.get("total_tax")
        or row.get("totalTax")
        or row.get("TotalTax")
        or row.get("vat_amount")
        or row.get("vatAmount")
        or row.get("VatAmount")
    )
    if direct is not None:
        return round(direct, 2)

    item_tax_values: list[float] = []
    for item in line_items:
        parsed = _parse_amount_value(
            item.get("tax")
            or item.get("tax_amount")
            or item.get("taxAmount")
            or item.get("TaxAmount")
            or item.get("manual_sales_tax_amount")
            or item.get("manualSalesTaxAmount")
        )
        if parsed is not None:
            item_tax_values.append(parsed)
    if item_tax_values:
        return round(sum(item_tax_values), 2)
    return None


def _extract_tax_code(
    row: dict[str, Any],
    line_items: list[dict[str, Any]],
    tax_codes: list[dict[str, Any]] | None = None,
) -> str | None:
    tax_codes = tax_codes or []
    direct = _first_non_empty_text(
        [
            row.get("tax_code"),
            row.get("taxCode"),
            row.get("TaxCode"),
            row.get("tax_type"),
            row.get("taxType"),
            row.get("TaxType"),
            row.get("sales_tax_name"),
            row.get("salesTaxName"),
        ]
    )
    if direct and tax_codes:
        mapped = _find_tax_code_from_catalog(direct, tax_codes)
        if mapped:
            return mapped
    if direct:
        return direct

    for item in line_items:
        item_code = _first_non_empty_text(
            [
                item.get("tax_code"),
                item.get("taxCode"),
                item.get("TaxCode"),
                item.get("tax_type"),
                item.get("taxType"),
                item.get("TaxType"),
                item.get("sales_tax_name"),
                item.get("salesTaxName"),
            ]
        )
        if item_code and tax_codes:
            mapped = _find_tax_code_from_catalog(item_code, tax_codes)
            if mapped:
                return mapped
        if item_code:
            return item_code
    return None


def _extract_vat_number(row: dict[str, Any]) -> str | None:
    direct = _first_non_empty_text(
        [
            row.get("vat_number"),
            row.get("vatNumber"),
            row.get("VATNumber"),
            row.get("vat_no"),
            row.get("vatNo"),
            row.get("VATNo"),
            row.get("tax_number"),
            row.get("taxNumber"),
            row.get("TaxNumber"),
            row.get("sales_tax_registration_number"),
            row.get("salesTaxRegistrationNumber"),
            row.get("SalesTaxRegistrationNumber"),
        ]
    )
    if direct:
        return direct

    contact = row.get("contact") or row.get("Contact")
    if isinstance(contact, dict):
        return _first_non_empty_text(
            [
                contact.get("vat_number"),
                contact.get("vatNumber"),
                contact.get("VATNumber"),
                contact.get("vat_no"),
                contact.get("vatNo"),
                contact.get("VATNo"),
                contact.get("tax_number"),
                contact.get("taxNumber"),
                contact.get("TaxNumber"),
                contact.get("sales_tax_registration_number"),
                contact.get("salesTaxRegistrationNumber"),
                contact.get("SalesTaxRegistrationNumber"),
            ]
        )
    return None


def _normalize_accounting_invoice_row(
    row: dict[str, Any],
    *,
    provider: str,
    account_codes: list[dict[str, Any]] | None = None,
    tax_codes: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    account_codes = account_codes or []
    tax_codes = tax_codes or []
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
    due_date = _to_text(
        row.get("due_on")
        or row.get("dueOn")
        or row.get("due_date")
        or row.get("DueDate")
        or row.get("DueDateString")
    )
    status = _to_text(row.get("status") or row.get("Status"))
    contact_name = _extract_invoice_contact_name(row)
    line_items = _extract_invoice_line_items(row)
    account_code = _extract_account_code(row, line_items, account_codes)
    account_entry = _find_account_catalog_entry(account_code, account_codes) if account_code else None
    account_name = _extract_account_name(
        row,
        line_items,
        account_code=account_code,
        account_codes=account_codes,
    )
    tax = _extract_tax_value(row, line_items)
    tax_code = _extract_tax_code(row, line_items, tax_codes)
    tax_rate = _resolve_tax_rate_for_code(tax_code, tax_codes)
    vat_number = _extract_vat_number(row)
    account_default_tax_code = _to_text(account_entry.get("default_tax_code")) if isinstance(account_entry, dict) else ""
    account_default_tax_name = _to_text(account_entry.get("default_tax_name")) if isinstance(account_entry, dict) else ""
    account_default_tax_rate = _parse_percent_value(account_entry.get("default_tax_rate")) if isinstance(account_entry, dict) else None
    if account_default_tax_code and not account_default_tax_name:
        account_default_tax_name = _find_tax_name_from_catalog(account_default_tax_code, tax_codes) or ""
    if account_default_tax_code and account_default_tax_rate is None:
        account_default_tax_rate = _resolve_tax_rate_for_code(account_default_tax_code, tax_codes)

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
        "due_on": due_date or None,
        "status": status or None,
        "vendor_name": contact_name,
        "account_code": account_code,
        "account_name": account_name,
        "category": account_name or account_code,
        "category_name": account_name,
        "tax": tax,
        "tax_code": tax_code,
        "tax_rate": tax_rate,
        "account_default_tax_code": account_default_tax_code or None,
        "account_default_tax_name": account_default_tax_name or None,
        "account_default_tax_rate": round(account_default_tax_rate, 4) if account_default_tax_rate is not None else None,
        "vat_number": vat_number,
        "line_items": line_items,
    }


def _first_invoice_line_description(line_items: Any) -> str | None:
    if not isinstance(line_items, list):
        return None
    for item in line_items:
        if not isinstance(item, dict):
            continue
        description = _to_text(item.get("description") or item.get("Description"))
        if description:
            return description
    return None


def _apply_invoice_fields_to_extracted_data(
    extracted: dict[str, Any],
    invoice_details: dict[str, Any] | None,
) -> None:
    if not isinstance(invoice_details, dict):
        return
    line_items_value = (
        invoice_details.get("line_items")
        if isinstance(invoice_details.get("line_items"), list)
        else invoice_details.get("lineItems")
        if isinstance(invoice_details.get("lineItems"), list)
        else invoice_details.get("LineItems")
        if isinstance(invoice_details.get("LineItems"), list)
        else []
    )
    line_items = line_items_value if isinstance(line_items_value, list) else []
    line_items_from_invoice = bool(line_items)
    if not line_items:
        fallback_line_items_value = (
            extracted.get("line_items")
            if isinstance(extracted.get("line_items"), list)
            else extracted.get("lineItems")
            if isinstance(extracted.get("lineItems"), list)
            else extracted.get("LineItems")
            if isinstance(extracted.get("LineItems"), list)
            else []
        )
        line_items = fallback_line_items_value if isinstance(fallback_line_items_value, list) else []

    invoice_number = _to_text(
        invoice_details.get("invoice_number")
        or invoice_details.get("invoiceNumber")
        or invoice_details.get("invoice_id")
        or invoice_details.get("invoiceId")
        or invoice_details.get("reference")
    )
    if invoice_number:
        extracted["invoice_number"] = invoice_number

    due_on = _to_text(
        invoice_details.get("due_on")
        or invoice_details.get("dueOn")
        or invoice_details.get("due_date")
        or invoice_details.get("dueDate")
    )
    if due_on:
        extracted["due_on"] = due_on
        if not _to_text(extracted.get("due_date")):
            extracted["due_date"] = due_on

    account_catalog = _collect_account_code_catalog_from_extracted(extracted)
    tax_catalog = _collect_tax_code_catalog_from_extracted(extracted)
    account_code = _to_text(
        invoice_details.get("account_code")
        or invoice_details.get("accountCode")
        or invoice_details.get("account_category")
        or invoice_details.get("accountCategory")
    )
    if not account_code:
        account_code = _find_account_code_from_catalog(
            _to_text(
                extracted.get("category")
                or extracted.get("category_name")
                or extracted.get("account_name")
                or extracted.get("account_category_name")
            ),
            account_catalog,
        )
    if not account_code:
        account_code = _find_account_code_from_catalog(
            _to_text(
                invoice_details.get("category")
                or invoice_details.get("category_name")
                or invoice_details.get("account_name")
                or invoice_details.get("accountName")
                or invoice_details.get("account_category_name")
            ),
            account_catalog,
        )
    if not account_code:
        account_code = _extract_account_code(
            invoice_details,
            line_items,
            account_catalog,
        ) or ""
    if account_code:
        extracted["account_code"] = account_code
        extracted["account_category"] = account_code

    account_entry = _find_account_catalog_entry(account_code, account_catalog) if account_code else None
    account_default_tax_code = _to_text(account_entry.get("default_tax_code")) if isinstance(account_entry, dict) else ""
    account_default_tax_name = _to_text(account_entry.get("default_tax_name")) if isinstance(account_entry, dict) else ""
    account_default_tax_rate = _parse_percent_value(account_entry.get("default_tax_rate")) if isinstance(account_entry, dict) else None
    if account_default_tax_code and not account_default_tax_name:
        account_default_tax_name = _find_tax_name_from_catalog(account_default_tax_code, tax_catalog) or ""
    if account_default_tax_code and account_default_tax_rate is None:
        account_default_tax_rate = _resolve_tax_rate_for_code(account_default_tax_code, tax_catalog)
    if account_default_tax_code:
        extracted["account_default_tax_code"] = account_default_tax_code
    if account_default_tax_name:
        extracted["account_default_tax_name"] = account_default_tax_name
    if account_default_tax_rate is not None:
        extracted["account_default_tax_rate"] = round(account_default_tax_rate, 4)

    account_name = _to_text(
        invoice_details.get("account_name")
        or invoice_details.get("accountName")
        or invoice_details.get("account_category_name")
        or invoice_details.get("category_name")
        or invoice_details.get("general_ledger_name")
        or invoice_details.get("ledger_account_name")
    )
    if account_code:
        mapped_account_name = _find_account_name_from_catalog(
            account_code,
            account_catalog,
        ) or ""
        if mapped_account_name:
            account_name = mapped_account_name
    if not account_name:
        account_name = _to_text(
            extracted.get("account_name")
            or extracted.get("account_category_name")
            or extracted.get("category_name")
            or extracted.get("category")
        )
    category_name = _to_text(
        invoice_details.get("category")
        or invoice_details.get("category_name")
    )
    if not category_name:
        category_name = account_name
    if category_name:
        extracted["category"] = category_name
        extracted["category_name"] = category_name
        extracted["account_category_name"] = category_name
    if account_name:
        extracted["account_name"] = account_name

    tax_value = invoice_details.get("tax")
    if tax_value is None:
        tax_value = _extract_tax_value(
            invoice_details,
            line_items,
        )
    parsed_tax = _parse_amount_value(tax_value)
    if parsed_tax is not None:
        extracted["tax"] = round(parsed_tax, 2)
    elif _to_text(tax_value):
        extracted["tax"] = _to_text(tax_value)

    tax_code = _to_text(
        invoice_details.get("tax_code")
        or invoice_details.get("taxCode")
        or invoice_details.get("tax_type")
        or invoice_details.get("taxType")
        or invoice_details.get("sales_tax_name")
        or invoice_details.get("salesTaxName")
    )
    if tax_code and tax_catalog:
        tax_code = _find_tax_code_from_catalog(tax_code, tax_catalog) or tax_code
    if not tax_code:
        tax_code = _extract_tax_code(
            invoice_details,
            line_items if line_items_from_invoice else [],
            tax_catalog,
        ) or ""
    if not tax_code:
        candidate_amount = _parse_amount_value(
            invoice_details.get("amount")
            or invoice_details.get("amount_found")
            or extracted.get("amount")
        )
        if (
            line_items_from_invoice
            or parsed_tax is not None
            or candidate_amount is not None
        ):
            tax_code = _pick_tax_code_from_catalog(
                tax_codes=tax_catalog,
                tax_value=parsed_tax,
                amount_value=candidate_amount,
            ) or ""
    if tax_code:
        extracted["tax_code"] = tax_code

    vat_number = _to_text(
        invoice_details.get("vat_number")
        or invoice_details.get("vatNumber")
        or invoice_details.get("vat_no")
        or invoice_details.get("vatNo")
        or invoice_details.get("tax_number")
        or invoice_details.get("taxNumber")
        or invoice_details.get("sales_tax_registration_number")
        or invoice_details.get("salesTaxRegistrationNumber")
    )
    if not vat_number:
        vat_number = _extract_vat_number(invoice_details) or ""
    if vat_number:
        extracted["vat_number"] = vat_number

    vendor_name = _to_text(
        invoice_details.get("vendor_name")
        or invoice_details.get("vendorName")
        or invoice_details.get("contact_name")
        or invoice_details.get("contactName")
        or invoice_details.get("supplier_name")
        or invoice_details.get("supplierName")
        or invoice_details.get("payee")
    )
    if not vendor_name:
        vendor_name = _extract_invoice_contact_name(invoice_details)
    if vendor_name:
        extracted["vendor"] = vendor_name
        extracted["vendor_name"] = vendor_name
        extracted["contact_name"] = vendor_name

    if isinstance(line_items, list) and line_items:
        extracted["line_items"] = line_items
        if not _to_text(extracted.get("description")):
            first_description = _first_invoice_line_description(line_items)
            if first_description:
                extracted["description"] = first_description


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
    account_codes: list[dict[str, Any]] | None = None,
    tax_codes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    account_codes = account_codes or []
    tax_codes = tax_codes or []
    scored: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        candidate = _normalize_accounting_invoice_row(
            row,
            provider=provider,
            account_codes=account_codes,
            tax_codes=tax_codes,
        )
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
    mail_infra_error = False
    mail_success_attempts = 0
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
        status_value = _to_text(data.get("status")).lower()
        if status_value in {"infra_error", "transient_error"}:
            mail_infra_error = True
        elif status_value in {"ok", "success"}:
            mail_success_attempts += 1
        attempts = data.get("query_attempts")
        if isinstance(attempts, list):
            for attempt in attempts:
                if not isinstance(attempt, dict):
                    continue
                attempt_status = _to_text(attempt.get("status")).lower()
                if attempt_status in {"infra_error", "transient_error"}:
                    mail_infra_error = True
                    continue
                if attempt_status in {"ok", "success"}:
                    mail_success_attempts += 1
                error_text = _to_text(attempt.get("error")).lower()
                if any(
                    token in error_text
                    for token in (
                        "502 bad gateway",
                        "503 service unavailable",
                        "504 gateway timeout",
                        "connection refused",
                        "timed out",
                    )
                ):
                    mail_infra_error = True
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
    for key in ("invoice_details", "matched_invoice", "accounting_invoice_context"):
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
    mail_infra_hard_error = bool(
        mail_infra_error
        and mail_success_attempts <= 0
        and not invoice_found
        and not invoice_extracted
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
    if mail_infra_hard_error:
        confidence = min(confidence, 0.15)
    if len(evidence_doc_ids) >= 3:
        confidence += 0.05
    confidence = round(min(confidence, 0.98), 2)

    graduation_threshold = max(
        0.0,
        min(1.0, float(getattr(settings, "GRADUATION_CONFIDENCE_THRESHOLD", 0.6))),
    )
    strong_extraction_signal = bool(
        has_invoice_details
        or amount_exact_matches > 0
        or accounting_matched
        or fx_instances
    )
    skip_research = bool(
        invoice_found
        and invoice_extracted
        and strong_extraction_signal
        and confidence >= graduation_threshold
    )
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
    if mail_infra_error:
        reason_bits.append("mail_infra_error")
    if mail_infra_hard_error:
        reason_bits.append("mail_infra_hard")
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
    if mail_infra_hard_error:
        tags.append("ingestion_retryable_error")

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
        "mail_infra_error": mail_infra_error,
        "mail_infra_hard_error": mail_infra_hard_error,
        "mail_success_attempts": mail_success_attempts,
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
        "mail_infra_error": mail_infra_error,
        "mail_infra_hard_error": mail_infra_hard_error,
        "mail_success_attempts": mail_success_attempts,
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
    document_kind: str = "invoice_attachment",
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
            document_kind=document_kind,
            content_type=content_type,
            size_bytes=max(size_bytes, 0),
            source="mailcli_search",
            source_ref=source_ref,
        ),
    )
    return str(doc.id)


def _pdf_escape_text(value: str) -> str:
    text = _to_text(value)
    if not text:
        return ""
    cleaned_chars: list[str] = []
    for ch in text:
        code = ord(ch)
        # Keep simple printable ASCII for deterministic lightweight PDF rendering.
        if 32 <= code <= 126:
            cleaned_chars.append(ch)
        elif ch in {"\t", "\n", "\r"}:
            cleaned_chars.append(" ")
        else:
            cleaned_chars.append("?")
    cleaned = "".join(cleaned_chars)
    cleaned = cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _wrap_text_for_pdf(value: str, *, max_chars: int = 96, max_lines: int = 120) -> list[str]:
    text = _to_text(value)
    if not text:
        return []
    tokens = text.split()
    if not tokens:
        return []
    lines: list[str] = []
    current = ""
    for token in tokens:
        candidate = token if not current else f"{current} {token}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            lines.append(current)
        if len(lines) >= max_lines:
            break
        # Very long token fallback.
        while len(token) > max_chars and len(lines) < max_lines:
            lines.append(token[:max_chars])
            token = token[max_chars:]
        current = token
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines[:max_lines]


def _render_simple_text_pdf(lines: list[str]) -> bytes:
    if not lines:
        lines = ["No content available"]

    visible_lines = lines[:52]
    stream_lines = [
        "BT",
        "/F1 10 Tf",
        "50 760 Td",
        "14 TL",
    ]
    for idx, line in enumerate(visible_lines):
        escaped = _pdf_escape_text(line)
        if not escaped:
            escaped = " "
        stream_lines.append(f"({escaped}) Tj")
        if idx < len(visible_lines) - 1:
            stream_lines.append("T*")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1", errors="replace")

    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]

    out = bytearray()
    out.extend(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n".encode("ascii"))
    out.extend(f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def _mail_message_evidence_filename(match: dict[str, Any], *, provider: str) -> str:
    subject = _to_text(match.get("subject"))
    slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")
    if not slug:
        slug = f"{provider}-email-invoice"
    slug = slug[:48]
    stamp = _to_text(match.get("received_at"))
    if stamp.isdigit():
        prefix = stamp
    else:
        prefix = str(int(datetime.now(tz=UTC).timestamp()))
    return f"{prefix}_{slug}.pdf"


def _mail_message_evidence_pdf(match: dict[str, Any], *, provider: str, provider_message_id: str | None) -> bytes:
    extracted_text, _ = _extract_match_text_and_attachments(match)
    subject = _to_text(match.get("subject"))
    snippet = _to_text(match.get("snippet"))
    received_at = _parse_received_at_iso(match.get("received_at")) or _to_text(match.get("received_at"))
    sender = _to_text(
        match.get("from")
        or match.get("from_email")
        or match.get("sender")
        or match.get("sender_email")
    )

    lines: list[str] = [
        "Stimulir Email Invoice Evidence",
        "",
        f"Provider: {provider}",
        f"Message ID: {_to_text(provider_message_id)}",
        f"Subject: {subject}",
        f"From: {sender}",
        f"Received: {received_at}",
        "",
        "Snippet:",
    ]
    snippet_lines = _wrap_text_for_pdf(snippet, max_chars=96, max_lines=10) or ["(empty)"]
    lines.extend(snippet_lines)
    lines.extend(["", "Extracted Email Text:"])
    lines.extend(_wrap_text_for_pdf(extracted_text, max_chars=96, max_lines=80) or ["(empty)"])
    return _render_simple_text_pdf(lines)


async def _ensure_mail_message_document(
    db: AsyncSession,
    *,
    task: Task,
    provider: str,
    provider_message_id: str | None,
    match: dict[str, Any],
    document_kind: str = "invoice_email",
) -> str | None:
    if provider_message_id:
        existing_res = await db.execute(
            select(FinanceDocument).where(
                FinanceDocument.task_id == task.id,
                FinanceDocument.document_kind == document_kind,
                FinanceDocument.source == "mailcli_search",
                FinanceDocument.source_ref.contains(
                    {
                        "provider": provider,
                        "provider_message_id": provider_message_id,
                    }
                ),
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing:
            return str(existing.id)

    pdf_bytes = _mail_message_evidence_pdf(
        match,
        provider=provider,
        provider_message_id=provider_message_id,
    )
    filename = _mail_message_evidence_filename(match, provider=provider)

    from app.services.supabase_storage import supabase_storage_service

    public_url = await supabase_storage_service.upload_generic(
        file_name=filename,
        file_data=pdf_bytes,
        content_type="application/pdf",
        folder_prefix=f"tool-artifacts/{task.id}/{provider}",
    )
    if not public_url:
        return None
    bucket, key = _extract_bucket_key_from_storage_url(public_url)
    if not bucket or not key:
        return None

    source_ref = {
        "provider": provider,
        "provider_message_id": provider_message_id,
        "subject": _to_text(match.get("subject"))[:240],
        "snippet": _to_text(match.get("snippet"))[:600],
        "url": public_url,
    }

    doc = await create_finance_document(
        db,
        DocumentCreateInput(
            business_profile_id=task.business_profile_id,
            task_id=task.id,
            bucket=bucket,
            storage_key=key,
            document_kind=document_kind,
            content_type="application/pdf",
            size_bytes=len(pdf_bytes),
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
    base = resolve_tool_base_url(settings.DOCCLI_URL)
    if not base:
        return None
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
    owner_user_id: str | None,
    provider: str,
    query: str,
    from_ts: int | None,
    to_ts: int | None,
) -> dict[str, Any]:
    if not settings.MAILCLI_URL:
        return {"provider": provider, "status": "skipped", "matches": []}
    base = resolve_tool_base_url(settings.MAILCLI_URL)
    if not base:
        return {"provider": provider, "status": "skipped", "matches": []}
    normalized_owner_user_id = _normalize_optional_uuid(owner_user_id)
    if not normalized_owner_user_id:
        return {
            "provider": provider,
            "status": "forbidden",
            "blocked_reason": "owner_user_required",
            "error": "mail owner user id required",
            "matches": [],
        }
    body = {
        "business_profile_id": business_profile_id,
        "user_id": normalized_owner_user_id,
        "ownership_scope": "user",
        "provider": provider,
        "query": query,
        "from_ts": from_ts,
        "to_ts": to_ts,
        "max_results": 15,
    }

    def _is_transient_mail_error(exc: Exception) -> bool:
        if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError)):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = int(getattr(getattr(exc, "response", None), "status_code", 0) or 0)
            if status_code == 429 or 500 <= status_code <= 599:
                return True
        lowered = str(exc).lower()
        return any(
            token in lowered
            for token in (
                "502 bad gateway",
                "503 service unavailable",
                "504 gateway timeout",
                "timed out",
                "timeout",
                "connection refused",
                "connection reset",
                "temporarily unavailable",
            )
        )

    last_error: str | None = None
    for attempt in range(1, _MAIL_SEARCH_MAX_ATTEMPTS + 1):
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
            payload.setdefault("provider", provider)
            payload.setdefault("status", "ok")
            payload.setdefault("matches", [])
            return payload
        except Exception as exc:
            last_error = str(exc)
            logger.warning(
                "Mail ingestion search failed provider=%s attempt=%s/%s error=%s",
                provider,
                attempt,
                _MAIL_SEARCH_MAX_ATTEMPTS,
                exc,
            )
            lowered = last_error.lower()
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
                    "error": last_error[:500],
                    "matches": [],
                    "retry_attempts": attempt,
                }

            transient = _is_transient_mail_error(exc)
            if transient and attempt < _MAIL_SEARCH_MAX_ATTEMPTS:
                backoff = _MAIL_SEARCH_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
                await asyncio.sleep(backoff)
                continue

            if transient:
                return {
                    "provider": provider,
                    "status": "infra_error",
                    "blocked_reason": "mail_search_unavailable",
                    "error": (last_error or "mail_search_infra_error")[:500],
                    "matches": [],
                    "retry_attempts": attempt,
                }

            return {
                "provider": provider,
                "status": "error",
                "error": (last_error or "mail_search_error")[:500],
                "matches": [],
                "retry_attempts": attempt,
            }

    return {
        "provider": provider,
        "status": "infra_error",
        "blocked_reason": "mail_search_unavailable",
        "error": (last_error or "mail_search_retry_exhausted")[:500],
        "matches": [],
        "retry_attempts": _MAIL_SEARCH_MAX_ATTEMPTS,
    }


async def _accounting_data_get(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    path: str,
    params: dict[str, Any],
) -> Any:
    response = await client.get(
        f"{base_url}{path}",
        headers=_accounting_headers(),
        params=params,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()


async def _fetch_accounting_catalog(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    params: dict[str, Any],
    endpoint_candidates: tuple[str, ...],
    extractor_keys: tuple[str, ...],
    normalizer: Any,
) -> tuple[list[dict[str, Any]], str | None, str | None, str]:
    last_error: str | None = None
    saw_non_404 = False
    first_non_404_endpoint: str | None = None
    for endpoint in endpoint_candidates:
        try:
            response = await client.get(
                f"{base_url}{endpoint}",
                headers=_accounting_headers(),
                params=params,
            )
            if response.status_code == 404:
                continue

            saw_non_404 = True
            if not first_non_404_endpoint:
                first_non_404_endpoint = endpoint
            response.raise_for_status()
            payload = response.json()
            rows = _extract_rows_from_payload(payload, keys=extractor_keys)
            if not rows:
                continue
            normalized = normalizer(rows)
            if normalized:
                return normalized, endpoint, None, "catalog_available"
        except Exception as exc:
            last_error = str(exc)

    if saw_non_404:
        return [], first_non_404_endpoint, last_error, "catalog_empty"
    return [], None, last_error, "catalog_unavailable"


async def _resolve_active_nango_connection_id(
    db: AsyncSession,
    *,
    business_profile_id: str,
    provider: str,
    preferred_connection_uuid: UUID | None = None,
) -> str | None:
    # Security hardening: only use the task-scoped source connection.
    # Do not fall back to "latest active connection" for the whole business.
    active_status = ConnectionStatus.ACTIVE.value

    if preferred_connection_uuid is not None:
        preferred_res = await db.execute(
            select(NangoConnection).where(
                NangoConnection.id == preferred_connection_uuid,
                NangoConnection.business_profile_id == UUID(str(business_profile_id)),
                NangoConnection.provider == provider,
                NangoConnection.status == active_status,
                NangoConnection.enabled.is_(True),
            )
        )
        preferred = preferred_res.scalar_one_or_none()
        if preferred and _to_text(preferred.connection_id) and not _to_text(preferred.connection_id).startswith("tool_accounting:"):
            return _to_text(preferred.connection_id)

    return None


async def _nango_xero_rows(
    *,
    connection_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    def _nango_error_text(exc: Exception) -> str:
        if isinstance(exc, NangoError):
            parts: list[str] = []
            if _to_text(exc.message):
                parts.append(_to_text(exc.message))
            if exc.status_code:
                parts.append(f"status={exc.status_code}")
            details = exc.details if isinstance(exc.details, dict) else {}
            if details:
                endpoint = _to_text(details.get("endpoint"))
                if endpoint:
                    parts.append(f"endpoint={endpoint}")
                response_text = _to_text(details.get("response"))
                if response_text:
                    parts.append(response_text)
            return " | ".join(parts) if parts else str(exc)
        return str(exc)

    account_rows: list[dict[str, Any]] = []
    tax_rows: list[dict[str, Any]] = []
    invoice_rows: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {
        "accounts_error": None,
        "tax_error": None,
        "invoices_error": None,
        "auth_state": None,
        "configured_tenant_id": None,
        "authorized_tenants_count": None,
        "auth_probe_error": None,
    }

    try:
        accounts_payload = await nango_service.get_xero_accounts(connection_id=connection_id)
        account_rows = _extract_rows_from_payload(
            accounts_payload,
            keys=("Accounts", "accounts", "data", "rows"),
        )
    except Exception as exc:
        diagnostics["accounts_error"] = _nango_error_text(exc)

    try:
        tax_payload = await nango_service.get_xero_tax_rates(connection_id=connection_id)
        tax_rows = _extract_rows_from_payload(
            tax_payload,
            keys=("TaxRates", "taxRates", "tax_rates", "taxes", "data", "rows"),
        )
    except Exception as exc:
        diagnostics["tax_error"] = _nango_error_text(exc)

    try:
        invoices_payload = await nango_service.get_xero_invoices(connection_id=connection_id, page=1)
        invoice_rows = _extract_invoice_rows(invoices_payload)
    except Exception as exc:
        diagnostics["invoices_error"] = _nango_error_text(exc)

    auth_error_values = [
        _to_text(diagnostics.get("accounts_error")),
        _to_text(diagnostics.get("tax_error")),
        _to_text(diagnostics.get("invoices_error")),
    ]
    auth_failure_detected = any(
        "authenticationunsuccessful" in value.lower()
        for value in auth_error_values
        if value
    )

    if auth_failure_detected:
        try:
            tenant_diag = await nango_service.get_xero_authorized_tenants(connection_id=connection_id)
            configured_tenant_id = _to_text(tenant_diag.get("configured_tenant_id")) or None
            tenants_raw = tenant_diag.get("tenants")
            tenants = [row for row in tenants_raw if isinstance(row, dict)] if isinstance(tenants_raw, list) else []
            tenant_ids = {
                _to_text(row.get("tenantId") or row.get("tenant_id") or row.get("id"))
                for row in tenants
            }
            tenant_ids.discard("")

            diagnostics["configured_tenant_id"] = configured_tenant_id
            diagnostics["authorized_tenants_count"] = len(tenants)

            if not tenants:
                diagnostics["auth_state"] = "no_authorized_tenants"
            elif configured_tenant_id and configured_tenant_id not in tenant_ids:
                diagnostics["auth_state"] = "configured_tenant_not_authorized"
            else:
                diagnostics["auth_state"] = "tenant_authorized"
        except Exception as exc:
            diagnostics["auth_state"] = "auth_probe_failed"
            diagnostics["auth_probe_error"] = str(exc)

    return account_rows, tax_rows, invoice_rows, diagnostics


async def _accounting_context(
    *,
    db: AsyncSession,
    business_profile_id: str,
    provider: str,
    extracted: dict[str, Any],
    source_connection_uuid: UUID | None = None,
) -> dict[str, Any] | None:
    base = resolve_tool_base_url(settings.ACCOUNTINGCLI_URL)
    accountingcli_configured = bool(
        settings.ACCOUNTINGCLI_URL
        and settings.ACCOUNTINGCLI_INTERNAL_API_KEY
        and base
    )
    source_connection_owner_user_id: str | None = None
    if source_connection_uuid is not None:
        try:
            source_conn_res = await db.execute(
                select(NangoConnection).where(
                    NangoConnection.id == source_connection_uuid,
                    NangoConnection.business_profile_id == UUID(str(business_profile_id)),
                    NangoConnection.provider == provider,
                    NangoConnection.status == ConnectionStatus.ACTIVE.value,
                    NangoConnection.enabled.is_(True),
                )
            )
            source_conn = source_conn_res.scalar_one_or_none()
            if source_conn and source_conn.connected_by:
                source_connection_owner_user_id = str(source_conn.connected_by)
        except Exception as exc:
            logger.warning(
                "Failed resolving source connection owner for accounting context task source=%s provider=%s error=%s",
                source_connection_uuid,
                provider,
                exc,
            )

    # Security hardening: OAuth-backed accounting fetches must be user-scoped.
    # If we don't have a source connection owner, skip AccountingCLI token reads.
    accountingcli_available = bool(accountingcli_configured and source_connection_owner_user_id)
    params: dict[str, Any] = {
        "business_profile_id": business_profile_id,
        "provider": provider,
    }
    catalog_params: dict[str, Any] = {
        "business_profile_id": business_profile_id,
        "provider": provider,
    }
    if source_connection_owner_user_id:
        params["user_id"] = source_connection_owner_user_id
        catalog_params["user_id"] = source_connection_owner_user_id
    date_hint = _to_text(extracted.get("date"))
    if date_hint:
        params["since"] = date_hint[:10]

    matched_bank_row: dict[str, Any] | None = None
    invoice_match: dict[str, Any] | None = None
    invoice_candidates: list[dict[str, Any]] = []
    account_code_catalog: list[dict[str, Any]] = []
    tax_code_catalog: list[dict[str, Any]] = []
    account_code_source: str | None = None
    tax_code_source: str | None = None
    account_code_error: str | None = None
    tax_code_error: str | None = None
    account_code_catalog_status = "catalog_unavailable"
    tax_code_catalog_status = "catalog_unavailable"
    invoice_status = "invoice_unavailable"
    invoice_error: str | None = None
    invoice_count = 0

    if accountingcli_available:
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

    if accountingcli_available:
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                invoices_resp = await client.get(
                    f"{base}/internal/data/invoices",
                    headers=_accounting_headers(),
                    params=params,
                )
                account_code_catalog, account_code_source, account_code_error, account_code_catalog_status = await _fetch_accounting_catalog(
                    client=client,
                    base_url=base,
                    params=catalog_params,
                    endpoint_candidates=_ACCOUNT_CODE_ENDPOINT_CANDIDATES,
                    extractor_keys=(
                        "account_codes",
                        "accounts",
                        "account_categories",
                        "chart_of_accounts",
                        "categories",
                        "data",
                    ),
                    normalizer=_normalize_account_code_catalog,
                )
                tax_code_catalog, tax_code_source, tax_code_error, tax_code_catalog_status = await _fetch_accounting_catalog(
                    client=client,
                    base_url=base,
                    params=catalog_params,
                    endpoint_candidates=_TAX_CODE_ENDPOINT_CANDIDATES,
                    extractor_keys=("tax_codes", "tax_rates", "taxes", "rates", "data"),
                    normalizer=_normalize_tax_code_catalog,
                )

            if invoices_resp.status_code == 404:
                invoice_status = "invoice_unavailable"
            elif invoices_resp.status_code < 400:
                invoice_rows = _extract_invoice_rows(invoices_resp.json())
                invoice_count = len(invoice_rows)
                invoice_status = "invoice_available" if invoice_count > 0 else "invoice_empty"
                invoice_match_result = _match_accounting_invoice_rows(
                    rows=invoice_rows,
                    extracted=extracted,
                    provider=provider,
                    account_codes=account_code_catalog,
                    tax_codes=tax_code_catalog,
                )
                if invoice_match_result.get("matched"):
                    invoice_match = invoice_match_result.get("best_match")
                invoice_candidates = invoice_match_result.get("candidates") or []
            else:
                invoices_resp.raise_for_status()
        except Exception as exc:
            logger.warning("Accounting invoice sync failed provider=%s error=%s", provider, exc)
            invoice_error = str(exc)
            invoice_status = "invoice_unavailable"
    else:
        if accountingcli_configured and not source_connection_owner_user_id:
            scope_error = "user_scoped_connection_required"
            account_code_error = scope_error
            tax_code_error = scope_error
            invoice_error = scope_error
        account_code_catalog_status = "catalog_unavailable"
        tax_code_catalog_status = "catalog_unavailable"
        invoice_status = "invoice_unavailable"

    nango_fallback_used = False
    nango_connection_id: str | None = None
    nango_accounts_error: str | None = None
    nango_tax_error: str | None = None
    nango_invoices_error: str | None = None
    nango_auth_state: str | None = None
    nango_configured_tenant_id: str | None = None
    nango_authorized_tenants_count: int | None = None
    nango_auth_probe_error: str | None = None
    needs_nango_catalog = (
        account_code_catalog_status in {"catalog_unavailable", "catalog_empty"}
        or tax_code_catalog_status in {"catalog_unavailable", "catalog_empty"}
        or not account_code_catalog
        or not tax_code_catalog
    )
    needs_nango_invoices = (
        invoice_status in {"invoice_unavailable", "invoice_empty"}
        or (not invoice_match and not invoice_candidates)
    )
    if provider == "xero" and (needs_nango_catalog or needs_nango_invoices):
        try:
            nango_connection_id = await _resolve_active_nango_connection_id(
                db,
                business_profile_id=business_profile_id,
                provider=provider,
                preferred_connection_uuid=source_connection_uuid,
            )
        except Exception as conn_exc:
            nango_invoices_error = str(conn_exc)
            nango_connection_id = None
        if nango_connection_id:
            nango_fallback_used = True
            (
                nango_account_rows,
                nango_tax_rows,
                nango_invoice_rows,
                nango_diag,
            ) = await _nango_xero_rows(connection_id=nango_connection_id)

            nango_accounts_error = _to_text(nango_diag.get("accounts_error")) or None
            nango_tax_error = _to_text(nango_diag.get("tax_error")) or None
            nango_invoices_error = _to_text(nango_diag.get("invoices_error")) or None
            nango_auth_state = _to_text(nango_diag.get("auth_state")) or None
            nango_configured_tenant_id = _to_text(nango_diag.get("configured_tenant_id")) or None
            auth_count = nango_diag.get("authorized_tenants_count")
            if isinstance(auth_count, int):
                nango_authorized_tenants_count = auth_count
            elif isinstance(auth_count, str) and auth_count.strip().isdigit():
                nango_authorized_tenants_count = int(auth_count.strip())
            nango_auth_probe_error = _to_text(nango_diag.get("auth_probe_error")) or None

            nango_account_catalog = _normalize_account_code_catalog(nango_account_rows)
            nango_tax_catalog = _normalize_tax_code_catalog(nango_tax_rows)

            if nango_account_catalog:
                if not account_code_catalog:
                    account_code_catalog = nango_account_catalog
                if account_code_catalog_status != "catalog_available":
                    account_code_catalog_status = "catalog_available"
                if not account_code_source:
                    account_code_source = "nango_xero_accounts"
            elif account_code_catalog_status != "catalog_available":
                account_code_catalog_status = (
                    "catalog_unavailable" if nango_accounts_error else "catalog_empty"
                )

            if nango_tax_catalog:
                if not tax_code_catalog:
                    tax_code_catalog = nango_tax_catalog
                if tax_code_catalog_status != "catalog_available":
                    tax_code_catalog_status = "catalog_available"
                if not tax_code_source:
                    tax_code_source = "nango_xero_tax_rates"
            elif tax_code_catalog_status != "catalog_available":
                tax_code_catalog_status = (
                    "catalog_unavailable" if nango_tax_error else "catalog_empty"
                )

            if nango_account_rows and not account_code_error:
                account_code_error = None
            elif nango_accounts_error and not account_code_error:
                account_code_error = nango_accounts_error

            if nango_tax_rows and not tax_code_error:
                tax_code_error = None
            elif nango_tax_error and not tax_code_error:
                tax_code_error = nango_tax_error

            if nango_invoice_rows and (invoice_status != "invoice_available" or not invoice_match):
                invoice_count = len(nango_invoice_rows)
                invoice_status = "invoice_available"
                invoice_match_result = _match_accounting_invoice_rows(
                    rows=nango_invoice_rows,
                    extracted=extracted,
                    provider=provider,
                    account_codes=account_code_catalog,
                    tax_codes=tax_code_catalog,
                )
                if invoice_match_result.get("matched"):
                    invoice_match = invoice_match_result.get("best_match")
                invoice_candidates = invoice_match_result.get("candidates") or []
            elif invoice_status != "invoice_available":
                if nango_invoices_error:
                    invoice_status = "invoice_unavailable"
                    if not invoice_error:
                        invoice_error = nango_invoices_error
                else:
                    invoice_status = "invoice_empty"

    return {
        "provider": provider,
        "matched": bool(matched_bank_row),
        "match": matched_bank_row,
        "invoice_matched": bool(invoice_match),
        "invoice_match": invoice_match,
        "invoice_candidates": invoice_candidates,
        "account_code_catalog": account_code_catalog[:200],
        "tax_code_catalog": tax_code_catalog[:200],
        "account_code_catalog_count": len(account_code_catalog),
        "tax_code_catalog_count": len(tax_code_catalog),
        "account_code_catalog_source": account_code_source,
        "tax_code_catalog_source": tax_code_source,
        "account_code_catalog_error": account_code_error,
        "tax_code_catalog_error": tax_code_error,
        "trace": {
            "account_code_catalog": account_code_catalog_status,
            "tax_code_catalog": tax_code_catalog_status,
            "invoice": invoice_status,
            "invoice_count": invoice_count,
            "invoice_error": invoice_error,
            "fallback_used": nango_fallback_used,
            "fallback_source": "nango_xero" if nango_fallback_used else None,
            "fallback_connection_id": nango_connection_id,
            "fallback_accounts_error": nango_accounts_error,
            "fallback_tax_error": nango_tax_error,
            "fallback_invoices_error": nango_invoices_error,
            "fallback_auth_state": nango_auth_state,
            "fallback_configured_tenant_id": nango_configured_tenant_id,
            "fallback_authorized_tenants_count": nango_authorized_tenants_count,
            "fallback_auth_probe_error": nango_auth_probe_error,
            "source_connection_user_id": source_connection_owner_user_id,
        },
    }


def _apply_accounting_context(
    *,
    extracted: dict[str, Any],
    result_meta: dict[str, Any],
    ctx: dict[str, Any],
    evidence_doc_ids: list[str],
) -> None:
    extracted["accounting_context"] = ctx

    accounting_meta = result_meta.get("accounting")
    if not isinstance(accounting_meta, dict):
        accounting_meta = {}
        result_meta["accounting"] = accounting_meta

    accounting_meta["matched"] = bool(ctx.get("matched"))
    accounting_meta["invoice_matched"] = bool(ctx.get("invoice_matched"))
    accounting_meta["account_code_catalog_count"] = int(ctx.get("account_code_catalog_count") or 0)
    accounting_meta["tax_code_catalog_count"] = int(ctx.get("tax_code_catalog_count") or 0)
    if _to_text(ctx.get("account_code_catalog_source")):
        accounting_meta["account_code_catalog_source"] = _to_text(ctx.get("account_code_catalog_source"))
    if _to_text(ctx.get("tax_code_catalog_source")):
        accounting_meta["tax_code_catalog_source"] = _to_text(ctx.get("tax_code_catalog_source"))
    if _to_text(ctx.get("account_code_catalog_error")):
        accounting_meta["account_code_catalog_error"] = _to_text(ctx.get("account_code_catalog_error"))
    if _to_text(ctx.get("tax_code_catalog_error")):
        accounting_meta["tax_code_catalog_error"] = _to_text(ctx.get("tax_code_catalog_error"))
    trace = ctx.get("trace")
    if isinstance(trace, dict):
        accounting_meta["trace"] = trace
        account_trace = _to_text(trace.get("account_code_catalog"))
        tax_trace = _to_text(trace.get("tax_code_catalog"))
        invoice_trace = _to_text(trace.get("invoice"))
        if account_trace:
            accounting_meta["account_code_catalog_status"] = account_trace
        if tax_trace:
            accounting_meta["tax_code_catalog_status"] = tax_trace
        if invoice_trace:
            accounting_meta["invoice_status"] = invoice_trace

    invoice_match = ctx.get("invoice_match") if isinstance(ctx.get("invoice_match"), dict) else None
    if invoice_match:
        extracted["accounting_invoice_context"] = invoice_match
        source_meta = {
            "source": "accounting_sync",
            "evidence_doc_ids": evidence_doc_ids[:5],
        }

        existing_invoice = extracted.get("matched_invoice")
        merged_invoice = dict(existing_invoice) if isinstance(existing_invoice, dict) else {}
        for key, value in invoice_match.items():
            if value in (None, "", []):
                continue
            if key not in merged_invoice or _to_text(merged_invoice.get(key)) == "":
                merged_invoice[key] = value
        merged_invoice.update(source_meta)
        extracted["matched_invoice"] = merged_invoice

        existing_details = extracted.get("invoice_details")
        merged_details = dict(existing_details) if isinstance(existing_details, dict) else {}
        for key, value in invoice_match.items():
            if value in (None, "", []):
                continue
            if key not in merged_details or _to_text(merged_details.get(key)) == "":
                merged_details[key] = value
        merged_details.update(source_meta)
        extracted["invoice_details"] = merged_details

    invoice_candidates = ctx.get("invoice_candidates")
    if isinstance(invoice_candidates, list) and invoice_candidates:
        accounting_meta["invoice_candidates"] = invoice_candidates


async def run_ingestion_for_task(
    db: AsyncSession,
    *,
    task_id: str,
    business_profile_id: str,
    allow_no_match_cache_reuse: bool = True,
    min_no_match_attempts_before_cache_reuse: int | None = None,
) -> dict[str, Any]:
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
        reuse_cached = _should_reuse_cached_ingestion_run(run.status, decision)
        if run.status == "no_match":
            if not allow_no_match_cache_reuse:
                reuse_cached = False
            elif min_no_match_attempts_before_cache_reuse is not None:
                try:
                    min_attempts = max(1, int(min_no_match_attempts_before_cache_reuse))
                except (TypeError, ValueError):
                    min_attempts = 1
                if int(run.attempt or 0) < min_attempts:
                    reuse_cached = False
        if reuse_cached:
            return {
                "status": run.status,
                "ingestion_run_id": str(run.id),
                "ingestion_attempt": int(run.attempt or 0),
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
                db=db,
                business_profile_id=business_profile_id,
                provider=provider,
                extracted=extracted,
                source_connection_uuid=task.source_connection_id,
            )
            if ctx:
                _apply_accounting_context(
                    extracted=extracted,
                    result_meta=result_meta,
                    ctx=ctx,
                    evidence_doc_ids=evidence_doc_ids,
                )

        from_ts = _normalize_ts(extracted.get("date"))
        to_ts = _normalize_ts(extracted.get("date"), end_of_day=True)
        result_meta["mail"]["from_ts"] = from_ts
        result_meta["mail"]["to_ts"] = to_ts
        planner_feedback: list[dict[str, Any]] = []
        planner_queries: list[dict[str, str | None]] = []
        planner_meta: dict[str, Any] = {}
        planner_error: dict[str, Any] | None = None
        seen_planned_queries: set[str] = set()
        mail_owner_user_id = _resolve_mail_owner_user_id(extracted=extracted)
        if not mail_owner_user_id and task.source_connection_id:
            try:
                source_conn_res = await db.execute(
                    select(NangoConnection).where(
                        NangoConnection.id == task.source_connection_id,
                        NangoConnection.business_profile_id == UUID(str(business_profile_id)),
                        NangoConnection.status == ConnectionStatus.ACTIVE.value,
                        NangoConnection.enabled.is_(True),
                    )
                )
                source_conn = source_conn_res.scalar_one_or_none()
                if source_conn and source_conn.connected_by:
                    mail_owner_user_id = str(source_conn.connected_by)
                    extracted["mail_owner_user_id"] = mail_owner_user_id
                    extracted.setdefault("source_connection_user_id", mail_owner_user_id)
                    extracted.setdefault("source_connection_owner_user_id", mail_owner_user_id)
            except Exception as exc:
                logger.warning(
                    "Failed resolving mail owner from source connection task=%s source_connection_id=%s error=%s",
                    task.id,
                    task.source_connection_id,
                    exc,
                )
        result_meta["mail"]["owner_user_id"] = mail_owner_user_id
        if not mail_owner_user_id:
            result_meta["mail"]["auth_scope_status"] = "owner_user_unresolved"
        provider_state: dict[str, dict[str, Any]] = {
            provider_name: {
                "merged_matches": [],
                "seen_match_keys": set(),
                "query_attempts": [],
                "status": "idle",
            }
            for provider_name in ("gmail", "outlook")
        }
        best_mail_invoice_candidate: dict[str, Any] | None = None
        best_mail_invoice_score = -1
        non_relevant_attachments: list[dict[str, Any]] = []
        non_relevant_messages: list[dict[str, Any]] = []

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
            saw_prior_infra = False
            for provider_slot in provider_state.values():
                query_attempts = provider_slot.get("query_attempts")
                if not isinstance(query_attempts, list):
                    continue
                for attempt in query_attempts:
                    if not isinstance(attempt, dict):
                        continue
                    attempt_status = _to_text(attempt.get("status")).lower()
                    attempt_error = _to_text(attempt.get("error")).lower()
                    if attempt_status in {"infra_error", "transient_error"} or any(
                        token in attempt_error
                        for token in (
                            "502 bad gateway",
                            "503 service unavailable",
                            "504 gateway timeout",
                            "connection refused",
                            "timed out",
                            "timeout",
                        )
                    ):
                        saw_prior_infra = True
                        break
                if saw_prior_infra:
                    break
            force_replay_first_query = bool(
                saw_prior_infra
                and planner_queries
                and round_idx == (_MAX_PLANNER_RETRY_ROUNDS - 1)
            )
            if force_replay_first_query:
                seed_query = planner_queries[0]
                next_step = {
                    "query": _to_text(seed_query.get("query")),
                    "reason": "infra_replay_first_query",
                    "date_from": _to_text(seed_query.get("date_from")) or None,
                    "date_to": _to_text(seed_query.get("date_to")) or None,
                }
            for raw_step in candidate_steps:
                if next_step:
                    break
                if not isinstance(raw_step, dict):
                    continue
                planned_query = _to_text(raw_step.get("query"))
                if not planned_query:
                    continue
                if _should_skip_planner_query(planned_query):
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
            round_relevant_new_matches = 0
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
                        owner_user_id=mail_owner_user_id,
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
                new_relevant_matches = 0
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
                    try:
                        relevance = _mail_match_relevance(
                            extracted=extracted,
                            provider=provider_name,
                            match=match,
                        )
                        if bool(relevance.get("relevant")):
                            new_relevant_matches += 1
                    except Exception:
                        # Relevance checks should not fail ingestion rounds.
                        pass

                round_matches += len(step_matches)
                round_new_matches += new_matches
                round_relevant_new_matches += new_relevant_matches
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
                        "relevant_new_matches": new_relevant_matches,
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
                    "relevant_new_matches": round_relevant_new_matches,
                }
            )
            # Continue query planning until a new *relevant* email candidate is found.
            # Raw inbox hits alone are noisy and can terminate search too early.
            if round_relevant_new_matches > 0:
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
            "attempts": planner_feedback,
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
                    non_relevant_messages.append(
                        {
                            "provider": provider_name,
                            "provider_message_id": provider_message_id,
                            "match": match,
                            "invoice_like": bool(match_assessment.get("invoice_like")),
                            "vendor_match": bool(match_assessment.get("vendor_match")),
                            "has_pdf_attachment": bool(match_assessment.get("has_pdf_attachment")),
                            "has_any_attachment": bool(match_assessment.get("has_any_attachment")),
                        }
                    )
                    for att in attachments:
                        if not isinstance(att, dict):
                            continue
                        non_relevant_attachments.append(
                            {
                                "provider": provider_name,
                                "provider_message_id": provider_message_id,
                                "attachment": att,
                                "invoice_like": bool(match_assessment.get("invoice_like")),
                                "vendor_match": bool(match_assessment.get("vendor_match")),
                                "has_pdf_attachment": bool(match_assessment.get("has_pdf_attachment")),
                            }
                        )
                    continue

                candidate_details = _build_mail_invoice_details_candidate(
                    extracted=extracted,
                    match=match,
                    relevance=match_assessment,
                )
                candidate_score = _mail_invoice_candidate_score(match_assessment, candidate_details)
                if candidate_score > best_mail_invoice_score:
                    best_mail_invoice_score = candidate_score
                    best_mail_invoice_candidate = candidate_details

                if not attachments:
                    email_doc_id = await _ensure_mail_message_document(
                        db,
                        task=task,
                        provider=provider_name,
                        provider_message_id=provider_message_id,
                        match=match,
                    )
                    if email_doc_id:
                        evidence_doc_ids.append(str(email_doc_id))
                        doc_evidence_attachments += 1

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

        if best_mail_invoice_candidate:
            merged_invoice_details = _merge_invoice_details_with_mail_candidate(
                extracted.get("invoice_details")
                if isinstance(extracted.get("invoice_details"), dict)
                else None,
                best_mail_invoice_candidate,
            )
            if merged_invoice_details:
                extracted["invoice_details"] = merged_invoice_details
            else:
                extracted.pop("invoice_details", None)

            # Re-run accounting invoice matching with enriched invoice details
            # (invoice number/vendor discovered from mail) so tax/account mapping
            # can use authoritative accounting catalogs when available.
            if provider and not bool(result_meta.get("accounting", {}).get("invoice_matched")):
                _apply_invoice_fields_to_extracted_data(extracted, extracted.get("invoice_details"))
                refreshed_ctx = await _accounting_context(
                    db=db,
                    business_profile_id=business_profile_id,
                    provider=provider,
                    extracted=extracted,
                    source_connection_uuid=task.source_connection_id,
                )
                if refreshed_ctx:
                    _apply_accounting_context(
                        extracted=extracted,
                        result_meta=result_meta,
                        ctx=refreshed_ctx,
                        evidence_doc_ids=evidence_doc_ids,
                    )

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

        if decision.get("invoice_found"):
            for candidate in non_relevant_attachments:
                attachment = candidate.get("attachment")
                if not isinstance(attachment, dict):
                    continue
                try:
                    await _delete_task_scoped_attachment_if_unrelated(task_id=task.id, attachment=attachment)
                except Exception as cleanup_exc:
                    logger.debug(
                        "Ignored attachment cleanup error task_id=%s provider=%s error=%s",
                        task.id,
                        _to_text(candidate.get("provider")),
                        cleanup_exc,
                    )
        else:
            # Preserve a small amount of candidate email evidence for manual review
            # when ingestion has no invoice match.
            def _fallback_attachment_priority(item: dict[str, Any]) -> int:
                score = 0
                if bool(item.get("invoice_like")):
                    score += 3
                if bool(item.get("vendor_match")):
                    score += 2
                if bool(item.get("has_pdf_attachment")):
                    score += 2
                return score

            selected_fallback = sorted(
                non_relevant_attachments,
                key=_fallback_attachment_priority,
                reverse=True,
            )[:2]
            fallback_doc_ids: list[str] = []
            for candidate in selected_fallback:
                attachment = candidate.get("attachment")
                if not isinstance(attachment, dict):
                    continue
                doc_id = _to_text(attachment.get("document_id"))
                if not doc_id:
                    doc_id = await _ensure_mail_attachment_document(
                        db,
                        task=task,
                        provider=_to_text(candidate.get("provider")) or "mail",
                        provider_message_id=_to_text(candidate.get("provider_message_id")) or None,
                        attachment=attachment,
                        document_kind="mail_evidence_attachment",
                    )
                    if doc_id:
                        attachment["document_id"] = doc_id
                if doc_id:
                    fallback_doc_ids.append(str(doc_id))

            if fallback_doc_ids:
                evidence_doc_ids.extend(fallback_doc_ids)
                result_meta["mail"]["fallback_evidence_doc_ids"] = fallback_doc_ids
                result_meta["mail"]["fallback_evidence_count"] = len(fallback_doc_ids)

            # For email-invoice cases with no useful attachment, preserve rendered
            # email message evidence so manual review always has source context.
            def _fallback_message_priority(item: dict[str, Any]) -> int:
                score = 0
                if bool(item.get("invoice_like")):
                    score += 3
                if bool(item.get("vendor_match")):
                    score += 2
                if not bool(item.get("has_any_attachment")):
                    score += 2
                if bool(item.get("has_pdf_attachment")):
                    score += 1
                return score

            selected_messages = sorted(
                non_relevant_messages,
                key=_fallback_message_priority,
                reverse=True,
            )[:2]
            fallback_message_doc_ids: list[str] = []
            seen_message_keys: set[str] = set()
            for candidate in selected_messages:
                match = candidate.get("match")
                if not isinstance(match, dict):
                    continue
                provider_name = _to_text(candidate.get("provider")) or "mail"
                provider_message_id = _to_text(candidate.get("provider_message_id")) or None
                dedupe_key = f"{provider_name}:{provider_message_id or _to_text(match.get('subject'))}"
                if dedupe_key in seen_message_keys:
                    continue
                seen_message_keys.add(dedupe_key)
                doc_id = await _ensure_mail_message_document(
                    db,
                    task=task,
                    provider=provider_name,
                    provider_message_id=provider_message_id,
                    match=match,
                    document_kind="mail_evidence_email",
                )
                if doc_id:
                    fallback_message_doc_ids.append(str(doc_id))

            if fallback_message_doc_ids:
                evidence_doc_ids.extend(fallback_message_doc_ids)
                result_meta["mail"]["fallback_email_evidence_doc_ids"] = fallback_message_doc_ids
                result_meta["mail"]["fallback_email_evidence_count"] = len(fallback_message_doc_ids)

        deduped_ids = []
        seen = set()
        for item in evidence_doc_ids:
            if item and item not in seen:
                deduped_ids.append(item)
                seen.add(item)
        evidence_doc_ids = deduped_ids
        aggregated = decision.get("aggregated_result")
        projection_candidates: list[dict[str, Any]] = []
        for candidate in (
            extracted.get("accounting_invoice_context"),
            aggregated.get("invoice_details") if isinstance(aggregated, dict) else None,
            extracted.get("matched_invoice"),
            extracted.get("invoice_details"),
        ):
            if isinstance(candidate, dict) and candidate:
                projection_candidates.append(candidate)

        seen_candidates: set[int] = set()
        for candidate in projection_candidates:
            candidate_id = id(candidate)
            if candidate_id in seen_candidates:
                continue
            seen_candidates.add(candidate_id)
            _apply_invoice_fields_to_extracted_data(extracted, candidate)

        if not projection_candidates:
            fallback_projection = _extract_invoice_details(extracted)
            if isinstance(fallback_projection, dict):
                _apply_invoice_fields_to_extracted_data(extracted, fallback_projection)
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
            "mail_infra_error": bool(decision.get("mail_infra_error")),
            "mail_infra_hard_error": bool(decision.get("mail_infra_hard_error")),
            "mail_success_attempts": int(decision.get("mail_success_attempts") or 0),
            "aggregated_result": decision["aggregated_result"],
        }

        status = "completed" if (decision["invoice_found"] or result_meta["accounting"]["matched"]) else "no_match"
        if (
            status == "no_match"
            and bool(decision.get("mail_infra_hard_error"))
        ):
            status = "infra_error"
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
        extracted["ingestion_mail_infra_error"] = bool(decision.get("mail_infra_error"))
        extracted["ingestion_mail_infra_hard_error"] = bool(decision.get("mail_infra_hard_error"))
        extracted["ingestion_mail_success_attempts"] = int(decision.get("mail_success_attempts") or 0)
        extracted["ingestion_aggregated_result"] = decision["aggregated_result"]

        task.extracted_data = extracted
        existing_confidence_percent = normalize_confidence_to_percent(task.confidence_score)
        decision_confidence_percent = normalize_confidence_to_percent(decision["confidence_score"])
        task.confidence_score = max(existing_confidence_percent, decision_confidence_percent)
        run.status = status
        run.completed_at = datetime.utcnow()
        run.result_meta = result_meta
        run.last_error = None
        await db.commit()

        return {
            "status": status,
            "ingestion_run_id": str(run.id),
            "ingestion_attempt": int(run.attempt or 0),
            "task_extracted_data": extracted,
            "result_meta": result_meta,
            "confidence_score": decision["confidence_score"],
            "skip_research": decision["skip_research"],
            "invoice_found": decision["invoice_found"],
            "invoice_extracted": decision["invoice_extracted"],
            "mail_infra_error": bool(decision.get("mail_infra_error")),
            "mail_infra_hard_error": bool(decision.get("mail_infra_hard_error")),
            "mail_success_attempts": int(decision.get("mail_success_attempts") or 0),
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
            "ingestion_attempt": int(run.attempt or 0),
            "error": str(exc),
            "task_extracted_data": extracted,
            "result_meta": result_meta,
        }
