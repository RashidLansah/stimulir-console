"""
Human-Agent Collaboration Service

Manages the workflow for AI agent-proposed actions:
1. Agent proposes action with reasoning
2. Human reviews and approves/rejects
3. System executes approved actions
4. Results tracked for feedback loop

All actions are traced via the Growth Agent context type for debugging.
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, or_

from app.core.database import get_async_session
from app.models.agent_actions import (
    AgentAction,
    ActionBatch,
    ActionType,
    ActionStatus,
)
from app.models.growth import (
    DemandSignal,
    GrowthLead,
    GrowthPlaybook,
    GrowthArtifact,
    PipelineStage,
)
from app.services.finance_integrations.attio_client import (
    AttioClientError,
    get_business_attio_client,
)
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# Growth agent trace context type
GROWTH_AGENT_CONTEXT = "growth_agent"


# =============================================================================
# ACTION PROPOSAL
# =============================================================================

async def propose_action(
    session: AsyncSession,
    action_type: ActionType,
    title: str,
    payload: Dict[str, Any],
    reasoning: str,
    confidence: float = 0.5,
    target_type: Optional[str] = None,
    target_id: Optional[UUID] = None,
    context: Optional[Dict[str, Any]] = None,
    priority: str = "medium",
    expires_in_hours: int = 48,
    batch_id: Optional[UUID] = None,
    sequence: int = 0,
) -> AgentAction:
    """
    Propose an action for human review.
    
    Args:
        action_type: Type of action (from ActionType enum)
        title: Human-readable title
        payload: Data needed to execute the action
        reasoning: Why the agent is proposing this action
        confidence: Agent's confidence level (0-1)
        target_type: Type of target entity (lead, signal, etc.)
        target_id: ID of target entity
        context: Additional context that informed the decision
        priority: Action priority (low, medium, high, urgent)
        expires_in_hours: Hours until action expires
        batch_id: Optional batch ID for grouping related actions
        sequence: Order within a batch
    
    Returns:
        Created AgentAction
    """
    action = AgentAction(
        action_type=action_type.value,
        title=title,
        payload=payload,
        reasoning=reasoning,
        confidence=confidence,
        target_type=target_type,
        target_id=target_id,
        context=context or {},
        priority=priority,
        expires_at=datetime.utcnow() + timedelta(hours=expires_in_hours),
        batch_id=batch_id,
        sequence=sequence,
        status=ActionStatus.PENDING.value,
    )
    
    session.add(action)
    await session.flush()
    
    logger.info(f"Agent proposed action: {action_type.value} - {title} (confidence: {confidence})")
    
    # Log trace for agent action proposal
    try:
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_AGENT_CONTEXT,
            prompt_key=f"agent_propose_{action_type.value}",
        )
        await trace.start()
        trace.set_title(f"Agent Proposed: {title}")
        await trace.log_info(
            f"Agent proposed {action_type.value} action",
            {
                "action_id": str(action.id),
                "action_type": action_type.value,
                "title": title,
                "confidence": confidence,
                "priority": priority,
                "target_type": target_type,
                "target_id": str(target_id) if target_id else None,
                "reasoning": reasoning[:200] if reasoning else None,
            }
        )
        await trace.complete(success=True)
    except Exception as e:
        logger.warning(f"Failed to log agent action trace: {e}")
    
    return action


async def create_action_batch(
    session: AsyncSession,
    name: str,
    description: Optional[str] = None,
) -> ActionBatch:
    """Create a batch for grouping related actions."""
    batch = ActionBatch(
        name=name,
        description=description,
        status="pending",
    )
    session.add(batch)
    await session.flush()
    return batch


# =============================================================================
# ACTION REVIEW
# =============================================================================

async def get_pending_actions(
    session: AsyncSession,
    action_type: Optional[ActionType] = None,
    target_type: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 50,
) -> List[AgentAction]:
    """Get pending actions for review."""
    query = select(AgentAction).where(
        AgentAction.status == ActionStatus.PENDING.value
    )
    
    if action_type:
        query = query.where(AgentAction.action_type == action_type.value)
    if target_type:
        query = query.where(AgentAction.target_type == target_type)
    if priority:
        query = query.where(AgentAction.priority == priority)
    
    # Order by priority (urgent first) and creation time
    priority_order = {
        "urgent": 0,
        "high": 1,
        "medium": 2,
        "low": 3,
    }
    query = query.order_by(AgentAction.created_at.desc()).limit(limit)
    
    result = await session.execute(query)
    return result.scalars().all()


async def approve_action(
    session: AsyncSession,
    action_id: UUID,
    reviewer: str,
    notes: Optional[str] = None,
) -> AgentAction:
    """Approve an action for execution."""
    result = await session.execute(
        select(AgentAction).where(AgentAction.id == action_id)
    )
    action = result.scalar_one_or_none()
    
    if not action:
        raise ValueError(f"Action {action_id} not found")
    
    if action.status != ActionStatus.PENDING.value:
        raise ValueError(f"Action is not pending (status: {action.status})")
    
    action.status = ActionStatus.APPROVED.value
    action.reviewed_by = reviewer
    action.reviewed_at = datetime.utcnow()
    action.review_notes = notes
    
    # Update batch counts if part of a batch
    if action.batch_id:
        await _update_batch_counts(session, action.batch_id)
    
    logger.info(f"Action {action_id} approved by {reviewer}")
    
    # Log trace for action approval
    try:
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_AGENT_CONTEXT,
            prompt_key=f"agent_approve_{action.action_type}",
        )
        await trace.start()
        trace.set_title(f"Action Approved: {action.title}")
        await trace.log_info(
            f"Human approved {action.action_type} action",
            {
                "action_id": str(action_id),
                "action_type": action.action_type,
                "title": action.title,
                "reviewer": reviewer,
                "notes": notes,
            }
        )
        await trace.complete(success=True)
    except Exception as e:
        logger.warning(f"Failed to log action approval trace: {e}")
    
    return action


async def reject_action(
    session: AsyncSession,
    action_id: UUID,
    reviewer: str,
    notes: Optional[str] = None,
) -> AgentAction:
    """Reject an action."""
    result = await session.execute(
        select(AgentAction).where(AgentAction.id == action_id)
    )
    action = result.scalar_one_or_none()
    
    if not action:
        raise ValueError(f"Action {action_id} not found")
    
    if action.status != ActionStatus.PENDING.value:
        raise ValueError(f"Action is not pending (status: {action.status})")
    
    action.status = ActionStatus.REJECTED.value
    action.reviewed_by = reviewer
    action.reviewed_at = datetime.utcnow()
    action.review_notes = notes
    
    # Update batch counts if part of a batch
    if action.batch_id:
        await _update_batch_counts(session, action.batch_id)
    
    logger.info(f"Action {action_id} rejected by {reviewer}")
    
    # Log trace for action rejection
    try:
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_AGENT_CONTEXT,
            prompt_key=f"agent_reject_{action.action_type}",
        )
        await trace.start()
        trace.set_title(f"Action Rejected: {action.title}")
        await trace.log_warning(
            f"Human rejected {action.action_type} action",
            {
                "action_id": str(action_id),
                "action_type": action.action_type,
                "title": action.title,
                "reviewer": reviewer,
                "reason": notes,
            }
        )
        await trace.complete(success=True)
    except Exception as e:
        logger.warning(f"Failed to log action rejection trace: {e}")
    
    return action


async def approve_batch(
    session: AsyncSession,
    batch_id: UUID,
    reviewer: str,
    notes: Optional[str] = None,
) -> ActionBatch:
    """Approve all pending actions in a batch."""
    result = await session.execute(
        select(AgentAction).where(
            and_(
                AgentAction.batch_id == batch_id,
                AgentAction.status == ActionStatus.PENDING.value
            )
        )
    )
    actions = result.scalars().all()
    
    for action in actions:
        action.status = ActionStatus.APPROVED.value
        action.reviewed_by = reviewer
        action.reviewed_at = datetime.utcnow()
        action.review_notes = notes
    
    # Update batch
    result = await session.execute(
        select(ActionBatch).where(ActionBatch.id == batch_id)
    )
    batch = result.scalar_one_or_none()
    if batch:
        batch.status = "approved"
        batch.reviewed_by = reviewer
        batch.reviewed_at = datetime.utcnow()
    
    logger.info(f"Batch {batch_id} approved by {reviewer} ({len(actions)} actions)")
    
    return batch


async def _update_batch_counts(session: AsyncSession, batch_id: UUID):
    """Update action counts for a batch."""
    result = await session.execute(
        select(ActionBatch).where(ActionBatch.id == batch_id)
    )
    batch = result.scalar_one_or_none()
    
    if not batch:
        return
    
    # Count actions by status
    result = await session.execute(
        select(AgentAction).where(AgentAction.batch_id == batch_id)
    )
    actions = result.scalars().all()
    
    batch.action_count = len(actions)
    batch.pending_count = sum(1 for a in actions if a.status == ActionStatus.PENDING.value)
    batch.approved_count = sum(1 for a in actions if a.status == ActionStatus.APPROVED.value)
    batch.rejected_count = sum(1 for a in actions if a.status == ActionStatus.REJECTED.value)
    
    # Update batch status
    if batch.pending_count == 0:
        if batch.approved_count == batch.action_count:
            batch.status = "approved"
        elif batch.rejected_count == batch.action_count:
            batch.status = "rejected"
        else:
            batch.status = "partial"


# =============================================================================
# ACTION EXECUTION
# =============================================================================

async def execute_approved_actions(session: AsyncSession, limit: int = 10) -> List[Dict[str, Any]]:
    """Execute approved actions that haven't been executed yet."""
    result = await session.execute(
        select(AgentAction)
        .where(AgentAction.status == ActionStatus.APPROVED.value)
        .order_by(AgentAction.reviewed_at)
        .limit(limit)
    )
    actions = result.scalars().all()
    
    results = []
    for action in actions:
        # Create trace for execution
        trace = None
        try:
            trace = ChatTraceLogger(
                session,
                context_type=GROWTH_AGENT_CONTEXT,
                prompt_key=f"agent_execute_{action.action_type}",
            )
            await trace.start()
            trace.set_title(f"Executing: {action.title}")
            
            await trace.log_info(
                f"Starting execution of {action.action_type}",
                {
                    "action_id": str(action.id),
                    "action_type": action.action_type,
                    "title": action.title,
                    "approved_by": action.reviewed_by,
                }
            )
            
            execution_result = await _execute_action(session, action)
            action.status = ActionStatus.EXECUTED.value
            action.executed_at = datetime.utcnow()
            action.execution_result = execution_result
            results.append({
                "action_id": str(action.id),
                "action_type": action.action_type,
                "success": True,
                "result": execution_result,
            })
            logger.info(f"Executed action {action.id}: {action.action_type}")
            
            await trace.log_info(
                f"Successfully executed {action.action_type}",
                {"result": execution_result}
            )
            await trace.complete(success=True)
            
        except Exception as e:
            action.status = ActionStatus.FAILED.value
            action.executed_at = datetime.utcnow()
            action.error_message = str(e)
            results.append({
                "action_id": str(action.id),
                "action_type": action.action_type,
                "success": False,
                "error": str(e),
            })
            logger.error(f"Failed to execute action {action.id}: {e}")
            
            if trace:
                await trace.log_error(
                    f"Failed to execute {action.action_type}: {str(e)}",
                    {"action_id": str(action.id), "error": str(e)}
                )
                await trace.complete(success=False, error=str(e))
    
    return results


async def _execute_action(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Execute a single action based on its type."""
    action_type = action.action_type
    payload = action.payload or {}
    
    # Lead-related actions
    if action_type == ActionType.UPDATE_LEAD_STAGE.value:
        return await _execute_update_lead_stage(session, action)
    
    elif action_type == ActionType.CREATE_LEAD.value:
        return await _execute_create_lead(session, action)
    
    elif action_type == ActionType.ENRICH_LEAD.value:
        return await _execute_enrich_lead(session, action)
    
    # Signal-related actions
    elif action_type == ActionType.QUALIFY_SIGNAL.value:
        return await _execute_qualify_signal(session, action)
    
    elif action_type == ActionType.DISMISS_SIGNAL.value:
        return await _execute_dismiss_signal(session, action)
    
    # Content/outreach actions (these would integrate with browser-use)
    elif action_type in [
        ActionType.SEND_EMAIL.value,
        ActionType.SEND_LINKEDIN_MESSAGE.value,
        ActionType.SEND_TWITTER_DM.value,
        ActionType.POST_LINKEDIN.value,
        ActionType.POST_TWITTER.value,
        ActionType.POST_REDDIT.value,
        ActionType.REPLY_TO_THREAD.value,
    ]:
        # These would execute via browser-use
        return await _execute_browser_action(session, action)
    
    # Playbook actions
    elif action_type == ActionType.GENERATE_ARTIFACT.value:
        return await _execute_generate_artifact(session, action)

    elif action_type == ActionType.ATTIO_CREATE_TASK.value:
        return await _execute_attio_create_task(session, action)
    
    else:
        raise ValueError(f"Unknown action type: {action_type}")


async def execute_action(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Public wrapper for executing a single action."""
    return await _execute_action(session, action)


async def _execute_attio_create_task(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Create a follow-up task in Attio for the connected business workspace."""
    payload = action.payload or {}
    raw_business_profile_id = (
        payload.get("business_profile_id")
        or (action.context or {}).get("business_profile_id")
        or (action.context or {}).get("businessProfileId")
    )
    if not raw_business_profile_id:
        raise ValueError("Attio task action is missing business_profile_id")

    try:
        business_profile_id = UUID(str(raw_business_profile_id))
    except Exception as exc:
        raise ValueError("Attio task action has an invalid business_profile_id") from exc

    record_id = str(payload.get("record_id") or payload.get("attio_record_id") or "").strip()
    title = str(payload.get("title") or payload.get("task_title") or "").strip()
    due_in_days = int(payload.get("due_in_days") or 3)
    company_name = str(payload.get("company_name") or payload.get("target_name") or "").strip() or None

    client = await get_business_attio_client(session, business_profile_id=business_profile_id)
    try:
        task = await client.create_followup_task(
            record_id=record_id,
            title=title,
            due_in_days=due_in_days,
        )
    except AttioClientError as exc:
        raise ValueError(exc.message) from exc

    return {
        "provider": "attio",
        "task_id": task.task_id,
        "title": task.title,
        "url": task.url,
        "record_id": record_id,
        "company_name": company_name,
    }


async def _execute_update_lead_stage(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Update a lead's pipeline stage."""
    payload = action.payload
    lead_id = action.target_id
    new_stage = payload.get("stage")
    
    result = await session.execute(
        select(GrowthLead).where(GrowthLead.id == lead_id)
    )
    lead = result.scalar_one_or_none()
    
    if not lead:
        raise ValueError(f"Lead {lead_id} not found")
    
    old_stage = lead.stage
    lead.stage = new_stage
    
    # Add to activity log
    activity = lead.activity_log or []
    activity.append({
        "action": "stage_changed",
        "timestamp": datetime.utcnow().isoformat(),
        "by": "agent",
        "notes": f"Stage changed from {old_stage} to {new_stage}. Reason: {action.reasoning}",
    })
    lead.activity_log = activity
    
    return {"lead_id": str(lead_id), "old_stage": old_stage, "new_stage": new_stage}


async def _execute_create_lead(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Create a new lead."""
    payload = action.payload
    context = action.context or {}
    raw_business_profile_id = payload.get("business_profile_id") or context.get("business_profile_id")
    business_profile_id = None
    if raw_business_profile_id:
        try:
            business_profile_id = UUID(str(raw_business_profile_id))
        except Exception:
            logger.warning("Ignoring invalid business_profile_id on agent lead creation", extra={"value": raw_business_profile_id})

    lead = GrowthLead(
        business_profile_id=business_profile_id,
        name=payload.get("name"),
        email=payload.get("email"),
        linkedin_url=payload.get("linkedin_url"),
        company_name=payload.get("company_name"),
        job_title=payload.get("job_title"),
        stage=PipelineStage.QUALIFIED.value,
        notes=f"Created by agent. Reason: {action.reasoning}",
        tags=["agent-created"],
    )
    
    session.add(lead)
    await session.flush()
    
    return {"lead_id": str(lead.id), "name": lead.name}


async def _execute_enrich_lead(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Trigger lead enrichment."""
    from app.services.signal_to_lead import search_linkedin_profile
    
    lead_id = action.target_id
    result = await session.execute(
        select(GrowthLead).where(GrowthLead.id == lead_id)
    )
    lead = result.scalar_one_or_none()
    
    if not lead:
        raise ValueError(f"Lead {lead_id} not found")
    
    # Trigger enrichment (simplified - would use full enrichment service)
    lead.enrichment_status = "in_progress"
    
    return {"lead_id": str(lead_id), "status": "enrichment_started"}


async def _execute_qualify_signal(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Qualify a signal."""
    signal_id = action.target_id
    result = await session.execute(
        select(DemandSignal).where(DemandSignal.id == signal_id)
    )
    signal = result.scalar_one_or_none()
    
    if not signal:
        raise ValueError(f"Signal {signal_id} not found")
    
    signal.stage = PipelineStage.QUALIFIED.value
    
    return {"signal_id": str(signal_id), "stage": "qualified"}


async def _execute_dismiss_signal(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Dismiss a signal."""
    signal_id = action.target_id
    result = await session.execute(
        select(DemandSignal).where(DemandSignal.id == signal_id)
    )
    signal = result.scalar_one_or_none()
    
    if not signal:
        raise ValueError(f"Signal {signal_id} not found")
    
    signal.dismissed = True
    signal.dismissed_reason = action.reasoning
    
    return {"signal_id": str(signal_id), "dismissed": True}


async def _execute_browser_action(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Execute an action via browser-use."""
    from app.services.growth_worker import execute_growth_browser_task
    
    payload = action.payload
    action_type = action.action_type
    
    # Build prompt based on action type
    if action_type == ActionType.SEND_LINKEDIN_MESSAGE.value:
        prompt = f"""Send a LinkedIn message:
        
To: {payload.get('to')}
Profile URL: {payload.get('profile_url')}

Message:
{payload.get('message')}

Instructions:
1. Go to the profile URL
2. Click "Message" button
3. Type and send the message
4. Confirm message was sent
"""
        platform = "linkedin"
    
    elif action_type == ActionType.POST_LINKEDIN.value:
        prompt = f"""Post to LinkedIn:

Content:
{payload.get('content')}

Instructions:
1. Go to LinkedIn home
2. Click "Start a post"
3. Paste the content
4. Click "Post"
5. Confirm post was published
"""
        platform = "linkedin"
    
    elif action_type == ActionType.REPLY_TO_THREAD.value:
        prompt = f"""Reply to a thread:

Thread URL: {payload.get('url')}

Reply:
{payload.get('content')}

Instructions:
1. Go to the thread URL
2. Find the reply/comment box
3. Type the reply
4. Submit
5. Confirm reply was posted
"""
        platform = payload.get("platform", "reddit")
    
    else:
        prompt = f"Execute action: {action_type}\nPayload: {payload}"
        platform = "general"
    
    # Execute via browser
    result = await execute_growth_browser_task(
        prompt=prompt,
        task_name=action_type,
        platform=platform,
        use_auth=True,
    )
    
    return {"browser_result": result}


async def _execute_generate_artifact(session: AsyncSession, action: AgentAction) -> Dict[str, Any]:
    """Generate a GTM artifact."""
    # This would integrate with artifact generation service
    payload = action.payload
    
    return {
        "artifact_type": payload.get("artifact_type"),
        "status": "generation_queued",
    }


# =============================================================================
# AGENT ACTION SUGGESTIONS (AI-driven)
# =============================================================================

async def suggest_actions_for_signal(
    session: AsyncSession,
    signal_id: UUID,
) -> List[Dict[str, Any]]:
    """
    Use AI to suggest actions for a signal.
    
    Returns list of suggested actions with reasoning.
    """
    from app.services.playbook_generator import call_kimi_k2
    
    result = await session.execute(
        select(DemandSignal).where(DemandSignal.id == signal_id)
    )
    signal = result.scalar_one_or_none()
    
    if not signal:
        return []
    
    system_prompt = """You are a B2B sales strategist analyzing demand signals.
Your task is to suggest the best actions to take on this signal.

Return your suggestions as a JSON array of actions."""

    user_prompt = f"""Analyze this signal and suggest actions:

**Source:** {signal.source}
**Title:** {signal.title}
**Content:** {signal.content[:500] if signal.content else 'N/A'}
**Author:** {signal.author or 'Unknown'}
**Pain Points Detected:** {signal.pain_points or []}
**Buying Triggers:** {signal.buying_triggers or []}
**Urgency Score:** {signal.urgency_score or 0}
**Sentiment:** {signal.sentiment or 'neutral'}

Suggest 2-3 actions. For each action, provide:
1. action_type: One of [qualify_signal, dismiss_signal, create_lead, send_linkedin_message, reply_to_thread]
2. title: Human-readable title
3. reasoning: Why this action
4. confidence: Your confidence (0-1)
5. priority: low, medium, high, or urgent

Return as JSON:
[
  {{
    "action_type": "create_lead",
    "title": "Create lead from high-intent signal",
    "reasoning": "Author mentioned budget and asked for recommendations, indicating buying intent",
    "confidence": 0.85,
    "priority": "high",
    "payload": {{"name": "...", "source_signal_id": "..."}}
  }},
  ...
]"""

    try:
        result = await call_kimi_k2(system_prompt, user_prompt, temperature=0.5)
        
        if isinstance(result, list):
            return result
        elif isinstance(result, dict) and "actions" in result:
            return result["actions"]
        else:
            return []
            
    except Exception as e:
        logger.error(f"Failed to suggest actions: {e}")
        return []
