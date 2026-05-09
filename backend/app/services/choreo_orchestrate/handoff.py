"""Handoff + Verifier verdict schema.

A Handoff is exactly one task's structured final report — what the worker
or verifier produced, plus the metadata needed for downstream tasks to
build on it. Mirrors the `## Status / ## Branch / ## What I did / ## Notes`
shape from Cursor's plugin so we can lift their planner prompts later.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class HandoffStatus(str, enum.Enum):
    """Worker self-reported outcome.

    The runner persists the worker's value verbatim. `failure` is reserved
    for the runner's *synthetic* postmortem written when a worker dies
    without producing its own handoff.
    """

    SUCCESS = "success"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    ERROR = "error"
    FAILURE = "failure"


class VerifierVerdict(str, enum.Enum):
    """Verdict shape lifted directly from Cursor's plugin so we don't
    invent a parallel taxonomy. `domain_evidence` (carried in
    Handoff.evidence) lets domains attach their own structured proofs.
    """

    LIVE_UI_VERIFIED = "live-ui-verified"
    UNIT_TEST_VERIFIED = "unit-test-verified"
    TYPE_CHECK_ONLY = "type-check-only"
    VERIFIER_BLOCKED = "verifier-blocked"
    VERIFIER_FAILED = "verifier-failed"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Handoff(BaseModel):
    """Structured return value of one Task execution.

    `target` is the task this handoff describes. For verifier handoffs the
    `verdict` field is set and `target` still names the verifier task —
    the verifier's *target worker* is recoverable via Plan.task(name).verifies.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    session_id: str = Field(min_length=1)
    target: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    status: HandoffStatus
    summary: str = ""
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)

    verdict: VerifierVerdict | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)

    failure_mode: str | None = None
    error_text: str | None = None

    started_at: datetime = Field(default_factory=_utcnow)
    finished_at: datetime = Field(default_factory=_utcnow)

    @property
    def is_terminal_success(self) -> bool:
        """True for a clean run a planner can build on without retry."""
        return self.status is HandoffStatus.SUCCESS

    @property
    def is_retryable_failure(self) -> bool:
        return self.status in (HandoffStatus.ERROR, HandoffStatus.FAILURE)
