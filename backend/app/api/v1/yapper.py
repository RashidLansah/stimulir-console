"""
Yapper Gateway Integration API.

- POST /yapper/inbound: inbound webhook from Yapper
- POST /yapper/media/upload: upload inbound media to Supabase
- GET /yapper/sessions: proxy sessions
- GET /yapper/sessions/{session_key}: proxy session
- GET /yapper/sessions/{session_key}/messages: proxy messages
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File, Form, Request
from typing import Any, Dict, Optional
import logging

from app.core.config import settings
from app.core.database import get_async_session
from app.api import deps
from app.services.yapper_client import YapperClient
from app.services.supabase_storage import supabase_storage_service
from app.services.yapper_bridge import handle_inbound

logger = logging.getLogger(__name__)
router = APIRouter()


def _require_token(request: Request):
    token = request.headers.get("X-Yapper-Token")
    if settings.YAPPER_TOKEN and token != settings.YAPPER_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid Yapper token")


@router.post("/inbound")
async def inbound_message(request: Request, background_tasks: BackgroundTasks):
    _require_token(request)
    payload = await request.json()
    background_tasks.add_task(_handle_inbound_async, payload)
    return {"status": "accepted", "inbound_id": payload.get("inbound_id")}


async def _handle_inbound_async(payload: Dict[str, Any]) -> None:
    async with get_async_session() as db:
        try:
            await handle_inbound(db, payload)
        except Exception as e:
            logger.exception(f"Yapper inbound handling failed: {e}")


@router.post("/media/upload")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    channel: str = Form(""),
    session_key: str = Form(""),
    source_id: Optional[str] = Form(None),
):
    _require_token(request)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="No file data")

    # Store in Supabase under yapper-media/
    url = await supabase_storage_service.upload_generic(
        file_name=file.filename or "file",
        file_data=data,
        content_type=file.content_type or "application/octet-stream",
        folder_prefix="yapper-media",
    )
    if not url:
        raise HTTPException(status_code=500, detail="Upload failed")

    return {"url": url, "channel": channel, "session_key": session_key, "source_id": source_id}


@router.get("/sessions")
async def list_sessions(
    current_user: dict = Depends(deps.get_current_user),
):
    client = YapperClient()
    return await client.list_sessions()


@router.get("/sessions/{session_key}")
async def get_session(
    session_key: str,
    current_user: dict = Depends(deps.get_current_user),
):
    client = YapperClient()
    return await client.get_session(session_key)


@router.get("/sessions/{session_key}/messages")
async def get_messages(
    session_key: str,
    current_user: dict = Depends(deps.get_current_user),
):
    client = YapperClient()
    return await client.get_messages(session_key)


@router.post("/messages/send")
async def send_message(
    request: Request,
    current_user: dict = Depends(deps.get_current_user),
):
    payload = await request.json()
    client = YapperClient()
    return await client.send_message(
        session_key=payload.get("session_key"),
        text=payload.get("text"),
        attachments=payload.get("attachments"),
        channel=payload.get("channel"),
        account_id=payload.get("account_id"),
        peer_id=payload.get("peer_id"),
        reply_to=payload.get("reply_to"),
    )
