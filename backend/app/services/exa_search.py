"""Exa search integration for Growth radar web/people/company discovery."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

EXA_SEARCH_URL = "https://api.exa.ai/search"


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(str(v).strip() for v in value if v is not None).strip()
    return str(value).strip()


def _extract_text(result: Dict[str, Any], max_chars: int = 8000) -> str:
    for key in ("text", "content", "summary"):
        text = _as_text(result.get(key))
        if text:
            return text[:max_chars]

    highlights = result.get("highlights")
    if isinstance(highlights, list):
        joined = " ".join(_as_text(item) for item in highlights if item)
        if joined:
            return joined[:max_chars]

    contents = result.get("contents")
    if isinstance(contents, list):
        chunks: List[str] = []
        for item in contents:
            if isinstance(item, dict):
                text = _as_text(item.get("text") or item.get("snippet"))
            else:
                text = _as_text(item)
            if text:
                chunks.append(text)
        if chunks:
            return " ".join(chunks)[:max_chars]

    return ""


def _normalize_timestamp(value: Any) -> Optional[str]:
    raw = _as_text(value)
    if not raw:
        return None

    try:
        normalized = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        return dt.isoformat()
    except Exception:
        return None


def _build_source_id(result: Dict[str, Any], source: str, query: str) -> str:
    candidate = (
        _as_text(result.get("id"))
        or _as_text(result.get("result_id"))
        or _as_text(result.get("url"))
        or _as_text(result.get("title"))
    )
    if candidate:
        return candidate

    seed = f"{source}:{query}:{_as_text(result)}"
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()


async def search_exa(
    query: str,
    *,
    category: Optional[str] = None,
    include_domains: Optional[Iterable[str]] = None,
    exclude_domains: Optional[Iterable[str]] = None,
    num_results: int = 10,
    search_type: str = "auto",
    max_characters: int = 20000,
) -> List[Dict[str, Any]]:
    """
    Execute an Exa /search call and return normalized result rows.

    Raises:
        ValueError: when EXA API key is missing or request params are invalid.
        httpx.HTTPError: for transport/http failures.
    """
    if not settings.EXA_API_KEY:
        raise ValueError("EXA_API_KEY is not configured")

    if include_domains and exclude_domains:
        raise ValueError("include_domains and exclude_domains are mutually exclusive")

    payload: Dict[str, Any] = {
        "query": query,
        "type": search_type,
        "num_results": max(1, min(int(num_results), 25)),
        "contents": {"text": {"max_characters": max(500, int(max_characters))}},
    }
    if category:
        payload["category"] = category

    include_domains_list = [d for d in (include_domains or []) if d]
    if include_domains_list:
        payload["includeDomains"] = include_domains_list

    exclude_domains_list = [d for d in (exclude_domains or []) if d]
    if exclude_domains_list:
        payload["excludeDomains"] = exclude_domains_list

    async with httpx.AsyncClient(timeout=45.0) as client:
        response = await client.post(
            EXA_SEARCH_URL,
            headers={
                "x-api-key": settings.EXA_API_KEY,
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()

    rows = data.get("results", [])
    if not isinstance(rows, list):
        logger.warning("Exa response had non-list results payload: %s", type(rows))
        return []
    return [row for row in rows if isinstance(row, dict)]


def exa_results_to_signal_payloads(
    results: List[Dict[str, Any]],
    *,
    source: str,
    query: str,
) -> List[Dict[str, Any]]:
    """Map Exa result rows into DemandSignal-compatible payload dictionaries."""
    payloads: List[Dict[str, Any]] = []

    for row in results:
        url = _as_text(row.get("url")) or None
        title = _as_text(row.get("title")) or None
        content = _extract_text(row)
        source_id = _build_source_id(row, source=source, query=query)
        published_at = _normalize_timestamp(
            row.get("publishedDate") or row.get("published_date") or row.get("published_at")
        )

        author = (
            _as_text(row.get("author"))
            or _as_text(row.get("creator"))
            or _as_text(row.get("name"))
            or None
        )

        payloads.append(
            {
                "source_id": source_id,
                "source_url": url,
                "title": title or query,
                "content": content,
                "author": author,
                "author_profile_url": url if source in {"linkedin", "people"} else None,
                "captured_at": published_at,
            }
        )

    return payloads
