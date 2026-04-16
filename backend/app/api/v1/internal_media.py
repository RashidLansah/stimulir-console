from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.config import settings
from app.services.finance_documents import DocumentCreateInput, create_finance_document, sha256_hex
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()
logger = logging.getLogger(__name__)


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


def _parse_metadata_json(raw: Optional[str]) -> dict[str, Any]:
    value = (raw or "").strip()
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        logger.warning("Ignoring invalid internal media metadata_json payload")
        return {}
    return parsed if isinstance(parsed, dict) else {}


@router.post("/upload")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    business_profile_id: str = Form(...),
    provider: str = Form(""),
    filename: str = Form(""),
    metadata_json: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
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
    storage_key = f"{folder_prefix}/{stamped_name}"
    metadata = _parse_metadata_json(metadata_json)

    url = await supabase_storage_service.upload_generic(
        file_name=stamped_name,
        file_data=data,
        content_type=file.content_type or "application/octet-stream",
        folder_prefix=folder_prefix,
    )
    if not url:
        raise HTTPException(status_code=500, detail="Upload failed")

    document_id: str | None = None
    try:
        profile_uuid = UUID(str(business_profile_id))
    except Exception:
        profile_uuid = None

    if profile_uuid is not None:
        try:
            doc = await create_finance_document(
                db,
                DocumentCreateInput(
                    business_profile_id=profile_uuid,
                    bucket="session-recordings",
                    storage_key=storage_key,
                    document_kind=str(metadata.get("document_kind") or f"{safe_provider}_artifact"),
                    content_type=file.content_type or "application/octet-stream",
                    size_bytes=len(data),
                    source="tool_upload",
                    source_ref={
                        "provider": provider,
                        "filename": safe_name,
                        "url": url,
                        "metadata": metadata,
                    },
                    sha256=sha256_hex(data),
                ),
            )
            await db.commit()
            document_id = str(doc.id)
        except Exception as exc:
            await db.rollback()
            logger.warning("Failed to persist finance document for internal media upload: %s", exc)

    return {
        "url": url,
        "business_profile_id": business_profile_id,
        "provider": provider,
        "document_id": document_id,
    }
