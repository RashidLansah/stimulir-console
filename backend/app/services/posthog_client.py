"""
PostHog analytics client singleton.

Usage:
    from app.services.posthog_client import get_posthog_client
    posthog = get_posthog_client()
    with new_context():
        identify_context(user_id)
        posthog.capture('event_name', properties={...})
"""

import atexit
import contextlib
import logging
from functools import lru_cache
from typing import Any

try:
    from posthog import Posthog, identify_context, new_context
except Exception:  # pragma: no cover - optional analytics dependency
    Posthog = None  # type: ignore[assignment]

    @contextlib.contextmanager
    def new_context():
        yield

    def identify_context(*_args: Any, **_kwargs: Any) -> None:
        return None

    class _NoopPosthogClient:
        def capture(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        def flush(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_posthog_client() -> Any:
    from app.core.config import settings

    if Posthog is None:
        logger.info("PostHog package unavailable; using no-op analytics client")
        return _NoopPosthogClient()

    client = Posthog(
        settings.POSTHOG_API_KEY,
        host=settings.POSTHOG_HOST,
        enable_exception_autocapture=True,
    )
    atexit.register(client.shutdown)
    logger.info("PostHog client initialized (host=%s)", settings.POSTHOG_HOST)
    return client
