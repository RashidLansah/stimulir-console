import logging
import re
import html
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.communication import CommunicationRouteLink
from app.services.agent_ping_client import AgentPingClient
from app.services.communication_channels import resolve_communication_route, upsert_communication_route_link
from app.services.context_studio_artifacts import normalize_chat_markdown_content, strip_artifact_markup_for_stream
from app.services.trace_logger import ChatTraceLogger
from app.services.growth_llm import GrowthLLMClient

logger = logging.getLogger(__name__)
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_OPEN_THINK_TAG_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)

if TYPE_CHECKING:
    from app.models.agent_trace import AgentChat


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


def _strip_think_tags(content: Optional[str]) -> str:
    value = str(content or "")
    value = _THINK_TAG_RE.sub("", value)
    value = _OPEN_THINK_TAG_RE.sub("", value)
    return value.strip()


async def _load_recent_comm_history(
    db: AsyncSession,
    chat: "AgentChat | None",
    session_key: str,
    limit: int = 10,
) -> List[Dict[str, str]]:
    history: List[Dict[str, str]] = []

    if chat is not None and hasattr(db, "execute"):
        from app.models.agent_trace import AgentMessage, MessageRole

        result = await db.execute(
            select(AgentMessage.role, AgentMessage.content)
            .where(
                AgentMessage.chat_id == chat.id,
                AgentMessage.role.in_([MessageRole.USER, MessageRole.ASSISTANT]),
            )
            .order_by(AgentMessage.sequence_number.desc())
            .limit(limit)
        )
        rows = list(reversed(result.all()))
        for role, content in rows:
            msg_content = _strip_think_tags(content or "")
            if msg_content:
                role_value = role.value if hasattr(role, "value") else str(role)
                history.append({"role": str(role_value), "content": msg_content})

    if history:
        return history

    try:
        client = AgentPingClient()
        messages = await client.get_messages(session_key)
        for msg in reversed(messages[:limit]):
            role = "assistant" if msg.get("direction") == "outbound" else "user"
            msg_content = _strip_think_tags(msg.get("content") or "")
            if msg_content:
                history.append({"role": role, "content": msg_content})
    except Exception as exc:
        logger.warning("Failed to fetch AgentPing history: %s", exc)

    return history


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

    # ── Accounting categorisation: fetch chart of accounts + tax codes ──
    accounting_ctx: Dict[str, Any] = {}
    try:
        from app.services.finance_ingestion import (
            _accounting_context,
            _apply_accounting_context,
            _extract_invoice_details,
        )

        # Determine the accounting provider from the task's source connection
        provider_name = ""
        if task.source_connection_id:
            from app.models.integration import IntegrationConnection
            conn_result = await db.execute(
                select(IntegrationConnection.provider).where(
                    IntegrationConnection.id == task.source_connection_id,
                )
            )
            conn_row = conn_result.scalar_one_or_none()
            if conn_row:
                provider_name = str(conn_row).strip()

        if not provider_name:
            # Fallback: find any active accounting connection for this business
            from app.models.integration import IntegrationConnection, ConnectionStatus
            conn_result = await db.execute(
                select(IntegrationConnection).where(
                    IntegrationConnection.business_profile_id == business_profile_id,
                    IntegrationConnection.provider.in_(["xero", "quickbooks", "free_agent"]),
                    IntegrationConnection.status == ConnectionStatus.ACTIVE.value,
                    IntegrationConnection.enabled.is_(True),
                ).limit(1)
            )
            conn = conn_result.scalar_one_or_none()
            if conn:
                provider_name = str(conn.provider).strip()
                task.source_connection_id = conn.id

        if provider_name and business_profile_id:
            ctx = await _accounting_context(
                db=db,
                business_profile_id=str(business_profile_id),
                provider=provider_name,
                extracted=extracted,
                source_connection_uuid=task.source_connection_id,
            )
            if ctx:
                accounting_ctx = ctx
                result_meta: Dict[str, Any] = extracted.get("ingestion_result_meta") or {}
                _apply_accounting_context(
                    extracted=extracted,
                    result_meta=result_meta,
                    ctx=ctx,
                    evidence_doc_ids=[],
                )
                extracted["ingestion_result_meta"] = result_meta

                # Extract and apply invoice details (account_code, tax_code, category)
                invoice_details = _extract_invoice_details(extracted)
                if invoice_details:
                    for key in ("account_code", "account_name", "category", "category_name", "tax_code"):
                        if invoice_details.get(key):
                            extracted[key] = invoice_details[key]

                logger.info(
                    "[receipt-ingestion] Accounting context applied: matched=%s invoice_matched=%s accounts=%d taxes=%d",
                    ctx.get("matched"), ctx.get("invoice_matched"),
                    ctx.get("account_code_catalog_count", 0), ctx.get("tax_code_catalog_count", 0),
                )
    except Exception as exc:
        logger.warning("[receipt-ingestion] Accounting categorisation failed: %s", exc)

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
    # Boost confidence when accounting categorisation succeeded
    if extracted.get("account_code") and extracted.get("tax_code"):
        confidence = min(confidence + 5.0, 99.0)
    if accounting_ctx.get("invoice_matched"):
        confidence = min(confidence + 5.0, 99.0)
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

    # Accounting categorisation summary
    categorisation_line = ""
    account_code = extracted.get("account_code")
    account_name = extracted.get("account_name") or extracted.get("category_name") or extracted.get("category")
    tax_code = extracted.get("tax_code")
    if account_code or account_name or tax_code:
        cat_parts = []
        if account_name:
            cat_parts.append(f"Account: {account_name}")
        elif account_code:
            cat_parts.append(f"Account: {account_code}")
        if tax_code:
            cat_parts.append(f"Tax: {tax_code}")
        if accounting_ctx.get("invoice_matched"):
            cat_parts.append("Invoice matched in accounting system")
        categorisation_line = f"\n\nCategorised as: {' · '.join(cat_parts)}"

    return (
        f"Got it! Receipt received for {receipt_vendor} — {receipt_currency} {receipt_amount}{extra_str}.{categorisation_line}\n\n"
        f"I've matched it to the transaction and extracted the details. "
        f"It's now pending approval in Stimulir with {confidence:.0f}% confidence."
    )


DOMAIN_ALIASES: Dict[str, str] = {
    "finance": "finance_ops",
    "finance_ops": "finance_ops",
    "accounting": "finance_ops",
    "engineering": "engineering_ops",
    "engineering_ops": "engineering_ops",
    "dev": "engineering_ops",
    "growth": "growth_ops",
    "growth_ops": "growth_ops",
    "sales": "growth_ops",
}

DOMAIN_LABELS: Dict[str, str] = {
    "finance_ops": "Finance",
    "engineering_ops": "Engineering",
    "growth_ops": "Growth",
}

DOMAIN_SYSTEM_PROMPTS: Dict[str, str] = {
    "finance_ops": "You are Stimulir's finance assistant. Focus on accounting, invoices, expenses, reconciliation, and financial reporting.",
    "engineering_ops": "You are Stimulir's engineering assistant. Focus on code reviews, sprint planning, deployments, and technical tasks.",
    "growth_ops": "You are Stimulir's growth assistant. Focus on leads, signals, pipeline, outreach, and market intelligence.",
}

CHANNEL_RESPONSE_CONTRACTS: Dict[str, str] = {
    "slack": (
        "You are replying in Slack. Use only Slack-friendly chat text.\n"
        "- Do NOT output HTML, SVG, XML, JSON artifacts, antArtifact tags, code fences, or inline widgets.\n"
        "- Use a short opening sentence plus flat bullets.\n"
        "- Use lightweight markdown only: *bold* labels and simple bullets.\n"
        "- Never include raw <div>, <table>, sendPrompt(), or JavaScript.\n"
        "- If the desktop/web experience would normally render a widget, summarize the same insight in prose and bullets."
    ),
    "whatsapp": (
        "You are replying in WhatsApp. Use concise plain text only.\n"
        "- Do NOT output HTML, SVG, XML, JSON artifacts, antArtifact tags, tables, or code fences.\n"
        "- Keep replies short, scannable, and mobile-friendly.\n"
        "- Use plain bullets and short paragraphs only.\n"
        "- If a desktop/web skill would normally render a widget, convert it into a short textual summary."
    ),
    "telegram": (
        "You are replying in Telegram. Use concise markdown-friendly chat text.\n"
        "- Do NOT output HTML widgets, SVG, XML, JSON artifacts, antArtifact tags, tables, or code fences.\n"
        "- Keep headings, bullets, and emphasis simple so the message remains Telegram-safe.\n"
        "- If a desktop/web skill would normally render a widget, summarize it in prose and bullets."
    ),
}


def parse_command(text: str) -> tuple[Optional[str], Optional[str], str]:
    """Parse a command from the first line of a message.

    Supports both `!command` and `/command` prefixes. The `!` prefix is preferred
    because Slack intercepts `/` as native slash commands before they reach the bot.

    Returns (command, arg, remaining_text). If no command, returns (None, None, original_text).
    """
    raw = (text or "").strip()
    if not raw or (not raw.startswith("!") and not raw.startswith("/")):
        return None, None, raw
    first_line, _, rest = raw.partition("\n")
    parts = first_line.strip().split(maxsplit=1)
    # Normalize: strip the prefix character, keep as /command internally
    command = "/" + parts[0].lstrip("!/").lower()
    arg = parts[1].strip() if len(parts) > 1 else None
    return command, arg, rest.strip()


def derive_session_key(
    *,
    provider: str,
    peer_id: str | None = None,
    peer_kind: str | None = None,
    thread_id: str | None = None,
    agent_id: str | None = None,
) -> str | None:
    provider_norm = str(provider or "").strip().lower()
    peer_norm = str(peer_id or "").strip()
    thread_norm = str(thread_id or "").strip()
    peer_kind_norm = str(peer_kind or "").strip().lower()
    agent_norm = str(agent_id or "").strip() or "main"

    if not provider_norm or not peer_norm:
        return None

    if provider_norm == "slack":
        is_dm = peer_kind_norm == "dm" or peer_norm.startswith("D")
        if is_dm:
            if thread_norm:
                return f"agent:{agent_norm}:slack:dm:{peer_norm}:thread:{thread_norm}"
            return f"agent:{agent_norm}:slack:dm:{peer_norm}"
        if thread_norm:
            return f"agent:{agent_norm}:slack:channel:{peer_norm}:thread:{thread_norm}"
        return f"agent:{agent_norm}:slack:channel:{peer_norm}"

    parts = [provider_norm, peer_norm]
    if thread_norm:
        parts.append(thread_norm)
    return "comm:" + ":".join(parts)


async def _resolve_inbound_route_context(
    db: AsyncSession,
    *,
    provider: str,
    text: str | None,
    business_profile_id: UUID | None,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
) -> tuple[Any, CommunicationRouteLink | None, UUID | None]:
    resolved = await resolve_communication_route(
        db,
        provider=provider,
        account_id=account_id,
        peer_id=peer_id,
        thread_id=thread_id,
        text=text,
    )

    profile_uuid = business_profile_id
    if profile_uuid is None and resolved.business_profile_id:
        try:
            profile_uuid = UUID(str(resolved.business_profile_id))
        except ValueError:
            logger.warning("Invalid business_profile_id from resolved communication route")

    route_link: CommunicationRouteLink | None = None
    if resolved.route_link_id:
        try:
            route_link = await db.get(CommunicationRouteLink, UUID(str(resolved.route_link_id)))
        except Exception:
            route_link = None

    return resolved, route_link, profile_uuid


async def _ensure_scoped_route_link(
    db: AsyncSession,
    *,
    provider: str,
    business_profile_id: UUID | None,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
    resolved: Any,
    route_link: CommunicationRouteLink | None,
    ops_domain: str,
    source: str,
) -> CommunicationRouteLink | None:
    if business_profile_id is None:
        return route_link
    return await upsert_communication_route_link(
        db,
        provider=provider,
        business_profile_id=business_profile_id,
        account_id=account_id,
        peer_id=peer_id,
        thread_id=thread_id,
        user_id=(str(route_link.user_id) if route_link and route_link.user_id else resolved.user_id),
        ops_domain=ops_domain,
        agent_id=((route_link.agent_id if route_link and route_link.agent_id else resolved.agent_id) or "main"),
        priority=(route_link.priority if route_link is not None else 25 if thread_id else 20 if peer_id else 10),
        enabled=True,
        metadata={
            "source": source,
            "ops_domain": ops_domain,
        },
    )


async def _find_or_create_comm_session(
    db: AsyncSession,
    *,
    session_key: str,
    provider: str,
    business_profile_id: Optional[UUID],
    ops_domain: str = "finance_ops",
) -> "AgentChat":
    """Find an existing AgentChat for this communication session, or create one."""
    from sqlalchemy import select
    from app.models.agent_trace import AgentChat

    result = await db.execute(
        select(AgentChat).where(
            AgentChat.communication_session_key == session_key,
            AgentChat.status == "running",
        ).order_by(AgentChat.created_at.desc()).limit(1)
    )
    existing = result.scalar_one_or_none()
    if existing:
        return existing

    # Create new session
    chat = AgentChat(
        business_profile_id=business_profile_id,
        communication_session_key=session_key,
        communication_provider=provider,
        context_type="agent_ping",
        status="running",
        title=f"{DOMAIN_LABELS.get(ops_domain, 'Chat')} — {provider.title()}",
    )
    db.add(chat)
    await db.flush()
    return chat


async def _list_recent_sessions(
    db: AsyncSession,
    *,
    business_profile_id: Optional[UUID],
    provider: str,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    """List recent communication sessions for a business + provider."""
    from sqlalchemy import select
    from app.models.agent_trace import AgentChat

    query = select(AgentChat).where(
        AgentChat.communication_provider == provider,
        AgentChat.communication_session_key.isnot(None),
    )
    if business_profile_id:
        query = query.where(AgentChat.business_profile_id == business_profile_id)
    query = query.order_by(AgentChat.created_at.desc()).limit(limit)

    result = await db.execute(query)
    sessions = result.scalars().all()
    return [
        {
            "id": str(s.id)[:8],
            "title": s.title or "Untitled",
            "session_key": s.communication_session_key,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "status": s.status,
        }
        for s in sessions
    ]


def _format_command_response(command: str, arg: Optional[str], result: str, provider: str) -> str:
    """Format a command response appropriate for the platform."""
    return result  # Plain text for all platforms; Slack blocks can be added later


def _html_fragment_to_text(fragment: str) -> str:
    text = re.sub(r"<\s*br\s*/?>", "\n", str(fragment or ""), flags=re.IGNORECASE)
    text = re.sub(
        r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote|table|thead|tbody|tfoot|ul|ol)\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    out: List[str] = []
    pending_blank = False
    for line in lines:
        if line:
            if pending_blank and out:
                out.append("")
            out.append(line)
            pending_blank = False
        elif out:
            pending_blank = True
    return "\n".join(out).strip()


def _rendered_html_to_markdownish(rendered_html: str) -> str:
    source = str(rendered_html or "").strip()
    if not source:
        return ""

    table_pattern = re.compile(r"<table\b[^>]*>[\s\S]*?</table>", flags=re.IGNORECASE)

    def _table_to_markdown(match: re.Match[str]) -> str:
        table_html = match.group(0)
        row_matches = re.findall(r"<tr\b[^>]*>([\s\S]*?)</tr>", table_html, flags=re.IGNORECASE)
        rows: List[List[str]] = []
        for row_html in row_matches:
            cells = re.findall(r"<t[hd]\b[^>]*>([\s\S]*?)</t[hd]>", row_html, flags=re.IGNORECASE)
            parsed = [_html_fragment_to_text(cell) for cell in cells]
            if parsed:
                rows.append(parsed)
        if not rows:
            return "\n\n"
        col_count = max(len(row) for row in rows)
        lines = [
            "| " + " | ".join((rows[0] + [""] * max(0, col_count - len(rows[0])))[:col_count]) + " |",
            "| " + " | ".join(["---"] * col_count) + " |",
        ]
        for row in rows[1:]:
            padded = (row + [""] * max(0, col_count - len(row)))[:col_count]
            lines.append("| " + " | ".join(padded) + " |")
        return "\n\n" + "\n".join(lines) + "\n\n"

    with_tables = table_pattern.sub(_table_to_markdown, source)
    with_headings = re.sub(
        r"<h([1-6])\b[^>]*>([\s\S]*?)</h\1>",
        lambda m: f"\n\n{'#' * int(m.group(1))} {_html_fragment_to_text(m.group(2))}\n\n",
        with_tables,
        flags=re.IGNORECASE,
    )
    with_lists = re.sub(
        r"<li\b[^>]*>([\s\S]*?)</li>",
        lambda m: f"\n- {_html_fragment_to_text(m.group(1))}\n",
        with_headings,
        flags=re.IGNORECASE,
    )
    return _html_fragment_to_text(with_lists)


def _sanitize_channel_response(provider: str, content: str) -> str:
    surface = str(provider or "").strip().lower()
    cleaned = _strip_think_tags(content or "")
    cleaned = strip_artifact_markup_for_stream(cleaned).strip()
    if not cleaned:
        return ""

    if surface in {"slack", "whatsapp", "telegram"}:
        if re.search(r"<\s*(div|section|table|style|svg|html|body|main|header|footer|article|aside|nav|h[1-6]|p|ul|ol|li)\b", cleaned, flags=re.IGNORECASE):
            cleaned = _rendered_html_to_markdownish(cleaned)
        cleaned = re.sub(r"(?i)^\s*```(?:html|xml|svg|jsx?|tsx?)?\s*$", "", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"(?i)^\s*```\s*$", "", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"(?im)^\s*<\s*/?\s*(script|style)\b[^>]*>.*$", "", cleaned)
        cleaned = re.sub(r"(?im)^\s*function\s+\w+\s*\([^)]*\)\s*\{.*$", "", cleaned)
        cleaned = re.sub(r"(?im)^\s*(const|let|var)\s+\w+\s*=.*$", "", cleaned)
        cleaned = re.sub(r"(?im)\bsendPrompt\s*\([^)]*\)", "", cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        cleaned = normalize_chat_markdown_content(cleaned)
    return cleaned.strip()


async def handle_inbound(db: AsyncSession, payload: Dict[str, Any]) -> None:
    provider = payload.get("channel") or payload.get("provider") or "slack"
    account_id = payload.get("account_id")
    peer_id = payload.get("peer_id") or payload.get("channel_id")
    thread_id = payload.get("thread_id")
    peer_kind = payload.get("peer_kind")
    text = payload.get("text")
    attachments = payload.get("attachments") or []
    business_profile_id = payload.get("business_profile_id")
    send_route = {
        "channel": provider,
        "account_id": account_id,
        "peer_id": peer_id,
        "thread_id": thread_id,
    }

    session_key = payload.get("session_key") or derive_session_key(
        provider=provider,
        peer_id=peer_id,
        peer_kind=peer_kind,
        thread_id=thread_id,
        agent_id=payload.get("agent_id") or "main",
    )

    if not session_key:
        logger.warning("AgentPing inbound missing session_key")
        return

    profile_uuid = None
    if business_profile_id:
        try:
            profile_uuid = UUID(business_profile_id)
        except ValueError:
            logger.warning("Invalid business_profile_id in AgentPing inbound payload")

    # ── Parse commands (/domain, /new, /sessions, /help) ────────────
    command, arg, remaining_text = parse_command(text or "")

    resolved_route, route_link, profile_uuid = await _resolve_inbound_route_context(
        db,
        provider=provider,
        text=text,
        business_profile_id=profile_uuid,
        account_id=account_id,
        peer_id=peer_id,
        thread_id=thread_id,
    )
    payload["business_profile_id"] = str(profile_uuid) if profile_uuid else business_profile_id

    # Resolve ops_domain — from command, route link, or default
    ops_domain = "finance_ops"
    if route_link is not None:
        route_metadata = dict(route_link.metadata_json or {})
        ops_domain = str(route_link.ops_domain or route_metadata.get("ops_domain") or ops_domain)

    # Handle / commands
    if command == "/domain":
        new_domain = DOMAIN_ALIASES.get((arg or "").lower().strip())
        if not new_domain:
            valid = ", ".join(sorted(DOMAIN_ALIASES.keys()))
            response = f"Unknown domain '{arg}'. Valid options: {valid}"
        else:
            ops_domain = new_domain
            try:
                route_link = await _ensure_scoped_route_link(
                    db,
                    provider=provider,
                    business_profile_id=profile_uuid,
                    account_id=account_id,
                    peer_id=peer_id,
                    thread_id=thread_id,
                    resolved=resolved_route,
                    route_link=route_link,
                    ops_domain=new_domain,
                    source="agent_ping_inbound_command",
                )
                await db.commit()
            except Exception as exc:
                logger.warning("Failed to update route domain: %s", exc)
            label = DOMAIN_LABELS.get(new_domain, new_domain)
            response = f"Switched to {label} workspace. I'll now focus on {label.lower()} tasks and operations."

        client = AgentPingClient()
        await client.send_message(session_key=session_key, text=response, attachments=[], **send_route)
        if not remaining_text:
            return
        text = remaining_text  # Process the rest of the message

    elif command == "/new":
        # Create a new session — update session_key with timestamp
        new_domain = DOMAIN_ALIASES.get((arg or "").lower().strip()) or ops_domain
        ops_domain = new_domain
        try:
            route_link = await _ensure_scoped_route_link(
                db,
                provider=provider,
                business_profile_id=profile_uuid,
                account_id=account_id,
                peer_id=peer_id,
                thread_id=thread_id,
                resolved=resolved_route,
                route_link=route_link,
                ops_domain=new_domain,
                source="agent_ping_inbound_command",
            )
            await db.commit()
        except Exception as exc:
            logger.warning("Failed to persist scoped route domain during /new: %s", exc)
        label = DOMAIN_LABELS.get(new_domain, new_domain)
        response = f"Started a new {label} session. What would you like to work on?"
        client = AgentPingClient()
        await client.send_message(session_key=session_key, text=response, attachments=[], **send_route)
        # Close the old session and let the next message create a new one
        try:
            from sqlalchemy import select as _select
            from app.models.agent_trace import AgentChat
            old_result = await db.execute(
                _select(AgentChat).where(
                    AgentChat.communication_session_key == session_key,
                    AgentChat.status == "running",
                )
            )
            for old_chat in old_result.scalars().all():
                old_chat.complete(success=True)
            await db.commit()
        except Exception:
            pass
        if not remaining_text:
            return
        text = remaining_text

    elif command == "/sessions":
        sessions = await _list_recent_sessions(
            db, business_profile_id=profile_uuid, provider=provider,
        )
        if not sessions:
            response = "No recent sessions found."
        else:
            lines = ["Recent sessions:"]
            for i, s in enumerate(sessions, 1):
                lines.append(f"{i}. {s['title']} — {s['id']}")
            response = "\n".join(lines)
        client = AgentPingClient()
        await client.send_message(session_key=session_key, text=response, attachments=[], **send_route)
        return

    elif command == "/help":
        response = (
            "Available commands:\n"
            "!domain <finance|engineering|growth> — Switch workspace domain\n"
            "!new [domain] — Start a fresh session\n"
            "!sessions — List recent sessions\n"
            "!help — Show this help\n\n"
            "Tip: Use ! prefix in Slack (/ is reserved for Slack commands)"
        )
        client = AgentPingClient()
        await client.send_message(session_key=session_key, text=response, attachments=[], **send_route)
        return

    comm_chat = await _find_or_create_comm_session(
        db,
        session_key=session_key,
        provider=provider,
        business_profile_id=profile_uuid,
        ops_domain=ops_domain,
    )
    history = await _load_recent_comm_history(db, comm_chat, session_key=session_key)

    # ── Chase session: receipt ingestion + LLM-driven conversation ────
    is_chase = session_key and session_key.startswith("chase:")

    if is_chase:
        task_ref = await _is_chase_reply_with_image(session_key, attachments, history)
        receipt_context = ""
        if task_ref and profile_uuid:
            logger.info("[receipt-ingestion] Chase reply with image detected, task_ref=%s session=%s", task_ref, session_key)
            receipt_result = await _handle_receipt_from_slack(
                db, session_key, task_ref, attachments, text, profile_uuid,
            )
            receipt_context = f"\n\n[SYSTEM: Receipt was processed. Result: {receipt_result}]"

        skill_block = ""
        try:
            from app.services.skill_loader import _load_all_skills, get_skill_context_block
            skills = _load_all_skills()
            chase_skill = skills.get("invoice_chase")
            if chase_skill:
                skill_block = get_skill_context_block(chase_skill)
        except Exception:
            pass

        chase_prompt = _build_prompt(history, text, attachments)
        if receipt_context:
            chase_prompt += receipt_context

        system_prompt = (
            "You are Stimulir's finance assistant in a Slack DM chase thread. "
            "You previously sent a chase message asking for a missing receipt/invoice. "
            "Respond naturally to the user's reply using the conversation history.\n\n"
            f"{CHANNEL_RESPONSE_CONTRACTS.get(provider, '')}\n\n"
            f"{skill_block}"
        )

        llm = GrowthLLMClient()
        response = await llm.generate(prompt=chase_prompt, system_prompt=system_prompt)
        content = _sanitize_channel_response(
            provider,
            response.get("content") if response.get("success") else "I ran into an error processing that."
        )

        current_month_key = datetime.utcnow().strftime("%Y-%m")
        async with ChatTraceLogger(
            db,
            existing_chat=comm_chat,
            close_chat_on_complete=False,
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
                session_key=session_key, text=content, attachments=[], reply_to=reply_to, **send_route,
            )
        return

    # ── Default: domain-aware chat response ──────────────────────────

    # Load domain-specific skill if relevant
    skill_block = ""
    try:
        from app.services.skill_loader import match_and_format_skill
        matched_block, _ = await match_and_format_skill(
            user_message=text or "",
            domain=ops_domain,
            response_surface=provider,
        )
        if matched_block:
            skill_block = matched_block
    except Exception:
        pass

    prompt = _build_prompt(history, text, attachments)

    domain_system = DOMAIN_SYSTEM_PROMPTS.get(ops_domain, "You are Stimulir's assistant.")
    channel_contract = CHANNEL_RESPONSE_CONTRACTS.get(provider, "")
    prompt_parts = [domain_system]
    if channel_contract:
        prompt_parts.append(channel_contract)
    if skill_block:
        prompt_parts.append(skill_block)
    system_prompt = "\n\n".join(part for part in prompt_parts if part)

    llm = GrowthLLMClient()
    response = await llm.generate(prompt=prompt, system_prompt=system_prompt)
    content = _sanitize_channel_response(
        provider,
        response.get("content") if response.get("success") else "I ran into an error processing that."
    )

    # Map ops_domain to business operation domain
    biz_op_domain = {
        "finance_ops": "finance_accounting",
        "engineering_ops": "engineering",
        "growth_ops": "growth",
    }.get(ops_domain, "finance_accounting")

    current_month_key = datetime.utcnow().strftime("%Y-%m")
    async with ChatTraceLogger(
        db,
        existing_chat=comm_chat,
        close_chat_on_complete=False,
        business_profile_id=profile_uuid,
        context_type="agent_ping",
        business_operation_domain=biz_op_domain,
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
        await client.send_message(session_key=session_key, text=content, attachments=[], **send_route)
