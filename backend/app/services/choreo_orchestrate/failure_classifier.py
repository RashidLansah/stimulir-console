"""Failure-mode classifier.

Ports the heuristic from Cursor's `references/handoffs.md`:

  cap-hit       duration ≈ container max (60-80m for them; we use a ratio)
  oom           "out of memory" / "OOMKilled" / exit code 137
  network-drop  "fetch failed" / "ETIMEDOUT" / "ECONN" / "socket" / "dns"
  tool-error    "tool_use_failed" / "tool-error"
  unknown       anything else

Plus per-mode retry strategy: smaller-scope vs as-is vs swap-model vs
abandon-after-one. Pure function — no I/O, no Choreo dep — so it's
identical whether we're inside a `step.run` or a unit test.
"""
from __future__ import annotations

import enum
import re
from dataclasses import dataclass


class FailureMode(str, enum.Enum):
    CAP_HIT = "cap-hit"
    OOM = "oom"
    NETWORK_DROP = "network-drop"
    TOOL_ERROR = "tool-error"
    UNKNOWN = "unknown"


class RetryStrategy(str, enum.Enum):
    RETRY_SMALLER_SCOPE = "retry-smaller-scope"
    RETRY_AS_IS = "retry-as-is"
    RETRY_SWAP_MODEL = "retry-swap-model"
    RETRY_ONCE_THEN_ABANDON = "retry-once-then-abandon"


_RETRY_BY_MODE: dict[FailureMode, RetryStrategy] = {
    FailureMode.CAP_HIT: RetryStrategy.RETRY_SMALLER_SCOPE,
    FailureMode.OOM: RetryStrategy.RETRY_SMALLER_SCOPE,
    FailureMode.NETWORK_DROP: RetryStrategy.RETRY_AS_IS,
    FailureMode.TOOL_ERROR: RetryStrategy.RETRY_SWAP_MODEL,
    FailureMode.UNKNOWN: RetryStrategy.RETRY_ONCE_THEN_ABANDON,
}


@dataclass(frozen=True)
class FailureSignal:
    """All evidence we need to classify a failure.

    Decoupled from Python exception types so the spawner abstraction is
    free to surface failures from container exits, HTTP errors, or
    Choreo step rejections without leaking those types upward.
    """

    error_text: str = ""
    error_type: str = ""
    duration_seconds: float | None = None
    timeout_seconds: float | None = None
    exit_code: int | None = None


@dataclass(frozen=True)
class FailureClassification:
    mode: FailureMode
    retry_strategy: RetryStrategy
    reason: str


_OOM_PATTERNS = re.compile(
    r"out of memory|oomkilled|memoryerror|killed.*memory",
    re.IGNORECASE,
)
_NETWORK_PATTERNS = re.compile(
    r"fetch failed|etimedout|econnrefused|econnreset|socket hang up|"
    r"dns lookup|disconnect|connection (reset|aborted|refused)|"
    r"clientconnectorerror|asyncio\.timeouterror|httpx\.connecterror",
    re.IGNORECASE,
)
_TOOL_PATTERNS = re.compile(
    r"tool_use_failed|tool-error|invalid_tool_input|tool_call_failed",
    re.IGNORECASE,
)


def classify_failure(signal: FailureSignal) -> FailureClassification:
    """Map evidence about a failure to (mode, retry_strategy, reason).

    Order matters: OOM and exit-137 are checked before network because a
    115s tcp timeout that *also* says 'killed' should classify as OOM.
    Cap-hit is last among the structured checks so a clean OOM at the
    timeout boundary still classifies as OOM.
    """
    text = signal.error_text or ""
    exit_code = signal.exit_code

    if exit_code == 137 or _OOM_PATTERNS.search(text):
        return FailureClassification(
            mode=FailureMode.OOM,
            retry_strategy=_RETRY_BY_MODE[FailureMode.OOM],
            reason="exit code 137 or OOM signal in error text",
        )

    if _TOOL_PATTERNS.search(text) or _TOOL_PATTERNS.search(signal.error_type or ""):
        return FailureClassification(
            mode=FailureMode.TOOL_ERROR,
            retry_strategy=_RETRY_BY_MODE[FailureMode.TOOL_ERROR],
            reason="tool_use_failed signal",
        )

    if _NETWORK_PATTERNS.search(text) or _NETWORK_PATTERNS.search(signal.error_type or ""):
        return FailureClassification(
            mode=FailureMode.NETWORK_DROP,
            retry_strategy=_RETRY_BY_MODE[FailureMode.NETWORK_DROP],
            reason="connection / dns / timeout signal",
        )

    if (
        signal.duration_seconds is not None
        and signal.timeout_seconds is not None
        and signal.timeout_seconds > 0
        and signal.duration_seconds >= 0.85 * signal.timeout_seconds
    ):
        return FailureClassification(
            mode=FailureMode.CAP_HIT,
            retry_strategy=_RETRY_BY_MODE[FailureMode.CAP_HIT],
            reason=(
                f"duration {signal.duration_seconds:.0f}s ≥ 85% of "
                f"timeout {signal.timeout_seconds:.0f}s"
            ),
        )

    return FailureClassification(
        mode=FailureMode.UNKNOWN,
        retry_strategy=_RETRY_BY_MODE[FailureMode.UNKNOWN],
        reason="no matching signal",
    )
