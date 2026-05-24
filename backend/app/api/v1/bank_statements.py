from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import urllib.parse
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.core.config import settings
from app.core.database import get_db
from app.models.finance_documents import FinanceDocument
from app.models.task import BusinessProfile, SourceStatus, Task, TaskStatus, TaskType
from app.models.user import ProfileMember
from app.services.audit_mode import resolve_audit_mode_for_new_task
from app.services.finance_documents import get_document_for_profile
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()
logger = logging.getLogger(__name__)

ALLOWED_UPLOAD_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/heic",
}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_STATEMENT_PREFIX_RE = re.compile(r"^(?P<code>[A-Z]{3})\s+(?P<body>.+)$")
_STATEMENT_URL_TOKEN_RE = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s]+)?$", re.IGNORECASE)
_STATEMENT_KIND_MAP = {
    "CAR": "card_payment",
    "MOR": "money_received",
    "MOS": "money_sent",
    "FEE": "fee",
}
_STORAGE_URL_MARKERS = (
    "/storage/v1/object/public/",
    "/storage/v1/object/sign/",
    "/storage/v1/object/authenticated/",
)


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


def _extract_bucket_key_from_storage_url(url: str) -> tuple[str | None, str | None]:
    raw = str(url or "").strip()
    if not raw:
        return None, None
    parsed = urllib.parse.urlparse(raw)
    path = urllib.parse.unquote(parsed.path or "")
    suffix = ""
    for marker in _STORAGE_URL_MARKERS:
        if marker in path:
            suffix = path.split(marker, 1)[1]
            break
    if not suffix:
        return None, None
    bucket, sep, key = suffix.partition("/")
    bucket = bucket.strip()
    key = key.strip().lstrip("/")
    if not sep or not bucket or not key:
        return None, None
    return bucket, key


def _supabase_origin_matches(url: str) -> bool:
    configured = urllib.parse.urlparse(str(settings.SUPABASE_URL or "").strip())
    candidate = urllib.parse.urlparse(str(url or "").strip())
    if not configured.netloc or not candidate.netloc:
        return True
    return configured.netloc.lower() == candidate.netloc.lower()


async def _latest_chat_attachment_document(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> FinanceDocument | None:
    """Return the newest finance chat_attachment FinanceDocument for the profile.

    Used as a defensive fallback when the LLM-supplied `input_file_url` or
    `input_document_id` don't resolve — LLMs reliably mis-transcribe long
    digit/UUID sequences (see prod incident 2026-05-15 where `1778858833`
    became `177885883` and `87683330` became `8768330` in the same call).
    """
    result = await db.execute(
        select(FinanceDocument)
        .where(
            FinanceDocument.business_profile_id == business_profile_id,
            FinanceDocument.document_kind == "chat_attachment",
        )
        .order_by(FinanceDocument.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _resolve_doccli_input_source(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    input_file_url: str | None,
    input_document_id: str | None,
) -> tuple[str | None, str | None]:
    resolved_url = str(input_file_url or "").strip() or None
    resolved_document_id = str(input_document_id or "").strip() or None

    document: FinanceDocument | None = None
    if resolved_document_id:
        try:
            document = await get_document_for_profile(
                db,
                document_id=UUID(resolved_document_id),
                business_profile_id=business_profile_id,
            )
        except Exception:
            document = None
        if document is None:
            logger.warning(
                "Bank statement create_job received unknown input_document_id=%s for profile=%s",
                resolved_document_id,
                business_profile_id,
            )

    bucket: str | None = None
    key: str | None = None
    if document is not None:
        bucket = str(document.bucket or "").strip() or None
        key = str(document.storage_key or "").strip().lstrip("/") or None
        resolved_document_id = str(document.id)
    elif resolved_url:
        bucket, key = _extract_bucket_key_from_storage_url(resolved_url)
        if bucket and key:
            existing_doc = await db.execute(
                select(FinanceDocument.id).where(
                    FinanceDocument.business_profile_id == business_profile_id,
                    FinanceDocument.bucket == bucket,
                    FinanceDocument.storage_key == key,
                )
            )
            existing_doc_id = existing_doc.scalar_one_or_none()
            if existing_doc_id is not None:
                resolved_document_id = str(existing_doc_id)
            elif key.startswith("chat-attachments/") or "/chat-attachments/" in key:
                # LLM gave us a chat-attachment-shaped URL that doesn't exist.
                # Almost certainly a transcription error on the long timestamp
                # or business_profile_id segment. Fall back to the latest
                # uploaded chat attachment for this profile.
                fallback = await _latest_chat_attachment_document(
                    db, business_profile_id=business_profile_id
                )
                if fallback is not None:
                    logger.warning(
                        "Bank statement: chat-attachment URL key=%s not found; "
                        "falling back to latest chat_attachment id=%s for profile=%s",
                        key, fallback.id, business_profile_id,
                    )
                    bucket = str(fallback.bucket or "").strip() or None
                    key = str(fallback.storage_key or "").strip().lstrip("/") or None
                    resolved_document_id = str(fallback.id)
                    document = fallback

    if bucket and key:
        rebuilt_url = supabase_storage_service.build_public_object_url(bucket=bucket, key=key)
        if rebuilt_url:
            if resolved_url != rebuilt_url:
                logger.info(
                    "Normalized bank statement input URL for profile=%s bucket=%s key=%s",
                    business_profile_id,
                    bucket,
                    key,
                )
            resolved_url = rebuilt_url
    elif resolved_url and not _supabase_origin_matches(resolved_url):
        logger.warning(
            "Bank statement create_job received non-configured storage origin for profile=%s url=%s",
            business_profile_id,
            resolved_url,
        )

    return resolved_url, resolved_document_id


def _tx_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except Exception:
        return None


def _tx_text(value: Any) -> str:
    return str(value or "").strip()


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" -•")


def _looks_like_statement_artifact_token(token: str) -> bool:
    normalized = token.strip().strip(",;.")
    if not normalized:
        return False
    lowered = normalized.lower()
    core = lowered.lstrip("*#")
    if normalized.startswith("*"):
        return True
    if lowered.startswith(("help.", "support.", "receipt.", "invoice.")):
        return True
    if core.isdigit() and len(core) >= 4:
        return True
    if re.fullmatch(r"[a-z]\d{6,}", core):
        return True
    if re.fullmatch(r"[a-z]{2,}-?\d{4,}", core):
        return True
    return False


def _clean_statement_counterparty(text: str) -> str:
    raw = _collapse_spaces(text)
    if not raw:
        return ""

    tokens = [token for token in raw.split(" ") if token]
    kept: list[str] = []
    for idx, token in enumerate(tokens):
        stripped = token.strip(",;")
        if idx > 0 and _looks_like_statement_artifact_token(stripped):
            break
        if idx > 0 and _STATEMENT_URL_TOKEN_RE.fullmatch(stripped):
            break
        kept.append(stripped)

    candidate = _collapse_spaces(" ".join(kept) or raw)
    if "*" in candidate:
        left = _collapse_spaces(candidate.split("*", 1)[0])
        if left:
            candidate = left
    return candidate


def _derive_statement_fields(tx: dict[str, Any]) -> dict[str, Any]:
    raw_description = _tx_text(tx.get("description"))
    reference = _tx_text(tx.get("reference"))
    primary = raw_description
    note = ""
    if "•" in raw_description:
        first, second = raw_description.split("•", 1)
        primary = _collapse_spaces(first)
        note = _collapse_spaces(second)

    statement_kind_code = None
    match = _STATEMENT_PREFIX_RE.match(primary)
    if match:
        statement_kind_code = match.group("code")
        primary = _collapse_spaces(match.group("body"))

    direction_hint = None
    lowered_primary = primary.lower()
    if lowered_primary.startswith("to "):
        direction_hint = "outbound"
        primary = _collapse_spaces(primary[3:])
    elif lowered_primary.startswith("from "):
        direction_hint = "inbound"
        primary = _collapse_spaces(primary[5:])

    vendor_name = ""
    for key in (
        "vendor_name",
        "vendor",
        "contact_name",
        "merchant_name",
        "merchantName",
        "payee",
        "counterparty",
    ):
        vendor_name = _tx_text(tx.get(key))
        if vendor_name:
            break
    if not vendor_name:
        vendor_name = _clean_statement_counterparty(primary)

    if not vendor_name and reference:
        vendor_name = _clean_statement_counterparty(reference)

    cleaned_description = vendor_name or primary or raw_description or "bank statement transaction"
    if note:
        cleaned_description = f"{cleaned_description} - {note}" if cleaned_description else note

    return {
        "vendor_name": vendor_name or None,
        "description": cleaned_description,
        "statement_description": raw_description or None,
        "statement_note": note or None,
        "statement_kind_code": statement_kind_code or None,
        "statement_kind": _STATEMENT_KIND_MAP.get(statement_kind_code),
        "statement_direction_hint": direction_hint,
    }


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


def _build_summary(tx: dict[str, Any], *, details: dict[str, Any] | None = None) -> str:
    amount = _tx_float(tx.get("amount"))
    currency = _tx_text(tx.get("currency"))
    resolved = details or _derive_statement_fields(tx)
    description = _tx_text(resolved.get("description")) or "bank statement transaction"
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
    input_file_url = str(payload.get("input_file_url") or "").strip() or None
    input_document_id = str(payload.get("input_document_id") or "").strip() or None
    if not business_profile_id or (not input_file_url and not input_document_id):
        raise HTTPException(status_code=400, detail="business_profile_id and one of input_file_url/input_document_id required")

    try:
        business_profile_uuid = UUID(str(business_profile_id))
    except Exception as e:
        raise HTTPException(status_code=400, detail="Invalid business_profile_id") from e
    await _require_business_profile_access(
        db,
        business_profile_id=business_profile_uuid,
        user_id=current_user["id"],
    )

    resolved_file_url, resolved_document_id = await _resolve_doccli_input_source(
        db,
        business_profile_id=business_profile_uuid,
        input_file_url=input_file_url,
        input_document_id=input_document_id,
    )
    if not resolved_file_url:
        raise HTTPException(status_code=400, detail="Unable to resolve bank statement file URL")

    return await _doc_post(
        "/internal/bank-statement/jobs",
        json_body={
            "business_profile_id": str(business_profile_uuid),
            "user_id": current_user["id"],
            "input_file_url": resolved_file_url,
            "input_document_id": resolved_document_id,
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
        statement_fields = _derive_statement_fields(tx)
        key = _dedupe_key(business_profile_id, tx)
        existing = await db.execute(
            select(Task.id).where(
                Task.business_profile_id == business_profile_id,
                Task.task_type == TaskType.BANK_TRANSACTION.value,
                Task.deleted_at.is_(None),
                Task.extracted_data.op("->>")("bank_statement_tx_key") == key,
            )
        )
        if existing.scalar_one_or_none():
            deduped += 1
            continue

        task = Task(
            task_type=TaskType.BANK_TRANSACTION.value,
            summary=_build_summary(tx, details=statement_fields),
            status=TaskStatus.PENDING.value,
            confidence_score=0.1,
            business_profile_id=business_profile_id,
            source_connection_id=None,
            source_status=SourceStatus.ACTIVE.value,
            audit_mode_preference=audit_mode_preference,
            extracted_data={
                "source": "manual_bank_statement",
                "doccli_job_id": job_id,
                "bank_statement_tx_key": key,
                "vendor_name": statement_fields["vendor_name"],
                "contact_name": statement_fields["vendor_name"],
                "payee": statement_fields["vendor_name"],
                "merchant_name": statement_fields["vendor_name"],
                "date": tx.get("date"),
                "description": statement_fields["description"],
                "statement_description": statement_fields["statement_description"],
                "statement_note": statement_fields["statement_note"],
                "statement_kind_code": statement_fields["statement_kind_code"],
                "statement_kind": statement_fields["statement_kind"],
                "statement_direction_hint": statement_fields["statement_direction_hint"],
                "amount": tx.get("amount"),
                "currency": tx.get("currency"),
                "balance": tx.get("balance"),
                "reference": tx.get("reference"),
                "output_csv_url": job.get("output_csv_url"),
                "output_json_url": job.get("output_json_url"),
                "output_csv_document_id": job.get("output_csv_document_id"),
                "output_json_document_id": job.get("output_json_document_id"),
                "raw_transaction": tx,
                "ingestion_skip_research": True,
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
            Task.extracted_data.op("->>")("doccli_job_id") == job_id,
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
