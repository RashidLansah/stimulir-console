"""Dispatch Growth worker skills through choreo_orchestrate.

Growth chat skills should publish a Choreo plan first, then let the
existing Growth worker capabilities queue their domain-specific harnesses.
The direct `run_growth_*` capabilities remain internal execution targets so
we do not recurse back into the Choreo wrapper from durable workers.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.services.choreo_orchestrate.durable import publish_plan
from app.services.choreo_orchestrate.plan import Plan, Task, TaskType
from app.services.choreo_orchestrate.repository import ChoreoOrchestrateRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GrowthWorkerSpec:
    label: str
    task_name: str
    wait_task_name: str
    capability: str
    timeout_seconds: int
    default_summary: str


GROWTH_WORKER_SPECS: dict[str, GrowthWorkerSpec] = {
    "demand_radar": GrowthWorkerSpec(
        label="Demand Radar",
        task_name="dispatch-demand-radar",
        wait_task_name="collect-demand-radar",
        capability="run_growth_radar",
        timeout_seconds=300,
        default_summary="fresh demand radar scan",
    ),
    "demand_radar_search": GrowthWorkerSpec(
        label="Demand Radar search",
        task_name="dispatch-demand-radar-search",
        wait_task_name="collect-demand-radar-search",
        capability="run_growth_radar_search",
        timeout_seconds=300,
        default_summary="ad hoc demand radar search",
    ),
    "company_research": GrowthWorkerSpec(
        label="Company research",
        task_name="dispatch-company-research",
        wait_task_name="collect-company-research",
        capability="run_growth_research",
        timeout_seconds=300,
        default_summary="growth company research",
    ),
    "content_chain": GrowthWorkerSpec(
        label="Content Skill Graph",
        task_name="dispatch-content-chain",
        wait_task_name="collect-content-chain",
        capability="generate_growth_content_chain",
        timeout_seconds=300,
        default_summary="growth content chain",
    ),
    "experiment": GrowthWorkerSpec(
        label="Experiment runner",
        task_name="dispatch-growth-experiment",
        wait_task_name="collect-growth-experiment",
        capability="run_growth_experiment",
        timeout_seconds=300,
        default_summary="growth experiment",
    ),
}


def _text_arg(args: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _list_arg_summary(args: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = args.get(key)
        if isinstance(value, list):
            items = [str(item).strip() for item in value if str(item).strip()]
            if items:
                return ", ".join(items[:3])
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48].strip("-") or "growth-worker"


def _worker_summary(worker_key: str, args: dict[str, Any], spec: GrowthWorkerSpec) -> str:
    if worker_key == "demand_radar":
        return _list_arg_summary(args, "platforms", "topicIds") or spec.default_summary
    if worker_key == "demand_radar_search":
        return _list_arg_summary(args, "keywords") or _text_arg(args, "platform") or spec.default_summary
    if worker_key == "company_research":
        return (
            _text_arg(args, "artifactName", "artifact_name")
            or _text_arg(args, "query", "brief")
            or _list_arg_summary(args, "companies", "targetUrls", "target_urls")
            or spec.default_summary
        )
    if worker_key == "content_chain":
        return _text_arg(args, "artifactName", "artifact_name") or _text_arg(args, "topic") or spec.default_summary
    if worker_key == "experiment":
        return _text_arg(args, "experimentId") or spec.default_summary
    return spec.default_summary


def build_growth_worker_plan(
    *,
    worker_key: str,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
) -> Plan:
    spec = GROWTH_WORKER_SPECS.get(worker_key)
    if spec is None:
        raise ValueError(f"Unknown Growth worker key: {worker_key}")

    clean_args = {k: v for k, v in dict(args or {}).items() if not str(k).startswith("_")}
    summary_subject = _worker_summary(worker_key, clean_args, spec)
    summary = f"{spec.label} dispatch for {summary_subject}"
    scoped_goal = (
        f"Queue the existing Growth {spec.label} harness for '{summary_subject}' via "
        f"`{spec.capability}`. Do not execute a direct chat auto-dispatch path; "
        "publish progress through the Choreo handoff stream and let the Growth worker "
        "own the domain-specific artifact generation."
    )
    user_id = str(clean_args.get("userId") or clean_args.get("user_id") or "").strip() or None

    return Plan(
        session_id=session_id,
        business_profile_id=str(business_profile_id),
        user_id=user_id,
        root_slug=f"growth-{worker_key.replace('_', '-')}-{_slug(summary_subject)}",
        goal=f"Orchestrate Growth {spec.label}: {summary_subject}",
        summary=summary,
        tasks=[
            Task(
                name=spec.task_name,
                type=TaskType.WORKER,
                scoped_goal=scoped_goal,
                capability=spec.capability,
                args=clean_args,
                acceptance=[
                    "Growth worker queue request completed through the internal capability",
                    "Chat received a Choreo handoff card instead of a direct run-radar spinner",
                ],
                max_attempts=2,
                timeout_seconds=spec.timeout_seconds,
            ),
            Task(
                name=spec.wait_task_name,
                type=TaskType.VERIFIER,
                scoped_goal=(
                    f"Wait for the Growth {spec.label} worker queued by `{spec.capability}` to reach "
                    "a terminal state, then return the final worker ext-app card and artifact payloads. "
                    "Do not mark Choreo complete at dispatch time."
                ),
                capability="await_growth_worker_task",
                depends_on=[spec.task_name],
                verifies=spec.task_name,
                args={
                    "workerKey": worker_key,
                    "waitTimeoutSeconds": spec.timeout_seconds,
                },
                acceptance=[
                    "Concrete Growth worker task id was collected from the dispatch handoff",
                    "Worker reached a terminal state and the final card/artifact payload was returned",
                ],
                max_attempts=1,
                timeout_seconds=spec.timeout_seconds + 30,
            ),
        ],
    )


async def dispatch_growth_worker(
    *,
    worker_key: str,
    business_profile_id: UUID,
    session_id: str,
    args: dict[str, Any],
    repository: ChoreoOrchestrateRepository | None = None,
) -> dict[str, Any]:
    plan = build_growth_worker_plan(
        worker_key=worker_key,
        business_profile_id=business_profile_id,
        session_id=session_id,
        args=args,
    )
    plan_id = await publish_plan(plan, repository=repository)
    logger.info(
        "growth_dispatch: published %s plan_id=%s session=%s",
        worker_key,
        plan_id,
        session_id,
    )
    return {
        "plan_id": str(plan_id),
        "root_slug": plan.root_slug,
        "summary": plan.summary,
        "worker_key": worker_key,
    }
