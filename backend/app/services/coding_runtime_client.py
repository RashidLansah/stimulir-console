from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, Optional, Set

import httpx

from app.core.config import settings
from app.services.coding_runtime_contract import (
    CodingRuntimeMessageRequest,
    CodingRuntimePermissionReply,
    CodingRuntimeSessionRequest,
    UniversalEvent,
)


class CodingRuntimeClientError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        payload: Optional[Any] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class CodingRuntimeClient:
    """HTTP client for the backend-embedded Agent OS runtime compatibility API."""

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        stream_timeout_seconds: Optional[float] = None,
    ) -> None:
        self._base_url = str(
            base_url
            or getattr(settings, "CODE_RUNTIME_BASE_URL", "")
            or ""
        ).rstrip("/")
        self._api_key = str(
            api_key
            or getattr(settings, "CODE_RUNTIME_API_KEY", "")
            or ""
        ).strip()
        self._timeout_seconds = float(
            timeout_seconds
            or getattr(settings, "CODE_RUNTIME_TIMEOUT_SECONDS", 0)
            or 90
        )
        self._stream_timeout_seconds = float(
            stream_timeout_seconds
            or getattr(settings, "CODE_RUNTIME_STREAM_TIMEOUT_SECONDS", 0)
            or max(self._timeout_seconds, 900)
        )

    def is_configured(self) -> bool:
        return bool(self._base_url)

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    @staticmethod
    def _parse_sse_payload(line: str) -> Optional[UniversalEvent]:
        raw = str(line or "").strip()
        if not raw or not raw.startswith("data:"):
            return None
        payload = raw[len("data:") :].strip()
        if not payload or payload == "[DONE]":
            return None
        parsed = json.loads(payload)
        if not isinstance(parsed, dict):
            raise CodingRuntimeClientError(
                "Coding runtime SSE payload must be a JSON object",
                payload=parsed,
            )
        return parsed

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        payload: Optional[Dict[str, Any]] = None,
        expected_statuses: Set[int],
        allow_empty: bool = False,
    ) -> Dict[str, Any]:
        if not self.is_configured():
            raise CodingRuntimeClientError("Coding runtime base URL is not configured")
        url = f"{self._base_url}{path}"
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            response = await client.request(
                method,
                url,
                headers=self._headers(),
                json=payload,
            )
        if response.status_code not in expected_statuses:
            body = response.text
            raise CodingRuntimeClientError(
                f"Coding runtime request failed: {response.status_code} {body}",
                status_code=response.status_code,
                payload=body,
            )
        if allow_empty and not response.content:
            return {}
        if not response.content:
            raise CodingRuntimeClientError(
                f"Coding runtime returned an empty response for {method} {path}",
                status_code=response.status_code,
            )
        parsed = response.json()
        if not isinstance(parsed, dict):
            raise CodingRuntimeClientError(
                f"Coding runtime returned a non-object JSON payload for {method} {path}",
                status_code=response.status_code,
                payload=parsed,
            )
        return parsed

    async def health(self) -> Dict[str, Any]:
        return await self._request_json("GET", "/health", expected_statuses={200})

    async def create_session(self, request: CodingRuntimeSessionRequest) -> Dict[str, Any]:
        return await self._request_json(
            "POST",
            "/v1/sessions",
            payload=request.to_payload(),
            expected_statuses={200, 201},
        )

    async def get_session(self, session_id: str) -> Dict[str, Any]:
        return await self._request_json(
            "GET",
            f"/v1/sessions/{session_id}",
            expected_statuses={200},
        )

    async def delete_session(self, session_id: str) -> None:
        await self._request_json(
            "DELETE",
            f"/v1/sessions/{session_id}",
            expected_statuses={200, 202, 204, 404},
            allow_empty=True,
        )

    async def interrupt(self, session_id: str) -> Dict[str, Any]:
        return await self._request_json(
            "POST",
            f"/v1/sessions/{session_id}/interrupt",
            payload={},
            expected_statuses={200, 202},
            allow_empty=True,
        )

    async def send_message(
        self,
        session_id: str,
        request: CodingRuntimeMessageRequest,
    ) -> Dict[str, Any]:
        return await self._request_json(
            "POST",
            f"/v1/sessions/{session_id}/messages",
            payload=request.to_payload(),
            expected_statuses={200, 202},
        )

    async def reply_permission(
        self,
        session_id: str,
        request_id: str,
        reply: CodingRuntimePermissionReply,
    ) -> Dict[str, Any]:
        return await self._request_json(
            "POST",
            f"/v1/sessions/{session_id}/permissions/{request_id}/reply",
            payload=reply.to_payload(),
            expected_statuses={200, 202},
            allow_empty=True,
        )

    async def stream_events(
        self,
        session_id: str,
        *,
        offset: int = 0,
        idle_timeout_seconds: Optional[float] = None,
    ) -> AsyncIterator[UniversalEvent]:
        """Stream SSE events from the coding runtime with a two-layer timeout.

        The outer ``httpx.Timeout`` caps the TOTAL wall-clock of the request
        (set to ``self._stream_timeout_seconds``, ~15 min default). The inner
        ``asyncio.wait_for`` around each ``__anext__`` enforces the maximum
        IDLE GAP between consecutive bytes — the failure mode where the
        TCP socket stays open but the runtime stops emitting (Pi stalled
        inside the V8 isolate, HybrIE-Pi loop hung, etc.).

        This pattern is borrowed from tradewatch's HybrIE streaming client,
        where it caught the exact ``"no chunk for Ns — stream idle"`` class
        of silent stalls that ``httpx.Timeout`` alone misses. ``wait_for``
        at the top level can't always cancel through ``aiter_lines``'s
        internal buffering, so we enforce idleness ourselves on every
        line read.

        Args:
            session_id: Runtime session identifier.
            offset: Resume from event sequence >= offset.
            idle_timeout_seconds: Max wall-clock gap between consecutive
                lines. Defaults to ``CODE_RUNTIME_STREAM_IDLE_SECONDS``
                or 60s. Set to None / <=0 to disable (legacy behaviour).
        """
        if not self.is_configured():
            raise CodingRuntimeClientError("Coding runtime base URL is not configured")
        url = f"{self._base_url}/v1/sessions/{session_id}/events/sse"
        stream_timeout = httpx.Timeout(
            self._stream_timeout_seconds,
            connect=min(self._timeout_seconds, 30.0),
            write=self._timeout_seconds,
            pool=self._timeout_seconds,
        )
        idle_seconds = self._resolve_idle_timeout(idle_timeout_seconds)
        async with httpx.AsyncClient(timeout=stream_timeout) as client:
            async with client.stream(
                "GET",
                url,
                headers={**self._headers(), "Accept": "text/event-stream"},
                params={"offset": int(offset)},
            ) as response:
                if response.status_code != 200:
                    body = await response.aread()
                    raise CodingRuntimeClientError(
                        f"Coding runtime stream request failed: {response.status_code} {body.decode('utf-8', errors='replace')}",
                        status_code=response.status_code,
                        payload=body.decode("utf-8", errors="replace"),
                    )
                if idle_seconds is None or idle_seconds <= 0:
                    async for line in response.aiter_lines():
                        parsed = self._parse_sse_payload(line)
                        if parsed is not None:
                            yield parsed
                    return

                line_iter = response.aiter_lines().__aiter__()
                while True:
                    try:
                        line = await asyncio.wait_for(
                            line_iter.__anext__(),
                            timeout=idle_seconds,
                        )
                    except StopAsyncIteration:
                        return
                    except asyncio.TimeoutError as exc:
                        raise CodingRuntimeClientError(
                            (
                                f"Coding runtime stream idle: no event received "
                                f"for {idle_seconds:.0f}s "
                                f"(session={session_id}). The runtime kept the "
                                "TCP socket open but stopped emitting — Pi or "
                                "the upstream LLM most likely stalled. "
                                "Treat as 'no visible output' and surface to the user."
                            ),
                            status_code=None,
                            payload={"sessionId": session_id, "idleSeconds": idle_seconds},
                        ) from exc
                    parsed = self._parse_sse_payload(line)
                    if parsed is not None:
                        yield parsed

    def _resolve_idle_timeout(self, override: Optional[float]) -> Optional[float]:
        """Pick the effective stream-idle timeout.

        Priority: caller override > ``CODE_RUNTIME_STREAM_IDLE_SECONDS`` >
        60s default. None / <=0 disables the idle guard.
        """
        if override is not None:
            return float(override)
        raw = getattr(settings, "CODE_RUNTIME_STREAM_IDLE_SECONDS", None)
        if raw is None or raw == "":
            return 60.0
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 60.0
