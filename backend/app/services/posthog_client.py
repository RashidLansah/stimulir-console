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
import logging
from functools import lru_cache

from posthog import Posthog

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_posthog_client() -> Posthog:
    from app.core.config import settings

    client = Posthog(
        settings.POSTHOG_API_KEY,
        host=settings.POSTHOG_HOST,
        enable_exception_autocapture=True,
    )
    atexit.register(client.shutdown)
    logger.info("PostHog client initialized (host=%s)", settings.POSTHOG_HOST)
    return client
