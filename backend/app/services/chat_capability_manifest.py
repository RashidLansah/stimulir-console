from __future__ import annotations

from typing import Any


def build_capability_scope(
    *,
    context: dict[str, Any] | None,
    business_profile_id: str | None,
    ops_domain: str,
    mode: str = "chat",
    default_mode_context: str = "workspace",
) -> dict[str, Any]:
    ctx = dict(context or {})

    def _read_text(*keys: str) -> str | None:
        for key in keys:
            value = ctx.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    def _read_list(*keys: str) -> list[str]:
        for key in keys:
            value = ctx.get(key)
            if not isinstance(value, list):
                continue
            items = [str(item).strip() for item in value if str(item).strip()]
            if items:
                return items
        return []

    filters = ctx.get("filters") if isinstance(ctx.get("filters"), dict) else {}
    filter_statuses = _read_list("statuses", "status")
    filter_assignee = _read_list("assignee", "assignees")
    filter_task_types = _read_list("taskTypes", "task_types", "type")
    filter_search = _read_text("search")

    if isinstance(filters, dict):
        if not filter_statuses:
            value = filters.get("statuses") or filters.get("status")
            if isinstance(value, list):
                filter_statuses = [str(item).strip() for item in value if str(item).strip()]
        if not filter_assignee:
            value = filters.get("assignee") or filters.get("assignees")
            if isinstance(value, list):
                filter_assignee = [str(item).strip() for item in value if str(item).strip()]
        if not filter_task_types:
            value = filters.get("taskTypes") or filters.get("task_types") or filters.get("type")
            if isinstance(value, list):
                filter_task_types = [str(item).strip() for item in value if str(item).strip()]
        if not filter_search:
            value = filters.get("search")
            if value is not None:
                text = str(value).strip()
                if text:
                    filter_search = text

    resolved_surface_mode = (_read_text("surface_mode", "surfaceMode", "mode") or mode or "chat").strip().lower()
    if resolved_surface_mode not in {"chat", "govern"}:
        resolved_surface_mode = "govern" if "govern" in resolved_surface_mode else "chat"

    return {
        "businessProfileId": str(business_profile_id or _read_text("business_profile_id", "businessProfileId") or "").strip() or None,
        "opsDomain": str(ops_domain or "").strip() or "finance_ops",
        "monthKey": _read_text("month_key", "monthKey"),
        "taskId": _read_text("task_id", "taskId"),
        "topicId": _read_text("topic_id", "topicId"),
        "sessionId": _read_text("chat_session_id", "session_id", "sessionId"),
        "mode": resolved_surface_mode,
        "modeContext": _read_text("mode_context", "modeContext", "thread_type", "threadType") or default_mode_context,
        "filters": {
            "statuses": filter_statuses,
            "assignee": filter_assignee,
            "taskTypes": filter_task_types,
            "search": filter_search,
        },
    }


def render_capability_manifest(
    *,
    scope: dict[str, Any] | None,
    current_user: dict[str, Any],
) -> str:
    # Import lazily to avoid circular imports with chat route modules.
    from app.services.capabilities_gateway import list_capability_definitions, serialize_definition

    definitions = list_capability_definitions(scope=scope or {}, current_user=current_user)
    if not definitions:
        return (
            "<available_capabilities>\n"
            "No scoped capabilities are currently available.\n"
            "</available_capabilities>"
        )

    kind_rank = {"query": 0, "action": 1, "ui": 2}
    rows = sorted(
        (serialize_definition(item) for item in definitions),
        key=lambda item: (kind_rank.get(str(item.get("kind") or ""), 9), str(item.get("title") or item.get("key") or "")),
    )

    lines: list[str] = [
        "<available_capabilities>",
        "Use only the scoped capabilities listed below. Do not invent unsupported actions or tools.",
        "For confirmation-required capabilities, propose the action and wait for confirmation before claiming it is done.",
        "If a capability supports inline cards, you may tell the user the app can continue with an inline card.",
    ]
    for row in rows:
        flags: list[str] = [str(row.get("kind") or "query")]
        if bool(row.get("mutates")):
            flags.append("mutates")
        if bool(row.get("requiresConfirmation")):
            flags.append("confirmation required")
        if bool(row.get("extAppSupported")):
            flags.append("inline card")
        lines.append(
            f"- {row.get('key')}: {row.get('title')} [{', '.join(flags)}] — {row.get('description')}"
        )
    lines.append("</available_capabilities>")
    return "\n".join(lines)


def render_tool_definitions(
    *,
    scope: dict[str, Any] | None,
    current_user: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return capabilities as Anthropic tool-use definitions for native tool loops.

    Delegates to the gateway's export_tool_definitions which filters out
    deprecated capabilities and formats each as:
        {"name": ..., "description": ..., "input_schema": ...}
    """
    from app.services.capabilities_gateway import export_tool_definitions

    return export_tool_definitions(scope=scope, current_user=current_user)
