"""Helpers for dispatching legal_ops skills via choreo_orchestrate.

These functions are the bridge between capabilities_gateway handlers
(which receive the user's tool_intents call) and the choreo_orchestrate
loop (which actually drives the worker + verifier). Each helper:

  1. Builds a Plan with the legal skill as a worker + matching verifier.
  2. Calls publish_plan to persist the plan row.
  3. Returns a {plan_id, root_slug, summary} dict the gateway handler
     wraps into its capability response (cards / uiActions).

Event emission (choreo.send_event) is the *gateway handler's*
responsibility — splitting persistence from event-emission lets the
handler run in its own DB transaction and emit on commit.
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from app.services.choreo_orchestrate.durable import publish_plan
from app.services.choreo_orchestrate.plan import Plan, Task, TaskType
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

logger = logging.getLogger(__name__)


def _document_summary(args: dict[str, Any]) -> str:
    """Pull a one-line description of what's being reviewed for the
    plan's `goal` and `summary` fields."""
    for key in ("documentTitle", "title", "documentRef", "subject"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:120]
    return "untitled document"


def build_contract_review_plan(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
) -> Plan:
    """Plan: contract-review (worker) -> verify-contract-review (verifier).

    The worker's scoped_goal carries the review brief; the verifier's
    scoped_goal asks for an evidence-block check on the worker's output.
    Both reference the same documentRef so the LLMSpawner has the input
    in the user message.
    """
    summary = _document_summary(args)
    document_ref = str(args.get("documentRef") or args.get("artifactId") or "").strip()
    document_text = str(args.get("documentText") or args.get("text") or "").strip()
    checklist = args.get("checklist") if isinstance(args.get("checklist"), list) else None

    worker_goal_lines = [
        f"Review the contract titled '{summary}' against the standard "
        "Material Clauses checklist.",
    ]
    if document_ref:
        worker_goal_lines.append(f"Document reference: {document_ref}")
    if document_text:
        worker_goal_lines.append("Document text follows below.\n\n" + document_text[:8000])
    if checklist:
        worker_goal_lines.append(
            "Focus checklist: " + ", ".join(str(c) for c in checklist if str(c).strip())
        )
    worker_goal_lines.append(
        "Emit the structured Markdown report described in the contract_review "
        "skill, ending with the `acceptance:` block."
    )
    worker_goal = "\n".join(worker_goal_lines)

    verifier_goal = (
        f"Verify the contract review for '{summary}'. Read the worker's "
        "Markdown output, parse its `acceptance:` block, and emit one of "
        "the legal verdicts (live-doc-verified, evidence-block-verified, "
        "format-only, verifier-blocked, verifier-failed) with concrete "
        "execution evidence."
    )

    user_id = str(args.get("userId") or args.get("user_id") or "").strip() or None

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        user_id=user_id,
        root_slug=f"legal-review-{summary[:40].lower().replace(' ', '-') or 'doc'}",
        goal=f"Review and verify the contract '{summary}'",
        summary=f"Legal contract review for {summary}",
        tasks=[
            Task(
                name="contract-review",
                type=TaskType.WORKER,
                scoped_goal=worker_goal,
                capability="contract_review",
                args={k: v for k, v in args.items() if not k.startswith("_")},
                acceptance=[
                    "Material clauses table populated with risk levels",
                    "Acceptance block parses with clauses_reviewed >= 1",
                ],
                max_attempts=2,
                timeout_seconds=900,
            ),
            Task(
                name="verify-contract-review",
                type=TaskType.VERIFIER,
                scoped_goal=verifier_goal,
                capability="verify_contract_review",
                verifies="contract-review",
                acceptance=[
                    "Verdict line emitted with one of the documented values",
                    "Execution section names every check actually run",
                ],
                max_attempts=1,
                timeout_seconds=300,
            ),
        ],
    )


def build_compliance_check_plan(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
) -> Plan:
    """Plan: compliance-check (worker only). No verifier yet —
    compliance checks are sufficiently structured (regulation cited per
    requirement) that the worker self-verifies."""
    regulation = str(args.get("regulation") or "").strip() or "the named regulation"
    subject = _document_summary(args)
    jurisdiction = str(args.get("jurisdiction") or "").strip()

    worker_goal_lines = [
        f"Check '{subject}' for compliance with {regulation}.",
    ]
    if jurisdiction:
        worker_goal_lines.append(f"Jurisdiction: {jurisdiction}")
    document_text = str(args.get("documentText") or args.get("text") or "").strip()
    if document_text:
        worker_goal_lines.append("Subject text follows.\n\n" + document_text[:8000])
    worker_goal_lines.append(
        "Emit the structured Markdown report described in the compliance_check "
        "skill, with cited article/section numbers and the trailing `acceptance:` "
        "block."
    )

    user_id = str(args.get("userId") or args.get("user_id") or "").strip() or None

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        user_id=user_id,
        root_slug=f"legal-compliance-{regulation[:40].lower().replace(' ', '-')}",
        goal=f"Compliance check: {subject} vs {regulation}",
        summary=f"Compliance check for {subject} against {regulation}",
        tasks=[
            Task(
                name="compliance-check",
                type=TaskType.WORKER,
                scoped_goal="\n".join(worker_goal_lines),
                capability="compliance_check",
                args={k: v for k, v in args.items() if not k.startswith("_")},
                acceptance=[
                    "Requirement matrix populated with status + cited source",
                    "Acceptance block parses with requirements_assessed >= 1",
                ],
                max_attempts=2,
                timeout_seconds=900,
            ),
        ],
    )


async def dispatch_contract_review(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
    repository: ChoreoOrchestrateRepository | None = None,
) -> dict[str, Any]:
    """Persist a contract-review plan and return identifiers the
    capability handler can put in a card. The handler is responsible for
    emitting choreo.send_event afterwards.
    """
    plan = build_contract_review_plan(
        business_profile_id=business_profile_id,
        session_id=session_id,
        args=args,
    )
    plan_id = await publish_plan(plan, repository=repository)
    logger.info(
        "legal_dispatch: published contract review plan_id=%s session=%s",
        plan_id,
        session_id,
    )
    return {
        "plan_id": str(plan_id),
        "root_slug": plan.root_slug,
        "summary": plan.summary,
    }


async def dispatch_compliance_check(
    *,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
    repository: ChoreoOrchestrateRepository | None = None,
) -> dict[str, Any]:
    plan = build_compliance_check_plan(
        business_profile_id=business_profile_id,
        session_id=session_id,
        args=args,
    )
    plan_id = await publish_plan(plan, repository=repository)
    logger.info(
        "legal_dispatch: published compliance check plan_id=%s session=%s",
        plan_id,
        session_id,
    )
    return {
        "plan_id": str(plan_id),
        "root_slug": plan.root_slug,
        "summary": plan.summary,
    }
