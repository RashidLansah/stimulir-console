from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from jose import jwt
from pydantic import BaseModel
import uvicorn

from .agent_runtime import AgentRuntime
from .context_builder import build_session_context
from .health import health_payload
from .llm_client import VoiceRuntimeLlmClient
from .models import VoiceSession, new_id
from .session_registry import SessionRegistry

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")

app = FastAPI(title="Stimulir Voice Agent")
registry = SessionRegistry()
llm_client = VoiceRuntimeLlmClient()
runtime = AgentRuntime(registry, llm_client)


class SessionCreateRequest(BaseModel):
    business_profile_id: str | None = None
    ops_domain: str | None = None
    task_id: str | None = None
    context_id: str | None = None
    thread_id: str | None = None
    context: dict[str, Any] | None = None


class SessionContextUpdateRequest(BaseModel):
    context: dict[str, Any]


class MessageRequest(BaseModel):
    content: str
    transport: str | None = "text"


class ConfirmationRequestModel(BaseModel):
    decision: str


def _participant_token(session: VoiceSession) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": LIVEKIT_API_KEY,
        "sub": f"user-{session.session_id}",
        "name": "Voice Runtime User",
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(hours=6)).timestamp()),
        "video": {
            "roomJoin": True,
            "room": session.room_name,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    return jwt.encode(payload, LIVEKIT_API_SECRET, algorithm="HS256")


@app.get("/healthz")
async def get_healthz() -> dict[str, object]:
    return health_payload(
        llm_configured=llm_client.is_configured(),
        session_count=registry.count(),
    )


@app.post("/sessions")
async def create_session(request: SessionCreateRequest) -> dict[str, Any]:
    payload = request.model_dump()
    context = build_session_context(payload)
    session = VoiceSession(
        session_id=new_id("session"),
        thread_id=request.thread_id or new_id("thread"),
        room_name=new_id("room"),
        business_profile_id=request.business_profile_id,
        ops_domain=context["ops_domain"],
        task_id=request.task_id,
        context_id=request.context_id,
        context=context,
    )
    registry.add(session)
    asyncio.create_task(runtime.run_initial_greeting(session))
    return {
        "sessionId": session.session_id,
        "threadId": session.thread_id,
        "roomName": session.room_name,
        "livekitUrl": LIVEKIT_URL,
        "participantToken": _participant_token(session),
        "eventsUrl": f"/sessions/{session.session_id}/events",
        "initialState": session.to_state_snapshot(),
    }


@app.get("/sessions/{session_id}")
async def get_session(session_id: str) -> dict[str, Any]:
    session = registry.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    return session.to_state_snapshot()


@app.patch("/sessions/{session_id}/context")
async def patch_session_context(session_id: str, request: SessionContextUpdateRequest) -> dict[str, Any]:
    session = registry.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    await runtime.update_context(session, request.context)
    return {"success": True, "sessionId": session.session_id, "state": session.to_state_snapshot()}


@app.get("/sessions/{session_id}/events")
async def stream_events(session_id: str) -> StreamingResponse:
    session = registry.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")

    queue = registry.subscribe(session_id)

    async def event_stream():
        try:
            yield "event: STATE_SNAPSHOT\n"
            yield f"data: {json.dumps({'type': 'STATE_SNAPSHOT', 'data': session.to_state_snapshot()})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {event['type']}\n"
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            registry.unsubscribe(session_id, queue)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/sessions/{session_id}/messages")
async def post_message(session_id: str, request: MessageRequest) -> dict[str, Any]:
    session = registry.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    await runtime.respond_to_message(session, request.content, request.transport or "text")
    return {"success": True}


@app.post("/sessions/{session_id}/confirmations/{confirmation_id}")
async def post_confirmation(
    session_id: str,
    confirmation_id: str,
    request: ConfirmationRequestModel,
) -> dict[str, Any]:
    session = registry.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Unknown voice session")
    await runtime.apply_confirmation(session, confirmation_id, request.decision)
    return {"success": True}


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=str(os.getenv("HOST") or "127.0.0.1"),
        port=int(os.getenv("PORT") or "4040"),
        log_level=str(os.getenv("LOG_LEVEL") or "info").lower(),
    )
