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


ISSUE_LABELS_QUERY = """
query IssueLabels($id: String!) {
  issue(id: $id) {
    id
    team {
      id
      labels {
        nodes { id name }
      }
    }
    labels { nodes { id name } }
  }
}
"""

ISSUE_UPDATE_MUTATION = """
mutation IssueUpdate($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    success
    issue { id }
  }
}
"""

COMMENT_CREATE_MUTATION = """
mutation CommentCreate($input: CommentCreateInput!) {
  commentCreate(input: $input) {
    success
    comment { id }
  }
}
"""


async def add_issue_comment(*, token: str, issue_id: str, body: str) -> Dict[str, Any]:
    """Post a comment to a Linear issue."""
    if not issue_id:
        raise ValueError("issue_id is required")
    content = (body or "").strip()
    if not content:
        return {"ok": True, "skipped": True}
    data = await linear_graphql(
        token=token,
        query=COMMENT_CREATE_MUTATION,
        variables={"input": {"issueId": issue_id, "body": content}},
    )
    payload = (data or {}).get("commentCreate") or {}
    if not payload.get("success"):
        raise LinearAPIError(f"Linear commentCreate failed: {payload}")
    return {"ok": True, "comment_id": ((payload.get("comment") or {}) if isinstance(payload.get("comment"), dict) else {}).get("id")}


async def get_issue_label_ids(*, token: str, issue_id: str, label_names: list[str]) -> list[str]:
    """
    Best-effort mapping from label names to ids scoped to the issue's team.
    """
    want = {str(x).strip().lower() for x in (label_names or []) if str(x).strip()}
    if not want:
        return []
    data = await linear_graphql(token=token, query=ISSUE_LABELS_QUERY, variables={"id": issue_id})
    issue = (data or {}).get("issue") or {}
    team = issue.get("team") or {}
    labels = (team.get("labels") or {}).get("nodes") if isinstance(team, dict) else None
    if not isinstance(labels, list):
        labels = []
    ids: list[str] = []
    for row in labels:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip().lower()
        if name in want and row.get("id"):
            ids.append(str(row["id"]))
    return ids


async def update_issue_state_and_labels(
    *,
    token: str,
    issue_id: str,
    state_id: Optional[str] = None,
    add_label_ids: Optional[list[str]] = None,
) -> Dict[str, Any]:
    """
    Update issue state and add labels (without removing existing labels).
    """
    if not issue_id:
        raise ValueError("issue_id is required")

    add_set = {str(x) for x in (add_label_ids or []) if str(x).strip()}

    # Fetch current labels if we need to merge.
    label_ids: Optional[list[str]] = None
    if add_set:
        data = await linear_graphql(token=token, query=ISSUE_LABELS_QUERY, variables={"id": issue_id})
        issue = (data or {}).get("issue") or {}
        current_nodes = (issue.get("labels") or {}).get("nodes")
        current_ids = set()
        if isinstance(current_nodes, list):
            for row in current_nodes:
                if isinstance(row, dict) and row.get("id"):
                    current_ids.add(str(row["id"]))
        label_ids = sorted(current_ids.union(add_set))

    input_payload: Dict[str, Any] = {}
    if state_id:
        input_payload["stateId"] = state_id
    if label_ids is not None:
        input_payload["labelIds"] = label_ids
    if not input_payload:
        return {"ok": True, "skipped": True}

    data = await linear_graphql(
        token=token,
        query=ISSUE_UPDATE_MUTATION,
        variables={"id": issue_id, "input": input_payload},
    )
    payload = (data or {}).get("issueUpdate") or {}
    if not payload.get("success"):
        raise LinearAPIError(f"Linear issueUpdate failed: {payload}")
    return {"ok": True}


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
