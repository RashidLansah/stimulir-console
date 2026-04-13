from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


@dataclass
class TranscriptTurn:
    id: str
    role: str
    transport: str
    content: str
    final: bool
    started_at: str
    completed_at: str | None = None
    artifact_ids: list[str] = field(default_factory=list)
    confirmation_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "transport": self.transport,
            "content": self.content,
            "final": self.final,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
            "artifactIds": list(self.artifact_ids),
            "confirmationId": self.confirmation_id,
        }


@dataclass
class ArtifactEnvelope:
    id: str
    mime_type: str
    title: str
    version: int
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "mimeType": self.mime_type,
            "title": self.title,
            "version": self.version,
            "payload": self.payload,
        }


@dataclass
class ConfirmationRequest:
    id: str
    title: str
    body: str
    approve_label: str
    reject_label: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "approveLabel": self.approve_label,
            "rejectLabel": self.reject_label,
            "metadata": self.metadata,
        }


@dataclass
class ActivityItem:
    id: str
    label: str
    state: str
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TutorState:
    visible: bool = False
    target_id: str | None = None
    instruction: str | None = None
    action: str = "idle"
    offset_x: int = 0
    offset_y: int = 0
    spotlight_padding: int = 14
    step_key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "visible": self.visible,
            "targetId": self.target_id,
            "instruction": self.instruction,
            "action": self.action,
            "offsetX": self.offset_x,
            "offsetY": self.offset_y,
            "spotlightPadding": self.spotlight_padding,
            "stepKey": self.step_key,
        }


@dataclass
class VoiceSession:
    session_id: str
    thread_id: str
    room_name: str
    business_profile_id: str | None
    ops_domain: str
    task_id: str | None
    context_id: str | None
    context: dict[str, Any]
    phase: str = "booting"
    transcript: list[TranscriptTurn] = field(default_factory=list)
    artifacts: list[ArtifactEnvelope] = field(default_factory=list)
    activity: list[ActivityItem] = field(default_factory=list)
    tutor: TutorState | None = None
    pending_confirmation: ConfirmationRequest | None = None
    last_error: str | None = None
    last_announced_tutor_step: str | None = None

    def to_state_snapshot(self) -> dict[str, Any]:
        return {
            "sessionId": self.session_id,
            "threadId": self.thread_id,
            "phase": self.phase,
            "transcript": [turn.to_dict() for turn in self.transcript],
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
            "activity": [item.to_dict() for item in self.activity],
            "tutor": self.tutor.to_dict() if self.tutor else None,
            "pendingConfirmation": (
                self.pending_confirmation.to_dict() if self.pending_confirmation else None
            ),
            "lastError": self.last_error,
        }
