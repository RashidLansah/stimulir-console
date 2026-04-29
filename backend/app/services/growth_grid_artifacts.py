from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Iterable

GRID_ARTIFACT_TYPE = "application/vnd.stimulir.grid+json"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _slug(value: Any, fallback: str = "growth-signals") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _text(value).lower()).strip("-")
    return slug or fallback


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, tuple):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return _text(value)


def _signal_row(signal: Any, index: int) -> dict[str, Any]:
    signal_id = _text(getattr(signal, "id", "")) or f"row-{index}"
    pain_points = _json_list(getattr(signal, "pain_points", None))
    buying_triggers = _json_list(getattr(signal, "buying_triggers", None))
    return {
        "row_id": signal_id,
        "title": _text(getattr(signal, "title", "")) or _text(getattr(signal, "content", ""))[:120] or "Untitled signal",
        "source": _text(getattr(signal, "source", "")),
        "stage": _text(getattr(signal, "stage", "")),
        "urgency_score": float(getattr(signal, "urgency_score", 0) or 0),
        "sentiment": getattr(signal, "sentiment", None),
        "author": _text(getattr(signal, "author", "")),
        "author_company": _text(getattr(signal, "author_company", "")),
        "author_title": _text(getattr(signal, "author_title", "")),
        "posted_ago": _text(getattr(signal, "posted_ago", "")),
        "pain_points": ", ".join(pain_points),
        "buying_triggers": ", ".join(buying_triggers),
        "score": getattr(signal, "score", None),
        "comments": getattr(signal, "num_comments", None),
        "source_url": _text(getattr(signal, "source_url", "")),
        "created_at": _iso(getattr(signal, "created_at", "")),
    }


def build_growth_signals_grid_artifact(
    signals: Iterable[Any],
    *,
    title: str,
    identifier: str | None = None,
) -> dict[str, str] | None:
    rows = [_signal_row(signal, index) for index, signal in enumerate(list(signals or []), start=1)]
    if not rows:
        return None

    artifact_title = _text(title) or "Growth Signals"
    artifact_id = _text(identifier) or f"growth-signals-{_slug(artifact_title)}"
    content = {
        "type": GRID_ARTIFACT_TYPE,
        "schema_version": "1.0.0",
        "grid_id": artifact_id,
        "title": artifact_title,
        "source": {
            "label": "Growth signals",
            "generated_at": datetime.utcnow().isoformat(),
        },
        "view": {
            "frozen_rows": 1,
            "frozen_columns": 1,
            "density": "comfortable",
            "initial_height": "lg",
        },
        "state": {
            "sort": [{"column": "urgency_score", "direction": "desc"}],
        },
        "capabilities": {
            "sortable": True,
            "filterable": True,
            "copy": True,
            "export": {"csv": True, "xlsx": True, "json": True},
        },
        "model": {
            "kind": "record",
            "columns": [
                {"key": "title", "header": "Signal", "data_type": "string", "width": "xl", "frozen": True},
                {"key": "source", "header": "Source", "data_type": "string", "width": "sm"},
                {"key": "stage", "header": "Stage", "data_type": "string", "width": "sm"},
                {"key": "urgency_score", "header": "Urgency", "data_type": "number", "width": "sm", "align": "right"},
                {"key": "sentiment", "header": "Sentiment", "data_type": "string", "width": "sm"},
                {"key": "author", "header": "Author", "data_type": "string", "width": "md"},
                {"key": "author_company", "header": "Company", "data_type": "string", "width": "md"},
                {"key": "posted_ago", "header": "Posted", "data_type": "string", "width": "sm"},
                {"key": "pain_points", "header": "Pain Points", "data_type": "string", "width": "xl"},
                {"key": "buying_triggers", "header": "Buying Triggers", "data_type": "string", "width": "xl"},
                {"key": "source_url", "header": "Source URL", "data_type": "url", "width": "xl"},
            ],
            "rows": rows,
        },
    }
    serialized = json.dumps(content, separators=(",", ":"), default=str)
    return {
        "id": artifact_id,
        "identifier": artifact_id,
        "title": artifact_title,
        "type": GRID_ARTIFACT_TYPE,
        "content": serialized,
    }


def _company_research_row(company: Any, index: int) -> dict[str, Any]:
    if isinstance(company, dict):
        data = company
    else:
        data = {
            key: getattr(company, key, "")
            for key in (
                "company_name",
                "website",
                "product_description",
                "icp_fit_score",
                "icp_fit_reasoning",
                "industry",
                "target_audience",
                "key_features",
                "employee_estimate",
                "funding_info",
                "headquarters",
                "research_notes",
            )
        }
    key_features = data.get("key_features")
    if isinstance(key_features, list):
        features = ", ".join(_text(item) for item in key_features if _text(item))
    else:
        features = _text(key_features)
    score = data.get("icp_fit_score")
    try:
        normalized_score: int | None = int(float(score))
    except (TypeError, ValueError):
        normalized_score = None
    return {
        "row_id": _text(data.get("row_id")) or f"company-{index}",
        "company_name": _text(data.get("company_name")) or f"Company {index}",
        "website": _text(data.get("website")),
        "icp_fit_score": normalized_score,
        "icp_fit_reasoning": _text(data.get("icp_fit_reasoning")),
        "industry": _text(data.get("industry")),
        "target_audience": _text(data.get("target_audience")),
        "key_features": features,
        "employee_estimate": _text(data.get("employee_estimate")),
        "funding_info": _text(data.get("funding_info")),
        "headquarters": _text(data.get("headquarters")),
        "product_description": _text(data.get("product_description")),
        "research_notes": _text(data.get("research_notes")),
    }


def build_growth_company_research_grid_artifact(
    companies: Iterable[Any],
    *,
    title: str,
    identifier: str | None = None,
) -> dict[str, str] | None:
    rows = [_company_research_row(company, index) for index, company in enumerate(list(companies or []), start=1)]
    if not rows:
        return None

    artifact_title = _text(title) or "Company Research"
    artifact_id = _text(identifier) or f"growth-company-research-{_slug(artifact_title, 'company-research')}"
    content = {
        "type": GRID_ARTIFACT_TYPE,
        "schema_version": "1.0.0",
        "grid_id": artifact_id,
        "title": artifact_title,
        "source": {
            "label": "Growth Research",
            "generated_at": datetime.utcnow().isoformat(),
        },
        "view": {
            "frozen_rows": 1,
            "frozen_columns": 1,
            "density": "comfortable",
            "initial_height": "xl",
        },
        "state": {
            "sort": [{"column": "icp_fit_score", "direction": "desc"}],
        },
        "capabilities": {
            "sortable": True,
            "filterable": True,
            "copy": True,
            "export": {"csv": True, "xlsx": True, "json": True},
        },
        "model": {
            "kind": "record",
            "columns": [
                {"key": "company_name", "header": "Company", "data_type": "string", "width": "lg", "frozen": True},
                {"key": "icp_fit_score", "header": "ICP Fit", "data_type": "number", "width": "sm", "align": "right"},
                {"key": "website", "header": "Website", "data_type": "url", "width": "lg"},
                {"key": "industry", "header": "Industry", "data_type": "string", "width": "md"},
                {"key": "target_audience", "header": "Target Audience", "data_type": "string", "width": "xl"},
                {"key": "key_features", "header": "Key Features", "data_type": "string", "width": "xl"},
                {"key": "employee_estimate", "header": "Employees", "data_type": "string", "width": "sm"},
                {"key": "funding_info", "header": "Funding", "data_type": "string", "width": "md"},
                {"key": "headquarters", "header": "HQ", "data_type": "string", "width": "md"},
                {"key": "icp_fit_reasoning", "header": "Fit Reasoning", "data_type": "string", "width": "xl"},
                {"key": "product_description", "header": "Product", "data_type": "string", "width": "xl"},
            ],
            "rows": rows,
        },
    }
    serialized = json.dumps(content, separators=(",", ":"), default=str)
    return {
        "id": artifact_id,
        "identifier": artifact_id,
        "title": artifact_title,
        "type": GRID_ARTIFACT_TYPE,
        "content": serialized,
    }
