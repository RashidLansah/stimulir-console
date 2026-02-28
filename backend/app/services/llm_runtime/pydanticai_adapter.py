"""PydanticAI runtime adapter (strict, no implicit fallback)."""

from __future__ import annotations

import inspect
from typing import Any, AsyncGenerator, Dict, Optional

from app.core.config import settings

from .events import CanonicalEventType, CanonicalStreamEvent
from .interfaces import (
    RuntimeAdapter,
    RuntimeCompletionRequest,
    RuntimeCompletionResponse,
    RuntimeStreamRequest,
)


def _load_agent_class() -> Any:
    try:
        from pydantic_ai import Agent  # type: ignore

        return Agent
    except Exception:
        return None


class PydanticAIRuntime(RuntimeAdapter):
    """Best-effort PydanticAI adapter over HybrIE's OpenAI-compatible endpoint."""

    def __init__(self) -> None:
        self._agent_cls = _load_agent_class()

    def is_configured(self) -> bool:
        return bool(
            self._agent_cls
            and settings.HYBRIE_API_URL
            and settings.HYBRIE_API_KEY
        )

    @staticmethod
    def _model_id(model: Optional[str]) -> str:
        selected = (model or "").strip() or "MiniMaxAI/MiniMax-M2.1"
        if selected.startswith("openai:"):
            return selected
        return f"openai:{selected}"

    @staticmethod
    def _model_settings(temperature: float, max_tokens: Optional[int]) -> Dict[str, Any]:
        config: Dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            config["max_tokens"] = max_tokens
        return config

    def _build_agent(self, model_id: str, system_prompt: Optional[str]) -> Any:
        if not self._agent_cls:
            raise RuntimeError("PydanticAI is not installed. Add `pydantic-ai` dependency.")

        kwargs: Dict[str, Any] = {}
        sig = inspect.signature(self._agent_cls)
        params = sig.parameters

        if "model" in params:
            kwargs["model"] = model_id
        else:
            # Older signatures may accept the model identifier positionally.
            kwargs["_pos_model"] = model_id

        if system_prompt and "system_prompt" in params:
            kwargs["system_prompt"] = system_prompt

        if kwargs.pop("_pos_model", None):
            return self._agent_cls(model_id, **kwargs)
        return self._agent_cls(**kwargs)

    async def complete(self, request: RuntimeCompletionRequest) -> RuntimeCompletionResponse:
        if request.tools:
            return RuntimeCompletionResponse(
                success=False,
                error=(
                    "PydanticAI runtime currently expects runtime-registered tool callables; "
                    "raw OpenAI JSON tool schemas are not supported in this adapter."
                ),
                provider="hybrie",
                model=request.model,
            )

        if not self.is_configured():
            return RuntimeCompletionResponse(
                success=False,
                error="PydanticAI runtime is not configured.",
                provider="hybrie",
                model=request.model,
            )

        model_id = self._model_id(request.model)
        try:
            agent = self._build_agent(model_id=model_id, system_prompt=request.system_prompt)
            model_settings = self._model_settings(request.temperature, request.max_tokens)
            run_result = await agent.run(request.prompt, model_settings=model_settings)
            output = getattr(run_result, "output", None)
            if output is None:
                output = str(run_result)
            return RuntimeCompletionResponse(
                success=True,
                content=output,
                model=request.model,
                provider="hybrie",
            )
        except Exception as exc:  # noqa: BLE001
            return RuntimeCompletionResponse(
                success=False,
                error=str(exc),
                model=request.model,
                provider="hybrie",
            )

    async def stream(self, request: RuntimeStreamRequest) -> AsyncGenerator[CanonicalStreamEvent, None]:
        if request.tools:
            yield CanonicalStreamEvent(
                type=CanonicalEventType.ERROR,
                error=(
                    "PydanticAI runtime currently expects runtime-registered tool callables; "
                    "raw OpenAI JSON tool schemas are not supported in this adapter."
                ),
            )
            yield CanonicalStreamEvent(type=CanonicalEventType.DONE)
            return

        if not self.is_configured():
            yield CanonicalStreamEvent(
                type=CanonicalEventType.ERROR,
                error="PydanticAI runtime is not configured.",
            )
            yield CanonicalStreamEvent(type=CanonicalEventType.DONE)
            return

        model_id = self._model_id(request.model)
        try:
            agent = self._build_agent(model_id=model_id, system_prompt=request.system_prompt)
            model_settings = self._model_settings(request.temperature, request.max_tokens)
            async with agent.run_stream(request.prompt, model_settings=model_settings) as stream_result:
                async for delta in stream_result.stream_text(delta=True):
                    if not delta:
                        continue
                    yield CanonicalStreamEvent(type=CanonicalEventType.TEXT_DELTA, text=str(delta))

            yield CanonicalStreamEvent(type=CanonicalEventType.DONE)
        except Exception as exc:  # noqa: BLE001
            yield CanonicalStreamEvent(type=CanonicalEventType.ERROR, error=str(exc))
            yield CanonicalStreamEvent(type=CanonicalEventType.DONE)
