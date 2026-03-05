from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy import and_, desc, or_, select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.engineering_ops import EngineeringIntegrationConfig
from app.models.ops_outbox import OpsOutboxEvent, OpsOutboxStatus
from app.services.integration_crypto import decrypt_secret, has_configured_key
from app.services.linear_api import (
    add_issue_comment,
    get_issue_label_ids,
    update_issue_state_and_labels,
)

logger = logging.getLogger(__name__)


def _compute_backoff_seconds(attempt_count: int) -> int:
    base = max(1, int(getattr(settings, "OPS_OUTBOX_RETRY_BASE_SECONDS", 5) or 5))
    return base * (2 ** max(0, attempt_count - 1))


def _desired_linear_state_key(task_status: str) -> Optional[str]:
    """
    Map Console task status to the key used in config.state_ids.

    Operators populate config.state_ids with the actual Linear workflow state UUIDs:
      {
        "in_progress": "<linear_state_id>",
        "in_review": "<linear_state_id>",   # Engineering Ops: Human Review lane
        "done": "<linear_state_id>",
        "todo": "<linear_state_id>",
        "canceled": "<linear_state_id>"
      }
    """
    s = (task_status or "").strip().lower()
    if s == "leased":
        return "in_progress"
    if s == "needs_context":
        # Engineering Ops: in_review takes priority; fall back to blocked for Finance Ops tasks.
        return "in_review"
    if s in {"approved", "completed"}:
        return "done"
    if s == "failed":
        return "canceled"
    if s == "pending":
        return "todo"
    return None


def _normalize_optional_uuid(value: object) -> Optional[UUID]:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except Exception:
        return None


async def _process_linear_event(db, outbox: OpsOutboxEvent) -> None:
    payload = outbox.payload or {}
    business_profile_id = payload.get("business_profile_id")
    owner_user_id = _normalize_optional_uuid(payload.get("owner_user_id"))
    issue_id = payload.get("linear_issue_id")
    new_status = payload.get("new_status")
    comment_body = payload.get("comment")

    if not business_profile_id or not issue_id:
        raise ValueError("Missing business_profile_id or linear_issue_id in outbox payload")
    if not has_configured_key():
        raise ValueError("INTEGRATION_ENCRYPTION_KEY not configured")

    query = (
        select(EngineeringIntegrationConfig)
        .where(
            EngineeringIntegrationConfig.business_profile_id == UUID(str(business_profile_id)),
            EngineeringIntegrationConfig.provider == "linear_mcp",
            EngineeringIntegrationConfig.enabled.is_(True),
            EngineeringIntegrationConfig.token_encrypted.is_not(None),
        )
        .order_by(desc(EngineeringIntegrationConfig.updated_at))
    )
    if owner_user_id is not None:
        query = query.where(EngineeringIntegrationConfig.owner_user_id == owner_user_id)

    cfg_result = await db.execute(query)
    configs = cfg_result.scalars().all()
    if not configs:
        raise ValueError("Linear integration not configured/enabled for business")
    if owner_user_id is None and len(configs) > 1:
        raise ValueError(
            "Ambiguous linear integration owner for outbox event; owner_user_id is required"
        )
    cfg = configs[0]

    token = decrypt_secret(cfg.token_encrypted)
    config = cfg.config or {}

    state_ids = (config.get("state_ids") or {}) if isinstance(config, dict) else {}
    label_ids_cfg = (config.get("label_ids") or {}) if isinstance(config, dict) else {}

    desired_state_key = _desired_linear_state_key(str(new_status or ""))
    desired_state_id = state_ids.get(desired_state_key) if desired_state_key else None
    # Fallback: in_review → blocked (Finance Ops tasks may use the older key name)
    if not desired_state_id and desired_state_key == "in_review":
        desired_state_id = state_ids.get("blocked")

    label_keys = payload.get("label_keys") or []
    label_ids: list[str] = []
    if isinstance(label_keys, list):
        for key in label_keys:
            v = label_ids_cfg.get(str(key))
            if v:
                label_ids.append(str(v))

    # If we were asked to apply labels but only names were configured, attempt a best-effort lookup.
    if label_ids == [] and isinstance(label_keys, list) and label_keys and isinstance(config, dict):
        label_names_cfg = config.get("label_names") or {}
        label_names = [label_names_cfg.get(str(k)) for k in label_keys]
        label_names = [str(x) for x in label_names if x]
        if label_names:
            label_ids = await get_issue_label_ids(token=token, issue_id=str(issue_id), label_names=label_names)

    # Apply state + labels first, then comment (so Linear timeline reads naturally).
    if desired_state_id or label_ids:
        await update_issue_state_and_labels(
            token=token,
            issue_id=str(issue_id),
            state_id=str(desired_state_id) if desired_state_id else None,
            add_label_ids=label_ids,
        )

    if comment_body:
        await add_issue_comment(token=token, issue_id=str(issue_id), body=str(comment_body))


async def process_outbox_item(outbox_id: UUID) -> None:
    async with get_async_session() as db:
        result = await db.execute(select(OpsOutboxEvent).where(OpsOutboxEvent.id == outbox_id))
        outbox = result.scalar_one_or_none()
        if not outbox:
            return

        if outbox.status not in {
            OpsOutboxStatus.PENDING.value,
            OpsOutboxStatus.FAILED.value,
            OpsOutboxStatus.SENDING.value,
        }:
            return

        outbox.status = OpsOutboxStatus.SENDING.value
        outbox.updated_at = datetime.utcnow()
        outbox.attempt_count = int(outbox.attempt_count or 0) + 1
        outbox.last_attempt_at = datetime.utcnow()
        attempt = outbox.attempt_count
        await db.flush()

        try:
            if outbox.provider == "linear":
                await _process_linear_event(db, outbox)
            else:
                raise ValueError(f"Unsupported ops outbox provider: {outbox.provider}")

            outbox.status = OpsOutboxStatus.DELIVERED.value
            outbox.last_error = None
            outbox.next_attempt_at = None
            await db.commit()
        except Exception as exc:
            err = str(exc)
            max_attempts = int(getattr(settings, "OPS_OUTBOX_MAX_ATTEMPTS", 8) or 8)
            should_dead_letter = attempt >= max_attempts
            outbox.last_error = err
            outbox.updated_at = datetime.utcnow()
            if should_dead_letter:
                outbox.status = OpsOutboxStatus.DEAD.value
                outbox.next_attempt_at = None
            else:
                outbox.status = OpsOutboxStatus.FAILED.value
                outbox.next_attempt_at = datetime.utcnow() + timedelta(seconds=_compute_backoff_seconds(attempt))
            await db.commit()


async def start_ops_outbox_dispatcher() -> None:
    poll = int(getattr(settings, "OPS_OUTBOX_POLL_INTERVAL_SECONDS", 5) or 5)
    logger.info("Ops outbox dispatcher started (poll=%ss)", poll)

    while True:
        try:
            async with get_async_session() as db:
                now = datetime.utcnow()
                q = (
                    select(OpsOutboxEvent.id)
                    .where(
                        and_(
                            OpsOutboxEvent.status.in_(
                                [
                                    OpsOutboxStatus.PENDING.value,
                                    OpsOutboxStatus.FAILED.value,
                                ]
                            ),
                            or_(OpsOutboxEvent.next_attempt_at.is_(None), OpsOutboxEvent.next_attempt_at <= now),
                        )
                    )
                    .order_by(OpsOutboxEvent.created_at.asc())
                    .limit(25)
                )
                rows = (await db.execute(q)).scalars().all()

            for outbox_id in rows:
                await process_outbox_item(outbox_id)

        except asyncio.CancelledError:
            logger.info("Ops outbox dispatcher cancelled - shutdown")
            raise
        except Exception as exc:
            logger.error("Ops outbox dispatcher error: %s", exc, exc_info=True)

        await asyncio.sleep(poll)
