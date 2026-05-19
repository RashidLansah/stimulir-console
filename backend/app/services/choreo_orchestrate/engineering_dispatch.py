"""Dispatch Engineering workspace coding tasks through choreo_orchestrate.

Choreo supervises lifecycle and durability. The actual coding loop stays in
Agent OS + Pi through the existing code-runtime compatibility API.
"""
from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from app.services.choreo_orchestrate.durable import publish_plan
from app.services.choreo_orchestrate.plan import Plan, Task, TaskType
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository


def _text_arg(args: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48].strip("-") or "engineering-task"


def _summary(args: dict[str, Any]) -> str:
    explicit = _text_arg(args, "summary", "title", "taskTitle", "task_title")
    if explicit:
        return explicit[:120]
    prompt = _text_arg(args, "taskPrompt", "prompt", "sourcePrompt")
    compact = " ".join(prompt.split())
    return (compact[:117] + "...") if len(compact) > 120 else (compact or "Engineering coding task")


def build_engineering_task_plan(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
) -> Plan:
    clean_args = {k: v for k, v in dict(args or {}).items() if not str(k).startswith("_")}
    summary = _summary(clean_args)
    timeout_seconds = int(clean_args.get("timeoutSeconds") or clean_args.get("timeout_seconds") or 900)
    timeout_seconds = max(60, min(timeout_seconds, 1800))
    # Per-tenant-user attribution: orchestrator threads the initiating
    # user's id through args as ``userId``; promote it to a top-level
    # Plan field so the row gets an indexed user_id column.
    user_id = str(clean_args.get("userId") or clean_args.get("user_id") or "").strip() or None

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        user_id=user_id,
        root_slug=f"engineering-{_slug(summary)}",
        goal=f"Run Agent OS + Pi for Engineering task: {summary}",
        summary=f"Engineering code-runtime task for {summary}",
        tasks=[
            Task(
                name="prepare-runtime",
                type=TaskType.WORKER,
                scoped_goal=(
                    "Create or resume the Agent OS code-runtime session, resolve repo/task context, "
                    "bootstrap Stimulir MCP context files, and import the GitHub repo when one is resolved."
                ),
                capability="prepare_engineering_code_runtime",
                args=clean_args,
                acceptance=[
                    "Agent OS runtime is reachable",
                    "Workspace session id and cwd are resolved",
                    "Repo context is imported or scratch workspace mode is explicit",
                ],
                max_attempts=2,
                timeout_seconds=min(timeout_seconds, 300),
            ),
            Task(
                name="implement-with-pi",
                type=TaskType.WORKER,
                scoped_goal=(
                    "Dispatch exactly one structured task handoff to Pi through Agent OS. "
                    "Pi owns repo inspection, edits, commands, tests, and git operations."
                ),
                capability="run_engineering_code_runtime_task",
                depends_on=["prepare-runtime"],
                args=clean_args,
                acceptance=[
                    "Prompt was sent to Agent OS + Pi",
                    "The runtime produced terminal turn evidence",
                    "No direct HybrIE fallback was used",
                ],
                max_attempts=2,
                timeout_seconds=timeout_seconds,
            ),
            Task(
                name="collect-implementation",
                type=TaskType.VERIFIER,
                scoped_goal=(
                    "Collect the Agent OS + Pi terminal evidence, assistant output, tool calls, "
                    "changed files, and blocker/error details from implement-with-pi."
                ),
                capability="collect_engineering_code_runtime_result",
                depends_on=["implement-with-pi"],
                verifies="implement-with-pi",
                args={},
                acceptance=[
                    "Developer session id and terminal runtime status are captured",
                    "Assistant output or blocker details are preserved",
                ],
                max_attempts=1,
                timeout_seconds=60,
            ),
            Task(
                name="verify-work",
                type=TaskType.VERIFIER,
                scoped_goal=(
                    "Validate that Pi completed the requested coding/programmatic task from collected evidence. "
                    "This verifier is read-only and must not edit files."
                ),
                capability="verify_engineering_code_runtime_result",
                depends_on=["collect-implementation"],
                verifies="collect-implementation",
                args={},
                acceptance=[
                    "Terminal evidence indicates a completed code-runtime turn",
                    "Errors or blocked states are reported explicitly",
                ],
                max_attempts=1,
                timeout_seconds=60,
            ),
            Task(
                name="sync-back",
                type=TaskType.VERIFIER,
                scoped_goal=(
                    "Persist final delivery metadata for Stimulir/GitHub/Linear surfaces without "
                    "running another coding agent."
                ),
                capability="sync_engineering_code_runtime_result",
                depends_on=["verify-work"],
                verifies="verify-work",
                args={},
                acceptance=[
                    "Final Choreo handoff contains delivery status and session identifiers",
                    "No duplicate implementation work was started",
                ],
                max_attempts=1,
                timeout_seconds=60,
            ),
        ],
    )


async def dispatch_engineering_task(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
    repository: ChoreoOrchestrateRepository | None = None,
) -> dict[str, Any]:
    plan = build_engineering_task_plan(
        business_profile_id=business_profile_id,
        session_id=session_id,
        args=args,
    )
    plan_id = await publish_plan(plan, repository=repository)
    return {
        "plan_id": str(plan_id),
        "root_slug": plan.root_slug,
        "summary": plan.summary,
    }
