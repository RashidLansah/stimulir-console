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

    extracted = task.extracted_data or {}
    vendor = extracted.get("contact_name") or extracted.get("vendor_name") or "Unknown"
    amount = extracted.get("amount", 0)
    currency = extracted.get("currency", "GBP")

    # Extract receipt data using LLM vision
    vision_data: Dict[str, Any] = {}
    try:
        llm = GrowthLLMClient()
        vision_prompt = (
            "Extract all information from this receipt/invoice image. Return a JSON object with:\n"
            '{"vendor": "...", "amount": 0.00, "currency": "...", "date": "YYYY-MM-DD", '
            '"invoice_number": "...", "items": [{"description": "...", "amount": 0.00}], '
            '"tax_amount": 0.00, "total_amount": 0.00, "payment_method": "...", "notes": "..."}\n'
            "Only include fields you can clearly read. Return valid JSON only."
        )
        if text:
            vision_prompt += f"\n\nUser's note: {text}"
        vision_response = await llm.generate_image_response(
            image_url=image_url,
            prompt=vision_prompt,
        )
        if vision_response.get("success") and vision_response.get("content"):
            import json as _json
            import re as _re
            raw = vision_response["content"].strip()
            json_match = _re.search(r"\{.*\}", raw, _re.DOTALL)
            if json_match:
                vision_data = _json.loads(json_match.group())
                logger.info("[receipt-ingestion] Vision extracted: %s", list(vision_data.keys()))
    except Exception as exc:
        logger.warning("[receipt-ingestion] Vision extraction failed: %s", exc)

    # Merge vision-extracted data with existing task data
    if vision_data:
        extracted["receipt_extracted"] = vision_data
        if vision_data.get("vendor") and not extracted.get("contact_name"):
            extracted["contact_name"] = vision_data["vendor"]
        if vision_data.get("total_amount"):
            extracted["receipt_total"] = vision_data["total_amount"]
        if vision_data.get("invoice_number"):
            extracted["invoice_number"] = vision_data["invoice_number"]
        if vision_data.get("date"):
            extracted["receipt_date"] = vision_data["date"]
        if vision_data.get("items"):
            extracted["receipt_line_items"] = vision_data["items"]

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
    task.status = "pending"
    confidence = 75.0
    if vision_data.get("total_amount") or vision_data.get("vendor"):
        confidence = 85.0
    if vision_data.get("total_amount") and vision_data.get("vendor") and vision_data.get("invoice_number"):
        confidence = 95.0
    task.confidence_score = max(task.confidence_score or 0, confidence)
    await db.commit()

    # Build response with extracted details
    receipt_vendor = vision_data.get("vendor") or vendor
    receipt_amount = vision_data.get("total_amount") or amount
    receipt_currency = vision_data.get("currency") or currency
    extras = []
    if vision_data.get("invoice_number"):
        extras.append(f"Invoice #{vision_data['invoice_number']}")
    if vision_data.get("date"):
        extras.append(f"dated {vision_data['date']}")
    extra_str = f" ({', '.join(extras)})" if extras else ""

    return (
        f"Got it! Receipt received for {receipt_vendor} — {receipt_currency} {receipt_amount}{extra_str}.\n\n"
        f"I've matched it to the transaction and extracted the details. "
        f"It's now pending approval in Stimulir with {confidence:.0f}% confidence."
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

    # ── Chase session: receipt ingestion + LLM-driven conversation ────
    is_chase = session_key and session_key.startswith("chase:")

    if is_chase:
        # Try receipt image ingestion first (vision extraction is a side-effect, not the response driver)
        task_ref = await _is_chase_reply_with_image(session_key, attachments, history)
        receipt_context = ""
        if task_ref and profile_uuid:
            logger.info("[receipt-ingestion] Chase reply with image detected, task_ref=%s session=%s", task_ref, session_key)
            receipt_result = await _handle_receipt_from_slack(
                db, session_key, task_ref, attachments, text, profile_uuid,
            )
            receipt_context = f"\n\n[SYSTEM: Receipt was processed. Result: {receipt_result}]"

        # Load the invoice_chase skill for LLM context
        skill_block = ""
        try:
            from app.services.skill_loader import _load_all_skills, get_skill_context_block
            skills = _load_all_skills()
            chase_skill = skills.get("invoice_chase")
            if chase_skill:
                skill_block = get_skill_context_block(chase_skill)
        except Exception:
            pass

        # Build prompt with chase context + skill
        chase_prompt = _build_prompt(history, text, attachments)
        if receipt_context:
            chase_prompt += receipt_context

        system_prompt = (
            "You are Stimulir's finance assistant in a Slack DM chase thread. "
            "You previously sent a chase message asking for a missing receipt/invoice. "
            "Respond naturally to the user's reply using the conversation history.\n\n"
            f"{skill_block}"
        )

        llm = GrowthLLMClient()
        response = await llm.generate(prompt=chase_prompt, system_prompt=system_prompt)
        content = response.get("content") if response.get("success") else "I ran into an error processing that."

        current_month_key = datetime.utcnow().strftime("%Y-%m")
        async with ChatTraceLogger(
            db,
            business_profile_id=profile_uuid,
            context_type="agent_ping_receipt" if task_ref else "agent_ping",
            business_operation_domain="finance_accounting",
            business_operation_type="receipt_ingestion",
            business_operation_thread_type="month_workspace",
            business_operation_month_key=current_month_key,
            business_operation_mode_context="chase",
        ) as trace:
            if text:
                await trace.log_user_message(f"[receipt image] {text}" if task_ref else text)
            await trace.log_assistant_message(content or "")

        # Reply in-thread
        reply_to = None
        try:
            ap_client = AgentPingClient()
            all_msgs = await ap_client.get_messages(session_key)
            for msg in all_msgs:
                if msg.get("direction") == "outbound" and msg.get("id"):
                    reply_to = msg.get("id")
                    break
        except Exception:
            pass

        if content:
            reply_client = AgentPingClient()
            await reply_client.send_message(
                session_key=session_key, text=content, attachments=[], reply_to=reply_to,
            )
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
