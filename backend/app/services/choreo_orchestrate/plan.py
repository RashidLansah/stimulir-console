"""Plan + Task schema.

A Plan is the persisted work-graph the planner publishes. The runner reads
it, dispatches tasks whose deps are satisfied, and collects handoffs. The
Plan itself never changes during a run; replanning emits a *new* Plan.

Shape mirrors the Cursor `/orchestrate` plugin's `plan.json` so we can
adopt the same prompt templates without reshaping the data layer later.
"""
from __future__ import annotations

import enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TaskType(str, enum.Enum):
    WORKER = "worker"
    SUBPLANNER = "subplanner"
    VERIFIER = "verifier"


class TaskRunStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    ERROR = "error"


class PlanValidationError(ValueError):
    """Raised when a Plan fails structural validation."""


class Task(BaseModel):
    """One node in the plan graph.

    `name` is kebab-case so it slots cleanly into Choreo step ids and any
    downstream filesystem paths.
    """

    model_config = ConfigDict(frozen=False, str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    type: TaskType
    scoped_goal: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    acceptance: list[str] = Field(default_factory=list)
    verifies: str | None = Field(
        default=None,
        description="For type=verifier: the worker task this verifies.",
    )
    capability: str | None = Field(
        default=None,
        description="capabilities_gateway key; None for pure-LLM workers.",
    )
    args: dict[str, Any] = Field(default_factory=dict)
    max_attempts: int = Field(default=2, ge=1, le=5)
    timeout_seconds: int = Field(default=600, ge=10, le=3600)


class Plan(BaseModel):
    """The full work-graph for one orchestrated run.

    Identity (`session_id`, `root_slug`) is the planner's responsibility;
    the runner treats the Plan as immutable.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    session_id: str = Field(min_length=1)
    business_profile_id: str | None = Field(
        default=None,
        description="UUID of the business profile this plan is scoped to. "
        "Optional in the schema for forward-compat; the API layer "
        "enforces presence + membership.",
    )
    user_id: str | None = Field(
        default=None,
        description="UUID of the tenant user (account) that initiated this "
        "plan. Persisted to ``choreo_plans.user_id`` for per-user "
        "attribution and filtering — orchestrator runs track at the "
        "user level, not just the organisation level.",
    )
    root_slug: str = Field(min_length=1, max_length=80)
    goal: str = Field(min_length=1)
    summary: str = ""
    tasks: list[Task] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_graph(self) -> Plan:
        names = [t.name for t in self.tasks]
        seen: set[str] = set()
        for n in names:
            if n in seen:
                raise PlanValidationError(f"duplicate task name: {n}")
            seen.add(n)

        name_set = set(names)
        for task in self.tasks:
            for dep in task.depends_on:
                if dep not in name_set:
                    raise PlanValidationError(
                        f"task '{task.name}' depends on unknown task '{dep}'"
                    )
            if task.type is TaskType.VERIFIER:
                if not task.verifies:
                    raise PlanValidationError(
                        f"verifier '{task.name}' must set 'verifies'"
                    )
                if task.verifies not in name_set:
                    raise PlanValidationError(
                        f"verifier '{task.name}' verifies unknown task '{task.verifies}'"
                    )
                if task.verifies not in task.depends_on:
                    task.depends_on = [*task.depends_on, task.verifies]

        _detect_cycle(self.tasks)
        return self

    def task(self, name: str) -> Task:
        for t in self.tasks:
            if t.name == name:
                return t
        raise KeyError(name)


def _detect_cycle(tasks: list[Task]) -> None:
    """Topological-sort-by-Kahn's-algorithm cycle check."""
    indegree: dict[str, int] = {t.name: 0 for t in tasks}
    edges: dict[str, list[str]] = {t.name: [] for t in tasks}
    for t in tasks:
        for dep in t.depends_on:
            edges[dep].append(t.name)
            indegree[t.name] += 1

    queue = [n for n, d in indegree.items() if d == 0]
    visited = 0
    while queue:
        n = queue.pop()
        visited += 1
        for m in edges[n]:
            indegree[m] -= 1
            if indegree[m] == 0:
                queue.append(m)
    if visited != len(tasks):
        cycle_nodes = sorted(n for n, d in indegree.items() if d > 0)
        raise PlanValidationError(
            f"plan has a dependency cycle involving: {cycle_nodes}"
        )
