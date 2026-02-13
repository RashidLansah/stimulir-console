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


async def handle_inbound(db: AsyncSession, payload: Dict[str, Any]) -> None:
    session_key = payload.get("session_key")
    text = payload.get("text")
    attachments = payload.get("attachments") or []
    business_profile_id = payload.get("business_profile_id")

    if not session_key:
        logger.warning("AgentPing inbound missing session_key")
        return

    history: List[Dict[str, str]] = []
    try:
        client = AgentPingClient()
        messages = await client.get_messages(session_key)
        for msg in reversed(messages[:10]):
            role = "assistant" if msg.get("direction") == "outbound" else "user"
            content = msg.get("content") or ""
            if content:
                history.append({"role": role, "content": content})
    except Exception as e:
        logger.warning(f"Failed to fetch AgentPing history: {e}")

    prompt = _build_prompt(history, text, attachments)

    llm = GrowthLLMClient()
    response = await llm.generate(prompt=prompt, system_prompt="You are Stimulir's assistant.")
    content = response.get("content") if response.get("success") else "I ran into an error processing that."

    profile_uuid = None
    if business_profile_id:
        try:
            profile_uuid = UUID(business_profile_id)
        except ValueError:
            logger.warning("Invalid business_profile_id in AgentPing inbound payload")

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
