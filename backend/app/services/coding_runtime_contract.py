from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, Literal, Optional, Protocol

UniversalEvent = Dict[str, Any]
CodingIntent = Literal[
    "repo_orientation",
    "root_cause_analysis",
    "implementation",
    "refactor",
    "test_and_verify",
    "review_and_diff",
    "git_delivery",
    "connector_use",
]
ChatMode = Literal["ops", "workspace"]


@dataclass(frozen=True)
class CodingRuntimeSessionRequest:
    session_id: str
    chat_mode: ChatMode
    ops_domain: str
    cwd: str
    user_id: str
    business_profile_id: str
    permission_mode: str = "prompt"
    coding_intent: Optional[CodingIntent] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "sessionId": self.session_id,
            "chatMode": self.chat_mode,
            "opsDomain": self.ops_domain,
            "cwd": self.cwd,
            "userId": self.user_id,
            "businessProfileId": self.business_profile_id,
            "permissionMode": self.permission_mode,
            "metadata": dict(self.metadata),
        }
        if self.coding_intent:
            payload["metadata"]["codingIntent"] = self.coding_intent
        return payload


@dataclass(frozen=True)
class CodingRuntimeMessageRequest:
    message: str
    system_prompt: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "message": self.message,
            "metadata": dict(self.metadata),
        }
        if self.system_prompt:
            payload["systemPrompt"] = self.system_prompt
        return payload


@dataclass(frozen=True)
class CodingRuntimePermissionReply:
    decision: Literal["allow", "deny"]
    updated_input: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"decision": self.decision}
        if self.updated_input is not None:
            payload["updatedInput"] = dict(self.updated_input)
        if self.reason:
            payload["reason"] = self.reason
        return payload


class CodingRuntimeClientProtocol(Protocol):
    def is_configured(self) -> bool: ...

    async def health(self) -> Dict[str, Any]: ...

    async def create_session(
        self,
        request: CodingRuntimeSessionRequest,
    ) -> Dict[str, Any]: ...

    async def get_session(self, session_id: str) -> Dict[str, Any]: ...

    async def delete_session(self, session_id: str) -> None: ...

    async def interrupt(self, session_id: str) -> Dict[str, Any]: ...

    async def send_message(
        self,
        session_id: str,
        request: CodingRuntimeMessageRequest,
    ) -> Dict[str, Any]: ...

    async def reply_permission(
        self,
        session_id: str,
        request_id: str,
        reply: CodingRuntimePermissionReply,
    ) -> Dict[str, Any]: ...

    async def stream_events(
        self,
        session_id: str,
        *,
        offset: int = 0,
    ) -> AsyncIterator[UniversalEvent]: ...
