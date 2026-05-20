"""Durable chat-run queue and background execution service."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Mapping
from uuid import UUID

from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_async_session
from app.models.agent_trace import AgentChat, AgentChatBranch, AgentMessage
from app.models.chat_run import ChatRun, ChatRunEvent
from app.services.context_studio_run_store import build_internal_chat_session_key

logger = logging.getLogger(__name__)


ACTIVE_STATUSES = {"queued", "running", "stopping"}
TERMINAL_STATUSES = {"completed", "failed", "stopped", "cancelled"}
RUNNING_STATUSES = {"running", "stopping"}
STALE_REAP_STATUSES = {"queued", "running", "stopping"}
CHAT_RUN_STREAM_IDLE_TIMEOUT_SECONDS = 180
CHAT_RUN_STALE_TIMEOUT_SECONDS = 600

_queue_tasks: dict[str, asyncio.Task[None]] = {}


class ChatRunStreamIdleTimeout(TimeoutError):
    """Raised when a workspace stream stops producing events without ending."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_or_none(value: Any) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(str(value))
    except Exception:
        return None


def _normalize_domain(value: Any) -> str:
    normalized = str(value or "finance").strip().lower()
    if normalized.endswith("_ops"):
        normalized = normalized[:-4]
    if normalized not in {"finance", "growth", "engineering"}:
        normalized = "finance"
    return normalized


def _extract_business_profile_id(context: Mapping[str, Any] | None) -> UUID | None:
    if not context:
        return None
    return _uuid_or_none(
        context.get("business_profile_id")
        or context.get("businessProfileId")
        or (context.get("metadata") or {}).get("businessProfileId")
        or (context.get("metadata") or {}).get("business_profile_id")
    )


def _extract_branch_id(context: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None = None) -> UUID | None:
    return _uuid_or_none(
        (context or {}).get("branch_id")
        or (context or {}).get("branchId")
        or (metadata or {}).get("branch_id")
        or (metadata or {}).get("branchId")
    )


def _extract_reply_to_message_id(context: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None = None) -> UUID | None:
    return _uuid_or_none(
        (context or {}).get("reply_to_message_id")
        or (context or {}).get("replyToMessageId")
        or (metadata or {}).get("reply_to_message_id")
        or (metadata or {}).get("replyToMessageId")
    )


def _extract_edited_from_message_id(context: Mapping[str, Any] | None, metadata: Mapping[str, Any] | None = None) -> UUID | None:
    return _uuid_or_none(
        (context or {}).get("edited_from_message_id")
        or (context or {}).get("editedFromMessageId")
        or (metadata or {}).get("edited_from_message_id")
        or (metadata or {}).get("editedFromMessageId")
    )


def _serialize_run(row: ChatRun) -> dict[str, Any]:
    request_json = row.request_json if isinstance(row.request_json, dict) else {}
    latest_user_message = ""
    for item in reversed(list(request_json.get("messages") or [])):
        if not isinstance(item, dict):
            continue
        if str(item.get("role") or "").strip().lower() != "user":
            continue
        latest_user_message = str(item.get("content") or "").strip()
        if latest_user_message:
            break

    return {
        "id": str(row.id),
        "session_key": row.session_key,
        "domain": row.domain,
        "mode": row.mode,
        "status": row.status,
        "queue_position": row.queue_position,
        "business_profile_id": str(row.business_profile_id) if row.business_profile_id else None,
        "parent_run_id": str(row.parent_run_id) if row.parent_run_id else None,
        "branch_id": str(row.branch_id) if row.branch_id else None,
        "reply_to_message_id": str(row.reply_to_message_id) if row.reply_to_message_id else None,
        "edited_from_message_id": str(row.edited_from_message_id) if row.edited_from_message_id else None,
        "stop_requested": bool(row.stop_requested),
        "error_message": row.error_message,
        "latest_user_message": latest_user_message or None,
        "metadata": row.metadata_json if isinstance(row.metadata_json, dict) else {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


def _serialize_event(row: ChatRunEvent) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "run_id": str(row.run_id),
        "seq": row.seq,
        "event_type": row.event_type,
        "payload": row.payload or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def _reap_stale_chat_runs(
    db: AsyncSession,
    *,
    internal_session_key: str,
) -> int:
    """Close orphaned active runs so queued work is not blocked forever."""
    cutoff = _utcnow() - timedelta(seconds=CHAT_RUN_STALE_TIMEOUT_SECONDS)
    result = await db.execute(
        select(ChatRun)
        .where(
            ChatRun.internal_session_key == internal_session_key,
            ChatRun.status.in_(STALE_REAP_STATUSES),
            ChatRun.updated_at < cutoff,
        )
        .order_by(ChatRun.updated_at.asc())
    )
    stale_runs = list(result.scalars().all())
    if not stale_runs:
        return 0

    now = _utcnow()
    for run in stale_runs:
        was_queued = run.status == "queued"
        run.status = "cancelled" if was_queued else "failed"
        run.error_message = (
            "Queued chat run expired before execution."
            if was_queued
            else "Chat run stalled without stream activity."
        )
        run.completed_at = now
        run.updated_at = now
        await append_chat_run_event(
            db,
            run_id=run.id,
            event_type=run.status,
            payload={
                "error": run.error_message,
                "reason": "stale_queued_run_reaped" if was_queued else "stale_running_run_reaped",
                "idle_timeout_seconds": CHAT_RUN_STALE_TIMEOUT_SECONDS,
            },
        )
    return len(stale_runs)


async def create_chat_run(
    db: AsyncSession,
    *,
    session_key: str,
    domain: str,
    mode: str,
    messages: list[dict[str, Any]],
    context: dict[str, Any] | None,
    current_user: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> ChatRun:
    user_id = _uuid_or_none(current_user.get("id"))
    if user_id is None:
        raise ValueError("Invalid authenticated user")

    clean_session_key = str(session_key or "").strip()
    if not clean_session_key:
        raise ValueError("Missing chat session key")

    internal_session_key = build_internal_chat_session_key(
        user_id=str(user_id),
        session_key=clean_session_key,
    )
    normalized_domain = _normalize_domain(domain or (context or {}).get("domain"))
    await _reap_stale_chat_runs(db, internal_session_key=internal_session_key)
    active_count = await db.scalar(
        select(func.count())
        .select_from(ChatRun)
        .where(
            ChatRun.internal_session_key == internal_session_key,
            ChatRun.status.in_(ACTIVE_STATUSES),
        )
    )
    queue_position = int(active_count or 0)
    parent_run_id = None
    if queue_position > 0:
        parent_run_id = await db.scalar(
            select(ChatRun.id)
            .where(
                ChatRun.internal_session_key == internal_session_key,
                ChatRun.status.in_(ACTIVE_STATUSES),
            )
            .order_by(ChatRun.created_at.desc())
            .limit(1)
        )

    context_payload = dict(context or {})
    metadata_payload = dict(metadata or {})
    branch_id = _extract_branch_id(context_payload, metadata_payload)
    reply_to_message_id = _extract_reply_to_message_id(context_payload, metadata_payload)
    edited_from_message_id = _extract_edited_from_message_id(context_payload, metadata_payload)
    if branch_id:
        context_payload.setdefault("branch_id", str(branch_id))
    if reply_to_message_id:
        context_payload.setdefault("reply_to_message_id", str(reply_to_message_id))
    if edited_from_message_id:
        context_payload.setdefault("edited_from_message_id", str(edited_from_message_id))

    run = ChatRun(
        session_key=clean_session_key,
        internal_session_key=internal_session_key,
        business_profile_id=_extract_business_profile_id(context_payload),
        user_id=user_id,
        domain=normalized_domain,
        mode=str(mode or "chat").strip() or "chat",
        status="queued",
        queue_position=queue_position,
        parent_run_id=parent_run_id,
        branch_id=branch_id,
        reply_to_message_id=reply_to_message_id,
        edited_from_message_id=edited_from_message_id,
        request_json={
            "messages": messages,
            "mode": str(mode or "chat").strip() or "chat",
            "context": context_payload,
        },
        request_user_json=dict(current_user or {}),
        metadata_json=metadata_payload,
    )
    db.add(run)
    await db.flush()
    await append_chat_run_event(
        db,
        run_id=run.id,
        event_type="queued",
        payload={"queue_position": queue_position},
    )
    return run


async def get_chat_run_for_user(
    db: AsyncSession,
    *,
    run_id: UUID,
    user_id: UUID,
) -> ChatRun | None:
    result = await db.execute(
        select(ChatRun).where(ChatRun.id == run_id, ChatRun.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def list_chat_runs_for_user(
    db: AsyncSession,
    *,
    user_id: UUID,
    session_key: str | None = None,
    statuses: set[str] | None = None,
    limit: int = 50,
) -> list[ChatRun]:
    stmt = select(ChatRun).where(ChatRun.user_id == user_id)
    if session_key:
        internal_key = build_internal_chat_session_key(
            user_id=str(user_id),
            session_key=session_key,
        )
        await _reap_stale_chat_runs(db, internal_session_key=internal_key)
        stmt = stmt.where(ChatRun.internal_session_key == internal_key)
    if statuses:
        stmt = stmt.where(ChatRun.status.in_(statuses))
    stmt = stmt.order_by(ChatRun.created_at.desc()).limit(max(1, min(limit, 100)))
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def list_chat_run_events(
    db: AsyncSession,
    *,
    run_id: UUID,
    after_seq: int = 0,
    limit: int = 500,
) -> list[ChatRunEvent]:
    result = await db.execute(
        select(ChatRunEvent)
        .where(ChatRunEvent.run_id == run_id, ChatRunEvent.seq > after_seq)
        .order_by(ChatRunEvent.seq.asc())
        .limit(max(1, min(limit, 1000)))
    )
    return list(result.scalars().all())


async def append_chat_run_event(
    db: AsyncSession,
    *,
    run_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> ChatRunEvent:
    next_seq = await db.scalar(
        select(func.coalesce(func.max(ChatRunEvent.seq), 0) + 1).where(
            ChatRunEvent.run_id == run_id
        )
    )
    event = ChatRunEvent(
        run_id=run_id,
        seq=int(next_seq or 1),
        event_type=event_type,
        payload=payload,
    )
    db.add(event)
    await db.execute(
        update(ChatRun)
        .where(ChatRun.id == run_id)
        .values(updated_at=_utcnow())
    )
    await db.flush()
    return event


async def append_chat_run_event_by_id(
    run_id: UUID,
    *,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    async with get_async_session() as db:
        await append_chat_run_event(
            db,
            run_id=run_id,
            event_type=event_type,
            payload=payload,
        )
        await db.commit()


async def request_chat_run_stop(db: AsyncSession, *, run: ChatRun) -> ChatRun:
    now = _utcnow()
    if run.status == "queued":
        run.status = "cancelled"
        run.stop_requested = True
        run.completed_at = now
        run.updated_at = now
        await append_chat_run_event(
            db,
            run_id=run.id,
            event_type="cancelled",
            payload={"reason": "queued_run_cancelled"},
        )
        return run
    if run.status in TERMINAL_STATUSES:
        return run
    run.status = "stopping"
    run.stop_requested = True
    run.updated_at = now
    await append_chat_run_event(
        db,
        run_id=run.id,
        event_type="stop_requested",
        payload={},
    )
    return run


async def update_queued_chat_run(
    db: AsyncSession,
    *,
    run: ChatRun,
    messages: list[dict[str, Any]] | None = None,
    context: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> ChatRun:
    if run.status != "queued":
        raise ValueError("Only queued chat runs can be edited")
    request_json = dict(run.request_json or {})
    if messages is not None:
        request_json["messages"] = messages
    if context is not None:
        request_json["context"] = context
    if metadata is not None:
        run.metadata_json = metadata
    run.request_json = request_json
    run.updated_at = _utcnow()
    await append_chat_run_event(
        db,
        run_id=run.id,
        event_type="edited",
        payload={"edited": True},
    )
    return run


async def delete_queued_chat_run(db: AsyncSession, *, run: ChatRun) -> ChatRun:
    if run.status != "queued":
        raise ValueError("Only queued chat runs can be deleted")
    run.status = "cancelled"
    run.stop_requested = True
    run.completed_at = _utcnow()
    await append_chat_run_event(
        db,
        run_id=run.id,
        event_type="cancelled",
        payload={"reason": "queued_run_deleted"},
    )
    return run


async def advance_queued_chat_run(db: AsyncSession, *, run: ChatRun) -> ChatRun:
    if run.status != "queued":
        raise ValueError("Only queued chat runs can be advanced")
    await db.execute(
        update(ChatRun)
        .where(
            ChatRun.internal_session_key == run.internal_session_key,
            ChatRun.status == "queued",
            ChatRun.id != run.id,
        )
        .values(queue_position=ChatRun.queue_position + 1)
    )
    run.queue_position = 0
    run.updated_at = _utcnow()
    await append_chat_run_event(
        db,
        run_id=run.id,
        event_type="advanced",
        payload={},
    )
    return run


async def _is_stop_requested(run_id: UUID) -> bool:
    async with get_async_session() as db:
        value = await db.scalar(select(ChatRun.stop_requested).where(ChatRun.id == run_id))
        return bool(value)


async def _mark_run_terminal(run_id: UUID, status: str, *, error_message: str | None = None) -> None:
    now = _utcnow()
    async with get_async_session() as db:
        row = await db.get(ChatRun, run_id)
        if row is None:
            return
        row.status = status
        row.error_message = error_message
        row.completed_at = now
        row.updated_at = now
        await append_chat_run_event(
            db,
            run_id=run_id,
            event_type=status,
            payload={"error": error_message} if error_message else {},
        )
        await db.commit()


def _coerce_stream_line(raw: Any) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _parse_sse_payload(line: str) -> dict[str, Any] | None:
    stripped = line.strip()
    if not stripped.startswith("data:"):
        return None
    data = stripped[5:].strip()
    if not data or data == "[DONE]":
        return {"type": "done"}
    try:
        parsed = json.loads(data)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {"raw": data}


async def _iter_streaming_response(
    response: StreamingResponse,
    *,
    idle_timeout_seconds: float = CHAT_RUN_STREAM_IDLE_TIMEOUT_SECONDS,
) -> AsyncIterator[str]:
    iterator = getattr(response, "body_iterator", None)
    if iterator is None:
        return
    while True:
        try:
            raw = await asyncio.wait_for(iterator.__anext__(), timeout=idle_timeout_seconds)
        except StopAsyncIteration:
            break
        except asyncio.TimeoutError as exc:
            raise ChatRunStreamIdleTimeout(
                f"Chat run stream stalled for {idle_timeout_seconds:g}s without emitting an event."
            ) from exc
        yield _coerce_stream_line(raw)


async def _open_workspace_stream(
    *,
    domain: str,
    request_json: dict[str, Any],
    current_user: dict[str, Any],
    db: AsyncSession,
) -> StreamingResponse:
    x_business_profile_id = str(
        (request_json.get("context") or {}).get("business_profile_id")
        or (request_json.get("context") or {}).get("businessProfileId")
        or ""
    ).strip() or None

    if domain == "growth":
        from app.api.v1.growth import ChatRequest, chat_completion_stream

        return await chat_completion_stream(
            request=ChatRequest(**request_json),
            http_request=None,
            x_business_profile_id=x_business_profile_id,
            db=db,
            current_user=current_user,
        )
    if domain == "engineering":
        from app.api.v1.engineering_chat import ChatRequest, engineering_chat_stream

        return await engineering_chat_stream(
            request=ChatRequest(**request_json),
            http_request=None,
            x_business_profile_id=x_business_profile_id,
            db=db,
            current_user=current_user,
        )

    from app.api.v1.finance_chat import ChatRequest, finance_chat_stream

    return await finance_chat_stream(
        request=ChatRequest(**request_json),
        http_request=None,
        x_business_profile_id=x_business_profile_id,
        db=db,
        current_user=current_user,
    )


def _message_role_value(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


def _sort_agent_messages(messages: list[AgentMessage]) -> list[AgentMessage]:
    return sorted(
        messages,
        key=lambda item: (
            int(getattr(item, "sequence_number", 0) or 0),
            getattr(item, "created_at", datetime.min.replace(tzinfo=None)),
            str(getattr(item, "id", "") or ""),
        ),
    )


def _materialize_chat_run_messages(chat: AgentChat, *, branch_id: UUID | None) -> list[AgentMessage]:
    messages = list(chat.messages or [])
    if not messages:
        return []

    branches = list(getattr(chat, "branches", None) or [])
    selected_branch_id = branch_id or getattr(chat, "active_branch_id", None)
    selected_branch = next((branch for branch in branches if branch.id == selected_branch_id), None)
    if selected_branch is None and selected_branch_id:
        selected_branch = AgentChatBranch(id=selected_branch_id, chat_id=chat.id)
    if selected_branch is None:
        return _sort_agent_messages(messages)

    by_id = {message.id: message for message in messages}
    leaf_id = getattr(selected_branch, "active_leaf_message_id", None)
    if leaf_id is None:
        branch_messages = [message for message in messages if getattr(message, "branch_id", None) == selected_branch.id]
        if branch_messages:
            leaf_id = _sort_agent_messages(branch_messages)[-1].id
    if leaf_id is None or leaf_id not in by_id:
        return _sort_agent_messages(messages)

    path: list[AgentMessage] = []
    seen: set[UUID] = set()
    cursor_id = leaf_id
    while cursor_id and cursor_id in by_id and cursor_id not in seen:
        seen.add(cursor_id)
        message = by_id[cursor_id]
        path.append(message)
        cursor_id = getattr(message, "parent_message_id", None)
    path.reverse()
    return path or _sort_agent_messages(messages)


async def _refresh_request_messages_from_transcript(
    db: AsyncSession,
    *,
    run: ChatRun,
    request_json: dict[str, Any],
) -> dict[str, Any]:
    original_messages = [
        item for item in list(request_json.get("messages") or []) if isinstance(item, dict)
    ]
    latest_user = next(
        (
            str(item.get("content") or "")
            for item in reversed(original_messages)
            if _message_role_value(item.get("role")) == "user" and str(item.get("content") or "").strip()
        ),
        "",
    )
    if not latest_user:
        return request_json

    result = await db.execute(
        select(AgentChat)
        .where(AgentChat.communication_session_key == run.internal_session_key)
        .options(selectinload(AgentChat.messages), selectinload(AgentChat.branches))
    )
    chat = result.scalar_one_or_none()
    if chat is None:
        return request_json

    transcript_messages: list[dict[str, str]] = []
    for message in _materialize_chat_run_messages(chat, branch_id=getattr(run, "branch_id", None)):
        role = _message_role_value(message.role)
        if role not in {"user", "assistant", "system"}:
            continue
        content = str(message.content or "").strip()
        if not content:
            continue
        transcript_messages.append({"role": role, "content": content})

    if not transcript_messages:
        return request_json

    system_messages = [
        {"role": "system", "content": str(item.get("content") or "")}
        for item in original_messages
        if _message_role_value(item.get("role")) == "system" and str(item.get("content") or "").strip()
    ]
    already_has_latest_user = (
        transcript_messages[-1].get("role") == "user"
        and transcript_messages[-1].get("content") == latest_user
    )
    merged_messages = [
        *system_messages,
        *transcript_messages,
        *([] if already_has_latest_user else [{"role": "user", "content": latest_user}]),
    ]
    return {
        **request_json,
        "messages": merged_messages,
    }


async def _execute_chat_run(run_id: UUID) -> None:
    stopped = False
    try:
        async with get_async_session() as db:
            run = await db.get(ChatRun, run_id)
            if run is None:
                return
            if run.stop_requested:
                await _mark_run_terminal(run_id, "stopped")
                return
            request_json = await _refresh_request_messages_from_transcript(
                db,
                run=run,
                request_json=dict(run.request_json or {}),
            )
            current_user = dict(run.request_user_json or {})
            domain = _normalize_domain(run.domain)
            await append_chat_run_event(
                db,
                run_id=run_id,
                event_type="started",
                payload={"domain": domain},
            )
            await db.commit()
            response = await _open_workspace_stream(
                domain=domain,
                request_json=request_json,
                current_user=current_user,
                db=db,
            )
            async for line in _iter_streaming_response(response):
                payload = _parse_sse_payload(line)
                if payload is not None:
                    await append_chat_run_event_by_id(
                        run_id,
                        event_type=str(payload.get("type") or "sse"),
                        payload=payload,
                    )
                if await _is_stop_requested(run_id):
                    stopped = True
                    break
        await _mark_run_terminal(run_id, "stopped" if stopped else "completed")
    except Exception as exc:
        logger.exception("Durable chat run failed", extra={"run_id": str(run_id)})
        await _mark_run_terminal(run_id, "failed", error_message=str(exc))


async def _claim_next_run(internal_session_key: str) -> UUID | None:
    async with get_async_session() as db:
        reaped = await _reap_stale_chat_runs(db, internal_session_key=internal_session_key)
        if reaped:
            await db.commit()
        # Phase 1: Fast-path running status check (Non-locking)
        # We query first without locking to quickly exit if a run is already active
        # in the database, avoiding database lock overhead on the hot path.
        running = await db.scalar(
            select(ChatRun.id)
            .where(
                ChatRun.internal_session_key == internal_session_key,
                ChatRun.status.in_(RUNNING_STATUSES),
            )
            .limit(1)
        )
        if running:
            return None

        # Phase 2: Locked queued claim (SELECT FOR UPDATE SKIP LOCKED)
        # Under concurrent multi-worker environments, a TOCTOU race can occur where
        # two processes pass the running check before either commits. To prevent
        # them from claiming the same queued run, we use with_for_update(skip_locked=True)
        # to ensure that one worker locks and claims the top run, and the other worker
        # safely skips it (returning None if no other queued items are available).
        result = await db.execute(
            select(ChatRun)
            .where(
                ChatRun.internal_session_key == internal_session_key,
                ChatRun.status == "queued",
            )
            .order_by(ChatRun.queue_position.asc(), ChatRun.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        run = result.scalar_one_or_none()
        if run is None:
            return None
        now = _utcnow()
        run.status = "running"
        run.started_at = now
        run.updated_at = now
        await append_chat_run_event(
            db,
            run_id=run.id,
            event_type="claimed",
            payload={},
        )
        await db.commit()
        return run.id


async def _run_session_queue(internal_session_key: str) -> None:
    try:
        while True:
            run_id = await _claim_next_run(internal_session_key)
            if run_id is None:
                return
            await _execute_chat_run(run_id)
    finally:
        task = _queue_tasks.get(internal_session_key)
        if task is asyncio.current_task():
            _queue_tasks.pop(internal_session_key, None)


def kick_chat_run_queue(internal_session_key: str) -> None:
    existing = _queue_tasks.get(internal_session_key)
    if existing is not None and not existing.done():
        return
    loop = asyncio.get_running_loop()
    _queue_tasks[internal_session_key] = loop.create_task(
        _run_session_queue(internal_session_key),
        name=f"chat-run-queue:{internal_session_key[-48:]}",
    )


__all__ = [
    "ACTIVE_STATUSES",
    "CHAT_RUN_STREAM_IDLE_TIMEOUT_SECONDS",
    "CHAT_RUN_STALE_TIMEOUT_SECONDS",
    "ChatRunStreamIdleTimeout",
    "TERMINAL_STATUSES",
    "advance_queued_chat_run",
    "create_chat_run",
    "delete_queued_chat_run",
    "get_chat_run_for_user",
    "kick_chat_run_queue",
    "list_chat_run_events",
    "list_chat_runs_for_user",
    "request_chat_run_stop",
    "update_queued_chat_run",
    "_serialize_event",
    "_serialize_run",
]
