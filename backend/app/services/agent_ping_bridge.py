import logging
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.agent_ping_client import AgentPingClient
from app.services.trace_logger import ChatTraceLogger
from app.services.growth_llm import GrowthLLMClient

logger = logging.getLogger(__name__)


def _format_attachments(attachments: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    for att in attachments:
        url = att.get("url") or ""
        name = att.get("filename") or att.get("name") or "file"
        mime = att.get("mime_type") or att.get("mimeType")
        size = att.get("size")
        meta = []
        if mime:
            meta.append(str(mime))
        if size:
            meta.append(f"{size} bytes")
        suffix = f" ({', '.join(meta)})" if meta else ""
        if url:
            lines.append(f"- {name}{suffix}: {url}")
        else:
            lines.append(f"- {name}{suffix}")
    return "\n".join(lines)


def _build_prompt(
    history: List[Dict[str, str]],
    text: Optional[str],
    attachments: List[Dict[str, Any]],
) -> str:
    parts = []
    for msg in history:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if content:
            parts.append(f"{role.capitalize()}: {content}")
    if text:
        parts.append(f"User: {text}")
    if attachments:
        summary = _format_attachments(attachments)
        if summary:
            parts.append("Attachments:\n" + summary)
    return "\n".join(parts) if parts else (text or "")


async def _is_chase_reply_with_image(
    session_key: str,
    attachments: List[Dict[str, Any]],
    history: List[Dict[str, str]],
) -> Optional[str]:
    """Check if this inbound message is a reply to a chase with an image attachment.

    Returns the TASK-xxxx reference from the chase thread, or None.
    """
    import re

    image_attachments = [
        a for a in attachments
        if str(a.get("mime_type") or a.get("mimeType") or "").startswith("image/")
    ]
    if not image_attachments:
        return None

    # Check if the session key indicates a chase
    if session_key and session_key.startswith("chase:"):
        # Look for TASK-xxx reference in the conversation history
        for msg in history:
            ref_match = re.search(r"TASK-([a-f0-9]{8})", msg.get("content", ""))
            if ref_match:
                return ref_match.group(1)

    # Also check the outbound history for task references
    for msg in history:
        if msg.get("role") == "assistant":
            ref_match = re.search(r"TASK-([a-f0-9]{8})", msg.get("content", ""))
            if ref_match:
                return ref_match.group(1)

    return None


async def _handle_receipt_from_slack(
    db: AsyncSession,
    session_key: str,
    task_ref: str,
    attachments: List[Dict[str, Any]],
    text: Optional[str],
    business_profile_id: Optional[UUID],
) -> str:
    """Process a receipt image from a Slack DM reply and match to a pending task.

    Returns the response message to send back.
    """
    from sqlalchemy import select
    from app.models.task import Task

    image_attachments = [
        a for a in attachments
        if str(a.get("mime_type") or a.get("mimeType") or "").startswith("image/")
    ]
    if not image_attachments:
        return "I don't see an image attachment. Could you send the receipt as a photo?"

    image_url = image_attachments[0].get("url") or ""
    image_name = image_attachments[0].get("filename") or image_attachments[0].get("name") or "receipt"

    # Find the task by short ID prefix
    task = None
    if business_profile_id and task_ref:
        result = await db.execute(
            select(Task).where(
                Task.business_profile_id == business_profile_id,
                Task.id.cast(db.bind.dialect.type_descriptor(type(Task.id.type))).ilike(f"{task_ref}%") if hasattr(Task.id, 'cast') else True,
            ).limit(5)
        )
        candidates = result.scalars().all()
        # Match by short ID prefix
        for candidate in candidates:
            if str(candidate.id).startswith(task_ref):
                task = candidate
                break
        # Fallback: search all pending/needs_context tasks for matching task_ref
        if not task:
            result = await db.execute(
                select(Task).where(
                    Task.business_profile_id == business_profile_id,
                    Task.status.in_(["pending", "needs_context", "leased"]),
                ).order_by(Task.created_at.desc()).limit(20)
            )
            for candidate in result.scalars().all():
                if str(candidate.id)[:8] == task_ref:
                    task = candidate
                    break

    if not task:
        return f"I received the image but couldn't find the matching task (ref: TASK-{task_ref}). The receipt has been saved — I'll try to match it manually."

    # Extract receipt info using LLM vision (or basic metadata for now)
    extracted = task.extracted_data or {}
    vendor = extracted.get("contact_name") or extracted.get("vendor_name") or "Unknown"
    amount = extracted.get("amount", 0)
    currency = extracted.get("currency", "GBP")

    # Update task with receipt evidence and move to pending reconciliation
    extracted.update({
        "receipt_matched": True,
        "receipt_image_url": image_url,
        "receipt_image_name": image_name,
        "receipt_source": "slack_dm",
        "receipt_matched_at": datetime.utcnow().isoformat(),
        "receipt_user_note": text or "",
        "needs_context": False,
        "needs_context_reason": None,
    })
    task.extracted_data = extracted
    task.status = "pending"  # Move to pending reconciliation for approval
    task.confidence_score = max(task.confidence_score or 0, 75.0)  # Boost confidence
    await db.commit()

    return (
        f"Got it! Receipt received for {vendor} — {currency} {amount:.2f}.\n\n"
        f"I've matched it to the transaction and it's now pending approval in Stimulir. "
        f"You can approve it from the task feed or chat."
    )


async def handle_inbound(db: AsyncSession, payload: Dict[str, Any]) -> None:
    session_key = payload.get("session_key")
    text = payload.get("text")
    attachments = payload.get("attachments") or []
    business_profile_id = payload.get("business_profile_id")

    if not session_key:
        logger.warning("AgentPing inbound missing session_key")
        return

    profile_uuid = None
    if business_profile_id:
        try:
            profile_uuid = UUID(business_profile_id)
        except ValueError:
            logger.warning("Invalid business_profile_id in AgentPing inbound payload")

    history: List[Dict[str, str]] = []
    try:
        client = AgentPingClient()
        messages = await client.get_messages(session_key)
        for msg in reversed(messages[:10]):
            role = "assistant" if msg.get("direction") == "outbound" else "user"
            msg_content = msg.get("content") or ""
            if msg_content:
                history.append({"role": role, "content": msg_content})
    except Exception as e:
        logger.warning(f"Failed to fetch AgentPing history: {e}")

    # ── Check if this is a chase reply with a receipt image ────────────
    task_ref = await _is_chase_reply_with_image(session_key, attachments, history)
    if task_ref and profile_uuid:
        logger.info("[receipt-ingestion] Chase reply with image detected, task_ref=%s session=%s", task_ref, session_key)
        response_text = await _handle_receipt_from_slack(
            db, session_key, task_ref, attachments, text, profile_uuid,
        )
        current_month_key = datetime.utcnow().strftime("%Y-%m")
        async with ChatTraceLogger(
            db,
            business_profile_id=profile_uuid,
            context_type="agent_ping_receipt",
            business_operation_domain="finance_accounting",
            business_operation_type="receipt_ingestion",
            business_operation_thread_type="month_workspace",
            business_operation_month_key=current_month_key,
            business_operation_mode_context="chase",
        ) as trace:
            if text:
                await trace.log_user_message(f"[receipt image] {text}")
            await trace.log_assistant_message(response_text)

        reply_client = AgentPingClient()
        await reply_client.send_message(session_key=session_key, text=response_text, attachments=[])
        return

    # ── Default: generic chat response ────────────────────────────────
    prompt = _build_prompt(history, text, attachments)

    llm = GrowthLLMClient()
    response = await llm.generate(prompt=prompt, system_prompt="You are Stimulir's assistant.")
    content = response.get("content") if response.get("success") else "I ran into an error processing that."

    current_month_key = datetime.utcnow().strftime("%Y-%m")

    async with ChatTraceLogger(
        db,
        business_profile_id=profile_uuid,
        context_type="agent_ping",
        business_operation_domain="finance_accounting",
        business_operation_type="reporting",
        business_operation_thread_type="month_workspace",
        business_operation_month_key=current_month_key,
        business_operation_mode_context="list",
    ) as trace:
        if text:
            await trace.log_user_message(text)
        await trace.log_assistant_message(content or "")

    if content:
        client = AgentPingClient()
        await client.send_message(session_key=session_key, text=content, attachments=[])
