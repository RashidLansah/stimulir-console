import uuid

from app.core.config import settings
from app.services.choreo_sdk import Choreo, ChoreoConfig

CHOREO_SERVER_URL = getattr(settings, "CHOREO_SERVER_URL", "http://localhost:8080")

# Shared Choreo instance for all functions
choreo = Choreo(
    config=ChoreoConfig(
        server_url=CHOREO_SERVER_URL,
        worker_id=f"choreo-worker-{uuid.uuid4().hex[:8]}",
        poll_interval=5.0,  # Poll every 5 seconds for faster task pickup
        batch_size=5,  # Lease up to 5 runs per poll
        max_concurrent=5,  # Allow up to 5 concurrent run executions
    )
)

__all__ = ["choreo", "CHOREO_SERVER_URL"]
