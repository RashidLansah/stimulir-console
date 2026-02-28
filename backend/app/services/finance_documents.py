from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.finance_documents import FinanceDocument


@dataclass
class DocumentCreateInput:
    business_profile_id: UUID
    bucket: str
    storage_key: str
    document_kind: str
    content_type: str
    size_bytes: int
    source: str
    source_ref: dict[str, Any]
    task_id: UUID | None = None
    created_by: UUID | None = None
    sha256: str | None = None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def default_retention_until() -> datetime:
    years = int(settings.FINANCE_DOCUMENTS_RETENTION_YEARS)
    now_utc = datetime.now(UTC).replace(tzinfo=None)
    try:
        return now_utc.replace(year=now_utc.year + years)
    except ValueError:
        # Handles leap-day rollover.
        return now_utc.replace(month=2, day=28, year=now_utc.year + years)


def display_name_for_key(storage_key: str) -> str:
    return os.path.basename(storage_key or "") or storage_key or "document"


async def create_finance_document(db: AsyncSession, inp: DocumentCreateInput) -> FinanceDocument:
    doc = FinanceDocument(
        business_profile_id=inp.business_profile_id,
        task_id=inp.task_id,
        bucket=inp.bucket,
        storage_key=inp.storage_key,
        document_kind=inp.document_kind,
        content_type=inp.content_type,
        size_bytes=inp.size_bytes,
        sha256=inp.sha256,
        source=inp.source,
        source_ref=inp.source_ref or {},
        created_by=inp.created_by,
        retention_until=default_retention_until(),
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)
    return doc


async def get_document_for_profile(
    db: AsyncSession,
    *,
    document_id: UUID,
    business_profile_id: UUID | None = None,
) -> FinanceDocument | None:
    q = select(FinanceDocument).where(FinanceDocument.id == document_id)
    if business_profile_id is not None:
        q = q.where(FinanceDocument.business_profile_id == business_profile_id)
    res = await db.execute(q)
    return res.scalar_one_or_none()
