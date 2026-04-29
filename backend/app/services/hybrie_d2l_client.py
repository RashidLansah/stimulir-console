"""Client for HybrIE's local D2L/internalization API.

This client intentionally uses the existing HybrIE HTTP surface instead of
inventing a second protocol. It only supports the local GPU D2L path and keeps
artifact metadata anchored on HybrIE's adapter registry.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.services.hybrie_endpoints import resolve_hybrie_base_urls


class HybrieD2LError(RuntimeError):
    """Raised when HybrIE D2L generation or registry lookup fails."""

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


@dataclass(frozen=True)
class HybrieD2LInternalizeResult:
    adapter_id: str
    adapter_version: str
    model: str
    doc_sha256: str
    target_modules: list[str]
    expires_at: str | None
    backends: list[dict[str, Any]]
    chat_hints: dict[str, Any]


@dataclass(frozen=True)
class HybrieAdapterRecord:
    adapter_id: str
    adapter_version: str
    base_model: str
    rank: int
    alpha: float
    target_modules: list[str]
    artifact_ref: str
    checksum: str | None
    created_at: str | None
    backend_states: dict[str, Any]
    raw: dict[str, Any]


class HybrieD2LClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 1200.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = resolve_hybrie_base_urls(base_url or settings.HYBRIE_API_URL)[0]
        self.api_key = (api_key if api_key is not None else settings.HYBRIE_API_KEY) or ""
        self.timeout_seconds = float(timeout_seconds)
        self.transport = transport

    async def internalize_document(
        self,
        *,
        document_text: str,
        name: str | None = None,
        session_key: str | None = None,
        ttl_seconds: int | None = None,
        pin: bool = False,
        execution_mode: str | None = None,
        preferred_peer_id: str | None = None,
    ) -> HybrieD2LInternalizeResult:
        # HybrIE's internalization endpoint only supports the local lane today.
        # Peer selection is handled by the target base URL and/or peer hint
        # header, not by the execution_mode body field.
        payload: dict[str, Any] = {
            "document_text": document_text,
            "execution_mode": "local",
            "pin": bool(pin),
        }
        if name:
            payload["name"] = name
        if session_key:
            payload["session_key"] = session_key
        if ttl_seconds:
            payload["ttl_seconds"] = int(ttl_seconds)

        headers: dict[str, str] = {}
        normalized_preferred_peer_id = str(preferred_peer_id or "").strip()
        if normalized_preferred_peer_id:
            headers["X-Hybrie-Preferred-Peer-Id"] = normalized_preferred_peer_id

        data = await self._request_json(
            "POST",
            "/v1/d2l/internalize",
            json=payload,
            headers=headers,
        )
        return HybrieD2LInternalizeResult(
            adapter_id=str(data.get("adapter_id") or "").strip(),
            adapter_version=str(data.get("adapter_version") or "").strip(),
            model=str(data.get("model") or "").strip(),
            doc_sha256=str(data.get("doc_sha256") or "").strip(),
            target_modules=[str(item) for item in (data.get("target_modules") or [])],
            expires_at=(str(data.get("expires_at")) if data.get("expires_at") else None),
            backends=list(data.get("backends") or []),
            chat_hints=dict(data.get("chat_hints") or {}),
        )

    async def push_conditioning(
        self,
        *,
        adapter_id: str,
        source_document: str,
        scope_type: str | None = None,
        scope_key: str | None = None,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Push adapter conditioning to HybrIE for cloud inference.

        Used when a desktop peer generates an adapter locally and needs
        the cloud HybrIE to condition cloud LLM responses with the
        adapter's source material.
        """
        payload: dict[str, Any] = {
            "adapter_id": adapter_id,
            "source_document": source_document,
        }
        if scope_type:
            payload["scope_type"] = scope_type
        if scope_key:
            payload["scope_key"] = scope_key
        if ttl_seconds:
            payload["ttl_seconds"] = int(ttl_seconds)
        return await self._request_json("POST", "/v1/d2l/conditioning", json=payload)

    async def get_adapter(self, adapter_id: str) -> HybrieAdapterRecord:
        data = await self._request_json("GET", f"/v1/adapters/{adapter_id}")
        return self._parse_adapter_record(data, adapter_id=adapter_id)

    async def register_adapter(
        self,
        *,
        adapter_id: str,
        base_model: str,
        rank: int,
        alpha: float,
        target_modules: list[str],
        artifact_ref: str,
        checksum: str | None = None,
        version: str | None = None,
        pinned: bool = False,
    ) -> HybrieAdapterRecord:
        data = await self._request_json(
            "POST",
            "/v1/adapters",
            json={
                "id": adapter_id,
                "version": version,
                "base_model": base_model,
                "rank": int(rank),
                "alpha": float(alpha),
                "target_modules": [str(item) for item in target_modules],
                "artifact_ref": artifact_ref,
                "checksum": checksum,
                "pinned": bool(pinned),
            },
        )
        return self._parse_adapter_record(data, adapter_id=adapter_id)

    async def adapter_status(self) -> dict[str, Any]:
        return await self._request_json("GET", "/v1/adapters/status")

    def _parse_adapter_record(self, data: dict[str, Any], *, adapter_id: str) -> HybrieAdapterRecord:
        spec = dict(data.get("spec") or {})
        return HybrieAdapterRecord(
            adapter_id=str(spec.get("id") or adapter_id).strip(),
            adapter_version=str(spec.get("version") or "").strip(),
            base_model=str(spec.get("base_model") or "").strip(),
            rank=int(spec.get("rank") or 0),
            alpha=float(spec.get("alpha") or 0.0),
            target_modules=[str(item) for item in (spec.get("target_modules") or [])],
            artifact_ref=str(spec.get("artifact_ref") or "").strip(),
            checksum=(str(spec.get("checksum")).strip() if spec.get("checksum") else None),
            created_at=(str(spec.get("created_at")) if spec.get("created_at") else None),
            backend_states=dict(data.get("backends") or {}),
            raw=data,
        )

    async def _request_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.api_key:
            headers.setdefault("Authorization", f"Bearer {self.api_key}")
        timeout = kwargs.pop("timeout", self.timeout_seconds)
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers=headers,
            transport=self.transport,
        ) as client:
            try:
                response = await client.request(method, path, **kwargs)
            except httpx.HTTPError as exc:  # noqa: PERF203
                raise HybrieD2LError(f"HybrIE request failed: {exc}") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise HybrieD2LError(
                f"HybrIE returned invalid JSON for {method} {path}: {response.text[:500]}"
            ) from exc
        if response.is_success:
            if not isinstance(payload, dict):
                raise HybrieD2LError(f"HybrIE returned unexpected payload for {method} {path}")
            return payload

        error_message = None
        if isinstance(payload, dict):
            error_block = payload.get("error")
            if isinstance(error_block, dict):
                error_message = error_block.get("message") or error_block.get("type")
        if not error_message:
            error_message = response.text[:500] or f"status={response.status_code}"
        raise HybrieD2LError(
            f"HybrIE {method} {path} failed: {error_message}",
            status_code=response.status_code,
            payload=payload,
        )


async def resolve_peer_hybrie_base_url(
    *,
    peer_id: str,
    candidates: list[str] | None = None,
    timeout_seconds: float = 5.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    normalized_peer_id = str(peer_id or "").strip()
    if not normalized_peer_id:
        return None

    candidate_urls = candidates or resolve_hybrie_base_urls()
    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
        for base_url in candidate_urls:
            normalized_base_url = str(base_url or "").strip().rstrip("/")
            if not normalized_base_url:
                continue
            try:
                response = await client.get(f"{normalized_base_url}/v1/node-id")
            except httpx.HTTPError:
                continue
            if not response.is_success:
                continue
            try:
                payload = response.json()
            except ValueError:
                continue
            if not isinstance(payload, dict):
                continue
            node_id = str(payload.get("node_id") or "").strip()
            if node_id == normalized_peer_id:
                return normalized_base_url
    return None
