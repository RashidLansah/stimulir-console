from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api import deps, rbac
from app.core.database import get_db
from app.models.agent_trace import AgentChat, AgentMessage
from app.models.business_operation import BusinessOperation
from app.models.user import ProfileMember

router = APIRouter()


DOMAIN_ALIASES = {
    "finance": "finance_ops",
    "finance_ops": "finance_ops",
    "finance_accounting": "finance_ops",
    "engineering": "engineering_ops",
    "engineering_ops": "engineering_ops",
    "growth": "growth_ops",
    "growth_ops": "growth_ops",
}

FINANCE_CONTEXT_TYPES = {
    "finance_chat",
    "finance_chat_stream",
}
ENGINEERING_CONTEXT_TYPES = {
    "engineering_ops_chat",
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

    ctx = str(chat.context_type or "").strip().lower()
    if ctx in FINANCE_CONTEXT_TYPES or ctx.startswith("finance_"):
        return "finance_ops"
    if ctx in ENGINEERING_CONTEXT_TYPES or "engineering" in ctx:
        return "engineering_ops"
    if ctx.startswith("growth") or ctx.startswith("agent_chat"):
        return "growth_ops"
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


def _to_summary(chat: AgentChat) -> ChatSessionSummaryOut:
    messages = _sort_messages(list(chat.messages or []))
    non_system_count = sum(1 for m in messages if _role_value(m) in {"user", "assistant"})
    updated_at = getattr(messages[-1], "created_at", None) if messages else None
    operation = getattr(chat, "business_operation", None)

    return ChatSessionSummaryOut(
        id=str(chat.id),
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


async def _member_profile_ids(db: AsyncSession, user_id: UUID) -> List[UUID]:
    result = await db.execute(select(ProfileMember.profile_id).where(ProfileMember.user_id == user_id))
    return list(result.scalars().all())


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
                BusinessOperation.domain == "finance_accounting",
                AgentChat.context_type.in_(FINANCE_CONTEXT_TYPES),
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
                AgentChat.context_type.like("growth%"),
                AgentChat.context_type.like("agent_chat%"),
            )
        )

    stmt = (
        select(AgentChat)
        .outerjoin(BusinessOperation, AgentChat.business_operation_id == BusinessOperation.id)
        .options(selectinload(AgentChat.messages), selectinload(AgentChat.business_operation))
        .order_by(desc(AgentChat.created_at))
        .offset(offset)
        .limit(limit)
    )
    if filters:
        stmt = stmt.where(*filters)

    rows = (await db.execute(stmt)).scalars().unique().all()
    return [_to_summary(chat) for chat in rows]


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
