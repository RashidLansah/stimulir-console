from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from sqlalchemy.future import select

from app.core.config import settings
from app.core.database import get_async_session
from app.models.user import SignupStatus, User
from app.services.signup_onboarding import (
    admin_review_nudge_due,
    details_reminder_due,
    queue_admin_signup_review_notifications,
    queue_signup_details_reminder,
)

logger = logging.getLogger(__name__)


async def process_signup_onboarding_notifications(limit: int | None = None) -> int:
    max_rows = limit or int(getattr(settings, "SIGNUP_ONBOARDING_MAX_USERS_PER_PASS", 250))
    now = datetime.utcnow()
    processed = 0

    async with get_async_session() as db:
        result = await db.execute(
            select(User)
            .where(User.signup_status == SignupStatus.PENDING_APPROVAL.value)
            .order_by(User.signup_requested_at.asc().nullsfirst(), User.created_at.asc())
            .limit(max_rows)
        )
        pending_users = result.scalars().all()

        for user in pending_users:
            if details_reminder_due(user, now=now):
                sent = await queue_signup_details_reminder(db, user)
                processed += int(sent)
                continue

            if admin_review_nudge_due(user, now=now):
                sent = await queue_admin_signup_review_notifications(db, user, reminder=True)
                processed += int(sent > 0)

    return processed


async def start_signup_onboarding_scheduler() -> None:
    logger.info(
        "Signup onboarding scheduler starting (enabled=%s)",
        settings.SIGNUP_ONBOARDING_SCHEDULER_ENABLED,
    )

    if not settings.SIGNUP_ONBOARDING_SCHEDULER_ENABLED:
        logger.info("Signup onboarding scheduler disabled; exiting")
        return

    interval = max(60, int(getattr(settings, "SIGNUP_ONBOARDING_SCHEDULER_POLL_INTERVAL_SECONDS", 3600)))
    while True:
        try:
            processed = await process_signup_onboarding_notifications()
            if processed:
                logger.info("Signup onboarding scheduler processed=%s", processed)
        except asyncio.CancelledError:
            logger.info("Signup onboarding scheduler cancelled")
            raise
        except Exception:
            logger.exception("Signup onboarding scheduler failed")

        await asyncio.sleep(interval)
