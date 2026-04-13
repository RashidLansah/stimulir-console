from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.api.v1.business_settings import ensure_business_ai_feature_accessible
from app.core.config import settings
from app.core.database import get_db
from app.services.voice.context import build_voice_session_context

router = APIRouter()
logger = logging.getLogger(__name__)

VOICE_FEATURE_KEY = "voice_mode"


class VoiceSessionBootstrapRequest(BaseModel):
    business_profile_id: UUID | None = None
    ops_domain: str | None = None
    task_id: str | None = None
    context_id: str | None = None
    thread_id: str | None = None
    session_metadata: dict[str, Any] | None = None
    tutor_targets: list[dict[str, Any]] | None = None


class VoiceSessionBootstrapResponse(BaseModel):
    session_id: str
    thread_id: str | None = None
    room_name: str | None = None
    livekit_url: str
    participant_token: str
    events_url: str
    initial_state: dict[str, Any] | None = None


class VoiceSessionContextUpdateRequest(VoiceSessionBootstrapRequest):
    pass


class VoiceSessionMessageRequest(BaseModel):
    business_profile_id: UUID | None = None
    text: str | None = Field(default=None, min_length=1, max_length=12000)
    content: str | None = None
    transport: str | None = None

    @model_validator(mode='before')
    @classmethod
    def _normalize_text(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if not values.get('text') and values.get('content'):
                values['text'] = values['content']
        return values

    @model_validator(mode='after')
    def _ensure_text(self) -> 'VoiceSessionMessageRequest':
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError('text is required')
        return self


class VoiceSessionDecisionRequest(BaseModel):
    business_profile_id: UUID | None = None
    decision: Literal["approve", "reject"]


class VoiceSessionSpeechRequest(BaseModel):
    business_profile_id: UUID | None = None
    text: str | None = Field(default=None, min_length=1, max_length=12000)
    input: str | None = None
    voice: str | None = Field(default=None, max_length=120)
    response_format: Literal["mp3", "wav"] | None = "mp3"

    @model_validator(mode='before')
    @classmethod
    def _normalize_text(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if not values.get('text') and values.get('input'):
                values['text'] = values['input']
        return values

    @model_validator(mode='after')
    def _ensure_text(self) -> 'VoiceSessionSpeechRequest':
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError('text is required')
        return self


def _voice_agent_base_url() -> str:
    base = str(getattr(settings, "VOICE_AGENT_API_BASE_URL", "") or "").strip().rstrip("/")
    if base:
        return base
    fallback = "http://host.docker.internal:4040" if os.path.exists("/.dockerenv") else "http://127.0.0.1:4040"
    logger.info("VOICE_AGENT_API_BASE_URL is not configured; falling back to local voice agent at %s", fallback)
    return fallback


def _voice_agent_headers(*, accept: str) -> dict[str, str]:
    headers: dict[str, str] = {"Accept": accept}
    api_key = str(getattr(settings, "VOICE_AGENT_API_KEY", "") or "").strip()
    if not api_key:
        return headers
    if api_key.lower().startswith("bearer "):
        headers["Authorization"] = api_key
    else:
        headers["X-API-Key"] = api_key
    return headers


def _hybrie_base_url() -> str:
    base = str(
        getattr(settings, "HYBRIE_API_URL", "")
        or getattr(settings, "HYBRIE_ENDPOINT", "")
        or ""
    ).strip().rstrip("/")
    if base:
        return base
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="HybrIE API URL is not configured for cloud voice playback",
    )


def _hybrie_headers(*, accept: str) -> dict[str, str]:
    api_key = str(getattr(settings, "HYBRIE_API_KEY", "") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HybrIE API key is not configured for cloud voice playback",
        )
    return {
        "Accept": accept,
        "Authorization": api_key if api_key.lower().startswith("bearer ") else f"Bearer {api_key}",
        "Content-Type": "application/json",
        "x-hybrie-execution-mode": "cloud",
    }


def _first_string(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _parse_upstream_error(response: httpx.Response) -> str:
    raw = (response.text or "").strip()
    if not raw:
        return f"upstream returned {response.status_code}"
    try:
        parsed = response.json()
    except Exception:
        return raw[:500]

    if isinstance(parsed, dict):
        for key in ("detail", "error", "message"):
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return raw[:500]


async def _resolve_scope_and_guard_voice_access(
    *,
    request: Request,
    db: AsyncSession,
    current_user: dict[str, Any],
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        required=True,
        context=context,
    )
    assert scope is not None
    await ensure_business_ai_feature_accessible(
        db,
        scope.business_profile_id,
        current_user,
        VOICE_FEATURE_KEY,
        detail="Voice Mode is disabled for this business",
    )
    return scope.business_profile_id


@router.post("/voice-sessions", response_model=VoiceSessionBootstrapResponse)
async def create_voice_session(
    payload: VoiceSessionBootstrapRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> VoiceSessionBootstrapResponse:
    business_profile_id = await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="voice session bootstrap",
    )

    base_url = _voice_agent_base_url()
    timeout_seconds = max(5.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))
    try:
        voice_context = await build_voice_session_context(
            db,
            business_profile_id=business_profile_id,
            current_user=current_user,
            ops_domain=payload.ops_domain,
            task_id=payload.task_id,
            context_id=payload.context_id,
            thread_id=payload.thread_id,
            session_metadata=payload.session_metadata,
            tutor_targets=payload.tutor_targets,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("voice_session_context_build_failed business_profile_id=%s", business_profile_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Voice session context build failed: {exc}",
        ) from exc
    upstream_payload = {
        "business_profile_id": str(business_profile_id),
        "ops_domain": voice_context.get("ops_domain"),
        "task_id": str(payload.task_id or "").strip() or None,
        "context_id": str(payload.context_id or "").strip() or None,
        "thread_id": str(payload.thread_id or "").strip() or None,
        "context": voice_context,
    }

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(
            f"{base_url}/sessions",
            headers=_voice_agent_headers(accept="application/json"),
            json=upstream_payload,
        )

    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Voice session bootstrap failed: {_parse_upstream_error(response)}",
        )

    try:
        raw = response.json()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Voice session bootstrap returned invalid JSON",
        ) from exc

    if not isinstance(raw, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Voice session bootstrap returned an invalid response payload",
        )

    session_id = _first_string(raw, "session_id", "sessionId")
    thread_id = _first_string(raw, "thread_id", "threadId") or None
    livekit_url = _first_string(raw, "livekit_url", "livekitUrl")
    participant_token = _first_string(raw, "participant_token", "participantToken")
    room_name = _first_string(raw, "room_name", "roomName") or None
    initial_state = raw.get("initial_state") or raw.get("initialState")
    if initial_state is not None and not isinstance(initial_state, dict):
        initial_state = None

    if not session_id or not livekit_url or not participant_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Voice session bootstrap response is missing required fields",
        )

    events_url = (
        f"/api/v1/voice-sessions/{quote(session_id, safe='')}/events"
        f"?business_profile_id={business_profile_id}"
    )
    return VoiceSessionBootstrapResponse(
        session_id=session_id,
        thread_id=thread_id,
        room_name=room_name,
        livekit_url=livekit_url,
        participant_token=participant_token,
        events_url=events_url,
        initial_state=initial_state,
    )


@router.get("/voice-sessions/{session_id}/events")
async def stream_voice_session_events(
    session_id: str,
    request: Request,
    business_profile_id: UUID | None = Query(default=None),
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> StreamingResponse:
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="session_id is required")

    await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="voice session event stream",
    )

    base_url = _voice_agent_base_url()
    timeout_seconds = max(5.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))
    timeout = httpx.Timeout(connect=timeout_seconds, read=None, write=timeout_seconds, pool=timeout_seconds)
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    async def event_stream():
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "GET",
                    f"{base_url}/sessions/{quote(normalized_session_id, safe='')}/events",
                    headers=_voice_agent_headers(accept="text/event-stream"),
                ) as response:
                    if response.status_code >= 400:
                        detail = (await response.aread()).decode("utf-8", errors="ignore").strip()
                        message = detail[:500] if detail else f"upstream returned {response.status_code}"
                        payload = {
                            "type": "RUN_ERROR",
                            "message": f"Voice event stream failed: {message}",
                        }
                        yield f"event: error\ndata: {json.dumps(payload)}\n\n"
                        return

                    async for chunk in response.aiter_bytes():
                        if await request.is_disconnected():
                            break
                        if chunk:
                            yield chunk
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            payload = {
                "type": "RUN_ERROR",
                "message": f"Voice event stream disconnected: {str(exc)}",
            }
            yield f"event: error\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=sse_headers)


@router.patch("/voice-sessions/{session_id}/context")
async def update_voice_session_context(
    session_id: str,
    payload: VoiceSessionContextUpdateRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> dict[str, Any]:
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="session_id is required")

    business_profile_id = await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="voice session context update",
    )

    try:
        voice_context = await build_voice_session_context(
            db,
            business_profile_id=business_profile_id,
            current_user=current_user,
            ops_domain=payload.ops_domain,
            task_id=payload.task_id,
            context_id=payload.context_id,
            thread_id=payload.thread_id,
            session_metadata=payload.session_metadata,
            tutor_targets=payload.tutor_targets,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("voice_session_context_update_failed business_profile_id=%s", business_profile_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Voice session context build failed: {exc}",
        ) from exc

    base_url = _voice_agent_base_url()
    timeout_seconds = max(5.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.patch(
            f"{base_url}/sessions/{quote(normalized_session_id, safe='')}/context",
            headers={
                **_voice_agent_headers(accept="application/json"),
                "Content-Type": "application/json",
            },
            json={"context": voice_context},
        )

    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Voice context update failed: {_parse_upstream_error(response)}",
        )

    try:
        parsed = response.json()
    except Exception:
        parsed = {"status": "updated"}
    if isinstance(parsed, dict):
        return parsed
    return {"status": "updated"}


@router.post("/voice-sessions/{session_id}/messages")
async def send_voice_session_message(
    session_id: str,
    payload: VoiceSessionMessageRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> dict[str, Any]:
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="session_id is required")

    await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="voice session message",
    )

    text = str(payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Message text cannot be empty")

    base_url = _voice_agent_base_url()
    timeout_seconds = max(5.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(
            f"{base_url}/sessions/{quote(normalized_session_id, safe='')}/messages",
            headers={
                **_voice_agent_headers(accept="application/json"),
                "Content-Type": "application/json",
            },
            json={"content": text, "transport": "text"},
        )

    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Voice message failed: {_parse_upstream_error(response)}",
        )

    try:
        parsed = response.json()
    except Exception:
        parsed = {"status": "queued"}
    if isinstance(parsed, dict):
        return parsed
    return {"status": "queued"}


@router.post("/voice-sessions/{session_id}/confirmations/{confirmation_id}")
async def submit_voice_session_confirmation(
    session_id: str,
    confirmation_id: str,
    payload: VoiceSessionDecisionRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> dict[str, Any]:
    normalized_session_id = str(session_id or "").strip()
    normalized_confirmation_id = str(confirmation_id or "").strip()
    if not normalized_session_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="session_id is required")
    if not normalized_confirmation_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="confirmation_id is required")

    await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="voice confirmation",
    )

    base_url = _voice_agent_base_url()
    timeout_seconds = max(5.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(
            (
                f"{base_url}/sessions/{quote(normalized_session_id, safe='')}"
                f"/confirmations/{quote(normalized_confirmation_id, safe='')}"
            ),
            headers={
                **_voice_agent_headers(accept="application/json"),
                "Content-Type": "application/json",
            },
            json={"decision": payload.decision},
        )

    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Voice confirmation failed: {_parse_upstream_error(response)}",
        )

    try:
        parsed = response.json()
    except Exception:
        parsed = {"status": "queued"}
    if isinstance(parsed, dict):
        return parsed
    return {"status": "queued"}


@router.post("/voice-sessions/{session_id}/speech")
async def synthesize_voice_session_speech(
    session_id: str,
    payload: VoiceSessionSpeechRequest,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict[str, Any] = Depends(deps.get_current_user),
) -> Response:
    normalized_session_id = str(session_id or "").strip()
    if not normalized_session_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="session_id is required")

    await _resolve_scope_and_guard_voice_access(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="voice speech synthesis",
    )

    text = str(payload.text or "").strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Speech text cannot be empty")

    upstream_payload: dict[str, Any] = {
        "input": text,
        "response_format": payload.response_format or "mp3",
        "metadata": {
            "session_id": normalized_session_id,
            "transport": "stimulir_voice_session",
        },
    }
    voice = str(payload.voice or "").strip()
    if voice:
        upstream_payload["voice"] = voice

    base_url = _hybrie_base_url()
    timeout_seconds = max(10.0, float(getattr(settings, "VOICE_AGENT_TIMEOUT_SECONDS", 30)))
    timeout = httpx.Timeout(connect=timeout_seconds, read=timeout_seconds, write=timeout_seconds, pool=timeout_seconds)

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{base_url}/v1/audio/speech",
            headers=_hybrie_headers(accept="audio/mpeg, audio/wav, application/octet-stream"),
            json=upstream_payload,
        )

    if response.status_code >= 400:
        raise HTTPException(
            status_code=response.status_code,
            detail=f"Voice speech synthesis failed: {_parse_upstream_error(response)}",
        )

    content_type = response.headers.get("content-type", "").strip() or (
        "audio/wav" if (payload.response_format or "mp3") == "wav" else "audio/mpeg"
    )
    return Response(
        content=response.content,
        media_type=content_type,
        headers={"Cache-Control": "no-store"},
    )
