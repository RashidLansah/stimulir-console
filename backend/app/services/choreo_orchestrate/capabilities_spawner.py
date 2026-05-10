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
    direct = result.get("artifact")
    if isinstance(direct, dict):
        arts.append(direct)
    artifact_payload = result.get("artifactPayload")
    if isinstance(artifact_payload, dict):
        arts.append(artifact_payload)
    artifacts = result.get("artifacts")
    if isinstance(artifacts, list):
        for a in artifacts:
            if isinstance(a, dict):
                arts.append(a)
    cards = result.get("cards")
    if isinstance(cards, list):
        for c in cards:
            if isinstance(c, dict) and c.get("payload") and c.get("type"):
                arts.append({"type": c.get("type"), "payload": c.get("payload")})
    return arts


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
            raise SpawnerError(
                _extract_error_text(result),
                error_type=_classify_error_type(result),
            )

        return Handoff(
            session_id=session_id,
            target=task.name,
            attempt=attempt,
            status=HandoffStatus.SUCCESS,
            summary=_extract_summary(result),
            artifacts=_extract_artifacts(result),
            evidence={
                "capability": task.capability,
                **{
                    k: v
                    for k, v in result.items()
                    if k in {"chainId", "invocationId", "taskId", "artifactId"}
                    and v is not None
                },
            },
        )
