"""LLM runtime adapters and canonical event model."""

from .events import (
    CanonicalEventType,
    CanonicalStreamEvent,
    from_legacy_inference_chunk,
    redact_reasoning_text,
    to_legacy_stream_chunk,
)
from .interfaces import (
    RuntimeAdapter,
    RuntimeCompletionRequest,
    RuntimeCompletionResponse,
    RuntimeStreamRequest,
)
from .runtime_factory import get_runtime_adapter
from .vercel_bridge import VercelBridgeAdapter

__all__ = [
    "CanonicalEventType",
    "CanonicalStreamEvent",
    "RuntimeAdapter",
    "RuntimeCompletionRequest",
    "RuntimeCompletionResponse",
    "RuntimeStreamRequest",
    "from_legacy_inference_chunk",
    "redact_reasoning_text",
    "to_legacy_stream_chunk",
    "get_runtime_adapter",
    "VercelBridgeAdapter",
]
