"""Small helpers capability handlers use to participate in the Choreo
verifier→worker retry-hint loop.

Two surfaces, both intentionally tiny so handlers don't need to know
the retry machinery's shape:

  * ``consume_retry_hint(args)`` — pops the staged hint out of args and
    returns it as a structured dict. Handler-side workers call this and
    inline the hint into whatever prompt they build for their inner LLM
    or capability call.

  * ``diagnose_for_evidence(worker_artifact_or_handoff)`` — runs the
    standard detector chain and returns a dict suitable to drop under
    the ``choreo_retry`` key of a verifier-side result. When a capability
    returns ``{"success": False, ..., "choreo_retry": <dict>}``, the
    spawner forwards the diagnosis through ``SpawnerError.evidence`` and
    the runner's synthetic failure handoff carries it.

Adoption pattern (per capability):

    # Worker side
    hint = consume_retry_hint(args)
    user_prompt = _build_prompt(args)
    if hint is not None:
        user_prompt = f"{user_prompt}\\n\\n{format_retry_hint_block(hint)}"

    # Verifier side
    if not _output_acceptable(worker_handoff):
        diagnosis = diagnose_for_evidence(worker_handoff)
        return {
            "success": False,
            "error": "Verifier rejected the worker output.",
            **diagnosis,  # adds the ``choreo_retry`` key when one fires
        }
"""
from __future__ import annotations

from typing import Any

from app.services.choreo_orchestrate.retry_hint import (
    WORKER_ARG_RETRY_HINT_KEY,
    CHOREO_RETRY_EVIDENCE_KEY,
    RetryHint,
    diagnose_worker_failure,
)


def consume_retry_hint(args: dict[str, Any] | None) -> dict[str, Any] | None:
    """Pop the staged verifier→worker retry hint out of ``args``.

    Returns the hint as a plain dict (``failure_mode``, ``hint``,
    ``evidence_pointer``) or ``None`` when no hint is staged. The args
    dict is mutated — the key is removed so downstream callers don't
    see the internal field.
    """
    if not isinstance(args, dict):
        return None
    raw = args.pop(WORKER_ARG_RETRY_HINT_KEY, None)
    if not isinstance(raw, dict):
        return None
    # Normalize through RetryHint so we strip stray fields and validate
    # the failure_mode value. A malformed hint becomes None.
    try:
        return RetryHint.model_validate(raw).to_dict()
    except Exception:
        return None


def format_retry_hint_block(hint: dict[str, Any] | None) -> str:
    """Build the ``<choreo_retry_hint>`` envelope handlers append to
    their inner LLM prompt. Empty string when no hint is staged.
    """
    if not isinstance(hint, dict):
        return ""
    failure_mode = str(hint.get("failure_mode") or "other").strip() or "other"
    hint_text = str(hint.get("hint") or "").strip()
    if not hint_text:
        return ""
    pointer = str(hint.get("evidence_pointer") or "").strip()
    pointer_line = f" (evidence: {pointer})" if pointer else ""
    return (
        "<choreo_retry_hint>\n"
        "Your previous attempt was rejected by the Choreo verifier.\n"
        f"Failure mode: {failure_mode}{pointer_line}\n"
        f"Authoritative feedback: {hint_text}\n"
        "Read the failure mode and the feedback above, address exactly the "
        "failure named, and re-emit your full reply. Do not repeat the "
        "same mistake."
        "\n</choreo_retry_hint>"
    )


def diagnose_for_evidence(
    worker_artifact_or_handoff: Any,
) -> dict[str, Any]:
    """Run the standard detector chain and return a dict ready to merge
    into a verifier-side capability result.

    Returns ``{"choreo_retry": {...}}`` when a hint fires, or an empty
    dict otherwise. The verifier handler spreads this into its result
    dict so the spawner forwards the diagnosis through to the runner.
    """
    hint = diagnose_worker_failure(worker_artifact_or_handoff)
    if hint is None:
        return {}
    return {CHOREO_RETRY_EVIDENCE_KEY: hint.to_dict()}


__all__ = [
    "consume_retry_hint",
    "diagnose_for_evidence",
    "format_retry_hint_block",
]
