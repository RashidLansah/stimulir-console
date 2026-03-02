from __future__ import annotations

from typing import Any, Dict

from .base import ToolAdapter, ToolIntent, ToolRuntimeCapabilityError


class BrowserToolAdapter(ToolAdapter):
    name = "browser"

    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        raise ToolRuntimeCapabilityError(
            "Browser deterministic runtime adapter is not enabled for workspace chat in this release."
        )
