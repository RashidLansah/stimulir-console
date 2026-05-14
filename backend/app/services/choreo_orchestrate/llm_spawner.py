"""LLMSpawner — first real Spawner, dispatches to the codebase's
HybrIE-routed LLM via the existing inference router.

Useful for `output_format=text` skills (the legal greenfield ones) that
produce inline analyses rather than calling tools. The spawner:

  1. Resolves the SKILL.md system prompt for `task.capability` (or
     falls back to a generic system prompt if the task has none).
  2. Builds a chat-completion request and awaits the router response.
  3. Parses the response text into a Handoff:
       - Looks for an `acceptance:` block of `- key: value` lines and
         folds them into `evidence`.
       - Looks for a verifier verdict line (`Verdict: <value>` or
         `Verification: <value>`) and sets `verdict` for verifier tasks.
       - Otherwise returns a clean SUCCESS handoff with text as summary.

Design choices:
  - Router and skill_text_loader are injected so tests don't need
    network access or a populated skills tree.
  - LLMSpawnerError is raised on non-success responses; the runner's
    classify_failure picks up `error_text` and produces a postmortem.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable, Protocol

from app.services.choreo_orchestrate.handoff import (
    Handoff,
    HandoffStatus,
    VerifierVerdict,
)
from app.services.choreo_orchestrate.plan import Task, TaskType
from app.services.choreo_orchestrate.retry_hint import (
    WORKER_ARG_RETRY_HINT_KEY,
)
from app.services.choreo_orchestrate.spawner import SpawnerError

logger = logging.getLogger(__name__)


_DEFAULT_SYSTEM_PROMPT = (
    "You are a focused worker inside a planner/worker/verifier orchestration. "
    "Read the scoped goal and produce a structured response. If you cannot "
    "complete the goal with the information given, say so explicitly and stop."
)

_DEFAULT_MAX_TOKENS = 4096
_DEFAULT_TEMPERATURE = 0.4


# Acceptance block: matches everything between `acceptance:` and the next
# blank-line / non-bullet anchor. Tolerant of leading whitespace and case.
_ACCEPTANCE_HEADER_RE = re.compile(r"^\s*acceptance\s*:\s*$", re.IGNORECASE | re.MULTILINE)
_ACCEPTANCE_BULLET_RE = re.compile(r"^\s*-\s*([A-Za-z0-9_]+)\s*:\s*(.+?)\s*$")

# Verdict / Verification line. Two shapes supported:
#   1. inline:   `Verdict: live-ui-verified` or `Verification: ...`
#   2. heading:  `## Verification` followed by the value on the next
#                non-blank line (this is Cursor's plugin format from
#                references/handoffs.md).
_INLINE_VERDICT_RE = re.compile(
    r"^\s*(?:verdict|verification)\s*:\s*([A-Za-z][A-Za-z0-9\-_]*)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_HEADING_VERDICT_RE = re.compile(
    r"^\s*#{1,6}\s*(?:verdict|verification)\s*$\s*\n\s*([A-Za-z][A-Za-z0-9\-_]*)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def _retry_metadata_for_supported_execution_mode(
    error_text: str,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    """Use HybrIE's fail-closed mode error as the source of truth.

    Local dev can expose only `local`, while hosted routes can expose only
    `cloud`. Rather than hardcoding either lane, retry once with the first
    mode HybrIE explicitly advertises as supported.
    """
    try:
        payload = json.loads(str(error_text or ""))
    except Exception:
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return None
    if str(error.get("field") or "").strip().lower() != "x-hybrie-execution-mode":
        return None
    supported = error.get("supported_execution_modes")
    if not isinstance(supported, list):
        return None
    current = str(metadata.get("execution_mode") or "").strip().lower()
    for candidate in supported:
        value = str(candidate or "").strip()
        if value and value.lower() != current:
            return {**metadata, "execution_mode": value}
    return None


class _RouterProtocol(Protocol):
    async def chat(self, request) -> object:  # noqa: ANN001 - duck-typed
        ...


SkillTextLoader = Callable[[str], Awaitable[str | None]]


def _coerce_int_evidence_value(value: str) -> object:
    """Try to coerce numeric evidence values to ints; otherwise return
    the trimmed string. Integers make analytics on the JSONB column
    much cheaper."""
    raw = value.strip()
    if raw.isdigit():
        return int(raw)
    if raw.startswith("-") and raw[1:].isdigit():
        return int(raw)
    return raw


def parse_handoff_text(
    *,
    text: str,
    task: Task,
    session_id: str,
    attempt: int,
) -> Handoff:
    """Convert raw LLM text into a structured Handoff.

    Public so tests and downstream Spawners (e.g. capabilities-gateway-
    backed) can reuse the parser without instantiating the LLMSpawner.
    """
    summary = text.strip()
    evidence: dict[str, object] = {}
    verdict: VerifierVerdict | None = None

    header_match = _ACCEPTANCE_HEADER_RE.search(text)
    if header_match:
        # Walk subsequent lines collecting `- key: value` bullets.
        tail = text[header_match.end():].splitlines()
        for line in tail:
            if not line.strip():
                # Blank line ends the block.
                if evidence:
                    break
                continue
            bullet = _ACCEPTANCE_BULLET_RE.match(line)
            if bullet:
                key, value = bullet.group(1), bullet.group(2)
                evidence[key] = _coerce_int_evidence_value(value)
            else:
                # Non-bullet line ends the block.
                break

    verdict_match = _INLINE_VERDICT_RE.search(text) or _HEADING_VERDICT_RE.search(text)
    if verdict_match and task.type is TaskType.VERIFIER:
        raw = verdict_match.group(1).lower().replace("_", "-")
        try:
            verdict = VerifierVerdict(raw)
        except ValueError:
            logger.warning(
                "LLMSpawner: unknown verdict '%s' from verifier task '%s'; "
                "leaving verdict unset",
                raw,
                task.name,
            )

    return Handoff(
        session_id=session_id,
        target=task.name,
        attempt=attempt,
        status=HandoffStatus.SUCCESS,
        summary=summary,
        evidence=evidence,
        verdict=verdict,
    )


async def _default_skill_text_loader(capability_id: str) -> str | None:
    """Load a SKILL.md system prompt by skill id from the live registry.

    Imported lazily so importing llm_spawner.py doesn't pay the
    skill_loader bootstrap cost (loading every SKILL.md into memory).
    """
    from app.services.skill_loader import _load_all_skills

    skills = _load_all_skills()
    skill = skills.get(capability_id)
    if skill is None:
        return None
    return getattr(skill, "skill_md_content", None)


class LLMSpawner:
    """Spawner that runs an LLM call per task and parses the text into
    a Handoff. Suitable for output_format=text skills.
    """

    def __init__(
        self,
        *,
        router: _RouterProtocol | None = None,
        skill_text_loader: SkillTextLoader | None = None,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
        temperature: float = _DEFAULT_TEMPERATURE,
        model_hint: str | None = None,
        provider_hint: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._router = router
        self._skill_text_loader = skill_text_loader or _default_skill_text_loader
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._model_hint = model_hint
        self._provider_hint = provider_hint
        self._metadata = dict(metadata or {})

    async def _resolved_router(self):
        if self._router is not None:
            return self._router
        # Lazy import: only construct the global router on first use so
        # tests injecting a fake router never touch the live HybrIE
        # endpoint resolver.
        from app.services.inference.router import get_inference_router

        return get_inference_router()

    async def spawn(
        self,
        *,
        task: Task,
        session_id: str,
        attempt: int,
    ) -> Handoff:
        # Lazy import to keep choreo_orchestrate package import-clean.
        from app.services.inference.router import InferenceRequest

        system_prompt = _DEFAULT_SYSTEM_PROMPT
        if task.capability:
            loaded = await self._skill_text_loader(task.capability)
            if loaded:
                system_prompt = loaded
            else:
                logger.warning(
                    "LLMSpawner: skill text not found for capability '%s'; "
                    "using default system prompt",
                    task.capability,
                )

        # Pull the verifier→worker retry hint (if any) out of args so it
        # gets a dedicated, directive section in the prompt instead of
        # being buried as a noisy YAML key. The runner stashes this when
        # a prior verifier diagnosed a specific failure mode; the model
        # must treat it as authoritative feedback on its last attempt.
        retry_hint = None
        if isinstance(task.args, dict):
            raw_hint = task.args.get(WORKER_ARG_RETRY_HINT_KEY)
            if isinstance(raw_hint, dict):
                retry_hint = raw_hint
        clean_args = {
            k: v
            for k, v in (task.args or {}).items()
            if k != WORKER_ARG_RETRY_HINT_KEY
        }

        user_content = task.scoped_goal
        if clean_args:
            # Append a tiny YAML-ish block so the worker has the args
            # alongside the goal — keeps the prompt clean without
            # forcing the planner to bake args into prose.
            arg_lines = "\n".join(f"  {k}: {v}" for k, v in clean_args.items())
            user_content = f"{task.scoped_goal}\n\nargs:\n{arg_lines}"
        if retry_hint:
            mode = str(retry_hint.get("failure_mode") or "other").strip()
            hint_text = str(retry_hint.get("hint") or "").strip()
            pointer = str(retry_hint.get("evidence_pointer") or "").strip()
            pointer_line = f" (evidence: {pointer})" if pointer else ""
            user_content = (
                f"{user_content}\n\n"
                "<choreo_retry_hint>\n"
                "Your previous attempt was rejected by the Choreo verifier.\n"
                f"Failure mode: {mode}{pointer_line}\n"
                f"Authoritative feedback: {hint_text}\n"
                "Address this directly in your next reply — do not repeat the same failure."
                "\n</choreo_retry_hint>"
            )

        request_metadata = {
            **self._metadata,
            "choreo_task": task.name,
            "choreo_session_id": session_id,
            "choreo_attempt": attempt,
        }

        def _build_request(metadata: dict[str, Any]):
            return InferenceRequest(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                model_hint=self._model_hint,
                provider_hint=self._provider_hint,
                max_tokens=self._max_tokens,
                temperature=self._temperature,
                metadata=metadata,
            )

        request = _build_request(request_metadata)

        router = await self._resolved_router()
        response = await router.chat(request)

        if not getattr(response, "success", False):
            error_text = getattr(response, "raw_error", "LLM request failed") or "LLM request failed"
            retry_metadata = _retry_metadata_for_supported_execution_mode(
                error_text,
                request_metadata,
            )
            if retry_metadata is not None:
                logger.info(
                    "LLMSpawner: retrying task=%s with HybrIE-supported execution_mode=%s",
                    task.name,
                    retry_metadata.get("execution_mode"),
                )
                response = await router.chat(_build_request(retry_metadata))

        if not getattr(response, "success", False):
            error_text = getattr(response, "raw_error", "LLM request failed") or "LLM request failed"
            raise SpawnerError(
                error_text,
                error_type="LLMRouterError",
            )

        text = (getattr(response, "text", "") or "").strip()
        if not text:
            raise SpawnerError(
                "LLM returned empty text",
                error_type="EmptyResponse",
            )

        return parse_handoff_text(
            text=text,
            task=task,
            session_id=session_id,
            attempt=attempt,
        )
