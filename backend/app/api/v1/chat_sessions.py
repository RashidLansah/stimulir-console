from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api import deps, rbac
from app.core.database import get_db
from app.models.agent_trace import AgentChat, AgentMessage
from app.models.business_operation import BusinessOperation
from app.models.user import ProfileMember
from app.services.context_studio_run_store import (
    build_internal_chat_session_key,
    externalize_chat_session_key,
)
from app.services.ops_domains import DOMAIN_ALIASES

router = APIRouter()


FINANCE_CONTEXT_TYPES = {
    "finance_chat",
    "finance_chat_stream",
    "agent_ping",
    "agent_ping_finance",
    "agent_ping_receipt",
}
ENGINEERING_CONTEXT_TYPES = {
    "engineering_ops_chat",
    "agent_ping_engineering",
    "agent_ping_engineering_workspace",
}
GROWTH_CONTEXT_TYPES = {
    "agent_ping_growth",
}
LEGAL_CONTEXT_TYPES = {
    "legal_ops_chat",
}


class ChatSessionMessageOut(BaseModel):
    id: str
    role: str
    content: str
    sequence_number: int
    created_at: datetime


class ChatSessionSummaryOut(BaseModel):
    id: str
    title: str
    summary: str
    domain: str
    context_type: Optional[str] = None
    business_profile_id: Optional[str] = None
    business_operation_id: Optional[str] = None
    month_key: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    message_count: int


class ChatSessionDetailOut(ChatSessionSummaryOut):
    messages: List[ChatSessionMessageOut]


class FrontendChatMessageOut(BaseModel):
    id: str
    sessionId: str
    role: str
    content: str
    status: str
    metadata: Optional[Dict[str, Any]] = None
    attachments: Optional[List[Dict[str, Any]]] = None
    toolCalls: Optional[List[Dict[str, Any]]] = None
    reasoning: Optional[str] = None
    model: Optional[str] = None
    createdAt: datetime
    completedAt: Optional[datetime] = None
    activity: Optional[str] = None
    skillName: Optional[str] = None
    runtimeLane: Optional[str] = None
    runtimeLabel: Optional[str] = None
    contentParts: Optional[List[Dict[str, Any]]] = None


class FrontendChatSessionOut(BaseModel):
    id: str
    title: Optional[str] = None
    mode: str = "chat"
    status: str = "active"
    messages: List[FrontendChatMessageOut]
    context: Optional[Dict[str, Any]] = None
    createdAt: datetime
    updatedAt: datetime
    lastMessageAt: Optional[datetime] = None


def _normalize_domain(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return DOMAIN_ALIASES.get(str(value).strip().lower())


def _clip_text(value: str, limit: int) -> str:
    clean = " ".join((value or "").split()).strip()
    if len(clean) <= limit:
        return clean
    return f"{clean[: max(1, limit - 3)].rstrip()}..."


def _role_value(message: AgentMessage) -> str:
    role = getattr(message, "role", "") or ""
    return str(role).strip().lower() or "assistant"


def _infer_domain(chat: AgentChat) -> str:
    op = getattr(chat, "business_operation", None)
    op_domain = str(getattr(op, "domain", "") or "").strip().lower()
    if op_domain in {"finance_accounting", "finance_ops"}:
        return "finance_ops"
    if op_domain == "engineering_ops":
        return "engineering_ops"
    if op_domain == "growth_ops":
        return "growth_ops"
    if op_domain == "legal_ops":
        return "legal_ops"

    ctx = str(chat.context_type or "").strip().lower()
    if ctx in FINANCE_CONTEXT_TYPES or ctx.startswith("finance_"):
        return "finance_ops"
    if ctx in ENGINEERING_CONTEXT_TYPES or "engineering" in ctx:
        return "engineering_ops"
    if ctx in GROWTH_CONTEXT_TYPES or ctx.startswith("growth") or ctx.startswith("agent_chat"):
        return "growth_ops"
    if ctx in LEGAL_CONTEXT_TYPES or "legal" in ctx:
        return "legal_ops"
    return "finance_ops"


def _title_for_chat(chat: AgentChat, messages: List[AgentMessage]) -> str:
    explicit = str(chat.title or "").strip()
    if explicit:
        return explicit
    first_user = next((m for m in messages if _role_value(m) == "user" and str(m.content or "").strip()), None)
    if first_user:
        return _clip_text(str(first_user.content), 72)
    return "AI Chat"


def _summary_for_chat(messages: List[AgentMessage]) -> str:
    for message in reversed(messages):
        content = str(message.content or "").strip()
        if not content:
            continue
        role = _role_value(message)
        if role in {"assistant", "user"}:
            return _clip_text(content, 180)
    return ""


def _sort_messages(messages: List[AgentMessage]) -> List[AgentMessage]:
    return sorted(
        messages,
        key=lambda m: (
            int(getattr(m, "sequence_number", 0) or 0),
            getattr(m, "created_at", datetime.min),
        ),
    )


def _to_summary_lite(
    chat: AgentChat,
    *,
    session_key: Optional[str] = None,
    message_count: int = 0,
    last_message_at: Optional[datetime] = None,
) -> ChatSessionSummaryOut:
    """Build a summary without loading the chat's messages.

    Used by the list endpoint to keep response payloads small. The message
    count and last-update timestamp come from an aggregated subquery, and
    the title falls back to ``chat.title`` (auto-generated on save) if no
    explicit one is set. The inline last-message preview is dropped — open
    the chat to see content.
    """
    title = str(chat.title or "").strip() or "AI Chat"
    operation = getattr(chat, "business_operation", None)
    updated_at = (
        last_message_at
        or chat.completed_at
        or chat.created_at
        or datetime.utcnow()
    )
    return ChatSessionSummaryOut(
        id=str(session_key or chat.id),
        title=title,
        summary="",
        domain=_infer_domain(chat),
        context_type=chat.context_type,
        business_profile_id=str(chat.business_profile_id) if chat.business_profile_id else None,
        business_operation_id=str(chat.business_operation_id) if chat.business_operation_id else None,
        month_key=str(getattr(operation, "month_key", "") or "") or None,
        created_at=chat.created_at or datetime.utcnow(),
        updated_at=updated_at,
        message_count=int(message_count or 0),
    )


def _to_summary(chat: AgentChat, *, session_key: Optional[str] = None) -> ChatSessionSummaryOut:
    messages = _sort_messages(list(chat.messages or []))
    non_system_count = sum(1 for m in messages if _role_value(m) in {"user", "assistant"})
    updated_at = getattr(messages[-1], "created_at", None) if messages else None
    operation = getattr(chat, "business_operation", None)

    return ChatSessionSummaryOut(
        id=str(session_key or chat.id),
        title=_title_for_chat(chat, messages),
        summary=_summary_for_chat(messages),
        domain=_infer_domain(chat),
        context_type=chat.context_type,
        business_profile_id=str(chat.business_profile_id) if chat.business_profile_id else None,
        business_operation_id=str(chat.business_operation_id) if chat.business_operation_id else None,
        month_key=str(getattr(operation, "month_key", "") or "") or None,
        created_at=chat.created_at or datetime.utcnow(),
        updated_at=updated_at or chat.completed_at or chat.created_at or datetime.utcnow(),
        message_count=non_system_count if non_system_count > 0 else len(messages),
    )


def _to_detail(chat: AgentChat) -> ChatSessionDetailOut:
    summary = _to_summary(chat)
    messages = _sort_messages(list(chat.messages or []))
    message_rows = [
        ChatSessionMessageOut(
            id=str(message.id),
            role=_role_value(message),
            content=str(message.content or ""),
            sequence_number=int(getattr(message, "sequence_number", 0) or 0),
            created_at=getattr(message, "created_at", None) or summary.updated_at,
        )
        for message in messages
    ]
    return ChatSessionDetailOut(**summary.model_dump(), messages=message_rows)


def _frontend_tool_calls(message: AgentMessage) -> List[Dict[str, Any]]:
    rows = sorted(
        list(message.tool_calls or []),
        key=lambda row: (getattr(row, "created_at", datetime.min), str(getattr(row, "tool_call_id", "") or "")),
    )
    if rows:
        return [
            {
                "id": str(row.tool_call_id or row.id),
                "name": str(row.name or "tool"),
                "arguments": row.arguments if isinstance(row.arguments, dict) else {},
                "status": str(getattr(row.status, "value", row.status) or "completed"),
                "output": row.output_data,
                "error": row.error_message,
                "durationMs": row.duration_ms,
            }
            for row in rows
        ]

    payload = message.json_response if isinstance(message.json_response, dict) else {}
    raw_tool_calls = payload.get("toolCalls")
    if isinstance(raw_tool_calls, list):
        return [item for item in raw_tool_calls if isinstance(item, dict)]
    return []


def _frontend_message_status(chat: AgentChat, message: AgentMessage) -> str:
    payload = message.json_response if isinstance(message.json_response, dict) else {}
    error_code = str(payload.get("errorCode") or "").strip()
    if error_code:
        return "error"
    if chat.status == "running":
        return "streaming"
    return "complete"


def _frontend_message_reasoning(message: AgentMessage) -> Optional[str]:
    payload = message.json_response if isinstance(message.json_response, dict) else {}
    direct = str(payload.get("reasoning") or "").strip()
    if direct:
        return direct
    parts = payload.get("contentParts")
    if not isinstance(parts, list):
        return None
    collected = [
        str(part.get("text") or "").strip()
        for part in parts
        if isinstance(part, dict) and str(part.get("type") or "") == "reasoning" and str(part.get("text") or "").strip()
    ]
    if not collected:
        return None
    return "\n".join(collected)


def _to_frontend_message(chat: AgentChat, message: AgentMessage, *, session_key: str) -> FrontendChatMessageOut:
    payload = message.json_response if isinstance(message.json_response, dict) else {}
    content_parts = payload.get("contentParts") if isinstance(payload.get("contentParts"), list) else None
    return FrontendChatMessageOut(
        id=str(message.id),
        sessionId=session_key,
        role=_role_value(message),
        content=str(message.content or ""),
        status=_frontend_message_status(chat, message),
        metadata=payload or None,
        attachments=None,
        toolCalls=_frontend_tool_calls(message) or None,
        reasoning=_frontend_message_reasoning(message),
        model=str(chat.model_name or "") or None,
        createdAt=getattr(message, "created_at", None) or chat.created_at or datetime.utcnow(),
        completedAt=chat.completed_at if _role_value(message) == "assistant" else None,
        activity=str(payload.get("phase") or "").strip() or None,
        skillName=str(payload.get("skillName") or "").strip() or None,
        runtimeLane=str(payload.get("runtimeLane") or "").strip() or None,
        runtimeLabel=str(payload.get("runtimeLabel") or "").strip() or None,
        contentParts=content_parts,
    )


def _to_frontend_session(chat: AgentChat, *, session_key: str) -> FrontendChatSessionOut:
    ordered_messages = _sort_messages(list(chat.messages or []))
    updated_at = getattr(ordered_messages[-1], "created_at", None) if ordered_messages else None
    summary = _summary_for_chat(ordered_messages)
    operation = getattr(chat, "business_operation", None)
    metadata: Dict[str, Any] = {
        "sessionId": session_key,
        "summary": summary or None,
        "domain": _infer_domain(chat),
        "businessProfileId": str(chat.business_profile_id) if chat.business_profile_id else None,
        "businessOperationId": str(chat.business_operation_id) if chat.business_operation_id else None,
        "monthKey": str(getattr(operation, "month_key", "") or "") or None,
    }
    cleaned_metadata = {key: value for key, value in metadata.items() if value is not None}
    return FrontendChatSessionOut(
        id=session_key,
        title=_title_for_chat(chat, ordered_messages),
        mode="chat",
        status="active" if chat.status == "running" else "closed",
        messages=[_to_frontend_message(chat, message, session_key=session_key) for message in ordered_messages],
        context={"metadata": cleaned_metadata},
        createdAt=chat.created_at or datetime.utcnow(),
        updatedAt=updated_at or chat.completed_at or chat.created_at or datetime.utcnow(),
        lastMessageAt=updated_at or chat.completed_at or chat.created_at or datetime.utcnow(),
    )


def _clean_owner_uuid(value: Any) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return str(UUID(raw))
    except ValueError:
        return None


def _frontend_session_owner_ids(chat: AgentChat) -> set[str]:
    owners: set[str] = set()

    operation = getattr(chat, "business_operation", None)
    op_created_by = _clean_owner_uuid(getattr(operation, "created_by", None))
    if op_created_by:
        owners.add(op_created_by)

    internal_key = str(chat.communication_session_key or "").strip()
    if ":" in internal_key:
        session_owner = _clean_owner_uuid(internal_key.split(":", 1)[0])
        if session_owner:
            owners.add(session_owner)

    for message in list(chat.messages or []):
        payload = message.json_response if isinstance(message.json_response, dict) else {}
        for key in ("route_owner_user_id", "owner_user_id", "created_by", "createdBy"):
            owner_value = _clean_owner_uuid(payload.get(key))
            if owner_value:
                owners.add(owner_value)

    return owners


def _frontend_session_belongs_to_user(chat: AgentChat, user_id: UUID) -> bool:
    user_value = str(user_id)
    return user_value in _frontend_session_owner_ids(chat)


async def _member_profile_ids(db: AsyncSession, user_id: UUID) -> List[UUID]:
    result = await db.execute(select(ProfileMember.profile_id).where(ProfileMember.user_id == user_id))
    return list(result.scalars().all())


@router.get("/by-key/{session_key:path}", response_model=FrontendChatSessionOut)
async def get_chat_session_by_key(
    session_key: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user=Depends(rbac.get_db_user),
):
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        user_id = UUID(raw_user_id)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user") from exc

    internal_key = build_internal_chat_session_key(user_id=raw_user_id, session_key=session_key)
    stmt = (
        select(AgentChat)
        .where(AgentChat.communication_session_key == internal_key)
        .options(
            selectinload(AgentChat.messages).selectinload(AgentMessage.tool_calls),
            selectinload(AgentChat.business_operation),
        )
    )
    chat = (await db.execute(stmt)).scalar_one_or_none()
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    if chat.business_profile_id:
        is_superadmin = bool(getattr(db_user, "is_superadmin", False))
        if not is_superadmin:
            memberships = await _member_profile_ids(db, user_id)
            if chat.business_profile_id not in memberships:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")

    external_key = externalize_chat_session_key(user_id=raw_user_id, internal_key=str(chat.communication_session_key or session_key))
    return _to_frontend_session(chat, session_key=external_key)


@router.get("/", response_model=List[ChatSessionSummaryOut])
async def list_chat_sessions(
    domain: Optional[str] = Query(default=None),
    business_profile_id: Optional[UUID] = Query(default=None),
    month_key: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user=Depends(rbac.get_db_user),
):
    user_id = UUID(current_user["id"])
    raw_user_id = str(current_user["id"])
    is_superadmin = bool(getattr(db_user, "is_superadmin", False))
    memberships = await _member_profile_ids(db, user_id)

    if business_profile_id and not is_superadmin and business_profile_id not in memberships:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    if not is_superadmin and not memberships:
        return []

    normalized_domain = _normalize_domain(domain)
    filters = []
    if business_profile_id:
        filters.append(AgentChat.business_profile_id == business_profile_id)
    elif not is_superadmin:
        filters.append(AgentChat.business_profile_id.in_(memberships))

    if month_key:
        filters.append(BusinessOperation.month_key == month_key)

    if normalized_domain == "finance_ops":
        filters.append(
            or_(
                BusinessOperation.domain.in_(["finance", "finance_accounting", "finance_ops"]),
                AgentChat.context_type.in_(FINANCE_CONTEXT_TYPES),
                AgentChat.context_type.ilike("%finance%"),
                AgentChat.context_type.ilike("%account%"),
                AgentChat.context_type == "agent_chat_browser",
            )
        )
    elif normalized_domain == "engineering_ops":
        filters.append(
            or_(
                BusinessOperation.domain == "engineering_ops",
                AgentChat.context_type.in_(ENGINEERING_CONTEXT_TYPES),
            )
        )
    elif normalized_domain == "growth_ops":
        filters.append(
            or_(
                BusinessOperation.domain == "growth_ops",
                AgentChat.context_type.in_(GROWTH_CONTEXT_TYPES),
                AgentChat.context_type.ilike("%growth%"),
                AgentChat.context_type.ilike("agent_chat%"),
            )
        )
    elif normalized_domain == "legal_ops":
        filters.append(
            or_(
                BusinessOperation.domain == "legal_ops",
                AgentChat.context_type.in_(LEGAL_CONTEXT_TYPES),
                AgentChat.context_type.like("legal%"),
            )
        )

    # Egress optimisation: avoid eager-loading messages for the list endpoint.
    # Each chat may have hundreds of messages with large content fields. For
    # the inbox/history list we only need the chat's own metadata + a message
    # count + the timestamp of the most recent message. We pull the count and
    # last_msg_at via a single aggregated subquery joined on chat_id.
    msg_agg = (
        select(
            AgentMessage.chat_id.label("chat_id"),
            func.count(AgentMessage.id).label("msg_count"),
            func.max(AgentMessage.created_at).label("last_msg_at"),
        )
        .group_by(AgentMessage.chat_id)
        .subquery()
    )

    stmt = (
        select(AgentChat, msg_agg.c.msg_count, msg_agg.c.last_msg_at)
        .outerjoin(BusinessOperation, AgentChat.business_operation_id == BusinessOperation.id)
        .outerjoin(msg_agg, AgentChat.id == msg_agg.c.chat_id)
        .options(selectinload(AgentChat.business_operation))
        .order_by(desc(AgentChat.created_at))
        .offset(offset)
        .limit(limit)
    )
    if filters:
        stmt = stmt.where(*filters)

    rows = (await db.execute(stmt)).all()
    summaries: List[ChatSessionSummaryOut] = []
    for chat, msg_count, last_msg_at in rows:
        internal_key = str(chat.communication_session_key or "").strip()
        external_key = (
            externalize_chat_session_key(user_id=raw_user_id, internal_key=internal_key)
            if internal_key
            else str(chat.id)
        )
        summary = _to_summary_lite(
            chat,
            session_key=external_key,
            message_count=int(msg_count or 0),
            last_message_at=last_msg_at,
        )
        summaries.append(summary)
    return summaries


@router.get("/frontend/{session_id}", response_model=FrontendChatSessionOut)
async def get_frontend_chat_session_by_id(
    session_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user=Depends(rbac.get_db_user),
):
    stmt = (
        select(AgentChat)
        .where(AgentChat.id == session_id)
        .options(
            selectinload(AgentChat.messages).selectinload(AgentMessage.tool_calls),
            selectinload(AgentChat.business_operation),
        )
    )
    chat = (await db.execute(stmt)).scalar_one_or_none()
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    user_id = UUID(current_user["id"])
    is_superadmin = bool(getattr(db_user, "is_superadmin", False))
    if not is_superadmin:
        if chat.business_profile_id:
            memberships = await _member_profile_ids(db, user_id)
            if chat.business_profile_id not in memberships:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")
        if not _frontend_session_belongs_to_user(chat, user_id):
            raise HTTPException(status_code=403, detail="Not allowed to restore this chat session")

    return _to_frontend_session(chat, session_key=str(chat.id))


@router.get("/{session_id}", response_model=ChatSessionDetailOut)
async def get_chat_session(
    session_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user=Depends(rbac.get_db_user),
):
    stmt = (
        select(AgentChat)
        .where(AgentChat.id == session_id)
        .options(selectinload(AgentChat.messages), selectinload(AgentChat.business_operation))
    )
    chat = (await db.execute(stmt)).scalar_one_or_none()
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    if chat.business_profile_id:
        user_id = UUID(current_user["id"])
        is_superadmin = bool(getattr(db_user, "is_superadmin", False))
        if not is_superadmin:
            memberships = await _member_profile_ids(db, user_id)
            if chat.business_profile_id not in memberships:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")

    return _to_detail(chat)


@router.delete("/by-key/{session_key:path}")
async def delete_chat_session_by_key(
    session_key: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
    db_user=Depends(rbac.get_db_user),
):
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        user_id = UUID(raw_user_id)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user") from exc

    internal_key = build_internal_chat_session_key(user_id=raw_user_id, session_key=session_key)
    stmt = select(AgentChat).where(AgentChat.communication_session_key == internal_key)
    chat = (await db.execute(stmt)).scalar_one_or_none()
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    if chat.business_profile_id:
        is_superadmin = bool(getattr(db_user, "is_superadmin", False))
        if not is_superadmin:
            memberships = await _member_profile_ids(db, user_id)
            if chat.business_profile_id not in memberships:
                raise HTTPException(status_code=403, detail="Not a member of this business profile")

    await db.delete(chat)
    await db.commit()
    return {"success": True}
