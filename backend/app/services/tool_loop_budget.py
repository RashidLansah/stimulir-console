"""Token budget tracking and scope narrowing for the native tool loop.

Tracks cumulative token usage across tool turns and manages scope
evolution as the conversation narrows through capability results.
"""

from __future__ import annotations

from typing import Any

from app.services.prompt_assembly import estimate_tokens


class ToolLoopBudget:
    """Tracks cumulative token usage across tool turns.

    Maintains a running total of tokens consumed by each tool turn
    and provides signals to halt the loop before exhausting the
    context window.

    Usage::

        budget = ToolLoopBudget(max_tokens=100_000)

        for turn_number, call in enumerate(tool_calls):
            if budget.should_stop():
                break
            result = execute(call)
            budget.record_turn(
                turn=turn_number,
                capability_key=call.name,
                input_tokens=count_input(call),
                output_tokens=count_output(result),
            )
    """

    def __init__(self, max_tokens: int = 100_000) -> None:
        self.max_tokens = max_tokens
        self.consumed_tokens: int = 0
        self.turn_token_log: list[dict[str, Any]] = []

    def record_turn(
        self,
        *,
        turn: int,
        capability_key: str,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        """Record token usage for a completed tool turn.

        Args:
            turn: Zero-based turn index within the loop.
            capability_key: The capability that was invoked (e.g. ``"get_task"``).
            input_tokens: Tokens consumed by the request (prompt + tool defs).
            output_tokens: Tokens consumed by the model response.
        """
        total = input_tokens + output_tokens
        self.consumed_tokens += total
        self.turn_token_log.append({
            "turn": turn,
            "capability": capability_key,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total": total,
            "cumulative": self.consumed_tokens,
        })

    @property
    def remaining_tokens(self) -> int:
        """Tokens still available before hitting the hard cap."""
        return max(0, self.max_tokens - self.consumed_tokens)

    @property
    def budget_exhausted(self) -> bool:
        """True if less than 10 % of the budget remains.

        The 10 % threshold provides a safety margin so the final
        response can still be generated without truncation.
        """
        return self.remaining_tokens < (self.max_tokens * 0.1)

    def should_stop(self) -> bool:
        """Check whether the loop should halt due to budget exhaustion."""
        return self.budget_exhausted

    def estimate_next_turn(self, prompt_text: str) -> int:
        """Estimate the input token cost of the next turn.

        Useful for pre-flight checks before committing to a turn.

        Args:
            prompt_text: The assembled prompt that would be sent.

        Returns:
            Estimated token count via :func:`estimate_tokens`.
        """
        return estimate_tokens(prompt_text)

    def can_afford(self, prompt_text: str, *, output_margin: int = 1024) -> bool:
        """Return True if the budget can likely cover one more turn.

        Args:
            prompt_text: The prompt that would be sent.
            output_margin: Token headroom reserved for the model's reply.
        """
        estimated_input = self.estimate_next_turn(prompt_text)
        return (estimated_input + output_margin) <= self.remaining_tokens

    def summary(self) -> dict[str, Any]:
        """Return a summary of token usage for observability / logging."""
        return {
            "max_tokens": self.max_tokens,
            "consumed_tokens": self.consumed_tokens,
            "remaining_tokens": self.remaining_tokens,
            "budget_exhausted": self.budget_exhausted,
            "turns": len(self.turn_token_log),
            "log": list(self.turn_token_log),
        }


# ---------------------------------------------------------------------------
# Scope narrowing
# ---------------------------------------------------------------------------

# Capability keys that are known to produce narrowing side-effects.
# Only these keys are evaluated -- unknown capabilities leave scope unchanged.
_NARROWING_CAPABILITIES: frozenset[str] = frozenset({
    "get_task",
    "list_tasks",
    "get_growth_signal",
    "get_growth_lead",
    "connect_integration",
    "connect_mail_oauth",
})


def narrow_scope(
    current_scope: dict[str, Any],
    capability_key: str,
    capability_result: dict[str, Any],
) -> dict[str, Any]:
    """Narrow the capability scope based on a tool turn's result.

    After certain capabilities execute successfully the scope gains
    specificity that allows downstream tool definitions to be filtered
    or pre-populated:

    * ``get_task``                  -- scope gains ``taskId``
    * ``list_tasks`` (single hit)  -- scope gains ``taskId``
    * ``get_growth_signal``        -- scope gains ``signalId``
    * ``get_growth_lead``          -- scope gains ``leadId``
    * ``connect_integration``      -- scope gains ``activeProvider``
    * ``connect_mail_oauth``       -- scope gains ``activeProvider``

    The function is **conservative**: it only narrows when the result
    contains unambiguous identifying data.  It never removes keys that
    are already present in the scope.

    Returns:
        A **new** scope dict (the input is not mutated).
    """
    # Fast path: skip work for capabilities that cannot narrow.
    if capability_key not in _NARROWING_CAPABILITIES:
        return dict(current_scope)

    narrowed: dict[str, Any] = dict(current_scope)
    data: dict[str, Any] = capability_result.get("data") or {}

    if capability_key == "get_task":
        task: dict[str, Any] = data.get("task") or {}
        task_id = _extract_id(task, "id")
        if task_id:
            narrowed["taskId"] = task_id

    elif capability_key == "list_tasks":
        tasks: list[dict[str, Any]] = data.get("tasks") or []
        count: int = data.get("count", len(tasks))
        # Only narrow when the result is unambiguously a single task.
        if count == 1 and len(tasks) == 1:
            task_id = _extract_id(tasks[0], "id")
            if task_id:
                narrowed["taskId"] = task_id

    elif capability_key == "get_growth_signal":
        signal: dict[str, Any] = data.get("signal") or {}
        signal_id = _extract_id(signal, "id")
        if signal_id:
            narrowed["signalId"] = signal_id

    elif capability_key == "get_growth_lead":
        lead: dict[str, Any] = data.get("lead") or {}
        lead_id = _extract_id(lead, "id")
        if lead_id:
            narrowed["leadId"] = lead_id

    elif capability_key in ("connect_integration", "connect_mail_oauth"):
        provider = str(data.get("provider") or "").strip()
        if provider:
            narrowed["activeProvider"] = provider

    return narrowed


def _extract_id(entity: dict[str, Any], key: str) -> str:
    """Safely extract a non-empty string id from a dict.

    Returns the stripped string value or an empty string if the key
    is missing, ``None``, or blank.
    """
    raw = entity.get(key)
    if raw is None:
        return ""
    text = str(raw).strip()
    return text


# ---------------------------------------------------------------------------
# Tool definition refresh
# ---------------------------------------------------------------------------

def refresh_tool_definitions(
    narrowed_scope: dict[str, Any],
    current_user: dict[str, Any],
) -> list[dict[str, Any]]:
    """Re-export tool definitions for the narrowed scope.

    Called between tool turns so the model sees only capabilities
    valid for the current (narrowed) scope.  This is a thin wrapper
    around :func:`~app.services.capabilities_gateway.export_tool_definitions`
    to keep the import local and avoid circular dependencies at module
    load time.

    Args:
        narrowed_scope: The scope dict after :func:`narrow_scope` has
            been applied.
        current_user: The authenticated user dict (needed for RBAC
            filtering inside the gateway).

    Returns:
        A list of Anthropic-compatible tool definitions.
    """
    from app.services.capabilities_gateway import export_tool_definitions

    return export_tool_definitions(scope=narrowed_scope, current_user=current_user)
