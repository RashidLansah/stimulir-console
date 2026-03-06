from __future__ import annotations

import hashlib
import os
import time
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import cast, desc, String
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.core.config import settings
from app.core.database import get_db
from app.models.task import BusinessProfile, SourceStatus, Task, TaskStatus, TaskType
from app.models.user import ProfileMember
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()

ALLOWED_UPLOAD_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/heic",
}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _doc_headers() -> dict[str, str]:
    if not settings.DOCCLI_INTERNAL_API_KEY:
        return {}
    return {"X-Internal-API-Key": settings.DOCCLI_INTERNAL_API_KEY}


async def _require_business_profile_access(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    user_id: str,
) -> None:
    user_uuid = UUID(user_id)
    result = await db.execute(
        select(ProfileMember.profile_id).where(
            ProfileMember.profile_id == business_profile_id,
            ProfileMember.user_id == user_uuid,
        )
    )
    if result.scalar_one_or_none() is not None:
        return

    profile_exists = await db.execute(
        select(BusinessProfile.id).where(BusinessProfile.id == business_profile_id)
    )
    if profile_exists.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Business profile not found")
    raise HTTPException(status_code=403, detail="Not authorized for this business profile")


async def _doc_post(path: str, *, json_body: dict[str, Any]) -> dict[str, Any]:
    base = settings.DOCCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=300.0) as client:
        resp = await client.post(f"{base}{path}", headers=_doc_headers(), json=json_body)
        resp.raise_for_status()
        return resp.json()


async def _doc_get(path: str) -> Any:
    base = settings.DOCCLI_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.get(f"{base}{path}", headers=_doc_headers())
        resp.raise_for_status()
        return resp.json()


def _tx_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _tx_text(value: Any) -> str:
    return str(value or "").strip()


def _dedupe_key(business_profile_id: UUID, tx: dict[str, Any]) -> str:
    base = "|".join(
        [
            str(business_profile_id),
            _tx_text(tx.get("date")),
            _tx_text(tx.get("currency")),
            _tx_text(tx.get("amount")),
            _tx_text(tx.get("description")),
            _tx_text(tx.get("reference")),
        ]
    )
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def _build_summary(tx: dict[str, Any]) -> str:
    amount = _tx_float(tx.get("amount"))
    currency = _tx_text(tx.get("currency"))
    description = _tx_text(tx.get("description")) or "bank statement transaction"
    if amount is None:
        return f"Review statement transaction - {description}"
    direction = "payment" if amount < 0 else "receipt"
    return f"Review statement {direction} {currency} {abs(amount):.2f} - {description}"


@router.post("/uploads")
async def upload_bank_statement(
    business_profile_id: UUID = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _require_business_profile_access(
        db,
        business_profile_id=business_profile_id,
        user_id=current_user["id"],
    )

    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_UPLOAD_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type {content_type}. Allowed: pdf, jpg, png, webp, heic",
        )

    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=f"File exceeds max size of {MAX_UPLOAD_BYTES} bytes")

    safe_name = os.path.basename(file.filename or "statement")
    stamped_name = f"{int(time.time())}_{safe_name}"
    url = await supabase_storage_service.upload_generic(
        file_name=stamped_name,
        file_data=payload,
        content_type=content_type or "application/octet-stream",
        folder_prefix=f"bank-statements/{business_profile_id}",
    )
    if not url:
        raise HTTPException(status_code=500, detail="Failed to upload bank statement")

    return {
        "business_profile_id": str(business_profile_id),
        "uploaded_by": current_user["id"],
        "input_file_url": url,
        "content_type": content_type,
        "size_bytes": len(payload),
    }


@router.post("/jobs")
async def create_job(
    payload: dict[str, Any],
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    business_profile_id = payload.get("business_profile_id")
    input_file_url = payload.get("input_file_url")
    if not business_profile_id or not input_file_url:
        raise HTTPException(status_code=400, detail="business_profile_id and input_file_url required")

    try:
        business_profile_uuid = UUID(str(business_profile_id))
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid business_profile_id") from e
    await _require_business_profile_access(
        db,
        business_profile_id=business_profile_uuid,
        user_id=current_user["id"],
    )

    return await _doc_post(
        "/internal/bank-statement/jobs",
        json_body={
            "business_profile_id": str(business_profile_uuid),
            "user_id": current_user["id"],
            "input_file_url": input_file_url,
            "input_document_id": payload.get("input_document_id"),
            "month_key": payload.get("month_key"),
            "currency": payload.get("currency"),
        },
    )


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, current_user: dict = Depends(deps.get_current_user)):
    return await _doc_get(f"/internal/bank-statement/jobs/{job_id}")


@router.post("/jobs/{job_id}/ingest")
async def ingest_job(
    job_id: str,
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_profile_id_raw = payload.get("business_profile_id")
    if not business_profile_id_raw:
        raise HTTPException(status_code=400, detail="business_profile_id required")

    try:
        business_profile_id = UUID(str(business_profile_id_raw))
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid business_profile_id") from e
    await _require_business_profile_access(
        db,
        business_profile_id=business_profile_id,
        user_id=current_user["id"],
    )

    job = await _doc_get(f"/internal/bank-statement/jobs/{job_id}")
    if job.get("status") != "completed":
        raise HTTPException(status_code=400, detail=f"Job {job_id} is not completed")

    tx_rows = await _doc_get(f"/internal/bank-statement/jobs/{job_id}/transactions")
    if not isinstance(tx_rows, list):
        raise HTTPException(status_code=502, detail="Doc job transactions payload is invalid")

    created_tasks: list[Task] = []
    deduped = 0
    audit_mode_preference = await resolve_audit_mode_for_new_task(
        db,
        business_profile_id,
        "finance",
    )
    for tx in tx_rows:
        if not isinstance(tx, dict):
            continue
        key = _dedupe_key(business_profile_id, tx)
        existing = await db.execute(
            select(Task.id).where(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.deleted_at.is_(None),
                cast(Task.extracted_data["bank_statement_tx_key"], String) == key,
            )
        )
        if existing.scalar_one_or_none():
            deduped += 1
            continue

        task = Task(
            task_type=TaskType.BANK_TRANSACTION.value,
            summary=_build_summary(tx),
            status=TaskStatus.LEASED.value,
            confidence_score=0.1,
            business_profile_id=business_profile_id,
            source_connection_id=None,
            source_status=SourceStatus.ACTIVE.value,
            audit_mode_preference=audit_mode_preference,
            extracted_data={
                "source": "manual_bank_statement",
                "doccli_job_id": job_id,
                "bank_statement_tx_key": key,
                "date": tx.get("date"),
                "description": tx.get("description"),
                "amount": tx.get("amount"),
                "currency": tx.get("currency"),
                "balance": tx.get("balance"),
                "reference": tx.get("reference"),
                "output_csv_url": job.get("output_csv_url"),
                "output_json_url": job.get("output_json_url"),
                "output_csv_document_id": job.get("output_csv_document_id"),
                "output_json_document_id": job.get("output_json_document_id"),
                "raw_transaction": tx,
                "needs_context": True,
            },
        )
        db.add(task)
        created_tasks.append(task)

    await db.flush()
    task_ids = [str(t.id) for t in created_tasks]
    await db.commit()

    return {
        "job_id": job_id,
        "business_profile_id": str(business_profile_id),
        "tasks_created": len(created_tasks),
        "tasks_deduped": deduped,
        "task_ids": task_ids,
    }


@router.get("/jobs/{job_id}/tasks")
async def list_ingested_tasks(
    job_id: str,
    business_profile_id: UUID = Query(...),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    await _require_business_profile_access(
        db,
        business_profile_id=business_profile_id,
        user_id=current_user["id"],
    )

    result = await db.execute(
        select(Task)
        .where(
            Task.business_profile_id == business_profile_id,
            Task.task_type == TaskType.BANK_TRANSACTION.value,
            cast(Task.extracted_data["doccli_job_id"], String) == job_id,
        )
        .order_by(desc(Task.created_at))
        .limit(limit)
    )
    rows = result.scalars().all()
    return [
        {
            "id": str(t.id),
            "summary": t.summary,
            "status": t.status,
            "confidence_score": t.confidence_score,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "extracted_data": t.extracted_data,
        }
        for t in rows
    ]
