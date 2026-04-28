from __future__ import annotations

import re
from datetime import datetime, timedelta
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
from app.services.context_studio_artifacts import (
    extract_artifacts_from_text,
    serialize_artifact_block,
    slugify,
    strip_artifact_markup_for_stream,
)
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
RUNNING_CHAT_RESTORE_GRACE = timedelta(minutes=2)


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


class PersistArtifactRequest(BaseModel):
    messageId: UUID
    artifactId: str
    title: str
    type: str
    content: str


class PersistArtifactResponse(BaseModel):
    success: bool
    message: FrontendChatMessageOut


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
    if hasattr(role, "value"):
        role = role.value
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


_PROVIDER_TOOL_CALL_MARKUP_PATTERNS = [
    re.compile(r"&lt;minimax:tool_call\b[\s\S]*?&lt;/minimax:tool_call&gt;", re.IGNORECASE),
    re.compile(r"&lt;tool_call\b[\s\S]*?&lt;/tool_call&gt;", re.IGNORECASE),
    re.compile(r"(?:\s*&lt;invoke\b[\s\S]*?&lt;/invoke&gt;\s*)+", re.IGNORECASE),
    re.compile(r"<minimax:tool_call\b[^>]*>[\s\S]*?</minimax:tool_call>", re.IGNORECASE),
    re.compile(r"<tool_call\b[^>]*>[\s\S]*?</tool_call>", re.IGNORECASE),
    re.compile(r"(?:\s*<invoke\b[^>]*>[\s\S]*?</invoke>\s*)+", re.IGNORECASE),
    re.compile(r"\bminimax:tool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?</invoke>\s*)+(?:</minimax:tool_call>)?", re.IGNORECASE),
    re.compile(r"\btool_call\b\s*(?:<invoke\b[^>]*>[\s\S]*?</invoke>\s*)+(?:</tool_call>)?", re.IGNORECASE),
    re.compile(r"&lt;/?(?:minimax:tool_call|tool_call|invoke|parameter)[\s\S]*?&gt;", re.IGNORECASE),
    re.compile(r"</?minimax:tool_call[^>]*>", re.IGNORECASE),
    re.compile(r"</?tool_call[^>]*>", re.IGNORECASE),
    re.compile(r"</?invoke[^>]*>", re.IGNORECASE),
    re.compile(r"</?parameter[^>]*>", re.IGNORECASE),
    re.compile(r"\bminimax:tool_call\b", re.IGNORECASE),
]


def _strip_provider_tool_call_markup(value: Any) -> str:
    cleaned = str(value or "")
    for pattern in _PROVIDER_TOOL_CALL_MARKUP_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned)


def _sanitize_frontend_content_parts(parts: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(parts, list):
        return None

    sanitized: List[Dict[str, Any]] = []
    for raw_part in parts:
        if not isinstance(raw_part, dict):
            continue
        part = dict(raw_part)
        part_type = str(part.get("type") or "").strip()
        if part_type in {"text", "reasoning", "analysis"}:
            text = _strip_provider_tool_call_markup(part.get("text"))
            if not text.strip():
                continue
            part["text"] = text
        sanitized.append(part)

    return sanitized


def _content_parts_have_visible_body(parts: Optional[List[Dict[str, Any]]]) -> bool:
    if not parts:
        return False
    return any(
        str(part.get("type") or "").strip() in {"text", "widget"}
        and str(part.get("text") or part.get("html") or "").strip()
        for part in parts
        if isinstance(part, dict)
    )


def _sanitize_frontend_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    sanitized = dict(payload)
    content_parts = _sanitize_frontend_content_parts(sanitized.get("contentParts"))
    if content_parts is not None:
        sanitized["contentParts"] = content_parts
    for key in ("reasoning", "thinking"):
        if key in sanitized:
            value = _strip_provider_tool_call_markup(sanitized.get(key))
            if value.strip():
                sanitized[key] = value
            else:
                sanitized.pop(key, None)
    return sanitized


def _message_has_visible_content(message: AgentMessage) -> bool:
    if _strip_provider_tool_call_markup(getattr(message, "content", "")).strip():
        return True
    payload = message.json_response if isinstance(message.json_response, dict) else {}
    content_parts = _sanitize_frontend_content_parts(payload.get("contentParts"))
    if not content_parts:
        return False
    return _content_parts_have_visible_body(content_parts)


def _frontend_message_status(chat: AgentChat, message: AgentMessage) -> str:
    payload = message.json_response if isinstance(message.json_response, dict) else {}
    error_code = str(payload.get("errorCode") or "").strip()
    if error_code:
        return "error"
    if chat.status == "running":
        if _is_stale_running_chat(chat):
            return "error" if _role_value(message) == "assistant" and not _message_has_visible_content(message) else "complete"
        return "streaming"
    return "complete"


def _is_stale_running_chat(chat: AgentChat) -> bool:
    if str(chat.status or "").strip().lower() != "running":
        return False

    timestamps = [
        getattr(chat, "started_at", None),
        getattr(chat, "created_at", None),
    ]
    for message in list(getattr(chat, "messages", None) or []):
        timestamps.append(getattr(message, "created_at", None))

    latest = max((ts for ts in timestamps if ts is not None), default=None)
    if latest is None:
        return True
    return datetime.utcnow() - latest > RUNNING_CHAT_RESTORE_GRACE


def _frontend_message_reasoning(message: AgentMessage, payload: Optional[Dict[str, Any]] = None) -> Optional[str]:
    payload = payload if isinstance(payload, dict) else message.json_response if isinstance(message.json_response, dict) else {}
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
    raw_payload = message.json_response if isinstance(message.json_response, dict) else {}
    payload = _sanitize_frontend_payload(raw_payload)
    content_parts = payload.get("contentParts") if isinstance(payload.get("contentParts"), list) else None
    status = _frontend_message_status(chat, message)
    content = _strip_provider_tool_call_markup(message.content)
    if status == "error" and not content.strip():
        content = str(chat.error_message or "").strip() or "Previous response was interrupted. Please retry."
    if content_parts and status != "streaming":
        content_parts = [
            {**part, "streaming": False} if isinstance(part, dict) and "streaming" in part else part
            for part in content_parts
        ]
    if status == "error" and not _content_parts_have_visible_body(content_parts):
        content_parts = None
    return FrontendChatMessageOut(
        id=str(message.id),
        sessionId=session_key,
        role=_role_value(message),
        content=content,
        status=status,
        metadata=payload or None,
        attachments=None,
        toolCalls=_frontend_tool_calls(message) or None,
        reasoning=_frontend_message_reasoning(message, payload),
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
        status="active" if chat.status == "running" and not _is_stale_running_chat(chat) else "closed",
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


def _coerce_payload_dict(value: Any) -> Dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _artifact_matches_request(
    artifact: Dict[str, Any],
    *,
    artifact_id: str,
    title: str,
    artifact_type: str,
) -> bool:
    artifact_identifier = str(artifact.get("identifier") or artifact.get("id") or "").strip()
    artifact_title = str(artifact.get("title") or "").strip()
    artifact_mime = str(artifact.get("type") or "").strip()
    if artifact_id and artifact_identifier and artifact_identifier == artifact_id:
        return True
    requested_slug = slugify(str(artifact_id).rsplit(":", 1)[-1]) if artifact_id else ""
    artifact_slugs = {
        slugify(artifact_identifier),
        slugify(artifact_title),
    }
    if requested_slug and requested_slug in artifact_slugs:
        return not artifact_type or artifact_mime == artifact_type
    if title and artifact_title == title:
        return not artifact_type or artifact_mime == artifact_type
    return False


def _rebuild_message_content(visible_text: str, artifacts: List[Dict[str, Any]]) -> str:
    blocks = [
        serialize_artifact_block(artifact)
        for artifact in artifacts
        if isinstance(artifact, dict) and str(artifact.get("content") or "").strip()
    ]
    rendered_blocks = [block for block in blocks if block and block.strip()]
    trimmed_visible = visible_text.strip()
    if not rendered_blocks:
        return trimmed_visible
    joined_blocks = "\n\n".join(rendered_blocks)
    return f"{trimmed_visible}\n\n{joined_blocks}".strip() if trimmed_visible else joined_blocks


def _persist_artifact_edit_on_message(
    *,
    message: AgentMessage,
    artifact_id: str,
    title: str,
    artifact_type: str,
    content: str,
) -> bool:
    payload = _coerce_payload_dict(message.json_response)
    raw_artifacts = payload.get("artifacts")
    artifacts = [dict(item) for item in raw_artifacts if isinstance(item, dict)] if isinstance(raw_artifacts, list) else []
    if not artifacts:
        artifacts = extract_artifacts_from_text(str(message.content or ""))

    target_index: Optional[int] = None
    for index, artifact in enumerate(artifacts):
        if _artifact_matches_request(
            artifact,
            artifact_id=artifact_id,
            title=title,
            artifact_type=artifact_type,
        ):
            target_index = index
            break

    if target_index is None and len(artifacts) == 1:
        target_index = 0
    if target_index is None:
        return False

    existing = dict(artifacts[target_index] or {})
    artifacts[target_index] = {
        **existing,
        "title": title or str(existing.get("title") or "").strip() or "Generated artifact",
        "type": artifact_type or str(existing.get("type") or "").strip() or "text/markdown",
        "content": content,
    }

    payload["artifacts"] = artifacts
    next_content = _rebuild_message_content(
        strip_artifact_markup_for_stream(str(message.content or "")),
        artifacts,
    )

    content_parts = payload.get("contentParts")
    if isinstance(content_parts, list):
        next_parts: List[Dict[str, Any]] = []
        for raw_part in content_parts:
            if not isinstance(raw_part, dict):
                next_parts.append(raw_part)
                continue
            if (
                str(raw_part.get("type") or "").strip() == "text"
                and "<antArtifact" in str(raw_part.get("text") or "")
            ):
                next_parts.append({**raw_part, "text": next_content})
            else:
                next_parts.append(dict(raw_part))
        payload["contentParts"] = next_parts

    message.json_response = payload
    message.content = next_content
    return True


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


@router.post("/by-key/{session_key:path}/artifacts", response_model=PersistArtifactResponse)
async def persist_chat_artifact_by_key(
    session_key: str,
    request: PersistArtifactRequest,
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

    message = next((item for item in list(chat.messages or []) if item.id == request.messageId), None)
    if message is None:
        raise HTTPException(status_code=404, detail="Chat message not found")
    if _role_value(message) != "assistant":
        raise HTTPException(status_code=400, detail="Only assistant messages can persist artifacts")

    updated = _persist_artifact_edit_on_message(
        message=message,
        artifact_id=str(request.artifactId or "").strip(),
        title=str(request.title or "").strip(),
        artifact_type=str(request.type or "").strip(),
        content=str(request.content or ""),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Artifact not found in message")

    await db.commit()
    external_key = externalize_chat_session_key(
        user_id=raw_user_id,
        internal_key=str(chat.communication_session_key or session_key),
    )
    return PersistArtifactResponse(
        success=True,
        message=_to_frontend_message(chat, message, session_key=external_key),
    )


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


@router.post("/frontend/{session_id}/artifacts", response_model=PersistArtifactResponse)
async def persist_chat_artifact_by_id(
    session_id: UUID,
    request: PersistArtifactRequest,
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

    message = next((item for item in list(chat.messages or []) if item.id == request.messageId), None)
    if message is None:
        raise HTTPException(status_code=404, detail="Chat message not found")
    if _role_value(message) != "assistant":
        raise HTTPException(status_code=400, detail="Only assistant messages can persist artifacts")

    updated = _persist_artifact_edit_on_message(
        message=message,
        artifact_id=str(request.artifactId or "").strip(),
        title=str(request.title or "").strip(),
        artifact_type=str(request.type or "").strip(),
        content=str(request.content or ""),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Artifact not found in message")

    await db.commit()
    return PersistArtifactResponse(
        success=True,
        message=_to_frontend_message(chat, message, session_key=str(chat.id)),
    )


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
