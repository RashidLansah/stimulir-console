from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps, rbac
from app.core.config import settings
from app.core.database import get_db
from app.models.finance_documents import FinanceDocument
from app.services.finance_documents import get_document_for_profile
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()


class DocumentAccessUrlIn(BaseModel):
    expires_in_seconds: int | None = None
    download: bool = False


class DocumentAccessUrlOut(BaseModel):
    document_id: str
    access_url: str
    expires_at: str
    bucket: str
    storage_key: str
    document_kind: str
    content_type: str
    size_bytes: int
    source: str


@router.post("/documents/{document_id}/access-url", response_model=DocumentAccessUrlOut)
async def create_document_access_url(
    document_id: UUID,
    payload: DocumentAccessUrlIn,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    doc = await get_document_for_profile(db, document_id=document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    role = await rbac.get_user_role_in_profile(doc.business_profile_id, current_user, db)
    if not role:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    ttl = payload.expires_in_seconds or settings.FINANCE_DOCUMENTS_SIGNED_URL_TTL_SECONDS
    ttl = max(60, min(int(ttl), 3600))
    url = await supabase_storage_service.create_signed_url(
        bucket=doc.bucket,
        key=doc.storage_key,
        expires_in_seconds=ttl,
        download=payload.download,
    )
    if not url:
        # Fallback for public buckets / legacy docs if sign endpoint fails.
        fallback_url = supabase_storage_service.build_public_object_url(
            bucket=doc.bucket,
            key=doc.storage_key,
        )
        if fallback_url:
            url = fallback_url
        else:
            raise HTTPException(status_code=500, detail="Failed to create signed URL")

    expires_at = (datetime.now(UTC) + timedelta(seconds=ttl)).isoformat()
    return DocumentAccessUrlOut(
        document_id=str(doc.id),
        access_url=url,
        expires_at=expires_at,
        bucket=doc.bucket,
        storage_key=doc.storage_key,
        document_kind=doc.document_kind,
        content_type=doc.content_type,
        size_bytes=doc.size_bytes,
        source=doc.source,
    )
