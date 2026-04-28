from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_async_session
from app.models.agent_actions import ActionStatus, AgentAction
from app.models.agent_trace import AgentChat, AgentMessage
from app.models.capability_invocation import CapabilityInvocation
from app.services.context_studio_run_store import build_internal_chat_session_key
from app.services.skill_feedback import update_skill_execution_outcome_for_invocation

logger = logging.getLogger(__name__)

_IMPLICIT_ACCEPTANCE_RE = re.compile(
    r"\b("
    r"thanks|thank you|looks good|looks great|perfect|sounds good|that works|works for me|"
    r"use that|go with that|let's go with that|makes sense|great|awesome|cool|done"
    r")\b",
    re.IGNORECASE,
)
_SUPERSEDE_RE = re.compile(
    r"\b("
    r"actually|instead|ignore that|never mind|different|another|other one|"
    r"switch|new request|new task|separate(?:ly)?"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PendingConfirmationResolution:
    invocation_status: str
    skill_outcome: str
    card_status: str
    classification: str
    reason: str
    transcript_available: bool
    later_user_message_count: int
    follow_up_snippets: list[str]
    resolved_without_execution: bool = True


def _clip_text(value: str, limit: int = 160) -> str:
    clean = " ".join(str(value or "").split()).strip()
    if len(clean) <= limit:
        return clean
    return f"{clean[: max(1, limit - 3)].rstrip()}..."


def _message_role(message: AgentMessage | Any) -> str:
    return str(getattr(message, "role", "") or "").strip().lower()


def _message_content(message: AgentMessage | Any) -> str:
    return str(getattr(message, "content", "") or "").strip()


def _message_created_at(message: AgentMessage | Any) -> datetime:
    created_at = getattr(message, "created_at", None)
    if isinstance(created_at, datetime):
        return created_at
    return datetime.min


def _sort_messages(messages: Iterable[AgentMessage | Any]) -> list[AgentMessage | Any]:
    return sorted(
        list(messages or []),
        key=lambda message: (
            int(getattr(message, "sequence_number", 0) or 0),
            _message_created_at(message),
        ),
    )


def classify_stale_pending_confirmation(
    *,
    invocation: CapabilityInvocation,
    messages: Iterable[AgentMessage | Any],
) -> PendingConfirmationResolution:
    ordered_messages = _sort_messages(messages)
    later_user_messages = [
        message
        for message in ordered_messages
        if _message_role(message) == "user"
        and _message_created_at(message) > (invocation.created_at or datetime.min)
        and _message_content(message)
    ]
    snippets = [_clip_text(_message_content(message)) for message in later_user_messages[:3]]

    for message in later_user_messages:
        content = _message_content(message)
        if _SUPERSEDE_RE.search(content):
            return PendingConfirmationResolution(
                invocation_status="superseded",
                skill_outcome="superseded",
                card_status="dismissed",
                classification="context_shift",
                reason="User moved to a different request before confirming the pending action.",
                transcript_available=bool(ordered_messages),
                later_user_message_count=len(later_user_messages),
                follow_up_snippets=snippets,
            )

    for message in later_user_messages:
        content = _message_content(message)
        if _IMPLICIT_ACCEPTANCE_RE.search(content):
            return PendingConfirmationResolution(
                invocation_status="completed",
                skill_outcome="completed",
                card_status="complete",
                classification="implicit_acceptance",
                reason="User implicitly accepted the suggested result in later conversation without using the confirmation control.",
                transcript_available=bool(ordered_messages),
                later_user_message_count=len(later_user_messages),
                follow_up_snippets=snippets,
            )

    if later_user_messages:
        return PendingConfirmationResolution(
            invocation_status="superseded",
            skill_outcome="superseded",
            card_status="dismissed",
            classification="context_shift",
            reason="User continued the conversation without confirming the pending action, so the request was treated as superseded.",
            transcript_available=bool(ordered_messages),
            later_user_message_count=len(later_user_messages),
            follow_up_snippets=snippets,
        )

    return PendingConfirmationResolution(
        invocation_status="abandoned",
        skill_outcome="abandoned",
        card_status="dismissed",
        classification="abandoned",
        reason="No later user follow-up arrived before the confirmation TTL expired.",
        transcript_available=bool(ordered_messages),
        later_user_message_count=0,
        follow_up_snippets=[],
    )


def apply_pending_confirmation_resolution(
    *,
    invocation: CapabilityInvocation,
    resolution: PendingConfirmationResolution,
    now: datetime | None = None,
    agent_action: AgentAction | None = None,
) -> None:
    resolved_at = now or datetime.utcnow()
    resolution_payload = {
        **asdict(resolution),
        "resolved_at": resolved_at.isoformat(),
        "source": "pending_confirmation_resolver",
    }

    invocation.status = resolution.invocation_status
    invocation.completed_at = resolved_at
    invocation.error = None

    ui_state = dict(invocation.ui_state or {})
    ui_state["resolution"] = resolution_payload
    invocation.ui_state = ui_state

    result_payload = dict(invocation.result or {}) if isinstance(invocation.result, dict) else {}
    result_payload["success"] = resolution.invocation_status == "completed"
    result_payload["resolution"] = resolution_payload

    cards: list[dict[str, Any]] = []
    for card in list(result_payload.get("cards") or []):
        if not isinstance(card, dict):
            continue
        next_card = dict(card)
        if str(next_card.get("type") or "").strip() == "pending_confirmation" or bool(next_card.get("requiresConfirmation")):
            next_card["status"] = resolution.card_status
            next_card["actions"] = []
            payload = dict(next_card.get("payload") or {})
            payload["resolutionStatus"] = resolution.invocation_status
            payload["resolutionReason"] = resolution.reason
            payload["resolvedWithoutExecution"] = True
            next_card["payload"] = payload
        cards.append(next_card)
    result_payload["cards"] = cards
    invocation.result = result_payload

    if agent_action is not None and str(agent_action.status or "").strip() == ActionStatus.PENDING.value:
        agent_action.status = ActionStatus.EXPIRED.value
        agent_action.reviewed_at = resolved_at
        agent_action.review_notes = f"Auto-resolved after confirmation TTL: {resolution.reason}"


def _agent_action_id(invocation: CapabilityInvocation) -> UUID | None:
    raw = str((invocation.ui_state or {}).get("agent_action_id") or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


async def _load_agent_chat_for_invocation(
    db,
    *,
    invocation: CapabilityInvocation,
) -> AgentChat | None:
    session_id = str((invocation.scope or {}).get("sessionId") or "").strip()
    if not session_id:
        return None

    if invocation.created_by is not None:
        internal_key = build_internal_chat_session_key(
            user_id=str(invocation.created_by),
            session_key=session_id,
        )
        stmt = (
            select(AgentChat)
            .where(AgentChat.communication_session_key == internal_key)
            .options(selectinload(AgentChat.messages))
        )
        chat = (await db.execute(stmt)).scalar_one_or_none()
        if chat is not None:
            return chat

    try:
        session_uuid = UUID(session_id)
    except Exception:
        session_uuid = None
    if session_uuid is None:
        return None

    stmt = (
        select(AgentChat)
        .where(AgentChat.id == session_uuid)
        .options(selectinload(AgentChat.messages))
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def resolve_stale_pending_confirmation_invocation(invocation_id: UUID) -> dict[str, Any]:
    async with get_async_session() as db:
        invocation = (
            await db.execute(
                select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
            )
        ).scalar_one_or_none()
        if invocation is None:
            return {"processed": False, "reason": "not_found", "invocation_id": str(invocation_id)}
        if str(invocation.status or "").strip() != "pending_confirmation":
            return {
                "processed": False,
                "reason": f"status={invocation.status}",
                "invocation_id": str(invocation_id),
            }

        chat = await _load_agent_chat_for_invocation(db, invocation=invocation)
        agent_action = None
        action_id = _agent_action_id(invocation)
        if action_id is not None:
            agent_action = (
                await db.execute(select(AgentAction).where(AgentAction.id == action_id))
            ).scalar_one_or_none()

        resolution = classify_stale_pending_confirmation(
            invocation=invocation,
            messages=list(getattr(chat, "messages", []) or []),
        )
        apply_pending_confirmation_resolution(
            invocation=invocation,
            resolution=resolution,
            agent_action=agent_action,
        )
        await update_skill_execution_outcome_for_invocation(
            db,
            invocation_id=invocation.id,
            outcome=resolution.skill_outcome,
            capability_keys=[str(invocation.capability_key or "").strip()],
        )
        await db.commit()
        return {
            "processed": True,
            "invocation_id": str(invocation.id),
            "resolution": asdict(resolution),
        }


async def count_stale_pending_confirmations() -> int:
    ttl_hours = max(
        1,
        int(getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_TTL_HOURS", 24) or 24),
    )
    cutoff = datetime.utcnow() - timedelta(hours=ttl_hours)
    async with get_async_session() as db:
        result = await db.execute(
            select(func.count())
            .select_from(CapabilityInvocation)
            .where(
                CapabilityInvocation.status == "pending_confirmation",
                CapabilityInvocation.updated_at <= cutoff,
            )
        )
        return int(result.scalar_one() or 0)


async def dispatch_stale_pending_confirmations(batch_size: int | None = None) -> int:
    ttl_hours = max(
        1,
        int(getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_TTL_HOURS", 24) or 24),
    )
    cutoff = datetime.utcnow() - timedelta(hours=ttl_hours)
    limit = max(
        1,
        int(
            batch_size
            or getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_BATCH_SIZE", 20)
            or 20
        ),
    )
    async with get_async_session() as db:
        result = await db.execute(
            select(CapabilityInvocation.id)
            .where(
                CapabilityInvocation.status == "pending_confirmation",
                CapabilityInvocation.updated_at <= cutoff,
            )
            .order_by(CapabilityInvocation.updated_at.asc())
            .limit(limit)
        )
        invocation_ids = list(result.scalars().all())

    processed = 0
    for invocation_id in invocation_ids:
        resolution = await resolve_stale_pending_confirmation_invocation(invocation_id)
        if resolution.get("processed"):
            processed += 1
    return processed


async def start_pending_confirmation_resolution_dispatcher() -> None:
    poll_interval = max(
        10,
        int(
            getattr(settings, "PENDING_CONFIRMATION_RESOLUTION_POLL_INTERVAL_SECONDS", 60)
            or 60
        ),
    )
    logger.info("Pending confirmation resolution dispatcher starting (poll=%ss)", poll_interval)
    while True:
        try:
            processed = await dispatch_stale_pending_confirmations()
            if processed:
                logger.info("Pending confirmation resolution dispatcher processed %s invocation(s)", processed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Pending confirmation resolution dispatcher tick failed", exc_info=True)
        await asyncio.sleep(poll_interval)
