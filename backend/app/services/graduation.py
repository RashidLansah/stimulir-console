"""
Graduation Service - Transform bank_transaction tasks into reconciliation tasks.

Flow:
1. Worker researches bank_transaction using browser-use
2. Research results are aggregated
3. Graduation service creates new reconciliation task with:
   - source_task_id linking to original bank_transaction
   - tags based on research results
   - confidence score based on matches
   - merged extracted_data with research findings
4. Original bank_transaction marked as completed (internal)
5. Reconciliation task shown to humans for review
"""
import logging
from typing import Dict, Any, List, Optional
from uuid import UUID
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.task import Task, TaskStatus
from app.models.notification import NotificationPriority, NotificationType
from app.models.context import ContextRequest, ContextType, ContextRequestStatus
from app.core.config import settings
from app.services.finance_ingestion import (
    _apply_invoice_fields_to_extracted_data,
    _extract_invoice_details,
)
from app.services.research_prompts import aggregate_research_results
from app.services.audit_mode import resolve_audit_mode_for_new_task

logger = logging.getLogger(__name__)


# Tag definitions
class TaskTags:
    AUTO_MATCHED = "auto_matched"  # Invoice found and amount matches
    INVOICE_FOUND = "invoice_found"  # Invoice found but needs verification
    CONTEXT_FOUND = "context_found"  # Additional context found
    CALENDAR_MATCHED = "calendar_matched"  # Calendar event matches
    NEEDS_CONTEXT = "needs_context"  # Low confidence, needs human input
    RESEARCH_COMPLETE = "research_complete"  # High confidence search, no matches found
    HIGH_VALUE = "high_value"  # Amount exceeds threshold
    TRAVEL = "travel"  # Travel-related expense
    RECURRING = "recurring"  # Appears to be recurring expense
    NEAR_MATCH = "near_match"  # Related candidate invoice found, but not exact
    CURRENCY_ADJUSTED_MATCH = "currency_adjusted_match"  # Candidate likely differs by FX


# Amount threshold for high_value tag (matches context search threshold)
HIGH_VALUE_THRESHOLD = 100.0


def _clear_stale_reauth_state(task: Task) -> None:
    """
    Clear stale auth-wall markers from a source task once research/graduation succeeds.

    This prevents completed source tasks from continuing to surface as reauth-needed.
    """
    # Remove stale needs_reauth classification tag (keep all other tags intact).
    raw_tags = list(task.tags or [])
    filtered_tags = [tag for tag in raw_tags if str(tag).strip().lower() != "needs_reauth"]
    if filtered_tags != raw_tags:
        task.tags = filtered_tags

    extracted = dict(task.extracted_data) if isinstance(task.extracted_data, dict) else {}
    changed = False
    for key in (
        "auth_blocked",
        "reauth_required",
        "auth_reauth_retry_exhausted",
        "auth_reauth_retry_count",
        "reauth_reason",
        "reauth_detected_at",
        "last_reauth_attempt_count",
        "blocked_reason",
        "needs_context_reason",
        "managed_auth_provider",
    ):
        if key in extracted:
            extracted.pop(key, None)
            changed = True

    if extracted.get("reauth_handoff_required") is not False:
        extracted["reauth_handoff_required"] = False
        changed = True

    if extracted.get("auth_state") != "authenticated":
        extracted["auth_state"] = "authenticated"
        changed = True

    if extracted.get("auth_profile_state") != "healthy":
        extracted["auth_profile_state"] = "healthy"
        changed = True

    if changed or not isinstance(task.extracted_data, dict):
        task.extracted_data = extracted


def _normalize_sync_fields_from_invoice_evidence(task_data: Dict[str, Any]) -> Dict[str, Any]:
    """Project reconciliation sync fields from invoice evidence before graduation."""
    if not isinstance(task_data, dict):
        return {}

    normalized = dict(task_data)
    invoice_candidate: Dict[str, Any] | None = None
    for key in ("invoice_details", "matched_invoice", "accounting_invoice_context"):
        value = normalized.get(key)
        if isinstance(value, dict) and value:
            invoice_candidate = value
            break

    if not invoice_candidate:
        derived = _extract_invoice_details(normalized)
        if isinstance(derived, dict) and derived:
            invoice_candidate = derived

    if invoice_candidate:
        _apply_invoice_fields_to_extracted_data(normalized, invoice_candidate)

    line_items = normalized.get("line_items")
    first_line_item = line_items[0] if isinstance(line_items, list) and line_items else None
    if isinstance(first_line_item, dict):
        if not normalized.get("account_code"):
            account_code = str(first_line_item.get("account_code") or "").strip()
            if account_code:
                normalized["account_code"] = account_code
        if not normalized.get("tax_code"):
            tax_code = str(first_line_item.get("tax_code") or first_line_item.get("tax_type") or "").strip()
            if tax_code:
                normalized["tax_code"] = tax_code

    accounting_meta = (((normalized.get("ingestion_result_meta") or {}).get("accounting") or {})
                       if isinstance(normalized.get("ingestion_result_meta"), dict)
                       else {})
    if isinstance(accounting_meta, dict):
        if normalized.get("account_code") and not normalized.get("account_name"):
            catalog = accounting_meta.get("account_code_catalog")
            if isinstance(catalog, list):
                code_lookup = str(normalized.get("account_code") or "").strip().lower()
                for row in catalog:
                    if not isinstance(row, dict):
                        continue
                    row_code = str(row.get("code") or "").strip().lower()
                    if row_code and row_code == code_lookup:
                        name = str(row.get("name") or "").strip()
                        if name:
                            normalized.setdefault("account_name", name)
                            normalized.setdefault("category", name)
                        break

    return normalized


def calculate_confidence_and_tags(
    research_results: Dict[str, Any],
    task_data: Dict[str, Any]
) -> tuple[float, List[str]]:
    """
    Calculate confidence score and tags based on research results.

    Returns:
        tuple of (confidence_score, tags_list)
    """
    # Extract amount and category for context-aware confidence calculation
    txn_amount = task_data.get("amount")
    if txn_amount is not None:
        try:
            txn_amount = float(txn_amount)
        except (ValueError, TypeError):
            txn_amount = None
    txn_category = task_data.get("category") or task_data.get("suggested_category")

    # Normalize research_results to guard against older/partial aggregations where
    # `all_results` contains valid per-step JSON but top-level `overall_confidence`
    # and flags were not computed (leads to "Needs Context" + 30% despite success).
    research_results = normalize_research_results(
        research_results,
        amount=txn_amount,
        category=txn_category,
    )

    tags = []
    # Confidence should come from research JSON output (`overall_confidence` only).
    # We tolerate numeric strings, but do not fall back to other keys.
    confidence = _coerce_confidence(research_results.get('overall_confidence', 0))

    # Extract research findings
    invoice_found = research_results.get('invoice_found', False)
    context_found = research_results.get('context_found', False)
    calendar_event_found = research_results.get('calendar_event_found', False)
    match_quality = str(research_results.get('match_quality') or "no_match")

    # Informational tags from research findings.
    if invoice_found:
        tags.append(TaskTags.INVOICE_FOUND)
        tags.append(TaskTags.AUTO_MATCHED)

    # Additional context tags (informational only, don't affect primary decision)
    if context_found:
        tags.append(TaskTags.CONTEXT_FOUND)

    if calendar_event_found:
        tags.append(TaskTags.CALENDAR_MATCHED)

    if match_quality == "near":
        tags.append(TaskTags.NEAR_MATCH)
    elif match_quality == "currency_adjusted":
        tags.append(TaskTags.CURRENCY_ADJUSTED_MATCH)

    # High value check
    try:
        amount = float(str(task_data.get('amount', 0)).replace(',', ''))
        if amount > HIGH_VALUE_THRESHOLD:
            tags.append(TaskTags.HIGH_VALUE)
    except (ValueError, TypeError):
        pass

    # Category-based tags
    category = str(task_data.get('category', '')).lower()
    if any(t in category for t in ['travel', 'flight', 'hotel', 'transport']):
        tags.append(TaskTags.TRAVEL)

    # Combine with research-suggested tags
    suggested_tags = research_results.get('suggested_tags', [])
    for tag in suggested_tags:
        if tag == TaskTags.NEEDS_CONTEXT:
            # needs_context is controlled by threshold policy, not raw suggestion.
            continue
        if tag not in tags:
            tags.append(tag)

    # Clamp confidence to [0, 1]
    confidence = max(0.0, min(1.0, confidence))

    # Status-driving tag now follows confidence threshold policy.
    threshold = max(0.0, min(1.0, float(settings.GRADUATION_CONFIDENCE_THRESHOLD)))
    if confidence < threshold:
        tags.append(TaskTags.NEEDS_CONTEXT)
    elif not invoice_found:
        tags.append(TaskTags.RESEARCH_COMPLETE)

    return confidence, tags


def compute_graduation_reason(
    confidence: float,
    research_results: Dict[str, Any],
) -> str:
    """Explain why reconciliation status was chosen."""
    invoice_found = bool(research_results.get("invoice_found"))
    match_quality = str(research_results.get("match_quality") or "no_match")
    threshold = max(0.0, min(1.0, float(settings.GRADUATION_CONFIDENCE_THRESHOLD)))
    if invoice_found:
        return "invoice_found"
    if match_quality == "currency_adjusted" and confidence >= threshold:
        return "threshold_met_currency_adjusted"
    if match_quality == "near" and confidence < threshold:
        return "near_match_below_threshold"
    if confidence >= threshold:
        return "threshold_met"
    return "below_threshold"


def build_research_results_meta(
    confidence: float,
    research_results: Dict[str, Any],
) -> Dict[str, Any]:
    """Metadata used by UI to explain status decision and confidence policy."""
    threshold = max(0.0, min(1.0, float(settings.GRADUATION_CONFIDENCE_THRESHOLD)))
    reason = compute_graduation_reason(confidence, research_results)
    return {
        "graduation_confidence": confidence,
        "graduation_threshold": threshold,
        "graduation_reason": reason,
        "invoice_found": bool(research_results.get("invoice_found")),
        "match_quality": research_results.get("match_quality", "no_match"),
        "match_reason": research_results.get("match_reason"),
        "candidate_amounts": research_results.get("candidate_amounts") or [],
        "evaluated_at": datetime.utcnow().isoformat(),
    }


def _coerce_confidence(value: Any) -> float:
    """
    Convert overall_confidence into a float in [0, 1].
    Supports ints/floats and numeric strings like "0.75".

    Returns 0.0 for invalid/missing values - let the actual research
    results determine confidence, not artificial minimums.
    """
    try:
        if isinstance(value, bool) or value is None:
            return 0.0
        if isinstance(value, (int, float)):
            v = float(value)
        elif isinstance(value, str):
            v = float(value.strip())
        else:
            return 0.0
        if not (v == v) or v < 0:  # NaN check + negative guard
            return 0.0
        # Clamp to [0, 1.0]
        return max(0.0, min(1.0, v))
    except Exception:
        return 0.0


def normalize_research_results(
    research_results: Dict[str, Any],
    amount: float | None = None,
    category: str | None = None,
) -> Dict[str, Any]:
    """
    Ensure research_results has correct top-level aggregation fields.

    If `all_results` is present, re-run aggregation so `overall_confidence`,
    `invoice_found`, `context_found`, and `calendar_event_found` reflect the raw
    step outputs.

    Args:
        research_results: The research results dict
        amount: Transaction amount (for context-aware confidence)
        category: Transaction category (for context-aware confidence)
    """
    if not isinstance(research_results, dict):
        return {}

    all_results = research_results.get("all_results")
    if not isinstance(all_results, list) or len(all_results) == 0:
        return research_results

    # If the stored aggregation looks "empty" but we have raw results, recompute.
    # NOTE: Only recompute if overall_confidence is 0 or None - don't override
    # a valid context-aware confidence that was already computed.
    looks_empty = (
        (research_results.get("overall_confidence") in (None, 0, 0.0))
        and not bool(research_results.get("invoice_found"))
        and not bool(research_results.get("context_found"))
        and not bool(research_results.get("calendar_event_found"))
    )

    # Don't recompute just because tags are needs_context - the context-aware
    # confidence calculation may have correctly determined this is a valid
    # "no match found" result with appropriate confidence (e.g., 40% for
    # low-value transaction with completed search).

    if looks_empty:
        try:
            recomputed = aggregate_research_results(
                all_results,  # type: ignore[arg-type]
                amount=amount,
                category=category,
            )
            return recomputed if isinstance(recomputed, dict) else research_results
        except Exception as e:
            logger.warning(f"Failed to normalize research_results via re-aggregation: {e}")
            return research_results

    return research_results


def _build_needs_context_schema(task_data: Dict[str, Any]) -> dict:
    """
    Build JSON Schema for Agent GUI Protocol when a task needs context.

    This provides a structured form for users to provide missing information
    about a transaction that couldn't be automatically matched.
    """
    vendor = (
        task_data.get('vendor_name')
        or task_data.get('vendor')
        or task_data.get('contact_name')
        or task_data.get('contactName')
        or task_data.get('description')
        or 'this vendor'
    )
    amount = task_data.get('amount', '0.00')
    currency = task_data.get('currency', 'GBP')

    return {
        "type": "object",
        "title": "Help Match This Transaction",
        "description": f"We couldn't automatically find a matching invoice for {vendor} ({currency} {amount}). Please help by providing context.",
        "properties": {
            "action": {
                "type": "string",
                "title": "What would you like to do?",
                "enum": ["provide_invoice", "provide_explanation", "approve_as_is", "reject"],
                "enumNames": [
                    "I have the invoice/receipt",
                    "Provide explanation (no invoice needed)",
                    "Approve without matching invoice",
                    "Reject this transaction"
                ]
            },
            "invoice_details": {
                "type": "string",
                "title": "Invoice/Receipt Details",
                "format": "textarea",
                "description": "Paste invoice number, email content, or describe where to find it"
            },
            "explanation": {
                "type": "string",
                "title": "Explanation",
                "format": "textarea",
                "description": "Why was this payment made? What is it for?"
            },
            "category_suggestion": {
                "type": "string",
                "title": "Suggested Category",
                "description": "What category should this expense be?"
            }
        },
        "required": ["action"]
    }


async def create_needs_context_request(
    db: AsyncSession,
    task: Task,
    task_data: Dict[str, Any],
) -> Optional[ContextRequest]:
    """
    Create an Agent GUI Protocol context request for a task that needs context.

    This creates a structured form that appears in both the task detail panel
    and notifications, allowing users to provide missing information.
    """
    # Build the schema for this task
    input_schema = _build_needs_context_schema(task_data)

    vendor = (
        task_data.get('vendor_name')
        or task_data.get('vendor')
        or task_data.get('contact_name')
        or task_data.get('description')
        or 'Unknown vendor'
    )
    amount = task_data.get('amount', '0.00')
    currency = task_data.get('currency', 'GBP')

    context_request = ContextRequest(
        task_id=task.id,
        request_type=ContextType.AGENT_INPUT.value,
        message=f"Help match transaction: {vendor} - {currency} {amount}",
        status=ContextRequestStatus.PENDING.value,
        input_schema=input_schema,
        requested_by_agent=True,  # Treated as agent request for consistent UI
        agent_context={
            "reason": "no_invoice_match",
            "vendor": vendor,
            "amount": amount,
            "currency": currency,
            "task_summary": task.summary,
            "research_completed": True,
        },
    )
    db.add(context_request)
    await db.flush()  # Get the ID without committing

    logger.info(f"Created needs_context request {context_request.id} for task {task.id}")
    return context_request


async def graduate_to_reconciliation(
    db: AsyncSession,
    bank_transaction_task: Task,
    research_results: Dict[str, Any],
) -> Task:
    """
    Graduate a bank_transaction task to a reconciliation task.

    Args:
        db: Database session
        bank_transaction_task: The original bank_transaction task
        research_results: Aggregated research results from browser-use

    Returns:
        The newly created reconciliation task

    Raises:
        ValueError: If a reconciliation task already exists for this bank_transaction
    """
    # GUARD: Check if reconciliation task already exists for this bank_transaction
    # This prevents duplicate tasks when lease expires during long browser executions
    existing_result = await db.execute(
        select(Task).where(
            Task.source_task_id == bank_transaction_task.id,
            Task.task_type == 'reconciliation'
        )
    )
    existing_reconciliation = existing_result.scalar_one_or_none()

    # Defensive guard: auth-blocked tasks should not graduate or generate needs_context.
    task_data_for_guard = bank_transaction_task.extracted_data if isinstance(bank_transaction_task.extracted_data, dict) else {}
    auth_blocked = bool(task_data_for_guard.get("auth_blocked") or task_data_for_guard.get("reauth_required"))
    if auth_blocked:
        logger.warning(
            "Skipping graduation for auth-blocked task source_task=%s auth_blocked=%s reauth_required=%s existing_reconciliation=%s",
            bank_transaction_task.id,
            bool(task_data_for_guard.get("auth_blocked")),
            bool(task_data_for_guard.get("reauth_required")),
            str(existing_reconciliation.id) if existing_reconciliation else None,
        )
        # No reconciliation creation/update for auth-blocked sources.
        # Return existing reconciliation if already present; otherwise return source task.
        return existing_reconciliation or bank_transaction_task

    if existing_reconciliation:
        logger.warning(
            f"Reconciliation task {existing_reconciliation.id} already exists for "
            f"bank_transaction {bank_transaction_task.id} - skipping duplicate graduation"
        )
        # Instead of leaving the existing reconciliation stale, update it with the latest
        # research results + recalculated confidence/tags. This enables "re-research" flows.
        # Normalize so tags/confidence reflect raw results (no trace-based confidence fallback).
        research_results = normalize_research_results(research_results)

        original_task_data = bank_transaction_task.extracted_data or {}
        task_data = _normalize_sync_fields_from_invoice_evidence(
            dict(original_task_data) if isinstance(original_task_data, dict) else {}
        )
        if task_data != original_task_data:
            bank_transaction_task.extracted_data = task_data
        confidence, tags = calculate_confidence_and_tags(research_results, task_data)
        graduation_meta = build_research_results_meta(confidence, research_results)
        needs_context = TaskTags.NEEDS_CONTEXT in tags

        merged_data = {
            **(existing_reconciliation.extracted_data or {}),
            **task_data,
            'research_results': research_results,
            'research_results_meta': graduation_meta,
            'research_completed_at': datetime.utcnow().isoformat(),
        }

        # Carry forward durable/executor metadata so the reconciliation task stays connected
        # to the agent execution and session timeline.
        if isinstance(task_data, dict):
            if task_data.get("durable_session"):
                merged_data["durable_session"] = task_data.get("durable_session")
            if task_data.get("executor_plan"):
                merged_data["executor_plan"] = task_data.get("executor_plan")

        # Add specific findings to extracted_data for display
        if research_results.get('invoice_details'):
            merged_data['matched_invoice'] = research_results['invoice_details']
        if research_results.get('context_details'):
            merged_data['additional_context'] = research_results['context_details']
        if research_results.get('event_details'):
            merged_data['related_event'] = research_results['event_details']

        vendor = (
            task_data.get('vendor_name')
            or task_data.get('vendor')
            or task_data.get('contact_name')
            or task_data.get('contactName')
            or task_data.get('merchant_name')
            or task_data.get('merchantName')
            or task_data.get('payee')
            or task_data.get('description')
            or 'Unknown'
        )
        amount = task_data.get('amount', '0.00')
        currency = task_data.get('currency', 'GBP')
        summary = f"Review: {vendor} - {currency} {amount}"
        # Simple binary prefix: auto-matched or needs context
        if TaskTags.AUTO_MATCHED in tags:
            summary = f"[Auto-matched] {summary}"
        else:
            summary = f"[Needs Context] {summary}"

        existing_reconciliation.summary = summary
        existing_reconciliation.confidence_score = round(confidence * 100, 2)  # Stored as percentage, 2dp
        existing_reconciliation.tags = tags
        existing_reconciliation.extracted_data = merged_data
        if needs_context:
            existing_reconciliation.status = TaskStatus.NEEDS_CONTEXT.value
        else:
            existing_reconciliation.status = TaskStatus.PENDING.value

        logger.info(
            "Reconciliation status decision source_task=%s reconciliation_task=%s confidence=%.2f threshold=%.2f reason=%s status=%s",
            bank_transaction_task.id,
            existing_reconciliation.id,
            confidence,
            graduation_meta["graduation_threshold"],
            graduation_meta["graduation_reason"],
            existing_reconciliation.status,
        )

        # Inherit latest recording/execution metadata from source task
        existing_reconciliation.execution_mode = bank_transaction_task.execution_mode
        existing_reconciliation.session_recording_url = bank_transaction_task.session_recording_url
        existing_reconciliation.session_recording_duration = bank_transaction_task.session_recording_duration

        # Mark original as completed and soft-delete — the reconciliation task
        # is the operator-facing record; the bank_transaction is a workflow artifact.
        if bank_transaction_task.status != TaskStatus.COMPLETED.value:
            bank_transaction_task.status = TaskStatus.COMPLETED.value
            bank_transaction_task.verified_at = datetime.utcnow()
        bank_transaction_task.deleted_at = datetime.utcnow()
        _clear_stale_reauth_state(bank_transaction_task)

        # IMPORTANT: Always commit the reconciliation updates, even if the source task
        # was already completed. Otherwise the UI can show stale confidence/summary/tags.
        await db.commit()
        await db.refresh(existing_reconciliation)

        # Create Agent GUI Protocol context request if task needs context (re-research scenario)
        context_request = None
        if needs_context:
            try:
                context_request = await create_needs_context_request(
                    db=db,
                    task=existing_reconciliation,
                    task_data=task_data,
                )
                await db.commit()
            except Exception as e:
                logger.error(f"Failed to create needs_context request for updated task {existing_reconciliation.id}: {e}")

        return existing_reconciliation

    # GUARD: Check if bank_transaction is already completed
    if bank_transaction_task.status == TaskStatus.COMPLETED.value:
        logger.warning(
            f"Bank transaction {bank_transaction_task.id} already completed - "
            f"checking for existing reconciliation"
        )
        # Try to find existing reconciliation
        existing_result = await db.execute(
            select(Task).where(
                Task.source_task_id == bank_transaction_task.id,
                Task.task_type == 'reconciliation'
            )
        )
        existing = existing_result.scalar_one_or_none()
        if existing:
            return existing
        # If no reconciliation exists but task is completed, something is wrong
        # Continue to create one anyway

    # Normalize research results (ensures aggregation matches raw results; no trace-based confidence fallback).
    research_results = normalize_research_results(research_results)

    # Calculate confidence and tags
    original_task_data = bank_transaction_task.extracted_data or {}
    task_data = _normalize_sync_fields_from_invoice_evidence(
        dict(original_task_data) if isinstance(original_task_data, dict) else {}
    )
    if task_data != original_task_data:
        bank_transaction_task.extracted_data = task_data
    confidence, tags = calculate_confidence_and_tags(research_results, task_data)
    graduation_meta = build_research_results_meta(confidence, research_results)
    needs_context = TaskTags.NEEDS_CONTEXT in tags

    # Merge extracted data with research results
    merged_data = {
        **task_data,
        'research_results': research_results,
        'research_results_meta': graduation_meta,
        'research_completed_at': datetime.utcnow().isoformat(),
    }

    # Carry forward durable/executor metadata so the reconciliation task stays connected
    # to the agent execution and session timeline.
    if isinstance(task_data, dict):
        if task_data.get("durable_session"):
            merged_data["durable_session"] = task_data.get("durable_session")
        if task_data.get("executor_plan"):
            merged_data["executor_plan"] = task_data.get("executor_plan")

    # Add specific findings to extracted_data for display
    if research_results.get('invoice_details'):
        merged_data['matched_invoice'] = research_results['invoice_details']
    if research_results.get('context_details'):
        merged_data['additional_context'] = research_results['context_details']
    if research_results.get('event_details'):
        merged_data['related_event'] = research_results['event_details']

    # Create summary for reconciliation task
    vendor = (
        task_data.get('vendor_name')
        or task_data.get('vendor')
        or task_data.get('contact_name')
        or task_data.get('contactName')
        or task_data.get('merchant_name')
        or task_data.get('merchantName')
        or task_data.get('payee')
        or task_data.get('description')
        or 'Unknown'
    )
    amount = task_data.get('amount', '0.00')
    currency = task_data.get('currency', 'GBP')

    summary = f"Review: {vendor} - {currency} {amount}"
    # Simple binary prefix: auto-matched or needs context
    if TaskTags.AUTO_MATCHED in tags:
        summary = f"[Auto-matched] {summary}"
    else:
        summary = f"[Needs Context] {summary}"

    # Create reconciliation task
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        bank_transaction_task.business_profile_id,
        "finance",
    )
    reconciliation_task = Task(
        task_type='reconciliation',
        summary=summary,
        status=(
            TaskStatus.NEEDS_CONTEXT.value
            if needs_context
            else TaskStatus.PENDING.value
        ),
        confidence_score=confidence * 100,  # Store as percentage
        extracted_data=merged_data,
        business_profile_id=bank_transaction_task.business_profile_id,
        source_connection_id=bank_transaction_task.source_connection_id,
        source_task_id=bank_transaction_task.id,  # Link to original
        tags=tags,
        # Inherit execution mode and recording from source task
        execution_mode=bank_transaction_task.execution_mode,
        session_recording_url=bank_transaction_task.session_recording_url,
        session_recording_duration=bank_transaction_task.session_recording_duration,
        audit_mode_preference=audit_mode_preference,
    )

    db.add(reconciliation_task)

    # Mark original bank_transaction as completed and soft-delete — the
    # reconciliation task is the operator-facing record.
    bank_transaction_task.status = TaskStatus.COMPLETED.value
    bank_transaction_task.verified_at = datetime.utcnow()
    bank_transaction_task.deleted_at = datetime.utcnow()
    _clear_stale_reauth_state(bank_transaction_task)

    await db.commit()
    await db.refresh(reconciliation_task)

    logger.info(
        f"Graduated task {bank_transaction_task.id} -> {reconciliation_task.id} "
        f"(confidence: {confidence:.2f}, tags: {tags})"
    )
    logger.info(
        "Reconciliation status decision source_task=%s reconciliation_task=%s confidence=%.2f threshold=%.2f reason=%s status=%s",
        bank_transaction_task.id,
        reconciliation_task.id,
        confidence,
        graduation_meta["graduation_threshold"],
        graduation_meta["graduation_reason"],
        reconciliation_task.status,
    )

    # Create Agent GUI Protocol context request if task needs context
    context_request = None
    if needs_context:
        try:
            context_request = await create_needs_context_request(
                db=db,
                task=reconciliation_task,
                task_data=task_data,
            )
            await db.commit()
        except Exception as e:
            logger.error(f"Failed to create needs_context request for task {reconciliation_task.id}: {e}")

    # Create notifications for team members
    await notify_task_ready_for_review(
        db=db,
        task=reconciliation_task,
        tags=tags,
        context_request_id=context_request.id if context_request else None,
    )

    return reconciliation_task


async def notify_task_ready_for_review(
    db: AsyncSession,
    task: Task,
    tags: List[str],
    context_request_id: Optional[UUID] = None,
) -> None:
    """
    Create notifications for profile members when a task is ready for review.

    Args:
        db: Database session
        task: The reconciliation task
        tags: Task tags
        context_request_id: Optional context request ID for Agent GUI Protocol
    """
    if not task.business_profile_id:
        return

    # Determine notification priority based on tags
    priority = NotificationPriority.NORMAL.value
    if TaskTags.HIGH_VALUE in tags:
        priority = NotificationPriority.HIGH.value
    if TaskTags.NEEDS_CONTEXT in tags:
        priority = NotificationPriority.HIGH.value

    # Determine notification type - use AGENT_NEEDS_INPUT if there's a context request
    notification_type = NotificationType.TASK_NEEDS_REVIEW.value
    if context_request_id and TaskTags.NEEDS_CONTEXT in tags:
        notification_type = NotificationType.AGENT_NEEDS_INPUT.value
    elif TaskTags.HIGH_VALUE in tags:
        notification_type = NotificationType.TASK_HIGH_VALUE.value

    # Build notification message
    title = "Task ready for review"
    if TaskTags.AUTO_MATCHED in tags:
        title = "Auto-matched task ready for verification"
    elif TaskTags.NEEDS_CONTEXT in tags:
        title = "Help match this transaction"
    elif TaskTags.HIGH_VALUE in tags:
        title = "High-value transaction needs review"

    # Get profile members
    # Build notification payload
    notification_data = {
        'tags': tags,
        'confidence': task.confidence_score,
    }
    if context_request_id:
        notification_data['context_request_id'] = str(context_request_id)

    from app.api.v1.notifications import notify_profile_members

    notifications = await notify_profile_members(
        db=db,
        business_profile_id=task.business_profile_id,
        notification_type=notification_type,
        title=title,
        message=task.summary,
        priority=priority,
        task_id=task.id,
        context_request_id=context_request_id,
        data=notification_data,
    )
    logger.info("Created %s notifications for task %s", len(notifications), task.id)


async def get_source_transaction(
    db: AsyncSession,
    reconciliation_task: Task,
) -> Optional[Task]:
    """
    Get the source bank_transaction for a reconciliation task.
    """
    if not reconciliation_task.source_task_id:
        return None

    result = await db.execute(
        select(Task).where(Task.id == reconciliation_task.source_task_id)
    )
    return result.scalar_one_or_none()
