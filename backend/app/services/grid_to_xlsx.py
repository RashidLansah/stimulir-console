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

GRID_ARTIFACT_MIME = "application/vnd.stimulir.grid+json"
WORKBOOK_ARTIFACT_MIME = "application/vnd.stimulir.workbook+json"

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


def _sanitize_json_like(raw: str) -> str:
    return (
        str(raw or "")
        .replace("\uFEFF", "")
        .replace("\u201C", '"')
        .replace("\u201D", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(raw)
    except Exception:
        return None
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _extract_balanced_json_object(raw: str) -> str | None:
    start = raw.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escaped = False

    for index in range(start, len(raw)):
        char = raw[index]
        if in_string:
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == "{":
            depth += 1
            continue
        if char == "}":
            depth -= 1
            if depth == 0:
                return raw[start : index + 1]

    return None


def _extract_balanced_value_for_key(raw: str, key: str) -> str | None:
    match = re.search(rf'"{re.escape(key)}"\s*:', raw, flags=re.IGNORECASE)
    if not match:
        return None

    index = match.end()
    while index < len(raw) and raw[index].isspace():
        index += 1
    if index >= len(raw):
        return None

    opener = raw[index]
    closer = "}" if opener == "{" else "]" if opener == "[" else None
    if closer is None:
        return None

    depth = 0
    in_string = False
    escaped = False
    for cursor in range(index, len(raw)):
        char = raw[cursor]
        if in_string:
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == opener:
            depth += 1
            continue
        if char == closer:
            depth -= 1
            if depth == 0:
                return raw[index : cursor + 1]

    return None


def _extract_string_value(raw: str, key: str) -> str | None:
    match = re.search(rf'"{re.escape(key)}"\s*:\s*"((?:\\.|[^"\\])*)"', raw, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        return json.loads(f'"{match.group(1)}"')
    except Exception:
        return match.group(1)


def _parse_json_array(raw: str | None) -> list[Any] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(raw)))
    except Exception:
        return None
    return parsed if isinstance(parsed, list) else None


def _parse_loose_grid_artifact_payload(raw: str) -> dict[str, Any] | None:
    normalized = re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(raw))
    if not re.search(r'"type"\s*:\s*"application\/vnd\.stimulir\.grid\+json"', normalized, flags=re.IGNORECASE):
        return None

    model_raw = _extract_balanced_value_for_key(normalized, "model")
    model_source = model_raw or normalized
    kind = (_extract_string_value(model_source, "kind") or "").strip().lower()
    if kind not in {"record", "sheet"}:
        return None

    model: dict[str, Any] = {"kind": kind}
    title = _extract_string_value(model_source, "title")
    name = _extract_string_value(model_source, "name")
    if title:
        model["title"] = title
    if name:
        model["name"] = name

    if kind == "record":
        rows = _parse_json_array(_extract_balanced_value_for_key(model_source, "rows"))
        if not rows:
            return None
        columns = _parse_json_array(_extract_balanced_value_for_key(model_source, "columns"))
        if columns:
            model["columns"] = columns
        model["rows"] = rows
    else:
        keys = ("sheets", "tabs", "detail_sections", "columns", "rows", "values")
        found_any = False
        for key in keys:
            parsed = _parse_json_array(_extract_balanced_value_for_key(model_source, key))
            if parsed is not None:
                model[key] = parsed
                found_any = True
        if not found_any:
            return None

    capabilities = None
    capabilities_raw = _extract_balanced_value_for_key(normalized, "capabilities")
    if capabilities_raw:
        try:
            parsed_capabilities = json.loads(re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(capabilities_raw)))
            if isinstance(parsed_capabilities, dict):
                capabilities = parsed_capabilities
        except Exception:
            capabilities = None

    return {
        "type": GRID_ARTIFACT_MIME,
        "schema_version": _extract_string_value(normalized, "schema_version") or "1.0.0",
        "grid_id": _extract_string_value(normalized, "grid_id") or _extract_string_value(normalized, "id") or "grid-artifact",
        "title": _extract_string_value(normalized, "title") or _extract_string_value(normalized, "name"),
        "capabilities": capabilities or {"editable": True},
        "model": model,
    }


def _parse_loose_workbook_artifact_payload(raw: str) -> dict[str, Any] | None:
    normalized = re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(raw))
    if not re.search(r'"type"\s*:\s*"application\/vnd\.stimulir\.workbook\+json"', normalized, flags=re.IGNORECASE):
        return None

    model_raw = _extract_balanced_value_for_key(normalized, "model")
    model_source = model_raw or normalized
    model = (
        _parse_json_object(re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(model_raw)))
        if model_raw
        else None
    )
    if not isinstance(model, dict):
        # Common model failure: the root/model object is truncated, but the
        # workbook sheets array is complete. Recover that emitted model
        # structure instead of substituting an app-authored workbook.
        kind = (_extract_string_value(model_source, "kind") or "sheet").strip().lower()
        if kind == "workbook":
            kind = "sheet"
        if kind != "sheet":
            return None
        model = {"kind": kind}
        found_any = False
        for key in ("sheets", "tabs", "columns", "rows", "values"):
            parsed = _parse_json_array(_extract_balanced_value_for_key(model_source, key))
            if parsed is not None:
                model[key] = parsed
                found_any = True
        if not found_any:
            return None

    kind = str(model.get("kind") or "").strip().lower()
    if kind == "workbook":
        model = {**model, "kind": "sheet"}
        kind = "sheet"
    if kind != "sheet":
        return None
    if not any(key in model for key in ("sheets", "tabs", "columns", "rows", "values")):
        return None

    capabilities: dict[str, Any] = {"editable": True, "formulas": True}
    capabilities_raw = _extract_balanced_value_for_key(normalized, "capabilities")
    if capabilities_raw:
        parsed_capabilities = _parse_json_object(
            re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(capabilities_raw))
        )
        if isinstance(parsed_capabilities, dict):
            capabilities.update(parsed_capabilities)

    workbook_id = (
        _extract_string_value(normalized, "workbook_id")
        or _extract_string_value(normalized, "grid_id")
        or _extract_string_value(normalized, "id")
        or "workbook-artifact"
    )
    return {
        "type": WORKBOOK_ARTIFACT_MIME,
        "schema_version": _extract_string_value(normalized, "schema_version") or "1.0.0",
        "workbook_id": workbook_id,
        "grid_id": workbook_id,
        "title": _extract_string_value(normalized, "title") or _extract_string_value(normalized, "name"),
        "capabilities": capabilities,
        "model": model,
    }


def parse_grid_artifact_payload(artifact_content: str) -> dict[str, Any] | None:
    trimmed = re.sub(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F]", "", str(artifact_content or "")).strip()
    if not trimmed:
        return None

    direct = _parse_json_object(trimmed)
    if direct:
        return direct

    without_fences = re.sub(r"^```(?:json)?\s*", "", trimmed, flags=re.IGNORECASE)
    without_fences = re.sub(r"\s*```$", "", without_fences, flags=re.IGNORECASE)
    without_artifact_tags = re.sub(r"</?antArtifact\b[^>]*>", "", without_fences, flags=re.IGNORECASE).strip()
    candidate = _extract_balanced_json_object(without_artifact_tags)
    if candidate:
        parsed_candidate = _parse_json_object(re.sub(r",\s*([}\]])", r"\1", _sanitize_json_like(candidate)))
        if parsed_candidate:
            return parsed_candidate

    return _parse_loose_grid_artifact_payload(trimmed) or _parse_loose_workbook_artifact_payload(trimmed)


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


def _column_letter(index: int) -> str:
    current = index + 1
    result = ""
    while current > 0:
        current, remainder = divmod(current - 1, 26)
        result = f"{chr(65 + remainder)}{result}"
    return result


def _extract_formula_or_value(raw_cell: Any, data_type: str) -> Any:
    if isinstance(raw_cell, dict):
        formula = raw_cell.get("formula")
        if isinstance(formula, str) and formula.strip():
            formula_text = formula.strip()
            return formula_text if formula_text.startswith("=") else f"={formula_text}"
        if "value" in raw_cell:
            raw_cell = raw_cell.get("value")
        elif "v" in raw_cell:
            raw_cell = raw_cell.get("v")
        else:
            raw_cell = None
    return _coerce_cell_value(raw_cell, data_type)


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
                cells.append(_extract_formula_or_value(val, dt))
            result.append(cells)
        elif isinstance(cells_raw, dict):
            cells = []
            for i, col in enumerate(columns):
                val = None
                for key in (col["id"], col["label"], _column_letter(i)):
                    if key in cells_raw:
                        val = cells_raw.get(key)
                        break
                cells.append(_extract_formula_or_value(val, col["data_type"]))
            result.append(cells)
        elif isinstance(row, dict):
            # Object-keyed rows (like record model)
            cells = []
            for col in columns:
                val = row.get(col["id"])
                cells.append(_extract_formula_or_value(val, col["data_type"]))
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
    data = parse_grid_artifact_payload(artifact_content)
    if not isinstance(data, dict):
        raise ValueError("Grid artifact JSON is invalid.")
    model = data.get("model") or data
    kind = str(model.get("kind") or "record").strip()
    if kind == "workbook":
        kind = "sheet"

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

    data = parse_grid_artifact_payload(artifact_content)
    if not isinstance(data, dict):
        raise ValueError("Grid artifact JSON is invalid.")
    model = data.get("model") or data
    columns = _extract_columns(model)

    kind = str(model.get("kind") or "record").strip()
    if kind == "workbook":
        kind = "sheet"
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
