"""
Bulk lead upload endpoints for the Growth Engine.

Registered as a separate router module on the same ``/growth`` prefix so that
route registration order does not interfere with the parameterised
``/leads/{lead_id}`` routes in ``growth.py``.

Endpoints
---------
GET  /leads/bulk-upload/template  -- download a blank CSV template
POST /leads/bulk-upload           -- upload a CSV / XLSX and create leads
"""
from __future__ import annotations

import io
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from app.core.database import get_db
from app.api.v1.growth import (
    append_lead_activity,
    _scoped_business_profile_id,
    superadmin_only,
)
from app.api.v1._bulk_upload_leads import (
    MAX_UPLOAD_BYTES,
    BulkUploadResponse,
    generate_lead_template_csv,
    process_bulk_lead_upload,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# =============================================================================
# Template download
# =============================================================================

@router.get("/leads/bulk-upload/template")
async def download_lead_template():
    """
    Download a CSV template for bulk lead upload.

    Returns a CSV file with the expected column headers and one example row
    that can be filled in and re-uploaded via ``POST /leads/bulk-upload``.
    """
    csv_content = generate_lead_template_csv()
    return StreamingResponse(
        io.BytesIO(csv_content.encode("utf-8")),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=lead_upload_template.csv",
        },
    )


# =============================================================================
# Bulk upload
# =============================================================================

@router.post("/leads/bulk-upload", response_model=BulkUploadResponse)
async def bulk_upload_leads(
    file: UploadFile = File(...),
    icp_id: Optional[UUID] = Form(default=None),
    stage: str = Form(default="qualified"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Bulk-import leads from a CSV or XLSX file.

    **File requirements:**
    - Accepted formats: ``.csv`` (UTF-8) or ``.xlsx``
    - Maximum file size: 10 MB
    - Maximum rows: 5,000 (excluding header)

    **Column mapping (case-insensitive, flexible):**

    | CSV header variants | Maps to |
    |---|---|
    | name, full_name, full name | name |
    | email, email_address, email address | email |
    | title, job_title, job title, position, role | job_title |
    | company, company_name, company name, organization | company_name |
    | domain, company_domain, website, company_url | company_domain |
    | linkedin, linkedin_url, linkedin profile | linkedin_url |
    | twitter, twitter_handle, x_handle | twitter_handle |
    | notes, note | notes |
    | tags | tags (comma-separated) |

    **Behaviour:**
    - Rows missing both ``name`` and ``email`` are skipped.
    - Duplicate emails within the same upload are detected (first occurrence wins).
    - The optional ``icp_id`` and ``stage`` form fields are applied to every
      imported lead.

    **Returns:** ``{ created, skipped, duplicates, errors }``
    """
    # --- Validate content type / extension ------------------------------------
    filename = file.filename or "upload.csv"
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext not in ("csv", "xlsx"):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type '.{ext}'. "
                "Please upload a .csv or .xlsx file."
            ),
        )

    # --- Read bytes with size guard -------------------------------------------
    file_bytes = await file.read()
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                f"File size ({len(file_bytes) / (1024 * 1024):.1f} MB) exceeds "
                f"the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit."
            ),
        )
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    business_profile_id = _scoped_business_profile_id(current_user)
    user_email = current_user.get("email", "unknown")

    # --- Process --------------------------------------------------------------
    try:
        result = await process_bulk_lead_upload(
            file_bytes=file_bytes,
            filename=filename,
            icp_id=icp_id,
            stage=stage,
            business_profile_id=business_profile_id,
            user_email=user_email,
            db=db,
            append_lead_activity_fn=append_lead_activity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return result
