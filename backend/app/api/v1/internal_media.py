from __future__ import annotations

import os
import time
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from app.core.config import settings
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()


def _require_tool_key(request: Request, *, provider: str = "") -> None:
    token = request.headers.get("X-Internal-API-Key")
    provider_name = (provider or "").strip().lower()
    allowed = [
        settings.MAILCLI_INTERNAL_API_KEY,
        settings.ACCOUNTINGCLI_INTERNAL_API_KEY,
    ]
    if settings.DOCCLI_INTERNAL_API_KEY:
        allowed.append(settings.DOCCLI_INTERNAL_API_KEY)
    allowed = [a for a in allowed if a]
    mailcli_no_key_mode = provider_name == "mailcli" and not settings.MAILCLI_INTERNAL_API_KEY
    doccli_no_key_mode = provider_name == "doccli" and not settings.DOCCLI_INTERNAL_API_KEY
    if (mailcli_no_key_mode or doccli_no_key_mode) and not token:
        return
    if not allowed:
        raise HTTPException(status_code=500, detail="Tool internal keys not configured")
    if token not in allowed:
        raise HTTPException(status_code=401, detail="Invalid internal API key")


@router.post("/upload")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    business_profile_id: str = Form(...),
    provider: str = Form(""),
    filename: str = Form(""),
    metadata_json: Optional[str] = Form(None),  # noqa: ARG001 (reserved for future indexing)
):
    """
    Internal upload endpoint for tool-services.

    Tool-services do not hold Supabase credentials. They send bytes here, the backend uploads.
    """
    _require_tool_key(request, provider=provider)

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="No file data")

    safe_provider = (provider or "tool").replace("/", "_")
    safe_name = os.path.basename(file.filename or filename or "file")
    stamped_name = f"{int(time.time())}_{safe_name}"
    folder_prefix = f"tool-artifacts/{business_profile_id}/{safe_provider}"

    url = await supabase_storage_service.upload_generic(
        file_name=stamped_name,
        file_data=data,
        content_type=file.content_type or "application/octet-stream",
        folder_prefix=folder_prefix,
    )
    if not url:
        raise HTTPException(status_code=500, detail="Upload failed")

    return {"url": url, "business_profile_id": business_profile_id, "provider": provider}
