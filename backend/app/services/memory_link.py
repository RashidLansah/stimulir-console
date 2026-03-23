"""
Stimulir Link — WebSocket tunnel for local hybrie-memory and future local hybrie inference.

Desktop Electron app spawns hybrie-memory locally and opens a WS tunnel to this service.
Backend proxies memory queries through the tunnel so the cloud webapp and mobile can
reach the user's local memory without direct network access.

Architecture:
  Desktop (hybrie-memory @ localhost:3100)
    └── WS tunnel ──▶ stimulir-console /api/v1/link/memory
                         └── LinkRegistry[business_profile_id] = ws
  Cloud backend MemoryQueryService
    └── checks LinkRegistry first, falls back to HYBRIE_MEMORY_URL
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


@dataclass
class LinkedEndpoint:
    ws: WebSocket
    business_profile_id: str
    user_id: str
    endpoint_type: str  # "memory" or "inference"
    connected_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)


class LinkRegistry:
    """In-memory registry of active linked endpoints per tenant."""

    def __init__(self) -> None:
        self._links: dict[str, LinkedEndpoint] = {}  # key = "{type}:{business_profile_id}"

    def _key(self, endpoint_type: str, business_profile_id: str) -> str:
        return f"{endpoint_type}:{business_profile_id}"

    def register(
        self,
        ws: WebSocket,
        business_profile_id: str,
        user_id: str,
        endpoint_type: str = "memory",
    ) -> None:
        key = self._key(endpoint_type, business_profile_id)
        self._links[key] = LinkedEndpoint(
            ws=ws,
            business_profile_id=business_profile_id,
            user_id=user_id,
            endpoint_type=endpoint_type,
        )
        logger.info(
            "Link registered: type=%s profile=%s user=%s",
            endpoint_type, business_profile_id, user_id,
        )

    def unregister(self, endpoint_type: str, business_profile_id: str) -> None:
        key = self._key(endpoint_type, business_profile_id)
        if key in self._links:
            del self._links[key]
            logger.info("Link unregistered: type=%s profile=%s", endpoint_type, business_profile_id)

    def get(self, endpoint_type: str, business_profile_id: str) -> LinkedEndpoint | None:
        key = self._key(endpoint_type, business_profile_id)
        return self._links.get(key)

    def is_linked(self, endpoint_type: str, business_profile_id: str) -> bool:
        return self._key(endpoint_type, business_profile_id) in self._links

    def active_links(self) -> list[dict[str, Any]]:
        return [
            {
                "endpoint_type": link.endpoint_type,
                "business_profile_id": link.business_profile_id,
                "user_id": link.user_id,
                "connected_at": link.connected_at,
                "last_heartbeat": link.last_heartbeat,
            }
            for link in self._links.values()
        ]

    async def proxy_request(
        self,
        endpoint_type: str,
        business_profile_id: str,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any] | None:
        """Proxy an HTTP-like request through the WS tunnel to the linked endpoint."""
        link = self.get(endpoint_type, business_profile_id)
        if link is None:
            return None

        request_id = f"{int(time.time() * 1000)}"
        envelope = {
            "type": "proxy_request",
            "request_id": request_id,
            "method": method,
            "path": path,
            "body": body,
        }

        try:
            await link.ws.send_json(envelope)
            # Wait for response with matching request_id
            response = await asyncio.wait_for(
                _wait_for_response(link.ws, request_id),
                timeout=timeout,
            )
            return response
        except asyncio.TimeoutError:
            logger.warning("Link proxy timeout: type=%s profile=%s path=%s", endpoint_type, business_profile_id, path)
            return None
        except Exception as exc:
            logger.warning("Link proxy failed: %s", exc)
            self.unregister(endpoint_type, business_profile_id)
            return None


async def _wait_for_response(ws: WebSocket, request_id: str) -> dict[str, Any]:
    """Read WS messages until we get the response matching request_id."""
    while True:
        data = await ws.receive_json()
        if data.get("type") == "proxy_response" and data.get("request_id") == request_id:
            return data.get("response", {})
        if data.get("type") == "heartbeat":
            continue  # skip heartbeats while waiting


# Global singleton
link_registry = LinkRegistry()
