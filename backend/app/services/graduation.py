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
from app.models.notification import Notification, NotificationType, NotificationPriority
from app.models.user import ProfileMember
from app.services.research_prompts import aggregate_research_results

logger = logging.getLogger(__name__)


# Tag definitions
class TaskTags:
    AUTO_MATCHED = "auto_matched"  # Invoice found and amount matches
    INVOICE_FOUND = "invoice_found"  # Invoice found but needs verification
    CONTEXT_FOUND = "context_found"  # Additional context found
    CALENDAR_MATCHED = "calendar_matched"  # Calendar event matches
    NEEDS_CONTEXT = "needs_context"  # No matches, needs human input
    HIGH_VALUE = "high_value"  # Amount exceeds threshold
    TRAVEL = "travel"  # Travel-related expense
    RECURRING = "recurring"  # Appears to be recurring expense


# Confidence thresholds
HIGH_CONFIDENCE_THRESHOLD = 0.85
MEDIUM_CONFIDENCE_THRESHOLD = 0.6
LOW_CONFIDENCE_THRESHOLD = 0.3

# Amount threshold for high_value tag (matches context search threshold)
HIGH_VALUE_THRESHOLD = 100.0


def calculate_confidence_and_tags(
    research_results: Dict[str, Any],
    task_data: Dict[str, Any]
) -> tuple[float, List[str]]:
    """
    Calculate confidence score and tags based on research results.

    Returns:
        tuple of (confidence_score, tags_list)
    """
    tags = []
    # Confidence should come from research JSON output (overall_confidence), not a hardcoded base.
    overall_confidence = research_results.get('overall_confidence', 0)
    confidence = float(overall_confidence) if isinstance(overall_confidence, (int, float)) else 0.0

    # Extract research findings
    invoice_found = research_results.get('invoice_found', False)
    context_found = research_results.get('context_found', False)
    calendar_event_found = research_results.get('calendar_event_found', False)

    # Invoice matching
    if invoice_found:
        tags.append(TaskTags.INVOICE_FOUND)

        # Check if amounts match (would need invoice_details.amount_found)
        invoice_details = research_results.get('invoice_details', {})
        if invoice_details:
            # If we have high confidence from research, likely amounts matched
            if overall_confidence > 0.8:
                tags.append(TaskTags.AUTO_MATCHED)

    # Context found
    if context_found:
        tags.append(TaskTags.CONTEXT_FOUND)

    # Calendar match
    if calendar_event_found:
        tags.append(TaskTags.CALENDAR_MATCHED)

    # No matches found
    if not invoice_found and not context_found and not calendar_event_found:
        tags.append(TaskTags.NEEDS_CONTEXT)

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
        if tag not in tags:
            tags.append(tag)

    # Clamp confidence to 0-1
    confidence = max(0.0, min(1.0, confidence))

    return confidence, tags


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
    if existing_reconciliation:
        logger.warning(
            f"Reconciliation task {existing_reconciliation.id} already exists for "
            f"bank_transaction {bank_transaction_task.id} - skipping duplicate graduation"
        )
        # Instead of leaving the existing reconciliation stale, update it with the latest
        # research results + recalculated confidence/tags. This enables "re-research" flows.
        task_data = bank_transaction_task.extracted_data or {}
        confidence, tags = calculate_confidence_and_tags(research_results, task_data)

        merged_data = {
            **(existing_reconciliation.extracted_data or {}),
            **task_data,
            'research_results': research_results,
            'research_completed_at': datetime.utcnow().isoformat(),
        }

        # Add specific findings to extracted_data for display
        if research_results.get('invoice_details'):
            merged_data['matched_invoice'] = research_results['invoice_details']
        if research_results.get('context_details'):
            merged_data['additional_context'] = research_results['context_details']
        if research_results.get('event_details'):
            merged_data['related_event'] = research_results['event_details']

        vendor = task_data.get('vendor_name', task_data.get('vendor', 'Unknown'))
        amount = task_data.get('amount', '0.00')
        currency = task_data.get('currency', 'GBP')
        summary = f"Review: {vendor} - {currency} {amount}"
        if TaskTags.AUTO_MATCHED in tags:
            summary = f"[Auto-matched] {summary}"
        elif TaskTags.NEEDS_CONTEXT in tags:
            summary = f"[Needs Context] {summary}"

        existing_reconciliation.summary = summary
        existing_reconciliation.confidence_score = confidence * 100  # Stored as percentage
        existing_reconciliation.tags = tags
        existing_reconciliation.extracted_data = merged_data

        # Inherit latest recording/execution metadata from source task
        existing_reconciliation.execution_mode = bank_transaction_task.execution_mode
        existing_reconciliation.session_recording_url = bank_transaction_task.session_recording_url
        existing_reconciliation.session_recording_duration = bank_transaction_task.session_recording_duration

        # Mark original as completed if not already
        if bank_transaction_task.status != TaskStatus.COMPLETED.value:
            bank_transaction_task.status = TaskStatus.COMPLETED.value
            bank_transaction_task.verified_at = datetime.utcnow()

            await db.commit()
        await db.refresh(existing_reconciliation)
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

    # Calculate confidence and tags
    task_data = bank_transaction_task.extracted_data or {}
    confidence, tags = calculate_confidence_and_tags(research_results, task_data)

    # Merge extracted data with research results
    merged_data = {
        **task_data,
        'research_results': research_results,
        'research_completed_at': datetime.utcnow().isoformat(),
    }

    # Add specific findings to extracted_data for display
    if research_results.get('invoice_details'):
        merged_data['matched_invoice'] = research_results['invoice_details']
    if research_results.get('context_details'):
        merged_data['additional_context'] = research_results['context_details']
    if research_results.get('event_details'):
        merged_data['related_event'] = research_results['event_details']

    # Create summary for reconciliation task
    vendor = task_data.get('vendor_name', task_data.get('vendor', 'Unknown'))
    amount = task_data.get('amount', '0.00')
    currency = task_data.get('currency', 'GBP')

    summary = f"Review: {vendor} - {currency} {amount}"
    if TaskTags.AUTO_MATCHED in tags:
        summary = f"[Auto-matched] {summary}"
    elif TaskTags.NEEDS_CONTEXT in tags:
        summary = f"[Needs Context] {summary}"

    # Create reconciliation task
    reconciliation_task = Task(
        task_type='reconciliation',
        summary=summary,
        status=TaskStatus.PENDING.value,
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
    )

    db.add(reconciliation_task)

    # Mark original bank_transaction as completed
    bank_transaction_task.status = TaskStatus.COMPLETED.value
    bank_transaction_task.verified_at = datetime.utcnow()

    await db.commit()
    await db.refresh(reconciliation_task)

    logger.info(
        f"Graduated task {bank_transaction_task.id} -> {reconciliation_task.id} "
        f"(confidence: {confidence:.2f}, tags: {tags})"
    )

    # Create notifications for team members
    await notify_task_ready_for_review(
        db=db,
        task=reconciliation_task,
        tags=tags,
    )

    return reconciliation_task


async def notify_task_ready_for_review(
    db: AsyncSession,
    task: Task,
    tags: List[str],
) -> None:
    """
    Create notifications for profile members when a task is ready for review.
    """
    if not task.business_profile_id:
        return

    # Determine notification priority based on tags
    priority = NotificationPriority.NORMAL.value
    if TaskTags.HIGH_VALUE in tags:
        priority = NotificationPriority.HIGH.value
    if TaskTags.NEEDS_CONTEXT in tags:
        priority = NotificationPriority.HIGH.value

    # Determine notification type
    notification_type = NotificationType.TASK_NEEDS_REVIEW.value
    if TaskTags.HIGH_VALUE in tags:
        notification_type = NotificationType.TASK_HIGH_VALUE.value

    # Build notification message
    title = "Task ready for review"
    if TaskTags.AUTO_MATCHED in tags:
        title = "Auto-matched task ready for verification"
    elif TaskTags.NEEDS_CONTEXT in tags:
        title = "Task needs additional context"
    elif TaskTags.HIGH_VALUE in tags:
        title = "High-value transaction needs review"

    # Get profile members
    result = await db.execute(
        select(ProfileMember.user_id).where(
            ProfileMember.profile_id == task.business_profile_id
        )
    )
    member_ids = result.scalars().all()

    # Create notifications for each member
    for user_id in member_ids:
        notification = Notification(
            user_id=user_id,
            business_profile_id=task.business_profile_id,
            type=notification_type,
            title=title,
            message=task.summary,
            priority=priority,
            task_id=task.id,
            data={
                'tags': tags,
                'confidence': task.confidence_score,
            },
        )
        db.add(notification)

    await db.commit()
    logger.info(f"Created {len(member_ids)} notifications for task {task.id}")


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
