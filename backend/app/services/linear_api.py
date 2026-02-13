from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class LinearAPIError(RuntimeError):
    pass


async def linear_graphql(
    *,
    token: str,
    query: str,
    variables: Optional[Dict[str, Any]] = None,
    timeout_seconds: float = 20.0,
) -> Dict[str, Any]:
    url = (getattr(settings, "LINEAR_GRAPHQL_URL", "") or "https://api.linear.app/graphql").strip()
    if not token:
        raise ValueError("Linear token is required")
    if not url:
        raise ValueError("LINEAR_GRAPHQL_URL is required")

    headers = {
        "Authorization": token if token.lower().startswith("bearer ") else f"Bearer {token}",
        "Content-Type": "application/json",
    }

    payload = {"query": query, "variables": variables or {}}
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(url, json=payload, headers=headers)
    if resp.status_code >= 400:
        raise LinearAPIError(f"Linear GraphQL HTTP {resp.status_code}: {resp.text[:500]}")

    data = resp.json()
    if not isinstance(data, dict):
        raise LinearAPIError("Linear GraphQL returned non-JSON response")
    if data.get("errors"):
        raise LinearAPIError(f"Linear GraphQL errors: {data['errors']}")
    return data.get("data") or {}


async def validate_linear_token(token: str) -> Dict[str, Any]:
    # Minimal query that should succeed for valid tokens.
    q = """
    query Viewer {
      viewer {
        id
        name
        email
      }
    }
    """
    data = await linear_graphql(token=token, query=q, variables={})
    viewer = (data or {}).get("viewer") or {}
    return {
        "ok": bool(viewer.get("id")),
        "viewer": viewer,
        "validated_at": datetime.utcnow().isoformat(),
    }

