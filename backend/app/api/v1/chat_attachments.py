from __future__ import annotations

import mimetypes
import os
import re
import time
import zipfile
from io import BytesIO
from typing import Literal
from uuid import UUID, uuid4

from defusedxml import ElementTree as ET
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.v1.business_settings import check_business_access
from app.core.database import get_db
from app.services.finance_documents import DocumentCreateInput, create_finance_document, sha256_hex
from app.services.growth_llm import get_growth_llm
from app.services.supabase_storage import supabase_storage_service

router = APIRouter()

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOC_MIME = "application/msword"
PDF_MIME = "application/pdf"
TEXT_MIME_TYPES = {
    "text/plain",
    "text/markdown",
    "text/csv",
    "application/json",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".json"}


def _normalize_ops_domain(value: str) -> Literal["finance", "engineering", "growth", "legal"] | None:
    normalized = str(value or "").strip().lower()
    if normalized in {"engineering", "engineering_ops"}:
        return "engineering"
    if normalized in {"growth", "growth_ops"}:
        return "growth"
    if normalized in {"legal", "legal_ops"}:
        return "legal"
    if normalized in {"finance", "finance_ops"}:
        return "finance"
    return None


def _normalize_text(value: str | None, *, limit: int = 4000) -> str | None:
    collapsed = re.sub(r"\s+", " ", str(value or "")).strip()
    if not collapsed:
        return None
    if len(collapsed) <= limit:
        return collapsed
    clipped = collapsed[:limit].rsplit(" ", 1)[0].strip()
    return f"{clipped or collapsed[:limit].strip()}…"


def _guess_content_type(upload: UploadFile, file_name: str) -> str:
    provided = str(upload.content_type or "").strip().lower()
    if provided and provided != "application/octet-stream":
        return provided
    guessed, _ = mimetypes.guess_type(file_name)
    return str(guessed or "application/octet-stream").strip().lower()


def _is_supported_file(content_type: str, extension: str) -> bool:
    if content_type.startswith("image/"):
        return True
    return content_type in TEXT_MIME_TYPES | {PDF_MIME, DOCX_MIME, DOC_MIME} or extension in SUPPORTED_EXTENSIONS


def _safe_decode_text(data: bytes) -> str | None:
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _extract_docx_text(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            xml_bytes = archive.read("word/document.xml")
    except Exception:
        return None

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None

    fragments = [node.text for node in root.iter() if node.tag.endswith("}t") and node.text]
    return _normalize_text(" ".join(fragments), limit=4000)


def _extract_pdf_text(data: bytes) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    try:
        reader = PdfReader(BytesIO(data))
        text = " ".join(
            filter(
                None,
                (page.extract_text() for page in reader.pages[:8]),
            )
        )
    except Exception:
        return None
    return _normalize_text(text, limit=4000)


def _extract_preview_text(data: bytes, *, content_type: str, extension: str) -> tuple[str | None, str | None]:
    if content_type == PDF_MIME or extension == ".pdf":
        return _extract_pdf_text(data), "pdf_text"
    if content_type == DOCX_MIME or extension == ".docx":
        return _extract_docx_text(data), "docx_text"
    if content_type in TEXT_MIME_TYPES or extension in {".txt", ".md", ".csv", ".json"}:
        return _normalize_text(_safe_decode_text(data), limit=4000), "plain_text"
    return None, None


def _summarize_preview(preview_text: str | None) -> str | None:
    return _normalize_text(preview_text, limit=220)


async def _analyze_image(file_url: str, *, file_name: str, ops_domain: str) -> tuple[str | None, str | None]:
    prompt = (
        "Summarize this uploaded attachment for a workspace agent. "
        "State what it is, the important entities/numbers/dates, and the likely user intent. "
        "Use plain text and keep it under 120 words."
    )
    try:
        response = await get_growth_llm().analyze_image(
            prompt=prompt,
            image_url=file_url,
            temperature=0.1,
            max_tokens=320,
            metadata={
                "surface": "chat_attachment_upload",
                "ops_domain": ops_domain,
                "file_name": file_name,
            },
        )
    except Exception:
        return None, None

    if not response.get("success"):
        return None, None

    return _normalize_text(str(response.get("content") or ""), limit=1600), "vision"


@router.post("/uploads")
async def upload_chat_attachment(
    business_profile_id: UUID = Form(...),
    ops_domain: str = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(deps.get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await check_business_access(db, business_profile_id, current_user["id"])

    normalized_domain = _normalize_ops_domain(ops_domain)
    if not normalized_domain:
        raise HTTPException(status_code=400, detail="Invalid ops_domain")

    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=f"File exceeds max size of {MAX_UPLOAD_BYTES} bytes")

    safe_name = os.path.basename(file.filename or "attachment")
    extension = os.path.splitext(safe_name)[1].lower()
    content_type = _guess_content_type(file, safe_name)
    if not _is_supported_file(content_type, extension):
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Attach an image, PDF, DOC/DOCX, TXT, MD, CSV, or JSON file.",
        )

    attachment_id = f"attachment-{uuid4().hex[:12]}"
    stamped_name = f"{int(time.time())}_{attachment_id}_{safe_name}"
    storage_key = f"chat-attachments/{business_profile_id}/{normalized_domain}/{stamped_name}"
    file_url = await supabase_storage_service.upload_generic(
        file_name=stamped_name,
        file_data=payload,
        content_type=content_type or "application/octet-stream",
        folder_prefix=f"chat-attachments/{business_profile_id}/{normalized_domain}",
    )
    if not file_url:
        raise HTTPException(status_code=500, detail="Failed to upload attachment")

    kind: Literal["image", "file"] = "image" if content_type.startswith("image/") or extension in IMAGE_EXTENSIONS else "file"
    preview_text: str | None
    preview_source: str | None
    if kind == "image":
        preview_text, preview_source = await _analyze_image(
            file_url,
            file_name=safe_name,
            ops_domain=normalized_domain,
        )
    else:
        preview_text, preview_source = _extract_preview_text(
            payload,
            content_type=content_type,
            extension=extension,
        )

    summary = _summarize_preview(preview_text) or f"{safe_name} attached to {normalized_domain} workspace."
    document_id: str | None = None
    if normalized_domain == "finance":
        try:
            created_by = UUID(str(current_user["id"]))
        except Exception:
            created_by = None
        try:
            doc = await create_finance_document(
                db,
                DocumentCreateInput(
                    business_profile_id=business_profile_id,
                    bucket="session-recordings",
                    storage_key=storage_key,
                    document_kind="chat_attachment",
                    content_type=content_type or "application/octet-stream",
                    size_bytes=len(payload),
                    source="chat_attachment_upload",
                    source_ref={
                        "attachment_id": attachment_id,
                        "file_name": safe_name,
                        "ops_domain": normalized_domain,
                        "file_url": file_url,
                    },
                    created_by=created_by,
                    sha256=sha256_hex(payload),
                ),
            )
            await db.commit()
            document_id = str(doc.id)
        except Exception:
            await db.rollback()

    return {
        "id": attachment_id,
        "name": safe_name,
        "kind": kind,
        "mime_type": content_type,
        "size_bytes": len(payload),
        "file_url": file_url,
        "preview_text": preview_text,
        "preview_source": preview_source,
        "summary": summary,
        "ops_domain": normalized_domain,
        "uploaded_by": current_user["id"],
        "document_id": document_id,
        "bucket": "session-recordings",
        "storage_key": storage_key,
    }
