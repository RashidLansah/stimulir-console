import uuid

from app.core.config import settings
from app.services.choreo_sdk import Choreo, ChoreoConfig

CHOREO_SERVER_URL = settings.CHOREO_SERVER_URL

# Keep conservative defaults for local dev + Supabase pooler.
# Override via env: CHOREO_BATCH_SIZE, CHOREO_MAX_CONCURRENT.
CHOREO_BATCH_SIZE = int(settings.CHOREO_BATCH_SIZE)
CHOREO_MAX_CONCURRENT = int(settings.CHOREO_MAX_CONCURRENT)

# Shared Choreo instance for all functions
choreo = Choreo(
    config=ChoreoConfig(
        server_url=CHOREO_SERVER_URL,
        worker_id=f"choreo-worker-{uuid.uuid4().hex[:8]}",
        poll_interval=5.0,  # Poll every 5 seconds for faster task pickup
        batch_size=CHOREO_BATCH_SIZE,  # Lease up to N runs per poll
        max_concurrent=CHOREO_MAX_CONCURRENT,  # Max concurrent run executions
    )
)

__all__ = ["choreo", "CHOREO_SERVER_URL"]
