"""Confirmation gating for the native tool loop.

When the tool loop encounters a capability that requires confirmation,
it must pause, yield a confirmation card to the frontend, and wait
for the user to confirm or dismiss before continuing.

Integration pattern for the orchestrator (workspace_tool_runtime_orchestrator.py):
------------------------------------------------------------------------
Another agent is modifying the orchestrator, so this module documents
the integration contract via these comments and via the function signatures.

The tool loop should follow this sequence when it resolves a capability call:

    1. BEFORE executing, call ``requires_confirmation(key)``.
    2. If False, proceed to ``execute_capability(confirmed=True)`` as normal.
    3. If True:
       a. Call ``create_pending_invocation(...)`` which creates the
          CapabilityInvocation in "pending_confirmation" status and an
          AgentAction record, but does NOT execute the destructive action.
       b. Extract the confirmation metadata from the result via
          ``extract_confirmation_metadata(result)``.
       c. Build the SSE pause event via ``build_confirmation_pause_event(...)``
          and yield it to the client.
       d. Optionally, persist loop resumption context via
          ``build_tool_loop_context_for_resume(...)`` so the next chat turn
          knows a confirmation was pending.
       e. STOP the tool loop -- yield a ``{"type": "done"}`` event and return.
    4. The frontend displays the confirmation card to the user.
    5. If the user confirms, the frontend POSTs to
       ``POST /api/v1/capabilities/confirm`` with ``{invocationId, scope}``.
       This calls ``confirm_capability()`` which re-executes via
       ``execute_capability(confirmed=True, existing_invocation=...)``.
    6. The next chat turn should include the confirmation outcome in
       the conversation context so the model knows the action completed
       (or was dismissed).
------------------------------------------------------------------------
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.business_scope import BusinessScope
from app.models.capability_invocation import CapabilityInvocation
from app.services.capabilities_gateway import (
    CAPABILITY_REGISTRY,
    CapabilityDefinition,
    execute_capability,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Pre-execution check
# ---------------------------------------------------------------------------


def requires_confirmation(capability_key: str) -> bool:
    """Check if a capability requires user confirmation before execution.

    Returns False for unknown keys so the caller can decide how to handle
    the missing capability separately (e.g. surface an error to the model).
    """
    defn = CAPABILITY_REGISTRY.get(str(capability_key or "").strip())
    if defn is None:
        return False
    return defn.requires_confirmation


def get_definition_if_exists(capability_key: str) -> CapabilityDefinition | None:
    """Look up a capability definition without raising on missing keys.

    Useful in the tool loop where a missing key should produce a tool-call
    error result rather than an HTTP exception.
    """
    return CAPABILITY_REGISTRY.get(str(capability_key or "").strip())


# ---------------------------------------------------------------------------
# 2. Create a pending invocation (no side-effects executed)
# ---------------------------------------------------------------------------


async def create_pending_invocation(
    *,
    db: AsyncSession,
    request: Request,
    current_user: dict[str, Any],
    capability_key: str,
    scope: dict[str, Any],
    args: dict[str, Any],
    authorized_scope: BusinessScope | None,
) -> tuple[CapabilityInvocation, dict[str, Any]]:
    """Execute a confirmation-required capability in pending mode.

    This calls ``execute_capability`` with ``confirmed=False``, which creates
    a ``pending_confirmation`` invocation and returns a confirmation card
    instead of executing the destructive action.

    Returns ``(invocation, result)`` where ``result`` contains:

    - ``requiresConfirmation``: ``{invocationId, title, message}``
    - ``cards``: ``[{type: "pending_confirmation", ...}]``

    Raises ``CapabilityExecutionError`` if the capability key is unknown.
    """
    return await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=capability_key,
        scope=scope,
        args=args,
        authorized_scope=authorized_scope,
        confirmed=False,
    )


# ---------------------------------------------------------------------------
# 3. Extract confirmation metadata from the pending result
# ---------------------------------------------------------------------------


def extract_confirmation_metadata(
    result: dict[str, Any],
) -> tuple[str, str, str, list[dict[str, Any]]]:
    """Pull structured confirmation data from the pending-invocation result.

    Returns ``(invocation_id, title, message, cards)``.

    The gateway stores confirmation metadata under ``requiresConfirmation``
    and the card list under ``cards``.  This helper centralises the
    extraction so the orchestrator does not need to know the shape.
    """
    confirmation = result.get("requiresConfirmation") or {}
    invocation_id = str(confirmation.get("invocationId") or "")
    title = str(confirmation.get("title") or "Confirmation required")
    message = str(confirmation.get("message") or "This action requires your confirmation.")
    cards = list(result.get("cards") or [])
    return invocation_id, title, message, cards


# ---------------------------------------------------------------------------
# 4. Build the SSE pause event
# ---------------------------------------------------------------------------


def build_confirmation_pause_event(
    *,
    capability_key: str,
    invocation_id: str,
    title: str,
    message: str,
    cards: list[dict[str, Any]],
    turn: int,
) -> dict[str, Any]:
    """Build an SSE event that pauses the tool loop for user confirmation.

    The frontend should:

    1. Display the confirmation card (``cards[0]`` with type
       ``"pending_confirmation"``).
    2. Wait for the user to confirm or dismiss.
    3. If confirmed, POST to ``/api/v1/capabilities/confirm`` which
       executes the action server-side.
    4. Resume the conversation -- the confirmed action's result is
       included as context in the next chat turn so the model can
       acknowledge it.

    The ``paused`` flag signals the frontend that the tool loop has
    intentionally stopped and should not be treated as an error.
    """
    return {
        "type": "confirmation_required",
        "capability": capability_key,
        "invocationId": invocation_id,
        "title": title,
        "message": message,
        "cards": cards,
        "turn": turn,
        "paused": True,
    }


# ---------------------------------------------------------------------------
# 5. Save loop state for post-confirmation resume
# ---------------------------------------------------------------------------


def build_tool_loop_context_for_resume(
    *,
    conversation_messages: list[dict[str, Any]],
    pending_invocation_id: str,
    capability_key: str,
    turn: int,
) -> dict[str, Any]:
    """Save tool loop state so a confirmed invocation can inform the next response.

    After the user confirms and the capability executes, the chat route
    should include the confirmation result in the next turn's context
    so the model knows the action was completed.

    The returned dict is intended to be stored alongside the chat session
    state (e.g. in Redis, the session model, or passed as an extra
    context field on the next request).

    Fields:

    - ``tool_loop_resume``: sentinel indicating this is a resume context
    - ``pending_invocation_id``: the invocation awaiting confirmation
    - ``capability_key``: which capability was paused
    - ``paused_at_turn``: the tool loop turn counter when the pause
      happened, so the orchestrator can detect stale resumes
    - ``message_count_at_pause``: number of messages at the time of pause,
      useful for the orchestrator to splice the confirmation outcome
      into the right position in the conversation history
    """
    return {
        "tool_loop_resume": True,
        "pending_invocation_id": pending_invocation_id,
        "capability_key": capability_key,
        "paused_at_turn": turn,
        "message_count_at_pause": len(conversation_messages),
    }


# ---------------------------------------------------------------------------
# 6. Post-confirmation: build a synthetic tool result for the model
# ---------------------------------------------------------------------------


def build_confirmation_outcome_message(
    *,
    capability_key: str,
    invocation_id: str,
    confirmed: bool,
    result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a synthetic message representing the confirmation outcome.

    When the user confirms (or dismisses) a pending capability, the next
    chat turn should inject a tool-result-like message into the
    conversation so the model knows what happened.

    If ``confirmed`` is True and ``result`` is provided, the message
    includes a summary of the execution outcome.  If ``confirmed`` is
    False (dismissed), the message tells the model the user declined.

    Returns a dict shaped like a conversation message:
    ``{"role": "tool", "content": "...", "metadata": {...}}``.
    """
    if confirmed:
        success = bool((result or {}).get("success"))
        error = (result or {}).get("error")
        if success:
            summary = f"The user confirmed '{capability_key}' (invocation {invocation_id}). The action executed successfully."
        else:
            summary = (
                f"The user confirmed '{capability_key}' (invocation {invocation_id}), "
                f"but execution failed: {error or 'unknown error'}."
            )
    else:
        summary = (
            f"The user dismissed '{capability_key}' (invocation {invocation_id}). "
            "The action was NOT executed. Acknowledge the dismissal and continue."
        )

    return {
        "role": "tool",
        "content": summary,
        "metadata": {
            "source": "confirmation_gate",
            "capability_key": capability_key,
            "invocation_id": invocation_id,
            "confirmed": confirmed,
            "success": bool((result or {}).get("success")) if confirmed else None,
        },
    }


# ---------------------------------------------------------------------------
# 7. Validation helpers
# ---------------------------------------------------------------------------


def validate_capability_for_tool_loop(capability_key: str) -> CapabilityDefinition | None:
    """Validate that a capability key exists and return its definition.

    Returns None if the key is not found, allowing the tool loop to
    surface a structured error to the model rather than raising an
    exception that would crash the stream.
    """
    return CAPABILITY_REGISTRY.get(str(capability_key or "").strip())


def is_confirmation_pending(invocation: CapabilityInvocation) -> bool:
    """Check whether an invocation is still awaiting user confirmation."""
    return str(invocation.status or "").strip() == "pending_confirmation"
