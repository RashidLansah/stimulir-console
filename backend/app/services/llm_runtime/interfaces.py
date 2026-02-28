"""Runtime adapter contracts for chat completion and streaming."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Dict, List, Optional

from .events import CanonicalStreamEvent


@dataclass(frozen=True)
class RuntimeStreamRequest:
    prompt: str
    system_prompt: Optional[str] = None
    model: Optional[str] = None
    provider_hint: Optional[str] = None
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    tools: Optional[List[Dict[str, Any]]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeCompletionRequest:
    prompt: str
    system_prompt: Optional[str] = None
    model: Optional[str] = None
    provider_hint: Optional[str] = None
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    tools: Optional[List[Dict[str, Any]]] = None
    response_format: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeCompletionResponse:
    success: bool
    content: Optional[Any] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    usage: Optional[Dict[str, Any]] = None
    latency_ms: Optional[int] = None
    error: Optional[str] = None


class RuntimeAdapter(ABC):
    """Provider-agnostic runtime adapter interface."""

    @abstractmethod
    def is_configured(self) -> bool:
        ...

    @abstractmethod
    async def complete(self, request: RuntimeCompletionRequest) -> RuntimeCompletionResponse:
        ...

    @abstractmethod
    async def stream(self, request: RuntimeStreamRequest) -> AsyncGenerator[CanonicalStreamEvent, None]:
        ...
