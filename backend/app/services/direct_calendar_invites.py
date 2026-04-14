from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.chat_capability_manifest import build_capability_scope

DIRECT_CALENDAR_EMAIL_RE = re.compile(r"\b[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}\b", re.IGNORECASE)
DIRECT_CALENDAR_TIME_RE = re.compile(
    r"\b(?:at\s+)?(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s?(?P<ampm>am|pm)\b",
    re.IGNORECASE,
)
DIRECT_CALENDAR_DAY_RE = re.compile(
    r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.IGNORECASE,
)
DIRECT_RECURRING_SCHEDULE_RE = re.compile(
    r"(\[schedule\]|\b(recurring|repeat|every\s+(day|week|month|quarter|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekday|weekdays)|"
    r"daily|weekly|monthly|quarterly|yearly|automate|automatically|cron|run automatically|run this again|schedule this|set up recurring|keep running)\b)",
    re.IGNORECASE,
)
DIRECT_CALENDAR_KEYWORD_RE = re.compile(r"\b(meeting|invite|calendar|event)\b", re.IGNORECASE)
DIRECT_CALENDAR_ACTION_RE = re.compile(r"\b(schedule|add|book|create|send|put|set up|setup)\b", re.IGNORECASE)

_WEEKDAY_INDEX = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def calendar_intent_now() -> datetime:
    return datetime.now().astimezone()


def looks_like_direct_calendar_invite_request(user_prompt: str) -> bool:
    prompt = str(user_prompt or "").strip()
    if not prompt:
        return False
    if DIRECT_RECURRING_SCHEDULE_RE.search(prompt):
        return False
    if not DIRECT_CALENDAR_KEYWORD_RE.search(prompt):
        return False
    if not (DIRECT_CALENDAR_ACTION_RE.search(prompt) or "invite" in prompt.lower()):
        return False
    has_attendee = bool(DIRECT_CALENDAR_EMAIL_RE.search(prompt) or re.search(r"\bwith\s+\S+", prompt, re.IGNORECASE))
    has_time = bool(DIRECT_CALENDAR_TIME_RE.search(prompt) or DIRECT_CALENDAR_DAY_RE.search(prompt))
    return has_attendee or has_time


def resolve_direct_calendar_base_date(prompt: str, *, now: datetime) -> datetime:
    day_match = DIRECT_CALENDAR_DAY_RE.search(prompt)
    if not day_match:
        return now

    token = str(day_match.group(1) or "").strip().lower()
    if token == "today":
        return now
    if token == "tomorrow":
        return now + timedelta(days=1)

    weekday_index = _WEEKDAY_INDEX.get(token)
    if weekday_index is None:
        return now
    delta_days = (weekday_index - now.weekday()) % 7
    if delta_days == 0:
        delta_days = 7
    return now + timedelta(days=delta_days)


def build_direct_calendar_invite_args(user_prompt: str) -> dict[str, Any] | None:
    if not looks_like_direct_calendar_invite_request(user_prompt):
        return None

    prompt = str(user_prompt or "").strip()
    attendees = list(dict.fromkeys(match.group(0) for match in DIRECT_CALENDAR_EMAIL_RE.finditer(prompt)))
    now = calendar_intent_now()
    base_dt = resolve_direct_calendar_base_date(prompt, now=now)

    start_iso = ""
    end_iso = ""
    time_match = DIRECT_CALENDAR_TIME_RE.search(prompt)
    if time_match:
        hour = int(time_match.group("hour") or 0)
        minute = int(time_match.group("minute") or 0)
        ampm = str(time_match.group("ampm") or "").strip().lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        start_dt = base_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
        end_dt = start_dt + timedelta(minutes=30)
        start_iso = start_dt.isoformat()
        end_iso = end_dt.isoformat()

    attendee_label = attendees[0] if len(attendees) == 1 else (f"{len(attendees)} attendees" if attendees else "Meeting")
    title = f"Meeting with {attendee_label}" if attendees else "Meeting"

    timezone_name = getattr(now.tzinfo, "key", None) or now.tzname() or ""
    args: dict[str, Any] = {
        "title": title,
        "attendees": attendees,
    }
    if start_iso:
        args["start"] = start_iso
    if end_iso:
        args["end"] = end_iso
    if timezone_name:
        args["timezone"] = timezone_name
    return args


def build_direct_capability_stream(
    *,
    invocation_id: str,
    capability_key: str,
    args: dict[str, Any],
    result: dict[str, Any],
    assistant_text: str,
) -> StreamingResponse:
    async def event_stream():
        yield f"data: {json.dumps({'type': 'phase', 'phase': 'reasoning'})}\n\n"
        yield f"data: {json.dumps({'type': 'tool_call_start', 'tool_call_id': f'{capability_key}:{invocation_id}', 'tool_name': capability_key, 'arguments': args})}\n\n"
        cards = result.get("cards") if isinstance(result, dict) else None
        if isinstance(cards, list) and cards:
            yield f"data: {json.dumps({'type': 'ext_app_cards', 'capability': capability_key, 'invocationId': invocation_id, 'cards': cards})}\n\n"
        tool_result_payload = dict(result) if isinstance(result, dict) else {"success": True}
        if isinstance(cards, list) and cards:
            tool_result_payload = {
                **tool_result_payload,
                "_extAppCards": cards,
                "_invocationId": invocation_id,
            }
        yield f"data: {json.dumps({'type': 'tool_call_result', 'tool_call_id': f'{capability_key}:{invocation_id}', 'tool_name': capability_key, 'result': tool_result_payload, 'success': bool(tool_result_payload.get('success', True))})}\n\n"
        ui_actions = result.get("uiActions") if isinstance(result, dict) else None
        if isinstance(ui_actions, list) and ui_actions:
            for action in ui_actions:
                if isinstance(action, dict) and action.get("type") == "toast" and action.get("message"):
                    yield f"data: {json.dumps({'type': 'message_delta', 'delta': ''})}\n\n"
                    break
        yield f"data: {json.dumps({'type': 'message_delta', 'delta': assistant_text})}\n\n"
        yield f"data: {json.dumps({'type': 'message_complete'})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def maybe_handle_direct_google_calendar_invite(
    *,
    db: AsyncSession,
    http_request: Request,
    current_user: dict[str, Any],
    scope: Any,
    context: dict[str, Any],
    user_prompt: str,
    ops_domain: str,
) -> StreamingResponse | None:
    direct_args = build_direct_calendar_invite_args(user_prompt)
    if direct_args is None:
        return None

    from app.services.capabilities_gateway import execute_capability
    from app.services.google_workspace import get_google_workspace_config, google_workspace_status_payload

    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        owner_user_id = UUID(raw_user_id)
    except Exception:
        owner_user_id = None

    google_status: dict[str, Any] = {"ready": False, "status": "not_connected"}
    if owner_user_id is not None:
        google_row = await get_google_workspace_config(
            db,
            business_profile_id=scope.business_profile_id,
            owner_user_id=owner_user_id,
        )
        google_status = google_workspace_status_payload(google_row)

    cap_scope = build_capability_scope(
        context=context,
        business_profile_id=str(scope.business_profile_id),
        ops_domain=ops_domain,
        mode="chat",
        default_mode_context="workspace",
    )

    capability_key = "create_google_calendar_event"
    capability_args = direct_args
    assistant_text = "I’ve drafted the calendar invite below. Review or edit it, then confirm to add it to Google Calendar."

    if not bool(google_status.get("ready")):
        capability_key = "connect_integration"
        capability_args = {"provider": "google_workspace"}
        if str(google_status.get("status") or "").strip().lower() == "needs_reconnect":
            assistant_text = "Google Workspace needs Calendar access before I can add the invite. Continue the connection below, then retry the meeting invite."
        else:
            assistant_text = "Google Workspace needs to be connected before I can add the invite. Continue the connection below, then retry the meeting invite."

    invocation, result = await execute_capability(
        db=db,
        request=http_request,
        current_user=current_user,
        key=capability_key,
        scope=cap_scope,
        args=capability_args,
        authorized_scope=scope,
        confirmed=False,
    )
    await db.commit()
    return build_direct_capability_stream(
        invocation_id=str(invocation.id),
        capability_key=capability_key,
        args=capability_args,
        result=result,
        assistant_text=assistant_text,
    )
