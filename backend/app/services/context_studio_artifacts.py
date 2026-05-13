"""Context Studio artifact and streaming safety helpers.

These helpers provide strict parsing and streaming hygiene for artifact-style
responses:
- Parse canonical <antArtifact ...>...</antArtifact> wrappers.
- Strip artifact markup for streaming-safe chat text.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Tuple

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from uuid import UUID


SUPPORTED_ARTIFACT_TYPES = {
    "text/markdown",
    "text/html",
    "application/vnd.ant.react",
    "image/svg+xml",
    "application/vnd.ant.mermaid",
    "application/vnd.stimulir.grid+json",
    "application/vnd.stimulir.workbook+json",
    "application/vnd.stimulir.finance+json",
    "application/vnd.stimulir.finance+json;v=1",
    "application/vnd.stimulir.growth+json",
    "application/vnd.stimulir.growth+json;v=1",
    "application/vnd.stimulir.engineering+json",
    "application/vnd.stimulir.engineering+json;v=1",
}

GRID_ARTIFACT_TYPE = "application/vnd.stimulir.grid+json"
WORKBOOK_ARTIFACT_TYPE = "application/vnd.stimulir.workbook+json"
FINANCE_TYPED_ARTIFACT_TYPE = "application/vnd.stimulir.finance+json"
FINANCE_TYPED_ARTIFACT_TYPE_V1 = "application/vnd.stimulir.finance+json;v=1"
GROWTH_TYPED_ARTIFACT_TYPE = "application/vnd.stimulir.growth+json"
GROWTH_TYPED_ARTIFACT_TYPE_V1 = "application/vnd.stimulir.growth+json;v=1"
ENGINEERING_TYPED_ARTIFACT_TYPE = "application/vnd.stimulir.engineering+json"
ENGINEERING_TYPED_ARTIFACT_TYPE_V1 = "application/vnd.stimulir.engineering+json;v=1"


def build_grid_artifact_authoring_contract(dataset_hint: str = "operational") -> str:
    hint = str(dataset_hint or "operational").strip()
    return (
        "Grid artifact contract (do not repeat these rules in your answer):\n"
        "- Decide on a grid artifact only when the user is asking for spreadsheet/table/rows-and-columns output.\n"
        "- Output exactly ONE <antArtifact identifier=\"...\" type=\"application/vnd.stimulir.grid+json\" title=\"...\"> block.\n"
        "- Required attributes: identifier, type, title (double-quoted).\n"
        "- Always include the closing </antArtifact> tag.\n"
        "- The body must be a raw JSON object. No prose, no markdown, no code fences.\n"
        "- Required top-level JSON fields: `type`, `schema_version`, `grid_id`, `model`.\n"
        f"- Use this for {hint} datasets when rows/columns are the intended UX.\n"
        "- `type` inside the JSON body must equal `application/vnd.stimulir.grid+json`.\n"
        "- Prefer `model.kind = \"record\"` for ordinary operational tables. Use `model.kind = \"sheet\"` only when a non-financial table genuinely needs tabs.\n"
        "- Financial models, forecasts, budgets, and three-statement workbooks MUST use `application/vnd.stimulir.workbook+json`, not this grid artifact type.\n"
        "- For ordinary tabular data, do NOT use `sheet`, `tabs`, `detail_sections`, formulas, or per-cell `A/B/C` workbook objects.\n"
        "- Sheet models should use `model.sheets` or `model.tabs`; each sheet may define `columns` and `rows`; formula cells should use `{ \"value\": <computed preview>, \"formula\": \"=Assumptions!B2*Revenue!C4\", \"format\": \"currency\" }`.\n"
        "- Cross-sheet formulas should use spreadsheet-style references such as `=Revenue!B12-COGS!B8-SG&A!B19` and include computed preview `value` fields so the artifact renders before export.\n"
        "- For `record` models, `model.columns` MUST be an array of objects like `{ \"id\": \"metric\", \"label\": \"Metric\", \"type\": \"string\" }`. Never use a string array like `[\"Metric\", \"Value\"]`.\n"
        "- For `record` models, `model.rows` MUST be an array of objects keyed by the declared column ids.\n"
        "- For ordinary `record` models, do not insert spacer rows, separator rows, comma rows, blank rows, or pseudo-header rows inside `model.rows`. Every row must represent real data.\n"
        "- For ordinary `record` models with multiple sections, flatten them into a single grid and add a `section` column.\n"
        "- For ordinary `record` models that mix summary metrics and detail rows, add a `section` column instead of inserting a label row like `Open Invoice Details`.\n"
        "- For interactive spreadsheet output, set `capabilities.editable = true`, `capabilities.sortable = true`, and `capabilities.filterable = true`.\n"
        "- Include `view`, `state`, `source`, and `delta` only when they add real value.\n"
        "- Do not stop early: close the root JSON object and then close the </antArtifact> tag. A truncated final `}` makes the artifact invalid.\n"
        "- Before sending, validate mentally that every array/object is closed and the JSON would parse with `JSON.parse(...)`.\n"
        "- If you cannot satisfy this exact shape, do not improvise a near-miss schema. Emit a different artifact type or repair the JSON first."
    )


def build_workbook_artifact_authoring_contract(dataset_hint: str = "financial model") -> str:
    hint = str(dataset_hint or "financial model").strip()
    return (
        "Spreadsheet workbook artifact contract (do not repeat these rules in your answer):\n"
        "- Use workbook artifacts for financial models, forecasts, budgets, pro formas, scenarios, and any spreadsheet that needs sheets plus formulas.\n"
        "- Output exactly ONE <antArtifact identifier=\"...\" type=\"application/vnd.stimulir.workbook+json\" title=\"...\"> block.\n"
        "- Required attributes: identifier, type, title (double-quoted).\n"
        "- Always include the closing </antArtifact> tag.\n"
        "- The body must be a raw JSON object. No prose, no markdown, no code fences.\n"
        "- Required top-level JSON fields: `type`, `schema_version`, `workbook_id` or `grid_id`, `model`, and `capabilities`.\n"
        f"- Use this for {hint} output when users need spreadsheet behaviour rather than a flat table.\n"
        "- `type` inside the JSON body must equal `application/vnd.stimulir.workbook+json`.\n"
        "- Use `model.kind = \"sheet\"` with `model.sheets`; do not use a flat `record` model.\n"
        "- Financial models MUST include multiple sheets/subsheets such as Intro, Settings, Assumptions, Dashboard, Revenue, COGS, SG&A > Staff, SG&A, CAPEX, FS-Month, and FS-Annual when relevant.\n"
        "- Every sheet must define `columns` as objects and `rows` as cell objects keyed by column ids/letters or arrays in the declared column order.\n"
        "- Formula cells must use `{ \"value\": <computed preview>, \"formula\": \"=Assumptions!B2*Revenue!C4\", \"format\": \"currency\", \"editable\": false }`.\n"
        "- Cross-sheet formulas should use spreadsheet-style references such as `=Revenue!B12-COGS!B12-'SG&A'!B19`.\n"
        "- Input/assumption cells should be editable and should not contain formulas.\n"
        "- Set `capabilities.editable = true`, `capabilities.formulas = true`, `capabilities.export = true`, `capabilities.sortable = false`, and `capabilities.filterable = false` unless sorting/filtering is genuinely useful.\n"
        "- Include computed preview `value` fields for every formula cell so the workbook renders before export and recalculates after edits.\n"
        "- If the workbook is large, keep each sheet compact rather than risking truncation; a complete valid workbook is better than an exhaustive partial one.\n"
        "- Do not stop early: close the root JSON object and then close the </antArtifact> tag.\n"
        "- Before sending, validate mentally that every array/object is closed, every sheet has `columns` and `rows`, and the JSON would parse with `JSON.parse(...)`."
    )


def _is_placeholder_grid_value(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    return bool(re.fullmatch(r"[,;|:\-_/\\.]+", text))


def _record_grid_has_placeholder_rows(columns: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> bool:
    column_ids = [
        str(column.get("id") or column.get("key") or column.get("field") or "").strip()
        for column in columns
        if isinstance(column, dict)
    ]
    usable_column_ids = [column_id for column_id in column_ids if column_id and column_id not in {"row_id", "id", "__rowId"}]
    if not usable_column_ids:
        return False

    for row in rows:
        values = [row.get(column_id) for column_id in usable_column_ids]
        if values and all(_is_placeholder_grid_value(value) for value in values):
            return True
    return False


def _record_grid_requires_section_column(columns: List[Dict[str, Any]], rows: List[Dict[str, Any]]) -> bool:
    column_ids = {
        str(column.get("id") or column.get("key") or column.get("field") or "").strip().lower()
        for column in columns
        if isinstance(column, dict)
    }
    if "section" in column_ids:
        return False

    metrics = [str(row.get("metric") or "").strip().lower() for row in rows if isinstance(row, dict)]
    if not metrics:
        return False

    has_summary_metric = any(
        metric in {"monthly billed", "cash collected", "outstanding", "collection rate", "open invoices"}
        for metric in metrics
    )
    has_detail_like_rows = any(
        metric and metric not in {"monthly billed", "cash collected", "outstanding", "collection rate", "open invoices"}
        for metric in metrics
    )
    return has_summary_metric and has_detail_like_rows


_LIKELY_HTML_TAG_RE = re.compile(
    r"<\s*(div|section|table|style|svg|canvas|html|head|body|main|header|footer|article|aside|nav|h1|h2|h3|p|ul|ol|li)\b",
    re.IGNORECASE,
)

_META_CHAT_RE = re.compile(
    r"(?i)\b("
    r"the user wants me|"
    r"looking at the data|"
    r"prepared\s+[a-z0-9 _-]+|"
    r"open the artifact card|"
    r"scope:\s*\d{4}-\d{2}|"
    r"i need to|"
    r"i will\b|"
    r"format contract|"
    r"chat summary first|"
    r"artifact xml"
    r")\b"
)

_META_LINE_PREFIX_RE = re.compile(
    r"(?i)^\s*(?:[-*]\s+|\d+[.)]\s+)?("
    r"the user\b|"
    r"looking at\b|"
    r"i need\b|"
    r"i will\b|"
    r"here('?s)?\s+(the\s+)?plan\b|"
    r"plan\s*:|"
    r"format contract\b|"
    r"response mode\b|"
    r"artifact wrapper\b|"
    r"wrapper rules\b|"
    r"type-specific rules\b|"
    r"chat summary\b|"
    r"first provide\b|"
    r"then provide\b"
    r")"
)

_META_LINE_CONTAINS_RE = re.compile(
    r"(?i)\b("
    r"format contract|"
    r"artifact xml|"
    r"chat summary first|"
    r"wrapper rules|"
    r"type-specific rules|"
    r"pinned context:\s*attachments"
    r")\b"
)

_HTML_STYLE_FRAGMENT_RE = re.compile(
    r"(?i)\b("
    r"style\s*=|"
    r"font-size\s*:|"
    r"font-weight\s*:|"
    r"grid-template-columns|"
    r"display\s*:\s*grid|"
    r"border-radius\s*:|"
    r"border-collapse|"
    r"white-space\s*:|"
    r"color\s*:\s*#|"
    r"background(?:-color)?\s*:\s*#|"
    r"\d+px\b"
    r")"
)

_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

_PLANNING_XML_BLOCK_PATTERNS = (
    re.compile(r"<tool_intent_schema\b[^>]*>[\s\S]*?</tool_intent_schema>", re.IGNORECASE),
    re.compile(r"<tool_intents\b[^>]*>[\s\S]*?</tool_intents>", re.IGNORECASE),
    re.compile(r"<available_capabilities\b[^>]*>[\s\S]*?</available_capabilities>", re.IGNORECASE),
    re.compile(r"<(?:minimax:)?tool_call\b[^>]*>[\s\S]*?</(?:minimax:)?tool_call>", re.IGNORECASE),
    re.compile(r"(?:<invoke\b[^>]*>[\s\S]*?</invoke>\s*)+", re.IGNORECASE),
)

_PLANNING_JSON_BLOCK_PATTERNS = (
    re.compile(r"```(?:json)?\s*\{\s*\"tool_intents\"\s*:\s*\[[\s\S]*?\]\s*\}\s*```", re.IGNORECASE),
    re.compile(r"(?m)^\s*\{\s*\"tool_intents\"\s*:\s*\[[\s\S]*?\]\s*\}\s*$", re.IGNORECASE),
)

_LOOSE_ARTIFACT_PATTERN = re.compile(r"antArtifact([^>]*)>([\s\S]*?)(?:</antArtifact>|$)", re.IGNORECASE)
_CHAT_SECTION_HEADING_PATTERN = (
    r"(?:Situation|Stance|Business Stake|Confidence(?: Reason)?|Next (?:Action|Move)|Decision|Bottom Line|"
    r"Integration Surface|Runtime Topology|Deployment Posture|Modality Coverage|Tenant Boundary|"
    r"IP Protection|Control Plane|Manual License Request Framework|Verification|Recommendation|"
    r"Assumptions|Scenario|Metering Events|Next Data Needed)"
)
_CHAT_PARAGRAPH_STARTER_PATTERN = r"(?:Given|Assuming|This|The|For|Here|Use|Build|Plan|When|Because|If|I['’]m)"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "artifact").strip().lower()).strip("-")
    return slug or "artifact"


def strip_code_fences(text: str) -> str:
    """Remove triple-backtick code fences from a string."""
    if not text:
        return ""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned)
    cleaned = re.sub(r"(?m)^```[a-zA-Z0-9_-]*\s*$", "", cleaned)
    return cleaned.strip()


def clean_artifact_body(content: str) -> str:
    cleaned = (content or "").strip()
    cleaned = strip_code_fences(cleaned)
    cleaned = re.sub(r"^<!\[CDATA\[\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*\]\]>\s*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^<\/?antArtifactContent>\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*<\/?antArtifactContent>$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*/\s*<antArtifact>\s*$", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    return cleaned.strip()


def _normalize_grid_artifact_content(content: str) -> str:
    cleaned = clean_artifact_body(content)
    return cleaned.strip()


def normalize_chat_markdown_content(content: str) -> str:
    text = str(content or "").replace("\r\n", "\n")
    if not text.strip():
        return ""

    # Repair missing spaces after heading markers: `###Heading` -> `### Heading`
    text = re.sub(r"(^|\n)(#{1,6})(?=[A-Za-z£$€(])", r"\1\2 ", text)

    # Repair compact provider output: `# TitleGiven ...` -> heading + paragraph.
    text = re.sub(
        rf"(^|\n)(#{{1,6}}\s+[^\n#]{{8,160}}?)([A-Za-z0-9).])({_CHAT_PARAGRAPH_STARTER_PATTERN})(?=[\s,])",
        r"\1\2\3\n\n\4",
        text,
    )

    # Repair compact section/list output: `## Verification- Smoke Test: ...`
    text = re.sub(
        rf"(^|\n)(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})\s*[-–—]\s*(?=[A-Z0-9])",
        r"\1\2\n\n- ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(^|\n)({_CHAT_SECTION_HEADING_PATTERN})\s*[-–—]\s*(?=[A-Z0-9])",
        r"\1### \2\n\n- ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"([^\n])\s*[-–—]\s+(?=[A-Z][A-Za-z0-9 /&()'’.-]{1,56}:\s)",
        r"\1\n- ",
        text,
    )
    text = re.sub(
        r"([^\n])\s*[-–—]\s+(?=(?:Smoke|Tool Call|Fallback|Usage Meter|P2P)\s+Test:\s)",
        r"\1\n- ",
        text,
    )

    # When section headings are collapsed into the previous sentence, split them back out.
    text = re.sub(
        rf"([.!?])\s*(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})(?=[A-Z£$€(]|[-–—]|\b)",
        r"\1\n\n\2\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(^|\n)\s*(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})\s*:\s*(?=[A-Z£$€(])",
        r"\1\2\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(^|\n)\s*(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})(?=[A-Z£$€(])",
        r"\1\2\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(^|\n)(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})\s*[-–—]\s*(?=[A-Z0-9])",
        r"\1\2\n\n- ",
        text,
        flags=re.IGNORECASE,
    )

    # Repair bare labels with no markdown marker: `SituationYour ...`
    text = re.sub(
        rf"(^|\n)\s*({_CHAT_SECTION_HEADING_PATTERN})\s*:\s*(?=[A-Z£$€(])",
        r"\1### \2\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        rf"(^|\n)\s*({_CHAT_SECTION_HEADING_PATTERN})(?=[A-Z£$€(])",
        r"\1### \2\n",
        text,
        flags=re.IGNORECASE,
    )

    # Ensure headings are visually separated from prior prose.
    text = re.sub(
        rf"([^\n])\n(#{{1,6}}\s*{_CHAT_SECTION_HEADING_PATTERN})",
        r"\1\n\n\2",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(#{1,6}\s+[^\n]+)\n(?!\n|#)", r"\1\n\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _artifact_attr(name: str, attrs: str) -> Optional[str]:
    found = re.search(rf"\b{name}=\"([^\"]+)\"", attrs or "", flags=re.IGNORECASE)
    return found.group(1) if found else None


def _looks_like_artifact_attrs(attrs: str) -> bool:
    return bool(re.search(r"\b(identifier|id|title|type)=", attrs or "", flags=re.IGNORECASE))


def _find_last_loose_artifact_start(text: str) -> int:
    if not text:
        return -1

    last_index = -1
    lowered = text.lower()
    for match in _LOOSE_ARTIFACT_PATTERN.finditer(text):
        idx = match.start()
        if idx > 0 and lowered[idx - 1] == "<":
            continue
        attrs = match.group(1) or ""
        if not _looks_like_artifact_attrs(attrs):
            continue
        last_index = idx
    return last_index


def _split_pipe_cells(value: str) -> List[str]:
    cells = [part.strip() for part in str(value or "").split("|")]
    while cells and cells[0] == "":
        cells.pop(0)
    while cells and cells[-1] == "":
        cells.pop()
    return cells


def _is_markdown_separator_line(value: str) -> bool:
    cells = _split_pipe_cells(value)
    if len(cells) < 2:
        return False
    for cell in cells:
        token = re.sub(r"\s+", "", cell)
        if not re.fullmatch(r":?-{2,}:?", token or ""):
            return False
    return True


def _format_markdown_row(cells: List[str], *, col_count: int) -> str:
    normalized = list(cells[:col_count])
    if len(normalized) < col_count:
        normalized.extend([""] * (col_count - len(normalized)))
    return "| " + " | ".join(normalized) + " |"


def _repair_multiline_markdown_tables(lines: List[str]) -> List[str]:
    if not lines:
        return []

    repaired: List[str] = []
    idx = 0
    total = len(lines)

    while idx < total:
        current = str(lines[idx] or "")
        current_trimmed = current.strip()
        next_line = str(lines[idx + 1] or "") if idx + 1 < total else ""
        next_trimmed = next_line.strip()

        header_cells = _split_pipe_cells(current_trimmed) if "|" in current_trimmed else []
        separator_cells = _split_pipe_cells(next_trimmed) if next_trimmed else []
        is_table_header = (
            len(header_cells) >= 2
            and next_trimmed
            and "|" in next_trimmed
            and _is_markdown_separator_line(next_trimmed)
        )

        if not is_table_header:
            repaired.append(current)
            idx += 1
            continue

        col_count = max(len(header_cells), len(separator_cells))
        repaired.append(_format_markdown_row(header_cells, col_count=col_count))
        repaired.append("| " + " | ".join(["---"] * col_count) + " |")
        idx += 2

        while idx < total:
            row = str(lines[idx] or "")
            row_trimmed = row.strip()
            if not row_trimmed:
                repaired.append(row)
                idx += 1
                break
            if "|" not in row_trimmed or _is_markdown_separator_line(row_trimmed):
                break

            row_cells = _split_pipe_cells(row_trimmed)
            if len(row_cells) < 2:
                break

            if len(row_cells) > col_count and len(row_cells) % col_count == 0:
                for offset in range(0, len(row_cells), col_count):
                    chunk = row_cells[offset : offset + col_count]
                    repaired.append(_format_markdown_row(chunk, col_count=col_count))
            else:
                repaired.append(_format_markdown_row(row_cells, col_count=col_count))
            idx += 1

    return repaired


def _expand_collapsed_markdown_table_line(line: str) -> List[str]:
    raw = str(line or "")
    if raw.count("|") < 8:
        return [line]

    separator_match = re.search(r"\|\s*[-: ]{2,}(?:\|\s*[-: ]{2,}\s*)+\|?", raw)
    if not separator_match:
        return [line]

    separator_start = separator_match.start()
    separator_end = separator_match.end()
    prefix = raw[:separator_start].strip()
    suffix = raw[separator_end:].strip()

    separator_cells = [cell for cell in _split_pipe_cells(separator_match.group(0)) if re.search(r"[-:]", cell)]
    separator_count = len(separator_cells)

    leading_text = ""
    if prefix and not prefix.startswith("|"):
        first_pipe = prefix.find("|")
        if first_pipe < 0:
            return [line]
        leading_text = prefix[:first_pipe].strip()
        prefix = prefix[first_pipe:].strip()

    header_cells = _split_pipe_cells(prefix)
    col_count = max(len(header_cells), separator_count)
    if len(header_cells) < col_count:
        return [line]
    if col_count < 2:
        return [line]

    rows = [
        "| " + " | ".join(header_cells[:col_count]) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]

    if suffix:
        body_cells = _split_pipe_cells(suffix)
        if len(body_cells) % col_count != 0 and any(cell == "" for cell in body_cells):
            body_cells = [cell for cell in body_cells if cell != ""]
        for idx in range(0, len(body_cells), col_count):
            chunk = body_cells[idx : idx + col_count]
            if not chunk:
                break
            if len(chunk) < col_count:
                chunk = chunk + [""] * (col_count - len(chunk))
            rows.append("| " + " | ".join(chunk) + " |")

    return ([leading_text] if leading_text else []) + rows


def normalize_markdown_artifact_content(content: str) -> str:
    # Preserve model-authored markdown as-is, but repair one specific failure mode:
    # a full markdown table collapsed onto a single line (header + separator + rows).
    normalized = str(content or "").replace("\r\n", "\n").strip()
    if not normalized:
        return ""

    repaired_lines: List[str] = []
    for line in normalized.split("\n"):
        repaired = _expand_collapsed_markdown_table_line(line)
        if len(repaired) >= 3:
            repaired_lines.extend(repaired)
        else:
            repaired_lines.extend(repaired if repaired else [line])
    repaired_lines = _repair_multiline_markdown_tables(repaired_lines)
    return "\n".join(repaired_lines).strip()


def normalize_artifact(raw: Dict[str, Any], fallback_title: str = "Generated artifact") -> Dict[str, Any]:
    title = (raw.get("title") or fallback_title).strip()
    identifier = (raw.get("identifier") or raw.get("id") or slugify(title)).strip()
    artifact_type = (raw.get("type") or "text/markdown").strip()
    if artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        artifact_type = "text/markdown"

    content = clean_artifact_body(str(raw.get("content") or ""))
    if artifact_type == "text/markdown":
        content = normalize_markdown_artifact_content(content)
    elif artifact_type in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE}:
        content = _normalize_grid_artifact_content(content)

    return {
        "id": raw.get("id") or identifier,
        "identifier": identifier,
        "title": title,
        "type": artifact_type,
        # Never leak full UUIDs into user-visible artifacts.
        "content": redact_uuids(content),
    }


def artifact_is_valid(artifact_type: str, content: str) -> Tuple[bool, str]:
    body = (content or "").strip()
    if not body:
        return False, "empty"

    if artifact_type in {GRID_ARTIFACT_TYPE, WORKBOOK_ARTIFACT_TYPE}:
        try:
            payload = json.loads(body)
        except Exception:
            return False, "invalid_json"

        if not isinstance(payload, dict):
            return False, "json_not_object"

        expected_type = WORKBOOK_ARTIFACT_TYPE if artifact_type == WORKBOOK_ARTIFACT_TYPE else GRID_ARTIFACT_TYPE
        if str(payload.get("type") or expected_type).strip() != expected_type:
            return False, "invalid_workbook_type" if artifact_type == WORKBOOK_ARTIFACT_TYPE else "invalid_grid_type"
        if not str(payload.get("schema_version") or "").strip():
            return False, "missing_fields:schema_version"
        artifact_id = str(payload.get("grid_id") or payload.get("workbook_id") or "").strip()
        if not artifact_id:
            return False, "missing_fields:workbook_id" if artifact_type == WORKBOOK_ARTIFACT_TYPE else "missing_fields:grid_id"
        if artifact_type == WORKBOOK_ARTIFACT_TYPE:
            capabilities = payload.get("capabilities")
            if not isinstance(capabilities, dict):
                return False, "missing_fields:capabilities"

        model = payload.get("model")
        if not isinstance(model, dict):
            return False, "missing_fields:model"

        kind = str(model.get("kind") or "").strip()
        if artifact_type == WORKBOOK_ARTIFACT_TYPE and kind == "workbook":
            kind = "sheet"
        if artifact_type == WORKBOOK_ARTIFACT_TYPE and kind != "sheet":
            return False, "invalid_kind:workbook"
        if kind == "record":
            if artifact_type == WORKBOOK_ARTIFACT_TYPE:
                return False, "invalid_kind:workbook"
            columns = model.get("columns")
            rows = model.get("rows")
            if not isinstance(columns, list) or not columns:
                return False, "missing_fields:columns"
            if not isinstance(rows, list):
                return False, "missing_fields:rows"
            if not all(isinstance(column, dict) for column in columns):
                return False, "invalid_columns_shape"
            if not all(
                str(column.get("id") or column.get("key") or column.get("field") or "").strip()
                and str(column.get("label") or column.get("header") or column.get("headerName") or "").strip()
                for column in columns
                if isinstance(column, dict)
            ):
                return False, "invalid_columns_shape"
            if not all(isinstance(row, dict) for row in rows):
                return False, "invalid_rows_shape"
            typed_columns = [column for column in columns if isinstance(column, dict)]
            typed_rows = [row for row in rows if isinstance(row, dict)]
            if _record_grid_has_placeholder_rows(typed_columns, typed_rows):
                return False, "placeholder_rows"
            if _record_grid_requires_section_column(typed_columns, typed_rows):
                return False, "missing_fields:section_column"
            return True, "ok"

        if kind == "sheet":
            sheets = model.get("sheets")
            tabs = model.get("tabs")
            detail_sections = model.get("detail_sections")
            has_single_sheet_shape = isinstance(model.get("rows"), list) or isinstance(model.get("values"), list)
            has_multi_sheet_shape = (
                (isinstance(sheets, list) and bool(sheets))
                or (isinstance(tabs, list) and bool(tabs))
                or (isinstance(detail_sections, list) and bool(detail_sections))
            )
            if not has_multi_sheet_shape and not has_single_sheet_shape:
                return False, "missing_fields:sheets"
            if has_multi_sheet_shape:
                sheet_items: list[Any] = []
                for candidate in (sheets, tabs, detail_sections):
                    if isinstance(candidate, list) and candidate:
                        sheet_items = candidate
                        break
                if not all(isinstance(sheet, dict) for sheet in sheet_items):
                    return False, "invalid_sheets_shape"
                for sheet in sheet_items:
                    columns = sheet.get("columns")
                    rows = sheet.get("rows")
                    values = sheet.get("values")
                    if not isinstance(columns, list) or not columns:
                        return False, "missing_fields:columns"
                    if not all(isinstance(column, dict) for column in columns):
                        return False, "invalid_columns_shape"
                    if rows is not None:
                        if not isinstance(rows, list):
                            return False, "missing_fields:rows"
                        if not all(isinstance(row, (dict, list)) for row in rows):
                            return False, "invalid_rows_shape"
                    elif values is not None:
                        if not isinstance(values, list):
                            return False, "missing_fields:rows"
                    else:
                        return False, "missing_fields:rows"
            if has_single_sheet_shape:
                columns = model.get("columns")
                if not isinstance(columns, list) or not columns:
                    return False, "missing_fields:columns"
                if not all(isinstance(column, dict) for column in columns):
                    return False, "invalid_columns_shape"
                rows = model.get("rows")
                values = model.get("values")
                if rows is not None:
                    if not isinstance(rows, list):
                        return False, "missing_fields:rows"
                    if not all(isinstance(row, (dict, list)) for row in rows):
                        return False, "invalid_rows_shape"
                elif values is not None and not isinstance(values, list):
                    return False, "missing_fields:rows"
            return True, "ok"

        return False, "invalid_kind"

    if artifact_type == "text/html":
        markdown_patterns = [
            r"(?m)^#{1,6}\s",  # headings
            r"\*\*[^*]+\*\*",  # bold
            # Markdown list markers, but allow CSS universal selector lines like "* { ... }".
            r"(?m)^\s*[-*]\s+(?!\{)",  # list markers
            r"(?m)^\s*\|.*\|\s*$",  # table rows
            r"```",  # code fences
        ]
        for pattern in markdown_patterns:
            if re.search(pattern, body):
                return False, f"markdown_token:{pattern}"

        if not re.search(r"<[a-zA-Z][^>]*>", body):
            return False, "missing_html_tags"

        return True, "ok"

    if artifact_type == "text/markdown":
        if re.search(r"(?i)<\s*(div|section|table|html|body|style|head|script)\b", body):
            return False, "html_tag_in_markdown"
        if "```" in body:
            return False, "code_fence_in_markdown"
        return True, "ok"

    return True, "ok"


def _extract_unclosed_artifact_from_text(content: str) -> Optional[Dict[str, Any]]:
    if not content:
        return None

    for pattern, allow_loose_open in (
        (re.compile(r"<antArtifact([^>]*)>", re.IGNORECASE), False),
        (_LOOSE_ARTIFACT_PATTERN, True),
    ):
        matches = list(pattern.finditer(content))
        if not matches:
            continue

        match = matches[-1]
        match_start = match.start()
        if allow_loose_open and match_start > 0 and content[match_start - 1] == "<":
            continue

        attrs = match.group(1) or ""
        if allow_loose_open and not _looks_like_artifact_attrs(attrs):
            continue

        tail = content[match.end() :]
        if re.search(r"</antArtifact>", tail, flags=re.IGNORECASE):
            continue

        body = tail.strip()
        if not body:
            continue

        return normalize_artifact(
            {
                "id": _artifact_attr("id", attrs),
                "identifier": _artifact_attr("identifier", attrs) or _artifact_attr("id", attrs),
                "title": _artifact_attr("title", attrs) or "Generated artifact",
                "type": _artifact_attr("type", attrs) or "text/markdown",
                "content": body,
            }
        )

    return None


def extract_artifacts_from_text(content: str) -> List[Dict[str, Any]]:
    if not content:
        return []

    artifacts: List[Dict[str, Any]] = []
    ant_pattern = re.compile(r"<antArtifact([^>]*)>([\s\S]*?)</antArtifact>", re.IGNORECASE)
    for match in ant_pattern.finditer(content):
        attrs = match.group(1) or ""
        body = (match.group(2) or "").strip()

        artifacts.append(
            normalize_artifact(
                {
                    "id": _artifact_attr("id", attrs),
                    "identifier": _artifact_attr("identifier", attrs) or _artifact_attr("id", attrs),
                    "title": _artifact_attr("title", attrs) or "Generated artifact",
                    "type": _artifact_attr("type", attrs) or "text/markdown",
                    "content": body,
                }
            )
        )

    if artifacts:
        return artifacts

    for match in _LOOSE_ARTIFACT_PATTERN.finditer(content):
        if match.start() > 0 and content[match.start() - 1] == "<":
            continue
        attrs = match.group(1) or ""
        if not _looks_like_artifact_attrs(attrs):
            continue
        body = (match.group(2) or "").strip()
        if not body:
            continue
        artifacts.append(
            normalize_artifact(
                {
                    "id": _artifact_attr("id", attrs),
                    "identifier": _artifact_attr("identifier", attrs) or _artifact_attr("id", attrs),
                    "title": _artifact_attr("title", attrs) or "Generated artifact",
                    "type": _artifact_attr("type", attrs) or "text/markdown",
                    "content": body,
                }
            )
        )

    return artifacts


def strip_artifact_markup_for_stream(content: str) -> str:
    if not content:
        return ""

    cleaned = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", content, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"(?<!<)antArtifact\b[^>]*>[\s\S]*?(?:</antArtifact>|$)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    for pattern in _PLANNING_XML_BLOCK_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    for pattern in _PLANNING_JSON_BLOCK_PATTERNS:
        cleaned = pattern.sub("", cleaned)

    lowered = cleaned.lower()
    last_close = lowered.rfind("</antartifact>")
    last_partial = lowered.rfind("<ant")
    if last_partial != -1 and last_partial > last_close:
        cleaned = cleaned[:last_partial]

    loose_partial = _find_last_loose_artifact_start(cleaned)
    if loose_partial != -1:
        loose_close = lowered.rfind("</antartifact>")
        if loose_partial > loose_close:
            cleaned = cleaned[:loose_partial]
            lowered = cleaned.lower()

    planning_last_close = max(
        lowered.rfind("</tool_intent_schema>"),
        lowered.rfind("</tool_intents>"),
        lowered.rfind("</available_capabilities>"),
        lowered.rfind("</minimax:tool_call>"),
        lowered.rfind("</tool_call>"),
        lowered.rfind("</invoke>"),
    )
    for marker in ("<tool_intent_schema", "<tool_intents", "<available_capabilities", "<minimax:tool_call", "<tool_call", "<invoke"):
        last_partial = lowered.rfind(marker)
        if last_partial != -1 and last_partial > planning_last_close:
            cleaned = cleaned[:last_partial]
            lowered = cleaned.lower()
            break

    lowered = cleaned.lower()
    last_close = lowered.rfind("</antartifact>")
    last_lt = lowered.rfind("<")
    if last_lt != -1 and last_lt > last_close:
        tail = lowered[last_lt:]
        candidates = (
            "<antartifact",
            "</antartifact",
            "<antartifactcontent",
            "</antartifactcontent",
            "<tool_intent_schema",
            "</tool_intent_schema",
            "<tool_intents",
            "</tool_intents",
            "<available_capabilities",
            "</available_capabilities",
            "<minimax:tool_call",
            "</minimax:tool_call",
            "<tool_call",
            "</tool_call",
            "<invoke",
            "</invoke",
        )
        if any(candidate.startswith(tail) for candidate in candidates):
            cleaned = cleaned[:last_lt]

    cleaned = re.sub(r"</?antArtifact[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?tool_intent_schema[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?tool_intents[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?available_capabilities[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?(?:minimax:)?tool_call[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?invoke[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?parameter[^>]*>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\[Image\s+\d+\]\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return redact_uuids(cleaned)


def serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    def _attr(value: Any) -> str:
        return str(value or "").replace('"', "'").replace("\n", " ").strip()

    return (
        f"<antArtifact identifier=\"{_attr(artifact.get('identifier') or artifact.get('id'))}\" "
        f"type=\"{_attr(artifact.get('type'))}\" title=\"{_attr(artifact.get('title'))}\">\n"
        f"{artifact.get('content') or ''}\n"
        "</antArtifact>"
    )


def truncate_visible_at_first_angle_bracket(text: str) -> str:
    """Hard stop at first '<' to avoid leaking HTML/artifact markup into the chat stream."""
    if not text:
        return ""
    idx = text.find("<")
    return text if idx == -1 else text[:idx]


def find_likely_html_start(text: str) -> Optional[int]:
    if not text:
        return None
    if re.search(r"<\s*antArtifact\b", text, flags=re.IGNORECASE):
        return None
    match = _LIKELY_HTML_TAG_RE.search(text)
    if match:
        return match.start()
    generic = re.search(r"<[a-zA-Z][^>]*>", text)
    return generic.start() if generic else None


def split_bare_html(text: str) -> Optional[Tuple[str, str]]:
    idx = find_likely_html_start(text)
    if idx is None:
        return None
    return text[:idx].rstrip(), text[idx:].lstrip()


def wrap_bare_html_as_artifact(
    content: str,
    *,
    title: str,
    preferred_type: str = "text/html",
    identifier: Optional[str] = None,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """If content contains bare HTML (no wrapper), split it and return (chat_part, artifact)."""
    if preferred_type != "text/html":
        return None
    split = split_bare_html(content or "")
    if not split:
        return None
    chat_part, html_body = split

    # Validate the body as HTML after cleaning fences, CDATA, etc.
    cleaned_body = clean_artifact_body(html_body)
    ok, _reason = artifact_is_valid("text/html", cleaned_body)
    if not ok:
        return None

    normalized = normalize_artifact(
        {
            "identifier": identifier or slugify(title),
            "title": title,
            "type": "text/html",
            "content": html_body,
        },
        fallback_title=title,
    )
    return chat_part.strip(), normalized


def parse_pinned_attachments_from_messages(messages: Iterable[Any]) -> List[Dict[str, Any]]:
    """Parse the Context Studio pinned attachments system message (if present)."""
    if not messages:
        return []

    for msg in reversed(list(messages)):
        role = str(getattr(msg, "role", None) or (msg.get("role") if isinstance(msg, dict) else "")).lower().strip()
        if role != "system":
            continue
        content = str(getattr(msg, "content", None) or (msg.get("content") if isinstance(msg, dict) else "") or "")
        if not content:
            continue
        if not re.search(r"(?i)\bpinned\s+context:\s*attachments\b", content):
            continue

        # JSON is expected after the first blank line, but be tolerant.
        candidate = content
        blank = candidate.find("\n\n")
        if blank != -1:
            candidate = candidate[blank:].strip()

        # Trim to the first JSON token.
        starts = [i for i in (candidate.find("["), candidate.find("{")) if i != -1]
        if starts:
            candidate = candidate[min(starts) :].strip()

        try:
            parsed = json.loads(candidate)
        except Exception:
            match = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", candidate)
            if not match:
                return []
            try:
                parsed = json.loads(match.group(1))
            except Exception:
                return []

        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
        return []

    return []


def extract_pinned_tasks_from_messages(messages: Iterable[Any]) -> List[Dict[str, Any]]:
    attachments = parse_pinned_attachments_from_messages(messages)
    tasks: List[Dict[str, Any]] = []
    for att in attachments:
        if str(att.get("type") or "").strip().lower() != "task":
            continue
        data = att.get("data")
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except Exception:
                data = None
        if not isinstance(data, dict):
            continue

        raw_id = str(data.get("id") or att.get("id") or "").strip()
        raw_ref = str(att.get("ref") or "").strip() or short_ref(raw_id, 8)

        tasks.append(
            {
                "id": raw_id,
                "ref": raw_ref,
                "summary": str(data.get("summary") or data.get("title") or att.get("name") or "").strip(),
                "status": str(data.get("status") or (att.get("metadata") or {}).get("status") or "").strip(),
                "type": str(data.get("type") or (att.get("metadata") or {}).get("taskType") or "").strip(),
                "amount": data.get("amount"),
                "currency": str(data.get("currency") or "").strip() or None,
                "confidence": data.get("confidence"),
                "tags": data.get("tags") if isinstance(data.get("tags"), list) else [],
            }
        )
    return tasks


def hydrate_pinned_tasks(
    pinned_tasks: List[Dict[str, Any]],
    tasks_by_id: Dict[Any, Any],
    *,
    signals_by_id: Optional[Dict[Any, Any]] = None,
    leads_by_id: Optional[Dict[Any, Any]] = None,
) -> List[Dict[str, Any]]:
    """Enrich thin pinned task dicts with full DB data for LLM context.

    Accepts Task, DemandSignal, or GrowthLead objects keyed by their UUID.
    Returns enriched dicts the LLM can use as source of truth.
    """
    from uuid import UUID as _UUID

    enriched: List[Dict[str, Any]] = []
    for pinned in pinned_tasks:
        raw_id = str(pinned.get("id") or "").strip()
        if not raw_id:
            enriched.append(pinned)
            continue

        try:
            entity_id = _UUID(raw_id)
        except Exception:
            enriched.append(pinned)
            continue

        # Finance / engineering tasks
        task = tasks_by_id.get(entity_id)
        if task is not None:
            extracted = task.extracted_data if isinstance(getattr(task, "extracted_data", None), dict) else {}
            enriched.append({
                **pinned,
                "extracted_data": extracted,
                "description": str(getattr(task, "description", "") or extracted.get("description") or "").strip() or None,
                "notes": str(getattr(task, "notes", "") or "").strip() or None,
                "_hydrated": True,
            })
            continue

        # Growth signals
        if signals_by_id:
            signal = signals_by_id.get(entity_id)
            if signal is not None:
                enriched.append({
                    **pinned,
                    "content": str(getattr(signal, "content", "") or "").strip() or None,
                    "source": str(getattr(signal, "source", "") or "").strip() or None,
                    "source_url": str(getattr(signal, "source_url", "") or "").strip() or None,
                    "author": str(getattr(signal, "author", "") or "").strip() or None,
                    "author_company": str(getattr(signal, "author_company", "") or "").strip() or None,
                    "author_title": str(getattr(signal, "author_title", "") or "").strip() or None,
                    "pain_points": list(getattr(signal, "pain_points", None) or []),
                    "buying_triggers": list(getattr(signal, "buying_triggers", None) or []),
                    "sentiment": getattr(signal, "sentiment", None),
                    "urgency_score": getattr(signal, "urgency_score", None),
                    "comments": list(getattr(signal, "comments", None) or []),
                    "insight": getattr(signal, "insight", None) if isinstance(getattr(signal, "insight", None), dict) else None,
                    "_hydrated": True,
                })
                continue

        # Growth leads
        if leads_by_id:
            lead = leads_by_id.get(entity_id)
            if lead is not None:
                enriched.append({
                    **pinned,
                    "company_name": str(getattr(lead, "company_name", "") or "").strip() or None,
                    "email": str(getattr(lead, "email", "") or "").strip() or None,
                    "job_title": str(getattr(lead, "job_title", "") or "").strip() or None,
                    "stage": str(getattr(lead, "stage", "") or "").strip() or None,
                    "enrichment_data": getattr(lead, "enrichment_data", None) if isinstance(getattr(lead, "enrichment_data", None), dict) else None,
                    "enrichment_status": str(getattr(lead, "enrichment_status", "") or "").strip() or None,
                    "notes": str(getattr(lead, "notes", "") or "").strip() or None,
                    "tags": list(getattr(lead, "tags", None) or []),
                    "activity_log": list(getattr(lead, "activity_log", None) or []),
                    "next_action": str(getattr(lead, "next_action", "") or "").strip() or None,
                    "icp_name": str(getattr(lead, "icp_name", "") or "").strip() or None,
                    "icp_score": getattr(lead, "icp_score", None),
                    "_hydrated": True,
                })
                continue

        enriched.append(pinned)
    return enriched


async def hydrate_pinned_tasks_from_db(
    db: "AsyncSession",
    pinned_tasks: List[Dict[str, Any]],
    business_profile_id: "UUID",
    domain: str = "finance_ops",
) -> List[Dict[str, Any]]:
    """Fetch full entity data from DB and enrich pinned task dicts.

    Handles finance tasks, growth signals, and growth leads.
    """
    from uuid import UUID as _UUID

    from sqlalchemy import select

    from app.models.task import Task

    if not pinned_tasks:
        return pinned_tasks

    entity_ids: list[_UUID] = []
    for pt in pinned_tasks:
        raw = str(pt.get("id") or "").strip()
        if raw:
            try:
                entity_ids.append(_UUID(raw))
            except Exception:
                pass
    if not entity_ids:
        return pinned_tasks

    # Fetch tasks (covers finance + engineering)
    task_result = await db.execute(
        select(Task).where(
            Task.id.in_(entity_ids),
            Task.business_profile_id == business_profile_id,
            Task.deleted_at.is_(None),
        )
    )
    tasks_by_id = {task.id: task for task in task_result.scalars().all()}

    # Fetch growth entities if domain is growth
    signals_by_id: Dict[Any, Any] = {}
    leads_by_id: Dict[Any, Any] = {}
    if domain in ("growth_ops", "growth"):
        try:
            from app.models.growth import DemandSignal, GrowthLead

            sig_result = await db.execute(
                select(DemandSignal).where(
                    DemandSignal.id.in_(entity_ids),
                    DemandSignal.business_profile_id == business_profile_id,
                )
            )
            signals_by_id = {s.id: s for s in sig_result.scalars().all()}

            lead_result = await db.execute(
                select(GrowthLead).where(
                    GrowthLead.id.in_(entity_ids),
                    GrowthLead.business_profile_id == business_profile_id,
                )
            )
            leads_by_id = {lead.id: lead for lead in lead_result.scalars().all()}
        except Exception:
            pass

    return hydrate_pinned_tasks(
        pinned_tasks,
        tasks_by_id,
        signals_by_id=signals_by_id,
        leads_by_id=leads_by_id,
    )


def _status_key(status: str) -> str:
    value = (status or "").strip().lower().replace(" ", "_").replace("-", "_")
    if value in {"needscontext"}:
        value = "needs_context"
    return value or "unknown"


def _type_key(value: str) -> str:
    return (value or "").strip().lower().replace(" ", "_").replace("-", "_") or "unknown"


def _to_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except Exception:
        return default


def _format_money(amount: Any, currency: Optional[str]) -> str:
    amt = _to_float(amount, default=0.0)
    if not amt:
        return "-"
    cur = (currency or "").strip().upper() or ""
    prefix = f"{cur} " if cur else ""
    return f"{prefix}{amt:,.2f}"


def looks_like_meta_chat(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return bool(_META_CHAT_RE.search(cleaned))


def strip_meta_lines(text: str) -> str:
    """Remove common "meta" / planning / contract-regurgitation lines.

    IMPORTANT: This is used during streaming. It must be monotonic with respect to
    newly appended tokens, so it uses prefix-based removal to avoid emitting a
    partial line that later becomes removable.
    """
    if not text:
        return ""
    normalized = (text or "").replace("\r\n", "\n")
    lines = normalized.splitlines()
    kept: List[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if kept and kept[-1] != "":
                kept.append("")
            continue
        if _META_LINE_PREFIX_RE.search(stripped) or _META_LINE_CONTAINS_RE.search(stripped):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def looks_like_html_style_fragment(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return bool(_HTML_STYLE_FRAGMENT_RE.search(cleaned))


def short_ref(value: str, length: int = 8) -> str:
    """Short, human-friendly reference for internal identifiers.

    We never want to show full UUIDs in user-visible output. A short prefix is
    usually enough for disambiguation when the user explicitly asks.
    """
    text = (value or "").strip()
    if not text:
        return ""
    return text[: max(1, int(length))]


def redact_uuids(text: str) -> str:
    """Replace UUID-like identifiers with short refs in user-visible content."""
    if not text:
        return ""
    return _UUID_RE.sub(lambda m: short_ref(m.group(0), 8), text)


def _context_domain(context: Optional[Dict[str, Any]]) -> str:
    ctx = context or {}
    domain = str(ctx.get("domain") or ctx.get("ops_domain") or "finance_ops").strip().lower()
    if domain in {"finance", "finance_accounting", "finance_ops"}:
        return "finance_ops"
    if domain in {"engineering", "engineering_ops"}:
        return "engineering_ops"
    if domain in {"growth", "growth_ops"}:
        return "growth"
    if domain in {"legal", "legal_ops"}:
        return "legal_ops"
    return "finance_ops"


def _domain_fallback_copy(context: Optional[Dict[str, Any]]) -> Dict[str, str]:
    domain = _context_domain(context)
    if domain == "growth":
        return {
            "risk_label": "Pipeline risk",
            "next_action_default": "Open the artifact for ranked signals, confidence bands, and next outreach moves.",
            "next_action_failed": "Escalate blocked signals first, then clear context gaps before reprioritizing outreach.",
            "next_action_needs_context": "Close missing context on top signals first, then rank the next qualification moves.",
            "next_action_pending": "Work the pending signal stack in order of confidence-adjusted upside.",
            "stack_label": "Top signals",
            "stack_subtext": "Review the artifact for ranked signals and the execution sequence.",
            "artifact_suffix": "Growth Ops Summary",
            "item_noun": "signals",
        }
    if domain == "engineering_ops":
        return {
            "risk_label": "Delivery risk",
            "next_action_default": "Open the artifact for blocker ranking, ownership, and the next execution steps.",
            "next_action_failed": "Triage failing work first, then clear context blockers before the next handoff.",
            "next_action_needs_context": "Resolve missing implementation context first, then continue the delivery queue.",
            "next_action_pending": "Pull the pending work stack in sequence and lock owner/timing for each item.",
            "stack_label": "Top work items",
            "stack_subtext": "Review the artifact for blocker rank and owner-level execution moves.",
            "artifact_suffix": "Engineering Ops Summary",
            "item_noun": "work items",
        }
    if domain == "legal_ops":
        return {
            "risk_label": "Filing risk",
            "next_action_default": "Open the artifact for filing status, required evidence, and next submission steps.",
            "next_action_failed": "Resolve rejected or blocked filings first, then clear missing statutory details.",
            "next_action_needs_context": "Collect the missing company details first, then continue the filing workflow.",
            "next_action_pending": "Work the pending filing stack in statutory deadline order.",
            "stack_label": "Top filings",
            "stack_subtext": "Review the artifact for Companies House filing steps and governance actions.",
            "artifact_suffix": "LegalOps Summary",
            "item_noun": "filings",
        }
    return {
        "risk_label": "Financial risk",
        "next_action_default": "Open the artifact for the ranked risk stack and cash-impact actions.",
        "next_action_failed": "Escalate failed items first, then clear context blockers before close.",
        "next_action_needs_context": "Resolve missing context first, then work the remaining close queue by risk.",
        "next_action_pending": "Process the pending stack in order of confidence-weighted financial exposure.",
        "stack_label": "Top tasks",
        "stack_subtext": "Review the artifact for ranked risk and close-sequencing actions.",
        "artifact_suffix": "Finance Ops Summary",
        "item_noun": "tasks",
    }


def build_deterministic_task_summary(context: Optional[Dict[str, Any]], tasks: List[Dict[str, Any]]) -> str:
    ctx = context or {}
    copy = _domain_fallback_copy(ctx)
    month_key = str(ctx.get("month_key") or ctx.get("monthKey") or "").strip()
    task_total = len(tasks)

    counts: Dict[str, int] = {}
    for task in tasks:
        key = _status_key(str(task.get("status") or ""))
        counts[key] = counts.get(key, 0) + 1

    failed = counts.get("failed", 0)
    needs_ctx = counts.get("needs_context", 0)
    pending = counts.get("pending", 0)

    scope_bits: List[str] = []
    if month_key:
        scope_bits.append(month_key)
    if task_total:
        scope_bits.append(f"{task_total} tasks")

    risk_bits: List[str] = []
    if failed:
        risk_bits.append(f"{failed} failed")
    if needs_ctx:
        risk_bits.append(f"{needs_ctx} needs context")
    if not risk_bits and pending:
        risk_bits.append(f"{pending} pending")

    next_action = copy["next_action_default"]
    if failed:
        next_action = copy["next_action_failed"]
    elif needs_ctx:
        next_action = copy["next_action_needs_context"]
    elif pending:
        next_action = copy["next_action_pending"]

    bullets: List[str] = []
    if scope_bits:
        bullets.append(f"- **Scope:** {' · '.join(scope_bits)}")
    if risk_bits:
        bullets.append(f"- **{copy['risk_label']}:** {' · '.join(risk_bits)}")
    bullets.append(f"- **Next action:** {next_action}")
    return "\n".join(bullets[:3]).strip() or f"- {copy['next_action_default']}"


def build_deterministic_task_fallback_artifact(
    *,
    context: Optional[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    preferred_type: str,
    source_text: str = "",
) -> Dict[str, Any]:
    ctx = context or {}
    copy = _domain_fallback_copy(ctx)
    month_key = str(ctx.get("month_key") or ctx.get("monthKey") or datetime.utcnow().strftime("%Y-%m")).strip()
    operation_raw = str(ctx.get("operation_type") or ctx.get("operationType") or "reporting")
    operation = operation_raw.replace("_", " ").strip().title()
    title = f"{month_key} {operation} {copy['artifact_suffix']}".strip()

    # Derive tasks from context.task_ids when pinned payload is missing.
    if not tasks:
        raw_ids = ctx.get("task_ids") or ctx.get("taskIds") or []
        if isinstance(raw_ids, list):
            tasks = [
                {"id": str(v), "ref": short_ref(str(v), 8), "summary": "", "status": "", "type": ""}
                for v in raw_ids
                if str(v).strip()
            ]

    if preferred_type != "text/html":
        # Plain markdown fallback (still deterministic).
        summary = build_deterministic_task_summary(ctx, tasks)
        lines = [f"## {title}", "", summary]
        if tasks:
            lines.append("")
            lines.append(f"{copy['stack_label']}:")
            for task in tasks[:20]:
                status = _status_key(str(task.get("status") or ""))
                ttype = _type_key(str(task.get("type") or ""))
                summary_label = str(task.get("summary") or "").strip()
                ref = str(task.get("ref") or "").strip() or short_ref(str(task.get("id") or ""), 8)
                if summary_label:
                    label = summary_label
                elif ref:
                    label = f"Task (Ref: {ref})"
                else:
                    label = "Task"
                lines.append(f"- [{status}] {label} ({ttype})")
        notes = (source_text or "").strip()
        if notes and not looks_like_meta_chat(notes):
            notes = redact_uuids(notes)
            lines.append("")
            lines.append("Notes:")
            lines.append(notes)
        return normalize_artifact(
            {
                "identifier": slugify(title),
                "title": title,
                "type": "text/markdown",
                "content": "\n".join(lines).strip() + "\n",
            },
            fallback_title=title,
        )

    # -----------------------------
    # HTML fallback (task-aware)
    # -----------------------------
    statuses = ["failed", "needs_context", "pending", "completed", "unknown"]
    status_colors = {
        "failed": "#ef4444",
        "needs_context": "#f59e0b",
        "pending": "#3b82f6",
        "completed": "#22c55e",
        "unknown": "#94a3b8",
    }

    status_counts: Dict[str, int] = {k: 0 for k in statuses}
    type_counts: Dict[str, int] = {}
    for task in tasks:
        sk = _status_key(str(task.get("status") or ""))
        if sk not in status_counts:
            sk = "unknown"
        status_counts[sk] += 1
        tk = _type_key(str(task.get("type") or ""))
        type_counts[tk] = type_counts.get(tk, 0) + 1

    total = max(1, sum(status_counts.values()))

    def _severity(status: str) -> int:
        if status == "failed":
            return 0
        if status in {"needs_context", "blocked"}:
            return 1
        if status == "pending":
            return 2
        if status == "completed":
            return 9
        return 5

    def _priority_key(task: Dict[str, Any]) -> Tuple[int, float, float, str]:
        sk = _status_key(str(task.get("status") or ""))
        severity = _severity(sk)
        amount = _to_float(task.get("amount"), default=0.0)
        conf = _to_float(task.get("confidence"), default=0.6)
        label = str(task.get("summary") or task.get("ref") or task.get("id") or "")
        return (severity, -amount, conf, label)

    ranked = sorted(tasks, key=_priority_key)
    top_n = ranked[: min(25, len(ranked))]

    def _escape(text: Any) -> str:
        return (
            str(text or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#x27;")
        )

    # Optional notes from source_text, but avoid meta.
    notes = (source_text or "").strip()
    if looks_like_meta_chat(notes):
        notes = ""
    notes = redact_uuids(notes)

    # Build status bar segments.
    segments: List[str] = []
    legend: List[str] = []
    for sk in statuses:
        count = status_counts.get(sk, 0)
        if count <= 0:
            continue
        pct = (count / total) * 100.0
        segments.append(
            f'<div style="height:10px;width:{pct:.2f}%;background:{status_colors[sk]};'
            'transform-origin:left;animation:csGrow 650ms ease-out both"></div>'
        )
        legend.append(
            "<div style=\"display:flex;align-items:center;gap:8px;font-size:12px;color:#334155\">"
            f"<span style=\"width:10px;height:10px;border-radius:999px;background:{status_colors[sk]}\"></span>"
            f"<span style=\"text-transform:capitalize\">{_escape(sk.replace('_', ' '))}</span>"
            f"<span style=\"color:#64748b\">{count}</span>"
            "</div>"
        )

    # Summary cards.
    failed = status_counts.get("failed", 0)
    needs_ctx = status_counts.get("needs_context", 0)
    pending = status_counts.get("pending", 0)

    # Next actions.
    actions: List[str] = []
    item_noun = str(copy.get("item_noun") or "tasks")
    if failed:
        actions.append(f"Triage {failed} failed {item_noun} first (blocking / high risk).")
    if needs_ctx:
        actions.append(f"Resolve missing context for {needs_ctx} {item_noun} to unblock progress.")
    if pending and not failed:
        actions.append(f"Review {pending} pending {item_noun} in priority order.")
    if not actions:
        actions.append(copy["next_action_default"])

    rows = []
    for i, task in enumerate(top_n, start=1):
        status = _status_key(str(task.get("status") or ""))
        ttype = _type_key(str(task.get("type") or ""))
        amount = _format_money(task.get("amount"), task.get("currency"))
        conf_raw = task.get("confidence")
        conf = _to_float(conf_raw, default=0.0)
        conf_label = "-" if conf_raw in (None, "") else f"{conf * 100:.0f}%"
        summary_label = str(task.get("summary") or "").strip()
        ref = str(task.get("ref") or "").strip() or short_ref(str(task.get("id") or ""), 8)
        if summary_label:
            label = summary_label
            show_ref_line = False
        else:
            label = "Task"
            show_ref_line = bool(ref)
        rows.append(
            "<tr>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#0f172a\">"
            + str(i)
            + "</td>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#0f172a\">"
            f"{_escape(label)}"
            + (
                f"<div style=\"margin-top:4px;font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,monospace;"
                f"font-size:11px;color:#64748b\">Ref: {_escape(ref)}</div>"
                if show_ref_line
                else ""
            )
            + "</td>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#334155;text-transform:capitalize\">"
            f"{_escape(status.replace('_', ' '))}"
            "</td>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#334155\">"
            f"{_escape(ttype)}"
            "</td>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#334155;text-align:right\">"
            f"{_escape(amount)}"
            "</td>"
            "<td style=\"padding:10px 12px;border-top:1px solid #e2e8f0;color:#334155;text-align:right\">"
            f"{_escape(conf_label)}"
            "</td>"
            "</tr>"
        )

    parts: List[str] = []
    parts.append(
        '<section style="font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;'
        'color:#0f172a;line-height:1.5">'
    )
    parts.append(
        "<style>"
        "@keyframes csGrow{from{transform:scaleX(0)}to{transform:scaleX(1)}}"
        "@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}"
        "</style>"
    )
    parts.append(
        '<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;margin-bottom:14px">'
        "<div>"
        f'<h1 style="margin:0 0 4px;font-size:22px">{_escape(title)}</h1>'
        f'<div style="font-size:12px;color:#64748b">{_escape(month_key)} · {_escape(operation)}</div>'
        "</div>"
        '<div style="font-size:11px;color:#64748b;text-align:right">Deterministic fallback artifact</div>'
        "</div>"
    )
    parts.append(
        '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:14px">'
        '<div style="padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        '<div style="font-size:11px;color:#64748b">Total tasks</div>'
        f'<div style="margin-top:6px;font-size:20px;font-weight:700">{len(tasks)}</div>'
        '<div style="margin-top:10px;height:8px;border-radius:999px;background:#f1f5f9;overflow:hidden">'
        '<div style="height:8px;width:100%;background:#c9a07a"></div>'
        "</div>"
        "</div>"
        '<div style="padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        f'<div style="font-size:11px;color:#64748b">{_escape(copy["risk_label"])}</div>'
        f'<div style="margin-top:6px;font-size:14px;font-weight:700">{failed} failed · {needs_ctx} needs context</div>'
        '<div style="margin-top:10px;height:8px;border-radius:999px;background:#f1f5f9;overflow:hidden">'
        f'<div style="height:8px;width:{min(100.0, ((failed + needs_ctx) / max(1, len(tasks))) * 100.0):.2f}%;background:#ffb700"></div>'
        "</div>"
        "</div>"
        '<div style="padding:12px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        '<div style="font-size:11px;color:#64748b">Next action</div>'
        f'<div style="margin-top:6px;font-size:14px;font-weight:700">{_escape(actions[0])}</div>'
        f'<div style="margin-top:10px;font-size:12px;color:#64748b">{_escape(copy["stack_subtext"])}</div>'
        "</div>"
        "</div>"
    )
    parts.append(
        '<div style="padding:14px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        '<h2 style="margin:0 0 10px;font-size:14px">Status distribution</h2>'
        '<div style="height:10px;border-radius:999px;background:#f1f5f9;overflow:hidden;display:flex">'
        + "".join(segments)
        + "</div>"
        '<div style="display:flex;flex-wrap:wrap;gap:14px;margin-top:12px">'
        + "".join(legend)
        + "</div>"
        "</div>"
    )
    parts.append(
        '<div style="margin-top:14px;padding:14px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        '<h2 style="margin:0 0 10px;font-size:14px">Priority stack (top)</h2>'
        '<table style="width:100%;border-collapse:collapse">'
        "<thead><tr>"
        '<th style="text-align:left;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">#</th>'
        '<th style="text-align:left;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">Task</th>'
        '<th style="text-align:left;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">Status</th>'
        '<th style="text-align:left;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">Type</th>'
        '<th style="text-align:right;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">Amount</th>'
        '<th style="text-align:right;padding:8px 12px;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0">Conf</th>'
        "</tr></thead>"
        "<tbody>"
        + (
            "".join(rows)
            if rows
            else '<tr><td colspan="6" style="padding:10px 12px;border-top:1px solid #e2e8f0;color:#64748b">No tasks attached.</td></tr>'
        )
        + "</tbody></table>"
        "</div>"
    )
    parts.append(
        '<div style="margin-top:14px;padding:14px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
        '<h2 style="margin:0 0 10px;font-size:14px">Next actions</h2>'
        "<ul style=\"margin:0;padding-left:18px;color:#334155\">"
        + "".join([f"<li>{_escape(a)}</li>" for a in actions[:6]])
        + "</ul>"
        "</div>"
    )
    if notes:
        parts.append(
            '<div style="margin-top:14px;padding:14px;border:1px solid #e2e8f0;border-radius:14px;background:#ffffff">'
            '<h2 style="margin:0 0 10px;font-size:14px">Notes</h2>'
            f'<p style="margin:0;white-space:pre-wrap;color:#334155">{_escape(notes)}</p>'
            "</div>"
        )
    parts.append("</section>")

    html = "".join(parts)

    return normalize_artifact(
        {
            "identifier": slugify(title),
            "title": title,
            "type": "text/html",
            "content": html,
        },
        fallback_title=title,
    )
