"""Convert grid artifact JSON to an XLSX workbook via openpyxl."""
from __future__ import annotations

import io
import json
import logging
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

logger = logging.getLogger(__name__)

# Column data-type → openpyxl number format
_NUMBER_FORMATS: dict[str, str] = {
    "currency": '#,##0.00',
    "percent": '0.00%',
    "number": '#,##0.##',
    "integer": '#,##0',
    "date": 'YYYY-MM-DD',
}

_CURRENCY_RE = re.compile(r'^[£$€¥]?\s*([\d,]+\.?\d*)\s*$')
_PERCENT_RE = re.compile(r'^([\d.]+)\s*%$')


def _coerce_cell_value(value: Any, data_type: str) -> Any:
    """Best-effort coercion of string cell values to typed Python values."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, bool)):
        return value

    raw = str(value).strip()
    if not raw or raw == "—":
        return None

    if data_type in ("currency", "number", "integer"):
        m = _CURRENCY_RE.match(raw.replace(",", ""))
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
        # Strip non-numeric chars and try
        cleaned = re.sub(r'[^0-9.\-]', '', raw)
        if cleaned:
            try:
                return float(cleaned) if "." in cleaned else int(cleaned)
            except ValueError:
                pass

    if data_type == "percent":
        m = _PERCENT_RE.match(raw)
        if m:
            try:
                return float(m.group(1)) / 100.0
            except ValueError:
                pass

    return raw


def _infer_data_type(value: Any) -> str:
    if isinstance(value, bool):
        return "text"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    raw = str(value or "").strip()
    if _CURRENCY_RE.match(raw.replace(",", "")):
        return "currency"
    if _PERCENT_RE.match(raw):
        return "percent"
    return "text"


def _extract_columns(model: dict[str, Any]) -> list[dict[str, str]]:
    """Extract column definitions from a grid model."""
    raw_cols = model.get("columns") or []
    if raw_cols:
        return [
            {
                "id": str(c.get("id") or c.get("key") or c.get("field") or f"col_{i}"),
                "label": str(c.get("label") or c.get("header") or c.get("id") or f"Column {i+1}"),
                "data_type": str(c.get("data_type") or c.get("type") or c.get("format") or "text"),
            }
            for i, c in enumerate(raw_cols)
        ]
    # Infer from first row
    rows = model.get("rows") or []
    if rows and isinstance(rows[0], dict):
        first = rows[0]
        return [
            {
                "id": k,
                "label": k.replace("_", " ").replace("-", " ").title(),
                "data_type": _infer_data_type(first[k]),
            }
            for k in first.keys()
            if k not in ("row_id", "__rowId", "id")
        ]
    return []


def _extract_record_rows(
    model: dict[str, Any], columns: list[dict[str, str]]
) -> list[list[Any]]:
    """Extract row data from a record-kind model."""
    rows = model.get("rows") or []
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cells = []
        for col in columns:
            val = row.get(col["id"])
            cells.append(_coerce_cell_value(val, col["data_type"]))
        result.append(cells)
    return result


def _extract_sheet_rows(
    sheet: dict[str, Any], columns: list[dict[str, str]]
) -> list[list[Any]]:
    """Extract row data from a sheet-kind model."""
    rows = sheet.get("rows") or []
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cells_raw = row.get("cells")
        if isinstance(cells_raw, list):
            cells = []
            for i, val in enumerate(cells_raw):
                dt = columns[i]["data_type"] if i < len(columns) else "text"
                if isinstance(val, dict):
                    val = val.get("value") or val.get("v")
                cells.append(_coerce_cell_value(val, dt))
            result.append(cells)
        elif isinstance(row, dict):
            # Object-keyed rows (like record model)
            cells = []
            for col in columns:
                val = row.get(col["id"])
                cells.append(_coerce_cell_value(val, col["data_type"]))
            result.append(cells)
    return result


def _write_sheet(
    wb: Workbook,
    sheet_name: str,
    columns: list[dict[str, str]],
    rows: list[list[Any]],
) -> None:
    """Write a single sheet to the workbook."""
    ws = wb.create_sheet(title=sheet_name[:31])  # Excel max sheet name is 31 chars

    # Header row
    header_font = Font(bold=True)
    for col_idx, col in enumerate(columns, 1):
        cell = ws.cell(row=1, column=col_idx, value=col["label"])
        cell.font = header_font

    # Data rows
    for row_idx, row_data in enumerate(rows, 2):
        for col_idx, value in enumerate(row_data):
            if col_idx >= len(columns):
                break
            cell = ws.cell(row=row_idx, column=col_idx + 1, value=value)
            dt = columns[col_idx]["data_type"]
            fmt = _NUMBER_FORMATS.get(dt)
            if fmt and isinstance(value, (int, float)):
                cell.number_format = fmt
            if dt in ("currency", "number", "integer", "percent"):
                cell.alignment = Alignment(horizontal="right")

    # Auto-width columns (approximate)
    for col_idx, col in enumerate(columns, 1):
        max_len = len(col["label"])
        for row_data in rows[:50]:  # Sample first 50 rows
            if col_idx - 1 < len(row_data) and row_data[col_idx - 1] is not None:
                max_len = max(max_len, len(str(row_data[col_idx - 1])))
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = min(max_len + 4, 50)


def grid_artifact_to_xlsx(
    artifact_content: str,
    artifact_title: str = "Export",
) -> tuple[str, bytes]:
    """Convert a grid artifact JSON string to XLSX bytes.

    Returns (filename, xlsx_bytes).
    """
    data = json.loads(artifact_content)
    model = data.get("model") or data
    kind = str(model.get("kind") or "record").strip()

    wb = Workbook()
    # Remove the default empty sheet
    if wb.active:
        wb.remove(wb.active)

    if kind == "sheet":
        sheets = model.get("sheets") or model.get("tabs") or []
        if not sheets:
            # Single-sheet shorthand (columns + rows at model level)
            columns = _extract_columns(model)
            rows = _extract_sheet_rows(model, columns)
            _write_sheet(wb, artifact_title[:31], columns, rows)
        else:
            for sheet in sheets:
                name = str(sheet.get("name") or sheet.get("title") or "Sheet")
                cols = _extract_columns(sheet) or _extract_columns(model)
                rows = _extract_sheet_rows(sheet, cols)
                _write_sheet(wb, name, cols, rows)
    else:
        # Record model
        columns = _extract_columns(model)
        rows = _extract_record_rows(model, columns)
        _write_sheet(wb, artifact_title[:31], columns, rows)

    # Ensure at least one sheet
    if not wb.sheetnames:
        wb.create_sheet(title="Sheet1")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    safe_title = re.sub(r'[^\w\s\-]', '', artifact_title).strip().replace(' ', '_') or "export"
    filename = f"{safe_title[:60]}.xlsx"

    return filename, buf.getvalue()


def grid_artifact_to_csv(
    artifact_content: str,
    artifact_title: str = "Export",
) -> tuple[str, bytes]:
    """Convert a grid artifact JSON string to CSV bytes.

    Returns (filename, csv_bytes).
    """
    import csv

    data = json.loads(artifact_content)
    model = data.get("model") or data
    columns = _extract_columns(model)

    kind = str(model.get("kind") or "record").strip()
    if kind == "sheet":
        rows = _extract_sheet_rows(model.get("sheets", [{}])[0] if model.get("sheets") else model, columns)
    else:
        rows = _extract_record_rows(model, columns)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([c["label"] for c in columns])
    for row in rows:
        writer.writerow([v if v is not None else "" for v in row])

    safe_title = re.sub(r'[^\w\s\-]', '', artifact_title).strip().replace(' ', '_') or "export"
    filename = f"{safe_title[:60]}.csv"

    return filename, buf.getvalue().encode("utf-8")
