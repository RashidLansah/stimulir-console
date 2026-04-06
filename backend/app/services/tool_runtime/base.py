from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional


class ToolRuntimeValidationError(ValueError):
    """Raised when incoming tool intent payloads are invalid."""


class ToolRuntimeCapabilityError(RuntimeError):
    """Raised when a tool/operation is unsupported by runtime capability policy."""

    def __init__(self, message: str, *, code: str = "capability_unavailable") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ToolIntent:
    tool: str
    operation: str
    args: Dict[str, Any]
    call_id: Optional[str] = None


class ToolAdapter(ABC):
    name: str

    @abstractmethod
    async def execute(self, intent: ToolIntent, *, actor_user_id: str) -> Dict[str, Any]:
        raise NotImplementedError


class ToolRuntimeRegistry:
    def __init__(self) -> None:
        self._adapters: Dict[str, ToolAdapter] = {}

    def register(self, adapter: ToolAdapter, *aliases: str) -> None:
        keys = [adapter.name, *aliases]
        for key in keys:
            normalized = str(key or "").strip().lower()
            if normalized:
                self._adapters[normalized] = adapter

    def resolve(self, tool_name: str) -> ToolAdapter:
        normalized = str(tool_name or "").strip().lower()
        adapter = self._adapters.get(normalized)
        if adapter is None:
            raise ToolRuntimeCapabilityError(f"Tool '{tool_name}' is not available in this workspace runtime.")
        return adapter


def normalize_tool_intent(item: Mapping[str, Any], *, index: int) -> ToolIntent:
    tool = str(item.get("tool") or item.get("tool_name") or item.get("toolName") or item.get("name") or "").strip().lower()
    operation = str(item.get("operation") or item.get("kind") or "").strip().lower()
    args = item.get("args")
    if args is None:
        args = item.get("arguments")
    call_id = str(item.get("call_id") or item.get("callId") or "").strip() or None
    if not tool:
        raise ToolRuntimeValidationError(f"tool_intents[{index}] missing required field: tool")
    if not operation:
        raise ToolRuntimeValidationError(f"tool_intents[{index}] missing required field: operation")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ToolRuntimeValidationError(f"tool_intents[{index}].args must be an object")
    return ToolIntent(tool=tool, operation=operation, args=dict(args), call_id=call_id)
