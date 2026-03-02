from __future__ import annotations

from typing import Any, Dict

from .base import ToolAdapter, ToolIntent, ToolRuntimeCapabilityError


class NotionToolAdapter(ToolAdapter):
    name = "notion"

    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        raise ToolRuntimeCapabilityError(
            "Notion deterministic runtime execution is not enabled in this release. Use chat-assisted Notion flow."
        )
