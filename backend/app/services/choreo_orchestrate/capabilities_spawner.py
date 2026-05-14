"""CapabilitiesGatewaySpawner — Spawner that dispatches a Task to an
existing capabilities_gateway capability.

This is the high-leverage Spawner: any capability registered in
`capabilities_gateway.py` (currently 80+ across finance / growth /
engineering / legal) becomes a choreo_orchestrate worker without
per-skill code. Wire it once; every capability flips on automatically.

Architecture
------------
The gateway's `execute_capability` requires a FastAPI Request and is
deeply coupled to confirmation flows and UI cards. Calling it directly
from a Choreo durable function (no HTTP context) is fragile, so the
Spawner takes a `dispatcher` callable as a dependency-injection point:

    dispatcher(capability_key: str, args: dict) -> dict

Real callers (chat handlers with a live Request) construct a
dispatcher closure that wraps `execute_capability`. Choreo durable
callers construct one that calls a thinner internal entrypoint, or
provide a Request stub. Tests inject simple dicts.

Result-to-Handoff mapping
-------------------------
The gateway's result dict shape varies per capability but a few keys
are common: `success`, `error`, `cards`, `text`, `summary`, `artifact`.
We treat success as truthy `success` (or no `error`); failure messages
become SpawnerError so the runner's classifier writes a postmortem.
Cards / artifacts / summary fold into the Handoff fields directly.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from app.services.choreo_orchestrate.handoff import Handoff, HandoffStatus
from app.services.choreo_orchestrate.plan import Task
from app.services.choreo_orchestrate.spawner import SpawnerError

logger = logging.getLogger(__name__)


CapabilityDispatcher = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def _result_is_success(result: dict[str, Any]) -> bool:
    """The gateway's response shape varies across capabilities; treat
    explicit `success: False` as failure, an `error` string as failure,
    and everything else as success."""
    if "success" in result:
        return bool(result.get("success"))
    if result.get("error"):
        return False
    return True


def _extract_summary(result: dict[str, Any]) -> str:
    """Pull a human-readable summary from whichever key the capability
    chose. Falls back to a generic "completed" line."""
    for key in ("summary", "text", "message", "content"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    if isinstance(result.get("cards"), list) and result["cards"]:
        first_card = result["cards"][0]
        if isinstance(first_card, dict):
            title = first_card.get("title") or first_card.get("subtitle")
            if isinstance(title, str) and title.strip():
                return title.strip()
    return "capability completed"


def _extract_artifacts(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Carry any artifact-shaped fields through to the Handoff.

    Gateway handlers don't all use the same key. Common shapes:
    - `artifact` (singular, used by some handlers)
    - `artifacts` (plural list, used by growth handlers)
    - `artifactPayload` (used by financial_model + companies_house —
      the artifact dict goes here verbatim, with title/type/content)
    - `cards[].payload` (ext-app cards carry artifact-shaped payloads)
    """
    arts: list[dict[str, Any]] = []

    def _append(candidate: Any, *, require_content: bool = False) -> None:
        if not isinstance(candidate, dict):
            return
        has_content = bool(str(candidate.get("content") or "").strip())
        has_artifact_shape = any(
            key in candidate
            for key in ("artifactContent", "content", "id", "identifier", "title", "type")
        )
        if require_content and not has_content:
            return
        if not has_artifact_shape:
            return
        arts.append(candidate)

    direct = result.get("artifact")
    _append(direct)
    artifact_payload = result.get("artifactPayload")
    _append(artifact_payload)
    artifacts = result.get("artifacts")
    if isinstance(artifacts, list):
        for a in artifacts:
            _append(a)
    cards = result.get("cards")
    if isinstance(cards, list):
        for c in cards:
            if not isinstance(c, dict):
                continue
            payload = c.get("payload")
            if not isinstance(payload, dict):
                continue
            for key in ("artifactPayload", "markdownArtifact", "gridArtifact"):
                _append(payload.get(key), require_content=True)
            _append(payload, require_content=True)

    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for artifact in arts:
        key = (
            str(artifact.get("id") or ""),
            str(artifact.get("identifier") or ""),
            str(artifact.get("title") or ""),
            str(artifact.get("type") or ""),
            str(artifact.get("content") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(artifact)
    return deduped


def _extract_evidence(result: dict[str, Any], *, capability: str) -> dict[str, Any]:
    """Extract compact machine-readable evidence from gateway results.

    Choreo verifier/waiter tasks need the child worker identity produced by
    dispatch capabilities. Many gateway handlers wrap that identity under
    `data.result` and/or a `worker_dispatch_progress` card payload, so carry
    those stable fields through instead of only preserving top-level keys.
    """
    evidence: dict[str, Any] = {"capability": capability}

    def _copy_value(source: dict[str, Any], source_key: str, target_key: str) -> None:
        value = source.get(source_key)
        if value is None or value == "":
            return
        evidence.setdefault(target_key, value)

    for source_key, target_key in (
        ("chainId", "chainId"),
        ("invocationId", "invocationId"),
        ("taskId", "taskId"),
        ("task_id", "taskId"),
        ("taskIds", "taskIds"),
        ("task_ids", "taskIds"),
        ("artifactId", "artifactId"),
        ("artifact_id", "artifactId"),
        ("artifactType", "artifactType"),
        ("artifact_type", "artifactType"),
        ("skillId", "skillId"),
        ("skill_id", "skillId"),
        ("workerKey", "workerKey"),
        ("worker_key", "workerKey"),
        ("topic", "topic"),
        ("query", "query"),
        ("platform", "platform"),
        ("message", "message"),
        ("developerSessionId", "developerSessionId"),
        ("developer_session_id", "developerSessionId"),
        ("actionId", "actionId"),
        ("action_id", "actionId"),
        ("assistantText", "assistantText"),
        ("assistant_text", "assistantText"),
        ("terminal", "terminal"),
        ("toolCalls", "toolCalls"),
        ("tool_calls", "toolCalls"),
        ("reasoningChars", "reasoningChars"),
        ("reasoning_chars", "reasoningChars"),
        ("statusUpdates", "statusUpdates"),
        ("status_updates", "statusUpdates"),
        ("repo", "repo"),
        ("cwd", "cwd"),
        ("workspaceMode", "workspaceMode"),
        ("workspace_mode", "workspaceMode"),
    ):
        _copy_value(result, source_key, target_key)

    nested_result = result.get("data")
    if isinstance(nested_result, dict):
        nested_result = nested_result.get("result")
    if isinstance(nested_result, dict):
        for source_key, target_key in (
            ("task_id", "taskId"),
            ("task_ids", "taskIds"),
            ("taskId", "taskId"),
            ("taskIds", "taskIds"),
            ("artifact_id", "artifactId"),
            ("artifact_type", "artifactType"),
            ("skill_id", "skillId"),
            ("worker_key", "workerKey"),
            ("topic", "topic"),
            ("query", "query"),
            ("platform", "platform"),
            ("platforms", "platforms"),
            ("message", "message"),
            ("developerSessionId", "developerSessionId"),
            ("developer_session_id", "developerSessionId"),
            ("actionId", "actionId"),
            ("action_id", "actionId"),
            ("assistantText", "assistantText"),
            ("assistant_text", "assistantText"),
            ("terminal", "terminal"),
            ("toolCalls", "toolCalls"),
            ("tool_calls", "toolCalls"),
            ("reasoningChars", "reasoningChars"),
            ("reasoning_chars", "reasoningChars"),
            ("statusUpdates", "statusUpdates"),
            ("status_updates", "statusUpdates"),
            ("repo", "repo"),
            ("cwd", "cwd"),
            ("workspaceMode", "workspaceMode"),
            ("workspace_mode", "workspaceMode"),
        ):
            _copy_value(nested_result, source_key, target_key)

    cards = result.get("cards")
    if isinstance(cards, list):
        safe_cards: list[dict[str, Any]] = []
        for card in cards:
            if not isinstance(card, dict):
                continue
            card_type = str(card.get("type") or "").strip()
            payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
            if card_type == "worker_dispatch_progress":
                task_id = str(payload.get("taskId") or payload.get("task_id") or "").strip()
                if task_id:
                    evidence.setdefault("taskId", task_id)
                worker_type = str(payload.get("workerType") or payload.get("worker_type") or "").strip()
                if worker_type:
                    evidence.setdefault("workerType", worker_type)
            if card_type:
                safe_cards.append(card)
        if safe_cards:
            evidence["cards"] = safe_cards

    return evidence


def _extract_error_text(result: dict[str, Any]) -> str:
    err = result.get("error")
    if isinstance(err, str) and err.strip():
        return err.strip()
    if isinstance(err, dict):
        return str(err.get("message") or err.get("detail") or err)
    msg = result.get("message")
    if isinstance(msg, str) and msg.strip():
        return msg.strip()
    return "capability returned no success and no error"


def _classify_error_type(result: dict[str, Any]) -> str:
    """Best-effort surface of an error_type for the failure classifier."""
    err = result.get("error")
    if isinstance(err, dict):
        kind = err.get("type") or err.get("code")
        if isinstance(kind, str):
            return kind
    code = result.get("errorCode") or result.get("error_code")
    if isinstance(code, str):
        return code
    return "CapabilityError"


class CapabilitiesGatewaySpawner:
    """Spawner that dispatches Tasks to capabilities_gateway via an
    injected dispatcher.

    Usage::

        async def my_dispatcher(key, args):
            invocation, result = await execute_capability(
                db=db, request=request, current_user=user,
                key=key, scope={...}, args=args,
                authorized_scope=scope,
            )
            return result

        spawner = CapabilitiesGatewaySpawner(dispatcher=my_dispatcher)
    """

    def __init__(
        self,
        *,
        dispatcher: CapabilityDispatcher,
        default_args: dict[str, Any] | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._default_args = dict(default_args or {})

    async def spawn(
        self,
        *,
        task: Task,
        session_id: str,
        attempt: int,
    ) -> Handoff:
        if not task.capability:
            raise SpawnerError(
                f"task '{task.name}' has no capability set; "
                "CapabilitiesGatewaySpawner requires task.capability",
                error_type="MissingCapability",
            )

        merged_args = {
            **self._default_args,
            **task.args,
            "_choreo_session_id": session_id,
            "_choreo_task_name": task.name,
            "_choreo_attempt": attempt,
        }

        try:
            result = await self._dispatcher(task.capability, merged_args)
        except SpawnerError:
            raise
        except Exception as exc:
            raise SpawnerError(
                str(exc) or exc.__class__.__name__,
                error_type=exc.__class__.__name__,
            ) from exc

        if not isinstance(result, dict):
            raise SpawnerError(
                f"dispatcher returned non-dict result: {type(result).__name__}",
                error_type="BadDispatcherShape",
            )

        if not _result_is_success(result):
            # Propagate any verifier-emitted ``choreo_retry`` diagnosis
            # through to the runner so the synthetic failure handoff
            # carries it as evidence and the retry-hint loop can fire.
            failure_evidence: dict[str, Any] = {}
            choreo_retry = result.get("choreo_retry")
            if isinstance(choreo_retry, dict):
                failure_evidence["choreo_retry"] = choreo_retry
            raise SpawnerError(
                _extract_error_text(result),
                error_type=_classify_error_type(result),
                evidence=failure_evidence or None,
            )

        return Handoff(
            session_id=session_id,
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary=_extract_summary(result),
            artifacts=_extract_artifacts(result),
            evidence=_extract_evidence(result, capability=task.capability),
        )
