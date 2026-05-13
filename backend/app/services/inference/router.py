"""
Inference abstraction layer for Stimulir.

Provides a single, provider-agnostic request/response model and router that can
route chat-completion requests. Stimulir Console runs HybrIE-only: HybrIE is the
single inference endpoint and is responsible for routing to any cloud backends
or future heterogeneous execution (Metal/CUDA/NPU/CPU).
"""

from __future__ import annotations

import json
import contextlib
import os
import re
import time
from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, AsyncIterator, Dict, List, Optional

import httpx

from app.core.config import settings
from app.services.hybrie_endpoints import resolve_hybrie_base_urls

_NO_STREAMABLE_CONTENT_ERROR = "No streamable content received from provider"
_TRANSIENT_UPSTREAM_ERROR = "HybrIE is temporarily unavailable. Please retry."
_MAX_UPSTREAM_RETRIES = 1

# Adaptive execution metadata is transported to HybrIE as explicit headers.
# Keep this allowlist tight so we only propagate the fields the runtime can act on.
_ADAPTIVE_EXECUTION_HEADER_MAP: Dict[str, str] = {
    "business_profile_id": "X-Hybrie-Business-Profile-Id",
    "skill_id": "X-Hybrie-Skill-Id",
    "skill_version": "X-Hybrie-Skill-Version",
    "base_skill_id": "X-Hybrie-Base-Skill-Id",
    "base_skill_version": "X-Hybrie-Base-Skill-Version",
    "base_model_id": "X-Hybrie-Base-Model-Id",
    "adapter_id": "X-Hybrie-Adapter-Id",
    "adapter_manifest_id": "X-Hybrie-Adapter-Manifest-Id",
    "adapter_version": "X-Hybrie-Adapter-Version",
    "internalization_pack_id": "X-Hybrie-Internalization-Pack-Id",
    "scope_type": "X-Hybrie-Scope-Type",
    "scope_key": "X-Hybrie-Scope-Key",
    "runtime_mode": "X-Hybrie-Runtime-Mode",
    "adaptive_execution_mode": "X-Hybrie-Platform-Model-Mode",
    "platform_model_mode": "X-Hybrie-Platform-Model-Mode",
    "execution_mode": "X-Hybrie-Execution-Mode",
    "preferred_peer_id": "X-Hybrie-Preferred-Peer-Id",
    "selection_mode": "X-Hybrie-Selection-Mode",
    "activation_policy_id": "X-Hybrie-Activation-Policy-Id",
}


def _is_retryable_upstream_error(text: Optional[str]) -> bool:
    value = str(text or "").lower()
    if not value:
        return False
    markers = (
        "unexpected eof",
        "server disconnected",
        "connection reset",
        "connection aborted",
        "remoteprotocolerror",
        "incomplete chunked read",
        "stream closed",
    )
    return any(marker in value for marker in markers)


def _is_execution_mode_rejection(text: Optional[str]) -> bool:
    """HybrIE base URLs can expose different execution lanes.

    A 400 for X-Hybrie-Execution-Mode from one base URL should not prevent
    trying another configured base URL; the spawner may retry with the
    advertised mode after the router has exhausted compatible endpoints.
    """
    if not text:
        return False
    try:
        payload = json.loads(str(text))
    except Exception:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            field = str(error.get("field") or "").strip().lower()
            if field == "x-hybrie-execution-mode":
                return True
            if isinstance(error.get("supported_execution_modes"), list):
                return True
    value = str(text).lower()
    return (
        "x-hybrie-execution-mode" in value
        or "supported_execution_modes" in value
    )


def _sanitize_error_text_fragment(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return value
    value = re.sub(r"https?://\S+", "[upstream endpoint]", value)
    value = re.sub(r"api\.studio\.nebius\.ai", "upstream endpoint", value, flags=re.IGNORECASE)
    value = re.sub(r"\bnebius\b", "upstream provider", value, flags=re.IGNORECASE)
    return value


def _extract_sse_data_line(line: str) -> Optional[str]:
    """Extract the SSE `data:` payload from a single line.

    Some providers emit `data:` (no space) or include leading whitespace. We accept:
    - `data: {...}`
    - `data:{...}`
    - `  data: {...}`
    """
    if not line:
        return None
    stripped = line.lstrip()
    if not stripped.startswith("data:"):
        return None
    return stripped[len("data:") :].lstrip()


def _coerce_stream_text(value: Any) -> Optional[str]:
    """Best-effort conversion of streamed delta payloads to text."""
    if isinstance(value, str):
        return value if value else None
    if isinstance(value, dict):
        for key in ("text", "content", "reasoning", "reasoning_content", "thinking"):
            text = _coerce_stream_text(value.get(key))
            if text:
                return text
        return None
    if isinstance(value, list):
        parts: List[str] = []
        for item in value:
            text = _coerce_stream_text(item)
            if text:
                parts.append(text)
        if parts:
            return "".join(parts)
    return None


def _coerce_message_text(value: Any) -> Optional[str]:
    """Extract assistant message text from non-stream responses."""
    if isinstance(value, str):
        return value if value else None
    if isinstance(value, dict):
        for key in ("text", "content", "value"):
            text = _coerce_message_text(value.get(key))
            if text:
                return text
        return None
    if isinstance(value, list):
        parts: List[str] = []
        for item in value:
            text = _coerce_message_text(item)
            if text:
                parts.append(text)
        if parts:
            return "".join(parts)
    return None


def _coerce_header_value(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"))
        except Exception:  # noqa: BLE001
            return None
    text = str(value).strip()
    return text or None


def _adaptive_execution_headers(metadata: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not metadata:
        return {}
    headers: Dict[str, str] = {}
    for key, header_name in _ADAPTIVE_EXECUTION_HEADER_MAP.items():
        value = _coerce_header_value(metadata.get(key))
        if value is not None:
            headers[header_name] = value

    # Honor explicit fail-closed intent without introducing any fallback routing.
    no_fallback = metadata.get("no_fallback")
    if no_fallback is None:
        no_fallback = metadata.get("strict_no_fallback")
    if no_fallback is None:
        no_fallback = metadata.get("fail_closed")
    value = _coerce_header_value(no_fallback)
    if value is not None:
        headers["X-Hybrie-No-Fallback"] = value

    return headers


def _request_no_fallback(request: "InferenceRequest") -> bool:
    metadata = request.metadata or {}
    for key in ("no_fallback", "strict_no_fallback", "fail_closed"):
        value = metadata.get(key)
        if isinstance(value, bool):
            if value:
                return True
            continue
        if str(value or "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _extract_openai_compat_delta(payload_json: Any) -> tuple[Optional[str], Optional[str]]:
    """Best-effort extraction of streamed text from OpenAI-compatible payloads."""
    if not isinstance(payload_json, dict):
        return None, None
    choices = payload_json.get("choices")
    if not isinstance(choices, list) or not choices:
        return None, None
    choice0 = choices[0] if isinstance(choices[0], dict) else {}

    delta = choice0.get("delta")
    if isinstance(delta, dict):
        content = _coerce_stream_text(delta.get("content"))
        if content is None:
            # Some providers use `delta.text` instead of `delta.content`.
            content = _coerce_stream_text(delta.get("text"))
        if content:
            return content, None

        # Reasoning/thinking channels from OpenAI-compatible providers.
        for key in ("reasoning_content", "reasoning", "thinking", "reasoning_text"):
            reasoning = _coerce_stream_text(delta.get(key))
            if reasoning:
                return reasoning, "reasoning"

    # Fallback for completion-style payloads (`choices[0].text`).
    text = choice0.get("text")
    if isinstance(text, str) and text:
        return text, None

    return None, None


async def _iter_openai_compat_sse_chunks(
    lines: AsyncIterator[str],
) -> AsyncGenerator[Dict[str, Any], None]:
    """Parse an OpenAI-compatible SSE stream into Stimulir chunk events."""
    saw_any_content = False

    async for raw_line in lines:
        data = _extract_sse_data_line(raw_line)
        if data is None:
            continue
        if not data:
            continue

        if data.strip() == "[DONE]":
            if not saw_any_content:
                yield {"type": "error", "error": _NO_STREAMABLE_CONTENT_ERROR}
            yield {"type": "done"}
            return

        try:
            payload_json = json.loads(data)
        except Exception:  # noqa: BLE001
            continue

        content, kind = _extract_openai_compat_delta(payload_json)
        if not content:
            continue

        saw_any_content = True
        chunk: Dict[str, Any] = {"type": "content", "content": content}
        if kind:
            chunk["content_kind"] = kind
        yield chunk

    if not saw_any_content:
        yield {"type": "error", "error": _NO_STREAMABLE_CONTENT_ERROR}
    else:
        yield {"type": "done"}


class InferenceRequest:
    def __init__(
        self,
        messages: List[Dict[str, Any]],
        model_hint: Optional[str] = None,
        provider_hint: Optional[str] = None,
        features: Optional[List[str]] = None,
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
        stream: bool = False,
        tools: Optional[List[Dict[str, Any]]] = None,
        images: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[str] = None,
        required_capabilities: Optional[List[str]] = None,
        cost_mode: Optional[str] = None,
        latency_mode: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self.messages = messages
        self.model_hint = model_hint
        self.provider_hint = provider_hint
        self.features = features or []
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.stream = stream
        self.tools = tools
        self.images = images
        self.response_format = response_format
        self.required_capabilities = required_capabilities or []
        self.cost_mode = cost_mode
        self.latency_mode = latency_mode
        self.metadata = dict(metadata or {})
        # Normalize once and pin into metadata — the single channel readers
        # downstream use (``_apply_model_specific_overrides`` and HybrIE).
        # The explicit kwarg wins over a stale metadata value.
        effort_source = reasoning_effort if reasoning_effort is not None else self.metadata.get("reasoning_effort")
        self.reasoning_effort = normalize_reasoning_effort(effort_source)
        self.metadata["reasoning_effort"] = self.reasoning_effort


class InferenceResponse:
    def __init__(
        self,
        *,
        success: bool,
        text: Optional[str] = None,
        usage: Optional[Dict[str, Any]] = None,
        latency_ms: Optional[int] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        stop_reason: Optional[str] = None,
        raw_error: Optional[str] = None,
    ) -> None:
        self.success = success
        self.text = text
        self.usage = usage or {}
        self.latency_ms = latency_ms
        self.provider = provider
        self.model = model
        self.stop_reason = stop_reason
        self.raw_error = raw_error

    def to_legacy_dict(self, fallback_model: str = "unknown") -> Dict[str, Any]:
        if self.success:
            return {
                "success": True,
                "content": self.text,
                "model": self.model or fallback_model,
                "usage": self.usage,
                "provider": self.provider or "unknown",
                "latency_ms": self.latency_ms,
                "stop_reason": self.stop_reason,
            }
        return {
            "success": False,
            "error": "api_error",
            "message": self.raw_error or "LLM request failed",
            "model": self.model or fallback_model,
            "provider": self.provider or "unknown",
            "latency_ms": self.latency_ms,
            "stop_reason": self.stop_reason,
        }


class IInferenceProvider(ABC):
    provider_name: str = ""

    @abstractmethod
    def has_credentials(self) -> bool:
        ...

    @abstractmethod
    def supports(self, request: InferenceRequest) -> bool:
        ...

    @abstractmethod
    async def chat(self, request: InferenceRequest) -> InferenceResponse:
        ...

    @abstractmethod
    def chat_stream(self, request: InferenceRequest) -> AsyncGenerator[Dict[str, Any], None]:
        ...

    @abstractmethod
    async def list_models(self) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    async def health(self) -> bool:
        ...


def _normalize_provider_hint(provider_hint: Optional[str]) -> Optional[str]:
    if not provider_hint:
        return None
    value = provider_hint.strip().lower()
    if not value:
        return None
    value = value.replace("-", "_")
    if value in {"hybrie", "hybrie_token_factory", "cloud", "provider"}:
        return "hybrie"
    return value


def _extract_model_provider_hint(model_hint: Optional[str]) -> Optional[str]:
    if not model_hint:
        return None
    if "/" in model_hint:
        head, _ = model_hint.split("/", 1)
        # Only treat the prefix as a provider if it's a known provider alias.
        # Many model ids also contain "/" (e.g. "zai-org/GLM-5.1"),
        # which must NOT be interpreted as "provider/model".
        normalized = _normalize_provider_hint(head.strip())
        if normalized in {"hybrie"}:
            return normalized
        return None
    return None


def _canonical_model(model_hint: Optional[str]) -> Optional[str]:
    if not model_hint:
        return None
    if "/" in model_hint:
        head, rest = model_hint.split("/", 1)
        # Strip provider prefix only when it is actually a provider alias.
        normalized = _normalize_provider_hint(head.strip())
        if normalized in {"hybrie"}:
            return rest
        # Otherwise keep the full model id (vendor/model style).
        return model_hint
    return model_hint


def _normalize_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not messages:
        return []
    return list(messages)


# Canonical reasoning-effort levels exposed to clients. Matches OpenAI's GPT-5
# scale and Cursor's Low/Medium/High/Extra-high UI.
#
# Each level maps to a concrete **token budget** for the reasoning phase, which
# is what frontier labs actually use under the hood (Anthropic exposes this as
# `thinking.budget_tokens`; OpenAI hides it behind the named effort levels;
# vLLM exposes it as `thinking_token_budget` for open models like GLM-5.1 and
# DeepSeek-V4). Without a budget cap, "Medium" and "Extra high" would behave
# identically on open models since `enable_thinking: True` is binary.
REASONING_EFFORT_MINIMAL = "minimal"
REASONING_EFFORT_LOW = "low"
REASONING_EFFORT_HIGH = "high"
REASONING_EFFORT_XHIGH = "xhigh"
REASONING_EFFORT_LEVELS = (
    REASONING_EFFORT_MINIMAL,
    REASONING_EFFORT_LOW,
    REASONING_EFFORT_HIGH,
    REASONING_EFFORT_XHIGH,
)
REASONING_EFFORT_DEFAULT = REASONING_EFFORT_MINIMAL

# Reasoning-budget token caps for open-model providers (vLLM's
# `thinking_token_budget` field). Chosen to give visibly different
# latency/quality trade-offs:
# - low:   ~1k tokens  → 1-3s thinking overhead, light planning
# - high:  ~8k tokens  → 5-15s thinking, deep planning
# - xhigh: ~32k tokens → 20-60s thinking, maximum budget
# minimal has no entry — thinking is disabled entirely.
REASONING_BUDGET_TOKENS: Dict[str, int] = {
    REASONING_EFFORT_LOW: 1024,
    REASONING_EFFORT_HIGH: 8192,
    REASONING_EFFORT_XHIGH: 32768,
}


def normalize_reasoning_effort(value: Any, *, default: str = REASONING_EFFORT_DEFAULT) -> str:
    """Coerce an arbitrary effort label to the canonical 4-level scale."""
    raw = str(value or "").strip().lower()
    if not raw:
        return default
    # Cursor-style UI labels we accept from the frontend.
    aliases = {
        "off": REASONING_EFFORT_MINIMAL,
        "low": REASONING_EFFORT_LOW,
        "medium": REASONING_EFFORT_LOW,
        "high": REASONING_EFFORT_HIGH,
        "extra": REASONING_EFFORT_XHIGH,
        "max": REASONING_EFFORT_XHIGH,
    }
    if raw in aliases:
        return aliases[raw]
    if raw in REASONING_EFFORT_LEVELS:
        return raw
    return default


def _apply_model_specific_overrides(*, payload: Dict[str, Any], model: str) -> None:
    """Stamp reasoning effort into the HybrIE ``metadata.hybrie.*`` namespace.

    Reads ``reasoning_effort`` from ``payload["metadata"]["reasoning_effort"]``
    (the single channel — set by the orchestrator before this is called) and
    maps to HybrIE's vocabulary:

    - ``metadata.hybrie.thinking_mode``: ``"off"`` for minimal, ``"on"`` otherwise.
    - ``metadata.hybrie.max_thinking_tokens``: numeric budget when thinking is on.

    HybrIE v0.1.50+ translates these into ``chat_template_kwargs.enable_thinking``
    + ``thinking_token_budget`` for vLLM-compat cloud calls, and
    ``SamplingParams.thinking`` + ``max_thinking_tokens`` for the local lane.

    Top-level ``reasoning_effort``/``chat_template_kwargs``/``thinking_token_budget``
    are NOT in HybrIE's allow-list (``OpenAiChatRequest`` in
    ``hybrie-server/src/api/requests.rs``) — they get silently dropped.

    DeepSeek-V4 still gets ``temperature=1.0``/``top_p=1.0`` per its docs since
    sampling params ARE in the allow-list.
    """
    if not isinstance(payload, dict):
        return

    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else None
    raw_effort = metadata.get("reasoning_effort") if metadata else None
    effort = normalize_reasoning_effort(raw_effort)
    budget = REASONING_BUDGET_TOKENS.get(effort)
    model_id = str(model or "").lower()

    if metadata is None:
        metadata = {}
        payload["metadata"] = metadata
    hybrie_meta = metadata.get("hybrie") if isinstance(metadata.get("hybrie"), dict) else None
    if hybrie_meta is None:
        hybrie_meta = {}
        metadata["hybrie"] = hybrie_meta
    hybrie_meta["reasoning_effort"] = effort
    hybrie_meta["thinking_mode"] = "off" if effort == REASONING_EFFORT_MINIMAL else "on"
    if budget is not None and effort != REASONING_EFFORT_MINIMAL:
        hybrie_meta["max_thinking_tokens"] = budget

    if "deepseek-v4" in model_id:
        payload["temperature"] = 1.0
        payload["top_p"] = 1.0


class _OpenAICompatMixin:
    @staticmethod
    def _should_try_next_base_url(
        *,
        status_code: int | None = None,
        raw_error: str | None = None,
        exc: Exception | None = None,
    ) -> bool:
        if exc is not None:
            return isinstance(exc, httpx.TransportError)
        if status_code in {404, 502, 503, 504}:
            return True
        if status_code == 400 and _is_execution_mode_rejection(raw_error):
            return True
        return _is_retryable_upstream_error(raw_error)

    def _sanitize_provider_error_text(self, text: str, *, provider_name: str) -> str:
        """Remove upstream provider labels from error payloads.

        HybrIE can include details about its internal routing provider in the error payload.
        Stimulir treats HybrIE as the only provider surface, so we sanitize these fields to
        avoid leaking internal backend identifiers into the UI.
        """

        if not text:
            return text
        # Sometimes callers pass `str(bytes)` which includes a leading b'...'.
        if text.startswith("b'" ) or text.startswith('b"'):
            # Best-effort strip of python-bytes repr wrapper.
            if len(text) >= 3 and text.endswith("'"):
                text = text[2:-1]
            elif len(text) >= 3 and text.endswith('"'):
                text = text[2:-1]

        # Try to parse and normalize known error shape: {"error": {"message": ..., "provider": ...}}
        with contextlib.suppress(Exception):
            payload = json.loads(text)
            if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                err = dict(payload.get("error") or {})
                # Drop or rewrite provider field if it doesn't match the public provider.
                if isinstance(err.get("provider"), str) and err.get("provider") != provider_name:
                    err["provider"] = provider_name
                if isinstance(err.get("message"), str):
                    err["message"] = _sanitize_error_text_fragment(err["message"])
                if isinstance(err.get("detail"), str):
                    err["detail"] = _sanitize_error_text_fragment(err["detail"])
                payload["error"] = err
                return json.dumps(payload)

        # Fallback: sanitize raw text.
        return _sanitize_error_text_fragment(text)

    def _to_user_safe_error_text(self, text: Optional[str], *, provider_name: str) -> str:
        sanitized = self._sanitize_provider_error_text(str(text or ""), provider_name=provider_name).strip()
        if _is_retryable_upstream_error(sanitized):
            return _TRANSIENT_UPSTREAM_ERROR
        return sanitized or "Chat request failed"

    async def _post_chat_completion(
        self,
        base_urls: List[str],
        api_key: str,
        model: str,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        stream: bool = False,
        tools: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[str] = None,
        timeout_seconds: int = 30,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        headers.update(_adaptive_execution_headers(metadata))
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.9,
            "stream": stream,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        if tools:
            payload["tools"] = tools

        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        # ── Model-specific overrides ────────────────────────────────────
        _apply_model_specific_overrides(payload=payload, model=model)

        timeout = float(timeout_seconds)
        last_error: Optional[str] = None
        execution_mode_error: Optional[str] = None

        for base_url in base_urls:
            for attempt in range(_MAX_UPSTREAM_RETRIES + 1):
                try:
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(
                            f"{base_url}/chat/completions",
                            json=payload,
                            headers=headers,
                        )
                        if response.status_code != 200:
                            raw_error = response.text
                            if attempt < _MAX_UPSTREAM_RETRIES and _is_retryable_upstream_error(raw_error):
                                continue
                            err_text = self._to_user_safe_error_text(raw_error, provider_name="hybrie")
                            last_error = err_text
                            if _is_execution_mode_rejection(raw_error):
                                execution_mode_error = err_text
                            if self._should_try_next_base_url(
                                status_code=response.status_code,
                                raw_error=raw_error,
                            ):
                                break
                            return False, None, err_text
                        return True, response.json(), None
                except Exception as exc:  # noqa: BLE001
                    err_text = self._to_user_safe_error_text(str(exc), provider_name="hybrie")
                    last_error = err_text
                    if attempt < _MAX_UPSTREAM_RETRIES and _is_retryable_upstream_error(str(exc)):
                        continue
                    if self._should_try_next_base_url(exc=exc):
                        break
                    return False, None, err_text

        return False, None, execution_mode_error or last_error or _TRANSIENT_UPSTREAM_ERROR

    async def _stream_chat_completion(
        self,
        base_urls: List[str],
        api_key: str,
        model: str,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        timeout_seconds: int = 30,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        headers.update(_adaptive_execution_headers(metadata))
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.9,
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools

        # ── Model-specific overrides (DeepSeek-V4 sampling + disable thinking)
        _apply_model_specific_overrides(payload=payload, model=model)

        last_error: Optional[str] = None
        execution_mode_error: Optional[str] = None

        for base_url in base_urls:
            for attempt in range(_MAX_UPSTREAM_RETRIES + 1):
                saw_content = False
                try:
                    async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
                        async with client.stream(
                            "POST",
                            f"{base_url}/chat/completions",
                            json=payload,
                            headers=headers,
                        ) as response:
                            if response.status_code != 200:
                                error_bytes = await response.aread()
                                try:
                                    raw = error_bytes.decode("utf-8", errors="replace")
                                except Exception:
                                    raw = str(error_bytes)
                                if attempt < _MAX_UPSTREAM_RETRIES and _is_retryable_upstream_error(raw):
                                    continue
                                last_error = self._to_user_safe_error_text(raw, provider_name="hybrie")
                                if _is_execution_mode_rejection(raw):
                                    execution_mode_error = last_error
                                if self._should_try_next_base_url(
                                    status_code=response.status_code,
                                    raw_error=raw,
                                ):
                                    break
                                yield {"type": "error", "error": last_error}
                                return

                            async for chunk in _iter_openai_compat_sse_chunks(response.aiter_lines()):
                                if chunk.get("type") == "content":
                                    saw_content = True
                                yield chunk
                                if chunk.get("type") == "done":
                                    return
                except Exception as exc:  # noqa: BLE001
                    if not saw_content and attempt < _MAX_UPSTREAM_RETRIES and _is_retryable_upstream_error(str(exc)):
                        continue
                    last_error = self._to_user_safe_error_text(str(exc), provider_name="hybrie")
                    if self._should_try_next_base_url(exc=exc):
                        break
                    yield {"type": "error", "error": last_error}
                    return

        yield {"type": "error", "error": execution_mode_error or last_error or _TRANSIENT_UPSTREAM_ERROR}


class HybrIEProvider(_OpenAICompatMixin, IInferenceProvider):
    provider_name = "hybrie"

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        default_model: Optional[str] = None,
        timeout_seconds: int = settings.INFERENCE_ROUTER_REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        self.base_urls = resolve_hybrie_base_urls(base_url or settings.HYBRIE_API_URL)
        self.api_key = api_key or settings.HYBRIE_API_KEY
        self.default_model = default_model or self._resolve_default_model()
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _resolve_default_model() -> str:
        if any(str(os.getenv(key) or "").strip() for key in ("NEBIUS_API_KEY", "HYBRIE_CLOUD_API_KEY")):
            return "MiniMaxAI/MiniMax-M2.5"
        configured_base = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
        return configured_base or "Qwen/Qwen3-4B-Instruct-2507"

    @staticmethod
    def _cloud_credentials_present() -> bool:
        return any(
            str(os.getenv(key) or "").strip()
            for key in ("HYBRIE_API_KEY", "NEBIUS_API_KEY", "HYBRIE_CLOUD_API_KEY")
        )

    @staticmethod
    def _local_base_model() -> str:
        configured_base = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
        return configured_base or "Qwen/Qwen3-4B-Instruct-2507"

    def _effective_request_metadata(
        self,
        request: InferenceRequest,
        *,
        resolved_model: str,
    ) -> Dict[str, Any]:
        metadata = dict(request.metadata or {})
        if any(str(metadata.get(key) or "").strip() for key in ("execution_mode", "adaptive_execution_mode", "platform_model_mode")):
            return metadata

        # Always route to cloud. Local execution is never a default —
        # it is only used when the adaptive execution chain explicitly
        # requests it (d2l_only / d2l_chain stage 1 via desktop p2p).
        metadata["execution_mode"] = "cloud"
        return metadata

    def has_credentials(self) -> bool:
        return bool(self.base_urls and self.api_key)

    def supports(self, request: InferenceRequest) -> bool:
        if not self.has_credentials():
            return False
        provider_hint = _normalize_provider_hint(request.provider_hint)
        model_provider = _extract_model_provider_hint(request.model_hint)
        if provider_hint and provider_hint not in (self.provider_name, "hybrie"):
            return False
        if model_provider and model_provider not in (self.provider_name, "hybrie"):
            return False
        return True

    async def chat(self, request: InferenceRequest) -> InferenceResponse:
        model = _canonical_model(request.model_hint) or self.default_model
        metadata = self._effective_request_metadata(request, resolved_model=model)
        start = time.time()
        ok, payload, error = await self._post_chat_completion(
            base_urls=[f"{base_url}/v1" for base_url in self.base_urls],
            api_key=self.api_key,
            model=model,
            messages=_normalize_messages(request.messages),
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=False,
            tools=request.tools,
            response_format=request.response_format,
            timeout_seconds=self.timeout_seconds,
            metadata=metadata,
        )
        latency_ms = int((time.time() - start) * 1000)
        if not ok or payload is None:
            return InferenceResponse(
                success=False,
                provider=self.provider_name,
                model=model,
                raw_error=error or "chat request failed",
                latency_ms=latency_ms,
            )
        try:
            choice = payload.get("choices", [{}])[0] if isinstance(payload.get("choices"), list) else {}
            message = choice.get("message") if isinstance(choice, dict) else {}
            content = _coerce_message_text((message or {}).get("content"))
            if not content:
                finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                reasoning_present = bool(
                    _coerce_stream_text((message or {}).get("reasoning_content"))
                    or _coerce_stream_text((message or {}).get("reasoning"))
                )
                return InferenceResponse(
                    success=False,
                    provider=self.provider_name,
                    model=payload.get("model") or model,
                    raw_error=(
                        "Provider returned empty assistant content"
                        f" (finish_reason={finish_reason or 'unknown'}, reasoning_present={reasoning_present})."
                    ),
                    latency_ms=latency_ms,
                )
            return InferenceResponse(
                success=True,
                text=content,
                usage=payload.get("usage", {}),
                latency_ms=latency_ms,
                provider=self.provider_name,
                model=payload.get("model") or model,
                stop_reason=payload.get("choices", [{}])[0].get("finish_reason"),
            )
        except Exception as exc:  # noqa: BLE001
            return InferenceResponse(
                success=False,
                provider=self.provider_name,
                model=model,
                raw_error=f"Malformed response: {exc}",
                latency_ms=latency_ms,
            )

    async def chat_stream(self, request: InferenceRequest) -> AsyncGenerator[Dict[str, Any], None]:
        if not self.has_credentials():
            yield {"type": "error", "error": "Missing HybrIE credentials"}
            return
        model = _canonical_model(request.model_hint) or self.default_model
        metadata = self._effective_request_metadata(request, resolved_model=model)
        async for chunk in self._stream_chat_completion(
            base_urls=[f"{base_url}/v1" for base_url in self.base_urls],
            api_key=self.api_key,
            model=model,
            messages=_normalize_messages(request.messages),
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            tools=request.tools,
            timeout_seconds=self.timeout_seconds,
            metadata=metadata,
        ):
            yield chunk

    async def list_models(self) -> List[Dict[str, Any]]:
        for base_url in self.base_urls:
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.get(f"{base_url}/v1/models")
                    if response.status_code != 200:
                        continue
                    data = response.json()
                    models = data.get("data") if isinstance(data, dict) else None
                    if isinstance(models, list):
                        return models
            except Exception:  # noqa: BLE001
                continue
        return []

    async def health(self) -> bool:
        for base_url in self.base_urls:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    response = await client.get(f"{base_url}/v1/health")
                    if response.status_code == 200:
                        return True
            except Exception:  # noqa: BLE001
                continue
        return False


class InferenceRouter:
    def __init__(
        self,
        providers: List[IInferenceProvider],
        default_provider: str = "hybrie",
        fallback_providers: Optional[List[str]] = None,
        allowed_providers: Optional[List[str]] = None,
        strict_mode: bool = True,
    ) -> None:
        self.providers = {p.provider_name: p for p in providers}
        self.default_provider = _normalize_provider_hint(default_provider) or "hybrie"
        self.fallback_providers = [
            _normalize_provider_hint(p) or p
            for p in (fallback_providers or [])
            if p
        ]
        self.allowed_providers = set(
            _normalize_provider_hint(provider) or provider
            for provider in (allowed_providers or [self.default_provider])
            if _normalize_provider_hint(provider) or provider
        )
        self.strict_mode = strict_mode

    def _normalized_requested_provider(self, request: InferenceRequest) -> Optional[str]:
        return (
            _normalize_provider_hint(request.provider_hint)
            or _extract_model_provider_hint(request.model_hint)
        )

    def _is_unknown_provider(self, provider_hint: Optional[str]) -> bool:
        if provider_hint is None:
            return False
        if not self.strict_mode:
            return False
        return provider_hint not in self.allowed_providers

    def _validation_error_message(
        self,
        request: InferenceRequest,
    ) -> Optional[str]:
        requested = self._normalized_requested_provider(request)
        if not self._is_unknown_provider(requested):
            return None

        supported = sorted(self.allowed_providers)
        configured = sorted(self.providers.keys())
        return (
            f"Unsupported provider/model hint '{requested}'. "
            f"Allowed providers: {supported}. "
            f"Configured providers: {configured}."
        )

    def _provider_order(self, request: InferenceRequest) -> List[str]:
        order: List[str] = []
        explicit_provider = self._normalized_requested_provider(request)
        no_fallback = _request_no_fallback(request)
        if explicit_provider:
            order.append(explicit_provider)
            if no_fallback:
                return [n for n in order if n in self.providers]

        if self.default_provider not in order:
            order.append(self.default_provider)
            if no_fallback:
                return [n for n in order if n in self.providers]

        if not no_fallback:
            for candidate in self.fallback_providers:
                if candidate not in order:
                    order.append(candidate)

        return [n for n in order if n in self.providers]

    async def list_models(self, provider_name: Optional[str] = None) -> List[Dict[str, Any]]:
        if provider_name:
            normalized_provider = _normalize_provider_hint(provider_name) or provider_name
            if not normalized_provider:
                return []
            provider = self.providers.get(normalized_provider)
            if not provider:
                return []
            return await provider.list_models()

        models: List[Dict[str, Any]] = []
        for provider in self.providers.values():
            try:
                models.extend(await provider.list_models())
            except Exception:
                continue
        return models

    async def health(self, provider_name: Optional[str] = None) -> bool:
        if provider_name:
            normalized_provider = _normalize_provider_hint(provider_name) or provider_name
            if not normalized_provider:
                return False
            provider = self.providers.get(normalized_provider)
            if not provider:
                return False
            return await provider.health()

        for provider in self.providers.values():
            if await provider.health():
                return True
        return False

    def has_configured_provider(self, request: Optional[InferenceRequest] = None) -> bool:
        probe = request or InferenceRequest(messages=[])
        validation = self._validation_error_message(probe)
        if validation:
            return False
        provider_order = self._provider_order(probe)
        for provider_name in provider_order:
            provider = self.providers.get(provider_name)
            if provider and provider.has_credentials():
                return True
        return False

    async def chat(self, request: InferenceRequest) -> InferenceResponse:
        validation_error = self._validation_error_message(request)
        if validation_error:
            return InferenceResponse(
                success=False,
                provider=self.default_provider,
                model=_canonical_model(request.model_hint),
                raw_error=validation_error,
            )

        provider_order = self._provider_order(request)
        if not provider_order:
            return InferenceResponse(
                success=False,
                model=_canonical_model(request.model_hint),
                raw_error="No inference providers available for request.",
            )

        last_error: Optional[str] = None
        no_fallback = _request_no_fallback(request)
        for provider_name in provider_order:
            provider = self.providers.get(provider_name)
            if not provider or not provider.has_credentials() or not provider.supports(request):
                continue

            response = await provider.chat(request)
            if response.success:
                return response
            last_error = response.raw_error
            if no_fallback:
                break

        return InferenceResponse(
            success=False,
            model=_canonical_model(request.model_hint),
            raw_error=last_error or "All providers failed",
        )

    async def chat_stream(self, request: InferenceRequest) -> AsyncGenerator[Dict[str, Any], None]:
        validation_error = self._validation_error_message(request)
        if validation_error:
            yield {"type": "error", "error": validation_error}
            return

        provider_order = self._provider_order(request)
        if not provider_order:
            yield {"type": "error", "error": "No inference providers configured"}
            return

        no_fallback = _request_no_fallback(request)
        for provider_name in provider_order:
            provider = self.providers.get(provider_name)
            if not provider or not provider.has_credentials() or not provider.supports(request):
                continue

            try:
                async for chunk in provider.chat_stream(request):
                    yield chunk
                return
            except Exception as exc:  # noqa: BLE001
                yield {"type": "error", "error": f"{provider_name} stream failed: {exc}"}
                if no_fallback:
                    return

        yield {"type": "error", "error": "No provider stream could satisfy request"}


def get_default_router() -> InferenceRouter:
    valid_providers = {"hybrie"}

    fallback = [
        candidate.strip()
        for candidate in settings.INFERENCE_ROUTER_FALLBACK_PROVIDERS.split(",")
        if candidate.strip() and _normalize_provider_hint(candidate) in valid_providers
    ]
    allowed = [
        candidate.strip()
        for candidate in getattr(settings, "INFERENCE_ROUTER_ALLOWED_PROVIDERS", "hybrie").split(",")
        if candidate.strip() and _normalize_provider_hint(candidate) in valid_providers
    ]
    if not allowed:
        allowed = ["hybrie"]

    return InferenceRouter(
        providers=[
            HybrIEProvider(),
        ],
        default_provider=_normalize_provider_hint(settings.INFERENCE_ROUTER_DEFAULT_PROVIDER) or "hybrie",
        fallback_providers=fallback,
        allowed_providers=allowed,
        strict_mode=True,
    )


_router: Optional[InferenceRouter] = None


def get_inference_router() -> InferenceRouter:
    global _router
    if _router is None:
        _router = get_default_router()
    return _router
