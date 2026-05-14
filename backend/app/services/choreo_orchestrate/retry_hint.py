"""Verifier→worker retry feedback schema.

When a verifier task inspects a worker's output and detects a specific
failure mode (missing artifact, malformed JSON, ext-app failure,
incomplete text, wrong capability called), it can publish a structured
diagnosis on its handoff:

    handoff.evidence["choreo_retry"] = {
        "failure_mode": "missing_artifact",
        "hint": "Worker emitted no <antartifact> block; re-emit with the "
                "JSON workbook directly in the reply.",
        "evidence_pointer": "worker:contract-review:1",  # optional
    }

The runner reads that diagnosis after the verifier handoff lands. When
the verifier's verdict is failed/blocked AND the verified worker still
has retry budget (``worker.max_attempts``), the runner:

  1. Resets the verifier task to PENDING (it'll re-verify the new
     worker output).
  2. Resets the verified worker task to PENDING.
  3. Stashes the hint on the worker's runner state.
  4. On the worker's next spawn, the hint is injected into
     ``task.args["_choreo_retry_hint"]`` so the worker (Pi or direct-LLM
     lane) can read the failure context and adapt.

This module defines the schema, validation, builder, and the detection
helpers that capability-backed verifiers can use to populate the
diagnosis from a worker handoff. LLM-backed verifiers can emit the same
shape via their structured output prompt.

The whole loop is opt-in by virtue of the verifier choosing to emit
``evidence.choreo_retry`` — legacy verifiers that don't emit it produce
exactly the same behavior as before.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field

# Canonical failure modes the verifier can diagnose. Workers read these
# values and pick a remediation strategy (e.g. "re-emit artifact JSON",
# "switch to capability dispatch", "complete the cut-off sentence").
FAILURE_MODE_MISSING_ARTIFACT = "missing_artifact"
FAILURE_MODE_MALFORMED_JSON = "malformed_json"
FAILURE_MODE_EXTAPP_FAILED = "extapp_failed"
FAILURE_MODE_INCOMPLETE_TEXT = "incomplete_text"
FAILURE_MODE_WRONG_CAPABILITY = "wrong_capability"
FAILURE_MODE_OTHER = "other"

RetryFailureMode = Literal[
    "missing_artifact",
    "malformed_json",
    "extapp_failed",
    "incomplete_text",
    "wrong_capability",
    "other",
]

FAILURE_MODES: tuple[RetryFailureMode, ...] = (
    FAILURE_MODE_MISSING_ARTIFACT,
    FAILURE_MODE_MALFORMED_JSON,
    FAILURE_MODE_EXTAPP_FAILED,
    FAILURE_MODE_INCOMPLETE_TEXT,
    FAILURE_MODE_WRONG_CAPABILITY,
    FAILURE_MODE_OTHER,
)

CHOREO_RETRY_EVIDENCE_KEY = "choreo_retry"
WORKER_ARG_RETRY_HINT_KEY = "_choreo_retry_hint"


class RetryHint(BaseModel):
    """Structured feedback the worker reads on its next attempt."""

    model_config = ConfigDict(str_strip_whitespace=True)

    failure_mode: RetryFailureMode = Field(
        description="Canonical reason the prior attempt was rejected."
    )
    hint: str = Field(
        min_length=1,
        max_length=4000,
        description=(
            "Concrete remediation instruction the worker should follow. "
            "Read by the model on its next attempt — keep it directive "
            "and specific ('re-emit the workbook JSON inside "
            "<antartifact>', not 'try harder')."
        ),
    )
    evidence_pointer: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "Optional pointer to the verifier handoff that produced the "
            "hint, e.g. ``verifier:verify-workbook:1``. Helpful for "
            "post-mortems but not required."
        ),
    )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


def build_retry_hint(
    *,
    failure_mode: RetryFailureMode,
    hint: str,
    evidence_pointer: str | None = None,
) -> dict[str, Any]:
    """Build a ``choreo_retry`` evidence payload. Returns a plain dict
    ready to drop into ``handoff.evidence``.

    Raises ``ValueError`` when the inputs don't validate — verifiers
    that catch the error can fall back to emitting an undiagnosed
    failure (no retry), which is strictly safer than emitting a bad
    hint.
    """
    return RetryHint(
        failure_mode=failure_mode,
        hint=hint,
        evidence_pointer=evidence_pointer,
    ).to_dict()


def parse_retry_hint(evidence: dict[str, Any] | None) -> RetryHint | None:
    """Extract a validated ``RetryHint`` from a handoff's evidence dict.

    Returns ``None`` when the key is absent or malformed — the runner
    treats either as "no retry signal", which means the verifier's
    failure is final.
    """
    if not isinstance(evidence, dict):
        return None
    raw = evidence.get(CHOREO_RETRY_EVIDENCE_KEY)
    if not isinstance(raw, dict):
        return None
    try:
        return RetryHint.model_validate(raw)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Detection helpers — capability-backed verifiers can call these on a worker
# handoff to populate ``evidence.choreo_retry`` without re-implementing the
# pattern matching. LLM-backed verifiers should be prompted to emit the same
# shape directly.
# ---------------------------------------------------------------------------


_ANTARTIFACT_OPEN_RE = re.compile(r"<antartifact\b", re.IGNORECASE)
_ANTARTIFACT_CLOSE_RE = re.compile(r"</antartifact>", re.IGNORECASE)
_INCOMPLETE_SENTENCE_TAIL_RE = re.compile(r"[,:;]\s*$")
_FENCED_JSON_RE = re.compile(
    r"```(?:json)?\s*\n(?P<body>[\s\S]+?)\n```", re.IGNORECASE
)


def _iter_text_chunks(handoff_or_evidence: Any) -> Iterable[str]:
    """Yield candidate text bodies from a handoff or evidence dict.

    Capability handlers can store the worker output under different keys
    (``assistantText``, ``text``, ``content``, etc.). This iterates the
    common ones so detection helpers stay robust to small shape
    differences.
    """
    if handoff_or_evidence is None:
        return
    if isinstance(handoff_or_evidence, str):
        yield handoff_or_evidence
        return
    if hasattr(handoff_or_evidence, "model_dump"):
        try:
            handoff_or_evidence = handoff_or_evidence.model_dump(mode="json")
        except Exception:
            return
    if not isinstance(handoff_or_evidence, dict):
        return
    for key in (
        "assistantText",
        "assistant_text",
        "text",
        "content",
        "body",
        "output",
        "summary",
    ):
        value = handoff_or_evidence.get(key)
        if isinstance(value, str) and value.strip():
            yield value
    evidence = handoff_or_evidence.get("evidence")
    if isinstance(evidence, dict):
        for key in ("assistantText", "assistant_text", "text", "content"):
            value = evidence.get(key)
            if isinstance(value, str) and value.strip():
                yield value


def _has_successful_tool_evidence(worker_handoff: Any) -> bool:
    """Inspect a handoff/evidence dict for a successful tool call or
    ext-app card result.

    Widget-driven skills (Finance Task Status, Growth Overview, etc.)
    finish through a ``tool_call_result`` payload that carries the card
    body, not through an ``<antartifact>`` block. For those turns the
    widget result IS the artifact — flagging them as missing would
    trigger false-positive retries that corrupt the chat stream.
    """
    if hasattr(worker_handoff, "model_dump"):
        try:
            worker_handoff = worker_handoff.model_dump(mode="json")
        except Exception:
            return False
    if not isinstance(worker_handoff, dict):
        return False
    candidates: list[Any] = []
    evidence = worker_handoff.get("evidence") if isinstance(worker_handoff.get("evidence"), dict) else None
    sources: list[Any] = [worker_handoff]
    if evidence:
        sources.append(evidence)
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in ("toolCalls", "tool_calls", "extAppCards", "ext_app_cards"):
            value = source.get(key)
            if isinstance(value, list):
                candidates.extend(value)
    for call in candidates:
        if not isinstance(call, dict):
            continue
        # Treat the call as successful evidence when:
        #   - it carries result: {success: true ...}
        #   - it has an extAppCards / cards payload that's non-empty
        #   - it's a tool_call_result event with no error
        result = call.get("result") if isinstance(call.get("result"), dict) else None
        if result is None and isinstance(call.get("output"), dict):
            result = call.get("output")
        if isinstance(result, dict):
            if result.get("success") is True:
                return True
            ext_cards = result.get("_extAppCards") or result.get("extAppCards") or result.get("ext_app_cards")
            if isinstance(ext_cards, list) and ext_cards:
                return True
        if str(call.get("type") or "").strip() == "tool_call_result":
            error = call.get("error") or (result or {}).get("error")
            if not error:
                return True
    return False


def detect_missing_artifact(worker_handoff: Any) -> RetryHint | None:
    """Return a hint when the worker should have emitted an
    ``<antartifact>`` block but didn't, or emitted only the opening tag
    without a closing one (truncated stream).

    Widget-driven skills finish through tool call results / ext-app
    cards rather than ``<antartifact>`` markup. When that evidence is
    present, this detector treats the turn as having a valid artifact
    surface and returns ``None``.
    """
    if _has_successful_tool_evidence(worker_handoff):
        return None
    chunks = list(_iter_text_chunks(worker_handoff))
    if not chunks:
        return RetryHint(
            failure_mode=FAILURE_MODE_MISSING_ARTIFACT,
            hint=(
                "Worker produced no visible output. Re-emit the requested "
                "artifact inside <antartifact identifier='...' "
                "type='application/json' title='...'>...</antartifact> "
                "markup directly in the assistant reply, then end with a "
                "one-paragraph summary."
            ),
        )
    joined = "\n".join(chunks)
    opens = len(_ANTARTIFACT_OPEN_RE.findall(joined))
    closes = len(_ANTARTIFACT_CLOSE_RE.findall(joined))
    if opens == 0:
        return RetryHint(
            failure_mode=FAILURE_MODE_MISSING_ARTIFACT,
            hint=(
                "Worker reply does not contain any <antartifact> block. "
                "Re-emit the structured artifact inline as <antartifact "
                "identifier='...' type='application/json' title='...'>"
                "...</antartifact> markup so the grid/workbook surface "
                "can render it. Do not write the artifact to /workspace "
                "as a file."
            ),
        )
    if opens > closes:
        return RetryHint(
            failure_mode=FAILURE_MODE_MISSING_ARTIFACT,
            hint=(
                "Worker emitted an <antartifact> opening tag without a "
                "matching </antartifact> closing tag. Re-emit the "
                "complete artifact block in a single contiguous reply."
            ),
        )
    return None


def detect_malformed_json(worker_handoff: Any) -> RetryHint | None:
    """Return a hint when the worker emitted ``<antartifact>`` content
    that isn't valid JSON, or a fenced ``json`` block that won't parse.
    """
    chunks = list(_iter_text_chunks(worker_handoff))
    if not chunks:
        return None
    joined = "\n".join(chunks)

    # Try the inline artifact payload first.
    artifact_match = re.search(
        r"<antartifact[^>]*>(?P<body>[\s\S]+?)</antartifact>",
        joined,
        re.IGNORECASE,
    )
    candidates: list[tuple[str, str]] = []
    if artifact_match:
        candidates.append(("artifact", artifact_match.group("body").strip()))
    for match in _FENCED_JSON_RE.finditer(joined):
        candidates.append(("fenced", match.group("body").strip()))
    for kind, body in candidates:
        if not body:
            continue
        try:
            json.loads(body)
        except json.JSONDecodeError as exc:
            hint = (
                "Worker emitted artifact JSON that won't parse: "
                f"{exc.msg} (line {exc.lineno}, col {exc.colno}). "
                "Re-emit the complete artifact with strict double-quoted "
                "keys, no trailing commas, no unescaped newlines inside "
                "string values, and a valid top-level object."
            )
            if kind == "fenced":
                hint = (
                    "Worker emitted a ```json fenced block that won't "
                    f"parse: {exc.msg} (line {exc.lineno}). Re-emit it "
                    "as valid JSON, ideally inside <antartifact> markup "
                    "instead of a fenced block so the artifact surface "
                    "renders it."
                )
            return RetryHint(
                failure_mode=FAILURE_MODE_MALFORMED_JSON,
                hint=hint,
            )
    return None


def detect_incomplete_text(worker_handoff: Any) -> RetryHint | None:
    """Return a hint when the worker's assistant text appears truncated
    mid-sentence (no terminal punctuation, ends in a continuation
    marker like a comma or colon).
    """
    chunks = list(_iter_text_chunks(worker_handoff))
    if not chunks:
        return None
    joined = "\n".join(chunks).strip()
    if not joined:
        return None
    # Strip trailing artifact blocks so we score the prose tail only.
    prose_tail = re.sub(
        r"<antartifact[^>]*>[\s\S]+?</antartifact>\s*$",
        "",
        joined,
        flags=re.IGNORECASE,
    ).rstrip()
    if not prose_tail:
        return None
    last_chars = prose_tail[-3:]
    if _INCOMPLETE_SENTENCE_TAIL_RE.search(last_chars):
        return RetryHint(
            failure_mode=FAILURE_MODE_INCOMPLETE_TEXT,
            hint=(
                "Worker's assistant text ends mid-sentence (trailing "
                "comma/colon/semicolon). Re-emit the reply ending in a "
                "complete sentence with terminal punctuation."
            ),
        )
    # Heuristic: a single dangling word without sentence terminator at
    # the end of a long enough reply.
    if len(prose_tail) > 80 and not prose_tail.endswith((".", "!", "?", "”", '"', "`", ")", "]")):
        return RetryHint(
            failure_mode=FAILURE_MODE_INCOMPLETE_TEXT,
            hint=(
                "Worker's assistant text appears truncated — the closing "
                "sentence does not end with terminal punctuation. Re-emit "
                "the reply with a complete final paragraph."
            ),
        )
    return None


def detect_extapp_failure(worker_handoff: Any) -> RetryHint | None:
    """Return a hint when the worker fired a Stimulir capability /
    ext-app whose result envelope reports an error.

    Expects the capability handler to record tool/ext-app call results
    on the handoff under ``evidence.toolCalls`` (engineering's shape).
    """
    if hasattr(worker_handoff, "model_dump"):
        try:
            worker_handoff = worker_handoff.model_dump(mode="json")
        except Exception:
            return None
    if not isinstance(worker_handoff, dict):
        return None
    evidence = worker_handoff.get("evidence") if isinstance(worker_handoff.get("evidence"), dict) else None
    if not evidence:
        return None
    candidates = []
    for key in ("toolCalls", "tool_calls", "extAppCards", "ext_app_cards"):
        value = evidence.get(key)
        if isinstance(value, list):
            candidates.extend(value)
    for call in candidates:
        if not isinstance(call, dict):
            continue
        result = call.get("result") if isinstance(call.get("result"), dict) else call
        if not isinstance(result, dict):
            continue
        success = result.get("success")
        error = result.get("error") or result.get("error_message") or result.get("errorText")
        if (success is False) or (error and not success):
            tool_name = str(call.get("name") or call.get("tool_name") or call.get("capability") or "capability").strip() or "capability"
            return RetryHint(
                failure_mode=FAILURE_MODE_EXTAPP_FAILED,
                hint=(
                    f"The `{tool_name}` capability returned an error: "
                    f"{str(error)[:300]}. Either retry the call with "
                    "corrected arguments, fall back to direct text "
                    "synthesis, or explicitly tell the user what is "
                    "blocked — do not silently swallow the failure."
                ),
            )
    return None


def diagnose_worker_failure(worker_handoff: Any) -> RetryHint | None:
    """Run the standard detection chain in priority order. Returns the
    first matching hint, or ``None`` when nothing diagnosable is found.

    Capability-backed verifiers can call this directly; LLM-backed
    verifiers should still produce their own diagnosis through prompting
    but can use this as a fallback when their structured output is
    missing.
    """
    for detector in (
        detect_missing_artifact,
        detect_malformed_json,
        detect_extapp_failure,
        detect_incomplete_text,
    ):
        hint = detector(worker_handoff)
        if hint is not None:
            return hint
    return None
