"""Helpers for dispatching finance_ops skills via choreo_orchestrate.

Today the financial_modeling skill dispatches directly to
generate_financial_model_workbook, which queues a Choreo function and
returns immediately. The chat experience shows a spinner for ~5 minutes
and dies on any transient hiccup with no postmortem.

This module adds the planner / worker / verifier layer on top: a
choreo_orchestrate Plan with build_workbook (worker, capability=
generate_financial_model_workbook) and verify_workbook (verifier).
The chat UI subscribes to the plan's handoff stream and renders
incremental progress instead of the long spinner.
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.services.choreo_orchestrate.durable import publish_plan
from app.services.choreo_orchestrate.plan import Plan, Task, TaskType
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

logger = logging.getLogger(__name__)


def _workbook_summary(args: dict[str, Any]) -> str:
    for key in ("title", "modelName", "subject"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:120]
    return "untitled financial model"


def build_financial_modeling_plan(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
) -> Plan:
    """Plan: build-workbook (worker) -> verify-workbook (verifier).

    The worker dispatches `generate_financial_model_workbook` via the
    CapabilitiesGatewaySpawner; the existing capability handler does
    the actual workbook compilation. The verifier checks acceptance
    against the worker's emitted artifact (e.g., that the structured
    sheets exist and assumption echoes match the inputs).
    """
    summary = _workbook_summary(args)
    currency = str(args.get("currency") or "GBP").strip() or "GBP"
    raw_timeline = args.get("timelineMonths")
    if raw_timeline is None:
        raw_timeline = args.get("timeline_months")
    if raw_timeline is None:
        raw_timeline = 12
    try:
        timeline_months = int(raw_timeline)
    except (TypeError, ValueError):
        timeline_months = 12
    timeline_months = max(1, min(timeline_months, 60))

    worker_goal = (
        f"Build a financial model workbook titled '{summary}' over "
        f"{timeline_months} months in {currency}. Use the assumptions "
        "block in args.assumptions and the user prompt in args.sourcePrompt "
        "to populate revenue, cost, and cash sheets. The capability "
        "generate_financial_model_workbook owns the artifact compilation; "
        "this task simply routes inputs through and surfaces the result."
    )
    verifier_goal = (
        f"Verify the financial model workbook for '{summary}'. Inspect "
        "the artifact payload returned by build-workbook: check that the "
        "expected sheets exist, the timeline matches "
        f"{timeline_months} months, and the input assumptions are echoed "
        "without silent mutation. Emit a verdict (live-doc-verified, "
        "evidence-block-verified, format-only, verifier-blocked, or "
        "verifier-failed) with concrete execution evidence."
    )

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        root_slug=f"finance-model-{summary[:40].lower().replace(' ', '-') or 'workbook'}",
        goal=f"Build and verify the financial model '{summary}'",
        summary=f"Financial model build for {summary}",
        tasks=[
            Task(
                name="build-workbook",
                type=TaskType.WORKER,
                scoped_goal=worker_goal,
                capability="generate_financial_model_workbook",
                args={k: v for k, v in args.items() if not k.startswith("_")},
                acceptance=[
                    "Workbook artifact emitted with the expected sheet set",
                    f"Timeline = {timeline_months} months",
                    f"Currency = {currency}",
                ],
                max_attempts=2,
                timeout_seconds=900,
            ),
            Task(
                name="verify-workbook",
                type=TaskType.VERIFIER,
                scoped_goal=verifier_goal,
                verifies="build-workbook",
                acceptance=[
                    "Verdict line emitted with one of the documented values",
                    "Execution section names every check actually run",
                ],
                max_attempts=1,
                timeout_seconds=300,
            ),
        ],
    )


async def dispatch_financial_modeling(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
    repository: ChoreoOrchestrateRepository | None = None,
) -> dict[str, Any]:
    plan = build_financial_modeling_plan(
        business_profile_id=business_profile_id,
        session_id=session_id,
        args=args,
    )
    plan_id = await publish_plan(plan, repository=repository)
    logger.info(
        "finance_dispatch: published financial modeling plan_id=%s session=%s",
        plan_id,
        session_id,
    )
    return {
        "plan_id": str(plan_id),
        "root_slug": plan.root_slug,
        "summary": plan.summary,
    }
