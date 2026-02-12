from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Dict, List, Optional, Protocol


@dataclass
class CleanupStats:
    leases_reset: int = 0
    tasks_promoted: int = 0
    events_emitted: int = 0


@dataclass
class DomainLease:
    task_id: str
    lease_id: Optional[str] = None
    attempt: int = 0
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RunOutcome:
    status: str
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    retryable: bool = False


@dataclass
class UpstreamHealth:
    healthy: bool
    reason: Optional[str] = None
    agents: List[str] = field(default_factory=list)
    error_code: Optional[str] = None
    retryable: bool = True
    availability_state: str = "ready"
    checked_at: Optional[datetime] = None


@dataclass
class ActionState:
    id: str
    session_id: str
    type: str
    params: Dict[str, Any]
    status: str = "pending"
    output: str = ""
    error_output: str = ""
    exit_code: Optional[int] = None
    result: Any = None
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "params": self.params,
            "status": self.status,
            "output": self.output or None,
            "errorOutput": self.error_output or None,
            "exitCode": self.exit_code,
            "result": self.result,
            "error": self.error,
            "startedAt": self.started_at.isoformat() if self.started_at else None,
            "completedAt": self.completed_at.isoformat() if self.completed_at else None,
            "durationMs": self.duration_ms,
        }


@dataclass
class SessionState:
    id: str
    user_id: str
    chat_session_id: str
    sandbox_session_id: str
    working_directory: str
    execution_target: str = "cloud"
    permission_profile: str = "default"
    client_platform: str = "desktop"
    status: str = "initializing"
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_activity_at: datetime = field(default_factory=datetime.utcnow)
    expires_at: datetime = field(default_factory=lambda: datetime.utcnow() + timedelta(minutes=30))
    action_history_ids: List[str] = field(default_factory=list)
    current_action_id: Optional[str] = None
    error_message: Optional[str] = None
    subscribers: List[asyncio.Queue] = field(default_factory=list)
    environment: Dict[str, Any] = field(default_factory=dict)

    def to_summary_dict(self) -> Dict[str, Any]:
        git_status = self.environment.get("gitStatus") if isinstance(self.environment, dict) else None
        return {
            "id": self.id,
            "chatSessionId": self.chat_session_id,
            "status": self.status,
            "workingDirectory": self.working_directory,
            "executionTarget": self.execution_target,
            "permissionProfile": self.permission_profile,
            "clientPlatform": self.client_platform,
            "gitBranch": git_status.get("branch") if isinstance(git_status, dict) else None,
            "lastActivityAt": self.last_activity_at.isoformat(),
        }

    def to_detail_dict(self, current_action: Optional[ActionState], history: List[ActionState]) -> Dict[str, Any]:
        return {
            "id": self.id,
            "chatSessionId": self.chat_session_id,
            "status": self.status,
            "executionTarget": self.execution_target,
            "permissionProfile": self.permission_profile,
            "clientPlatform": self.client_platform,
            "environment": self.environment or {"workingDirectory": self.working_directory, "runtimes": {}},
            "currentAction": current_action.to_dict() if current_action else None,
            "actionHistory": [item.to_dict() for item in history],
            "errorMessage": self.error_message,
            "createdAt": self.created_at.isoformat(),
            "lastActivityAt": self.last_activity_at.isoformat(),
            "expiresAt": self.expires_at.isoformat(),
        }


class DurableQueueAdapter(Protocol):
    name: str

    async def startup(self) -> None:
        ...

    async def claim(self, requested_task_id: str | None, run_ctx: dict) -> DomainLease | None:
        ...

    async def execute(self, lease: DomainLease, ctx: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
        ...

    async def heartbeat(self, lease: DomainLease) -> bool:
        ...

    async def finalize(self, lease: DomainLease, outcome: RunOutcome) -> None:
        ...

    async def cleanup_tick(self) -> CleanupStats:
        ...


class InteractiveSessionAdapter(Protocol):
    name: str

    async def health(self, force: bool = False) -> UpstreamHealth:
        ...

    async def create_session(
        self,
        user_id: str,
        chat_session_id: str,
        cwd: str,
        execution_target: str,
        permission_profile: str,
        permission_mode: str,
        client_platform: str,
    ) -> SessionState:
        ...

    async def execute_action(self, session: SessionState, action: ActionState) -> None:
        ...

    async def stream_events(
        self,
        sandbox_session_id: str,
        prompt: str,
        timeout_s: int,
    ) -> AsyncIterator[Dict[str, Any]]:
        ...

    async def keepalive(self, session: SessionState) -> None:
        ...

    async def terminate(self, session: SessionState) -> None:
        ...
