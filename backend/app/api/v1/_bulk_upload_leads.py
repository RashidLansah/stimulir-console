"""
Bulk lead upload utilities for Growth Engine.

Provides CSV/XLSX parsing, column mapping, and the core processing logic.
The actual FastAPI route handlers are thin wrappers registered in growth.py.
"""
from __future__ import annotations

import csv
import io
import logging
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.growth import GrowthICP, GrowthLead

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROWS = 5000

TEMPLATE_COLUMNS = [
    "name",
    "email",
    "job_title",
    "company_name",
    "company_domain",
    "linkedin_url",
    "twitter_handle",
    "notes",
    "tags",
]

# Maps various header spellings (lowercase, stripped) -> canonical field name.
_COLUMN_ALIASES: Dict[str, str] = {
    # name
    "name": "name",
    "full_name": "name",
    "full name": "name",
    # email
    "email": "email",
    "email_address": "email",
    "email address": "email",
    # job_title
    "title": "job_title",
    "job_title": "job_title",
    "job title": "job_title",
    "position": "job_title",
    "role": "job_title",
    # company_name
    "company": "company_name",
    "company_name": "company_name",
    "company name": "company_name",
    "organization": "company_name",
    # company_domain
    "domain": "company_domain",
    "company_domain": "company_domain",
    "company domain": "company_domain",
    "website": "company_domain",
    "company_url": "company_domain",
    # linkedin_url
    "linkedin": "linkedin_url",
    "linkedin_url": "linkedin_url",
    "linkedin url": "linkedin_url",
    "linkedin profile": "linkedin_url",
    # twitter_handle
    "twitter": "twitter_handle",
    "twitter_handle": "twitter_handle",
    "twitter handle": "twitter_handle",
    "x_handle": "twitter_handle",
    # notes
    "notes": "notes",
    "note": "notes",
    # tags
    "tags": "tags",
}


# ---------------------------------------------------------------------------
# Response schema
# ---------------------------------------------------------------------------

class BulkUploadErrorItem(BaseModel):
    row: Optional[int] = None
    error: str


class BulkUploadResponse(BaseModel):
    created: int
    skipped: int
    duplicates: int
    errors: List[BulkUploadErrorItem] = []


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _resolve_column_map(raw_headers: List[str]) -> Dict[int, str]:
    """Return {column_index: canonical_field_name} for recognized headers."""
    mapping: Dict[int, str] = {}
    for idx, raw in enumerate(raw_headers):
        key = raw.strip().lower()
        if key in _COLUMN_ALIASES:
            mapping[idx] = _COLUMN_ALIASES[key]
    return mapping


def _parse_tags(raw: str) -> List[str]:
    """Parse a comma-separated tags string into a clean list."""
    if not raw or not raw.strip():
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


def _row_to_lead_dict(
    row_values: List[str],
    col_map: Dict[int, str],
    *,
    icp_id: Optional[UUID],
    stage: str,
) -> Optional[Dict[str, Any]]:
    """
    Convert a spreadsheet row into a dict suitable for GrowthLead construction.
    Returns None when the row should be skipped (no name AND no email).
    """
    fields: Dict[str, Any] = {}
    for idx, canonical in col_map.items():
        if idx < len(row_values):
            val = str(row_values[idx]).strip() if row_values[idx] is not None else ""
            if canonical == "tags":
                fields[canonical] = _parse_tags(val)
            elif val:
                fields[canonical] = val

    name = fields.get("name")
    email = fields.get("email")
    if not name and not email:
        return None  # skip row

    # Apply overrides
    if icp_id is not None:
        fields["icp_id"] = icp_id
    fields["stage"] = stage

    return fields


def _strip_bom(text: str) -> str:
    """Remove UTF-8 BOM if present."""
    if text.startswith("\ufeff"):
        return text[1:]
    return text


def _parse_csv_bytes(data: bytes) -> Tuple[List[str], List[List[str]]]:
    """
    Parse CSV bytes, handling common encoding issues.
    Returns (headers, rows).
    """
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except (UnicodeDecodeError, ValueError):
            continue
    else:
        raise ValueError("Unable to decode file. Please use UTF-8 encoding.")

    text = _strip_bom(text)
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        raise ValueError("CSV file is empty.")
    headers = rows[0]
    data_rows = rows[1:]
    return headers, data_rows


def _parse_xlsx_bytes(data: bytes) -> Tuple[List[str], List[List[str]]]:
    """
    Parse XLSX bytes using openpyxl.
    Returns (headers, rows).
    """
    try:
        import openpyxl
    except ImportError:
        raise ValueError(
            "XLSX support requires the openpyxl package. "
            "Install it with: pip install openpyxl"
        )

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.active
    if ws is None:
        raise ValueError("XLSX file has no active worksheet.")

    all_rows: List[List[str]] = []
    for row in ws.iter_rows(values_only=True):
        all_rows.append([str(cell) if cell is not None else "" for cell in row])

    wb.close()

    if not all_rows:
        raise ValueError("XLSX file is empty.")

    headers = all_rows[0]
    data_rows = all_rows[1:]
    return headers, data_rows


# ---------------------------------------------------------------------------
# Core processing function (called by the endpoint in growth.py)
# ---------------------------------------------------------------------------

async def process_bulk_lead_upload(
    *,
    file_bytes: bytes,
    filename: str,
    icp_id: Optional[UUID],
    stage: str,
    business_profile_id: UUID,
    user_email: str,
    db: AsyncSession,
    append_lead_activity_fn: Any,
) -> Dict[str, Any]:
    """
    Parse a CSV/XLSX file and create GrowthLead records.

    Parameters
    ----------
    append_lead_activity_fn:
        The ``append_lead_activity`` helper from growth.py, passed in to
        avoid a circular import.

    Returns a summary dict matching ``BulkUploadResponse``.
    """
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()

    if ext == "csv":
        headers, data_rows = _parse_csv_bytes(file_bytes)
        file_type_label = "CSV"
    elif ext == "xlsx":
        headers, data_rows = _parse_xlsx_bytes(file_bytes)
        file_type_label = "XLSX"
    else:
        raise ValueError(
            f"Unsupported file type '.{ext}'. Please upload a .csv or .xlsx file."
        )

    if len(data_rows) > MAX_ROWS:
        raise ValueError(
            f"File contains {len(data_rows)} data rows, which exceeds the "
            f"maximum of {MAX_ROWS}. Please split the file into smaller batches."
        )

    col_map = _resolve_column_map(headers)
    if not col_map:
        raise ValueError(
            "No recognized columns found. Expected headers like: "
            + ", ".join(TEMPLATE_COLUMNS)
        )

    # Validate ICP belongs to this business profile if provided
    if icp_id is not None:
        icp_result = await db.execute(
            select(GrowthICP).where(
                and_(
                    GrowthICP.id == icp_id,
                    GrowthICP.business_profile_id == business_profile_id,
                )
            )
        )
        if icp_result.scalar_one_or_none() is None:
            raise ValueError(
                "Specified ICP not found or does not belong to this business profile."
            )

    created = 0
    skipped = 0
    duplicates_in_file = 0
    errors: List[Dict[str, Any]] = []
    seen_emails: set[str] = set()

    for row_num, row_values in enumerate(data_rows, start=2):  # row 1 = header
        try:
            lead_dict = _row_to_lead_dict(
                row_values, col_map, icp_id=icp_id, stage=stage
            )
            if lead_dict is None:
                skipped += 1
                continue

            # Deduplicate by email within this upload
            email = lead_dict.get("email")
            if email:
                email_lower = email.strip().lower()
                if email_lower in seen_emails:
                    duplicates_in_file += 1
                    continue
                seen_emails.add(email_lower)

            db_lead = GrowthLead(
                business_profile_id=business_profile_id,
                **lead_dict,
            )

            # Add activity log entry
            append_lead_activity_fn(
                db_lead,
                action="lead_created",
                by=user_email,
                notes=f"Bulk imported from {file_type_label} upload",
            )

            db.add(db_lead)
            created += 1

        except Exception as exc:
            errors.append({
                "row": row_num,
                "error": str(exc),
            })
            # Cap errors to avoid overwhelming response
            if len(errors) >= 100:
                errors.append({
                    "row": None,
                    "error": (
                        "Too many errors; stopped processing after "
                        "100 row-level errors."
                    ),
                })
                break

    if created > 0:
        await db.commit()

    return {
        "created": created,
        "skipped": skipped,
        "duplicates": duplicates_in_file,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Template CSV generation
# ---------------------------------------------------------------------------

def generate_lead_template_csv() -> str:
    """Return a CSV string with the correct headers and one example row."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(TEMPLATE_COLUMNS)
    writer.writerow([
        "Jane Doe",
        "jane@example.com",
        "VP of Engineering",
        "Acme Corp",
        "acme.com",
        "https://linkedin.com/in/janedoe",
        "@janedoe",
        "Met at SaaStr 2025",
        "saas,enterprise",
    ])
    return output.getvalue()
