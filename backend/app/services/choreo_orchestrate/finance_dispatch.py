"""Helpers for dispatching finance_ops skills via choreo_orchestrate.

The financial_modeling skill emits `run_choreo_financial_model_workbook`.
This module publishes a choreo_orchestrate Plan with build-workbook
(worker, capability=generate_financial_model_workbook) and verify-workbook
(verifier). The chat UI subscribes to the plan's handoff stream and
renders incremental progress instead of holding the chat turn open.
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
    currency = str(args.get("currency") or "").strip()
    raw_timeline = args.get("timelineMonths")
    if raw_timeline is None:
        raw_timeline = args.get("timeline_months")
    timeline_months: int | None = None
    try:
        if raw_timeline is not None:
            timeline_months = int(raw_timeline)
    except (TypeError, ValueError):
        timeline_months = None
    if timeline_months is not None:
        timeline_months = max(1, min(timeline_months, 60))

    timeline_phrase = (
        f"over {timeline_months} months"
        if timeline_months is not None
        else "using the projection timeline supplied in args or sourcePrompt"
    )
    currency_phrase = f" in {currency}" if currency else ""
    timeline_acceptance = (
        f"Timeline = {timeline_months} months"
        if timeline_months is not None
        else "Timeline matches the explicit user/source assumptions"
    )
    currency_acceptance = (
        f"Currency = {currency}"
        if currency
        else "Currency matches the explicit user/source assumptions"
    )

    worker_goal = (
        f"Build a financial model workbook titled '{summary}' {timeline_phrase}"
        f"{currency_phrase}. Use the assumptions "
        "block in args.assumptions and the user prompt in args.sourcePrompt "
        "to populate revenue, cost, and cash sheets. The capability "
        "generate_financial_model_workbook owns the artifact compilation; "
        "this task simply routes inputs through and surfaces the result."
    )
    verifier_goal = (
        f"Verify the financial model workbook for '{summary}'. Inspect "
        "the artifact payload returned by build-workbook: check that the "
        f"expected sheets exist, {timeline_acceptance.lower()}, and the "
        "input assumptions are echoed "
        "without silent mutation. Start the response with exactly one verdict "
        "line using the shared verifier enum, for example "
        "`Verdict: live-ui-verified`. Allowed values: live-ui-verified, "
        "unit-test-verified, type-check-only, verifier-blocked, verifier-failed. "
        "Then include concrete execution evidence."
    )

    # Per-tenant-user attribution: orchestrator/UI threads the initiating
    # user's id through args as ``userId``; promote it to a top-level
    # Plan field so the row gets an indexed user_id column.
    user_id = str(args.get("userId") or args.get("user_id") or "").strip() or None

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        user_id=user_id,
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
                    timeline_acceptance,
                    currency_acceptance,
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
