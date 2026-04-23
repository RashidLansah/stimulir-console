import logging
import re
import html
import hashlib
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.communication import CommunicationRouteLink, SlackWorkspaceMember
from app.models.user import ProfileMember, User
from app.services.agent_ping_client import AgentPingClient
from app.services.communication_channels import resolve_communication_route, upsert_communication_route_link
from app.services.context_studio_artifacts import normalize_chat_markdown_content, strip_artifact_markup_for_stream
from app.services.trace_logger import ChatTraceLogger
from app.services.growth_llm import GrowthLLMClient
from app.services.ops_domains import DOMAIN_ALIASES, DOMAIN_LABELS, DOMAIN_SYSTEM_PROMPTS
from app.services.workspace_runtime_identity import (
    build_workspace_coding_prompt_pack,
    build_workspace_runtime_identity_block,
    infer_engineering_coding_intent,
)
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator

logger = logging.getLogger(__name__)
_MAX_SLACK_PROGRESS_UPDATES = 4
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_OPEN_THINK_TAG_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)
_SLACK_USER_MENTION_RE = re.compile(r"<@[A-Z0-9][A-Z0-9._-]*(?:\|[^>]+)?>")
# Slack special mentions render like user tokens and should not influence domain/runtime routing.
_SLACK_SPECIAL_MENTION_RE = re.compile(r"<!(?:channel|here|everyone)(?:\|[^>]+)?>", re.IGNORECASE)
_ENGINEERING_WORKSPACE_HINT_RE = re.compile(
    r"\b("
    r"repo|repository|codebase|code|branch|commit|pull request|pr|diff|tests?|"
    r"implement|implementation|fix|patch|debug|refactor|ship|linear|issue|ticket|task"
    r")\b",
    re.IGNORECASE,
)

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
        "receipt_matched_at": datetime.now(timezone.utc).isoformat(),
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


def _domain_from_message_text(text: str | None) -> str | None:
    normalized = re.sub(r"[^a-z0-9_]+", " ", str(text or "").lower())
    tokens = normalized.split()
    for token in tokens:
        if token in DOMAIN_ALIASES:
            return DOMAIN_ALIASES[token]
    return None


def _ops_domain_base_path(ops_domain: str | None) -> str:
    normalized = str(ops_domain or "").strip().lower()
    if normalized == "engineering_ops":
        return "/ops/engineering"
    if normalized == "growth_ops":
        return "/ops/growth"
    return "/ops/finance"


def _continue_in_stimulir_url(
    *,
    chat_id: UUID | str | None,
    ops_domain: str,
    month_key: str | None = None,
) -> str:
    configured_base = str(getattr(settings, "CONSOLE_PUBLIC_ORIGIN", "") or "") or str(
        getattr(settings, "APP_BASE_URL", "") or ""
    )
    if configured_base:
        base = configured_base.rstrip("/")
    else:
        base = "http://localhost:5174"
        logger.warning("CONSOLE_PUBLIC_ORIGIN/APP_BASE_URL is not configured; Slack continue URL will use localhost")
    if not chat_id:
        return base
    params = {
        "thread": "workspace",
        "session": str(chat_id),
        "source": "slack",
    }
    resolved_month = str(month_key or "").strip()
    if resolved_month:
        params["month"] = resolved_month
    return f"{base}{_ops_domain_base_path(ops_domain)}/chat?{urlencode(params)}"


def _continue_in_stimulir_blocks(text: str, url: str) -> list[Dict[str, Any]]:
    if not url:
        return []
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": text,
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Continue in Stimulir"},
                    "url": url,
                    "action_id": "continue_in_stimulir",
                }
            ],
        },
    ]


def _is_slack_channel_mention(
    *,
    provider: str,
    peer_id: str | None,
    peer_kind: str | None,
    text: str | None,
    payload: Dict[str, Any],
) -> bool:
    if str(provider or "").strip().lower() != "slack":
        return False
    peer_norm = str(peer_id or "").strip()
    peer_kind_norm = str(peer_kind or "").strip().lower()
    if not peer_norm or peer_kind_norm == "dm" or peer_norm.startswith("D"):
        return False
    return _payload_has_slack_app_mention(payload) or bool(_SLACK_USER_MENTION_RE.search(str(text or "")))


def _slack_audit_metadata(
    *,
    payload: Dict[str, Any],
    provider: str,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
    session_key: str,
    route_link: CommunicationRouteLink | None,
    resolved_route: Any,
    ops_domain: str,
    continue_url: str | None = None,
) -> Dict[str, Any]:
    event = _slack_event(payload)
    sender_user_id = _slack_sender_user_id(payload)
    return {
        "source": "slack",
        "provider": provider,
        "account_id": account_id,
        "peer_id": peer_id,
        "thread_id": thread_id,
        "communication_session_key": session_key,
        "ops_domain": ops_domain,
        "route_link_id": str(route_link.id) if route_link is not None and getattr(route_link, "id", None) else None,
        "route_owner_user_id": (
            str(route_link.user_id)
            if route_link is not None and route_link.user_id
            else str(getattr(resolved_route, "user_id", "") or "") or None
        ),
        "slack_sender_user_id": str(sender_user_id or "") or None,
        "slack_event_ts": payload.get("event_ts") or payload.get("ts") or event.get("event_ts") or event.get("ts"),
        "continue_url": continue_url,
    }


def _slack_event(payload: Dict[str, Any]) -> Dict[str, Any]:
    event = payload.get("event")
    return event if isinstance(event, dict) else {}


def _slack_sender_user_id(payload: Dict[str, Any]) -> str:
    event = _slack_event(payload)
    sender_user_id = (
        payload.get("sender_user_id")
        or payload.get("slack_user_id")
        or payload.get("user_id")
        or payload.get("user")
        or event.get("user")
    )
    return str(sender_user_id or "").strip()


def _slack_team_id(payload: Dict[str, Any], account_id: str | None) -> str:
    event = _slack_event(payload)
    team_id = (
        payload.get("team_id")
        or payload.get("team")
        or event.get("team_id")
        or event.get("team")
        or account_id
    )
    return str(team_id or "").strip()


async def _slack_sender_profile_member_user_id(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    account_id: str | None,
    payload: Dict[str, Any],
) -> UUID | None:
    slack_user_id = _slack_sender_user_id(payload)
    team_id = _slack_team_id(payload, account_id)
    if not slack_user_id or not team_id:
        return None

    result = await db.execute(
        select(User.id)
        .join(ProfileMember, ProfileMember.user_id == User.id)
        .join(
            SlackWorkspaceMember,
            and_(
                SlackWorkspaceMember.business_profile_id == ProfileMember.profile_id,
                func.lower(SlackWorkspaceMember.email) == func.lower(User.email),
            ),
        )
        .where(
            ProfileMember.profile_id == business_profile_id,
            SlackWorkspaceMember.business_profile_id == business_profile_id,
            SlackWorkspaceMember.team_id == team_id,
            SlackWorkspaceMember.slack_user_id == slack_user_id,
            SlackWorkspaceMember.is_bot.is_(False),
            SlackWorkspaceMember.is_deleted.is_(False),
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


def _payload_has_slack_app_mention(payload: Dict[str, Any]) -> bool:
    event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
    containers = [payload, event]
    for item in containers:
        for key in ("event_type", "type", "message_type", "slack_event_type"):
            if str(item.get(key) or "").strip().lower() == "app_mention":
                return True
        for key in ("app_mention", "bot_mentioned", "mentions_bot", "is_app_mention"):
            value = item.get(key)
            if value is True or str(value or "").strip().lower() in {"1", "true", "yes"}:
                return True
    return False


def _strip_slack_user_mentions(text: str | None) -> str:
    cleaned = _SLACK_USER_MENTION_RE.sub("", str(text or ""))
    cleaned = _SLACK_SPECIAL_MENTION_RE.sub("", cleaned)
    cleaned = re.sub(r"^[\s:,\-–—]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _is_engineering_slack_channel_mention(
    *,
    provider: str,
    peer_id: str | None,
    peer_kind: str | None,
    ops_domain: str,
    text: str | None,
    payload: Dict[str, Any],
    route_has_domain: bool,
    mentioned_domain: str | None = None,
) -> bool:
    """Return true when a Slack channel mention should enter EngineeringOps.

    Precedence is deliberate: an explicit non-engineering domain wins, then
    Engineering-scoped routes or mentions win, then unscoped routes may use
    repo/code/task wording as an Engineering hint.
    """
    raw_text = str(text or "")
    if not _is_slack_channel_mention(
        provider=provider,
        peer_id=peer_id,
        peer_kind=peer_kind,
        text=raw_text,
        payload=payload,
    ):
        return False

    mentioned_domain_norm = str(mentioned_domain or "").strip().lower()
    if mentioned_domain_norm and mentioned_domain_norm != "engineering_ops":
        return False

    ops_domain_norm = str(ops_domain or "").strip().lower()
    if ops_domain_norm == "engineering_ops" or mentioned_domain_norm == "engineering_ops":
        return True

    if route_has_domain:
        return False

    return bool(_ENGINEERING_WORKSPACE_HINT_RE.search(_strip_slack_user_mentions(raw_text)))


def _slack_engineering_chat_session_id(
    *,
    business_profile_id: UUID,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
    session_key: str,
) -> str:
    source = "|".join(
        [
            str(business_profile_id),
            str(account_id or ""),
            str(peer_id or ""),
            str(thread_id or ""),
            str(session_key or ""),
        ]
    )
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:20]
    return f"slack-eng:{str(business_profile_id).replace('-', '')[:12]}:{digest}"


def _repo_alias_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _repo_entry_aliases(entry: Dict[str, Any]) -> list[str]:
    aliases: list[str] = []
    for key in ("full_name", "repo_full_name", "repo", "name", "label", "alias", "display_name"):
        value = str(entry.get(key) or "").strip()
        if value:
            aliases.append(value)
    for value in entry.get("aliases") or []:
        alias = str(value or "").strip()
        if alias:
            aliases.append(alias)
    name = str(entry.get("name") or "").strip()
    if name:
        aliases.extend([name.replace("-", " "), name.replace("_", " ")])
        name_tail = re.split(r"[-_\s]+", name)
        if len(name_tail) > 1 and len(name_tail[-1]) >= 3:
            aliases.append(name_tail[-1])
    return list(dict.fromkeys(alias for alias in aliases if alias))


def _repo_entry_matches_text(entry: Dict[str, Any], text: str) -> bool:
    raw_text = str(text or "").lower()
    normalized_text = f" {_repo_alias_text(text)} "
    for alias in _repo_entry_aliases(entry):
        alias_raw = str(alias or "").strip().lower()
        alias_norm = _repo_alias_text(alias)
        if not alias_norm:
            continue
        if "/" in alias_raw and alias_raw in raw_text:
            return True
        if f" {alias_norm} " in normalized_text:
            return True
        if f" {alias_norm} repo " in normalized_text or f" {alias_norm} repository " in normalized_text:
            return True
    return False


async def _resolve_slack_engineering_repo_hint(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID | None,
    text: str,
) -> str:
    if "github.com/" in str(text or "").lower():
        return ""

    try:
        from app.models.engineering_ops import EngineeringIntegrationConfig
    except Exception:
        return ""

    try:
        base_stmt = (
            select(EngineeringIntegrationConfig)
            .where(
                EngineeringIntegrationConfig.business_profile_id == business_profile_id,
                EngineeringIntegrationConfig.provider == "github_mcp",
                EngineeringIntegrationConfig.enabled.is_(True),
            )
            .order_by(EngineeringIntegrationConfig.updated_at.desc())
        )
        rows: list[Any] = []
        if owner_user_id is not None:
            owner_result = await db.execute(
                base_stmt.where(EngineeringIntegrationConfig.owner_user_id == owner_user_id).limit(5)
            )
            rows.extend(owner_result.scalars().all())

        result = await db.execute(base_stmt.limit(10))
        rows.extend(result.scalars().all())

        seen_config_ids: set[str] = set()
        repos: list[Dict[str, Any]] = []
        seen_repos: set[str] = set()
        for row in rows:
            row_id = str(getattr(row, "id", "") or "")
            if row_id and row_id in seen_config_ids:
                continue
            if row_id:
                seen_config_ids.add(row_id)
            config = row.config if isinstance(getattr(row, "config", None), dict) else {}
            for entry in config.get("repos") or []:
                if not isinstance(entry, dict):
                    continue
                owner = str(entry.get("owner") or "").strip()
                name = str(entry.get("name") or "").strip()
                if not owner or not name:
                    continue
                full_name = f"{owner}/{name}"
                full_key = full_name.lower()
                if full_key in seen_repos:
                    continue
                seen_repos.add(full_key)
                repos.append({**entry, "owner": owner, "name": name, "full_name": full_name})

        if not repos:
            return ""

        matches = [repo for repo in repos if _repo_entry_matches_text(repo, text)]
        if not matches and len(repos) == 1 and re.search(r"\brepos?(itory)?\b", text, re.IGNORECASE):
            matches = repos

        unique_matches = {repo["full_name"].lower(): repo for repo in matches}
        if len(unique_matches) != 1:
            return ""

        repo = next(iter(unique_matches.values()))
        return (
            "Stimulir resolved the Slack repository reference to "
            f"https://github.com/{repo['full_name']} from the connected GitHub integration."
        )
    except Exception as exc:
        logger.debug("Slack EngineeringOps repo hint resolution failed: %s", exc)
        return ""


def _iter_sse_payloads(chunk: str) -> list[Dict[str, Any]]:
    payloads: list[Dict[str, Any]] = []
    for block in str(chunk or "").split("\n\n"):
        data_lines = []
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if not data_lines:
            continue
        data = "\n".join(data_lines).strip()
        if not data or data == "[DONE]":
            continue
        try:
            decoded = json.loads(data)
        except json.JSONDecodeError:
            decoded = {"type": "item.delta", "data": {"delta": data}}
        if isinstance(decoded, dict):
            payloads.append(decoded)
    return payloads


def _stream_payload_text(payload: Dict[str, Any]) -> str:
    event_type = str(payload.get("type") or "").strip()
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    if event_type == "item.delta":
        return str(data.get("delta") or payload.get("delta") or "")
    if event_type == "item.completed":
        content = payload.get("content")
        if isinstance(content, str):
            return content
        item = data.get("item") if isinstance(data.get("item"), dict) else payload.get("item")
        if not isinstance(item, dict):
            return ""
        parts: list[str] = []
        item_content = item.get("content")
        if isinstance(item_content, list):
            for part in item_content:
                if isinstance(part, dict) and str(part.get("type") or "") == "text":
                    text = part.get("text")
                    if isinstance(text, str):
                        parts.append(text)
        return "".join(parts)
    return ""


def _stream_payload_error(payload: Dict[str, Any]) -> str:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    return str(
        payload.get("error")
        or data.get("message")
        or data.get("error")
        or ""
    ).strip()


def _status_payload_text(payload: Dict[str, Any]) -> str:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    for key in ("message", "text", "status", "summary", "label", "phase"):
        value = payload.get(key) if payload.get(key) is not None else data.get(key)
        text = str(value or "").strip()
        if text:
            return text
    return ""


async def _handle_engineering_slack_mention(
    db: AsyncSession,
    *,
    payload: Dict[str, Any],
    session_key: str,
    send_route: Dict[str, Any],
    provider: str,
    account_id: str | None,
    peer_id: str | None,
    thread_id: str | None,
    text: str | None,
    attachments: List[Dict[str, Any]],
    business_profile_id: UUID | None,
    resolved_route: Any,
    route_link: CommunicationRouteLink | None,
    comm_chat: "AgentChat | None",
) -> None:
    cleaned_text = _strip_slack_user_mentions(text)
    client = AgentPingClient()

    if not cleaned_text:
        await client.send_message(
            session_key=session_key,
            text="Mention me with an EngineeringOps task, repo, issue, or PR to start a code-runtime session.",
            attachments=[],
            **send_route,
        )
        return

    owner_user_raw = (
        str(route_link.user_id)
        if route_link is not None and route_link.user_id
        else str(getattr(resolved_route, "user_id", "") or "")
    )
    owner_user_id: UUID | None = None
    try:
        owner_user_id = UUID(owner_user_raw)
    except Exception:
        owner_user_id = None

    if business_profile_id is None or owner_user_id is None:
        await client.send_message(
            session_key=session_key,
            text=(
                "I couldn't start the EngineeringOps session because this Slack route is not linked "
                "to a Stimulir business profile and user. Connect Slack from the business profile first."
            ),
            attachments=[],
            **send_route,
        )
        return

    try:
        sender_profile_member_user_id = await _slack_sender_profile_member_user_id(
            db,
            business_profile_id=business_profile_id,
            account_id=account_id,
            payload=payload,
        )
    except Exception as exc:
        logger.warning("Failed to verify Slack sender profile membership: %s", exc)
        sender_profile_member_user_id = None
    if sender_profile_member_user_id is None:
        await client.send_message(
            session_key=session_key,
            text=(
                "I couldn't start the EngineeringOps session because your Slack account is not linked "
                "to a Stimulir user on this business profile. Ask a profile admin to add you and sync Slack members."
            ),
            attachments=[],
            **send_route,
        )
        return

    chat_id = getattr(comm_chat, "id", None)
    if chat_id is None:
        await client.send_message(
            session_key=session_key,
            text="I couldn't start the EngineeringOps session because the Slack conversation was not persisted yet.",
            attachments=[],
            **send_route,
        )
        return

    current_month_key = datetime.now(timezone.utc).strftime("%Y-%m")
    continue_url = _continue_in_stimulir_url(
        chat_id=chat_id,
        ops_domain="engineering_ops",
        month_key=current_month_key,
    )
    if comm_chat is not None:
        comm_chat.context_type = "agent_ping_engineering_workspace"
        comm_chat.title = (getattr(comm_chat, "title", None) or "Engineering — Slack")
        await db.flush()

    chat_session_id = _slack_engineering_chat_session_id(
        business_profile_id=business_profile_id,
        account_id=account_id,
        peer_id=peer_id,
        thread_id=thread_id,
        session_key=session_key,
    )
    coding_intent = infer_engineering_coding_intent(cleaned_text)
    # Slack app mentions are explicit user handoffs from a synced Slack member.
    # Runtime bypass skips per-tool confirmation prompts only after sender
    # membership is verified; route owner/profile scope repo selection and chat access.
    runtime_context: Dict[str, Any] = {
        "business_profile_id": str(business_profile_id),
        "chat_mode": "workspace",
        "sandbox_workspace_path": "/workspace",
        "surface_mode": "slack",
        "thread_type": "slack_channel_mention",
        "chat_session_id": chat_session_id,
        "sessionId": chat_session_id,
        "coding_intent": coding_intent,
        "sandbox_permission_profile": "full",
        "permission_mode": "bypass",
        "communication_session_key": session_key,
        "slack_sender_profile_member_user_id": str(sender_profile_member_user_id),
        "slack": {
            "account_id": account_id,
            "peer_id": peer_id,
            "thread_id": thread_id,
            "event_ts": payload.get("event_ts") or payload.get("ts"),
        },
    }

    repo_hint = await _resolve_slack_engineering_repo_hint(
        db,
        business_profile_id=business_profile_id,
        owner_user_id=owner_user_id,
        text=cleaned_text,
    )

    prompt_parts = [
        "Slack channel mention request for EngineeringOps code-runtime execution.",
        f"Slack request: {cleaned_text}",
    ]
    if repo_hint:
        prompt_parts.append(repo_hint)
    if attachments:
        attachment_summary = _format_attachments(attachments)
        if attachment_summary:
            prompt_parts.append("Slack attachments:\n" + attachment_summary)
    prompt = "\n\n".join(prompt_parts)

    system_prompt = "\n\n".join(
        part
        for part in [
            DOMAIN_SYSTEM_PROMPTS["engineering_ops"],
            CHANNEL_RESPONSE_CONTRACTS.get(provider, ""),
            build_workspace_coding_prompt_pack(coding_intent),
            build_workspace_runtime_identity_block(
                context=runtime_context,
                task_descriptor="Slack EngineeringOps channel mention task",
                extra_rules=(
                    "This request came from a Slack channel mention; work autonomously in the runtime and report concise progress back to the thread.",
                    "If the Slack text references a task, ticket, Linear key, PR, or repository alias, treat it as the task context to pick up for this session.",
                    "Final Slack output must summarize changed files, verification, and delivery links when available.",
                ),
            ),
        ]
        if part
    )

    await client.send_message(
        session_key=session_key,
        text=(
            "Starting an EngineeringOps code-runtime session for this thread. "
            "I'll inspect the repo/task context, work it, verify what I can, and report back here."
        ),
        attachments=[],
        blocks=_continue_in_stimulir_blocks(
            (
                "Starting an EngineeringOps code-runtime session for this thread. "
                "I'll inspect the repo/task context, work it, verify what I can, and report back here."
            ),
            continue_url,
        ),
        **send_route,
    )

    current_user = {
        "id": str(sender_profile_member_user_id),
        "email": str(getattr(resolved_route, "user_email", "") or ""),
    }
    delta_parts: list[str] = []
    completed_parts: list[str] = []
    progress_keys: set[str] = set()
    progress_count = 0
    error_text = ""

    async def send_progress(key: str, message: str) -> None:
        nonlocal progress_count
        if key in progress_keys or progress_count >= _MAX_SLACK_PROGRESS_UPDATES:
            return
        cleaned = _sanitize_channel_response(provider, message)
        if not cleaned:
            return
        progress_keys.add(key)
        progress_count += 1
        await client.send_message(session_key=session_key, text=cleaned, attachments=[], **send_route)

    try:
        async for chunk in workspace_tool_runtime_orchestrator.stream_chat_turn(
            domain="engineering",
            context=runtime_context,
            messages=[{"role": "user", "content": prompt}],
            system_prompt=system_prompt,
            db=db,
            current_user=current_user,
        ):
            for event in _iter_sse_payloads(chunk):
                event_type = str(event.get("type") or "").strip()
                event_text = _stream_payload_text(event)
                if event_type == "item.delta" and event_text:
                    delta_parts.append(event_text)
                    continue
                if event_type == "item.completed" and event_text:
                    completed_parts.append(event_text)
                    continue
                if event_type == "runtime_selected":
                    lane = str(event.get("runtime_label") or event.get("runtime_lane") or "Code Runtime").strip()
                    await send_progress("runtime_selected", f"Selected {lane} for the EngineeringOps session.")
                    continue
                if event_type == "runtime_checkpoint":
                    checkpoint = event.get("checkpoint") if isinstance(event.get("checkpoint"), dict) else {}
                    cwd = str(checkpoint.get("cwd") or checkpoint.get("repo_root") or "").strip()
                    suffix = f" at `{cwd}`" if cwd else ""
                    await send_progress("runtime_checkpoint", f"Code-runtime session is ready{suffix}.")
                    continue
                if event_type == "tool_call_start":
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    tool_name = str(event.get("tool_name") or data.get("tool_name") or "tool").strip()
                    await send_progress(f"tool:{tool_name}", f"Running `{tool_name}` in the workspace.")
                    continue
                if event_type == "status_update":
                    status_text = _status_payload_text(event)
                    if status_text:
                        await send_progress(f"status:{status_text[:40]}", status_text)
                    continue
                if event_type == "error":
                    error_text = _stream_payload_error(event)
                    break
            if error_text:
                break
    except Exception as exc:
        error_text = str(exc) or "EngineeringOps runtime failed."

    final_content = (completed_parts[-1] if completed_parts else "".join(delta_parts)).strip()
    if error_text and not final_content:
        final_content = f"EngineeringOps session could not continue: {error_text}"
    elif error_text:
        final_content = f"{final_content}\n\nRuntime note: {error_text}"
    if not final_content:
        final_content = "EngineeringOps session ended without a runtime response."

    final_content = _sanitize_channel_response(provider, final_content)
    try:
        async with ChatTraceLogger(
            db,
            existing_chat=comm_chat,
            close_chat_on_complete=False,
            business_profile_id=business_profile_id,
            context_type="agent_ping_engineering_workspace",
            business_operation_domain="engineering",
            business_operation_type="workspace_runtime",
            business_operation_thread_type="slack_channel_mention",
            business_operation_month_key=current_month_key,
            business_operation_mode_context="workspace",
        ) as trace:
            user_msg = await trace.log_user_message(cleaned_text)
            user_msg.json_response = _slack_audit_metadata(
                payload=payload,
                provider=provider,
                account_id=account_id,
                peer_id=peer_id,
                thread_id=thread_id,
                session_key=session_key,
                route_link=route_link,
                resolved_route=resolved_route,
                ops_domain="engineering_ops",
                continue_url=continue_url,
            )
            assistant_msg = await trace.log_assistant_message(final_content)
            assistant_msg.json_response = {
                "source": "slack",
                "continue_url": continue_url,
                "ops_domain": "engineering_ops",
            }
    except Exception as exc:
        logger.debug("Slack EngineeringOps trace logging failed: %s", exc)

    if final_content:
        await client.send_message(
            session_key=session_key,
            text=final_content,
            attachments=[],
            blocks=_continue_in_stimulir_blocks(final_content, continue_url),
            **send_route,
        )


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

    slack_channel_mention = _is_slack_channel_mention(
        provider=provider,
        peer_id=peer_id,
        peer_kind=peer_kind,
        text=text,
        payload=payload,
    )
    mentioned_domain = _domain_from_message_text(_strip_slack_user_mentions(text)) if slack_channel_mention else None
    if mentioned_domain:
        ops_domain = mentioned_domain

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
    should_route_engineering_runtime = _is_engineering_slack_channel_mention(
        provider=provider,
        peer_id=peer_id,
        peer_kind=peer_kind,
        ops_domain=ops_domain,
        route_has_domain=bool(getattr(route_link, "ops_domain", None)),
        mentioned_domain=mentioned_domain,
        text=text,
        payload=payload,
    )
    if should_route_engineering_runtime:
        await _handle_engineering_slack_mention(
            db,
            payload=payload,
            session_key=session_key,
            send_route=send_route,
            provider=provider,
            account_id=account_id,
            peer_id=peer_id,
            thread_id=thread_id,
            text=text,
            attachments=attachments,
            business_profile_id=profile_uuid,
            resolved_route=resolved_route,
            route_link=route_link,
            comm_chat=comm_chat,
        )
        return

    if slack_channel_mention:
        label = DOMAIN_LABELS.get(ops_domain, "Ops")
        comm_chat.title = (getattr(comm_chat, "title", None) or f"{label} — Slack")
        if ops_domain == "engineering_ops":
            comm_chat.context_type = "agent_ping_engineering"
        elif ops_domain == "growth_ops":
            comm_chat.context_type = "agent_ping_growth"
        else:
            comm_chat.context_type = "agent_ping_finance"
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

        current_month_key = datetime.now(timezone.utc).strftime("%Y-%m")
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

    current_month_key = datetime.now(timezone.utc).strftime("%Y-%m")
    continue_url = (
        _continue_in_stimulir_url(
            chat_id=getattr(comm_chat, "id", None),
            ops_domain=ops_domain,
            month_key=current_month_key,
        )
        if slack_channel_mention
        else ""
    )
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
            user_msg = await trace.log_user_message(text)
            if slack_channel_mention:
                user_msg.json_response = _slack_audit_metadata(
                    payload=payload,
                    provider=provider,
                    account_id=account_id,
                    peer_id=peer_id,
                    thread_id=thread_id,
                    session_key=session_key,
                    route_link=route_link,
                    resolved_route=resolved_route,
                    ops_domain=ops_domain,
                    continue_url=continue_url,
                )
        assistant_msg = await trace.log_assistant_message(content or "")
        if slack_channel_mention:
            assistant_msg.json_response = {
                "source": "slack",
                "continue_url": continue_url,
                "ops_domain": ops_domain,
            }

    if content:
        client = AgentPingClient()
        await client.send_message(
            session_key=session_key,
            text=content,
            attachments=[],
            blocks=_continue_in_stimulir_blocks(content, continue_url) if slack_channel_mention else None,
            **send_route,
        )
