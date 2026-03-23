"""SQLAlchemy event hooks for automatic cache invalidation.

These listeners fire after flush to invalidate cached data when the underlying
DB rows change.  Import this module at app startup to register the hooks.

Usage (in main.py lifespan or similar)::

    from app.core import cache_hooks  # noqa: F401  -- side-effect import
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_registered = False


def _schedule_cache_invalidation(coro: Any) -> None:
    """Fire-and-forget an async invalidation coroutine from a sync context.

    SQLAlchemy after_flush runs in a sync callback even with async sessions.
    We schedule the coroutine on the running event loop; if no loop is active
    we just log a warning and skip (the cache entry will expire on its own TTL).
    """
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        logger.debug("No running event loop for cache invalidation, skipping")


def _after_flush(session: Session, flush_context: Any) -> None:
    """Inspect dirty/new/deleted objects and schedule cache invalidation."""
    from app.models.business_settings import BusinessSettings
    from app.models.platform_access import PlatformAIAccessSetting
    from app.models.user import ProfileMember, User

    all_changed = list(session.new) + list(session.dirty) + list(session.deleted)

    for obj in all_changed:
        if isinstance(obj, BusinessSettings):
            bp_id = getattr(obj, "business_profile_id", None)
            if bp_id:
                from app.core.cache import cache_delete

                _schedule_cache_invalidation(
                    cache_delete(f"business_settings:{bp_id}")
                )

        elif isinstance(obj, PlatformAIAccessSetting):
            scope = getattr(obj, "scope", None)
            key = getattr(obj, "key", None)
            if scope and key:
                from app.core.cache import cache_delete

                _schedule_cache_invalidation(
                    cache_delete(f"platform_ai_access:{scope}:{key}")
                )

        elif isinstance(obj, ProfileMember):
            user_id = getattr(obj, "user_id", None)
            profile_id = getattr(obj, "profile_id", None)
            if user_id and profile_id:
                from app.core.cache import cache_delete

                _schedule_cache_invalidation(
                    cache_delete(f"profile_member:{user_id}:{profile_id}")
                )

        elif isinstance(obj, User):
            uid = getattr(obj, "id", None)
            email = getattr(obj, "email", None)
            if uid:
                from app.core.cache import cache_delete

                _schedule_cache_invalidation(
                    cache_delete(f"user:id:{str(uid).strip().lower()}")
                )
            if email:
                from app.core.cache import cache_delete

                _schedule_cache_invalidation(
                    cache_delete(f"user:email:{str(email).strip().lower()}")
                )


def register_cache_hooks() -> None:
    """Register SQLAlchemy event listeners for cache invalidation.

    Safe to call multiple times -- hooks are registered at most once.
    """
    global _registered
    if _registered:
        return
    _registered = True

    event.listen(Session, "after_flush", _after_flush)
    logger.info("Cache invalidation hooks registered on SQLAlchemy Session")
