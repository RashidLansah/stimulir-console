from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.ops_domains import resolve_ops_workspace_payload

logger = logging.getLogger(__name__)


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

    _, resolved_ops_workspace = resolve_ops_workspace_payload(
        ops_domain,
        _read_text("ops_workspace", "opsWorkspace", "ops_domain", "opsDomain", "workspace_domain", "workspaceDomain", "domain"),
        default="finance",
    )

    return {
        "businessProfileId": str(business_profile_id or _read_text("business_profile_id", "businessProfileId") or "").strip() or None,
        "opsWorkspace": resolved_ops_workspace,
        "opsDomain": resolved_ops_workspace,
        "monthKey": _read_text("month_key", "monthKey"),
        "taskId": _read_text("task_id", "taskId"),
        "topicId": _read_text("topic_id", "topicId"),
        "sessionId": _read_text("chat_session_id", "session_id", "sessionId"),
        "latestUserMessage": _read_text("latest_user_message", "latestUserMessage", "last_user_message", "lastUserMessage", "user_prompt", "userPrompt"),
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
        "Treat Google Calendar meeting invites/events as calendar actions, not recurring schedules. Use schedule capabilities only for repeated automated prompt replays.",
        "For one-off meeting or calendar invite requests, prefer `create_google_calendar_event` via the normal tool-intent flow.",
        "If a one-off calendar request depends on Google Workspace auth and the connection is pending, missing, or needs reconnect, prefer `connect_integration` for `google_workspace` or `get_google_workspace_status` instead of replying with prose-only refusal.",
        # Hard security rule — applies to every capability that touches credentials.
        "SECRET HANDLING: NEVER ask the user for an API key, password, token, OAuth secret, or any other credential in chat. NEVER include such a value in a tool_intent payload. For BYOK credentials, ALWAYS emit `stimulir_console.add_byok_credential` with only `provider` (and optionally `label`) — OMIT `secret`. The capability opens a masked form card client-side; the user enters the credential into a password-masked field that POSTs straight to the encrypted store. The secret never enters chat history, never enters your context, never appears in any tool-call telemetry. If the user pastes a key into chat anyway, refuse to repeat it, do not store it, and re-open the form card.",
    ]
    if any(str(row.get("key") or "") == "send_via_email" for row in rows):
        lines.append(
            "When the user asks to send, reply to, or follow up by email, prefer `send_via_email` over drafting prose only. "
            "This capability can open an inline confirmation/reconnect flow, so do not refuse pre-emptively just because auth may need reconnecting. "
            "If you show a draft preview before the inline card, keep it clean and human-readable — never leak raw tool-intent JSON fields. "
            "For normal email follow-ups, emit only the minimal send args (`to_email`, `cc`/`bcc` if needed, `subject`, `body`, optional `template_id`, optional `sender_identity`). "
            "Do NOT serialize full artifact payloads into the tool_intents block unless a grid attachment explicitly requires it."
        )
    if any(str(row.get("key") or "") == "ingest_bank_statement" for row in rows):
        lines.append(
            "When the user pins a bank statement PDF/image and asks to create bank transaction tasks, import the statement, or ingest it for reconciliation, "
            "prefer `ingest_bank_statement` using the pinned attachment's `document_id` when present, and include the pinned attachment's `file_url` as the fileUrl fallback. "
            "Do not refuse just because the statement arrived as a chat attachment; the capability is the supported path."
        )
    has_choreo_financial_model = any(
        str(row.get("key") or "") == "run_choreo_financial_model_workbook"
        for row in rows
    )
    has_direct_financial_model = any(
        str(row.get("key") or "") == "generate_financial_model_workbook"
        for row in rows
    )
    if has_choreo_financial_model:
        lines.append(
            "When the Financial Modeling skill has enough assumptions to create a forecast/model workbook, prefer `run_choreo_financial_model_workbook`. "
            "This opens a Choreo orchestration card while the workbook harness runs asynchronously; do not call `generate_financial_model_workbook` directly from chat. "
            "Use `sourcePromptRef: \"latest_user_message\"` instead of copying the full prompt, and put only compact structured values in `assumptions`; "
            "do not serialize a full workbook JSON payload yourself."
        )
    elif has_direct_financial_model:
        lines.append(
            "When the Financial Modeling skill has enough assumptions to create a forecast/model workbook, prefer `generate_financial_model_workbook`. "
            "Use `sourcePromptRef: \"latest_user_message\"` instead of copying the full prompt, and put only compact structured values in `assumptions`; "
            "do not serialize a full workbook JSON payload yourself."
        )
    if any(str(row.get("key") or "") == "run_choreo_engineering_task" for row in rows):
        lines.append(
            "When the engineering workspace needs coding, repo inspection, test execution, git/PR work, or another programmatic workspace task, "
            "prefer `run_choreo_engineering_task`. Choreo supervises prepare/checkpoint/retry/verify/sync-back, while Agent OS + Pi remains the only coding executor. "
            "Do not call developer-worker or direct runtime capabilities from chat."
        )
    if any(str(row.get("key") or "") == "run_choreo_growth_radar" for row in rows):
        lines.append(
            "When the growth workspace needs fresh Demand Radar evidence, prefer `run_choreo_growth_radar`. "
            "For ad hoc keyword/platform searches, prefer `run_choreo_growth_radar_search`. "
            "Do not call `run_growth_radar` or `run_growth_radar_search` directly from chat."
        )
    if any(str(row.get("key") or "") == "run_choreo_growth_content_chain" for row in rows):
        lines.append(
            "When the user asks the growth workspace to use the content engine, Content Skill Graph, Substack/newsletter, or multi-platform content chain, "
            "prefer `run_choreo_growth_content_chain`. Treat Substack as the `newsletter` platform and include all requested platforms in `platforms`; "
            "do not call `generate_growth_content_chain` directly from chat. If the user asks to research, websearch, find sources, or gather fresh evidence before drafting, "
            "use `run_choreo_growth_radar_search` or `run_choreo_growth_research` first; the Content Skill Graph should receive source material, a source URL, or a clear thesis."
        )
    if any(str(row.get("key") or "") == "run_choreo_growth_research" for row in rows):
        lines.append(
            "When the user asks the growth workspace to research companies, prospects, accounts, ICP fit, or target-company lists, "
            "prefer `run_choreo_growth_research`. Put discovery criteria in `query`, fit criteria in `icpContext`, specific names in `companies`, and URLs in `targetUrls`; "
            "do not call `run_growth_research` directly from chat."
        )
    if any(str(row.get("key") or "") == "run_choreo_growth_experiment" for row in rows):
        lines.append(
            "When the growth workspace needs to run an experiment or market simulation harness for an existing experiment, "
            "prefer `run_choreo_growth_experiment`; do not call `run_growth_experiment` directly from chat."
        )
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


async def render_slack_team_members_context(
    db: AsyncSession,
    *,
    business_profile_id: str | None,
    user_id: str | None = None,
) -> str:
    """Render available Slack workspace members as XML context for the LLM.

    This lets the agent know who it can send chases to without asking the user.
    When user_id is provided, prefer that user's Slack route.
    """
    if not business_profile_id:
        return ""

    try:
        bp_uuid = UUID(business_profile_id)
    except (ValueError, TypeError):
        return ""

    from sqlalchemy import select, and_
    from app.models.communication import SlackWorkspaceMember, CommunicationRouteLink

    # Find the Slack team_id for this business — prefer user-owned routes
    route_query = select(CommunicationRouteLink).where(
        and_(
            CommunicationRouteLink.business_profile_id == bp_uuid,
            CommunicationRouteLink.provider == "slack",
            CommunicationRouteLink.enabled.is_(True),
        )
    )
    if user_id:
        try:
            user_uuid = UUID(user_id)
            route_query = route_query.order_by(
                (CommunicationRouteLink.user_id == user_uuid).desc(),
                CommunicationRouteLink.priority.desc(),
            )
        except (ValueError, TypeError):
            pass
    route_result = await db.execute(route_query.limit(1))
    route = route_result.scalar_one_or_none()
    if not route or not route.account_id:
        return ""

    team_id = route.account_id

    result = await db.execute(
        select(SlackWorkspaceMember).where(
            and_(
                SlackWorkspaceMember.business_profile_id == bp_uuid,
                SlackWorkspaceMember.team_id == team_id,
                SlackWorkspaceMember.is_bot.is_(False),
                SlackWorkspaceMember.is_deleted.is_(False),
            )
        )
    )
    members = result.scalars().all()

    if not members:
        return ""

    lines: list[str] = [
        "<slack_workspace_members>",
        "These are the team members in the connected Slack workspace. Use their name or username as the 'recipient' for send_chase_message. Always use channel='slack'.",
    ]
    for m in members:
        meta = m.metadata_json or {}
        username = meta.get("username") or ""
        title = meta.get("title") or ""
        parts = [m.display_name or m.real_name or username]
        if username:
            parts.append(f"@{username}")
        if m.email:
            parts.append(m.email)
        if title:
            parts.append(title)
        lines.append(f"- {' | '.join(parts)}")
    lines.append("</slack_workspace_members>")
    return "\n".join(lines)
