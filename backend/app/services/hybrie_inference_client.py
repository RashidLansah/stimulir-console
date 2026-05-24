"""HybrIE inference engine client — the upstream for Managed Inference (MI).

Thin async wrapper over the HybrIE OpenAI-compatible HTTP surface. The
underlying engine speaks both gRPC (``localhost:9090``) and HTTP
(``$HYBRIE_API_URL/v1/chat/completions``); we use HTTP here because:

1. The voice-agent runtime already calls the HTTP endpoint successfully
   (see ``app.services.voice_agent_runtime.stimulir_voice_agent.llm_client``)
   so the wire shape is known-good.
2. Adding a grpc dep + proto compile step would expand the test matrix
   without buying us much — HybrIE is a colocated runtime in our stack.
3. The HTTP path is trivially mockable via ``httpx.MockTransport``,
   keeping the tests hermetic.

Sibling of ``app.services.hybrie_d2l_client``. Same conventions:
``HybrieInferenceError`` for upstream failures, dataclass results, an
injectable ``transport`` parameter for tests.

Per ``HybrIE_Pricing_Analysis_v1.md`` §2.2 — MI traffic is the billable
flow. The proxy emits ``usage_events`` with ``mode='mi'`` and the
``hybrie_meter`` fires the ``hybrie_cost_pence`` track-feature, which is
the line item Autumn invoices.

Per-call credential overrides (``api_key_override`` /
``base_url_override``) let the MI handler swap the upstream bearer and
base URL on the fly using values resolved from
``platform_inference_config`` (see
``app.services.platform_inference_resolver``). The instance-level
``self.api_key`` is retained as the backward-compatible default for any
caller that still relies on env-var configuration.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Iterable

import httpx

from app.core.config import settings
from app.services.hybrie_endpoints import resolve_hybrie_base_urls

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class HybrieInferenceError(RuntimeError):
    """Raised when the HybrIE inference engine call fails.

    ``status_code`` is the upstream HTTP status when available; otherwise
    ``None`` for connection-refused / DNS failures. ``payload`` carries
    the parsed error body when the upstream returned JSON.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class HybrieStreamingUnsupported(HybrieInferenceError):
    """Raised when the caller requested streaming but the engine path
    doesn't support it yet. See ``_proxy_mi_streaming`` in the inference
    proxy — the handler surfaces this as 501.
    """


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HybrieCompletionResult:
    """One non-streaming completion outcome from the HybrIE engine."""

    response_id: str
    content: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    finish_reason: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HybrieStreamChunk:
    """One streaming chunk. Reserved for future use — the current
    streaming entrypoint raises ``HybrieStreamingUnsupported``.
    """

    delta: str
    finish_reason: str | None
    input_tokens: int | None
    output_tokens: int | None
    raw: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


_DEFAULT_TIMEOUT_SECONDS = 120.0
_STUB_LOG_PREFIX = "hybrie_inference_client[STUB_MODE]"


def _join_base_and_path(base_url: str, path: str) -> str:
    """Join ``base_url`` + ``path`` for OpenAI-compatible upstreams without
    duplicating the ``/v1`` segment.

    Background: the OpenAI / Nebius / OpenRouter / tradewatch / rl-env
    convention is for the base URL to INCLUDE ``/v1``
    (``https://api.studio.nebius.com/v1``) and for the client to append
    only the resource path (``/chat/completions``). Our local HybrIE rust
    container follows the inverse convention — base URL is just
    ``http://hybrie:8080`` and clients append ``/v1/chat/completions``.

    Both work in isolation; the bug is when an operator stores the
    Nebius-style URL in ``platform_inference_config.upstream_base_url``
    and our client appends ``/v1/chat/completions`` blindly — the result
    is ``/v1/v1/chat/completions``, which Nebius rejects with 404.

    This helper makes the join idempotent: if the base already ends in
    ``/v1`` AND the path starts with ``/v1/``, we strip the leading
    ``/v1`` from the path before joining. Existing callers (local HybrIE)
    keep working because their base URLs don't end in ``/v1``.

    Examples:
        >>> _join_base_and_path("http://hybrie:8080", "/v1/chat/completions")
        'http://hybrie:8080/v1/chat/completions'
        >>> _join_base_and_path("https://api.studio.nebius.com/v1", "/v1/chat/completions")
        'https://api.studio.nebius.com/v1/chat/completions'
        >>> _join_base_and_path("https://api.example.com/v1/", "/v1/chat/completions")
        'https://api.example.com/v1/chat/completions'
    """
    base = base_url.rstrip("/")
    if base.endswith("/v1") and path.startswith("/v1/"):
        path = path[3:]  # strip the leading "/v1" so we don't double it
    return f"{base}{path}"


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class HybrieInferenceClient:
    """Async client for HybrIE's chat-completions endpoint.

    Args:
        base_url: Override the HybrIE base URL. When ``None`` we use
            ``settings.HYBRIE_API_URL``; failing that, we fall through
            ``resolve_hybrie_base_urls`` candidates (docker/host
            permutations).
        api_key: HybrIE API key for the ``Authorization: Bearer`` header.
            Defaults to ``settings.HYBRIE_API_KEY``. This is the
            backward-compatible default — per-call callers can override
            via ``complete(api_key_override=...)``.
        timeout_seconds: Per-request timeout.
        transport: Inject ``httpx.MockTransport`` for unit tests.

    The client is stateless beyond config; reuse a single instance per
    process.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        candidates = resolve_hybrie_base_urls(base_url or settings.HYBRIE_API_URL)
        # The resolver always returns at least the default candidates; we
        # default to the first one and try the rest on connect failure.
        self._base_url_candidates: list[str] = list(candidates) if candidates else [
            (base_url or settings.HYBRIE_API_URL or "http://localhost:8011").rstrip("/")
        ]
        self.api_key: str = (
            api_key if api_key is not None else getattr(settings, "HYBRIE_API_KEY", "") or ""
        )
        self.timeout_seconds = float(timeout_seconds)
        self.transport = transport

    # ------------------------------------------------------------------
    # Public surface
    # ------------------------------------------------------------------

    async def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        temperature: float | None = None,
        stream: bool = False,
        request_id: str,
        api_key_override: str | None = None,
        base_url_override: str | None = None,
    ) -> HybrieCompletionResult:
        """Non-streaming chat completion.

        Args:
            model: HybrIE-recognised model string. Customers may pass
                vendor model names like ``gpt-4o`` when MI is configured
                to route through the cloud router; HybrIE resolves the
                adapter pool internally.
            messages: OpenAI ``messages`` array.
            max_tokens: Optional cap. None lets the engine decide.
            temperature: Optional sampling temperature.
            stream: If True, callers must use ``stream()`` instead —
                we raise ``HybrieStreamingUnsupported`` rather than
                silently fall through.
            request_id: Stimulir-side request id, forwarded to the
                engine via ``X-Stimulir-Request-Id`` for tracing.
            api_key_override: Per-call upstream bearer. Used by
                ``_handle_mi`` to inject the credential resolved from
                ``platform_inference_config``. ``None`` falls back to
                the instance-level ``self.api_key`` (env-var default).
            base_url_override: Per-call upstream base URL. Same purpose
                as ``api_key_override`` — operator can pin a row's
                upstream (e.g. Nebius EU vs US) without restart.

        Raises:
            HybrieStreamingUnsupported: If ``stream=True``.
            HybrieInferenceError: On upstream failure (HTTP non-2xx,
                connection refused, JSON-decode failure).
        """
        if stream:
            raise HybrieStreamingUnsupported(
                "Use HybrieInferenceClient.stream() for streaming requests",
            )

        payload = self._build_payload(
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stream=False,
        )
        headers = self._build_headers(
            request_id=request_id, api_key_override=api_key_override
        )

        start = time.monotonic()
        response = await self._post_json(
            path="/v1/chat/completions",
            payload=payload,
            headers=headers,
            base_url_override=base_url_override,
        )
        latency_ms = int((time.monotonic() - start) * 1000)

        return _parse_completion_response(response, latency_ms=latency_ms)

    async def stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int | None = None,
        temperature: float | None = None,
        request_id: str,
    ) -> AsyncIterator[HybrieStreamChunk]:
        """Streaming entrypoint. Not yet implemented — see
        ``HybrieStreamingUnsupported`` docstring + the proxy 501 path.
        """
        _ = (model, messages, max_tokens, temperature, request_id)
        raise HybrieStreamingUnsupported(
            "MI streaming is not yet implemented; the HybrIE engine "
            "streaming surface lands in a follow-up. Use stream=false."
        )
        # Make this an async generator at the type level so static
        # checkers infer AsyncIterator without an executor reaching here.
        if False:  # pragma: no cover
            yield  # type: ignore[unreachable]

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _build_payload(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        max_tokens: int | None,
        temperature: float | None,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": bool(stream),
        }
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        if temperature is not None:
            payload["temperature"] = float(temperature)
        return payload

    def _build_headers(
        self,
        *,
        request_id: str,
        api_key_override: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Stimulir-Request-Id": request_id,
        }
        effective_key = api_key_override if api_key_override else self.api_key
        if effective_key:
            headers["Authorization"] = f"Bearer {effective_key}"
        return headers

    async def _post_json(
        self,
        *,
        path: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        base_url_override: str | None = None,
    ) -> httpx.Response:
        """Walk the base URL candidates until one connects.

        On the last candidate, surface the original exception as
        ``HybrieInferenceError`` so the caller can mark the request as
        STUB_MODE and respond with a clean 502.

        When ``base_url_override`` is provided, ONLY that URL is tried —
        operator-pinned URLs should not silently fall through to docker
        candidates.
        """
        client_kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if self.transport is not None:
            client_kwargs["transport"] = self.transport

        last_exc: Exception | None = None
        if base_url_override:
            candidates = [base_url_override.rstrip("/")]
        else:
            candidates = self._base_url_candidates or ["http://localhost:8011"]
        async with httpx.AsyncClient(**client_kwargs) as client:
            for base_url in candidates:
                url = _join_base_and_path(base_url, path)
                try:
                    response = await client.post(url, json=payload, headers=headers)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    last_exc = exc
                    logger.debug(
                        "%s connect failed base_url=%s err=%s",
                        _STUB_LOG_PREFIX,
                        base_url,
                        exc,
                    )
                    continue
                except httpx.HTTPError as exc:
                    raise HybrieInferenceError(
                        f"HybrIE inference HTTP error: {exc}",
                        status_code=None,
                    ) from exc

                if response.status_code >= 500:
                    raise HybrieInferenceError(
                        f"HybrIE inference upstream {response.status_code}: "
                        f"{(response.text or '')[:200]}",
                        status_code=response.status_code,
                        payload=_safe_json(response),
                    )
                if response.status_code >= 400:
                    raise HybrieInferenceError(
                        f"HybrIE inference rejected request "
                        f"({response.status_code}): {(response.text or '')[:200]}",
                        status_code=response.status_code,
                        payload=_safe_json(response),
                    )
                return response

        # All candidates refused / timed out — STUB_MODE path. The proxy
        # surfaces this as 502 + a clearly logged stub-mode warning so
        # operators know MI is unreachable.
        logger.warning(
            "%s all candidates unreachable; bases=%s err=%s",
            _STUB_LOG_PREFIX,
            candidates,
            last_exc,
        )
        raise HybrieInferenceError(
            "HybrIE inference engine unreachable (STUB_MODE). "
            f"Tried {len(candidates)} base URL(s); last err: {last_exc}",
            status_code=None,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_json(response: httpx.Response) -> Any | None:
    try:
        return response.json()
    except (ValueError, TypeError):
        return None


def _coerce_int(value: Any) -> int:
    if value is None:
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _extract_message_content(message: Any) -> str:
    """Pull a plain-string content from an OpenAI-shape ``message``.

    The Anthropic/HybrIE engines may return content as a list of parts
    (``{"type": "text", "text": "..."}``); the OpenAI ``Chat.choices[].
    message.content`` contract is a single string, so we concat parts.
    """
    if isinstance(message, dict):
        content = message.get("content")
    else:
        content = None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    pieces.append(text)
        return "".join(pieces)
    return ""


def _parse_completion_response(
    response: httpx.Response,
    *,
    latency_ms: int,
) -> HybrieCompletionResult:
    body = _safe_json(response)
    if not isinstance(body, dict):
        raise HybrieInferenceError(
            f"HybrIE response was not JSON object: {(response.text or '')[:200]}",
            status_code=response.status_code,
            payload=body,
        )
    response_id = str(body.get("id") or "")
    choices: Iterable[Any] = body.get("choices") or []
    content = ""
    finish_reason = "stop"
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        content = _extract_message_content(first.get("message"))
        fr = first.get("finish_reason")
        if isinstance(fr, str) and fr:
            finish_reason = fr

    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    input_tokens = _coerce_int(usage.get("prompt_tokens"))
    output_tokens = _coerce_int(usage.get("completion_tokens"))

    return HybrieCompletionResult(
        response_id=response_id,
        content=content,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        finish_reason=finish_reason,
        raw=body,
    )


__all__ = [
    "HybrieCompletionResult",
    "HybrieInferenceClient",
    "HybrieInferenceError",
    "HybrieStreamChunk",
    "HybrieStreamingUnsupported",
]
