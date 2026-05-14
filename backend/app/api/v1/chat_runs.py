"""Durable chat-run API.

This layer lets chat execution continue in the backend after the browser
detaches, while the existing Context Studio transcript remains the UI source of
truth.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.database import get_async_session, get_db
from app.services.chat_run_service import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    _serialize_event,
    _serialize_run,
    advance_queued_chat_run,
    create_chat_run,
    delete_queued_chat_run,
    get_chat_run_for_user,
    kick_chat_run_queue,
    list_chat_run_events,
    list_chat_runs_for_user,
    request_chat_run_stop,
    update_queued_chat_run,
)

router = APIRouter()


class ChatRunMessageIn(BaseModel):
    role: str
    content: str


class CreateChatRunRequest(BaseModel):
    session_key: str = Field(..., min_length=1)
    domain: str = Field("finance")
    mode: str = Field("chat")
    messages: list[ChatRunMessageIn]
    context: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UpdateQueuedChatRunRequest(BaseModel):
    messages: list[ChatRunMessageIn] | None = None
    context: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None


class ChatRunOut(BaseModel):
    id: str
    session_key: str
    domain: str
    mode: str
    status: str
    queue_position: int
    business_profile_id: str | None = None
    parent_run_id: str | None = None
    branch_id: str | None = None
    reply_to_message_id: str | None = None
    edited_from_message_id: str | None = None
    stop_requested: bool
    error_message: str | None = None
    latest_user_message: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None


class ChatRunEventOut(BaseModel):
    id: str
    run_id: str
    seq: int
    event_type: str
    payload: dict[str, Any]
    created_at: str | None = None


def _current_user_uuid(current_user: dict[str, Any]) -> UUID:
    try:
        return UUID(str(current_user.get("id") or ""))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user") from exc


def _parse_statuses(value: str | None) -> set[str] | None:
    if not value:
        return None
    statuses = {item.strip().lower() for item in value.split(",") if item.strip()}
    return statuses or None


@router.post("", response_model=ChatRunOut)
async def create_run(
    request: CreateChatRunRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    try:
        run = await create_chat_run(
            db,
            session_key=request.session_key,
            domain=request.domain,
            mode=request.mode,
            messages=jsonable_encoder(request.messages),
            context=jsonable_encoder(request.context or {}),
            current_user=jsonable_encoder(current_user or {}),
            metadata=jsonable_encoder(request.metadata or {}),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(run)
    kick_chat_run_queue(run.internal_session_key)
    return _serialize_run(run)


@router.get("", response_model=list[ChatRunOut])
async def list_runs(
    session_key: str | None = Query(default=None),
    status: str | None = Query(default=None, description="Comma-separated status filter"),
    limit: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = _current_user_uuid(current_user)
    rows = await list_chat_runs_for_user(
        db,
        user_id=user_id,
        session_key=session_key,
        statuses=_parse_statuses(status),
        limit=limit,
    )
    if session_key:
        await db.commit()
    if session_key and rows and any(row.status in ACTIVE_STATUSES for row in rows):
        kick_chat_run_queue(rows[0].internal_session_key)
    return [_serialize_run(row) for row in rows]


@router.get("/{run_id}", response_model=ChatRunOut)
async def get_run(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    return _serialize_run(run)


@router.get("/{run_id}/events", response_model=list[ChatRunEventOut])
async def get_run_events(
    run_id: UUID,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    rows = await list_chat_run_events(db, run_id=run_id, after_seq=after_seq, limit=limit)
    return [_serialize_event(row) for row in rows]


@router.get("/{run_id}/events/stream")
async def stream_run_events(
    run_id: UUID,
    after_seq: int = Query(default=0, ge=0),
    current_user: dict = Depends(deps.get_current_user),
):
    user_id = _current_user_uuid(current_user)
    async with get_async_session() as session:
        run = await get_chat_run_for_user(session, run_id=run_id, user_id=user_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Chat run not found")

    async def event_stream():
        cursor = after_seq
        terminal = False
        idle_polls = 0
        while not terminal:
            events: list[tuple[int, str, dict[str, Any]]] = []
            async with get_async_session() as session:
                rows = await list_chat_run_events(session, run_id=run_id, after_seq=cursor, limit=100)
                for row in rows:
                    events.append((int(row.seq), row.event_type, _serialize_event(row)))
            for seq, event_type, payload in events:
                cursor = seq
                terminal = event_type in TERMINAL_STATUSES
                yield f"id: {seq}\ndata: {json.dumps(payload)}\n\n"
            if terminal:
                break
            if not events:
                idle_polls += 1
                if idle_polls >= 40:
                    idle_polls = 0
                    yield ": keep-alive\n\n"
            else:
                idle_polls = 0
            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{run_id}/stop", response_model=ChatRunOut)
async def stop_run(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    run = await request_chat_run_stop(db, run=run)
    await db.commit()
    await db.refresh(run)
    if run.status in ACTIVE_STATUSES:
        kick_chat_run_queue(run.internal_session_key)
    return _serialize_run(run)


@router.patch("/{run_id}", response_model=ChatRunOut)
async def update_run(
    run_id: UUID,
    request: UpdateQueuedChatRunRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    try:
        run = await update_queued_chat_run(
            db,
            run=run,
            messages=jsonable_encoder(request.messages) if request.messages is not None else None,
            context=jsonable_encoder(request.context) if request.context is not None else None,
            metadata=jsonable_encoder(request.metadata) if request.metadata is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(run)
    return _serialize_run(run)


@router.post("/{run_id}/advance", response_model=ChatRunOut)
async def advance_run(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    try:
        run = await advance_queued_chat_run(db, run=run)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(run)
    kick_chat_run_queue(run.internal_session_key)
    return _serialize_run(run)


@router.delete("/{run_id}", response_model=ChatRunOut)
async def delete_run(
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    run = await get_chat_run_for_user(db, run_id=run_id, user_id=_current_user_uuid(current_user))
    if run is None:
        raise HTTPException(status_code=404, detail="Chat run not found")
    try:
        run = await delete_queued_chat_run(db, run=run)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(run)
    kick_chat_run_queue(run.internal_session_key)
    return _serialize_run(run)
