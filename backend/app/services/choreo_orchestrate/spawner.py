"""Spawner abstraction: 'how do we actually run one task?'

The runner only knows how to walk the dependency graph and persist
handoffs. It delegates per-task execution to a Spawner. Real impls will
wrap capabilities_gateway, the browser-service sidecar, and the
code_runtime_service. Tests use FakeSpawner.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Protocol

from app.services.choreo_orchestrate.handoff import Handoff
from app.services.choreo_orchestrate.plan import Task


class SpawnerError(Exception):
    """Raised by a spawner when the underlying execution dies before it
    can produce its own Handoff. The runner catches this and synthesizes
    a failure handoff via the classifier.

    The spawner should fill `error_text`, `error_type`, and any timing
    info it has so the classifier has evidence to work with.
    """

    def __init__(
        self,
        message: str,
        *,
        error_type: str = "",
        duration_seconds: float | None = None,
        exit_code: int | None = None,
        evidence: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.error_text: str = message
        self.error_type: str = error_type
        self.duration_seconds: float | None = duration_seconds
        self.exit_code: int | None = exit_code
        # Optional structured evidence the spawner wants the runner to
        # carry onto the synthetic failure handoff. Verifier capabilities
        # use this to surface a ``choreo_retry`` diagnosis so the runner's
        # verifier→worker retry-hint loop can fire without needing a
        # separate protocol for "verifier ran successfully but said the
        # work was bad".
        self.evidence: dict = dict(evidence or {})


class Spawner(Protocol):
    """One method: take a task + its session_id + attempt number, return
    a Handoff or raise SpawnerError.

    A spawner SHOULD honor `task.timeout_seconds` and raise SpawnerError
    on timeout so the classifier can flag it as cap-hit.
    """

    async def spawn(
        self,
        *,
        task: Task,
        session_id: str,
        attempt: int,
    ) -> Handoff:
        ...


_FakeHandler = Callable[[Task, int], Awaitable[Handoff]]


class FakeSpawner:
    """Test spawner. Maps task.name -> handler coroutine.

    Handlers can:
      - return a Handoff (clean self-report)
      - raise SpawnerError (worker died, runner synthesizes postmortem)
      - raise any other exception (treated like SpawnerError with
        error_type set to the exception class name)

    Use `set_handler(name, handler)` or pass `handlers=` at construction.
    """

    def __init__(
        self,
        handlers: dict[str, _FakeHandler] | None = None,
    ) -> None:
        self._handlers: dict[str, _FakeHandler] = dict(handlers or {})
        self.spawn_log: list[tuple[str, int]] = []

    def set_handler(self, name: str, handler: _FakeHandler) -> None:
        self._handlers[name] = handler

    async def spawn(
        self,
        *,
        task: Task,
        session_id: str,
        attempt: int,
    ) -> Handoff:
        self.spawn_log.append((task.name, attempt))
        handler = self._handlers.get(task.name)
        if handler is None:
            raise SpawnerError(
                f"no FakeSpawner handler registered for task '{task.name}'",
                error_type="MissingHandler",
            )
        try:
            if task.timeout_seconds:
                return await asyncio.wait_for(
                    handler(task, attempt), timeout=task.timeout_seconds
                )
            return await handler(task, attempt)
        except SpawnerError:
            raise
        except asyncio.TimeoutError as exc:
            raise SpawnerError(
                f"timeout after {task.timeout_seconds}s",
                error_type="TimeoutError",
                duration_seconds=float(task.timeout_seconds),
            ) from exc
        except Exception as exc:
            raise SpawnerError(
                str(exc) or exc.__class__.__name__,
                error_type=exc.__class__.__name__,
            ) from exc
