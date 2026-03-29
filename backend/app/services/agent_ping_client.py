import httpx
from typing import Any, Dict, List, Optional

from app.core.config import settings


class AgentPingClient:
    def __init__(self, base_url: Optional[str] = None, token: Optional[str] = None):
        self.base_url = base_url or settings.AGENT_PING_SERVER_URL
        self.token = token or settings.AGENT_PING_TOKEN

    def _headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.token:
            headers["X-Agent-Ping-Token"] = self.token
        return headers

    async def send_message(
        self,
        session_key: str,
        text: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        channel: Optional[str] = None,
        account_id: Optional[str] = None,
        peer_id: Optional[str] = None,
        reply_to: Optional[str] = None,
        blocks: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        payload = {
            "session_key": session_key,
            "text": text,
            "attachments": attachments or [],
            "channel": channel,
            "account_id": account_id,
            "peer_id": peer_id,
            "reply_to": reply_to,
        }
        if blocks:
            payload["blocks"] = blocks
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{self.base_url}/v1/messages/send",
                json=payload,
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def list_sessions(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/v1/sessions",
                params={"limit": limit, "offset": offset},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def get_session(self, session_key: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/v1/sessions/{session_key}",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def get_messages(self, session_key: str, limit: int = 200, offset: int = 0) -> List[Dict[str, Any]]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/v1/sessions/{session_key}/messages",
                params={"limit": limit, "offset": offset},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def get_channel_identities(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/v1/channels/identities",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def get_whatsapp_status(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/v1/channels/whatsapp/status",
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def start_whatsapp_link(self, force: bool = False) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{self.base_url}/v1/channels/whatsapp/link",
                json={"force": force},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    async def logout_whatsapp(self) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{self.base_url}/v1/channels/whatsapp/logout",
                json={},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()
