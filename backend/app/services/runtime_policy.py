"""Runtime policy registry for capability execution lane decisions.

Formalizes per-domain, per-mode-context rules that control whether sandbox
execution is allowed, tool loop budgets, and other runtime constraints.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

OpsDomain = Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]
ModeContext = Literal["workspace", "task", "swipe", "list", "board", "setup"]
ExecutionLane = Literal["sandbox", "direct", "auto"]


@dataclass(frozen=True)
class RuntimePolicy:
    """Policy for a domain + mode_context combination."""

    domain: OpsDomain
    mode_context: ModeContext
    default_lane: ExecutionLane
    sandbox_allowed: bool
    max_tool_turns: int = 10
    token_budget: int = 100_000
    requires_business_profile: bool = True
    allowed_capability_kinds: tuple[str, ...] = ("query", "action", "ui")


# ---------------------------------------------------------------------------
# Policy table
# ---------------------------------------------------------------------------

RUNTIME_POLICIES: dict[tuple[str, str], RuntimePolicy] = {
    # Finance — no sandbox
    ("finance_ops", "workspace"): RuntimePolicy(domain="finance_ops", mode_context="workspace", default_lane="direct", sandbox_allowed=False, max_tool_turns=8),
    ("finance_ops", "task"): RuntimePolicy(domain="finance_ops", mode_context="task", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("finance_ops", "swipe"): RuntimePolicy(domain="finance_ops", mode_context="swipe", default_lane="direct", sandbox_allowed=False, max_tool_turns=3),
    ("finance_ops", "setup"): RuntimePolicy(domain="finance_ops", mode_context="setup", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("finance_ops", "list"): RuntimePolicy(domain="finance_ops", mode_context="list", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("finance_ops", "board"): RuntimePolicy(domain="finance_ops", mode_context="board", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    # Growth — no sandbox
    ("growth_ops", "workspace"): RuntimePolicy(domain="growth_ops", mode_context="workspace", default_lane="direct", sandbox_allowed=False, max_tool_turns=8),
    ("growth_ops", "task"): RuntimePolicy(domain="growth_ops", mode_context="task", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("growth_ops", "board"): RuntimePolicy(domain="growth_ops", mode_context="board", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("growth_ops", "setup"): RuntimePolicy(domain="growth_ops", mode_context="setup", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("growth_ops", "list"): RuntimePolicy(domain="growth_ops", mode_context="list", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("growth_ops", "swipe"): RuntimePolicy(domain="growth_ops", mode_context="swipe", default_lane="direct", sandbox_allowed=False, max_tool_turns=3),
    # Engineering — sandbox allowed for workspace and task
    ("engineering_ops", "workspace"): RuntimePolicy(domain="engineering_ops", mode_context="workspace", default_lane="auto", sandbox_allowed=True, max_tool_turns=15, token_budget=150_000),
    ("engineering_ops", "task"): RuntimePolicy(domain="engineering_ops", mode_context="task", default_lane="auto", sandbox_allowed=True, max_tool_turns=10),
    ("engineering_ops", "setup"): RuntimePolicy(domain="engineering_ops", mode_context="setup", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("engineering_ops", "list"): RuntimePolicy(domain="engineering_ops", mode_context="list", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("engineering_ops", "board"): RuntimePolicy(domain="engineering_ops", mode_context="board", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("engineering_ops", "swipe"): RuntimePolicy(domain="engineering_ops", mode_context="swipe", default_lane="direct", sandbox_allowed=False, max_tool_turns=3),
    # Legal — direct browser/business workflow by default
    ("legal_ops", "workspace"): RuntimePolicy(domain="legal_ops", mode_context="workspace", default_lane="direct", sandbox_allowed=False, max_tool_turns=8),
    ("legal_ops", "task"): RuntimePolicy(domain="legal_ops", mode_context="task", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("legal_ops", "board"): RuntimePolicy(domain="legal_ops", mode_context="board", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("legal_ops", "setup"): RuntimePolicy(domain="legal_ops", mode_context="setup", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("legal_ops", "list"): RuntimePolicy(domain="legal_ops", mode_context="list", default_lane="direct", sandbox_allowed=False, max_tool_turns=5),
    ("legal_ops", "swipe"): RuntimePolicy(domain="legal_ops", mode_context="swipe", default_lane="direct", sandbox_allowed=False, max_tool_turns=3),
}

_DEFAULT_POLICY = RuntimePolicy(
    domain="finance_ops",
    mode_context="workspace",
    default_lane="direct",
    sandbox_allowed=False,
    max_tool_turns=5,
)

# Maps bare caller domain strings to registry keys
_DOMAIN_ALIASES: dict[str, str] = {
    "finance": "finance_ops",
    "growth": "growth_ops",
    "engineering": "engineering_ops",
    "legal": "legal_ops",
}


def _normalize_domain(domain: str) -> str:
    d = domain.strip().lower()
    return _DOMAIN_ALIASES.get(d, d)


def get_runtime_policy(domain: str, mode_context: str | None = None) -> RuntimePolicy:
    """Look up the runtime policy for a domain + mode_context pair."""
    key = (_normalize_domain(domain), (mode_context or "workspace").strip().lower())
    return RUNTIME_POLICIES.get(key, _DEFAULT_POLICY)


def is_sandbox_allowed(domain: str, mode_context: str | None = None) -> bool:
    """Quick check if sandbox execution is allowed."""
    return get_runtime_policy(domain, mode_context).sandbox_allowed
