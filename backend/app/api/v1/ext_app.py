from __future__ import annotations

import json
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api import deps
from app.api.business_scope import authorize_business_profile_access_or_superadmin
from app.core.database import get_db
from app.models.agent_trace import AgentChat, AgentDebugLog, AgentMessage, MessageRole
from app.models.engineering_ops import EngineeringSandboxSession
from app.models.task import BusinessProfile
from app.services.business_provider_context import augment_business_provider_prompt_context
from app.services.persona_router import select_persona
from app.services.code_runtime_service import code_runtime_service

router = APIRouter()

EXT_APP_CONTEXT_TYPE = "ext_app_chat"
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ExtAppConversationCreateRequest(BaseModel):
    business_profile_id: UUID = Field(alias="businessProfileId")
    title: Optional[str] = None
    working_directory: Optional[str] = Field(default=None, alias="workingDirectory")
    workspace_domain: Optional[str] = Field(default=None, alias="workspaceDomain")
    task_id: Optional[UUID] = Field(default=None, alias="taskId")
    context: Optional[Dict[str, Any]] = None


class ExtAppConversationMessageRequest(BaseModel):
    content: str
    working_directory: Optional[str] = Field(default=None, alias="workingDirectory")
    context: Optional[Dict[str, Any]] = None


class ExtAppPermissionReplyRequest(BaseModel):
    decision: str


class ExtAppQuestionReplyRequest(BaseModel):
    response: str


class ExtAppTranscriptMessageOut(BaseModel):
    id: str
    role: str
    content: str
    sequence_number: int = Field(alias="sequenceNumber")
    created_at: datetime = Field(alias="createdAt")


class ExtAppConversationOut(BaseModel):
    id: str
    title: str
    business_profile_id: str = Field(alias="businessProfileId")
    sandbox_session_id: Optional[str] = Field(default=None, alias="sandboxSessionId")
    context_type: str = Field(alias="contextType")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    messages: List[ExtAppTranscriptMessageOut] = []
    pending_requests: List[Dict[str, Any]] = Field(default_factory=list, alias="pendingRequests")


class ExtAppSendMessageResponse(BaseModel):
    success: bool
    conversation_id: str = Field(alias="conversationId")
    sandbox_session_id: str = Field(alias="sandboxSessionId")
    assistant_message: str = Field(alias="assistantMessage")
    event_count: int = Field(alias="eventCount")


def _sse(payload: Dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


def _clean_text(value: str) -> str:
    return " ".join((value or "").split()).strip()


def _clip_text(value: str, limit: int) -> str:
    text = _clean_text(value)
    if len(text) <= limit:
        return text
    return f"{text[: max(1, limit - 3)].rstrip()}..."


async def _next_message_sequence(db: AsyncSession, chat_id: UUID) -> int:
    result = await db.execute(select(func.max(AgentMessage.sequence_number)).where(AgentMessage.chat_id == chat_id))
    current = result.scalar_one_or_none()
    return int(current or 0) + 1


def _message_role_value(role: MessageRole | str | None) -> str:
    if isinstance(role, MessageRole):
        return role.value
    return str(role or "assistant").strip().lower() or "assistant"


def _extract_text_from_parts(parts: Any) -> str:
    if not isinstance(parts, list):
        return ""
    values: List[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        part_type = str(part.get("type") or "").strip().lower()
        if part_type == "text":
            text = str(part.get("text") or "")
            if text:
                values.append(text)
        elif part_type == "reasoning":
            text = str(part.get("text") or "")
            if text:
                values.append(text)
    return "".join(values).strip()


def _item_to_entry(item: Dict[str, Any], *, status_override: Optional[str] = None) -> Dict[str, Any]:
    content = item.get("content") if isinstance(item.get("content"), list) else []
    return {
        "id": str(item.get("item_id") or item.get("id") or ""),
        "kind": str(item.get("kind") or "unknown"),
        "role": str(item.get("role") or "assistant"),
        "status": status_override or str(item.get("status") or "completed"),
        "text": _extract_text_from_parts(content),
        "content": content,
        "parentId": str(item.get("parent_id") or "") or None,
        "nativeItemId": str(item.get("native_item_id") or "") or None,
    }


def _adapt_sandbox_event(conversation_id: str, event: Dict[str, Any]) -> Dict[str, Any]:
    event_type = str(event.get("type") or "").strip()
    payload: Dict[str, Any] = {
        "type": event_type,
        "conversationId": conversation_id,
        "eventId": str(event.get("event_id") or "") or None,
        "sequence": event.get("sequence"),
        "time": event.get("time"),
        "source": event.get("source"),
        "synthetic": bool(event.get("synthetic", False)),
    }
    data = event.get("data") if isinstance(event.get("data"), dict) else {}

    if event_type in {"item.started", "item.completed"}:
        item = data.get("item") if isinstance(data.get("item"), dict) else {}
        payload["entry"] = _item_to_entry(item)
    elif event_type == "item.delta":
        payload["entry"] = {
            "id": str(data.get("item_id") or ""),
            "status": "in_progress",
            "delta": str(data.get("delta") or ""),
            "nativeItemId": str(data.get("native_item_id") or "") or None,
        }
    elif event_type.startswith("permission."):
        payload["entry"] = {
            "id": str(data.get("permission_id") or ""),
            "kind": "permission",
            "status": str(data.get("status") or "requested"),
            "action": str(data.get("action") or ""),
            "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else None,
        }
    elif event_type.startswith("question."):
        payload["entry"] = {
            "id": str(data.get("question_id") or ""),
            "kind": "question",
            "status": str(data.get("status") or "requested"),
            "prompt": str(data.get("prompt") or ""),
            "options": data.get("options") if isinstance(data.get("options"), list) else [],
            "response": data.get("response"),
        }
    elif event_type == "error":
        payload["entry"] = {
            "id": str(event.get("event_id") or "") or f"error-{uuid4().hex[:8]}",
            "kind": "error",
            "status": "failed",
            "message": str(data.get("message") or "Agent OS runtime error"),
            "code": str(data.get("code") or "") or None,
            "details": data.get("details"),
        }
    elif event_type == "agent.unparsed":
        payload["entry"] = {
            "id": str(event.get("event_id") or "") or f"unparsed-{uuid4().hex[:8]}",
            "kind": "error",
            "status": "failed",
            "message": str(data.get("error") or "Unparsed agent payload"),
            "location": str(data.get("location") or "") or None,
        }
    elif data:
        payload["data"] = data

    return payload


async def _log_debug_event(db: AsyncSession, chat_id: UUID, event: Dict[str, Any]) -> None:
    event_type = str(event.get("type") or "").strip() or "INFO"
    data = event.get("data") if isinstance(event.get("data"), dict) else event
    db.add(
        AgentDebugLog(
            chat_id=chat_id,
            event_type=event_type,
            severity="info",
            message=str(data.get("message") or event_type),
            data=data,
        )
    )
    await db.flush()


async def _persist_ext_app_context(db: AsyncSession, chat_id: UUID, payload: Dict[str, Any]) -> None:
    db.add(
        AgentDebugLog(
            chat_id=chat_id,
            event_type="ext_app.context",
            severity="info",
            message="Ext-app context updated",
            data=payload,
        )
    )
    await db.flush()


async def _load_ext_app_context(db: AsyncSession, chat_id: UUID) -> Dict[str, Any]:
    result = await db.execute(
        select(AgentDebugLog)
        .where(AgentDebugLog.chat_id == chat_id, AgentDebugLog.event_type == "ext_app.context")
        .order_by(AgentDebugLog.created_at.desc())
        .limit(1)
    )
    row = result.scalar_one_or_none()
    return dict(row.data or {}) if row and isinstance(row.data, dict) else {}


def _normalize_workspace_domain(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"finance", "finance_ops", "finance_accounting"}:
        return "finance_ops"
    if raw in {"engineering", "engineering_ops"}:
        return "engineering_ops"
    if raw in {"growth", "growth_ops"}:
        return "growth"
    return "finance_ops"


def _build_transcript_history(messages: List[AgentMessage]) -> str:
    ordered = sorted(
        list(messages or []),
        key=lambda message: (int(getattr(message, "sequence_number", 0) or 0), getattr(message, "created_at", datetime.min)),
    )
    lines: List[str] = []
    for message in ordered[-20:]:
        role = _message_role_value(message.role).title()
        content = str(message.content or "").strip()
        if content:
            lines.append(f"{role}:\n{content}")
    return "\n\n".join(lines).strip()


async def _build_ext_app_system_prompt(
    db: AsyncSession,
    *,
    current_user: dict,
    chat: AgentChat,
    user_prompt: str,
    base_context: Dict[str, Any],
) -> tuple[str, Dict[str, Any], str]:
    context = dict(base_context or {})
    domain = _normalize_workspace_domain(
        str(context.get("workspace_domain") or context.get("domain") or "finance_ops")
    )
    context["workspace_domain"] = domain
    context["domain"] = domain
    context["business_profile_id"] = str(chat.business_profile_id)
    context["chat_session_id"] = str(chat.id)
    context.setdefault("surface_mode", "ext_app")
    context.setdefault("mode_context", "ext_app")
    context.setdefault("thread_type", "ext_app_thread")

    profile_name: Optional[str] = None
    profile_industry: Optional[str] = None
    profile_result = await db.execute(select(BusinessProfile).where(BusinessProfile.id == chat.business_profile_id))
    profile = profile_result.scalar_one_or_none()
    if profile is not None:
        profile_name = str(profile.name or "").strip() or None
        profile_industry = str(profile.industry or "").strip() or None
        if profile_name:
            context.setdefault("business_profile_name", profile_name)
        if profile_industry:
            context.setdefault("business_industry", profile_industry)

    persona_selection = select_persona(domain, user_prompt=user_prompt, context=context)

    if domain == "finance_ops":
        from app.api.v1.finance_chat import _augment_finance_prompt_context, _build_finance_assembled_prompt

        prompt_context = await _augment_finance_prompt_context(
            db=db,
            business_profile_id=chat.business_profile_id,
            context=context,
            user_prompt=user_prompt,
            pinned_tasks=[],
        )
        system_prompt = await _build_finance_assembled_prompt(
            db=db,
            context=prompt_context,
            require_artifact=False,
            preferred_artifact_type="text/markdown",
            visualization_required=False,
            persona_selection=persona_selection,
            current_user=current_user,
        )
        return system_prompt, prompt_context, domain

    if domain == "engineering_ops":
        from app.api.v1.engineering_chat import _build_engineering_assembled_prompt

        prompt_context = await augment_business_provider_prompt_context(
            db=db,
            business_profile_id=chat.business_profile_id,
            context=context,
            user_prompt=user_prompt,
            current_user=current_user,
        )
        system_prompt = await _build_engineering_assembled_prompt(
            db,
            business_profile_id=str(chat.business_profile_id),
            context=prompt_context,
            persona_selection=persona_selection,
            current_user=current_user,
            profile_name=profile_name,
            profile_industry=profile_industry,
        )
        return system_prompt, prompt_context, domain

    from app.api.v1.growth import get_context_studio_system_prompt

    prompt_context = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=chat.business_profile_id,
        context=context,
        user_prompt=user_prompt,
        current_user=current_user,
    )
    system_prompt = await get_context_studio_system_prompt(
        db=db,
        mode="chat",
        persona_selection=persona_selection,
        current_user=current_user,
        user_prompt=user_prompt,
        context=prompt_context,
    )
    return system_prompt, prompt_context, domain


def _compose_ext_app_prompt(*, system_prompt: str, transcript_history: str, latest_user_message: str) -> str:
    parts = [
        "<stimulir_ext_app_turn>",
        "<system_prompt>",
        system_prompt.strip(),
        "</system_prompt>",
    ]
    if transcript_history.strip():
        parts.extend(["<conversation_history>", transcript_history.strip(), "</conversation_history>"])
    parts.extend(
        [
            "<latest_user_message>",
            latest_user_message.strip(),
            "</latest_user_message>",
            "<instructions>",
            "Use the Stimulir system prompt above as the governing behavior for this ext-app turn.",
            "If the task is domain-specific, stay in that workspace/domain and use the same continuity and action-completion standards as main chat mode.",
            "</instructions>",
            "</stimulir_ext_app_turn>",
        ]
    )
    return "\n".join(part for part in parts if part)


async def _ensure_conversation_access(db: AsyncSession, current_user: dict, conversation_id: UUID) -> AgentChat:
    stmt = select(AgentChat).where(AgentChat.id == conversation_id).options(selectinload(AgentChat.messages))
    chat = (await db.execute(stmt)).scalar_one_or_none()
    if chat is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if chat.business_profile_id is None:
        raise HTTPException(status_code=409, detail="Conversation is missing a business profile")
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=chat.business_profile_id,
        current_user=current_user,
    )
    return chat


async def _ensure_sandbox_mapping(
    db: AsyncSession,
    *,
    current_user: dict,
    chat: AgentChat,
    working_directory: Optional[str] = None,
) -> EngineeringSandboxSession:
    user_id = UUID(str(current_user["id"]))
    result = await db.execute(
        select(EngineeringSandboxSession).where(
            EngineeringSandboxSession.user_id == user_id,
            EngineeringSandboxSession.business_profile_id == chat.business_profile_id,
            EngineeringSandboxSession.chat_session_id == str(chat.id),
        )
    )
    mapping = result.scalar_one_or_none()
    workspace = str(working_directory or "/workspace").strip() or "/workspace"

    if mapping is None:
        server_id = f"extapp-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(server_id=server_id, cwd=workspace)
        upstream_id = code_runtime_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping = EngineeringSandboxSession(
            user_id=user_id,
            business_profile_id=chat.business_profile_id,
            chat_session_id=str(chat.id),
            sandbox_session_id=upstream_id,
            last_used_at=datetime.utcnow(),
        )
        db.add(mapping)
        await db.commit()
        await db.refresh(mapping)
        return mapping

    mapping.last_used_at = datetime.utcnow()
    await db.commit()

    try:
        await code_runtime_service.ensure_remote_session(str(mapping.sandbox_session_id or ""))
        return mapping
    except Exception:
        server_id = f"extapp-{uuid4().hex[:12]}"
        upstream = await code_runtime_service.create_acp_opencode_session(server_id=server_id, cwd=workspace)
        upstream_id = code_runtime_service._encode_acp_key(
            server_id=str(upstream.get("serverId") or server_id),
            session_id=str(upstream.get("sessionId") or ""),
        )
        mapping.sandbox_session_id = upstream_id
        mapping.last_used_at = datetime.utcnow()
        await db.commit()
        await db.refresh(mapping)
        return mapping


def _conversation_out(chat: AgentChat, sandbox_session_id: Optional[str] = None) -> ExtAppConversationOut:
    messages = sorted(
        list(chat.messages or []),
        key=lambda message: (int(getattr(message, "sequence_number", 0) or 0), getattr(message, "created_at", datetime.min)),
    )
    title = str(chat.title or "").strip() or "Ext App Chat"
    updated_at = messages[-1].created_at if messages else chat.completed_at or chat.created_at or datetime.utcnow()
    return ExtAppConversationOut(
        id=str(chat.id),
        title=title,
        businessProfileId=str(chat.business_profile_id),
        sandboxSessionId=sandbox_session_id,
        contextType=str(chat.context_type or EXT_APP_CONTEXT_TYPE),
        createdAt=chat.created_at or datetime.utcnow(),
        updatedAt=updated_at,
        messages=[
            ExtAppTranscriptMessageOut(
                id=str(message.id),
                role=_message_role_value(message.role),
                content=str(message.content or ""),
                sequenceNumber=int(message.sequence_number or 0),
                createdAt=message.created_at or updated_at,
            )
            for message in messages
        ],
        pendingRequests=[],
    )


@router.post("/conversations", response_model=ExtAppConversationOut)
async def create_ext_app_conversation(
    request: ExtAppConversationCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=request.business_profile_id,
        current_user=current_user,
    )

    title = _clip_text(request.title or "Ext App Chat", 120) or "Ext App Chat"
    chat = AgentChat(
        business_profile_id=request.business_profile_id,
        title=title,
        context_type=EXT_APP_CONTEXT_TYPE,
        task_id=request.task_id,
        status="running",
    )
    db.add(chat)
    await db.commit()
    await db.refresh(chat)

    initial_context = dict(request.context or {})
    initial_context["workspace_domain"] = _normalize_workspace_domain(
        str(request.workspace_domain or initial_context.get("workspace_domain") or initial_context.get("domain") or "finance_ops")
    )
    if request.task_id:
        initial_context["task_id"] = str(request.task_id)
    await _persist_ext_app_context(db, chat.id, initial_context)
    await db.commit()

    mapping = await _ensure_sandbox_mapping(
        db,
        current_user=current_user,
        chat=chat,
        working_directory=request.working_directory,
    )
    refreshed = await _ensure_conversation_access(db, current_user, chat.id)
    return _conversation_out(refreshed, sandbox_session_id=str(mapping.sandbox_session_id or ""))


@router.get("/conversations/{conversation_id}", response_model=ExtAppConversationOut)
async def get_ext_app_conversation(
    conversation_id: UUID,
    ensure_session: bool = Query(default=True, alias="ensureSession"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    chat = await _ensure_conversation_access(db, current_user, conversation_id)
    sandbox_session_id: Optional[str] = None
    if ensure_session:
        mapping = await _ensure_sandbox_mapping(db, current_user=current_user, chat=chat)
        sandbox_session_id = str(mapping.sandbox_session_id or "")
        chat = await _ensure_conversation_access(db, current_user, conversation_id)
    return _conversation_out(chat, sandbox_session_id=sandbox_session_id)


@router.post("/conversations/{conversation_id}/messages", response_model=ExtAppSendMessageResponse)
async def send_ext_app_message(
    conversation_id: UUID,
    request: ExtAppConversationMessageRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    content = str(request.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="content is required")

    chat = await _ensure_conversation_access(db, current_user, conversation_id)
    persisted_context = await _load_ext_app_context(db, chat.id)
    merged_context = {**persisted_context, **dict(request.context or {})}
    if merged_context:
        await _persist_ext_app_context(db, chat.id, merged_context)
    mapping = await _ensure_sandbox_mapping(
        db,
        current_user=current_user,
        chat=chat,
        working_directory=request.working_directory,
    )

    db.add(
        AgentMessage(
            chat_id=chat.id,
            role=MessageRole.USER,
            content=content,
            sequence_number=await _next_message_sequence(db, chat.id),
        )
    )
    await db.commit()

    system_prompt, prompt_context, workspace_domain = await _build_ext_app_system_prompt(
        db,
        current_user=current_user,
        chat=chat,
        user_prompt=content,
        base_context=merged_context,
    )
    transcript_history = _build_transcript_history(list(chat.messages or []))
    composed_prompt = _compose_ext_app_prompt(
        system_prompt=system_prompt,
        transcript_history=transcript_history,
        latest_user_message=content,
    )

    assistant_chunks: List[str] = []
    event_count = 0
    async for event in code_runtime_service.iter_prompt_events(
        sandbox_session_id=str(mapping.sandbox_session_id or ""),
        prompt=composed_prompt,
        timeout_seconds=120,
        chat_session_id=str(chat.id),
        business_profile_id=chat.business_profile_id,
        workspace_domain=workspace_domain,
        task_id=prompt_context.get("task_id"),
    ):
        event_count += 1
        await _log_debug_event(db, chat.id, event)
        event_type = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event_type == "item.delta":
            delta = str(data.get("delta") or event.get("delta") or "")
            if delta:
                assistant_chunks.append(delta)
        elif event_type == "item.completed":
            item = data.get("item") if isinstance(data.get("item"), dict) else {}
            if str(item.get("role") or "") == "assistant":
                text = _extract_text_from_parts(item.get("content"))
                if text and not assistant_chunks:
                    assistant_chunks.append(text)

    assistant_message = "".join(assistant_chunks).strip()
    db.add(
        AgentMessage(
            chat_id=chat.id,
            role=MessageRole.ASSISTANT,
            content=assistant_message,
            sequence_number=await _next_message_sequence(db, chat.id),
        )
    )
    await db.commit()

    return ExtAppSendMessageResponse(
        success=True,
        conversationId=str(chat.id),
        sandboxSessionId=str(mapping.sandbox_session_id or ""),
        assistantMessage=assistant_message,
        eventCount=event_count,
    )


@router.post("/conversations/{conversation_id}/messages/stream")
async def stream_ext_app_message(
    conversation_id: UUID,
    request: ExtAppConversationMessageRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    content = str(request.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="content is required")

    chat = await _ensure_conversation_access(db, current_user, conversation_id)
    persisted_context = await _load_ext_app_context(db, chat.id)
    merged_context = {**persisted_context, **dict(request.context or {})}
    if merged_context:
        await _persist_ext_app_context(db, chat.id, merged_context)
    mapping = await _ensure_sandbox_mapping(
        db,
        current_user=current_user,
        chat=chat,
        working_directory=request.working_directory,
    )

    db.add(
        AgentMessage(
            chat_id=chat.id,
            role=MessageRole.USER,
            content=content,
            sequence_number=await _next_message_sequence(db, chat.id),
        )
    )
    await db.commit()

    system_prompt, prompt_context, workspace_domain = await _build_ext_app_system_prompt(
        db,
        current_user=current_user,
        chat=chat,
        user_prompt=content,
        base_context=merged_context,
    )
    transcript_history = _build_transcript_history(list(chat.messages or []))
    composed_prompt = _compose_ext_app_prompt(
        system_prompt=system_prompt,
        transcript_history=transcript_history,
        latest_user_message=content,
    )

    async def event_stream() -> AsyncGenerator[str, None]:
        assistant_chunks: List[str] = []
        try:
            yield _sse(
                {
                    "type": "message.accepted",
                    "conversationId": str(chat.id),
                    "sandboxSessionId": str(mapping.sandbox_session_id or ""),
                    "content": content,
                }
            )
            async for event in code_runtime_service.iter_prompt_events(
                sandbox_session_id=str(mapping.sandbox_session_id or ""),
                prompt=composed_prompt,
                timeout_seconds=120,
                chat_session_id=str(chat.id),
                business_profile_id=chat.business_profile_id,
                workspace_domain=workspace_domain,
                task_id=prompt_context.get("task_id"),
            ):
                await _log_debug_event(db, chat.id, event)
                event_type = str(event.get("type") or "")
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                if event_type == "item.delta":
                    delta = str(data.get("delta") or event.get("delta") or "")
                    if delta:
                        assistant_chunks.append(delta)
                elif event_type == "item.completed":
                    item = data.get("item") if isinstance(data.get("item"), dict) else {}
                    if str(item.get("role") or "") == "assistant":
                        text = _extract_text_from_parts(item.get("content"))
                        if text and not assistant_chunks:
                            assistant_chunks.append(text)
                yield _sse(_adapt_sandbox_event(str(chat.id), event))

            assistant_message = "".join(assistant_chunks).strip()
            db.add(
                AgentMessage(
                    chat_id=chat.id,
                    role=MessageRole.ASSISTANT,
                    content=assistant_message,
                    sequence_number=await _next_message_sequence(db, chat.id),
                )
            )
            await db.commit()
            yield _sse(
                {
                    "type": "message.completed",
                    "conversationId": str(chat.id),
                    "assistantMessage": assistant_message,
                }
            )
        except Exception as exc:
            await db.rollback()
            yield _sse(
                {
                    "type": "error",
                    "conversationId": str(chat.id),
                    "entry": {
                        "kind": "error",
                        "status": "failed",
                        "message": str(exc),
                    },
                }
            )
        finally:
            yield _sse({"type": "done", "conversationId": str(chat.id)})

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/conversations/{conversation_id}/permissions/{permission_id}/reply")
async def reply_ext_app_permission(
    conversation_id: UUID,
    permission_id: str,
    request: ExtAppPermissionReplyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    if request.decision not in {"accept", "accept_for_session", "reject"}:
        raise HTTPException(status_code=400, detail="decision must be accept, accept_for_session, or reject")
    chat = await _ensure_conversation_access(db, current_user, conversation_id)
    mapping = await _ensure_sandbox_mapping(db, current_user=current_user, chat=chat)
    key = code_runtime_service._decode_session_key(str(mapping.sandbox_session_id or ""))
    if key.get("kind") == "acp":
        await code_runtime_service.reply_acp_permission(
            server_id=str(key.get("server_id") or ""),
            permission_id=permission_id,
            decision=request.decision,
        )
    else:
        await code_runtime_service.reply_opencode_permission(permission_id=permission_id, decision=request.decision)
    return {"success": True}


@router.post("/conversations/{conversation_id}/questions/{question_id}/reply")
async def reply_ext_app_question(
    conversation_id: UUID,
    question_id: str,
    request: ExtAppQuestionReplyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    response = str(request.response or "").strip()
    if not response:
        raise HTTPException(status_code=400, detail="response is required")
    chat = await _ensure_conversation_access(db, current_user, conversation_id)
    mapping = await _ensure_sandbox_mapping(db, current_user=current_user, chat=chat)
    key = code_runtime_service._decode_session_key(str(mapping.sandbox_session_id or ""))
    if key.get("kind") == "acp":
        await code_runtime_service.reply_acp_question(
            server_id=str(key.get("server_id") or ""),
            question_id=question_id,
            response=response,
        )
    else:
        await code_runtime_service.reply_opencode_question(question_id=question_id, response=response)
    return {"success": True}
