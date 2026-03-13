from __future__ import annotations

import os


def health_payload(*, llm_configured: bool, session_count: int) -> dict[str, object]:
    return {
        "status": "ok",
        "components": {
            "llm": "ready" if llm_configured else "degraded",
            "livekit_url": str(os.getenv("LIVEKIT_URL") or "ws://127.0.0.1:7880"),
        },
        "sessions": session_count,
    }
