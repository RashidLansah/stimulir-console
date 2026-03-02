from __future__ import annotations

from typing import Any, Dict

from .base import ToolAdapter, ToolIntent, ToolRuntimeCapabilityError


class MailToolAdapter(ToolAdapter):
    name = "mail"

    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        raise ToolRuntimeCapabilityError(
            "Mail deterministic runtime supports read/connect context only; outbound send/reply is unavailable in phase 1."
        )
