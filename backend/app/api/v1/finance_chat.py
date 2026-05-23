"""Finance/Accounting chat endpoints isolated from growth engine routes."""

from __future__ import annotations

import inspect
import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.config import settings
from app.core.database import get_db
from app.models.agent_actions import AgentAction, ActionStatus
from app.models.capability_invocation import CapabilityInvocation
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.integration import ConnectionStatus
from app.models.task import Task
from app.services.growth_llm import get_growth_llm
from app.services.agent_collaboration import execute_action
from app.services.finance_integrations.attio_client import AttioClientError, get_business_attio_client
from app.services.finance_integrations.stripe_client import (
    StripeBalanceSnapshot,
    StripeChargeSummary,
    StripeDataClientError,
    StripeInvoiceSummary,
    get_business_stripe_client,
)
from app.services.persona_router import PersonaSelection, select_persona
from app.services.tool_connection_state import (
    load_accounting_tool_connection_status,
    load_mail_tool_connection_status,
)
from app.services.google_workspace import (
    get_google_workspace_config,
    google_workspace_status_payload,
)
from app.services.trace_logger import ChatTraceLogger
from app.services.prompt_assembly import assemble_prompt, render_xml_evidence_sections
from app.services.prompt_evidence import append_evidence_to_prompt, build_provider_evidence_bundle
from app.services.prompt_calibration import (
    build_behavioral_prompt_variables,
    build_prompt_calibration_variables,
)
from app.services.chat_capability_manifest import build_capability_scope
from app.services.direct_calendar_invites import (
    build_direct_capability_stream,
)
from app.services.response_quality_gate import (
    QualityFailureCode,
    QualityGateError,
    enforce_quality,
)
from app.services.context_studio_artifacts import (
    GRID_ARTIFACT_TYPE,
    WORKBOOK_ARTIFACT_TYPE,
    artifact_is_valid,
    build_grid_artifact_authoring_contract,
    build_workbook_artifact_authoring_contract,
    extract_artifacts_from_text as shared_extract_artifacts_from_text,
    extract_pinned_tasks_from_messages,
    hydrate_pinned_tasks_from_db,
    looks_like_html_style_fragment,
    normalize_markdown_artifact_content,
    serialize_artifact_block as shared_serialize_artifact_block,
    strip_artifact_markup_for_stream as shared_strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
)
from app.services.financial_model_workbook import has_material_financial_model_assumptions
from app.services.workspace_runtime_identity import build_workspace_runtime_identity_block
from app.services.workspace_runtime_skill_override import build_workspace_runtime_skill_override
from app.services.llm_runtime import (
    CanonicalEventType,
    CanonicalStreamEvent,
    VercelBridgeAdapter,
    from_legacy_inference_chunk,
    redact_reasoning_text,
)
from app.services.adaptive_execution_runtime import (
    AdaptiveExecutionSelectionError,
    adaptive_inference_overrides,
    maybe_select_adaptive_execution,
    merge_adaptive_execution_context,
    PLATFORM_MODEL_MODE_D2L_CHAIN,
    record_adaptive_execution_executed,
    record_adaptive_execution_failed,
    record_adaptive_execution_loaded,
    resolve_platform_model_mode,
)
from app.services.adaptive_execution_chain import (
    AdaptiveContextGenerationError,
    generate_adaptive_context_block,
)
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator
from app.services.context_studio_run_store import persist_context_studio_stream
from app.services.credit_meter import (
    guard_cloud_query_credits,
    prepare_cloud_query_charge,
    track_cloud_query_credits,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _is_llm_ready() -> bool:
    # Keep this env check dynamic so tests/runtime can toggle availability
    # without reloading settings.
    if not (os.getenv("HYBRIE_API_KEY") or "").strip():
        return False
    checker = getattr(get_growth_llm(), "is_configured", None)
    if checker is None:
        return False
    if inspect.iscoroutinefunction(checker):
        return True
    configured = checker()
    if inspect.isawaitable(configured):
        close = getattr(configured, "close", None)
        if callable(close):
            close()
        return True
    return bool(configured)


def _build_session_summary_fallback(user_content: str, assistant_content: str) -> Dict[str, str]:
    title = "Finance Session Review"
    seed = (user_content or "").strip() or (assistant_content or "").strip()
    if not seed:
        seed = "Reviewed the latest finance exchange and captured key follow-up context."
    compact = " ".join(seed.split())
    summary = compact[:180]
    if not summary:
        summary = "Reviewed the latest finance exchange and captured key follow-up context."
    return {"title": title, "summary": summary[:180]}


def _context_with_task_ids_from_pins(
    context: Optional[Dict[str, Any]], pinned_tasks: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Augment context with task_ids when tasks are only present via pinned attachments."""
    ctx: Dict[str, Any] = dict(context or {})
    if not pinned_tasks:
        return ctx

    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    if task_ids:
        return ctx

    pinned_ids = [str(t.get("id") or "").strip() for t in pinned_tasks if str(t.get("id") or "").strip()]
    if pinned_ids:
        ctx["task_ids"] = pinned_ids
    return ctx


ATTIO_TASK_INTENT_PATTERNS = [
    re.compile(r"\battio\b.*\b(task|follow[- ]?up|todo|action item)\b", re.IGNORECASE),
    re.compile(r"\b(create|add|log|open|make|set up|setup)\b.*\b(attio)\b", re.IGNORECASE),
    re.compile(r"\b(create|add|log|open|make|set up|setup)\b.*\b(task|follow[- ]?up|todo|action item)\b", re.IGNORECASE),
]

GENERIC_COMPANY_REFERENCES = {
    "this customer",
    "this client",
    "this company",
    "this business",
    "this vendor",
    "this supplier",
    "the company",
    "the client",
    "the vendor",
    "the supplier",
}

def _looks_like_attio_followup_request(message: str) -> bool:
    text = str(message or "").strip()
    if not text:
        return False
    return any(pattern.search(text) for pattern in ATTIO_TASK_INTENT_PATTERNS)


def _parse_action_attachment_content(attachment: ActionChatAttachment) -> Dict[str, Any]:
    if not attachment.content:
        return {}
    try:
        parsed = json.loads(attachment.content)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_due_in_days(message: str) -> int:
    lower = str(message or "").lower()
    explicit = re.search(r"\bin\s+(\d{1,2})\s+days?\b", lower)
    if explicit:
        return max(1, min(30, int(explicit.group(1))))
    if "tomorrow" in lower or "today" in lower:
        return 1
    if "next week" in lower:
        return 7
    if "this week" in lower:
        return 3
    return 3


def _extract_target_candidate(
    message: str,
    attachments: Optional[List[ActionChatAttachment]],
) -> tuple[Optional[str], Optional[Dict[str, Any]], Optional[str]]:
    text = str(message or "").strip()
    explicit_patterns = [
        r"\bfor\s+([A-Za-z0-9][A-Za-z0-9&.,'’\- ]{1,80})",
        r"\bwith\s+([A-Za-z0-9][A-Za-z0-9&.,'’\- ]{1,80})",
        r"\bto\s+([A-Za-z0-9][A-Za-z0-9&.,'’\- ]{1,80})",
    ]

    for pattern in explicit_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        candidate = re.split(r"\b(?:about|regarding|by|next week|tomorrow|today|please)\b", match.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
        normalized = " ".join(candidate.split()).strip(" .,")
        if normalized and normalized.lower() not in GENERIC_COMPANY_REFERENCES:
            return normalized, None, None

    for attachment in attachments or []:
        if attachment.type != "task":
            continue
        payload = _parse_action_attachment_content(attachment)
        for key in ("company_domain", "companyDomain", "domain", "vendor_domain"):
            value = str(payload.get(key) or "").strip()
            if value:
                return value, payload, attachment.id
        for key in ("company_name", "companyName", "vendor", "vendor_name", "contact_name", "payee"):
            value = str(payload.get(key) or "").strip()
            if value:
                return value, payload, attachment.id

    return None, None, None


def _derive_followup_title(message: str, company_name: str, source_task: Optional[Dict[str, Any]]) -> str:
    quoted = re.search(r'"([^"]{4,140})"', message)
    if quoted:
        return " ".join(quoted.group(1).split()).strip()

    about_match = re.search(r"\babout\s+(.+)$", message, re.IGNORECASE)
    if about_match:
        topic = re.split(r"\b(?:by|next week|tomorrow|today|please)\b", about_match.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
        cleaned_topic = " ".join(topic.split()).strip(" .")
        if cleaned_topic:
            return f"Follow up with {company_name} about {cleaned_topic[:96]}"

    if source_task:
        summary = str(source_task.get("summary") or "").strip()
        if summary:
            return f"Follow up with {company_name} on {summary[:96]}"
        description = str(source_task.get("description") or "").strip()
        if description:
            return f"Follow up with {company_name} on {description[:96]}"

    return f"Follow up with {company_name}"


async def _build_attio_followup_proposal(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    message: str,
    attachments: Optional[List[ActionChatAttachment]],
    context: Optional[Dict[str, Any]],
) -> tuple[Optional[ActionProposal], str]:
    if not _looks_like_attio_followup_request(message):
        return None, "Ask me to create an Attio follow-up task and I will prepare it for approval."

    target_candidate, source_task, source_task_id = _extract_target_candidate(message, attachments)
    if not target_candidate:
        return None, "I need a company name/domain or a pinned finance task with vendor context before I can stage an Attio follow-up task."

    client = await get_business_attio_client(db, business_profile_id=business_profile_id)
    company = await client.lookup_company(target_candidate)
    due_in_days = _extract_due_in_days(message)
    title = _derive_followup_title(message, company.name, source_task)
    source_summary = str((source_task or {}).get("summary") or "").strip()
    description = f"Create an Attio follow-up task for {company.name}"
    if source_summary:
        description = f"{description} based on the pinned finance task: {source_summary[:120]}"

    payload: Dict[str, Any] = {
        "provider": "attio",
        "business_profile_id": str(business_profile_id),
        "record_id": company.record_id,
        "company_name": company.name,
        "company_domain": company.domain,
        "title": title,
        "due_in_days": due_in_days,
    }
    if source_task_id:
        payload["source_task_id"] = source_task_id
    if source_summary:
        payload["source_task_summary"] = source_summary
    if context and context.get("chat_session_id"):
        payload["chat_session_id"] = context["chat_session_id"]

    proposal = ActionProposal(
        action_type="attio_create_task",
        title=f"Create Attio follow-up task for {company.name}",
        description=description,
        target_type="crm_company",
        target_id=company.record_id,
        payload=payload,
        confidence=0.91,
        reasoning=f"Attio company match resolved to {company.name}. The finance context indicates a follow-up should be logged and routed through approval before writing to CRM.",
    )
    response_text = f"I found {company.name} in Attio and prepared a follow-up task for approval. Confirm to create it in the connected CRM workspace."
    return proposal, response_text


def _serialize_finance_ui_artifact(identifier: str, title: str, payload: Dict[str, Any]) -> str:
    return _serialize_artifact_block(
        {
            "identifier": identifier,
            "title": title,
            "type": FINANCE_TYPED_ARTIFACT_TYPE,
            "content": json.dumps(payload, indent=2),
        }
    )


def _detect_finance_fixture_intent(prompt: str) -> Optional[str]:
    text = str(prompt or "").strip()
    if not text:
        return None

    for intent, patterns in FINANCE_FIXTURE_INTENT_PATTERNS:
        if any(pattern.search(text) for pattern in patterns):
            return intent
    return None


def _shift_year_month(year: int, month: int, offset: int) -> tuple[int, int]:
    raw = (year * 12) + (month - 1) + offset
    return raw // 12, (raw % 12) + 1


def _month_window(month_key: Optional[str]) -> tuple[datetime, datetime]:
    text = str(month_key or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", text):
        year = int(text[:4])
        month = int(text[5:7])
    else:
        now = datetime.utcnow()
        year = now.year
        month = now.month

    start = datetime(year, month, 1)
    end_year, end_month = _shift_year_month(year, month, 1)
    end = datetime(end_year, end_month, 1)
    return start, end


def _trend_months(month_key: Optional[str], periods: int = 3) -> List[Dict[str, Any]]:
    anchor_start, _ = _month_window(month_key)
    months: List[Dict[str, Any]] = []
    for offset in range(periods - 1, -1, -1):
        year, month = _shift_year_month(anchor_start.year, anchor_start.month, -offset)
        start = datetime(year, month, 1)
        end_year, end_month = _shift_year_month(year, month, 1)
        months.append(
            {
                "key": f"{year:04d}-{month:02d}",
                "label": start.strftime("%b"),
                "start": start,
                "end": datetime(end_year, end_month, 1),
            }
        )
    return months


def _minor_to_major(amount_minor: int | float) -> float:
    return round(float(amount_minor or 0) / 100.0, 2)


def _format_minor_currency(amount_minor: int | float, currency: str) -> str:
    symbol = _currency_symbol(currency)
    major = _minor_to_major(amount_minor)
    return f"{symbol}{major:,.2f}" if symbol in {"£", "$", "€"} else f"{symbol}{major:,.2f}".strip()


def _format_timestamp_label(value: datetime | None) -> str:
    if value is None:
        return "Recent"
    return value.strftime("%d %b")


def _pick_primary_currency(
    *,
    charges: List[StripeChargeSummary],
    invoices: List[StripeInvoiceSummary],
    balance: StripeBalanceSnapshot,
) -> str:
    counts: Dict[str, int] = {}
    for item in charges:
        counts[item.currency] = counts.get(item.currency, 0) + 1
    for item in invoices:
        counts[item.currency] = counts.get(item.currency, 0) + 1
    for currency, amount in balance.available.items():
        counts[currency] = counts.get(currency, 0) + (2 if amount else 1)
    for currency, amount in balance.pending.items():
        counts[currency] = counts.get(currency, 0) + (1 if amount else 0)
    if not counts:
        return "GBP"
    return max(counts.items(), key=lambda item: (item[1], item[0] == "GBP"))[0]


def _invoice_source_label(reason: Optional[str]) -> str:
    value = str(reason or "").strip().lower()
    if value in {"subscription_cycle", "subscription_create", "subscription_threshold"}:
        return "Subscriptions"
    if value in {"manual", "quote_accept"}:
        return "Manual invoices"
    if value in {"upcoming", "automatic_pending_invoice_item_invoice"}:
        return "Scheduled billing"
    if value in {"subscription_update"}:
        return "Expansion"
    return "Other"


def _extract_pinned_company_candidate(pinned_tasks: List[Dict[str, Any]]) -> Optional[str]:
    for task in pinned_tasks:
        if not isinstance(task, dict):
            continue
        for key in ("company_domain", "vendor_domain", "domain"):
            value = str(task.get(key) or "").strip()
            if value:
                return value
        for key in ("company_name", "vendor", "vendor_name", "payee", "supplier"):
            value = str(task.get(key) or "").strip()
            if value and value.lower() not in GENERIC_COMPANY_REFERENCES:
                return value
    return None


def _extract_task_finance_fields(task: Task) -> Dict[str, Any]:
    extracted = task.extracted_data if isinstance(task.extracted_data, dict) else {}
    amount = (
        _coerce_float(extracted.get("amount"))
        or _coerce_float(extracted.get("gross_amount"))
        or _coerce_float(extracted.get("total"))
        or _coerce_float(extracted.get("amount_value"))
    )
    currency = (
        str(extracted.get("currency") or extracted.get("invoice_currency") or "").strip().upper() or None
    )
    vendor = (
        str(
            extracted.get("vendor")
            or extracted.get("vendor_name")
            or extracted.get("payee")
            or extracted.get("supplier")
            or extracted.get("company_name")
            or ""
        ).strip()
        or None
    )
    reference = (
        str(extracted.get("ref") or extracted.get("reference") or extracted.get("invoice_number") or "").strip()
        or str(task.id)
    )
    confidence = task.confidence_score
    if confidence is None:
        confidence = _coerce_float(extracted.get("confidence"))
    return {
        "amount": amount,
        "currency": currency,
        "vendor": vendor,
        "reference": reference,
        "confidence": confidence,
        "domain": str(extracted.get("company_domain") or extracted.get("vendor_domain") or extracted.get("domain") or "").strip() or None,
    }


def _task_timeline_item(task: Task) -> Dict[str, str]:
    fields = _extract_task_finance_fields(task)
    status = _normalize_status_key(str(task.status or "unknown"))
    label = str(task.summary or fields["vendor"] or "Finance task").strip()
    detail_bits = [status.replace("_", " ")]
    if fields["amount"] is not None:
        detail_bits.append(
            f"{_currency_symbol(fields['currency'])}{float(fields['amount']):,.2f}".strip()
        )
    if fields["vendor"] and fields["vendor"] not in label:
        detail_bits.append(fields["vendor"])
    return {
        "label": label[:88],
        "detail": " · ".join(bit for bit in detail_bits if bit),
        "timestamp": _format_timestamp_label(task.created_at),
    }


async def _build_revenue_summary_turn(
    *,
    stripe_client: Any,
    month_key: Optional[str],
) -> Optional[tuple[str, List[Dict[str, Any]]]]:
    months = _trend_months(month_key, periods=3)
    start_at = months[0]["start"]
    invoices = await stripe_client.list_recent_invoices(start_at=start_at, limit=120)
    charges = await stripe_client.list_recent_charges(start_at=start_at, limit=120)
    balance = await stripe_client.retrieve_balance()
    if not invoices and not charges:
        return None

    currency = _pick_primary_currency(charges=charges, invoices=invoices, balance=balance)
    billed_by_month = {month["key"]: 0 for month in months}
    collected_by_month = {month["key"]: 0 for month in months}

    for invoice in invoices:
        if invoice.currency != currency:
            continue
        month_key_for_invoice = invoice.created_at.strftime("%Y-%m")
        if month_key_for_invoice in billed_by_month:
            billed_by_month[month_key_for_invoice] += int(invoice.total or 0)

    for charge in charges:
        if charge.currency != currency:
            continue
        month_key_for_charge = charge.created_at.strftime("%Y-%m")
        if month_key_for_charge in collected_by_month:
            collected_by_month[month_key_for_charge] += int(charge.amount_captured or charge.amount or 0)

    current_month = months[-1]["key"]
    current_label = months[-1]["label"]
    current_billed = billed_by_month.get(current_month, 0)
    current_collected = collected_by_month.get(current_month, 0)
    open_exposure = sum(
        int(invoice.amount_remaining or 0)
        for invoice in invoices
        if invoice.currency == currency and int(invoice.amount_remaining or 0) > 0
    )
    available_balance = int(balance.available.get(currency) or 0)

    if current_billed <= 0 and current_collected <= 0 and open_exposure <= 0 and available_balance <= 0:
        return None

    collection_gap = current_billed - current_collected
    if current_billed > 0 and collection_gap > max(int(current_billed * 0.2), 50_000):
        stance = "Collections are trailing billed revenue and need active follow-up."
    elif open_exposure > max(int(current_billed * 0.35), 25_000):
        stance = "Revenue is landing, but open invoice exposure is still building behind it."
    else:
        stance = "Revenue is landing cleanly through Stripe and collections are broadly keeping pace."

    business_stake = (
        f"{_format_minor_currency(current_billed, currency)} billed and "
        f"{_format_minor_currency(current_collected, currency)} collected in {current_label}; "
        f"open exposure sits at {_format_minor_currency(open_exposure, currency)}."
    )
    confidence_reason = (
        "Based on live Stripe invoices, charges, and balance data from the connected revenue account."
    )
    next_action = (
        "Keep pressure on overdue invoices if collections stay below billed revenue for a second consecutive month."
        if collection_gap > 0
        else "Publish the current revenue run-rate and continue monitoring the open invoice tail."
    )

    timeline_items: List[Dict[str, str]] = []
    latest_invoices = sorted(
        [invoice for invoice in invoices if invoice.currency == currency],
        key=lambda item: item.created_at,
        reverse=True,
    )[:3]
    for invoice in latest_invoices:
        detail = (
            f"Invoice {invoice.status} at {_format_minor_currency(invoice.total, currency)}"
        )
        if int(invoice.amount_remaining or 0) > 0:
            detail = (
                f"Invoice {invoice.status} with "
                f"{_format_minor_currency(invoice.amount_remaining, currency)} remaining"
            )
        timeline_items.append(
            {
                "label": invoice.customer_name or invoice.invoice_id,
                "detail": detail,
                "timestamp": _format_timestamp_label(invoice.due_at or invoice.created_at),
            }
        )

    artifacts = [
        {
            "identifier": "revenue-live-kpi-billed",
            "title": "Monthly billed",
            "payload": {
                "kind": "kpi",
                "id": "stripe-monthly-billed",
                "label": "Monthly billed",
                "value": _format_minor_currency(current_billed, currency),
                "trend": "up" if current_billed >= current_collected else "flat",
                "delta": f"{current_label} billed revenue",
                "footnote": "Live Stripe invoice totals for the selected accounting window.",
            },
        },
        {
            "identifier": "revenue-live-kpi-collected",
            "title": "Cash collected",
            "payload": {
                "kind": "kpi",
                "id": "stripe-cash-collected",
                "label": "Cash collected",
                "value": _format_minor_currency(current_collected, currency),
                "trend": "up" if current_collected >= current_billed else "down",
                "delta": f"{current_label} charge collections",
                "footnote": "Live Stripe charge capture totals for the selected accounting window.",
            },
        },
        {
            "identifier": "revenue-live-kpi-balance",
            "title": "Available balance",
            "payload": {
                "kind": "kpi",
                "id": "stripe-available-balance",
                "label": "Available balance",
                "value": _format_minor_currency(available_balance, currency),
                "trend": "flat",
                "delta": "Stripe available balance",
                "footnote": "Available balance on the connected Stripe account.",
            },
        },
        {
            "identifier": "revenue-live-trend",
            "title": "Revenue trend",
            "payload": {
                "kind": "chart",
                "id": "stripe-revenue-trend",
                "title": "Billed vs collected",
                "subtitle": "Live Stripe revenue flow across the latest three accounting months",
                "chartType": "line",
                "xKey": "month",
                "series": [
                    {"key": "billed", "label": "Billed", "color": "hsl(var(--chat-accent))"},
                    {"key": "collected", "label": "Collected", "color": "hsl(var(--foreground))"},
                ],
                "data": [
                    {
                        "month": month["label"],
                        "billed": _minor_to_major(billed_by_month.get(month["key"], 0)),
                        "collected": _minor_to_major(collected_by_month.get(month["key"], 0)),
                    }
                    for month in months
                ],
            },
        },
        {
            "identifier": "revenue-live-timeline",
            "title": "Recent revenue events",
            "payload": {
                "kind": "timeline",
                "id": "stripe-revenue-events",
                "title": "Recent Stripe revenue events",
                "items": timeline_items or [
                    {
                        "label": "Revenue sync ready",
                        "detail": "Stripe is connected but there are no recent invoice events in the visible window.",
                        "timestamp": "Now",
                    }
                ],
            },
        },
    ]
    chat = _format_finance_chat_sections(
        situation=stance,
        business_stake=business_stake,
        confidence_reason=confidence_reason,
        next_action=next_action,
    )
    return chat, artifacts


async def _build_revenue_breakdown_turn(
    *,
    stripe_client: Any,
    month_key: Optional[str],
) -> Optional[tuple[str, List[Dict[str, Any]]]]:
    months = _trend_months(month_key, periods=1)
    current_month = months[-1]["key"]
    start_at = months[-1]["start"]
    invoices = await stripe_client.list_recent_invoices(start_at=start_at, limit=120)
    balance = await stripe_client.retrieve_balance()
    if not invoices:
        return None

    currency = _pick_primary_currency(charges=[], invoices=invoices, balance=balance)
    current_invoices = [
        invoice for invoice in invoices if invoice.currency == currency and invoice.created_at.strftime("%Y-%m") == current_month
    ]
    if not current_invoices:
        current_invoices = [invoice for invoice in invoices if invoice.currency == currency]
    if not current_invoices:
        return None

    totals_by_source: Dict[str, int] = {}
    for invoice in current_invoices:
        source = _invoice_source_label(invoice.billing_reason)
        totals_by_source[source] = totals_by_source.get(source, 0) + int(invoice.total or 0)

    ordered_sources = sorted(totals_by_source.items(), key=lambda item: item[1], reverse=True)
    total_revenue = sum(totals_by_source.values())
    primary_source, primary_source_value = ordered_sources[0]
    share = (primary_source_value / total_revenue) * 100 if total_revenue else 0.0

    stance = f"{primary_source} is carrying most of the visible revenue mix in Stripe."
    business_stake = (
        f"{primary_source} contributes {_format_minor_currency(primary_source_value, currency)} "
        f"({share:.0f}% of visible billed revenue) in the selected month."
    )
    confidence_reason = "Based on live Stripe invoice totals grouped by billing reason on the connected revenue account."
    next_action = "Watch for concentration risk if manual invoices start carrying a larger share of billed revenue."

    artifacts = [
        {
            "identifier": "revenue-breakdown-live-chart",
            "title": "Revenue breakdown",
            "payload": {
                "kind": "chart",
                "id": "stripe-revenue-breakdown",
                "title": "Revenue mix by source",
                "subtitle": "Live Stripe invoice totals grouped by billing reason",
                "chartType": "bar",
                "xKey": "source",
                "series": [
                    {"key": "amount", "label": "Amount", "color": "hsl(var(--chat-accent))"},
                ],
                "data": [
                    {"source": label, "amount": _minor_to_major(amount)}
                    for label, amount in ordered_sources
                ],
            },
        },
        {
            "identifier": "revenue-breakdown-live-kpi",
            "title": "Primary source share",
            "payload": {
                "kind": "kpi",
                "id": "stripe-primary-source-share",
                "label": "Primary source share",
                "value": f"{share:.1f}%",
                "trend": "flat",
                "delta": primary_source,
                "footnote": "Share of billed revenue carried by the largest live Stripe source bucket.",
            },
        },
    ]
    chat = _format_finance_chat_sections(
        situation=stance,
        business_stake=business_stake,
        confidence_reason=confidence_reason,
        next_action=next_action,
    )
    return chat, artifacts


async def _load_attio_invoice_timeline(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    pinned_tasks: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    candidate = _extract_pinned_company_candidate(pinned_tasks)
    if not candidate:
        return []
    try:
        attio_client = await get_business_attio_client(db, business_profile_id=business_profile_id)
        company = await attio_client.lookup_company(candidate)
        company_tasks = await attio_client.list_company_tasks(record_id=company.record_id, limit=3)
    except AttioClientError:
        return []

    items: List[Dict[str, str]] = []
    for task in company_tasks:
        detail = "Completed CRM follow-up" if task.is_completed else "Open CRM follow-up"
        if task.deadline_at is not None:
            detail = f"{detail} · due {_format_timestamp_label(task.deadline_at)}"
        items.append(
            {
                "label": task.title,
                "detail": detail,
                "timestamp": _format_timestamp_label(task.created_at or task.deadline_at),
            }
        )
    return items


async def _build_invoice_health_turn(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    stripe_client: Any,
    month_key: Optional[str],
    pinned_tasks: List[Dict[str, Any]],
) -> Optional[tuple[str, List[Dict[str, Any]]]]:
    start_at, end_at = _month_window(month_key)
    invoices = await stripe_client.list_recent_invoices(start_at=start_at, limit=150)
    balance = await stripe_client.retrieve_balance()
    if not invoices:
        return None

    currency = _pick_primary_currency(charges=[], invoices=invoices, balance=balance)
    reference_point = end_at
    open_invoices = [
        invoice for invoice in invoices if invoice.currency == currency and int(invoice.amount_remaining or 0) > 0
    ]
    aging = {"Current": 0, "1-30": 0, "31-60": 0, "60+": 0}
    for invoice in open_invoices:
        due_at = invoice.due_at or invoice.created_at
        days_overdue = (reference_point.date() - due_at.date()).days
        bucket = "Current"
        if days_overdue > 60:
            bucket = "60+"
        elif days_overdue > 30:
            bucket = "31-60"
        elif days_overdue > 0:
            bucket = "1-30"
        aging[bucket] += int(invoice.amount_remaining or 0)

    aged_exposure = aging["31-60"] + aging["60+"]
    total_open = sum(aging.values())
    if total_open <= 0 and not open_invoices:
        stance = "Invoice health is clear; there is no open invoice exposure in the connected Stripe window."
    elif aging["60+"] > 0:
        stance = "Invoice health is at risk because a portion of the open book is now 60+ days overdue."
    elif aged_exposure > 0:
        stance = "Invoice health is manageable, but the 31-60 day bucket is building and needs coordinated follow-up."
    else:
        stance = "Invoice health is clean; most open exposure is still current."

    business_stake = (
        f"Open exposure is {_format_minor_currency(total_open, currency)}, with "
        f"{_format_minor_currency(aged_exposure, currency)} already sitting 31+ days overdue."
    )
    confidence_reason = "Based on live Stripe invoice status, due-date, and amount-remaining fields."
    next_action = (
        "Use CRM follow-ups for the oldest invoice owners first, then clear the current bucket before it rolls forward."
        if total_open > 0
        else "Keep the current collections rhythm; there is no overdue invoice tail to escalate right now."
    )

    timeline_items = await _load_attio_invoice_timeline(
        db=db,
        business_profile_id=business_profile_id,
        pinned_tasks=pinned_tasks,
    )
    if not timeline_items:
        for invoice in sorted(open_invoices, key=lambda item: item.due_at or item.created_at)[:3]:
            timeline_items.append(
                {
                    "label": invoice.customer_name or invoice.invoice_id,
                    "detail": (
                        f"{invoice.status} · {_format_minor_currency(invoice.amount_remaining, currency)} remaining"
                    ),
                    "timestamp": _format_timestamp_label(invoice.due_at or invoice.created_at),
                }
            )

    artifacts = [
        {
            "identifier": "invoice-health-live-kpi",
            "title": "Aged exposure",
            "payload": {
                "kind": "kpi",
                "id": "stripe-aged-exposure",
                "label": "Aged exposure",
                "value": _format_minor_currency(aged_exposure, currency),
                "trend": "down" if aging["60+"] == 0 else "up",
                "delta": "31+ day overdue balance",
                "footnote": "Live Stripe open invoice exposure that is already 31 days past due.",
            },
        },
        {
            "identifier": "invoice-health-live-chart",
            "title": "Invoice aging",
            "payload": {
                "kind": "chart",
                "id": "stripe-invoice-aging",
                "title": "Invoice aging buckets",
                "subtitle": "Live Stripe open invoice balance by days overdue",
                "chartType": "bar",
                "xKey": "bucket",
                "series": [
                    {"key": "balance", "label": "Balance", "color": "hsl(var(--chat-accent))"},
                ],
                "data": [
                    {"bucket": bucket, "balance": _minor_to_major(amount)}
                    for bucket, amount in aging.items()
                ],
            },
        },
        {
            "identifier": "invoice-health-live-timeline",
            "title": "Collection actions",
            "payload": {
                "kind": "timeline",
                "id": "stripe-collection-actions",
                "title": "Collection actions in flight",
                "items": timeline_items or [
                    {
                        "label": "No overdue follow-up required",
                        "detail": "Stripe shows no overdue invoices in the visible accounting window.",
                        "timestamp": "Now",
                    }
                ],
            },
        },
    ]
    chat = _format_finance_chat_sections(
        situation=stance,
        business_stake=business_stake,
        confidence_reason=confidence_reason,
        next_action=next_action,
    )
    return chat, artifacts


async def _load_live_approval_tasks(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    month_key: Optional[str],
) -> List[Task]:
    start_at, end_at = _month_window(month_key)
    result = await db.execute(
        select(Task)
        .where(
            Task.business_profile_id == business_profile_id,
            Task.deleted_at.is_(None),
            Task.created_at >= start_at,
            Task.created_at < end_at,
        )
        .order_by(desc(Task.created_at))
        .limit(250)
    )
    return list(result.scalars().all())


def _build_live_approval_state_turn(
    *,
    tasks: List[Task],
    month_key: Optional[str],
) -> tuple[str, List[Dict[str, Any]]]:
    status_counts: Dict[str, int] = {}
    pending_amount = 0.0
    pending_currency: Optional[str] = None
    pending_count = 0
    recent_timeline = [_task_timeline_item(task) for task in tasks[:5]]

    for task in tasks:
        status = _normalize_status_key(str(task.status or "unknown"))
        status_counts[status] = status_counts.get(status, 0) + 1
        if status != "pending":
            continue
        pending_count += 1
        fields = _extract_task_finance_fields(task)
        if fields["amount"] is not None:
            pending_amount += float(fields["amount"])
        if not pending_currency and fields["currency"]:
            pending_currency = str(fields["currency"])

    failed = status_counts.get("failed", 0)
    needs_context = status_counts.get("needs_context", 0)
    if failed > 0 or needs_context > 0:
        stance = (
            f"Approval flow is at risk with {failed} failed and {needs_context} needs-context tasks still open."
        )
    elif pending_count > 0:
        stance = f"Approval flow is active with {pending_count} finance actions still waiting for sign-off."
    elif tasks:
        stance = "Approval flow is clear; there are no unresolved finance actions in the selected month."
    else:
        stance = "Approval flow is clear; there are no finance tasks in the selected month."

    if pending_amount > 0:
        business_stake = (
            f"{_currency_symbol(pending_currency)}{pending_amount:,.2f} is still pending approval before Stimulir can finish the writeback path."
        ).strip()
    elif pending_count > 0:
        business_stake = f"{pending_count} finance actions remain blocked on approval before the month can be closed cleanly."
    elif tasks:
        business_stake = "There is no blocked approval queue in the visible finance task set."
    else:
        business_stake = f"No finance tasks were created in {month_key or datetime.utcnow().strftime('%Y-%m')}."

    confidence_reason = "Based on live finance task status, amount, and vendor fields in the current business workspace."
    next_action = (
        f"Clear the {pending_count} pending approvals, then resolve any needs-context items before close."
        if pending_count > 0 or needs_context > 0
        else "Keep the queue clear and move the close process to the next checklist stage."
    )

    artifacts: List[Dict[str, Any]] = [
        {
            "identifier": "approval-state-live-kpi",
            "title": "Pending approvals",
            "payload": {
                "kind": "kpi",
                "id": "finance-pending-approvals",
                "label": "Pending approvals",
                "value": str(pending_count),
                "trend": "down" if pending_count == 0 else "flat",
                "delta": month_key or datetime.utcnow().strftime("%Y-%m"),
                "footnote": "Live approval queue size from finance tasks in the selected month window.",
            },
        },
        {
            "identifier": "approval-state-live-chart",
            "title": "Approval state",
            "payload": {
                "kind": "chart",
                "id": "finance-approval-state",
                "title": "Approval queue status",
                "subtitle": "Live finance task status distribution in the selected month",
                "chartType": "bar",
                "xKey": "status",
                "series": [
                    {"key": "count", "label": "Tasks", "color": "hsl(var(--chat-accent))"},
                ],
                "data": [
                    {"status": status.replace("_", " ").title(), "count": count}
                    for status, count in sorted(status_counts.items())
                ]
                or [{"status": "No tasks", "count": 0}],
            },
        },
        {
            "identifier": "approval-state-live-timeline",
            "title": "Recent finance tasks",
            "payload": {
                "kind": "timeline",
                "id": "finance-approval-timeline",
                "title": "Recent finance task activity",
                "items": recent_timeline or [
                    {
                        "label": "No finance tasks",
                        "detail": "No finance tasks were created in the selected month window.",
                        "timestamp": "Now",
                    }
                ],
            },
        },
    ]
    if pending_count > 0:
        artifacts.append(
            {
                "identifier": "approval-state-live-pending",
                "title": "Pending approval",
                "payload": {
                    "kind": "pending_confirmation",
                    "id": "finance-approval-gate",
                    "actionLabel": f"{pending_count} finance actions awaiting approval",
                    "summary": "Approval is still required before Stimulir can complete the remaining finance actions.",
                    "toolName": "finance",
                    "expiresAt": "when the business owner confirms or dismisses the pending actions",
                },
            }
        )

    chat = _format_finance_chat_sections(
        situation=stance,
        business_stake=business_stake,
        confidence_reason=confidence_reason,
        next_action=next_action,
    )
    return chat, artifacts


async def _build_live_finance_turn(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    intent: str,
    month_key: Optional[str],
    pinned_tasks: List[Dict[str, Any]],
) -> Optional[tuple[str, List[Dict[str, Any]]]]:
    if intent == "approval_state":
        tasks = await _load_live_approval_tasks(
            db=db,
            business_profile_id=business_profile_id,
            month_key=month_key,
        )
        return _build_live_approval_state_turn(tasks=tasks, month_key=month_key)

    stripe_client = await get_business_stripe_client(db, business_profile_id=business_profile_id)
    if intent == "revenue_summary":
        return await _build_revenue_summary_turn(
            stripe_client=stripe_client,
            month_key=month_key,
        )
    if intent == "revenue_breakdown":
        return await _build_revenue_breakdown_turn(
            stripe_client=stripe_client,
            month_key=month_key,
        )
    if intent == "invoice_health":
        return await _build_invoice_health_turn(
            db=db,
            business_profile_id=business_profile_id,
            stripe_client=stripe_client,
            month_key=month_key,
            pinned_tasks=pinned_tasks,
        )
    return None


async def _load_connected_finance_connections(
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


def _format_connected_finance_providers(connections: List[FinanceOAuthConnection]) -> str:
    if not connections:
        return "none"

    lines: List[str] = []
    for connection in sorted(connections, key=lambda item: str(item.provider or "")):
        provider = str(connection.provider or "").strip() or "unknown"
        slot = "revenue" if provider == "stripe" else "crm" if provider == "attio" else "finance"
        label = (
            str(connection.external_account_name or "").strip()
            or str(connection.external_workspace_name or "").strip()
            or str(connection.external_account_id or "").strip()
            or str(connection.external_workspace_id or "").strip()
            or "connected"
        )
        mode = "live" if connection.is_livemode else "test"
        lines.append(
            f"- provider={provider}; slot={slot}; status=connected; label={label}; mode={mode}"
        )
    return "\n".join(lines)


def _build_integration_lifecycle_summary(
    *,
    oauth_connections: List[FinanceOAuthConnection],
    integration_rows: List[Any] | None = None,
    mail_rows: List[Any] | None = None,
) -> str:
    lifecycle: Dict[str, str] = {}

    for connection in oauth_connections or []:
        provider = str(connection.provider or "").strip().lower()
        if not provider:
            continue
        lifecycle[provider] = "connected"

    for row in integration_rows or []:
        provider = str(getattr(row, "provider", "") or "").strip().lower()
        status = str(getattr(row, "status", "") or "").strip().lower()
        if not provider:
            continue
        if status == ConnectionStatus.DISCONNECTED.value:
            lifecycle.setdefault(provider, "previously_disconnected")
        else:
            lifecycle[provider] = "connected"

    for row in mail_rows or []:
        provider = str(row[0] or "").strip().lower() if isinstance(row, tuple) else ""
        if provider:
            lifecycle[provider] = "connected"

    if not lifecycle:
        return "none"

    supported_order = ["xero", "quickbooks", "free_agent", "truelayer", "stripe", "attio", "gmail", "outlook"]
    seen: set[str] = set()
    ordered = [provider for provider in supported_order if provider in lifecycle and not (provider in seen or seen.add(provider))]
    ordered.extend(sorted(provider for provider in lifecycle.keys() if provider not in seen))
    return " | ".join(f"{provider}={lifecycle[provider]}" for provider in ordered)


def _extract_direct_integration_action(user_prompt: str) -> tuple[str, str] | None:
    prompt = str(user_prompt or "").strip().lower()
    if not prompt:
        return None
    providers = ["xero", "quickbooks", "free agent", "free_agent", "truelayer", "gmail", "outlook", "stripe", "attio"]
    provider_match = next((provider for provider in providers if provider in prompt), None)
    if not provider_match:
        return None
    provider = provider_match.replace(" ", "_")
    if re.search(r"\b(disconnect|remove|unlink|cancel)\b", prompt):
        return ("disconnect", provider)
    if re.search(r"\b(connect|link|reconnect)\b", prompt):
        return ("connect", provider)
    return None


def _parse_integration_lifecycle_summary(summary: str) -> dict[str, str]:
    states: dict[str, str] = {}
    for segment in str(summary or "").split("|"):
        left, sep, right = segment.strip().partition("=")
        if not sep:
            continue
        provider = left.strip().lower()
        state = right.strip().lower()
        if provider and state:
            states[provider] = state
    return states


def _merge_integration_lifecycle_state(summary: str, *, provider: str, state: str | None) -> str:
    states = _parse_integration_lifecycle_summary(summary)
    if state:
        states[provider] = state
    elif provider in states:
        del states[provider]
    if not states:
        return "none"
    ordered_providers = [
        "xero",
        "quickbooks",
        "free_agent",
        "truelayer",
        "stripe",
        "attio",
        "google_workspace",
        "gmail",
        "outlook",
    ]
    seen: set[str] = set()
    ordered = [provider_key for provider_key in ordered_providers if provider_key in states and not (provider_key in seen or seen.add(provider_key))]
    ordered.extend(sorted(provider_key for provider_key in states.keys() if provider_key not in seen))
    return " | ".join(f"{provider_key}={states[provider_key]}" for provider_key in ordered)


def _apply_google_workspace_prompt_state(
    *,
    active_integration_providers: set[str],
    pending_oauth_providers: list[str],
    attempted_integration_providers: list[str],
    google_workspace_status: dict[str, Any] | None,
) -> tuple[set[str], list[str], list[str], str | None]:
    updated_active = set(active_integration_providers)
    updated_pending = list(pending_oauth_providers)
    updated_attempted = list(attempted_integration_providers)
    if not isinstance(google_workspace_status, dict):
        return updated_active, updated_pending, updated_attempted, None

    connected = bool(google_workspace_status.get("connected"))
    ready = bool(google_workspace_status.get("ready"))
    status_value = str(google_workspace_status.get("status") or "").strip().lower()

    if connected:
        updated_active.add("google_workspace")
        updated_pending = [provider for provider in updated_pending if provider != "google_workspace"]
        updated_attempted = [provider for provider in updated_attempted if provider != "google_workspace"]
        return updated_active, updated_pending, updated_attempted, ("connected" if ready else (status_value or "needs_reconnect"))

    if status_value and status_value != "not_connected":
        return updated_active, updated_pending, updated_attempted, status_value

    return updated_active, updated_pending, updated_attempted, None


def _serialize_live_finance_snapshot(intent: str, artifacts: List[Dict[str, Any]]) -> str:
    payload = {
        "intent": intent,
        "artifacts": [artifact.get("payload") for artifact in artifacts if isinstance(artifact, dict)],
    }
    return json.dumps(payload, indent=2)


async def _augment_finance_prompt_context(
    *,
    db: AsyncSession,
    business_profile_id: UUID,
    context: Optional[Dict[str, Any]],
    user_prompt: str,
    pinned_tasks: List[Dict[str, Any]],
    current_user: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ctx: Dict[str, Any] = dict(context or {})
    connections = await _load_connected_finance_connections(
        db=db,
        business_profile_id=business_profile_id,
    )
    ctx["connected_finance_providers"] = _format_connected_finance_providers(connections)
    integration_rows: List[Any] = []
    mail_rows: List[Any] = []
    pending_oauth_providers: List[str] = []
    attempted_integration_providers: List[str] = []
    google_workspace_status: dict[str, Any] | None = None

    # Include integration connections (IntegrationConnection table) for full awareness
    try:
        from app.models.integration import IntegrationConnection
        int_result = await db.execute(
            select(IntegrationConnection.provider, IntegrationConnection.status)
            .where(IntegrationConnection.business_profile_id == business_profile_id)
        )
        all_integrations = int_result.all()
        integration_rows = list(all_integrations)
        if all_integrations:
            active = [c for c in all_integrations if c.status != ConnectionStatus.DISCONNECTED.value]
            disconnected = [c for c in all_integrations if c.status == ConnectionStatus.DISCONNECTED.value]
            lines = []
            for c in active:
                lines.append(f"- {c.provider}: connected ({c.status})")
            seen_disconnected = set()
            for c in disconnected:
                if c.provider not in seen_disconnected and c.provider not in {a.provider for a in active}:
                    lines.append(f"- {c.provider}: previously attempted, now disconnected")
                    seen_disconnected.add(c.provider)
            existing = ctx.get("connected_finance_providers") or ""
            if existing and existing != "none":
                ctx["connected_finance_providers"] = existing + "\n" + "\n".join(lines)
            else:
                ctx["connected_finance_providers"] = "\n".join(lines) if lines else "none"
    except Exception:
        pass

    # Include mail connections for full integration awareness
    try:
        from sqlalchemy import text as _text
        mail_result = await db.execute(
            _text("SELECT provider, connected_email FROM mail_connections WHERE business_profile_id = :bp"),
            {"bp": str(business_profile_id)},
        )
        mail_rows = mail_result.all()
        if mail_rows:
            mail_lines = [f"- {r[0]} (mail): CONNECTED ({r[1]})" for r in mail_rows]
            existing = ctx.get("connected_finance_providers") or ""
            ctx["connected_finance_providers"] = (existing + "\n" + "\n".join(mail_lines)).strip()
    except Exception:
        pass

    owner_user_id = str(current_user.get("id") or "").strip() if current_user else None
    if owner_user_id:
        try:
            google_workspace_row = await get_google_workspace_config(
                db,
                business_profile_id=business_profile_id,
                owner_user_id=UUID(owner_user_id),
            )
            google_workspace_status = google_workspace_status_payload(google_workspace_row)
            google_workspace_connected = bool(google_workspace_status.get("connected"))
            google_workspace_state = str(google_workspace_status.get("status") or "").strip() or "not_connected"
            google_workspace_email = str(google_workspace_status.get("connected_email") or "").strip()
            if google_workspace_connected:
                suffix = f" ({google_workspace_email})" if google_workspace_email else ""
                existing = ctx.get("connected_finance_providers") or ""
                google_line = f"- google_workspace: connected ({google_workspace_state}){suffix}"
                if existing and existing != "none":
                    ctx["connected_finance_providers"] = (existing + "\n" + google_line).strip()
                else:
                    ctx["connected_finance_providers"] = google_line
        except Exception:
            google_workspace_status = None

    try:
        invocation_stmt = select(CapabilityInvocation.args, CapabilityInvocation.status).where(
            CapabilityInvocation.capability_key == "connect_integration",
            CapabilityInvocation.scope["businessProfileId"].astext == str(business_profile_id),
        )
        invocation_result = await db.execute(invocation_stmt.order_by(desc(CapabilityInvocation.created_at)))
        active_connection_providers = {
            str(c.provider or "").strip().lower() for c in connections
        }
        active_integration_providers = {
            str(getattr(c, "provider", "") or "").strip().lower()
            for c in integration_rows
            if str(getattr(c, "status", "") or "").strip().lower() != ConnectionStatus.DISCONNECTED.value
        }
        (
            active_integration_providers,
            pending_oauth_providers,
            attempted_integration_providers,
            google_workspace_lifecycle,
        ) = _apply_google_workspace_prompt_state(
            active_integration_providers=active_integration_providers,
            pending_oauth_providers=pending_oauth_providers,
            attempted_integration_providers=attempted_integration_providers,
            google_workspace_status=google_workspace_status,
        )
        seen_attempted: set[str] = set()
        seen_pending: set[str] = set()
        for args_obj, status in invocation_result.all():
            args_dict = dict(args_obj or {}) if isinstance(args_obj, dict) else {}
            provider = str(args_dict.get("provider") or "").strip().lower()
            if not provider:
                continue
            if provider not in active_connection_providers and provider not in active_integration_providers and provider not in seen_attempted:
                attempted_integration_providers.append(provider)
                seen_attempted.add(provider)
            normalized_status = str(status or "").strip().lower()
            if normalized_status not in {"pending", "running", "pending_confirmation"}:
                continue
            if provider in seen_pending or provider in active_connection_providers or provider in active_integration_providers:
                continue
            pending_oauth_providers.append(provider)
            seen_pending.add(provider)
        integration_state_lines: List[str] = []
        if pending_oauth_providers:
            existing = ctx.get("connected_finance_providers") or ""
            pending_lines = [f"- {provider}: pending OAuth" for provider in pending_oauth_providers]
            integration_state_lines.extend(pending_lines)
            remaining_attempted = [provider for provider in attempted_integration_providers if provider not in set(pending_oauth_providers)]
            integration_state_lines.extend(
                [f"- {provider}: previously attempted but not connected" for provider in remaining_attempted]
            )
            if existing and existing != "none":
                ctx["connected_finance_providers"] = (existing + "\n" + "\n".join(integration_state_lines)).strip()
            else:
                ctx["connected_finance_providers"] = "\n".join(integration_state_lines)
        elif attempted_integration_providers:
            existing = ctx.get("connected_finance_providers") or ""
            attempted_lines = [f"- {provider}: previously attempted but not connected" for provider in attempted_integration_providers]
            if existing and existing != "none":
                ctx["connected_finance_providers"] = (existing + "\n" + "\n".join(attempted_lines)).strip()
            else:
                ctx["connected_finance_providers"] = "\n".join(attempted_lines)
    except Exception:
        google_workspace_lifecycle = (
            ("connected" if bool((google_workspace_status or {}).get("ready")) else str((google_workspace_status or {}).get("status") or "").strip().lower())
            if isinstance(google_workspace_status, dict) and bool((google_workspace_status or {}).get("connected"))
            else None
        )

    ctx["integration_lifecycle_summary"] = _build_integration_lifecycle_summary(
        oauth_connections=connections,
        integration_rows=integration_rows,
        mail_rows=mail_rows,
    )
    if pending_oauth_providers:
        existing_summary = str(ctx.get("integration_lifecycle_summary") or "").strip()
        pending_summary = " | ".join(f"{provider}=pending_oauth" for provider in pending_oauth_providers)
        attempted_summary = " | ".join(
            f"{provider}=previously_attempted" for provider in attempted_integration_providers if provider not in set(pending_oauth_providers)
        )
        lifecycle_segments = [segment for segment in (existing_summary if existing_summary != "none" else "", pending_summary, attempted_summary) if segment]
        ctx["integration_lifecycle_summary"] = " | ".join(lifecycle_segments) if lifecycle_segments else existing_summary
    elif attempted_integration_providers:
        existing_summary = str(ctx.get("integration_lifecycle_summary") or "").strip()
        attempted_summary = " | ".join(f"{provider}=previously_attempted" for provider in attempted_integration_providers)
        if existing_summary and existing_summary != "none":
            ctx["integration_lifecycle_summary"] = f"{existing_summary} | {attempted_summary}"
        else:
            ctx["integration_lifecycle_summary"] = attempted_summary
    ctx["integration_lifecycle_summary"] = _merge_integration_lifecycle_state(
        str(ctx.get("integration_lifecycle_summary") or ""),
        provider="google_workspace",
        state=google_workspace_lifecycle,
    )

    if pending_oauth_providers:
        ctx["pending_integration_providers"] = ", ".join(pending_oauth_providers)
    if attempted_integration_providers:
        ctx["attempted_integration_providers"] = ", ".join(attempted_integration_providers)

    try:
        authoritative_status: dict[str, dict[str, Any]] = {}
        for provider in ("xero", "quickbooks", "free_agent"):
            tool_status = await load_accounting_tool_connection_status(
                db,
                business_profile_id=business_profile_id,
                provider=provider,
                owner_user_id=owner_user_id,
            )
            lifecycle = "connected" if tool_status.status == "connected" else "not_connected"
            if provider in pending_oauth_providers:
                lifecycle = "pending_oauth"
            elif provider in attempted_integration_providers:
                lifecycle = "previously_attempted"
            authoritative_status[provider] = {
                "tool_status": tool_status.status,
                "lifecycle": lifecycle,
                "tenant_name": tool_status.tenant_name,
                "last_error": tool_status.last_error,
            }

        for provider in ("gmail", "outlook"):
            tool_status = await load_mail_tool_connection_status(
                db,
                business_profile_id=business_profile_id,
                provider=provider,
                owner_user_id=owner_user_id,
            )
            authoritative_status[provider] = {
                "tool_status": tool_status.status,
                "lifecycle": "connected" if tool_status.status == "connected" else "not_connected",
                "connected_email": tool_status.connected_email,
                "last_error": tool_status.last_error,
            }

        for provider in ("stripe", "attio"):
            is_connected = provider in {str(c.provider or "").strip().lower() for c in connections}
            authoritative_status[provider] = {
                "tool_status": "connected" if is_connected else "not_connected",
                "lifecycle": "connected" if is_connected else "not_connected",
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
    except Exception:
        pass

    # Pre-fetch task summary scoped to the selected month
    try:
        stmt = select(Task).where(
            Task.business_profile_id == business_profile_id,
            Task.deleted_at.is_(None),
        )
        # Fetch tasks filtered by domain + selected month (matches Govern view)
        from app.services.audit_mode import infer_task_audit_domain
        month_key = str(ctx.get("month_key") or "").strip()
        if month_key:
            month_start, month_end = _month_window(month_key)
            stmt = stmt.where(Task.created_at >= month_start, Task.created_at < month_end)
        result = await db.execute(stmt.order_by(Task.created_at.desc()))
        all_tasks = [
            t for t in result.scalars().all()
            if infer_task_audit_domain(t.task_type, t.extracted_data if isinstance(t.extracted_data, dict) else {}) == "finance"
        ]
        if all_tasks:
            status_counts: Dict[str, int] = {}
            by_status: Dict[str, List[str]] = {}
            for t in all_tasks:
                status_counts[t.status] = status_counts.get(t.status, 0) + 1
                summary = str(t.summary or "").strip()[:120] or t.task_type
                vendor = ""
                amount = ""
                if isinstance(t.extracted_data, dict):
                    vendor = str(t.extracted_data.get("vendor_name") or t.extracted_data.get("vendor") or "").strip()
                    amt = t.extracted_data.get("total_amount") or t.extracted_data.get("amount")
                    currency = str(t.extracted_data.get("currency") or "").strip()
                    if amt is not None:
                        amount = f"{currency} {amt}" if currency else str(amt)
                created = t.created_at.strftime("%Y-%m-%d") if t.created_at else ""
                line = f"{t.task_type}: {summary}"
                if vendor:
                    line += f" | vendor: {vendor}"
                if amount:
                    line += f" | amount: {amount}"
                if created:
                    line += f" | date: {created}"
                # Include task ID so the model can approve/reject without a round-trip query
                line += f" | taskId: {t.id}"
                by_status.setdefault(t.status, []).append(line)

            counts_line = ", ".join(f"{k}: {v}" for k, v in sorted(status_counts.items()))
            sections = [f"Total: {len(all_tasks)} tasks — {counts_line}"]
            # Show pending tasks in full (most actionable), others capped
            for status in ["pending", "approved", "leased", "completed"]:
                items = by_status.get(status, [])
                if not items:
                    continue
                cap = 50 if status == "pending" else 10
                sections.append(f"\n{status.upper()} ({len(items)}):")
                for item in items[:cap]:
                    sections.append(f"  - {item}")
                if len(items) > cap:
                    sections.append(f"  ... and {len(items) - cap} more")

            ctx["task_data"] = "\n".join(sections)
            logger.info("[task_data] Injected %d tasks with IDs into context for business_profile_id=%s", len(all_tasks), business_profile_id)
    except Exception as _task_exc:
        logger.error("[task_data] FAILED to pre-fetch tasks: %s", _task_exc, exc_info=True)

    intent = _detect_finance_fixture_intent(user_prompt)
    if not intent:
        return ctx

    try:
        live_turn = await _build_live_finance_turn(
            db=db,
            business_profile_id=business_profile_id,
            intent=intent,
            month_key=str(ctx.get("month_key") or "").strip() or None,
            pinned_tasks=pinned_tasks,
        )
    except (StripeDataClientError, AttioClientError) as exc:
        logger.info(
            "Finance prompt context snapshot unavailable intent=%s business_profile_id=%s reason=%s",
            intent,
            business_profile_id,
            exc.message,
        )
        ctx["live_finance_snapshot_status"] = f"provider_snapshot_error:{exc.message}"
        return ctx
    except Exception:
        logger.exception(
            "Unexpected finance prompt context failure intent=%s business_profile_id=%s",
            intent,
            business_profile_id,
        )
        ctx["live_finance_snapshot_status"] = "provider_snapshot_error:unexpected"
        return ctx

    if live_turn is None:
        ctx["live_finance_snapshot_status"] = f"connected_providers_returned_no_visible_data_for:{intent}"
        return ctx

    _chat_text, artifacts = live_turn
    if artifacts:
        ctx["live_finance_snapshot_intent"] = intent
        ctx["live_finance_snapshot"] = _serialize_live_finance_snapshot(intent, artifacts)
    else:
        ctx["live_finance_snapshot_status"] = f"connected_providers_returned_no_artifacts_for:{intent}"
    return ctx


def _build_finance_fixture_turn(intent: str) -> tuple[str, List[Dict[str, Any]]]:
    if intent == "revenue_summary":
        return (
            "Revenue is trending up with collections holding steady behind it. The useful read is that momentum is coming from subscription growth rather than one-off recoveries, so the current run-rate looks durable.",
            [
                {
                    "identifier": "revenue-kpi-mrr",
                    "title": "Monthly recurring revenue",
                    "payload": {
                        "kind": "kpi",
                        "id": "mrr",
                        "label": "Monthly recurring revenue",
                        "value": "£184.2k",
                        "trend": "up",
                        "delta": "+8.4% vs last month",
                        "footnote": "Expansion revenue is carrying most of the lift.",
                    },
                },
                {
                    "identifier": "revenue-kpi-collections",
                    "title": "Cash collected",
                    "payload": {
                        "kind": "kpi",
                        "id": "cash-collected",
                        "label": "Cash collected",
                        "value": "£171.9k",
                        "trend": "up",
                        "delta": "+5.1%",
                        "footnote": "Collections are lagging revenue slightly but still improving.",
                    },
                },
                {
                    "identifier": "revenue-trend-chart",
                    "title": "Revenue trend",
                    "payload": {
                        "kind": "chart",
                        "id": "revenue-trend",
                        "title": "Revenue vs collections",
                        "subtitle": "Quarter-to-date run-rate across closed accounting months",
                        "chartType": "line",
                        "xKey": "month",
                        "series": [
                            {"key": "revenue", "label": "Revenue", "color": "hsl(var(--chat-accent))"},
                            {"key": "collections", "label": "Collections", "color": "hsl(var(--foreground))"},
                        ],
                        "data": [
                            {"month": "Jan", "revenue": 158.4, "collections": 149.1},
                            {"month": "Feb", "revenue": 169.7, "collections": 161.6},
                            {"month": "Mar", "revenue": 184.2, "collections": 171.9},
                        ],
                    },
                },
                {
                    "identifier": "revenue-close-timeline",
                    "title": "Close checkpoints",
                    "payload": {
                        "kind": "timeline",
                        "id": "close-checkpoints",
                        "title": "Revenue close checkpoints",
                        "items": [
                            {
                                "label": "Collections sweep",
                                "detail": "Collections team cleared two late enterprise invoices before cutoff.",
                                "timestamp": "Today",
                            },
                            {
                                "label": "Renewal variance review",
                                "detail": "Variance is concentrated in one annual prepay cohort; monitor but no immediate blocker.",
                                "timestamp": "Tomorrow",
                            },
                            {
                                "label": "Board pack snapshot",
                                "detail": "Current trend line is stable enough to publish into the monthly pack.",
                                "timestamp": "This week",
                            },
                        ],
                    },
                },
            ],
        )

    if intent == "revenue_breakdown":
        return (
            "The revenue mix is still healthy, but the dependency on core subscriptions is obvious. If one of the larger recurring accounts slips, services revenue will not cover the gap on its own.",
            [
                {
                    "identifier": "revenue-breakdown-chart",
                    "title": "Revenue breakdown",
                    "payload": {
                        "kind": "chart",
                        "id": "revenue-breakdown",
                        "title": "Revenue mix by source",
                        "subtitle": "Current month recognized revenue",
                        "chartType": "bar",
                        "xKey": "source",
                        "series": [
                            {"key": "amount", "label": "Amount (£k)", "color": "hsl(var(--chat-accent))"},
                        ],
                        "data": [
                            {"source": "Subscriptions", "amount": 132.4},
                            {"source": "Services", "amount": 29.8},
                            {"source": "Recoveries", "amount": 12.1},
                            {"source": "Usage overages", "amount": 9.9},
                        ],
                    },
                },
                {
                    "identifier": "revenue-breakdown-kpi",
                    "title": "Subscription share",
                    "payload": {
                        "kind": "kpi",
                        "id": "subscription-share",
                        "label": "Subscription share",
                        "value": "71.9%",
                        "trend": "flat",
                        "delta": "+0.4 pts",
                        "footnote": "Services contribution remains useful but non-core.",
                    },
                },
            ],
        )

    if intent == "invoice_health":
        return (
            "Invoice health is manageable, but the aging stack is starting to bunch in the 31-60 day bucket. That usually means collections needs one coordinated push rather than more one-off chasing.",
            [
                {
                    "identifier": "invoice-health-kpi",
                    "title": "Aged exposure",
                    "payload": {
                        "kind": "kpi",
                        "id": "aged-exposure",
                        "label": "Aged exposure",
                        "value": "£42.6k",
                        "trend": "down",
                        "delta": "-6.8% vs last month",
                        "footnote": "Improving, but still above the internal comfort threshold.",
                    },
                },
                {
                    "identifier": "invoice-health-chart",
                    "title": "Invoice aging",
                    "payload": {
                        "kind": "chart",
                        "id": "invoice-aging",
                        "title": "Invoice aging buckets",
                        "subtitle": "Open invoice balance by days overdue",
                        "chartType": "bar",
                        "xKey": "bucket",
                        "series": [
                            {"key": "balance", "label": "Balance (£k)", "color": "hsl(var(--chat-accent))"},
                        ],
                        "data": [
                            {"bucket": "Current", "balance": 54.2},
                            {"bucket": "1-30", "balance": 24.8},
                            {"bucket": "31-60", "balance": 15.9},
                            {"bucket": "60+", "balance": 2.7},
                        ],
                    },
                },
                {
                    "identifier": "invoice-health-timeline",
                    "title": "Collection actions",
                    "payload": {
                        "kind": "timeline",
                        "id": "invoice-actions",
                        "title": "Collection actions in flight",
                        "items": [
                            {
                                "label": "Customer follow-up queued",
                                "detail": "Three accounts in 31-60 have follow-up tasks pending approval.",
                                "timestamp": "Today",
                            },
                            {
                                "label": "Statement resend",
                                "detail": "AP contact changed on one enterprise account; resend scheduled.",
                                "timestamp": "Tomorrow",
                            },
                            {
                                "label": "Escalation review",
                                "detail": "If 60+ stays above £3k by Friday, escalate to account owner.",
                                "timestamp": "Friday",
                            },
                        ],
                    },
                },
            ],
        )

    return (
        "Approvals are flowing, but there is still a small queue waiting on explicit confirmation before Stimulir writes anything back into the connected systems.",
        [
            {
                "identifier": "approval-state-chart",
                "title": "Approval state",
                "payload": {
                    "kind": "chart",
                    "id": "approval-state",
                    "title": "Approval queue status",
                    "subtitle": "Current pending vs completed actions",
                    "chartType": "bar",
                    "xKey": "status",
                    "series": [
                        {"key": "count", "label": "Actions", "color": "hsl(var(--chat-accent))"},
                    ],
                    "data": [
                        {"status": "Awaiting approval", "count": 3},
                        {"status": "Completed", "count": 9},
                        {"status": "Cancelled", "count": 1},
                        {"status": "Failed", "count": 0},
                    ],
                },
            },
            {
                "identifier": "approval-state-pending",
                "title": "Pending approval",
                "payload": {
                    "kind": "pending_confirmation",
                    "id": "approval-pending",
                    "actionLabel": "Create Attio follow-up task",
                    "summary": "Approval is still required before Stimulir creates the CRM follow-up task.",
                    "toolName": "attio",
                    "expiresAt": "when the finance owner dismisses or confirms it",
                },
            },
        ],
    )

MANDATORY_OPERATION_TYPES = {
    "month_end_close",
    "reporting",
    "forecasting",
    "board_updates",
}

ARTIFACT_TRIGGER_PATTERNS = [
    re.compile(r"\b(report|summary|plan|checklist|board|forecast|dashboard)\b", re.IGNORECASE),
    re.compile(r"\b(generate|create|draft|produce|build)\b", re.IGNORECASE),
]

HTML_ARTIFACT_TRIGGER_PATTERNS = [
    re.compile(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|visualiz|dashboard|interactive|heatmap|distribution)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(html|artifact|presentation|executive\s+view)\b", re.IGNORECASE),
]

GRID_ARTIFACT_TRIGGER_PATTERNS = [
    re.compile(r"\b(excel|spreadsheet|grid|worksheet|tabular)\b", re.IGNORECASE),
    re.compile(
        r"\b(stripe|crm|attio|hubspot|salesforce|pipedrive)\b.*\b(json|csv|records?|rows?|columns?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(json|csv|records?|rows?|columns?)\b.*\b(stripe|crm|attio|hubspot|salesforce|pipedrive)\b",
        re.IGNORECASE,
    ),
]

FINANCIAL_MODELING_BASELINE_CHOICE_PATTERNS = [
    re.compile(r"\bfinancial\s+model(?:l?ing)?\b", re.IGNORECASE),
    re.compile(
        r"\b(build|create|draft|prepare|make|work\s+on)\b.{0,60}\b(financial\s+)?(model|forecast|projection|pro\s+forma|scenario)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(revenue|expense|headcount|unit\s+economics|growth|budget|sales)\b.{0,60}\b(forecast|projection|model)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(three[-\s]?statement|pro\s+forma|scenario\s+analysis|sensitivity\s+analysis|growth\s+model|unit\s+economics\s+model)\b",
        re.IGNORECASE,
    ),
]

FINANCIAL_MODELING_BASELINE_DECISION_PATTERNS = [
    re.compile(
        r"\b(use|using|with|ground(?:ed)?\s+(?:in|on)?)\b.{0,50}\b(existing|current|workspace|live|actual|historical)\b.{0,50}\b(baseline|data|revenue|transactions?|accounting|stripe|ledger)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(existing\s+baseline|baseline\s+from\s+existing|ground(?:ed)?\s+(?:the\s+)?model\s+(?:in|on)\s+(?:actual|existing|workspace|live)\s+data)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(start\s+fresh|fresh\s+model|from\s+scratch|blank\s+model|without\s+existing|do\s+not\s+use\s+existing|don't\s+use\s+existing)\b", re.IGNORECASE),
]

SUPPORTED_ARTIFACT_TYPES = {
    "text/markdown",
    "text/html",
    "application/vnd.ant.react",
    "image/svg+xml",
    "application/vnd.ant.mermaid",
    "application/vnd.stimulir.finance+json",
    GRID_ARTIFACT_TYPE,
    WORKBOOK_ARTIFACT_TYPE,
}

FINANCE_TYPED_ARTIFACT_TYPE = "application/vnd.stimulir.finance+json"
FINANCE_TYPED_ARTIFACT_KINDS = {
    "kpi",
    "chart",
    "timeline",
    "action_result",
    "pending_confirmation",
}

FINANCE_FIXTURE_INTENT_PATTERNS = [
    (
        "approval_state",
        [
            re.compile(r"\b(approval|approve|approval state|permission state|permission)\b", re.IGNORECASE),
        ],
    ),
    (
        "invoice_health",
        [
            re.compile(r"\b(invoice health|aging|aged receivables|unpaid invoices?|overdue invoices?)\b", re.IGNORECASE),
        ],
    ),
    (
        "revenue_breakdown",
        [
            re.compile(r"\b(revenue|billing|payments?)\b.*\b(breakdown|break down|mix|composition|by category|by customer|by source)\b", re.IGNORECASE),
            re.compile(r"\b(breakdown|break down)\b.*\b(revenue|billing|payments?|subscriptions?|invoices?)\b", re.IGNORECASE),
            re.compile(r"\b(bar chart|stacked chart)\b", re.IGNORECASE),
        ],
    ),
    (
        "revenue_summary",
        [
            re.compile(r"\b(revenue|billing|payments?)\b.*\b(summary|trend|overview|chart|graph|dashboard)\b", re.IGNORECASE),
            re.compile(r"\b(chart|graph|trend|dashboard)\b.*\b(revenue|billing|payments?)\b", re.IGNORECASE),
        ],
    ),
]


class ChatMessage(BaseModel):
    role: str = Field(..., description="Message role: user, assistant, system")
    content: str = Field(..., description="Message content")


class ChatRequest(BaseModel):
    messages: List[ChatMessage] = Field(..., description="Conversation history")
    mode: str = Field("chat", description="Agent mode: chat, browser, code, auto")
    context: Optional[Dict[str, Any]] = Field(None, description="Finance operation context")


class ChatResponse(BaseModel):
    success: bool
    content: Optional[str] = None
    error: Optional[str] = None
    model: Optional[str] = None
    error_code: Optional[str] = None
    trace_id: Optional[str] = None
    provider: Optional[str] = None
    quality_failures: Optional[List[str]] = None


class PromptDebugResponse(BaseModel):
    success: bool
    system_prompt: str
    runtime_context: Dict[str, Any]
    evidence_xml: Optional[str] = None


class ActionChatAttachment(BaseModel):
    id: str
    type: str
    name: str
    content: Optional[str] = None


class ActionProposal(BaseModel):
    action_type: str
    title: str
    description: str
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    payload: Dict[str, Any]
    confidence: float = 0.8
    reasoning: str


class ActionChatRequest(BaseModel):
    messages: List[ChatMessage]
    mode: str = "chat"
    attachments: Optional[List[ActionChatAttachment]] = None
    context: Optional[Dict[str, Any]] = None


class ActionChatResponse(BaseModel):
    success: bool
    content: Optional[str] = None
    proposed_actions: Optional[List[ActionProposal]] = None
    error: Optional[str] = None
    model: Optional[str] = None


class ExecuteActionRequest(BaseModel):
    action: ActionProposal
    confirmed: bool = True


class ExecuteActionResponse(BaseModel):
    success: bool
    message: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class SessionSummaryRequest(BaseModel):
    user_content: str = Field(..., description="First user message content")
    assistant_content: str = Field(..., description="First assistant response content")
    context: Optional[Dict[str, Any]] = Field(None, description="Optional finance context")


class SessionSummaryResponse(BaseModel):
    success: bool
    title: str
    summary: str
    model: Optional[str] = None
    error: Optional[str] = None


MAX_SESSION_TITLE_CHARS = 50
MAX_SESSION_SUMMARY_CHARS = 180
DEFAULT_PROVIDER = "hybrie"
# GLM-5.1 (default model) supports a 200K-token context with 128K max output.
# We budget the prompt window at 192K to leave headroom for output, system
# preamble, and provider-side overhead. Bump when swapping to a model with a
# larger context (e.g. DeepSeek-V4-Pro at 1M).
MAX_CONTEXT_WINDOW_TOKENS = 192_000
MAX_CONTEXT_PROMPT_CHARS = MAX_CONTEXT_WINDOW_TOKENS * 4  # rough char->token budget
MAX_OUTPUT_TOKENS = 32_000
STREAM_KEEPALIVE_SECONDS = 10
STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS = 120
STREAM_TOTAL_TIMEOUT_SECONDS = 600
MIN_SUBSTANTIVE_ARTIFACT_CHAT_WORDS = 1024


def _quality_failures_to_strings(values: Optional[List[QualityFailureCode]]) -> Optional[List[str]]:
    if not values:
        return None
    return [v.value if isinstance(v, QualityFailureCode) else str(v) for v in values]


def _build_chat_error(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> ChatResponse:
    return ChatResponse(
        success=False,
        error=error,
        model=model,
        error_code=error_code,
        trace_id=trace_id,
        provider=DEFAULT_PROVIDER,
        quality_failures=_quality_failures_to_strings(quality_failures),
    )


def _build_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> Dict[str, Any]:
    return {
        "type": "error",
        "error": error,
        "error_code": error_code,
        "trace_id": trace_id,
        "provider": DEFAULT_PROVIDER,
        "model": model,
        "quality_failures": _quality_failures_to_strings(quality_failures),
    }


def _adaptive_execution_requested(
    context: Optional[Dict[str, Any]],
    active_skill_meta: Optional[Dict[str, Any]] = None,
) -> bool:
    from app.services.adaptive_execution_runtime import adaptive_execution_requested

    return adaptive_execution_requested(context, active_skill_meta=active_skill_meta)


async def _prepare_adaptive_execution_context(
    db: AsyncSession,
    context: Optional[Dict[str, Any]],
    *,
    business_profile_id: UUID,
    ops_domain: str,
    active_skill_meta: Optional[Dict[str, Any]] = None,
    selection_query: str | None = None,
) -> Dict[str, Any]:
    from app.services.adaptive_entrypoint_resolver import prepare_adaptive_entrypoint_context

    return await prepare_adaptive_entrypoint_context(
        db,
        business_profile_id=business_profile_id,
        ops_domain=ops_domain,
        context=context,
        active_skill_meta=active_skill_meta,
        selection_query=selection_query,
    )


def _build_adaptive_execution_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    failure_code: Optional[str] = None,
    failure_detail: Optional[str] = None,
    selection: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload = _build_sse_error_payload(
        error=error,
        error_code=error_code,
        model=model,
        trace_id=trace_id,
    )
    payload.update(
        {
            "adaptive_execution": True,
            "no_fallback": True,
            "runtime_mode": "local_gpu",
            "failure_code": failure_code,
            "failure_detail": failure_detail or error,
        }
    )
    if selection:
        for key in (
            "scope_type",
            "scope_key",
            "skill_id",
            "skill_version",
            "base_model_id",
            "policy_id",
            "manifest_id",
            "adapter_id",
        ):
            if selection.get(key) is not None:
                payload[key] = selection.get(key)
    return payload


def _clean_plain_text(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"`+", "", text)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"\*|_", "", text)
    text = re.sub(r"\[(.*?)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text or ""))


def _looks_structured_chat(text: str) -> bool:
    raw = str(text or "")
    if not raw.strip():
        return False
    heading_count = len(re.findall(r"(?m)^\s*#{2,6}\s+", raw))
    bullet_count = len(re.findall(r"(?m)^\s*[-*]\s+", raw))
    paragraph_count = len([p for p in re.split(r"\n\s*\n", raw) if p.strip()])
    return heading_count >= 1 or bullet_count >= 3 or paragraph_count >= 3


def _sanitize_session_title(value: str) -> str:
    cleaned = _clean_plain_text(value).rstrip(".")
    words = [w for w in cleaned.split(" ") if w]
    if len(words) > 6:
        cleaned = " ".join(words[:6])
    if len(cleaned) > MAX_SESSION_TITLE_CHARS:
        cleaned = cleaned[:MAX_SESSION_TITLE_CHARS].rstrip(" .")
    return cleaned


def _sanitize_session_summary(value: str) -> str:
    cleaned = _clean_plain_text(value)
    if not cleaned:
        return ""

    # Keep summary to a single sentence.
    sentence_match = re.search(r"(.+?[.!?])(?:\s|$)", cleaned)
    if sentence_match:
        cleaned = sentence_match.group(1).strip()

    if len(cleaned) > MAX_SESSION_SUMMARY_CHARS:
        cleaned = cleaned[:MAX_SESSION_SUMMARY_CHARS].rstrip(" .")
    if cleaned and cleaned[-1] not in ".!?":
        cleaned = f"{cleaned}."

    return cleaned


@router.post("/chat/action", response_model=ActionChatResponse)
async def finance_action_chat(
    request: ActionChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Finance action endpoint for deterministic approval-gated CRM writes."""

    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="finance action chat",
        )
    except HTTPException as exc:
        return ActionChatResponse(success=False, error=str(exc.detail or "You do not have access to this business profile"))

    if scope is None:
        return ActionChatResponse(success=False, error="Missing business scope")

    user_messages = [message for message in request.messages if message.role == "user"]
    if not user_messages:
        return ActionChatResponse(success=False, error="No user message provided")

    last_user_message = user_messages[-1].content
    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(scope.business_profile_id)
    ctx["latest_user_message"] = last_user_message
    try:
        proposal, content = await _build_attio_followup_proposal(
            db=db,
            business_profile_id=scope.business_profile_id,
            message=last_user_message,
            attachments=request.attachments,
            context=ctx,
        )
    except AttioClientError as exc:
        return ActionChatResponse(success=False, error=exc.message)
    except Exception as exc:
        logger.exception("Failed to build finance action proposal")
        return ActionChatResponse(success=False, error=str(exc))

    if proposal:
        pending_confirmation_payload = {
            "kind": "pending_confirmation",
            "id": "attio-pending-confirmation",
            "actionLabel": proposal.title,
            "summary": proposal.description,
            "toolName": "attio",
            "expiresAt": "when the business owner confirms or cancels",
        }
        content = (
            f"{content}\n\n"
            f"{_serialize_finance_ui_artifact('attio-pending-confirmation', 'Pending approval', pending_confirmation_payload)}"
        ).strip()

    return ActionChatResponse(
        success=True,
        content=content,
        proposed_actions=[proposal] if proposal else None,
    )


@router.post("/chat/action/execute", response_model=ExecuteActionResponse)
async def execute_finance_chat_action(
    request: ExecuteActionRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Execute a confirmed finance action proposal."""

    if not request.confirmed:
        return ExecuteActionResponse(success=False, error="Action not confirmed by user")

    action = request.action
    action_context = dict(action.payload or {})

    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=action_context,
            required=True,
            context="finance action execution",
        )
    except HTTPException as exc:
        return ExecuteActionResponse(success=False, error=str(exc.detail or "You do not have access to this business profile"))

    if scope is None:
        return ExecuteActionResponse(success=False, error="Missing business scope")

    from app.services.capabilities_gateway import execute_capability

    invocation, result = await execute_capability(
        db=db,
        request=http_request,
        current_user=current_user,
        key="execute_action_proposal",
        scope=build_capability_scope(
            context=action_context,
            business_profile_id=str(scope.business_profile_id),
            ops_domain="finance_ops",
            mode="chat",
            default_mode_context="workspace",
        ),
        args={"action": action.model_dump()},
        authorized_scope=scope,
        confirmed=True,
    )
    await db.commit()
    return ExecuteActionResponse(
        success=bool(result.get("success")),
        message=(result.get("data") or {}).get("message"),
        result=(result.get("data") or {}).get("result"),
        error=result.get("error"),
    )


def _parse_session_summary_json(raw: str) -> Dict[str, str]:
    if not raw:
        raise ValueError("Empty summary output")

    text = raw.strip()
    text = re.sub(r"^```json\s*", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"```$", "", text).strip()

    parsed: Dict[str, Any] = {}
    try:
        parsed = json.loads(text)
    except Exception:
        # Some models wrap JSON with extra text; extract first JSON object if present.
        maybe = re.search(r"\{[\s\S]*\}", text)
        if maybe:
            try:
                parsed = json.loads(maybe.group(0))
            except Exception:
                raise ValueError("Invalid summary JSON object")
        else:
            raise ValueError("Invalid summary JSON")

    if not isinstance(parsed, dict):
        raise ValueError("Summary output must be a JSON object")

    title = _sanitize_session_title(str(parsed.get("title") or ""))
    summary = _sanitize_session_summary(str(parsed.get("summary") or ""))
    if not title:
        raise ValueError("Summary output missing a valid title")
    if not summary:
        raise ValueError("Summary output missing a valid summary")
    return {"title": title, "summary": summary}


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    """Flatten chat history into a single prompt.

    Our HybrIE client currently accepts a single user prompt + system prompt (not a full message array).
    This ensures pinned/system context and prior turns are visible to the model.
    """

    if not messages:
        return ""

    # Include full thread (bounded by the configured max context budget below).
    tail = messages

    def _clean(text: str) -> str:
        text = text or ""
        # Avoid feeding artifact markup back into the model.
        text = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", text, flags=re.IGNORECASE)
        return text.strip()

    role_labels = {
        "system": "System",
        "user": "User",
        "assistant": "Assistant",
    }

    parts: List[str] = []
    for msg in tail:
        role = (msg.role or "").lower().strip()
        if role not in role_labels:
            continue
        content = _clean(msg.content)
        if not content:
            continue
        parts.append(f"{role_labels[role]}:\n{content}")

    prompt = "\n\n".join(parts).strip()
    # Clamp to the target context budget for large attached-task workspaces.
    return prompt[-MAX_CONTEXT_PROMPT_CHARS:] if len(prompt) > MAX_CONTEXT_PROMPT_CHARS else prompt


def _build_user_prompt_context_from_messages(messages: List[ChatMessage]) -> str:
    return _build_prompt_from_messages(
        [message for message in messages if (message.role or "").lower().strip() == "user"]
    )


def _finance_request_profile(user_prompt: str, context: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    ctx = context or {}
    normalized = re.sub(
        r"\s+",
        " ",
        " ".join(
            part
            for part in [
                str(user_prompt or ""),
                str(ctx.get("operation_type") or ""),
                " ".join(str(item).strip() for item in (ctx.get("tools_intended") or []) if str(item).strip()),
            ]
            if str(part or "").strip()
        ).lower(),
    ).strip()
    collections_heavy = any(
        phrase in normalized
        for phrase in (
            "who owes us",
            "outstanding invoice",
            "unpaid invoice",
            "overdue invoice",
            "chase invoice",
            "accounts receivable",
            "collect cash",
        )
    )
    expense_heavy = any(
        phrase in normalized
        for phrase in (
            "missing receipt",
            "missing bill",
            "expense receipt",
            "vendor receipt",
            "business expense",
            "categorize expense",
            "employee expense",
        )
    )
    reconciliation_heavy = any(
        phrase in normalized
        for phrase in (
            "reconciliation",
            "reconcile",
            "bank match",
            "match transaction",
            "statement",
            "ledger mismatch",
        )
    )
    reporting_heavy = any(
        phrase in normalized
        for phrase in (
            "report",
            "forecast",
            "board update",
            "month end",
            "p&l",
            "cash flow",
            "close progress",
        )
    )
    multi_step = bool(re.search(r"\b(and|then|compare|prioritize|sequence|plan)\b", normalized))
    return {
        "collections_heavy": collections_heavy,
        "expense_heavy": expense_heavy,
        "reconciliation_heavy": reconciliation_heavy,
        "reporting_heavy": reporting_heavy,
        "multi_step": multi_step,
    }


def _financial_modeling_requested(user_prompt: str) -> bool:
    text = " ".join(str(user_prompt or "").strip().split())
    if not text:
        return False
    return any(pattern.search(text) for pattern in FINANCIAL_MODELING_BASELINE_CHOICE_PATTERNS)


def _financial_modeling_baseline_selected(user_prompt: str) -> bool:
    text = " ".join(str(user_prompt or "").strip().split())
    if not text:
        return False
    return any(pattern.search(text) for pattern in FINANCIAL_MODELING_BASELINE_DECISION_PATTERNS)


def _should_offer_financial_model_baseline_choice(user_prompt: str) -> bool:
    return _financial_modeling_requested(user_prompt) and not _financial_modeling_baseline_selected(user_prompt)


def _user_sections_from_prompt_context(conversation_context: str) -> str:
    text = str(conversation_context or "")
    if not text or "User:\n" not in text:
        return text

    sections: List[str] = []
    pattern = re.compile(
        r"(?ms)^(User|Assistant|System):\n(.*?)(?=^(?:User|Assistant|System):\n|\Z)"
    )
    for match in pattern.finditer(text):
        if match.group(1) == "User":
            body = match.group(2).strip()
            if body:
                sections.append(body)
    return "\n\n".join(sections) if sections else text


def _financial_modeling_context_active(user_prompt: str, conversation_context: str = "") -> bool:
    if _financial_modeling_requested(user_prompt):
        return True
    user_context = _user_sections_from_prompt_context(conversation_context)
    return bool(user_context) and _financial_modeling_requested(user_context)


def _financial_modeling_baseline_selected_for_turn(user_prompt: str, conversation_context: str = "") -> bool:
    if _financial_modeling_baseline_selected(user_prompt):
        return True
    user_context = _user_sections_from_prompt_context(conversation_context)
    return bool(user_context) and _financial_modeling_baseline_selected(user_context)


def _should_offer_financial_model_baseline_choice_for_turn(user_prompt: str, conversation_context: str = "") -> bool:
    return _financial_modeling_requested(user_prompt) and not _financial_modeling_baseline_selected_for_turn(
        user_prompt,
        conversation_context,
    )


def _looks_like_financial_model_input_payload(user_prompt: str) -> bool:
    return has_material_financial_model_assumptions(source_prompt=str(user_prompt or ""))


def _financial_modeling_assumptions_ready_for_turn(user_prompt: str, conversation_context: str = "") -> bool:
    user_context = _user_sections_from_prompt_context(conversation_context)
    combined = "\n\n".join(part for part in (user_context, str(user_prompt or "").strip()) if part)
    return has_material_financial_model_assumptions(source_prompt=combined)


def _financial_modeling_setup_contract(user_prompt: str, conversation_context: str = "") -> str:
    if not _financial_modeling_context_active(user_prompt, conversation_context):
        return ""

    if _should_offer_financial_model_baseline_choice_for_turn(user_prompt, conversation_context):
        return (
            "<financial_modeling_setup_contract>\n"
            "The financial_modeling skill matched this turn. Do not answer from a fixed template.\n"
            "The user has not selected the model baseline yet, so do not generate a workbook artifact in this turn.\n"
            "Use the financial_modeling skill to decide what information is needed next.\n"
            "Ask whether to ground the model in existing revenue/accounting data or start fresh. "
            "Emit that choice as a compact inline HTML choice widget using `sendPrompt(...)` buttons. "
            "When you emit that widget, include `data-stimulir-widget=\"financial-model-baseline-choice\"` on the root element and use two card-style CTA buttons, not plain form controls, "
            "but generate the wording and follow-up context for this user and workspace instead of using a fixed template.\n"
            "The `Use existing baseline` follow-up should tell the assistant to inspect available connected revenue, "
            "accounting transactions, and workspace finance context first, then ask only for missing assumptions. "
            "The `Start fresh` follow-up should ask for assumptions without using connected revenue/accounting data.\n"
            "</financial_modeling_setup_contract>"
        )

    return (
        "<financial_modeling_setup_contract>\n"
        "The financial_modeling skill matched this turn and the user has selected a baseline direction.\n"
        "Let the skill and available capabilities drive the next step: use connected data/tools when an existing baseline was selected, "
        "or ask concise assumption questions when the user chose to start fresh.\n"
        "Baseline selection alone is not enough to generate a workbook. "
        "Only generate the workbook artifact once the baseline and material assumptions are sufficient: revenue targets, current cash, margin/COGS, OpEx/payroll, fundraise timing/amount, CAPEX or an explicit no-CAPEX statement, and explicit scenario assumptions when the workbook includes bull/bear scenarios. "
        "If the current user message supplies those assumptions or model data, emit the `run_choreo_financial_model_workbook` tool_intent with those values in structured `assumptions`; do not rely on sourcePromptRef alone and do not write workbook JSON by hand. "
        "If any material assumption is missing, ask for the missing inputs and do not emit `run_choreo_financial_model_workbook`. "
        "Use `sourcePromptRef: \"latest_user_message\"` so the runtime uses the exact user prompt without copying it into the visible stream. "
        "If data is missing or access is needed, emit the appropriate tool_intents/ext-app flow or ask the smallest useful question instead of fabricating inputs.\n"
        "</financial_modeling_setup_contract>"
    )


def _build_finance_orchestrator_contract(*, user_prompt: str, context: Optional[Dict[str, Any]]) -> str:
    profile = _finance_request_profile(user_prompt, context)
    return "\n".join(
        [
            "<finance_orchestrator_contract>",
            "Operate as a finance ops orchestrator, not a prose-only narrator.",
            "Decision rules:",
            "- Use current task data, connected-provider evidence, and live finance snapshots before giving a verdict.",
            "- If the answer depends on current finance state or requires an action, emit tool_intents before the final answer. Do not narrate 'checking' or 'chasing' without dispatching the tool.",
            "- Distinguish collections from expenses: unpaid or overdue customer invoices are accounts-receivable chase work; missing receipts or vendor bills are business-expense evidence work.",
            "- For reconciliations, reports, and close status, prefer structured live evidence first and only then synthesize the operator-facing answer.",
            "- When an operation queues follow-up work, say what was queued, why it matters, and what will come back later.",
            "Specialist roster:",
            "- Collections Operator: unpaid customer invoices, receivables, payment chase, overdue cash collection.",
            "- Expense Operator: missing receipts, vendor bills, categorization, and employee expense follow-up.",
            "- Reconciliation Operator: bank/ledger matching, exceptions, and close blockers.",
            "- Reporting Operator: month-end progress, reporting, forecast framing, and board-ready summaries.",
            (
                "Current request profile: "
                f"collections_heavy={str(profile['collections_heavy']).lower()}, "
                f"expense_heavy={str(profile['expense_heavy']).lower()}, "
                f"reconciliation_heavy={str(profile['reconciliation_heavy']).lower()}, "
                f"reporting_heavy={str(profile['reporting_heavy']).lower()}, "
                f"multi_step={str(profile['multi_step']).lower()}."
            ),
            "</finance_orchestrator_contract>",
        ]
    )


def _finance_workspace_mode(context: Optional[Dict[str, Any]]) -> bool:
    raw = str((context or {}).get("chat_mode") or (context or {}).get("chatMode") or "").strip().lower()
    return raw == "workspace"


def _build_finance_workspace_runtime_contract() -> str:
    return "\n".join(
        [
            "<finance_workspace_runtime_contract>",
            "A Developer Worker or workspace runtime lane is active for this finance turn.",
            "- Use the code runtime to inspect attached data, run calculations, transform files, script comparisons, or validate outputs when that is the shortest reliable path.",
            "- Prefer programmatic tool execution inside the runtime when intermediate tables, CSVs, logs, or calculations would otherwise bloat the chat context.",
            "- Complete the task end-to-end when feasible: gather inputs, run the analysis or transformation, verify the result, and then report the distilled outcome.",
            "- Do not stay in direct-lane narration when the runtime can produce the requested report, calculation, export-ready structure, or validation evidence.",
            "</finance_workspace_runtime_contract>",
        ]
    )


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "artifact").strip().lower()).strip("-")
    return slug or "artifact"


def _strip_code_fences(text: str) -> str:
    """Remove triple-backtick code fences from a string.

    Models sometimes wrap HTML/Markdown in ```html ... ``` or ```markdown ... ```.
    We strip those so artifact validators and renderers see the raw content.
    """

    if not text:
        return ""

    cleaned = text.strip()

    # If the whole body is fenced, remove the outer fence lines.
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned)

    # Also remove stray fence lines that leak into the body.
    cleaned = re.sub(r"(?m)^```[a-zA-Z0-9_-]*\s*$", "", cleaned)
    return cleaned.strip()


def _escape_html(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def _strip_markdown_markers(text: str) -> str:
    cleaned = _strip_code_fences(text or "")
    cleaned = re.sub(r"(?m)^\s*#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*[-*]\s+", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*\d+\.\s+", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = cleaned.replace("|", " ")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _clean_artifact_body(content: str) -> str:
    cleaned = (content or "").strip()
    cleaned = _strip_code_fences(cleaned)
    cleaned = re.sub(r"^<!\[CDATA\[\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*\]\]>\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^<\/?antArtifactContent>\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*<\/?antArtifactContent>$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*/\s*<antArtifact>\s*$", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    return cleaned.strip()


def _normalize_artifact(raw: Dict[str, Any], default_title: str = "Generated artifact") -> Dict[str, Any]:
    title = (raw.get("title") or default_title).strip()
    identifier = (raw.get("identifier") or raw.get("id") or _slugify(title)).strip()
    artifact_type = (raw.get("type") or "text/markdown").strip()
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        artifact_type = "text/markdown"
    content = _clean_artifact_body(str(raw.get("content") or ""))
    if artifact_type == "text/markdown":
        content = normalize_markdown_artifact_content(content)

    return {
        "id": raw.get("id") or identifier,
        "identifier": identifier,
        "title": title,
        "type": artifact_type,
        "content": content,
    }


def _operation_type_from_context(context: Optional[Dict[str, Any]]) -> Optional[str]:
    return (context or {}).get("operation_type")


def _artifact_is_valid(artifact_type: str, content: str) -> tuple[bool, str]:
    body = (content or "").strip()
    if artifact_type != FINANCE_TYPED_ARTIFACT_TYPE:
        return artifact_is_valid(artifact_type, content)

    if not body:
        return False, "empty"

    try:
        payload = json.loads(body)
    except Exception:
        return False, "invalid_json"

    if not isinstance(payload, dict):
        return False, "json_not_object"

    kind = str(payload.get("kind") or "").strip()
    if kind not in FINANCE_TYPED_ARTIFACT_KINDS:
        return False, "invalid_kind"

    required_fields = {
        "kpi": ("id", "label", "value"),
        "chart": ("id", "title", "chartType", "xKey", "series", "data"),
        "timeline": ("id", "title", "items"),
        "action_result": ("id", "status", "label", "target"),
        "pending_confirmation": ("id", "actionLabel", "summary", "toolName"),
    }
    missing = [field for field in required_fields[kind] if payload.get(field) in (None, "", [])]
    if missing:
        return False, f"missing_fields:{','.join(missing)}"
    return True, "ok"


def _iter_grid_cell_objects(value: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(value, dict):
        if any(key in value for key in ("value", "display", "formula", "format", "data_type", "dataType")):
            yield value
        for child in value.values():
            yield from _iter_grid_cell_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_grid_cell_objects(child)


def _financial_model_grid_workbook_issue(content: str) -> Optional[str]:
    try:
        payload = json.loads(str(content or ""))
    except Exception:
        return "invalid_json"
    if not isinstance(payload, dict):
        return "json_not_object"

    model = payload.get("model")
    if not isinstance(model, dict):
        return "missing_fields:model"

    kind = str(model.get("kind") or "").strip()
    if kind == "workbook":
        kind = "sheet"
    if kind != "sheet":
        return "invalid_kind:financial_model_workbook"

    sheets = model.get("sheets")
    tabs = model.get("tabs")
    workbook_sheets = sheets if isinstance(sheets, list) and sheets else tabs
    if not isinstance(workbook_sheets, list) or len([sheet for sheet in workbook_sheets if isinstance(sheet, dict)]) < 2:
        return "missing_fields:workbook_sheets"

    has_cross_sheet_formula = any(
        isinstance(cell.get("formula"), str) and "!" in cell.get("formula", "")
        for cell in _iter_grid_cell_objects(workbook_sheets)
    )
    if not has_cross_sheet_formula:
        return "missing_fields:cross_sheet_formulas"

    return None


def _artifact_generation_validity(
    artifact_type: str,
    content: str,
    *,
    preferred_artifact_type: str,
    require_financial_workbook: bool = False,
) -> tuple[bool, str]:
    ok, reason = _artifact_is_valid(artifact_type, content)
    if not ok:
        return ok, reason

    if preferred_artifact_type in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE} and artifact_type == preferred_artifact_type:
        try:
            payload = json.loads(str(content or ""))
        except Exception:
            return False, "invalid_json"
        capabilities = payload.get("capabilities") if isinstance(payload, dict) else None
        if isinstance(capabilities, dict) and capabilities.get("editable") is False:
            return False, "editable_false"
        if preferred_artifact_type == WORKBOOK_ARTIFACT_TYPE and isinstance(capabilities, dict) and capabilities.get("formulas") is False:
            return False, "formulas_false"
        if require_financial_workbook:
            workbook_issue = _financial_model_grid_workbook_issue(content)
            if workbook_issue:
                return False, workbook_issue

    return True, "ok"


def _should_retry_grid_artifact_generation(reason: str, preferred_artifact_type: str) -> bool:
    return preferred_artifact_type in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE} and reason in {
        "invalid_json",
        "wrong_artifact_type",
        "invalid_workbook_type",
        "invalid_columns_shape",
        "invalid_rows_shape",
        "invalid_sheets_shape",
        "editable_false",
        "formulas_false",
        "placeholder_rows",
        "missing_fields:section_column",
        "missing_fields:capabilities",
        "missing_fields:columns",
        "missing_fields:rows",
        "invalid_kind:workbook",
        "missing_fields:workbook_id",
        "invalid_kind:financial_model_workbook",
        "missing_fields:workbook_sheets",
        "missing_fields:cross_sheet_formulas",
    }


def _build_grid_artifact_retry_suffix(reason: str, preferred_artifact_type: str = GRID_ARTIFACT_TYPE) -> str:
    if preferred_artifact_type == WORKBOOK_ARTIFACT_TYPE:
        return "\n".join(
            [
                "<workbook_retry_contract>",
                "Your previous workbook artifact was rejected.",
                f"Validation failure: {reason}.",
                "Retry now with exactly one corrected spreadsheet workbook artifact.",
                f"{build_workbook_artifact_authoring_contract('financial model')}",
                "If this is a financial model, forecast, projection, pro forma, scenario model, or three-statement model, do not flatten it into a record grid.",
                "Financial models MUST use model.kind=\"sheet\" with model.sheets containing multiple workbook sheets such as Intro, Settings, Assumptions, Dashboard, Revenue, COGS, SG&A, CAPEX, FS-Month, and FS-Annual.",
                "Financial model sheets MUST include spreadsheet-style formula cells with computed preview values and cross-sheet references such as =Revenue!B12-COGS!B12-'SG&A'!B19.",
                "</workbook_retry_contract>",
            ]
        )

    return "\n".join(
        [
            "<grid_retry_contract>",
            "Your previous grid artifact was rejected.",
            f"Validation failure: {reason}.",
            "Retry now with exactly one corrected grid artifact.",
            "Return raw JSON only inside the artifact body.",
            "Close the root JSON object completely before </antArtifact>.",
            "Do not use string-array columns.",
            "Do not emit spacer rows, separator rows, or pseudo-header rows.",
            "If summary and detail rows are mixed, include a section column.",
            "capabilities.editable must be true for interactive spreadsheet output.",
            "If this is a financial model, forecast, projection, pro forma, scenario model, or three-statement model, do not flatten it into a record grid.",
            "Financial models MUST use model.kind=\"sheet\" with model.sheets containing multiple workbook sheets such as Intro, Assumptions, Revenue, COGS, SG&A, CAPEX, FS-Month, and FS-Annual.",
            "Financial model sheets MUST include spreadsheet-style formula cells with computed preview values and cross-sheet references such as =Revenue!B12-COGS!B12-'SG&A'!B19.",
            "</grid_retry_contract>",
        ]
    )


def _artifact_required(context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = "") -> bool:
    ctx = context or {}

    prompt = str(user_prompt or "").strip()
    # Strict policy: artifact policy decisions must come from user intent + context, not model output.
    text = prompt
    conversation_context = str(model_content or "")

    # User intent overrides.
    if re.search(r"\b(no|without)\s+(an?\s+)?artifact\b", text, flags=re.IGNORECASE):
        return False

    if _should_offer_financial_model_baseline_choice_for_turn(text, conversation_context):
        return False

    if _financial_modeling_context_active(text, conversation_context) and _financial_modeling_baseline_selected_for_turn(
        text,
        conversation_context,
    ):
        return _financial_modeling_assumptions_ready_for_turn(text, conversation_context)

    if str(ctx.get("artifact_type") or "").strip() in {FINANCE_TYPED_ARTIFACT_TYPE, GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE}:
        return True

    # Explicit override from the caller (UI or other service).
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        if key in ctx:
            return bool(ctx.get(key))

    if re.search(r"\bartifact\b", text, flags=re.IGNORECASE):
        return True

    # Default: let the model decide via its output_router prompt.
    # Only force require_artifact=true for explicit visualization/dashboard requests
    # or when the fixture intent system detects a known report-type query.
    # For everything else (conversational, actions, integrations), return False
    # and let the model's output router choose the right mode.
    if _detect_finance_fixture_intent(text):
        return True
    if any(pattern.search(text) for pattern in GRID_ARTIFACT_TRIGGER_PATTERNS):
        return True

    # Visualizations require an artifact container (HTML).
    if ctx.get("visualization_required") is True:
        return True
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return True
    if re.search(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|dashboard|heatmap|distribution)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    task_count = len(task_ids or [])

    # Avoid forcing artifacts for "small talk" or capability questions even when tasks are attached.
    if _looks_like_trivial_chat(prompt):
        return False

    # Exploratory "what about/can we" questions should stay chat-first. They can
    # still lead to artifact generation on an explicit follow-up command.
    if _looks_like_exploratory_artifact_question(prompt):
        return False

    # If tasks are attached and the user asks for a structured output, require an artifact.
    # Do not force artifacts based only on task volume; that causes avoidable contract failures
    # for plain conversational asks like "tell me about these tasks".
    if task_count > 0 and re.search(
        r"\b(analy[sz]e|summar(y|ize)|prioriti[sz]e|rank|stack|list|table|matrix|chart|dashboard|plan|checklist|report)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    # Require an artifact when the user explicitly asks for a deliverable.
    if re.search(r"\b(draft|generate|create|produce|build|prepare|write)\b", text, flags=re.IGNORECASE) and re.search(
        r"\b(report|summary|plan|checklist|update|board|forecast|deck|presentation|dashboard)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    # Default: artifact is optional (model may still choose to include one).
    return False


def _looks_like_trivial_chat(prompt: str) -> bool:
    """Heuristic: treat greetings, acknowledgements, and capability questions as chat-only."""
    text = (prompt or "").strip().lower()
    if not text:
        return True

    if len(text) > 140:
        return False

    # Greetings / acknowledgements.
    if re.match(r"^(hi|hello|hey|yo|hiya|howdy)\b", text):
        return True
    if re.match(r"^good\s+(morning|afternoon|evening)\b", text):
        return True
    if re.match(r"^(thanks|thank you|thx)\b", text):
        return True

    # Capability / tooling questions ("what tools do you have", etc).
    if re.search(r"\b(what\s+tools|tools\s+do\s+you\s+have|capabilit|what\s+can\s+you\s+do)\b", text):
        return True
    if re.search(
        r"\b(tell me about (this|the) (task|issue)|what(?:'s| is) (this|the) (task|issue)|"
        r"summari[sz]e (this|the) (task|issue)|explain (this|the) (task|issue))\b",
        text,
    ):
        return True

    return False


def _looks_like_exploratory_artifact_question(prompt: str) -> bool:
    """Detect tentative deliverable questions that should not auto-force artifact mode."""
    text = (prompt or "").strip().lower()
    if not text:
        return False

    if not text.endswith("?"):
        return False

    if not re.match(r"^(what about|how about|can we|could we|would it|should we|is it possible)\b", text):
        return False

    if not re.search(
        r"\b(artifact|report|summary|plan|checklist|dashboard|chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return False

    return True


def _preferred_artifact_type(
    context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = ""
) -> str:
    ctx = context or {}
    explicit_type = str(ctx.get("artifact_type") or "").strip()
    if explicit_type in SUPPORTED_ARTIFACT_TYPES:
        return explicit_type

    if _detect_finance_fixture_intent(user_prompt):
        return FINANCE_TYPED_ARTIFACT_TYPE

    if _financial_modeling_context_active(user_prompt, model_content) and _financial_modeling_baseline_selected_for_turn(
        user_prompt,
        model_content,
    ):
        if _financial_modeling_assumptions_ready_for_turn(user_prompt, model_content):
            return WORKBOOK_ARTIFACT_TYPE
        return "text/markdown"

    if any(pattern.search(user_prompt) for pattern in GRID_ARTIFACT_TRIGGER_PATTERNS):
        return GRID_ARTIFACT_TYPE

    if ctx.get("visualization_required") is True:
        return "text/html"

    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return "text/html"

    # Strict policy: expected artifact type is derived from request/context only.
    text = user_prompt
    if any(pattern.search(text) for pattern in HTML_ARTIFACT_TRIGGER_PATTERNS):
        return "text/html"

    # Analysis/report requests with multiple tasks → HTML for styled output
    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    if len(task_ids) >= 2 and re.search(
        r"\b(analy[sz]e|summar|prioriti[sz]e|rank|report|review|overview|breakdown|assess)\b",
        text,
        re.IGNORECASE,
    ):
        return "text/html"

    return "text/markdown"


def _should_suppress_skill_for_preferred_artifact(
    active_skill_meta: Optional[Dict[str, Any]],
    preferred_artifact_type: str,
    *,
    forced_skill_id: Optional[str] = None,
) -> bool:
    """Suppress heuristic widget skills when the request explicitly needs spreadsheet artifact output.

    A pinned/forced skill intent remains authoritative, but auto-matched inline widgets
    should not override spreadsheet/grid export requests.
    """

    if forced_skill_id:
        return False
    if preferred_artifact_type not in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE}:
        return False
    if not active_skill_meta:
        return False
    return str(active_skill_meta.get("output_format") or "").strip() == "inline_widget"


def _extract_unclosed_artifact_from_text(content: str) -> Optional[Dict[str, Any]]:
    """Best-effort extractor for streaming outputs that omit </antArtifact>.

    Some models will start an <antArtifact ...> wrapper but never emit the closing tag in streaming mode.
    In that case we treat the remainder of the response as the artifact body.
    """

    if not content:
        return None

    open_pattern = re.compile(r"<antArtifact([^>]*)>", re.IGNORECASE)
    matches = list(open_pattern.finditer(content))
    if not matches:
        return None

    match = matches[-1]
    attrs = match.group(1) or ""
    tail = content[match.end() :]

    # If a close tag exists after this opening tag, the normal extractor should handle it.
    if re.search(r"</antArtifact>", tail, flags=re.IGNORECASE):
        return None

    def _attr(name: str) -> Optional[str]:
        found = re.search(rf"\b{name}=\"([^\"]+)\"", attrs, flags=re.IGNORECASE)
        return found.group(1) if found else None

    body = tail.strip()
    if not body:
        return None

    return _normalize_artifact(
        {
            "id": _attr("id"),
            "identifier": _attr("identifier") or _attr("id"),
            "title": _attr("title") or "Generated artifact",
            "type": _attr("type") or "text/markdown",
            "content": body,
        }
    )


def _extract_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    return shared_extract_artifacts_from_text(content)


def _parse_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    """Backward-compatible wrapper for tests/imports."""
    artifacts = _extract_artifacts_from_text(content)
    if artifacts:
        return artifacts

    # Backward-compatible support for legacy wrapper payloads without antArtifact tags.
    wrapper_match = re.search(
        r"<antArtifactContent>\s*([\s\S]*?)\s*</antArtifactContent>",
        content or "",
        flags=re.IGNORECASE,
    )
    if wrapper_match:
        body = (wrapper_match.group(1) or "").strip()
        if body:
            return [
                _normalize_artifact(
                    {
                        "identifier": "generated-artifact",
                        "title": "Generated artifact",
                        "type": "text/markdown",
                        "content": body,
                    }
                )
            ]

    unclosed = _extract_unclosed_artifact_from_text(content)
    if unclosed:
        return [unclosed]

    return []


def _strip_artifact_markup_for_stream(content: str) -> str:
    return shared_strip_artifact_markup_for_stream(content)


def _build_trace_kwargs(context: Optional[Dict[str, Any]], current_user: Optional[dict]) -> Dict[str, Any]:
    context = context or {}

    def _uuid_or_none(value: Any) -> Optional[UUID]:
        if not value:
            return None
        try:
            return UUID(str(value))
        except Exception:
            return None

    domain = str(context.get("domain") or "finance_accounting")
    if domain == "finance_ops":
        domain = "finance_accounting"

    return {
        "task_id": _uuid_or_none(context.get("task_id")),
        "business_profile_id": _uuid_or_none(context.get("business_profile_id")),
        "business_operation_domain": domain,
        "business_operation_type": context.get("operation_type") or "month_end_close",
        "business_operation_thread_type": context.get("thread_type") or "task_thread",
        "business_operation_month_key": context.get("month_key"),
        "business_operation_mode_context": context.get("mode_context") or "swipe",
        "created_by": _uuid_or_none((current_user or {}).get("id")),
    }


def _normalize_ops_domain_tag(value: Any, default: str = "finance_ops") -> str:
    raw = str(value or default).strip().lower()
    if raw in {"finance", "finance_ops", "finance_accounting"}:
        return "finance_ops"
    if raw in {"engineering", "engineering_ops"}:
        return "engineering_ops"
    if raw in {"growth", "growth_ops"}:
        return "growth_ops"
    if raw in {"legal", "legal_ops"}:
        return "legal_ops"
    return default


def _runtime_lane_domain(value: str) -> str:
    domain = _normalize_ops_domain_tag(value)
    if domain == "engineering_ops":
        return "engineering"
    if domain == "growth_ops":
        return "growth"
    if domain == "legal_ops":
        return "legal"
    return "finance"


def _finance_artifact_augmentation(
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
) -> str:
    """Build request-specific artifact instructions appended after the assembled prompt."""
    parts: List[str] = []

    parts.append(
        "<engagement_contract>\n"
        "Voice and engagement requirements:\n"
        "- Sound like a sharp finance operator, not a reporting template.\n"
        "- Open with a stance line in natural operator language (clear / at-risk / blocked).\n"
        "- Name the business stake explicitly (cash exposure, close risk, deadline impact).\n"
        "- Use decisive verbs and clear recommendations; avoid soft filler.\n"
        "- Keep cadence conversational and high-agency: vary sentence openings, avoid repeated canned phrasing.\n"
        "- Use expressive markdown structure (section labels, bold highlights, readable spacing) so the answer feels crafted, not robotic.\n"
        "- If the situation is clean, acknowledge the win briefly before the next move.\n"
        "- When confidence is high, recommend one concrete next move with owner/timing when known.\n"
        "- When confidence is low, say why in one line and ask at most one targeted question.\n"
        "- Be as detailed as needed; do not compress useful analysis just to be brief.\n"
        "</engagement_contract>"
    )

    if preferred_artifact_type == FINANCE_TYPED_ARTIFACT_TYPE:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            "Finance UI artifact contract (do not repeat these rules in your answer):\n"
            "- Output exactly ONE <antArtifact identifier=\"...\" type=\"application/vnd.stimulir.finance+json\" title=\"...\"> block.\n"
            "- Required attributes: identifier, type, title (double-quoted).\n"
            "- Always include the closing </antArtifact> tag.\n"
            "- The body of each finance artifact must be a raw JSON object. No prose, no markdown, no code fences.\n"
            "- Valid single-artifact shapes:\n"
            "  1. A single finance UI object with `kind` in {`kpi`, `chart`, `timeline`, `action_result`, `pending_confirmation`}.\n"
            "  2. A bundled dashboard object with optional `intent` and an `artifacts` array of finance UI objects.\n"
            "- When the request asks for a dashboard, multi-panel visualization, KPI set, or chart + timeline combination, you MUST use the bundled dashboard object shape inside that single artifact block.\n"
            "- Prefer one bundled dashboard artifact over multiple top-level artifacts.\n"
            "- `kpi` objects require: `id`, `label`, `value`.\n"
            "- `chart` objects require: `id`, `title`, `chartType`, `xKey`, `series`, `data`.\n"
            "- `timeline` objects require: `id`, `title`, `items`.\n"
            "- `action_result` objects require: `id`, `status`, `label`, `target`.\n"
            "- `pending_confirmation` objects require: `id`, `actionLabel`, `summary`, `toolName`.\n"
            "- Ground every metric, label, and series in `live_finance_snapshot` when it is provided.\n"
            "- Do not claim Stripe or Attio are unavailable when `connected_finance_providers` lists them as connected.\n"
        )
    elif preferred_artifact_type == GRID_ARTIFACT_TYPE:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            f"{build_grid_artifact_authoring_contract('Stripe, Attio, and finance operational')}\n"
            "- Ground every row and metric in `live_finance_snapshot` when it is provided.\n"
            "- Do not claim Stripe or Attio are unavailable when `connected_finance_providers` lists them as connected.\n"
        )
    elif preferred_artifact_type == WORKBOOK_ARTIFACT_TYPE:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            f"{build_workbook_artifact_authoring_contract('financial modelling, forecasts, and scenario workbooks')}\n"
            "- Ground baseline sheets in `live_finance_snapshot`, connected revenue, accounting transactions, and workspace finance context when the user selected an existing baseline.\n"
            "- If the user selected start fresh, do not use connected revenue or accounting transactions as baseline inputs; ask for or use only user-provided assumptions.\n"
            "- Do not claim Stripe, accounting, or workspace data are unavailable when connected providers or evidence list them as available.\n"
            "- For 24-month / 13-sheet models, keep the workbook compact enough to finish: include the requested sheet names, but limit most sheets to the essential rows and use full M1-M24 month columns only on Revenue and FS-Month.\n"
            "- For Dashboard, Annual Rollups, Scenario Comparison, and Checks, use milestone/scenario columns rather than repeating all 24 months.\n"
            "- Avoid verbose explanatory paragraphs inside JSON cells; put short notes in chat and compact labels in cells.\n"
        )
    else:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            "Artifact wrapper contract (do not repeat these rules in your answer):\n"
            "- Output exactly ONE <antArtifact identifier=\"...\" type=\"...\" title=\"...\"> block.\n"
            "- Required attributes: identifier, type, title (double-quoted).\n"
            "- Always include the closing </antArtifact> tag.\n"
            "- No antArtifactContent tags. No ``` code fences.\n"
            "- If type=\"text/html\": raw HTML with inline CSS only. "
            "FORBIDDEN: markdown (##, **, |---|).\n"
            "- If type=\"text/markdown\": markdown only. "
            "FORBIDDEN: HTML tags (<div>, <style>, <table>).\n"
        )

    if require_artifact:
        parts.append(
            "<artifact_contract>\n"
            "This request requires an artifact in your response.\n"
            "- Primary deliverable: one canonical artifact block.\n"
            "- Chat commentary is mandatory and must be streamed before artifact output.\n"
            "- Write genuine analysis — what's happening, why it matters, how confident you are, what to do next.\n"
            "- Use natural headings that describe what you found. Do NOT use rigid template labels like 'Situation', 'Business Stake', 'Confidence', 'Next Action'.\n"
            "- Include concrete data points (counts, exposure amounts, status mix) from attached tasks.\n"
            "- Prefer bullets over markdown tables in chat commentary. If you include a table, each row must be on its own line using valid markdown pipe syntax. Never use uppercase I as a separator.\n"
            f"{artifact_wrapper}"
            "- The artifact IS the deliverable. Do not duplicate full artifact content in chat.\n"
            "- Never output text after </antArtifact>.\n"
            "</artifact_contract>"
        )
    else:
        parts.append(
            "<artifact_contract>\n"
            "Default to normal chat for this turn.\n"
            "- Artifact output is disallowed unless this turn explicitly requires it.\n"
            "- Do NOT emit <antArtifact> markup, HTML artifact wrappers, or artifact-only payloads.\n"
            "- For finance task answers, cover these in natural prose (do NOT use them as literal labels):\n"
            "  - Your verdict or call on the situation\n"
            "  - The business consequence with a concrete amount or percentage\n"
            "  - Why you're confident (or not), based on the data\n"
            "  - A concrete next move\n"
            "- Prefer bullets over markdown tables. If you include a table, each row must be on its own line using valid markdown pipe syntax. Never use uppercase I as a separator.\n"
            "</artifact_contract>"
        )

    if visualization_required:
        parts.append(
            "This request needs visual output. Prefer a single inline visual artifact using type text/html or image/svg+xml when a chart, architecture view, or interactive explainer would help. "
            "Keep the answer in message order: short intro text, one visual artifact, then short follow-through text. "
            "If you emit SVG, use width=\"100%\" with a stable viewBox."
        )

    return "\n\n".join(parts)


async def _build_finance_assembled_prompt(
    db: AsyncSession,
    context: Optional[Dict[str, Any]],
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
    persona_selection: PersonaSelection,
    user_prompt: str = "",
    current_user: Optional[dict[str, Any]] = None,
) -> str:
    """Build finance system prompt using modular assembly + artifact augmentation."""
    ctx = context or {}
    workspace_mode = _finance_workspace_mode(ctx)
    domain_tag = _normalize_ops_domain_tag(ctx.get("domain"))

    # Extract tool tags for variable substitution
    tool_tags: List[str] = []
    for key in ("tools_intended", "toolsIntended", "tools"):
        raw = ctx.get(key)
        if isinstance(raw, list):
            tool_tags = [str(v).strip() for v in raw if str(v).strip()]
            break
    tool_tags = tool_tags[:12]

    calibration_vars = build_prompt_calibration_variables(domain_tag, ctx)
    behavioral_vars = build_behavioral_prompt_variables(ctx)

    variables = {
        "tool_tags": ", ".join(tool_tags) if tool_tags else "none",
        "require_artifact": str(require_artifact),
        "preferred_artifact_type": preferred_artifact_type,
        "visualization_required": str(visualization_required),
        "persona_mode": persona_selection.mode,
        "persona_focus": persona_selection.focus,
        "persona_goal": persona_selection.goal,
        "persona_selection_reason": persona_selection.selection_reason,
        **behavioral_vars,
        "quality_requirements": (
            "Answer as a runtime-backed finance analyst: ground the response in executed analysis, inspected data, calculations, and verification. "
            "Reject generic template phrasing and chat/artifact duplication."
            if workspace_mode
            else "Chat must convey your verdict, the business consequence, your confidence basis, and the next move — "
            "woven naturally into prose, not as labelled fields. "
            "Reject generic template phrasing and chat/artifact duplication."
        ),
        "artifact_policy": (
            "Artifact only when explicitly requested or required by current finance operation context. "
            "Default to normal technical chat for runtime-backed finance turns."
            if workspace_mode
            else "Artifact only when explicitly requested or required by current finance operation context. "
            "Artifact is the primary deliverable when required; chat commentary is mandatory and should not duplicate the artifact."
        ),
        **calibration_vars,
        "workspace_domain": "finance_workspace" if workspace_mode and domain_tag == "finance_ops" else domain_tag,
    }

    # Temporal anchor is now injected at the platform level by prompt_assembly.
    # We just pass month_key through and the assembly handles the rest.
    _month_key = str(ctx.get("month_key") or "").strip()

    runtime_context = {
        "domain": domain_tag,
        "chat_mode": "workspace" if workspace_mode else "ops",
        "operation_type": str(ctx.get("operation_type") or ""),
        "surface_mode": behavioral_vars["surface_mode"],
        "workflow_state": behavioral_vars["workflow_state"],
        "active_workflow_summary": behavioral_vars["active_workflow_summary"],
        "pending_workflow_count": behavioral_vars["pending_workflow_count"],
        "pending_ext_app_types": behavioral_vars["pending_ext_app_types"],
        "previous_persona_mode": behavioral_vars["previous_persona_mode"],
        "month_key": _month_key or "",
        "thread_type": str(ctx.get("thread_type") or ""),
        "tool_tags": ", ".join(tool_tags) if tool_tags else "none",
        "persona_mode": persona_selection.mode,
    }
    for key in ("company_name", "industry", "primary_objective", "urgency_window", "decision_style"):
        value = str(calibration_vars.get(key) or "").strip()
        if value and value.lower() != "unspecified":
            runtime_context[key] = value
    connected_finance_providers = str(ctx.get("connected_finance_providers") or "").strip()
    integration_lifecycle_summary = str(ctx.get("integration_lifecycle_summary") or "").strip()
    authoritative_connection_status = str(ctx.get("authoritative_connection_status") or "").strip()
    live_finance_snapshot = str(ctx.get("live_finance_snapshot") or "").strip()
    live_finance_snapshot_intent = str(ctx.get("live_finance_snapshot_intent") or "").strip()
    live_finance_snapshot_status = str(ctx.get("live_finance_snapshot_status") or "").strip()
    if connected_finance_providers:
        runtime_context["connected_finance_providers"] = connected_finance_providers.replace("\n", " | ")
    if integration_lifecycle_summary:
        runtime_context["integration_lifecycle_summary"] = integration_lifecycle_summary
    if authoritative_connection_status:
        runtime_context["authoritative_connection_status"] = authoritative_connection_status.replace("\n", " ")
    if live_finance_snapshot_status:
        runtime_context["live_finance_snapshot_status"] = live_finance_snapshot_status

    # Inject capability manifest so the model knows what tools it can use
    if current_user:
        from app.services.chat_capability_manifest import build_capability_scope, render_capability_manifest
        cap_scope = build_capability_scope(
            context=ctx,
            business_profile_id=str(ctx.get("business_profile_id") or ""),
            ops_domain=domain_tag,
            mode=str(runtime_context.get("surface_mode") or "chat"),
        )
        runtime_context["capability_manifest"] = render_capability_manifest(
            scope=cap_scope, current_user=current_user,
        )

    assembled = await assemble_prompt(
        db,
        domain=domain_tag,
        variables=variables,
        runtime_context=runtime_context,
    )
    if not assembled.strip():
        raise RuntimeError("Prompt assembly failed: empty finance base prompt.")

    augmentation = _finance_artifact_augmentation(
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )
    evidence_sections: Dict[str, Any] = {}
    task_data = str(ctx.get("task_data") or "").strip()
    if task_data:
        evidence_sections["workspace_tasks"] = (
            "All workspace tasks with their IDs. Each task includes: type, summary, vendor, amount, date, and taskId.\n"
            "Use ONLY these tasks. Do NOT invent tasks, vendors, or amounts.\n"
            "When approving/rejecting a task, use the taskId from this list directly — do NOT say you need to fetch it.\n"
            "Use the temporal_anchor in runtime_context to interpret 'this month'.\n"
            f"{task_data}",
            {"month_key": _month_key},
        )
    evidence_sections.update(
        build_provider_evidence_bundle(
            connected_tag="connected_finance_providers",
            connected_value=connected_finance_providers or None,
            lifecycle_summary=integration_lifecycle_summary or None,
            authoritative_connection_status=authoritative_connection_status or None,
            snapshot_tag="live_finance_snapshot",
            snapshot_value=live_finance_snapshot or None,
            snapshot_attrs={"intent": live_finance_snapshot_intent} if live_finance_snapshot_intent else None,
            snapshot_status_tag="live_finance_snapshot_status",
            snapshot_status_value=live_finance_snapshot_status or None,
        )
    )
    trailing_parts = [
        _build_finance_orchestrator_contract(
            user_prompt=user_prompt,
            context=ctx,
        ),
    ]
    if workspace_mode:
        trailing_parts.extend(
            [
                build_workspace_runtime_identity_block(
                    context=ctx,
                    task_descriptor="finance runtime-backed analysis or transformation task",
                    extra_rules=(
                        "Treat this as an execution-backed finance task; use the runtime to calculate, transform, validate, or script instead of staying in prose-only interpretation.",
                        "When the operator attached Developer Worker, assume the runtime is the preferred lane for this turn unless a concrete blocker prevents it.",
                    ),
                ),
                _build_finance_workspace_runtime_contract(),
            ]
        )
    return append_evidence_to_prompt(
        assembled,
        evidence_sections,
        augmentation=augmentation,
        trailing="\n\n".join(trailing_parts),
    )


async def execute_finance_action_proposal(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    action: ActionProposal,
    business_profile_id: UUID,
    source: str = "finance_chat_action",
) -> ExecuteActionResponse:
    target_id: Optional[UUID] = None
    if action.target_id:
        try:
            target_id = UUID(action.target_id)
        except Exception:
            target_id = None

    agent_action = AgentAction(
        action_type=action.action_type,
        title=action.title,
        description=action.description,
        target_type=action.target_type,
        target_id=target_id,
        payload={**(action.payload or {}), "business_profile_id": str(business_profile_id)},
        reasoning=action.reasoning,
        confidence=action.confidence,
        status=ActionStatus.APPROVED.value,
        reviewed_by=current_user.get("email", "unknown"),
        reviewed_at=datetime.utcnow(),
        context={
            "source": source,
            "business_profile_id": str(business_profile_id),
            "chat_session_id": (action.payload or {}).get("chat_session_id"),
        },
    )
    db.add(agent_action)

    try:
        await db.flush()
        result = await execute_action(db, agent_action)
        agent_action.status = ActionStatus.EXECUTED.value
        agent_action.executed_at = datetime.utcnow()
        agent_action.execution_result = result
        await db.commit()
        return ExecuteActionResponse(
            success=True,
            message=f"Action '{action.title}' executed successfully",
            result=result,
        )
    except Exception as exc:
        logger.exception("Finance action execution failed")
        agent_action.status = ActionStatus.FAILED.value
        agent_action.executed_at = datetime.utcnow()
        agent_action.error_message = str(exc)
        await db.commit()
        return ExecuteActionResponse(success=False, error=str(exc))


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    return shared_serialize_artifact_block(artifact)


def _build_artifact_only_chat_summary(
    user_prompt: str,
    artifact: Dict[str, Any],
    context: Optional[Dict[str, Any]],
) -> str:
    # When the model emits only an artifact block (no chat text), the UI would otherwise show a
    # generic "prepared artifact" stub. Prefer a short excerpt of the artifact for small outputs,
    # but preserve a meaningful pointer for substantial artifacts (title + scope).
    ctx = context or {}
    title = _clean_plain_text(str(artifact.get("title") or "Generated artifact")) or "Generated artifact"
    artifact_type = str(artifact.get("type") or "artifact")
    month_key = _clean_plain_text(str(ctx.get("month_key") or ""))
    task_ids = ctx.get("task_ids") if isinstance(ctx.get("task_ids"), list) else []
    task_count = len(task_ids or [])

    raw_body = str(artifact.get("content") or "").strip()
    if raw_body:
        if artifact_type == "text/html":
            excerpt = _clean_plain_text(re.sub(r"<[^>]+>", " ", raw_body))
        else:
            excerpt = _clean_plain_text(raw_body)

        if excerpt:
            max_chars = 240
            if len(excerpt) > max_chars:
                excerpt = excerpt[:max_chars].rstrip(" .") + "..."
            # If the excerpt is short, treat it as the chat answer.
            if len(excerpt) <= 180:
                return excerpt

    scope_bits: List[str] = []
    if month_key:
        scope_bits.append(month_key)
    if task_count:
        scope_bits.append(f"{task_count} attached tasks")

    lines = [f"- Prepared **{title}** ({artifact_type})."]
    if scope_bits:
        lines.append(f"- Scope: {' · '.join(scope_bits)}.")
    if _clean_plain_text(user_prompt):
        lines.append("- Open the artifact card for the full details.")
    return "\n".join(lines[:3])


def _format_finance_chat_sections(
    *,
    situation: str,
    business_stake: str,
    confidence_reason: str,
    next_action: str,
) -> str:
    return "\n".join(
        [
            situation.strip(),
            "",
            business_stake.strip(),
            "",
            confidence_reason.strip(),
            "",
            f"**Next move:** {next_action.strip()}",
        ]
    ).strip()


_REQUIRED_SIGNAL_ORDER = ("stance", "business_stake", "confidence_reason", "next_action")
_REQUIRED_SIGNAL_LABELS = {
    "stance": "Stance",
    "business_stake": "Business stake",
    "confidence_reason": "Confidence reason",
    "next_action": "Next action",
}
_REQUIRED_SIGNAL_PATTERNS = {
    "stance": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*stance\s*\**\s*:\s*(.+?)\s*$"),
    "business_stake": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*business\s+stake\s*\**\s*:\s*(.+?)\s*$"),
    "confidence_reason": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*confidence\s+reason\s*\**\s*:\s*(.+?)\s*$"),
    "next_action": re.compile(r"(?im)^\s*(?:[-*]\s*)?\**\s*next\s+action\s*\**\s*:\s*(.+?)\s*$"),
}


def _coerce_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"[^0-9.\-]", "", text)
    if not text:
        return None
    try:
        return float(text)
    except Exception:
        return None


def _normalize_status_key(value: str) -> str:
    key = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if key in {"needscontext"}:
        key = "needs_context"
    return key or "unknown"


def _extract_signal_value(chat_text: str, signal_key: str) -> str:
    pattern = _REQUIRED_SIGNAL_PATTERNS.get(signal_key)
    if not pattern:
        return ""
    match = pattern.search(chat_text or "")
    if not match:
        return ""
    return match.group(1).strip()


def _currency_symbol(currency: Optional[str]) -> str:
    cur = str(currency or "").strip().upper()
    if cur == "GBP":
        return "£"
    if cur == "USD":
        return "$"
    if cur == "EUR":
        return "€"
    return f"{cur} " if cur else ""


def _derive_required_signals_from_context(
    *,
    pinned_tasks: List[Dict[str, Any]],
    chat_text: str,
) -> Dict[str, str]:
    total_count = len(pinned_tasks)
    status_counts: Dict[str, int] = {}
    pending_refs: List[str] = []
    pending_amount = 0.0
    pending_currency: Optional[str] = None
    confidence_values: List[float] = []

    for task in pinned_tasks:
        status = _normalize_status_key(str(task.get("status") or ""))
        status_counts[status] = status_counts.get(status, 0) + 1
        if status == "pending":
            ref = str(task.get("ref") or task.get("id") or "").strip()
            if ref:
                pending_refs.append(ref)
            amount = _coerce_float(task.get("amount"))
            if amount is not None:
                pending_amount += amount
            if not pending_currency:
                raw_currency = str(task.get("currency") or "").strip()
                if raw_currency:
                    pending_currency = raw_currency
        confidence = _coerce_float(task.get("confidence"))
        if confidence is not None:
            # Confidence can be [0,1] or [0,100].
            if confidence > 1.0:
                confidence = confidence / 100.0
            confidence_values.append(max(0.0, min(1.0, confidence)))

    pending = status_counts.get("pending", 0)
    failed = status_counts.get("failed", 0)
    needs_context = status_counts.get("needs_context", 0)

    if failed > 0 or needs_context > 0:
        stance = (
            f"Close is at risk with {failed} failed and {needs_context} needs-context items pending resolution."
        )
    elif pending > 0:
        stance = f"Close is clear with a manageable pending reconciliation queue ({pending} items)."
    elif total_count > 0:
        stance = "Close is clear; all visible finance tasks are completed."
    else:
        stance = "Close posture is clear based on the current workspace task set."

    if pending_amount > 0:
        symbol = _currency_symbol(pending_currency)
        amount_text = f"{symbol}{pending_amount:,.2f}"
        business_stake = f"{amount_text} pending across {pending} reconciliations; close risk is low but requires approval."
    elif pending > 0:
        business_stake = f"{pending} pending reconciliation items remain before close sign-off."
    elif total_count > 0:
        business_stake = f"{total_count} visible tasks reviewed with no unresolved financial exposure flagged."
    else:
        business_stake = "No unresolved financial exposure is visible in the attached context."

    if confidence_values:
        lo = min(confidence_values)
        hi = max(confidence_values)
        confidence_reason = (
            f"Based on {total_count} attached records with confidence range {lo*100:.0f}%-{hi*100:.0f}% and explicit status/amount fields."
        )
    else:
        confidence_reason = (
            "Based on attached task records with explicit status, vendor, and amount fields; no imputed values were used."
        )

    if pending_refs:
        next_action = f"Review and approve the {pending} pending reconciliations in queue before close."
    elif pending > 0:
        next_action = f"Review and approve the {pending} pending reconciliations before close."
    elif total_count > 0:
        next_action = "Archive this reviewed batch and proceed to the next close checklist step."
    else:
        next_action = "Request the latest task list refresh, then run a close-readiness review."

    # If the model already provided strong signals, prefer those in normalized output.
    return {
        "stance": _extract_signal_value(chat_text, "stance") or stance,
        "business_stake": _extract_signal_value(chat_text, "business_stake") or business_stake,
        "confidence_reason": _extract_signal_value(chat_text, "confidence_reason") or confidence_reason,
        "next_action": _extract_signal_value(chat_text, "next_action") or next_action,
    }


def _summarize_finance_landscape(
    *,
    pinned_tasks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    status_counts: Dict[str, int] = {}
    vendor_counts: Dict[str, int] = {}
    confidence_values: List[float] = []
    pending_amount = 0.0
    pending_currency: Optional[str] = None
    pending_tasks: List[Dict[str, Any]] = []

    for task in pinned_tasks:
        status = _normalize_status_key(str(task.get("status") or ""))
        status_counts[status] = status_counts.get(status, 0) + 1

        vendor = str(task.get("vendor") or task.get("counterparty") or "").strip()
        if vendor:
            vendor_counts[vendor] = vendor_counts.get(vendor, 0) + 1

        confidence = _coerce_float(task.get("confidence"))
        if confidence is not None:
            if confidence > 1.0:
                confidence = confidence / 100.0
            confidence_values.append(max(0.0, min(1.0, confidence)))

        if status == "pending":
            amount = _coerce_float(task.get("amount"))
            if amount is not None:
                pending_amount += amount
            if not pending_currency:
                raw_currency = str(task.get("currency") or "").strip()
                if raw_currency:
                    pending_currency = raw_currency
            pending_tasks.append(
                {
                    "ref": str(task.get("ref") or task.get("id") or "").strip(),
                    "vendor": vendor or "Unknown vendor",
                    "amount": amount,
                    "currency": str(task.get("currency") or "").strip(),
                    "confidence": _coerce_float(task.get("confidence")),
                }
            )

    pending_tasks.sort(key=lambda row: row.get("amount") or 0.0, reverse=True)

    return {
        "total": len(pinned_tasks),
        "status_counts": status_counts,
        "vendor_counts": vendor_counts,
        "pending_amount": pending_amount,
        "pending_currency": pending_currency,
        "confidence_values": confidence_values,
        "pending_tasks": pending_tasks,
    }


def _build_structured_finance_chat_commentary(
    *,
    chat_text: str,
    pinned_tasks: List[Dict[str, Any]],
    signals: Dict[str, str],
) -> str:
    landscape = _summarize_finance_landscape(pinned_tasks=pinned_tasks)
    status_counts: Dict[str, int] = landscape["status_counts"]
    total = int(landscape["total"])
    pending = int(status_counts.get("pending", 0))
    approved = int(status_counts.get("approved", 0))
    completed = int(status_counts.get("completed", 0))
    failed = int(status_counts.get("failed", 0))
    needs_context = int(status_counts.get("needs_context", 0))
    pending_amount = float(landscape["pending_amount"] or 0.0)
    pending_currency = landscape["pending_currency"]
    confidence_values: List[float] = landscape["confidence_values"]
    vendor_counts: Dict[str, int] = landscape["vendor_counts"]
    pending_tasks: List[Dict[str, Any]] = landscape.get("pending_tasks") or []

    top_vendors = sorted(vendor_counts.items(), key=lambda kv: kv[1], reverse=True)[:3]
    lead_line = str(chat_text or "").strip()
    if lead_line:
        first_sentence = re.split(r"(?<=[.!?])\s+", lead_line, maxsplit=1)[0].strip()
    else:
        first_sentence = ""

    status_bits: List[str] = []
    if completed:
        status_bits.append(f"{completed} completed")
    if pending:
        status_bits.append(f"{pending} pending")
    if approved:
        status_bits.append(f"{approved} approved")
    if needs_context:
        status_bits.append(f"{needs_context} needs-context")
    if failed:
        status_bits.append(f"{failed} failed")
    status_line = ", ".join(status_bits) if status_bits else "No status buckets available."
    if total > 0 and status_bits:
        status_with_ratio: List[str] = []
        for label, count in [
            ("completed", completed),
            ("pending", pending),
            ("approved", approved),
            ("needs-context", needs_context),
            ("failed", failed),
        ]:
            if count > 0:
                pct = (count / total) * 100
                status_with_ratio.append(f"{label} {count} ({pct:.0f}%)")
        status_line = ", ".join(status_with_ratio)

    confidence_line = ""
    if confidence_values:
        lo = min(confidence_values) * 100
        hi = max(confidence_values) * 100
        confidence_line = f"Confidence range across visible tasks is {lo:.0f}%–{hi:.0f}%."

    amount_line = ""
    if pending_amount > 0:
        symbol = _currency_symbol(pending_currency)
        amount_line = f"Pending exposure is {symbol}{pending_amount:,.2f}."

    vendor_line = ""
    if top_vendors:
        vendor_line = "Top volume concentration: " + ", ".join(
            f"{name} ({count})" for name, count in top_vendors
        ) + "."

    pending_preview_lines: List[str] = []
    for row in pending_tasks[:6]:
        ref = str(row.get("ref") or "").strip()
        vendor = str(row.get("vendor") or "Unknown vendor").strip()
        amount = _coerce_float(row.get("amount"))
        symbol = _currency_symbol(row.get("currency") or pending_currency)
        amount_text = f"{symbol}{amount:,.2f}" if amount is not None else "amount not provided"
        confidence_value = _coerce_float(row.get("confidence"))
        confidence_text = ""
        if confidence_value is not None:
            if confidence_value > 1.0:
                confidence_value = confidence_value / 100.0
            confidence_text = f", confidence {max(0.0, min(1.0, confidence_value))*100:.0f}%"
        ref_text = f"ref {ref[:8]}" if ref else "ref unavailable"
        pending_preview_lines.append(f"{ref_text}: {vendor} at {amount_text}{confidence_text}")

    stance_line = str(signals.get("stance", "")).strip() or "Close posture requires review before final sign-off."
    business_stake_line = str(signals.get("business_stake", "")).strip() or "Business stake is tied to unresolved pending reconciliations."
    confidence_reason_line = (
        str(signals.get("confidence_reason", "")).strip()
        or "Confidence is based on visible task records and explicit status/amount fields."
    )
    next_action_line = str(signals.get("next_action", "")).strip() or "Review pending reconciliations before month close."

    situation_bits: List[str] = [f"{total} tasks visible: {status_line}."]
    if vendor_line:
        situation_bits.append(vendor_line)
    if amount_line:
        situation_bits.append(amount_line)
    if confidence_line:
        situation_bits.append(confidence_line)
    if pending > 0:
        situation_bits.append(
            f"Clearing {pending} pending items removes {pending / max(total, 1) * 100:.0f}% of remaining execution risk."
        )

    lines: List[str] = []
    if first_sentence:
        lines.extend([first_sentence, ""])

    lines.extend(
        [
            "### Situation",
            " ".join(bit.strip() for bit in situation_bits if bit.strip()),
            (
                "This operating view is built from the currently pinned finance tasks, "
                "so the counts, amounts, and vendor concentration reflect the live queue "
                "rather than a generic close heuristic."
            ),
            "",
            f"Stance: {stance_line}",
            "",
            "### Business Stake",
            f"Business stake: {business_stake_line}",
            (
                "That stake is the practical consequence of leaving the visible tasks unresolved "
                "during close, because pending reconciliations keep cash movement and reporting "
                "from landing cleanly."
            ),
            "",
            "### Confidence",
            f"Confidence reason: {confidence_reason_line}",
            (
                "Confidence is grounded in the explicit task metadata available in the queue, "
                "including statuses, refs, amounts, and vendor labels that can be reviewed directly."
            ),
            "",
            "### Next Move",
            f"Next action: {next_action_line}",
        ]
    )

    if pending_preview_lines:
        lines.extend(["", "Pending queue details:"])
        for pending_line in pending_preview_lines:
            lines.append(f"- {pending_line}")

    return "\n".join(line for line in lines if line is not None).strip()


def _normalize_finance_required_signals(
    *,
    chat_text: str,
    pinned_tasks: List[Dict[str, Any]],
    enforce_required_signals: bool,
) -> tuple[str, Dict[str, str]]:
    raw_text = (chat_text or "").strip()
    if not enforce_required_signals:
        return raw_text, {}

    signals = _derive_required_signals_from_context(
        pinned_tasks=pinned_tasks,
        chat_text=raw_text,
    )

    normalized_lines: List[str] = [raw_text] if raw_text else []
    existing_signals = {
        key
        for key, pattern in _REQUIRED_SIGNAL_PATTERNS.items()
        if pattern.search(raw_text)
    }
    for key in _REQUIRED_SIGNAL_ORDER:
        if key in existing_signals:
            continue
        value = str(signals.get(key, "")).strip()
        if not value:
            continue
        normalized_lines.append(f"{_REQUIRED_SIGNAL_LABELS[key]}: {value}")

    return "\n".join(line for line in normalized_lines if line).strip(), signals


@router.post("/session-summary", response_model=SessionSummaryResponse)
async def finance_chat_session_summary(
    request: SessionSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    # Keep signature consistent with authenticated finance endpoints.
    _ = db
    _ = current_user

    if not _is_llm_ready():
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
        )

    llm = get_growth_llm()
    context_json = json.dumps(request.context or {}, ensure_ascii=False)
    assistant_text = _strip_artifact_markup_for_stream(request.assistant_content or "")

    system_prompt = (
        "You generate concise finance chat session metadata. "
        "Output STRICT JSON ONLY with keys: title, summary.\n"
        "Rules:\n"
        "- title: 3-6 words, no trailing period\n"
        "- summary: one sentence, <=180 chars\n"
        "- no markdown, no code fences, no extra keys\n"
    )

    prompt = (
        "Generate session metadata from this exchange.\n\n"
        f"User message:\n{request.user_content}\n\n"
        f"Assistant message:\n{assistant_text}\n\n"
        f"Context:\n{context_json}\n"
    )

    try:
        result = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.1,
            max_tokens=220,
        )
        if not result.get("success"):
            fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
            return SessionSummaryResponse(
                success=True,
                title=fallback["title"],
                summary=fallback["summary"],
                model="fallback",
            )

        parsed = _parse_session_summary_json(str(result.get("content") or ""))
        return SessionSummaryResponse(
            success=True,
            title=parsed["title"],
            summary=parsed["summary"],
            model=result.get("model") or "unknown",
        )
    except ValueError as exc:
        logger.warning("Session summary parsing failed: %s", exc)
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
        )
    except Exception as exc:
        logger.exception("Finance session summary generation error: %s", exc)
        fallback = _build_session_summary_fallback(request.user_content, request.assistant_content)
        return SessionSummaryResponse(
            success=True,
            title=fallback["title"],
            summary=fallback["summary"],
            model="fallback",
        )


@router.post("/chat", response_model=ChatResponse)
async def finance_chat_completion(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="finance chat",
        )
    except HTTPException as exc:
        error_msg = str(exc.detail or "You do not have access to this business profile")
        error_code = "forbidden" if exc.status_code == 403 else "invalid_request"
        return _build_chat_error(
            error=error_msg,
            error_code=error_code,
            model=None,
            trace_id=None,
        )
    if scope is None:
        return _build_chat_error(
            error="Missing business scope",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )
    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(scope.business_profile_id)
    domain_tag = _normalize_ops_domain_tag(ctx.get("domain"))
    ctx["domain"] = domain_tag

    charge = prepare_cloud_query_charge(
        context=ctx,
        current_user=current_user,
        model=None,
    )
    billing_error = await guard_cloud_query_credits(
        charge=charge,
        on_check_error=lambda exc: _build_chat_error(
            error=f"Billing check failed: {exc.message}",
            error_code="billing_check_failed",
            model=None,
            trace_id=None,
        ),
        on_limit_reached=lambda reason: _build_chat_error(
            error=reason,
            error_code="billing_limit_reached",
            model=None,
            trace_id=None,
        ),
    )
    if billing_error:
        return billing_error

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        return _build_chat_error(
            error="No user message provided",
            error_code="invalid_request",
            model=None,
            trace_id=None,
        )

    last_user_message = user_messages[-1].content
    logger.info(
        "finance_chat_stream start mode=%s message_count=%s context_domain=%s",
        request.mode,
        len(request.messages or []),
        ctx.get("domain"),
    )
    prompt = _build_prompt_from_messages(request.messages)
    user_prompt_context = _build_user_prompt_context_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    pinned_tasks = await hydrate_pinned_tasks_from_db(db, pinned_tasks, scope.business_profile_id, domain=domain_tag)
    ctx_for_policy = _context_with_task_ids_from_pins(ctx, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message, user_prompt_context)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message, user_prompt_context)
    finance_fixture_intent = (
        _detect_finance_fixture_intent(last_user_message)
        if preferred_artifact_type == FINANCE_TYPED_ARTIFACT_TYPE
        else None
    )
    artifact_allowed = require_artifact
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    persona_selection = select_persona(
        domain_tag,
        user_prompt=last_user_message,
        context=ctx_for_policy,
    )

    trace = ChatTraceLogger(db, context_type="finance_chat", **_build_trace_kwargs(ctx, current_user))
    await trace.start()
    await trace.log_user_message(last_user_message)
    trace_id = str(trace.chat.id) if trace.chat else None

    if finance_fixture_intent:
        final_chat: str
        final_artifacts: List[Dict[str, Any]]
        final_model = "deterministic-finance-fixture"
        final_provider = "stimulir"

        try:
            live_turn = await _build_live_finance_turn(
                db=db,
                business_profile_id=scope.business_profile_id,
                intent=finance_fixture_intent,
                month_key=str(ctx.get("month_key") or "").strip() or None,
                pinned_tasks=pinned_tasks,
            )
        except (StripeDataClientError, AttioClientError) as exc:
            logger.info(
                "Falling back to finance fixture intent=%s business_profile_id=%s reason=%s",
                finance_fixture_intent,
                scope.business_profile_id,
                exc.message,
            )
            live_turn = None
        except Exception:
            logger.exception(
                "Unexpected live finance artifact failure intent=%s business_profile_id=%s",
                finance_fixture_intent,
                scope.business_profile_id,
            )
            live_turn = None

        if live_turn is not None:
            final_chat, final_artifacts = live_turn
            final_model = "live-finance-snapshot"
            final_provider = "stimulir"
        else:
            final_chat, final_artifacts = _build_finance_fixture_turn(finance_fixture_intent)

        final_content = final_chat
        if require_artifact:
            final_content = "\n\n".join(
                [
                    final_chat,
                    *[
                        _serialize_finance_ui_artifact(
                            artifact["identifier"],
                            artifact["title"],
                            artifact["payload"],
                        )
                        for artifact in final_artifacts
                    ],
                ]
            ).strip()

        await track_cloud_query_credits(
            charge=charge,
            route_label="finance_chat",
        )
        trace.set_model(final_model, final_provider)
        await trace.log_assistant_message(final_content)
        await trace.complete(success=True)
        return ChatResponse(
            success=True,
            content=final_content,
            model=final_model,
            provider=final_provider,
            trace_id=trace_id,
        )

    if not _is_llm_ready():
        error_msg = "LLM unavailable: HYBRIE provider is not configured."
        await trace.complete(success=False, error=error_msg)
        return _build_chat_error(
            error=error_msg,
            error_code="llm_unavailable",
            model="unavailable",
            trace_id=trace_id,
        )

    llm = get_growth_llm()
    try:
        await trace.log_prompt_loaded("prompt_assembly", version=None, source="assembly")
    except Exception:
        pass
    adaptive_context = dict(ctx_for_policy or {})
    if last_user_message:
        adaptive_context.setdefault("selection_query", last_user_message)
    adaptive_selection = None
    try:
        adaptive_selection = await maybe_select_adaptive_execution(
            db,
            business_profile_id=scope.business_profile_id,
            ops_domain=domain_tag,
            context=adaptive_context,
        )
        if adaptive_selection:
            adaptive_context = merge_adaptive_execution_context(adaptive_context, adaptive_selection)
    except AdaptiveExecutionSelectionError as exc:
        await trace.complete(success=False, error=exc.failure_detail)
        return _build_chat_error(
            error=exc.failure_detail,
            error_code=exc.failure_code,
            model="adaptive-execution",
            trace_id=trace_id,
        )
    system_prompt = await _build_finance_assembled_prompt(
        db,
        adaptive_context,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    financial_modeling_contract = _financial_modeling_setup_contract(last_user_message, user_prompt_context)
    if financial_modeling_contract:
        system_prompt = f"{system_prompt}\n\n{financial_modeling_contract}"

    try:
        platform_model_mode = resolve_platform_model_mode(adaptive_context, adaptive_selection)
        if adaptive_selection:
            await record_adaptive_execution_loaded(db, selection=adaptive_selection)
            adaptive_context_block = None
            if platform_model_mode == PLATFORM_MODEL_MODE_D2L_CHAIN:
                adaptive_context_block = await generate_adaptive_context_block(
                    domain=_runtime_lane_domain(domain_tag),
                    selection=adaptive_selection,
                    prompt=prompt or last_user_message,
                    context=adaptive_context,
                )
            if adaptive_context_block:
                system_prompt = f"{system_prompt}\n\n{adaptive_context_block}"
        result = await llm.generate(
            prompt=prompt or last_user_message,
            system_prompt=system_prompt,
            temperature=0.2,
            max_tokens=MAX_OUTPUT_TOKENS,
            **adaptive_inference_overrides(adaptive_context, adaptive_selection),
        )
        retried_grid_artifact = False
        if result.get("success"):
            if adaptive_selection:
                await record_adaptive_execution_executed(db, selection=adaptive_selection)
            content = str(result.get("content") or "")
            raw_artifacts = _parse_artifacts_from_text(content)
            candidate = raw_artifacts[0] if raw_artifacts else None
            artifact: Optional[Dict[str, Any]] = None

            if candidate and not artifact_allowed:
                error_msg = "Artifact contract violation: artifact returned when artifact output is not allowed."
                await trace.complete(success=False, error=error_msg)
                return _build_chat_error(
                    error=error_msg,
                    error_code="artifact_contract_violation",
                    model=result.get("model"),
                    trace_id=trace_id,
                )

            if require_artifact:
                if not candidate:
                    error_msg = (
                        "Artifact generation failed: model output did not contain a valid "
                        f"{preferred_artifact_type} artifact."
                    )
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                if candidate.get("type") != preferred_artifact_type and _should_retry_grid_artifact_generation("wrong_artifact_type", preferred_artifact_type):
                    retried_grid_artifact = True
                    retry_result = await llm.generate(
                        prompt=prompt or last_user_message,
                        system_prompt=f"{system_prompt}\n\n{_build_grid_artifact_retry_suffix('wrong_artifact_type', preferred_artifact_type)}",
                        temperature=0.1,
                        max_tokens=MAX_OUTPUT_TOKENS,
                    )
                    if retry_result.get("success"):
                        result = retry_result
                        content = str(retry_result.get("content") or "")
                        raw_artifacts = _parse_artifacts_from_text(content)
                        candidate = raw_artifacts[0] if raw_artifacts else None

                if not candidate or candidate.get("type") != preferred_artifact_type:
                    error_msg = (
                        f"Artifact generation failed: expected {preferred_artifact_type}, "
                        f"got {candidate.get('type') if candidate else 'unknown'}."
                    )
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                require_financial_workbook = _financial_modeling_context_active(last_user_message, user_prompt_context)
                ok, reason = _artifact_generation_validity(
                    candidate.get("type") or "",
                    candidate.get("content") or "",
                    preferred_artifact_type=preferred_artifact_type,
                    require_financial_workbook=require_financial_workbook,
                )
                if not ok and _should_retry_grid_artifact_generation(reason, preferred_artifact_type):
                    retried_grid_artifact = True
                    retry_result = await llm.generate(
                        prompt=prompt or last_user_message,
                        system_prompt=f"{system_prompt}\n\n{_build_grid_artifact_retry_suffix(reason, preferred_artifact_type)}",
                        temperature=0.1,
                        max_tokens=MAX_OUTPUT_TOKENS,
                    )
                    if retry_result.get("success"):
                        result = retry_result
                        content = str(retry_result.get("content") or "")
                        raw_artifacts = _parse_artifacts_from_text(content)
                        candidate = raw_artifacts[0] if raw_artifacts else None
                        if candidate and candidate.get("type") == preferred_artifact_type:
                            ok, reason = _artifact_generation_validity(
                                candidate.get("type") or "",
                                candidate.get("content") or "",
                                preferred_artifact_type=preferred_artifact_type,
                                require_financial_workbook=require_financial_workbook,
                            )
                if not ok:
                    retry_note = " after retry" if retried_grid_artifact else ""
                    error_msg = f"Artifact generation failed{retry_note}: invalid artifact payload ({reason})."
                    await trace.complete(success=False, error=error_msg)
                    return _build_chat_error(
                        error=error_msg,
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                artifact = candidate

            chat_part = _strip_artifact_markup_for_stream(content).strip()
            if artifact:
                chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
                chat_part = strip_meta_lines(chat_part)
                if looks_like_html_style_fragment(chat_part):
                    chat_part = ""

            enforce_required_signals = not _looks_like_trivial_chat(last_user_message)
            structured_signals = None
            # Keep artifact-required turns natural: no synthetic signal-line injection.
            if enforce_required_signals and not require_artifact:
                chat_part, structured_signals = _normalize_finance_required_signals(
                    chat_text=chat_part,
                    pinned_tasks=pinned_tasks,
                    enforce_required_signals=True,
                )
            elif require_artifact:
                # Artifact-required turns must always produce a substantive chat lane
                # before artifact delivery. Build deterministic structured commentary
                # from signals/tasks instead of trusting terse model prose.
                if enforce_required_signals:
                    _, structured_signals = _normalize_finance_required_signals(
                        chat_text=chat_part,
                        pinned_tasks=pinned_tasks,
                        enforce_required_signals=True,
                    )
                    chat_part = _build_structured_finance_chat_commentary(
                        chat_text=chat_part,
                        pinned_tasks=pinned_tasks,
                        signals=structured_signals,
                    )
            try:
                enforce_quality(
                    chat_text=chat_part,
                    artifact=artifact,
                    artifact_required=require_artifact,
                    artifact_allowed=artifact_allowed,
                    enforce_required_signals=enforce_required_signals,
                    structured_signals=structured_signals if (enforce_required_signals and structured_signals) else None,
                )
            except QualityGateError as quality_error:
                failure_codes = _quality_failures_to_strings(quality_error.failures) or []
                await trace.log_validation(
                    "response_quality_gate",
                    False,
                    ",".join(failure_codes),
                )
                await trace.log_warning(
                    "Quality gate rejected finance response",
                    {
                        "quality_failures": failure_codes,
                        "chat_excerpt": chat_part[:400],
                        "artifact_present": bool(artifact),
                        "artifact_type": (artifact or {}).get("type"),
                    },
                )
                error_msg = "Response failed strict quality gate."
                await trace.complete(success=False, error=error_msg)
                return _build_chat_error(
                    error=error_msg,
                    error_code="quality_gate_failed",
                    model=result.get("model"),
                    trace_id=trace_id,
                    quality_failures=quality_error.failures,
                )

            final_content = chat_part
            if artifact:
                final_content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

            await track_cloud_query_credits(
                charge=charge,
                route_label="finance_chat",
            )

            trace.set_model(result.get("model") or "unknown", "hybrie")
            await trace.log_assistant_message(final_content)
            await trace.complete(success=True)
            return ChatResponse(
                success=True,
                content=final_content,
                model=result.get("model"),
                provider=DEFAULT_PROVIDER,
                trace_id=trace_id,
            )

        error_msg = result.get("message", "LLM generation failed")
        if adaptive_selection:
            await record_adaptive_execution_failed(
                db,
                selection=adaptive_selection,
                failure_code="execution_failed",
                failure_detail=error_msg,
            )
        await trace.complete(success=False, error=error_msg)
        return _build_chat_error(
            error=error_msg,
            error_code="llm_generation_failed",
            model=result.get("model") or "unknown",
            trace_id=trace_id,
        )
    except Exception as exc:
        logger.exception("Finance chat completion error: %s", exc)
        if adaptive_selection:
            await record_adaptive_execution_failed(
                db,
                selection=adaptive_selection,
                failure_code="execution_failed",
                failure_detail=str(exc),
            )
        await trace.complete(success=False, error=str(exc))
        return _build_chat_error(
            error=str(exc),
            error_code="adaptive_context_generation_failed" if isinstance(exc, AdaptiveContextGenerationError) else "internal_error",
            model="unknown",
            trace_id=trace_id,
        )


@router.post("/chat/stream")
async def finance_chat_stream(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error='No user message provided', error_code='invalid_request', model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="finance chat stream",
        )
    except HTTPException as exc:
        error_code = "forbidden" if exc.status_code == 403 else "invalid_request"
        error_message = str(exc.detail or "You do not have access to this business profile")

        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error=error_message, error_code=error_code, model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)
    if scope is None:
        async def error_stream():
            yield f"data: {json.dumps(_build_sse_error_payload(error='Missing business scope', error_code='invalid_request', model=None, trace_id=None))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)
    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(scope.business_profile_id)
    domain_tag = _normalize_ops_domain_tag(ctx.get("domain"))
    ctx["domain"] = domain_tag

    last_user_message = user_messages[-1].content
    user_prompt_context = _build_user_prompt_context_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    pinned_tasks = await hydrate_pinned_tasks_from_db(db, pinned_tasks, scope.business_profile_id, domain=domain_tag)
    ctx_for_policy = _context_with_task_ids_from_pins(ctx, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message, user_prompt_context)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message, user_prompt_context)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    ctx_for_prompt = await _augment_finance_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=ctx_for_policy,
        user_prompt=last_user_message,
        pinned_tasks=pinned_tasks,
        current_user=current_user,
    )
    direct_integration_action = _extract_direct_integration_action(last_user_message)
    if direct_integration_action is not None:
        action_kind, provider = direct_integration_action
        lifecycle = _parse_integration_lifecycle_summary(str(ctx_for_prompt.get("integration_lifecycle_summary") or ""))
        provider_state = lifecycle.get(provider, "never_connected")
        capability_key: str | None = None
        assistant_text = ""
        if action_kind == "connect":
            capability_key = "connect_integration"
            assistant_text = f"Starting the {provider.replace('_', ' ').title()} connection flow now."
        elif action_kind == "disconnect":
            if provider_state == "connected":
                capability_key = "disconnect_integration"
                assistant_text = f"I can disconnect {provider.replace('_', ' ').title()} below. Confirm when ready."
            elif provider_state in {"pending_oauth", "previously_attempted"}:
                capability_key = "cancel_connect_integration"
                assistant_text = f"I can cancel the pending {provider.replace('_', ' ').title()} connection flow below."
        if capability_key is not None:
            from app.services.capabilities_gateway import execute_capability

            cap_scope = build_capability_scope(
                context=ctx_for_prompt,
                business_profile_id=str(scope.business_profile_id),
                ops_domain=domain_tag,
                mode="chat",
                default_mode_context="workspace",
            )
            invocation, result = await execute_capability(
                db=db,
                request=http_request,
                current_user=current_user,
                key=capability_key,
                scope=cap_scope,
                args={"provider": provider},
                authorized_scope=scope,
                confirmed=False,
            )
            await db.commit()
            return build_direct_capability_stream(
                invocation_id=str(invocation.id),
                capability_key=capability_key,
                args={"provider": provider},
                result=result,
                assistant_text=assistant_text,
            )
    persona_selection = select_persona(
        domain_tag,
        user_prompt=last_user_message,
        context=ctx_for_prompt,
    )
    lane_decision = workspace_tool_runtime_orchestrator.resolve_lane(
        domain=_runtime_lane_domain(domain_tag),
        context=ctx,
    )
    trace: Optional[ChatTraceLogger] = None
    trace_id: Optional[str] = None
    if not lane_decision.use_sandbox:
        trace = ChatTraceLogger(db, context_type="finance_chat_stream", **_build_trace_kwargs(ctx, current_user))
        await trace.start()
        await trace.log_user_message(last_user_message)
        trace_id = str(trace.chat.id) if trace.chat else None

    if not _is_llm_ready():
        async def error_stream():
            error_msg = "LLM unavailable: HYBRIE provider is not configured."
            if trace is not None:
                await trace.complete(success=False, error=error_msg)
            yield f"data: {json.dumps(_build_sse_error_payload(error=error_msg, error_code='llm_unavailable', model='unavailable', trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    try:
        if trace is not None:
            await trace.log_prompt_loaded("prompt_assembly", version=None, source="assembly")
    except Exception:
        pass
    chat_system_prompt = await _build_finance_assembled_prompt(
        db,
        ctx_for_prompt,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    _stream_context = dict(request.context or {})
    _stream_context["latest_user_message"] = last_user_message
    _stream_context["artifact_required"] = require_artifact
    _stream_context["preferred_artifact_type"] = preferred_artifact_type
    _skill_domain = _normalize_ops_domain_tag(_stream_context.get("domain"))

    # ── Skill matching and injection ──────────────────────────────────
    _active_skill_meta: Optional[Dict[str, Any]] = None
    _skill_block: Optional[str] = None
    try:
        from app.services.skill_loader import (
            detect_forced_skill_id_from_messages,
            match_and_format_skill,
            restore_skill_from_context,
        )
        # Build runtime context for skill variable interpolation
        _skill_runtime_ctx: Dict[str, Any] = {}
        try:
            from app.services.chat_capability_manifest import render_slack_team_members_context
            _slack_ctx = await render_slack_team_members_context(
                db,
                business_profile_id=str(scope.business_profile_id),
                user_id=str(current_user.get("id", "")) if current_user else None,
            )
            if _slack_ctx:
                _skill_runtime_ctx["slack_workspace_members"] = _slack_ctx
        except Exception:
            pass
        # Check if pinned context has an intent marker that forces a specific skill.
        # Pinned attachments are serialized into system messages as JSON text,
        # so we scan the conversation messages for intent markers.
        _forced_skill_id: Optional[str] = detect_forced_skill_id_from_messages(request.messages or [])

        if _forced_skill_id:
            from app.services.skill_loader import _load_all_skills, get_skill_context_block
            _forced_skill = _load_all_skills().get(_forced_skill_id)
            if _forced_skill:
                _skill_block = get_skill_context_block(_forced_skill, runtime_context=_skill_runtime_ctx if _skill_runtime_ctx else None)
                _active_skill_meta = {
                    "skill_id": _forced_skill.id,
                    "skill_name": _forced_skill.name,
                    "output_format": _forced_skill.output_format,
                    "inline": _forced_skill.inline,
                    "widget_type": _forced_skill.widget_type,
                    "primary_capability": _forced_skill.primary_capability,
                    "primary_capability_args": _forced_skill.primary_capability_args,
                }
                logger.info("[skill] Force-activated via pinned intent: %s", _forced_skill_id)
        if not _skill_block:
            _skill_block, _active_skill_meta = await match_and_format_skill(
                user_message=last_user_message,
                domain=_skill_domain,
                runtime_context=_skill_runtime_ctx if _skill_runtime_ctx else None,
            )
        if not _skill_block:
            _skill_block, _active_skill_meta = restore_skill_from_context(
                request.context,
                domain=_skill_domain,
                runtime_context=_skill_runtime_ctx if _skill_runtime_ctx else None,
            )
        if _should_suppress_skill_for_preferred_artifact(
            _active_skill_meta,
            preferred_artifact_type,
            forced_skill_id=_forced_skill_id,
        ):
            logger.info(
                    "[skill] Suppressing inline-widget skill %s because request requires spreadsheet artifact output",
                _active_skill_meta.get("skill_id"),
            )
            _skill_block = None
            _active_skill_meta = None
        if _skill_block:
            chat_system_prompt = f"{chat_system_prompt}\n\n{_skill_block}"
            _skill_id_for_instruction = str((_active_skill_meta or {}).get("skill_id") or "").strip()
            _skip_tool_intent_instruction = (
                _skill_id_for_instruction == "financial_modeling"
                and _should_offer_financial_model_baseline_choice_for_turn(last_user_message, user_prompt_context)
            )
            if (
                _active_skill_meta
                and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents"
                and not _skip_tool_intent_instruction
            ):
                chat_system_prompt += (
                    "\n\n<matched_skill_tool_intent_instruction>\n"
                    "IMPORTANT: A tool-oriented skill matched this request. "
                    "If the answer requires fetching data, taking an action, or generating a workbook/artifact via a capability, you MUST emit a valid JSON "
                    "tool_intents block instead of only describing what you would do. "
                    "Do not claim the tool was used unless you actually output the tool_intents block.\n"
                    "</matched_skill_tool_intent_instruction>"
                )
                if _skill_id_for_instruction == "financial_modeling":
                    chat_system_prompt += (
                        "\n\n<financial_modeling_tool_intent_instruction>\n"
                        "IMPORTANT: Do not emit a raw workbook JSON <antArtifact> for financial_modeling. "
                        "When assumptions are sufficient, emit `run_choreo_financial_model_workbook` with `sourcePromptRef: \"latest_user_message\"` and compact structured values in `assumptions`. "
                        "The `assumptions` object must contain the actual values you extracted from user-provided or tool-returned data; baseline-only args are invalid. "
                        "Do not copy the full user prompt into the JSON block, and do not include example numbers or invented scenario assumptions. "
                        "Adaptive preferences may guide workflow defaults only when the current user prompt and tool-returned data do not contradict them; never treat learned preferences as current financial facts. "
                        "If any required assumption is missing, ask for it in prose instead of emitting a tool intent.\n"
                        "</financial_modeling_tool_intent_instruction>"
                    )
                if str(_active_skill_meta.get("skill_id") or "").strip() == "send_via_email":
                    chat_system_prompt += (
                        "\n\n<send_via_email_tool_intent_instruction>\n"
                        "IMPORTANT: For `send_via_email`, the inline confirmation flow is the required outcome.\n"
                        "- Do NOT emit <antArtifact> blocks or artifact-only HTML for this skill.\n"
                        "- Show a clean draft preview in prose or markdown only if useful, then emit the tool_intents JSON block.\n"
                        "- Use minimal send args for normal follow-up emails: `to_email`, optional `cc`/`bcc`, `subject`, `body`, optional `template_id`, optional `sender_identity`.\n"
                        "- Do NOT serialize large raw artifact payloads into the tool_intents block unless a grid XLSX attachment explicitly requires it.\n"
                        "</send_via_email_tool_intent_instruction>"
                    )
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "inline_widget":
                chat_system_prompt += (
                    "\n\n<matched_skill_inline_widget_instruction>\n"
                    "IMPORTANT: An inline-widget skill matched this request. "
                    "You MUST answer with the widget format required by the matched skill. "
                    "Do not fall back to prose-only output when the needed task data is already present in context. "
                    "If you include prose, keep it brief and surround the widget exactly as the skill requires.\n"
                    "</matched_skill_inline_widget_instruction>"
                )
            # For intent-forced skills, add a hard instruction to guarantee tool_intent output
            if _forced_skill_id:
                chat_system_prompt += (
                    "\n\n<forced_tool_intent_instruction>\n"
                    "IMPORTANT: The pinned context contains an explicit intent marker. "
                    "You MUST output a tool_intents JSON block in your response to fulfil this intent. "
                    "Do NOT just describe what you would do — actually emit the JSON block. "
                    "Keep any visible preview clean and human-readable, then output the tool_intents block with no raw JSON leakage after it.\n"
                    "</forced_tool_intent_instruction>"
                )
            _local_workspace_mode = _finance_workspace_mode(ctx)
            _runtime_override = build_workspace_runtime_skill_override(
                workspace_mode=_local_workspace_mode,
                active_skill_meta=_active_skill_meta,
            )
            if _runtime_override:
                chat_system_prompt = f"{chat_system_prompt}\n\n{_runtime_override}"
            logger.info("[skill] Matched: %s for message: %s", _active_skill_meta.get("skill_id"), last_user_message[:60])
            # Record skill execution for the feedback loop
            try:
                from app.services.skill_feedback import record_skill_execution
                _skill_exec = await record_skill_execution(
                    db,
                    business_profile_id=scope.business_profile_id,
                    skill_id=_active_skill_meta.get("skill_id", ""),
                    skill_version=_active_skill_meta.get("skill_version"),
                    match_tier="forced" if _forced_skill_id else None,
                    match_score=None,
                    user_message=last_user_message,
                    ops_domain=_skill_domain,
                    chat_session_id=str(request.context.get("sessionId", "") if request.context else ""),
                )
                _stream_context["_skill_execution_id"] = str(_skill_exec.id)
                # Streaming responses can outlive the request-scoped DB dependency.
                # Persist the activation before returning the stream so the
                # feedback dispatcher can later observe the outcome update.
                await db.commit()
            except Exception as _rec_exc:
                logger.debug("Skill execution recording failed: %s", _rec_exc)
    except Exception as _skill_exc:
        logger.debug("Skill matching failed: %s", _skill_exc)

    financial_modeling_contract = _financial_modeling_setup_contract(last_user_message, user_prompt_context)
    if financial_modeling_contract:
        chat_system_prompt = f"{chat_system_prompt}\n\n{financial_modeling_contract}"

    # Skip the generic artifact contract when a matched skill has its own
    # non-prose delivery format. Tool-intent skills should dispatch a
    # capability; they must not be asked to hand-author artifact JSON.
    _skill_uses_inline_widget = (
        _active_skill_meta
        and str(_active_skill_meta.get("output_format") or "").strip() == "inline_widget"
    )
    _skill_uses_tool_intents = (
        _active_skill_meta
        and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents"
    )
    if require_artifact and not _skill_uses_inline_widget and not _skill_uses_tool_intents:
        stream_commentary_rule = (
            "- Output concise chat commentary first in plain markdown, no more than 120 words, then emit the complete workbook artifact.\n"
            if preferred_artifact_type == WORKBOOK_ARTIFACT_TYPE
            else "- Output substantial chat commentary first in plain markdown.\n"
        )
        chat_system_prompt = (
            f"{chat_system_prompt}\n\n"
            "<stream_delivery_contract>\n"
            "This is a finance streaming turn with artifact output required.\n"
            f"{stream_commentary_rule}"
            "- After the chat commentary, emit the required finance artifact block(s).\n"
            "- For finance dashboards, it is valid to emit multiple finance JSON artifacts in sequence.\n"
            "- Use `live_finance_snapshot` as the authoritative source when it is present.\n"
            "- Do not claim Stripe or Attio are unavailable when `connected_finance_providers` lists them as connected.\n"
            "- If a connected provider has no visible data for the requested intent, say that clearly; do not ask the user to connect another source first.\n"
            "- Never output text after the final </antArtifact> tag.\n"
            "</stream_delivery_contract>"
        )

    # Inject skill metadata into context for SSE event emission
    if _active_skill_meta:
        _stream_context["_active_skill"] = _active_skill_meta

    _stream_context = await _prepare_adaptive_execution_context(
        db,
        _stream_context,
        business_profile_id=scope.business_profile_id,
        ops_domain=_skill_domain,
        active_skill_meta=_active_skill_meta,
        selection_query=last_user_message,
    )
    _stream_context["latest_user_message"] = last_user_message
    _stream_context["latestUserMessage"] = last_user_message
    _stream_context["artifact_required"] = require_artifact
    _stream_context["preferred_artifact_type"] = preferred_artifact_type
    _adaptive_required = _adaptive_execution_requested(_stream_context, _active_skill_meta)

    _adaptive_skill_execution_id: UUID | None = None
    raw_skill_execution_id = str(_stream_context.get("_skill_execution_id") or "").strip()
    if raw_skill_execution_id:
        try:
            _adaptive_skill_execution_id = UUID(raw_skill_execution_id)
        except Exception:
            _adaptive_skill_execution_id = None

    try:
        _adaptive_selection = await maybe_select_adaptive_execution(
            db,
            business_profile_id=scope.business_profile_id,
            ops_domain=_skill_domain,
            context=_stream_context,
            active_skill_meta=_active_skill_meta,
            skill_execution_id=_adaptive_skill_execution_id,
        )
        if _adaptive_selection is None and _adaptive_required:
            _adaptive_failure_detail = (
                "Adaptive execution is required but no strict local_gpu selection could be resolved."
            )

            async def error_stream():
                yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error=_adaptive_failure_detail, error_code='adaptive_execution_unavailable', model='adaptive-execution', trace_id=trace_id, failure_code='adaptive_execution_unavailable', failure_detail=_adaptive_failure_detail, selection={'scope_type': _stream_context.get('adaptive_scope_type'), 'scope_key': _stream_context.get('adaptive_scope_key'), 'skill_id': (_active_skill_meta or {}).get('skill_id'), 'skill_version': (_active_skill_meta or {}).get('skill_version'), 'base_model_id': _stream_context.get('base_model_id') or getattr(settings, 'ADAPTIVE_EXECUTION_BASE_MODEL_ID', None)}))}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"

            if trace is not None:
                await trace.complete(success=False, error=_adaptive_failure_detail)
            return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)
        if _adaptive_selection:
            _stream_context = merge_adaptive_execution_context(_stream_context, _adaptive_selection)
            lane_decision = workspace_tool_runtime_orchestrator.resolve_lane(
                domain=_runtime_lane_domain(_skill_domain),
                context=_stream_context,
            )
    except AdaptiveExecutionSelectionError as exc:
        failure_detail = exc.failure_detail
        failure_code = exc.failure_code
        failure_selection = exc.selection.as_metadata()
        async def error_stream():
            yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error=failure_detail, error_code='adaptive_execution_selection_failed', model='adaptive-execution', trace_id=trace_id, failure_code=failure_code, failure_detail=failure_detail, selection=failure_selection))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        if trace is not None:
            await trace.complete(success=False, error=failure_detail)
        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    if lane_decision.use_sandbox:
        stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
            domain=_runtime_lane_domain(_skill_domain),
            context=_stream_context,
            messages=[message.model_dump() for message in request.messages],
            system_prompt=chat_system_prompt,
            db=db,
            current_user=current_user,
            http_request=http_request,
        )
        return StreamingResponse(
            persist_context_studio_stream(
                source=stream,
                domain=_runtime_lane_domain(_skill_domain),
                context=_stream_context,
                messages=[message.model_dump() for message in request.messages],
                system_prompt=chat_system_prompt,
                current_user=current_user,
            ),
            media_type="text/event-stream",
            headers=sse_headers,
        )
    # Direct LLM path: sandbox not available — stream via orchestrator's
    # direct LLM lane (and eventually the native tool loop when B2+R1 lands).
    stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
        domain=_runtime_lane_domain(_skill_domain),
        context={**_stream_context, "sandbox_enabled": False, "sandbox_mode": "off"},
        messages=[message.model_dump() for message in request.messages],
        system_prompt=chat_system_prompt,
        db=db,
        current_user=current_user,
        http_request=http_request,
    )
    return StreamingResponse(
        persist_context_studio_stream(
            source=stream,
            domain=_runtime_lane_domain(_skill_domain),
            context={**_stream_context, "sandbox_enabled": False, "sandbox_mode": "off"},
            messages=[message.model_dump() for message in request.messages],
            system_prompt=chat_system_prompt,
            current_user=current_user,
        ),
        media_type="text/event-stream",
        headers=sse_headers,
    )


@router.post("/chat/stream/vercel-debug")
async def finance_chat_stream_vercel_debug(
    request: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Internal debug stream: exposes canonical events as Vercel-style chunks."""
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error="No user message provided",
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    last_user_message = user_messages[-1].content
    prompt = _build_prompt_from_messages(request.messages)
    user_prompt_context = _build_user_prompt_context_from_messages(request.messages)
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        body_context=request.context,
        required=True,
        context="finance_chat_stream_vercel_debug",
    )
    domain_tag = _normalize_ops_domain_tag((request.context or {}).get("domain"))
    pinned_tasks = await hydrate_pinned_tasks_from_db(
        db,
        pinned_tasks,
        scope.business_profile_id,
        domain=domain_tag,
    )
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message, user_prompt_context)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message, user_prompt_context)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    persona_selection = select_persona(
        domain_tag,
        user_prompt=last_user_message,
        context=ctx_for_policy,
    )

    if not _is_llm_ready():
        async def unavailable_stream():
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error="LLM unavailable: HYBRIE provider is not configured.",
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

        return StreamingResponse(unavailable_stream(), media_type="text/event-stream", headers=sse_headers)

    llm = get_growth_llm()
    adaptive_context = dict(ctx_for_policy or {})
    if last_user_message:
        adaptive_context.setdefault("selection_query", last_user_message)
    adaptive_selection = None
    try:
        adaptive_selection = await maybe_select_adaptive_execution(
            db,
            business_profile_id=scope.business_profile_id,
            ops_domain=domain_tag,
            context=adaptive_context,
        )
        if adaptive_selection:
            adaptive_context = merge_adaptive_execution_context(adaptive_context, adaptive_selection)
    except AdaptiveExecutionSelectionError as exc:
        failure_detail = exc.failure_detail
        failure_code = exc.failure_code
        async def error_stream():
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error=failure_detail,
                    error_code=failure_code,
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)
    system_prompt = await _build_finance_assembled_prompt(
        db,
        adaptive_context,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
        user_prompt=last_user_message,
        current_user=current_user,
    )

    async def generate():
        yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.PHASE, phase='starting')))}\n\n"
        try:
            final_system_prompt = system_prompt
            platform_model_mode = resolve_platform_model_mode(adaptive_context, adaptive_selection)
            if adaptive_selection:
                await record_adaptive_execution_loaded(db, selection=adaptive_selection)
                adaptive_context_block = None
                if platform_model_mode == PLATFORM_MODEL_MODE_D2L_CHAIN:
                    adaptive_context_block = await generate_adaptive_context_block(
                        domain=_runtime_lane_domain(domain_tag),
                        selection=adaptive_selection,
                        prompt=prompt or last_user_message,
                        context=adaptive_context,
                    )
                if adaptive_context_block:
                    final_system_prompt = f"{system_prompt}\n\n{adaptive_context_block}"
            async for chunk in llm.generate_stream(
                prompt=prompt or last_user_message,
                system_prompt=final_system_prompt,
                temperature=0.2,
                max_tokens=MAX_OUTPUT_TOKENS,
                **adaptive_inference_overrides(adaptive_context, adaptive_selection),
            ):
                canonical = from_legacy_inference_chunk(chunk)
                if canonical is None:
                    continue
                if canonical.type == CanonicalEventType.REASONING_DELTA:
                    canonical = CanonicalStreamEvent(
                        type=CanonicalEventType.REASONING_DELTA,
                        reasoning=redact_reasoning_text(canonical.reasoning or ""),
                        meta=canonical.meta,
                    )
                payload = VercelBridgeAdapter.to_vercel_chunk(canonical)
                yield f"data: {json.dumps(payload)}\n\n"
                if canonical.type == CanonicalEventType.DONE:
                    if adaptive_selection:
                        await record_adaptive_execution_executed(db, selection=adaptive_selection)
                    return
        except Exception as exc:
            if adaptive_selection:
                await record_adaptive_execution_failed(
                    db,
                    selection=adaptive_selection,
                    failure_code="execution_failed",
                    failure_detail=str(exc),
                )
            payload = VercelBridgeAdapter.to_vercel_chunk(
                CanonicalStreamEvent(
                    type=CanonicalEventType.ERROR,
                    error=str(exc),
                    error_code="adaptive_context_generation_failed" if isinstance(exc, AdaptiveContextGenerationError) else "llm_generation_failed",
                )
            )
            yield f"data: {json.dumps(payload)}\n\n"
            yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"
            return

        yield f"data: {json.dumps(VercelBridgeAdapter.to_vercel_chunk(CanonicalStreamEvent(type=CanonicalEventType.DONE)))}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers=sse_headers,
    )


@router.post("/chat/prompt-debug", response_model=PromptDebugResponse)
async def finance_chat_prompt_debug(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_context=request.context,
        required=True,
        context="finance prompt debug",
    )
    user_messages = [message for message in request.messages if message.role == "user"]
    if not user_messages:
        raise HTTPException(status_code=400, detail="No user message provided")
    last_user_message = user_messages[-1].content
    user_prompt_context = _build_user_prompt_context_from_messages(request.messages)
    domain_tag = _normalize_ops_domain_tag((request.context or {}).get("domain"))
    pinned_tasks = extract_pinned_tasks_from_messages(request.messages)
    pinned_tasks = await hydrate_pinned_tasks_from_db(db, pinned_tasks, scope.business_profile_id, domain=domain_tag)
    ctx_for_policy = _context_with_task_ids_from_pins(request.context, pinned_tasks)
    require_artifact = _artifact_required(ctx_for_policy, last_user_message, user_prompt_context)
    preferred_artifact_type = _preferred_artifact_type(ctx_for_policy, last_user_message, user_prompt_context)
    visualization_required = bool(ctx_for_policy.get("visualization_required"))
    ctx_for_prompt = await _augment_finance_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=ctx_for_policy,
        user_prompt=last_user_message,
        pinned_tasks=pinned_tasks,
        current_user=current_user,
    )
    persona_selection = select_persona(domain_tag, user_prompt=last_user_message, context=ctx_for_prompt)
    system_prompt = await _build_finance_assembled_prompt(
        db,
        ctx_for_prompt,
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
        persona_selection=persona_selection,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    evidence_xml = render_xml_evidence_sections({
        "connected_finance_providers": ctx_for_prompt.get("connected_finance_providers"),
        "integration_lifecycle_summary": ctx_for_prompt.get("integration_lifecycle_summary"),
        "authoritative_connection_status": ctx_for_prompt.get("authoritative_connection_status"),
        "live_finance_snapshot": ctx_for_prompt.get("live_finance_snapshot"),
    })
    return PromptDebugResponse(
        success=True,
        system_prompt=system_prompt,
        runtime_context={k: v for k, v in ctx_for_prompt.items() if v is not None},
        evidence_xml=evidence_xml or None,
    )
