"""Runtime tool registry used by adapter runtimes (PydanticAI-first)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional


ToolHandler = Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    handler: ToolHandler


class RuntimeToolRegistry:
    """Simple in-memory registry for runtime-level tool handlers."""

    def __init__(self) -> None:
        self._tools: Dict[str, RegisteredTool] = {}

    def register(self, *, name: str, description: str, handler: ToolHandler) -> None:
        key = (name or "").strip()
        if not key:
            raise ValueError("Tool name is required")
        self._tools[key] = RegisteredTool(name=key, description=description, handler=handler)

    def get(self, name: str) -> Optional[RegisteredTool]:
        return self._tools.get((name or "").strip())

    def all(self) -> Dict[str, RegisteredTool]:
        return dict(self._tools)


_registry: RuntimeToolRegistry | None = None


def get_runtime_tool_registry() -> RuntimeToolRegistry:
    global _registry
    if _registry is None:
        _registry = RuntimeToolRegistry()
    return _registry
