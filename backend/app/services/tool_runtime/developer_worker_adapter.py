from __future__ import annotations

from typing import Any, Dict

from .base import ToolAdapter, ToolIntent, ToolRuntimeCapabilityError


class DeveloperWorkerToolAdapter(ToolAdapter):
    name = "developer_worker"

    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        raise ToolRuntimeCapabilityError(
            "Developer worker deterministic execution is session-driven and must be run via sandbox lane."
        )
