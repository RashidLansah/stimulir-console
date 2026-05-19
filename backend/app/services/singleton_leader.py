from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from app.core.database import engine

logger = logging.getLogger(__name__)


async def _safe_close(lock_session: AsyncSession) -> None:
    try:
        await lock_session.close()
    except Exception:
        logger.warning("Failed closing singleton leader lock session", exc_info=True)


async def run_with_pg_advisory_lock(
    *,
    name: str,
    lock_id: int,
    runner: Callable[[], Awaitable[None]],
    retry_interval_seconds: float = 15.0,
) -> None:
    """Continuously compete for a PostgreSQL advisory lock and run one singleton loop.

    Non-leader replicas keep retrying so leadership can fail over without an ECS
    restart. The advisory lock is session-scoped, so the lock session stays open
    while the protected runner is active and is released by closing the session.
    """

    retry_interval_seconds = max(1.0, float(retry_interval_seconds or 15.0))
    async_session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    while True:
        lock_session = async_session_factory()
        acquired = False
        try:
            result = await lock_session.execute(select(func.pg_try_advisory_lock(lock_id)))
            acquired = bool(result.scalar())
            # Session-level advisory locks survive COMMIT. Commit here so the
            # leader connection is not left idle-in-transaction while it holds
            # leadership.
            await lock_session.commit()

            if not acquired:
                logger.debug(
                    "%s not elected leader for advisory lock %s; retrying in %ss",
                    name,
                    lock_id,
                    retry_interval_seconds,
                )
            else:
                logger.info("%s acquired leader lock %s", name, lock_id)
                await runner()
                logger.warning(
                    "%s exited while holding leader lock %s; retrying leadership in %ss",
                    name,
                    lock_id,
                    retry_interval_seconds,
                )
        except asyncio.CancelledError:
            if acquired:
                logger.info("%s cancelled; releasing leader lock %s", name, lock_id)
            raise
        except Exception:
            logger.exception("%s leader-election loop failed", name)
        finally:
            if acquired:
                logger.info("%s releasing leader lock %s", name, lock_id)
            await _safe_close(lock_session)

        await asyncio.sleep(retry_interval_seconds)
