"""Factory for selecting chat runtime adapters."""

from __future__ import annotations

from app.core.config import settings

from .inference_router_adapter import InferenceRouterRuntime
from .interfaces import RuntimeAdapter
from .pydanticai_adapter import PydanticAIRuntime


def get_runtime_adapter(kind: str | None = None) -> RuntimeAdapter:
    selected = (kind or settings.LLM_RUNTIME_ADAPTER).strip().lower()

    if selected in {"pydanticai", "pydantic_ai", "pydantic"}:
        return PydanticAIRuntime()

    if selected in {"inference_router", "router", "legacy"}:
        return InferenceRouterRuntime()

    raise RuntimeError(
        f"Unsupported runtime adapter '{selected}'. "
        "Expected one of: inference_router, pydanticai."
    )
