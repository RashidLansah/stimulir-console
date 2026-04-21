"""Notion tool endpoints for chat-driven workflows.

These endpoints are designed to be used by chat UIs (Context Studio, task chat, etc.)
without requiring users to paste Notion URLs/IDs.

Workflow:
1) /destinations/search -> user picks a page/database by name
2) /actions/propose -> LLM returns a structured proposal (no side effects)
3) /actions/execute -> execute after explicit confirmation

Token source of truth: EngineeringIntegrationConfig(provider="notion_mcp") scoped to
business_profile_id + owner_user_id.
"""

from __future__ import annotations

import json
import logging
import re
import html
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.notion_mcp import NotionMCPClient
from app.services.growth_llm import get_growth_llm
from app.api.v1.business_settings import is_business_ai_feature_accessible

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/notion", tags=["notion"])
FEATURE_ARTIFACT_PUBLISH_NOTION = "artifact_publish_notion"


Domain = Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]
NotionObject = Literal["page", "database"]


class NotionTarget(BaseModel):
    id: str
    object: NotionObject
    title: Optional[str] = None
    url: Optional[str] = None
    parent_kind: Optional[str] = None
    parent_id: Optional[str] = None


class CapabilitiesOut(BaseModel):
    connected: bool
    enabled: bool
    has_token: bool
    defaults_by_domain: Dict[str, NotionTarget] = Field(default_factory=dict)


class DestinationSearchIn(BaseModel):
    business_profile_id: UUID
    # Allow empty query to return a default set of results (recently edited items)
    # so users can "browse" without knowing exact names.
    query: str = Field(default="", max_length=200)
    filter: Optional[NotionObject] = None


class DestinationSearchOut(BaseModel):
    results: List[NotionTarget]


class SetDefaultIn(BaseModel):
    business_profile_id: UUID
    domain: Domain
    target: NotionTarget


class SetDefaultOut(BaseModel):
    success: bool
    defaults_by_domain: Dict[str, NotionTarget] = Field(default_factory=dict)


class ActionProposal(BaseModel):
    action_type: str
    title: str
    description: str
    payload: Dict[str, Any]
    confidence: float = 0.7
    reasoning: str = ""


class ProposeIn(BaseModel):
    business_profile_id: UUID
    domain: Domain
    instruction: str = Field(..., min_length=1, max_length=4000)
    target: Optional[NotionTarget] = None
    context: Optional[Dict[str, Any]] = None


class ProposeOut(BaseModel):
    success: bool
    requires_target: bool = False
    suggested_query: Optional[str] = None
    proposal: Optional[ActionProposal] = None
    error: Optional[str] = None
    model: Optional[str] = None


class ExecuteIn(BaseModel):
    business_profile_id: UUID
    confirmed: bool
    proposal: ActionProposal


class ExecuteOut(BaseModel):
    success: bool
    message: Optional[str] = None
    urls: List[str] = Field(default_factory=list)
    ids: List[str] = Field(default_factory=list)
    error: Optional[str] = None


class PublishArtifactIn(BaseModel):
    business_profile_id: UUID
    domain: Domain
    artifact_title: str = Field(default="Generated artifact", min_length=1, max_length=2000)
    artifact_type: str = Field(default="text/markdown", max_length=120)
    artifact_content: str = Field(default="", max_length=120000)
    artifact_rendered_html: Optional[str] = Field(default=None, max_length=300000)
    artifact_rendered_text: Optional[str] = Field(default=None, max_length=120000)


class PublishArtifactOut(BaseModel):
    success: bool
    message: Optional[str] = None
    url: Optional[str] = None
    id: Optional[str] = None
    error: Optional[str] = None


def _extract_title(item: Dict[str, Any]) -> str:
    """Best-effort title extraction for Notion search results."""
    obj = str(item.get("object") or "")
    if obj == "database":
        title_parts = item.get("title")
        if isinstance(title_parts, list):
            out = "".join(str(p.get("plain_text") or "") for p in title_parts if isinstance(p, dict))
            return out.strip()
    if obj == "page":
        props = item.get("properties")
        if isinstance(props, dict):
            for _, prop in props.items():
                if not isinstance(prop, dict):
                    continue
                if prop.get("type") != "title":
                    continue
                title_val = prop.get("title")
                if isinstance(title_val, list):
                    out = "".join(str(p.get("plain_text") or "") for p in title_val if isinstance(p, dict))
                    if out.strip():
                        return out.strip()
    # Fallback
    return (str(item.get("id") or "")[:8] or "Untitled").strip()


def _extract_parent_meta(item: Dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    parent = item.get("parent")
    if not isinstance(parent, dict):
        return None, None

    parent_type = str(parent.get("type") or "").strip().lower()
    if parent_type == "workspace" or bool(parent.get("workspace")):
        return "workspace", None

    page_id = str(parent.get("page_id") or "").strip()
    if not page_id and parent_type == "page_id":
        page_id = str(parent.get("id") or "").strip()
    if page_id:
        return "page", page_id

    database_id = str(parent.get("database_id") or "").strip()
    if not database_id and parent_type == "database_id":
        database_id = str(parent.get("id") or "").strip()
    if database_id:
        return "database", database_id

    block_id = str(parent.get("block_id") or "").strip()
    if not block_id and parent_type == "block_id":
        block_id = str(parent.get("id") or "").strip()
    if block_id:
        return "block", block_id

    return None, None


def _normalize_destination_query(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(
        r"(?i)\b(teamspace|workspace|page|pages|database|databases|notion)\b",
        " ",
        raw,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _dedupe_notion_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "").strip()
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        out.append(item)
    return out


def _get_defaults_by_domain(cfg: EngineeringIntegrationConfig) -> Dict[str, NotionTarget]:
    config = cfg.config if isinstance(cfg.config, dict) else {}
    raw = config.get("notion_defaults")
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, NotionTarget] = {}
    for domain, target in raw.items():
        if domain not in ("finance_ops", "growth_ops", "engineering_ops", "legal_ops"):
            continue
        if not isinstance(target, dict):
            continue
        try:
            out[domain] = NotionTarget(**target)
        except Exception:
            continue
    return out


async def _get_notion_integration(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    owner_user_id: UUID,
) -> Optional[EngineeringIntegrationConfig]:
    result = await db.execute(
        select(EngineeringIntegrationConfig).where(
            EngineeringIntegrationConfig.business_profile_id == business_profile_id,
            EngineeringIntegrationConfig.provider == "notion_mcp",
            EngineeringIntegrationConfig.owner_user_id == owner_user_id,
        )
    )
    return result.scalar_one_or_none()


def _current_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


def _decrypted_token(cfg: EngineeringIntegrationConfig) -> str:
    if not has_configured_key():
        raise ValueError("INTEGRATION_ENCRYPTION_KEY is not configured")
    if not cfg.token_encrypted:
        raise ValueError("Notion token not configured")
    return decrypt_secret(cfg.token_encrypted)


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


@router.get("/capabilities", response_model=CapabilitiesOut)
async def notion_capabilities(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="notion capabilities",
    )
    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg:
        return CapabilitiesOut(connected=False, enabled=False, has_token=False, defaults_by_domain={})
    defaults = _get_defaults_by_domain(cfg)
    return CapabilitiesOut(
        connected=bool(cfg.enabled and cfg.token_encrypted and has_configured_key()),
        enabled=bool(cfg.enabled),
        has_token=bool(cfg.token_encrypted),
        defaults_by_domain=defaults,
    )


@router.post("/destinations/search", response_model=DestinationSearchOut)
async def search_destinations(
    payload: DestinationSearchIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="notion destination search",
    )

    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg or not cfg.enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Notion is not connected")
    try:
        token = _decrypted_token(cfg)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    client = NotionMCPClient(integration_token=token)
    try:
        query_raw = str(payload.query or "").strip()
        query_normalized = _normalize_destination_query(query_raw)
        attempts: List[str] = []
        if query_raw:
            attempts.append(query_raw)
        if query_normalized and query_normalized not in attempts:
            attempts.append(query_normalized)
        if query_raw:
            attempts.append("")
        if not attempts:
            attempts.append("")

        raw: List[Dict[str, Any]] = []
        for attempt in attempts:
            batch = await client.search(attempt, filter_type=payload.filter)
            if batch:
                raw = batch
                break
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    raw = _dedupe_notion_items(raw)

    results: List[NotionTarget] = []
    for item in raw[:20]:
        if not isinstance(item, dict):
            continue
        obj = str(item.get("object") or "")
        if obj not in ("page", "database"):
            continue
        parent_kind, parent_id = _extract_parent_meta(item)
        results.append(
            NotionTarget(
                id=str(item.get("id") or ""),
                object=obj,  # type: ignore[arg-type]
                title=_extract_title(item),
                url=str(item.get("url") or "") or None,
                parent_kind=parent_kind,
                parent_id=parent_id,
            )
        )

    return DestinationSearchOut(results=results)


@router.put("/destinations/default", response_model=SetDefaultOut)
async def set_default_destination(
    payload: SetDefaultIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="notion default destination update",
    )

    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Notion integration not configured")

    # Use fresh dict objects so SQLAlchemy reliably detects JSON updates.
    config = dict(cfg.config) if isinstance(cfg.config, dict) else {}
    defaults_raw = config.get("notion_defaults")
    defaults = dict(defaults_raw) if isinstance(defaults_raw, dict) else {}
    defaults[payload.domain] = payload.target.model_dump(exclude_none=True)
    config["notion_defaults"] = defaults
    cfg.config = config
    flag_modified(cfg, "config")
    await db.commit()
    await db.refresh(cfg)
    return SetDefaultOut(success=True, defaults_by_domain=_get_defaults_by_domain(cfg))


def _normalize_instruction(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _suggest_query(instruction: str) -> str:
    # Keep it short and name-like; strip common verbs.
    q = instruction
    q = re.sub(r"(?i)\b(create|make|draft|write|update|append|add|put|publish)\b", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q[:80] or instruction[:80]


@router.post("/actions/propose", response_model=ProposeOut)
async def propose_action(
    payload: ProposeIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="notion action proposal",
    )

    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg or not cfg.enabled:
        return ProposeOut(success=False, error="Notion is not connected")

    instruction = _normalize_instruction(payload.instruction)
    if not instruction:
        return ProposeOut(success=False, error="Missing instruction")

    defaults = _get_defaults_by_domain(cfg)
    target = payload.target or defaults.get(payload.domain)
    if not target:
        return ProposeOut(success=True, requires_target=True, suggested_query=_suggest_query(instruction))

    llm = get_growth_llm()
    if not llm.is_configured():
        return ProposeOut(success=False, error="LLM is not configured")

    # LLM outputs a single JSON object (ActionProposal shape).
    system_prompt = """You are an assistant that proposes Notion actions for a connected workspace.

Return STRICT JSON only (no markdown fences). The JSON must match:
{
  \"action_type\": \"notion_create_page\" | \"notion_append_blocks\" | \"notion_update_page\" | \"notion_add_database_item\",
  \"title\": string,
  \"description\": string,
  \"payload\": {
    \"target\": { \"id\": string, \"object\": \"page\"|\"database\" },
    \"page_title\"?: string,
    \"content_markdown\"?: string,
    \"properties\"?: object
  },
  \"confidence\": number,
  \"reasoning\": string
}

Rules:
- Use the provided target exactly (do not invent IDs).
- If target.object is "page", you may create a child page under it or append blocks to it.
- If target.object is "database", use notion_add_database_item.
- Keep content concise; avoid huge payloads.
- If the user asks for a write, choose the minimal write action.
"""

    prompt = {
        "instruction": instruction,
        "domain": payload.domain,
        "target": target.model_dump(exclude_none=True),
        "context": payload.context or {},
    }
    resp = await llm.generate(
        prompt=json.dumps(prompt),
        system_prompt=system_prompt,
        temperature=0.2,
        max_tokens=900,
        response_format="json",
    )
    if not resp.get("success"):
        return ProposeOut(success=False, error=str(resp.get("message") or resp.get("error") or "LLM error"))

    content = resp.get("content")
    model = resp.get("model")
    if not isinstance(content, (dict, list, str)):
        return ProposeOut(success=False, error="Malformed LLM response", model=model)

    parsed: Any = content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except Exception:
            return ProposeOut(success=False, error="Failed to parse proposal JSON", model=model)
    if not isinstance(parsed, dict):
        return ProposeOut(success=False, error="Proposal must be a JSON object", model=model)

    # Enforce target.
    payload_obj = parsed.get("payload") if isinstance(parsed.get("payload"), dict) else {}
    payload_obj["target"] = {"id": target.id, "object": target.object}
    parsed["payload"] = payload_obj

    try:
        proposal = ActionProposal(
            action_type=str(parsed.get("action_type") or ""),
            title=str(parsed.get("title") or "Proposed Notion change").strip() or "Proposed Notion change",
            description=str(parsed.get("description") or "").strip(),
            payload=payload_obj,
            confidence=float(parsed.get("confidence") or 0.7),
            reasoning=str(parsed.get("reasoning") or "").strip(),
        )
    except Exception as exc:
        logger.warning("Failed to coerce notion proposal: %s", exc)
        return ProposeOut(success=False, error="Invalid proposal shape", model=model)

    return ProposeOut(success=True, requires_target=False, proposal=proposal, model=model)


def _rt(text: str, *, limit: int = 2000) -> List[Dict[str, Any]]:
    value = str(text or "").strip()
    if not value:
        return []
    return [{"type": "text", "text": {"content": value[:limit]}}]


def _split_markdown_table_row(raw: str) -> List[str]:
    line = str(raw or "").strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def _is_markdown_table_separator(raw: str) -> bool:
    cells = _split_markdown_table_row(raw)
    if len(cells) < 2:
        return False
    return all(bool(re.fullmatch(r":?-{3,}:?", cell.replace(" ", ""))) for cell in cells)


def _table_block_from_rows(rows: List[List[str]], has_column_header: bool) -> Optional[Dict[str, Any]]:
    normalized_rows = [row for row in rows if any(str(cell).strip() for cell in row)]
    if not normalized_rows:
        return None

    width = max(len(row) for row in normalized_rows)
    if width <= 0:
        return None

    notion_rows: List[Dict[str, Any]] = []
    for row in normalized_rows[:80]:
        padded = list(row[:width]) + [""] * max(0, width - len(row))
        notion_rows.append(
            {
                "object": "block",
                "type": "table_row",
                "table_row": {
                    "cells": [_rt(cell, limit=1800) for cell in padded],
                },
            }
        )

    return {
        "object": "block",
        "type": "table",
        "table": {
            "table_width": width,
            "has_column_header": bool(has_column_header),
            "has_row_header": False,
            "children": notion_rows,
        },
    }


def _html_fragment_to_text(fragment: str) -> str:
    text = re.sub(r"<\s*br\s*/?>", "\n", str(fragment or ""), flags=re.IGNORECASE)
    text = re.sub(
        r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote|table|thead|tbody|tfoot|ul|ol)\s*>",
        "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    out: List[str] = []
    pending_blank = False
    for line in lines:
        if line:
            if pending_blank and out:
                out.append("")
            out.append(line)
            pending_blank = False
        elif out:
            pending_blank = True
    return "\n".join(out).strip()


def _rendered_html_to_markdownish(rendered_html: str) -> str:
    source = str(rendered_html or "").strip()
    if not source:
        return ""

    table_pattern = re.compile(r"<table\b[^>]*>[\s\S]*?</table>", flags=re.IGNORECASE)

    def _table_to_markdown(match: re.Match[str]) -> str:
        table_html = match.group(0)
        row_matches = re.findall(r"<tr\b[^>]*>([\s\S]*?)</tr>", table_html, flags=re.IGNORECASE)
        rows: List[List[str]] = []
        for row_html in row_matches:
            cells = re.findall(r"<t[hd]\b[^>]*>([\s\S]*?)</t[hd]>", row_html, flags=re.IGNORECASE)
            parsed = [_html_fragment_to_text(cell) for cell in cells]
            if parsed:
                rows.append(parsed)
        if not rows:
            return "\n\n"
        col_count = max(len(row) for row in rows)
        lines = [
            "| " + " | ".join((rows[0] + [""] * max(0, col_count - len(rows[0])))[:col_count]) + " |",
            "| " + " | ".join(["---"] * col_count) + " |",
        ]
        for row in rows[1:]:
            padded = (row + [""] * max(0, col_count - len(row)))[:col_count]
            lines.append("| " + " | ".join(padded) + " |")
        return "\n\n" + "\n".join(lines) + "\n\n"

    with_tables = table_pattern.sub(_table_to_markdown, source)
    with_headings = re.sub(
        r"<h([1-6])\b[^>]*>([\s\S]*?)</h\1>",
        lambda m: f"\n\n{'#' * int(m.group(1))} {_html_fragment_to_text(m.group(2))}\n\n",
        with_tables,
        flags=re.IGNORECASE,
    )
    with_lists = re.sub(
        r"<li\b[^>]*>([\s\S]*?)</li>",
        lambda m: f"\n- {_html_fragment_to_text(m.group(1))}\n",
        with_headings,
        flags=re.IGNORECASE,
    )
    return _html_fragment_to_text(with_lists)


def _blocks_from_markdown(markdown: str) -> List[Dict[str, Any]]:
    text = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    blocks: List[Dict[str, Any]] = []
    lines = text.split("\n")
    i = 0
    para_lines: List[str] = []

    def flush_paragraph() -> None:
        nonlocal para_lines
        if not para_lines:
            return
        paragraph = " ".join(part.strip() for part in para_lines if part.strip()).strip()
        para_lines = []
        if not paragraph:
            return
        blocks.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": _rt(paragraph)},
            }
        )

    while i < len(lines):
        raw = lines[i]
        line = raw.strip()

        if not line:
            flush_paragraph()
            i += 1
            continue

        fence_match = re.match(r"^```([A-Za-z0-9_+-]*)\s*$", line)
        if fence_match:
            flush_paragraph()
            language = fence_match.group(1).strip().lower() or "plain text"
            i += 1
            code_lines: List[str] = []
            while i < len(lines) and not re.match(r"^```\s*$", lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            code_text = "\n".join(code_lines).strip()
            if code_text:
                blocks.append(
                    {
                        "object": "block",
                        "type": "code",
                        "code": {
                            "rich_text": _rt(code_text),
                            "language": language,
                        },
                    }
                )
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading_match:
            flush_paragraph()
            depth = len(heading_match.group(1))
            heading_text = heading_match.group(2).strip()
            if heading_text:
                heading_type = "heading_1" if depth == 1 else "heading_2" if depth == 2 else "heading_3"
                blocks.append(
                    {
                        "object": "block",
                        "type": heading_type,
                        heading_type: {"rich_text": _rt(heading_text)},
                    }
                )
            i += 1
            continue

        if "|" in line and i + 1 < len(lines) and _is_markdown_table_separator(lines[i + 1]):
            flush_paragraph()
            rows: List[List[str]] = [_split_markdown_table_row(line)]
            i += 2
            while i < len(lines):
                candidate = lines[i].strip()
                if not candidate or "|" not in candidate:
                    break
                if _is_markdown_table_separator(candidate):
                    i += 1
                    continue
                rows.append(_split_markdown_table_row(candidate))
                i += 1
            table_block = _table_block_from_rows(rows, has_column_header=True)
            if table_block:
                blocks.append(table_block)
            continue

        bullet_match = re.match(r"^[-*+]\s+(.*)$", line)
        if bullet_match:
            flush_paragraph()
            blocks.append(
                {
                    "object": "block",
                    "type": "bulleted_list_item",
                    "bulleted_list_item": {"rich_text": _rt(bullet_match.group(1).strip())},
                }
            )
            i += 1
            continue

        numbered_match = re.match(r"^\d+\.\s+(.*)$", line)
        if numbered_match:
            flush_paragraph()
            blocks.append(
                {
                    "object": "block",
                    "type": "numbered_list_item",
                    "numbered_list_item": {"rich_text": _rt(numbered_match.group(1).strip())},
                }
            )
            i += 1
            continue

        para_lines.append(raw)
        i += 1

    flush_paragraph()
    return blocks[:100]


def _artifact_content_to_markdown(
    artifact_type: str,
    artifact_content: str,
    artifact_rendered_html: Optional[str] = None,
    artifact_rendered_text: Optional[str] = None,
) -> str:
    normalized = (artifact_type or "").strip().lower()
    content = (artifact_content or "").strip()
    if normalized == "text/markdown" and content:
        # Preserve markdown semantics (tables/lists/headings) when available.
        return content[:12000]

    rendered_text = (artifact_rendered_text or "").strip()
    if rendered_text:
        return rendered_text[:12000]

    rendered_html = (artifact_rendered_html or "").strip()
    if rendered_html:
        text = re.sub(r"<\s*br\s*/?>", "\n", rendered_html, flags=re.IGNORECASE)
        text = re.sub(
            r"</\s*(p|div|section|article|li|tr|h[1-6]|pre|blockquote|table|thead|tbody|tfoot|ul|ol)\s*>",
            "\n",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        normalized_lines: list[str] = []
        empty_pending = False
        for line in text.splitlines():
            cleaned = re.sub(r"[ \t]+", " ", line).strip()
            if cleaned:
                if empty_pending and normalized_lines:
                    normalized_lines.append("")
                normalized_lines.append(cleaned)
                empty_pending = False
            elif normalized_lines:
                empty_pending = True
        text = "\n".join(normalized_lines).strip()
        if text:
            return text[:12000]

    if not content:
        return ""
    if normalized == "text/html":
        text = re.sub(r"<[^>]+>", " ", content)
        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:12000]
    if normalized == "application/vnd.ant.mermaid":
        return f"```mermaid\n{content}\n```"
    if normalized == "application/vnd.ant.react":
        return f"```tsx\n{content}\n```"
    return content[:12000]


def _coerce_properties_for_database(db_schema: Dict[str, Any], raw: Any) -> Dict[str, Any]:
    if not isinstance(db_schema, dict):
        return {}
    if not isinstance(raw, dict):
        return {}

    props: Dict[str, Any] = {}
    schema_props = db_schema.get("properties")
    if not isinstance(schema_props, dict):
        return {}

    for name, value in raw.items():
        if name not in schema_props:
            continue
        spec = schema_props.get(name)
        if not isinstance(spec, dict):
            continue
        typ = spec.get("type")
        if typ == "select" and isinstance(value, str) and value.strip():
            props[name] = {"select": {"name": value.strip()[:100]}}
        elif typ == "multi_select":
            values = value if isinstance(value, list) else [value]
            names = [str(v).strip()[:100] for v in values if str(v).strip()]
            props[name] = {"multi_select": [{"name": n} for n in names[:10]]}
        elif typ == "number":
            try:
                props[name] = {"number": float(value)}
            except Exception:
                continue
        elif typ in {"url", "email"} and isinstance(value, str) and value.strip():
            props[name] = {typ: value.strip()[:2000]}
        elif typ == "checkbox":
            props[name] = {"checkbox": bool(value)}
        elif typ in {"rich_text", "title"} and isinstance(value, str) and value.strip():
            key = "rich_text" if typ == "rich_text" else "title"
            props[name] = {key: [{"text": {"content": value.strip()[:2000]}}]}
        else:
            # Skip types we can't safely coerce.
            continue
    return props


@router.post("/actions/execute", response_model=ExecuteOut)
async def execute_action(
    payload: ExecuteIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="notion action execution",
    )
    if not payload.confirmed:
        return ExecuteOut(success=False, error="Confirmation required")

    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg or not cfg.enabled:
        return ExecuteOut(success=False, error="Notion is not connected")
    try:
        token = _decrypted_token(cfg)
    except Exception as exc:
        return ExecuteOut(success=False, error=str(exc))

    client = NotionMCPClient(integration_token=token)
    action_type = (payload.proposal.action_type or "").strip()
    p = payload.proposal.payload or {}
    target = p.get("target") if isinstance(p.get("target"), dict) else {}
    target_id = str(target.get("id") or "").strip()
    target_obj = str(target.get("object") or "").strip()
    if not target_id or target_obj not in {"page", "database"}:
        return ExecuteOut(success=False, error="Missing/invalid target")

    urls: List[str] = []
    ids: List[str] = []

    try:
        if action_type == "notion_create_page":
            if target_obj != "page":
                raise ValueError("notion_create_page requires a page target")
            page_title = str(p.get("page_title") or "New page").strip() or "New page"
            children = _blocks_from_markdown(str(p.get("content_markdown") or ""))
            created = await client.create_page(parent_id=target_id, title=page_title[:2000], children=children)
            if isinstance(created, dict):
                if created.get("url"):
                    urls.append(str(created.get("url")))
                if created.get("id"):
                    ids.append(str(created.get("id")))
            return ExecuteOut(success=True, message=f"Created Notion page: {page_title}", urls=urls, ids=ids)

        if action_type in {"notion_append_blocks", "notion_update_page"}:
            if target_obj != "page":
                raise ValueError(f"{action_type} requires a page target")
            children = _blocks_from_markdown(str(p.get("content_markdown") or ""))
            raw_props = p.get("properties")
            props = raw_props if isinstance(raw_props, dict) else None
            updated = await client.update_page(page_id=target_id, properties=props, children=children)
            if isinstance(updated, dict):
                if updated.get("url"):
                    urls.append(str(updated.get("url")))
                if updated.get("id"):
                    ids.append(str(updated.get("id")))
            return ExecuteOut(success=True, message="Updated Notion page", urls=urls, ids=ids)

        if action_type == "notion_add_database_item":
            if target_obj != "database":
                raise ValueError("notion_add_database_item requires a database target")
            db_obj = await client.get_database(target_id)
            schema_props = db_obj.get("properties") if isinstance(db_obj, dict) else None
            title_key = None
            if isinstance(schema_props, dict):
                for key, spec in schema_props.items():
                    if isinstance(spec, dict) and spec.get("type") == "title":
                        title_key = key
                        break
            if not title_key:
                raise ValueError("Database title property not found")

            item_title = str(p.get("page_title") or p.get("item_title") or "New item").strip() or "New item"
            properties: Dict[str, Any] = {
                title_key: {"title": [{"text": {"content": item_title[:2000]}}]},
            }
            extra = _coerce_properties_for_database(db_obj, p.get("properties"))
            # Avoid overriding title.
            extra.pop(title_key, None)
            properties.update(extra)
            children = _blocks_from_markdown(str(p.get("content_markdown") or ""))
            created = await client.add_database_item(database_id=target_id, properties=properties, children=children)
            if isinstance(created, dict):
                if created.get("url"):
                    urls.append(str(created.get("url")))
                if created.get("id"):
                    ids.append(str(created.get("id")))
            return ExecuteOut(success=True, message=f"Created Notion database item: {item_title}", urls=urls, ids=ids)

        raise ValueError(f"Unsupported action_type: {action_type}")
    except Exception as exc:
        logger.warning("Notion execute failed: %s", exc)
        return ExecuteOut(success=False, error=str(exc))


@router.post("/artifacts/publish", response_model=PublishArtifactOut)
async def publish_artifact(
    payload: PublishArtifactIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Deterministically publish a chat artifact to the configured Notion destination."""
    owner_user_id = _current_user_uuid(current_user)
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="notion artifact publish",
    )
    can_publish_notion = await is_business_ai_feature_accessible(
        db,
        resolved_business_profile_id,
        current_user,
        FEATURE_ARTIFACT_PUBLISH_NOTION,
    )
    if not can_publish_notion:
        return PublishArtifactOut(
            success=False,
            error="Artifact publish to Notion is disabled for this workspace",
        )

    cfg = await _get_notion_integration(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=owner_user_id,
    )
    if not cfg or not cfg.enabled:
        return PublishArtifactOut(success=False, error="Notion is not connected")

    defaults = _get_defaults_by_domain(cfg)
    target = defaults.get(payload.domain)
    if not target:
        return PublishArtifactOut(
            success=False,
            error=f"No default Notion destination configured for {payload.domain}. Use @notion to set one first.",
        )

    try:
        token = _decrypted_token(cfg)
    except Exception as exc:
        return PublishArtifactOut(success=False, error=str(exc))

    client = NotionMCPClient(integration_token=token)
    page_title = (payload.artifact_title or "Generated artifact").strip()[:2000] or "Generated artifact"
    rendered_markdown = _rendered_html_to_markdownish(payload.artifact_rendered_html or "")
    body_markdown = rendered_markdown or _artifact_content_to_markdown(
        payload.artifact_type,
        payload.artifact_content,
        artifact_rendered_html=payload.artifact_rendered_html,
        artifact_rendered_text=payload.artifact_rendered_text,
    )
    children = _blocks_from_markdown(body_markdown)

    try:
        if target.object == "page":
            created = await client.create_page(parent_id=target.id, title=page_title, children=children)
            return PublishArtifactOut(
                success=True,
                message=f"Published to Notion page target: {page_title}",
                url=str(created.get("url") or "") or None,
                id=str(created.get("id") or "") or None,
            )

        if target.object == "database":
            db_obj = await client.get_database(target.id)
            schema_props = db_obj.get("properties") if isinstance(db_obj, dict) else None
            title_key: Optional[str] = None
            if isinstance(schema_props, dict):
                for key, spec in schema_props.items():
                    if isinstance(spec, dict) and spec.get("type") == "title":
                        title_key = key
                        break
            if not title_key:
                raise ValueError("Database title property not found")

            properties: Dict[str, Any] = {
                title_key: {"title": [{"text": {"content": page_title}}]},
            }
            created = await client.add_database_item(database_id=target.id, properties=properties, children=children)
            return PublishArtifactOut(
                success=True,
                message=f"Published to Notion database: {page_title}",
                url=str(created.get("url") or "") or None,
                id=str(created.get("id") or "") or None,
            )

        return PublishArtifactOut(success=False, error="Unsupported Notion target type")
    except Exception as exc:
        logger.warning("Notion artifact publish failed: %s", exc)
        return PublishArtifactOut(success=False, error=str(exc))
