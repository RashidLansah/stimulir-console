"""Runtime adapter backed by Stimulir's inference router."""

from __future__ import annotations

from typing import Any, AsyncGenerator, Dict, List

from app.services.inference.router import InferenceRequest, get_inference_router

from .events import CanonicalEventType, CanonicalStreamEvent, from_legacy_inference_chunk
from .interfaces import (
    RuntimeAdapter,
    RuntimeCompletionRequest,
    RuntimeCompletionResponse,
    RuntimeStreamRequest,
)


class InferenceRouterRuntime(RuntimeAdapter):
    def __init__(self) -> None:
        self._router = get_inference_router()

    def is_configured(self) -> bool:
        return self._router.has_configured_provider()

    @staticmethod
    def _messages(prompt: str, system_prompt: str | None) -> List[Dict[str, Any]]:
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    async def complete(self, request: RuntimeCompletionRequest) -> RuntimeCompletionResponse:
        payload = InferenceRequest(
            messages=self._messages(request.prompt, request.system_prompt),
            model_hint=request.model,
            provider_hint=request.provider_hint,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            tools=request.tools,
            response_format=request.response_format,
            metadata=request.metadata,
            reasoning_effort=(request.metadata or {}).get("reasoning_effort"),
        )
        result = await self._router.chat(payload)
        return RuntimeCompletionResponse(
            success=result.success,
            content=result.text,
            model=result.model,
            provider=result.provider,
            usage=result.usage,
            latency_ms=result.latency_ms,
            error=result.raw_error,
        )

    async def stream(self, request: RuntimeStreamRequest) -> AsyncGenerator[CanonicalStreamEvent, None]:
        payload = InferenceRequest(
            messages=self._messages(request.prompt, request.system_prompt),
            model_hint=request.model,
            provider_hint=request.provider_hint,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            stream=True,
            tools=request.tools,
            metadata=request.metadata,
            reasoning_effort=(request.metadata or {}).get("reasoning_effort"),
        )

        saw_done = False
        async for chunk in self._router.chat_stream(payload):
            canonical = from_legacy_inference_chunk(chunk)
            if canonical is not None:
                if canonical.type == CanonicalEventType.DONE:
                    saw_done = True
                yield canonical

        # Defensive done marker when providers terminate unexpectedly.
        if not saw_done:
            yield CanonicalStreamEvent(type=CanonicalEventType.DONE)
