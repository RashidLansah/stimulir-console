from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Header, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import (
    resolve_authorized_business_scope,
)
from app.api.v1.business_profiles import BusinessProfileOut, list_business_profiles
from app.api.v1.business_settings import BusinessAiAccessOut, get_business_ai_access
from app.api.v1.tasks import TaskOut
from app.core.database import get_db
from app.models.growth import DemandSignal, GrowthLead, PipelineStage
from app.models.task import Task

router = APIRouter()


def _has_requested_business_scope(
    request: Request,
    x_business_profile_id: Optional[str],
    business_profile_id: Optional[UUID],
) -> bool:
    return bool(
        str(request.query_params.get("business_profile_id") or "").strip()
        or str(x_business_profile_id or "").strip()
        or str(business_profile_id or "").strip()
    )


def _should_ignore_bootstrap_scope_error(exc: HTTPException, *, has_requested_scope: bool) -> bool:
    if not has_requested_scope:
        return False
    return exc.status_code in {400, 403, 404, 409, 422}


class OpsBootstrapTaskPageOut(BaseModel):
    skip: int
    limit: int
    returned: int
    total: int
    has_more: bool
    next_skip: Optional[int] = None
    items: List[TaskOut]


class OpsEmptyStatePromptOut(BaseModel):
    key: str
    label: str
    prompt: str
    variant: Literal["default", "accent"] = "default"
    action_type: Literal["prefill_prompt"] = "prefill_prompt"


OpsDomainKey = Literal["finance", "engineering", "growth", "legal"]


class OpsBootstrapOut(BaseModel):
    ops_workspace: OpsDomainKey
    ops_domain: OpsDomainKey
    month: Optional[str] = None
    fetched_at: datetime
    profiles: List[BusinessProfileOut]
    active_profile_id: Optional[UUID] = None
    ai_access: Optional[BusinessAiAccessOut] = None
    empty_state_prompts: List[OpsEmptyStatePromptOut] = []
    task_page: OpsBootstrapTaskPageOut


class OpsHomeSnapshotBucketOut(BaseModel):
    key: str
    label: str
    count: int


class OpsHomeSnapshotPreviewOut(BaseModel):
    id: str
    title: str
    subtitle: Optional[str] = None
    status: str
    confidence: Optional[float] = None
    entity_type: Optional[str] = None


class OpsHomeSnapshotOut(BaseModel):
    ops_workspace: OpsDomainKey
    ops_domain: OpsDomainKey
    business_profile_id: UUID
    business_name: Optional[str] = None
    month: Optional[str] = None
    fetched_at: datetime
    headline_label: str
    headline_value: int
    buckets: List[OpsHomeSnapshotBucketOut]
    preview: Optional[OpsHomeSnapshotPreviewOut] = None


async def _resolve_bootstrap_profile(
    *,
    db: AsyncSession,
    current_user: dict,
    business_profile_id: Optional[UUID],
) -> tuple[List[BusinessProfileOut], Optional[UUID]]:
    profiles = await list_business_profiles(
        skip=0,
        limit=100,
        db=db,
        current_user=current_user,
    )

    profile_ids: set[UUID] = set()
    for row in profiles:
        raw_id = row.get("id")
        try:
            profile_ids.add(UUID(str(raw_id)))
        except Exception:
            continue

    if business_profile_id and business_profile_id not in profile_ids:
        raise HTTPException(status_code=403, detail="Not a member of this business profile")

    active_profile_id: Optional[UUID] = business_profile_id
    if active_profile_id is None and profiles:
        try:
            active_profile_id = UUID(str(profiles[0].get("id")))
        except Exception:
            active_profile_id = None

    return profiles, active_profile_id


DEFAULT_EMPTY_STATE_PROMPTS: dict[str, list[dict[str, str]]] = {
    "finance": [
        {
            "key": "import-bank-statement",
            "label": "Import bank statement",
            "prompt": "Create new bank transaction tasks from this attached bank statement for reconciliation.",
        },
        {
            "key": "task-status",
            "label": "Task status",
            "prompt": "Show me the current finance task status and call out anything blocked, overdue, or waiting on review.",
        },
        {
            "key": "revenue-dashboard",
            "label": "Revenue dashboard",
            "prompt": "Build a revenue dashboard for this month and highlight the main drivers.",
        },
        {
            "key": "financial-model",
            "label": "Financial model",
            "prompt": (
                "Build an editable Stimulir financial model workbook for a 24-month GBP projection with sheets for "
                "Intro, Settings, Assumptions, Dashboard, Revenue, COGS, Payroll, OpEx, CAPEX, FS-Month, FS-Annual, "
                "Scenario Comparison, and Checks. Ask how to seed the model before generating, then collect any missing assumptions."
            ),
        },
        {
            "key": "missing-business-receipts",
            "label": "Missing receipts",
            "prompt": "Which business expenses are still missing receipts or invoices, and who do I need to chase?",
        },
        {
            "key": "cash-position",
            "label": "Cash position",
            "prompt": "What's our cash position this month, and how much runway do we have at the current burn?",
        },
        {
            "key": "bank-reconciliation",
            "label": "Bank reconciliation",
            "prompt": "Show me the unmatched bank transactions for this month and tell me what I can reconcile next.",
        },
    ],
    "growth": [
        {
            "key": "growth-overview",
            "label": "Growth overview",
            "prompt": "Give me a growth overview: signals captured this period, qualified leads, pipeline value, conversion rate, top bottlenecks, and the next recommended move. Render as the growth scorecard.",
        },
        {
            "key": "pipeline-status",
            "label": "Pipeline status",
            "prompt": "What's the status of my growth pipeline? How many signals, qualified leads, and active conversations?",
        },
        {
            "key": "find-prospects",
            "label": "Find prospects",
            "prompt": "Find me high-urgency signals that look like buying intent — prioritize the ones with company names.",
        },
        {
            "key": "run-radar-search",
            "label": "Run radar search",
            "prompt": "Run an ad hoc radar search for fresh demand signals on Reddit and LinkedIn for month-end close automation pain over the last 7 days.",
        },
        {
            "key": "market-simulation",
            "label": "Market simulation",
            "prompt": "Model the opportunity for finance teams struggling with month-end close and recommend the strongest growth angle to test next.",
        },
        {
            "key": "qualify-top-signals",
            "label": "Qualify top signals",
            "prompt": "Take the strongest recent demand signals and tell me which ones are worth qualifying into leads first.",
        },
        {
            "key": "experiment-status",
            "label": "Experiment status",
            "prompt": "Show me which growth experiments are running, winning, or should be stopped.",
        },
    ],
    "engineering": [
        # P0.7 HybrIE compute admin chips — prepended so the chat empty state
        # surfaces the most relevant starters for the new compute platform.
        # The downstream cap of nine entries (defaults[:9]) trims older chips
        # from the tail when needed.
        {
            "key": "hybrie-compare-deployment-modes",
            "label": "Compare deployment modes",
            "prompt": "Compare HybrIE deployment modes — BYOK, MI, and BYOC — with pricing and tradeoffs.",
        },
        {
            "key": "hybrie-issue-api-key",
            "label": "Issue HybrIE API key",
            "prompt": "Issue a HybrIE API key for production.",
        },
        {
            "key": "hybrie-add-byok-openai",
            "label": "Add OpenAI key",
            "prompt": "Add my OpenAI key for the team.",
        },
        {
            "key": "hybrie-list-api-keys",
            "label": "List API keys",
            "prompt": "List my API keys.",
        },
        {
            "key": "hybrie-usage-this-month",
            "label": "HybrIE usage this month",
            "prompt": "Show this month's HybrIE inference usage.",
        },
        {
            "key": "hybrie-list-byok",
            "label": "List BYOK credentials",
            "prompt": "List my BYOK credentials.",
        },
        {
            "key": "pr-review-queue",
            "label": "PR review queue",
            "prompt": "What PRs need review? Show me the open ones and flag any that are blocking.",
        },
        {
            "key": "deploy-status",
            "label": "Deploy status",
            "prompt": "What's the current deployment status across environments? Any failed or pending deploys?",
        },
        {
            "key": "engineering-overview",
            "label": "Engineering overview",
            "prompt": "Give me a quick overview of engineering activity — open PRs and the current Linear backlog.",
        },
        {
            "key": "integration-status",
            "label": "Integration status",
            "prompt": "What engineering integrations are connected right now, and is Linear set up correctly for this workspace?",
        },
        {
            "key": "task-status",
            "label": "Task status",
            "prompt": "Show me the current engineering task status and call out anything blocked, failing, or waiting on review.",
        },
        {
            "key": "sync-linear",
            "label": "Sync Linear",
            "prompt": "Refresh the Linear backlog for this workspace and tell me what changed.",
        },
        {
            "key": "review-blockers",
            "label": "Review blockers",
            "prompt": "Show me pull requests or engineering tasks that are blocked on review, failing checks, or missing owners.",
        },
    ],
    "legal": [
        {
            "key": "companies-house-filing",
            "label": "Companies House filing",
            "prompt": "Help me file a Companies House update for this company. Start by identifying the right form and what details you need.",
        },
        {
            "key": "confirmation-statement",
            "label": "Confirmation statement",
            "prompt": "Help me prepare and file the next Companies House confirmation statement.",
        },
        {
            "key": "registered-office",
            "label": "Registered office",
            "prompt": "Help me change the registered office address at Companies House and avoid duplicated address fields.",
        },
        {
            "key": "officer-change",
            "label": "Officer change",
            "prompt": "Help me appoint, update, or terminate a company officer at Companies House.",
        },
        {
            "key": "psc-update",
            "label": "PSC update",
            "prompt": "Help me update the PSC register and file the matching Companies House form.",
        },
        {
            "key": "share-allotment",
            "label": "Share allotment",
            "prompt": "Help me prepare a share allotment filing and identify the details needed for SH01.",
        },
        {
            "key": "registered-email",
            "label": "Registered email",
            "prompt": "Help me update the registered email address for this company.",
        },
    ],
}


ONBOARDING_EMPTY_STATE_PROMPTS: dict[str, dict[str, str]] = {
    "finance": {
        "key": "connect-first-integration",
        "label": "Connect first integration",
        "prompt": "Help me connect my first finance integration and recommend the best data source to start with.",
    },
    "growth": {
        "key": "connect-first-integration",
        "label": "Connect first integration",
        "prompt": "Help me connect my first growth integration and recommend the best source to start with.",
    },
    "engineering": {
        "key": "connect-first-integration",
        "label": "Connect first integration",
        "prompt": "Help me connect my first engineering integration and recommend the best source to start with.",
    },
    "legal": {
        "key": "start-company-record",
        "label": "Start company record",
        "prompt": "Help me set up the company legal record and identify which Companies House filing is due first.",
    },
}


def _profile_has_active_integrations(profile: Optional[dict]) -> bool:
    if not profile:
        return False

    rows = profile.get("integrations")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and str(row.get("status") or "").strip().lower() == "active":
                return True

    primary = profile.get("integration")
    if isinstance(primary, dict) and str(primary.get("status") or "").strip().lower() == "active":
        return True

    return False


def _profile_is_setup_draft(profile: Optional[dict]) -> bool:
    if not profile:
        return True
    metadata = profile.get("metadata") or {}
    if isinstance(metadata, dict):
        return metadata.get("setup_draft") is True or metadata.get("onboarding_status") == "draft"
    return False


def _build_empty_state_prompts(
    *,
    ops_domain: OpsDomainKey,
    profiles: List[dict],
    active_profile_id: Optional[UUID],
) -> List[OpsEmptyStatePromptOut]:
    defaults = DEFAULT_EMPTY_STATE_PROMPTS.get(ops_domain, DEFAULT_EMPTY_STATE_PROMPTS["finance"])
    active_profile = None
    active_profile_id_str = str(active_profile_id) if active_profile_id else ""
    if active_profile_id_str:
        active_profile = next(
            (row for row in profiles if str(row.get("id") or "").strip() == active_profile_id_str),
            None,
        )

    prompt_defs = defaults[:9]
    if active_profile and _profile_is_setup_draft(active_profile):
        prompt_defs = [
            {
                "key": "confirm-business-profile",
                "label": "Confirm business profile",
                "prompt": "Help me complete onboarding by confirming my business profile and choosing what I want to do first.",
            },
            ONBOARDING_EMPTY_STATE_PROMPTS.get(ops_domain, ONBOARDING_EMPTY_STATE_PROMPTS["finance"]),
            {
                "key": "run-first-task",
                "label": "Choose first task",
                "prompt": "Show me the fastest first task I can run in this workspace in under two minutes.",
            },
        ]
    elif active_profile and not _profile_has_active_integrations(active_profile):
        onboarding = ONBOARDING_EMPTY_STATE_PROMPTS.get(ops_domain, ONBOARDING_EMPTY_STATE_PROMPTS["finance"])
        prompt_defs = [onboarding, *defaults[:8]]

    prompts: List[OpsEmptyStatePromptOut] = []
    for item in prompt_defs[:9]:
        prompts.append(
            OpsEmptyStatePromptOut(
                key=str(item.get("key") or "").strip() or "suggested-prompt",
                label=str(item.get("label") or "").strip(),
                prompt=str(item.get("prompt") or "").strip(),
                variant="accent" if str(item.get("key") or "").strip() == "connect-first-integration" else "default",
                action_type=str(item.get("action_type") or "prefill_prompt").strip() or "prefill_prompt",
            )
        )
    return prompts


@router.get("/bootstrap", response_model=OpsBootstrapOut)
async def get_ops_bootstrap(
    request: Request,
    ops_domain: OpsDomainKey = "finance",
    ops_workspace: Optional[OpsDomainKey] = None,
    month: Optional[str] = None,
    business_profile_id: Optional[UUID] = None,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Single bootstrap payload used by desktop/mobile startup.

    Returns:
    - current user's business profiles,
    - active profile (resolved from `business_profile_id` when provided, else first profile),
    - AI access for active profile,
    - first page of tasks for active profile.
    """
    resolved_ops_workspace: OpsDomainKey = ops_workspace or ops_domain
    has_requested_scope = _has_requested_business_scope(
        request,
        x_business_profile_id,
        business_profile_id,
    )
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            required=False,
            context="ops bootstrap",
        )
    except HTTPException as exc:
        if not _should_ignore_bootstrap_scope_error(exc, has_requested_scope=has_requested_scope):
            raise
        scope = None
    profiles, active_profile_id = await _resolve_bootstrap_profile(
        db=db,
        current_user=current_user,
        business_profile_id=scope.business_profile_id if scope else None,
    )

    ai_access: Optional[BusinessAiAccessOut] = None
    task_items: List[Task] = []
    total_tasks = 0

    if active_profile_id is not None:
        ai_access = await get_business_ai_access(
            business_profile_id=active_profile_id,
            db=db,
            current_user=current_user,
        )

        task_filter = (
            Task.business_profile_id == active_profile_id,
            Task.deleted_at.is_(None),
        )
        total_result = await db.execute(select(func.count(Task.id)).where(*task_filter))
        total_tasks = int(total_result.scalar_one() or 0)

        page_result = await db.execute(
            select(Task)
            .where(*task_filter)
            .order_by(Task.confidence_score.desc())
            .offset(skip)
            .limit(limit)
        )
        task_items = page_result.scalars().all()

    returned = len(task_items)
    has_more = (skip + returned) < total_tasks
    next_skip = (skip + returned) if has_more else None

    return OpsBootstrapOut(
        ops_workspace=resolved_ops_workspace,
        ops_domain=resolved_ops_workspace,
        month=month,
        fetched_at=datetime.utcnow(),
        profiles=profiles,
        active_profile_id=active_profile_id,
        ai_access=ai_access,
        empty_state_prompts=_build_empty_state_prompts(
            ops_domain=resolved_ops_workspace,
            profiles=profiles,
            active_profile_id=active_profile_id,
        ),
        task_page=OpsBootstrapTaskPageOut(
            skip=skip,
            limit=limit,
            returned=returned,
            total=total_tasks,
            has_more=has_more,
            next_skip=next_skip,
            items=task_items,
        ),
    )


@router.get("/home-snapshot", response_model=OpsHomeSnapshotOut)
async def get_ops_home_snapshot(
    request: Request,
    ops_domain: OpsDomainKey = "finance",
    ops_workspace: Optional[OpsDomainKey] = None,
    month: Optional[str] = None,
    business_profile_id: UUID = Query(...),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_ops_workspace: OpsDomainKey = ops_workspace or ops_domain
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="ops home snapshot",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing business scope")
    resolved_business_profile_id = scope.business_profile_id
    profile = scope.profile

    if resolved_ops_workspace == "growth":
        signal_result = await db.execute(
            select(func.count(DemandSignal.id)).where(
                DemandSignal.business_profile_id == resolved_business_profile_id,
                DemandSignal.dismissed.is_(False),
                DemandSignal.stage == PipelineStage.SIGNAL.value,
            )
        )
        lead_rows = await db.execute(
            select(GrowthLead.stage, func.count(GrowthLead.id))
            .where(GrowthLead.business_profile_id == resolved_business_profile_id)
            .group_by(GrowthLead.stage)
        )
        lead_counts = {str(stage or ""): int(count or 0) for stage, count in lead_rows.all()}
        signal_count = int(signal_result.scalar_one() or 0)
        buckets = [
            OpsHomeSnapshotBucketOut(key="signal", label="Signals", count=signal_count),
            OpsHomeSnapshotBucketOut(
                key="qualified",
                label="Qualified",
                count=lead_counts.get(PipelineStage.QUALIFIED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="contacted",
                label="Contacted",
                count=lead_counts.get(PipelineStage.CONTACTED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="engaged",
                label="Engaged",
                count=lead_counts.get(PipelineStage.ENGAGED.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="demo",
                label="Demo",
                count=lead_counts.get(PipelineStage.DEMO.value, 0),
            ),
            OpsHomeSnapshotBucketOut(
                key="converted",
                label="Converted",
                count=lead_counts.get(PipelineStage.CONVERTED.value, 0),
            ),
        ]
        headline_label = "Pipeline items"
        headline_value = sum(bucket.count for bucket in buckets)
        return OpsHomeSnapshotOut(
            ops_workspace=resolved_ops_workspace,
            ops_domain=resolved_ops_workspace,
            business_profile_id=resolved_business_profile_id,
            business_name=profile.name,
            month=month,
            fetched_at=datetime.utcnow(),
            headline_label=headline_label,
            headline_value=headline_value,
            buckets=buckets,
            preview=None,
        )

    task_filters = (
        Task.business_profile_id == resolved_business_profile_id,
        Task.deleted_at.is_(None),
    )
    rows = await db.execute(
        select(Task.status, func.count(Task.id)).where(*task_filters).group_by(Task.status)
    )
    status_counts = {str(status or ""): int(count or 0) for status, count in rows.all()}
    queue_count = status_counts.get("pending", 0) + status_counts.get("needs_context", 0)
    active_count = status_counts.get("leased", 0) + status_counts.get("bookkeeping", 0)
    done_count = (
        status_counts.get("approved", 0)
        + status_counts.get("booked", 0)
        + status_counts.get("completed", 0)
    )
    issue_count = status_counts.get("rejected", 0) + status_counts.get("failed", 0)
    preview_result = await db.execute(
        select(Task)
        .where(*task_filters)
        .order_by(Task.confidence_score.desc().nullslast(), Task.created_at.desc())
        .limit(1)
    )
    preview_task = preview_result.scalar_one_or_none()
    preview = None
    if preview_task:
        preview = OpsHomeSnapshotPreviewOut(
            id=str(preview_task.id),
            title=str(preview_task.summary or "Untitled task"),
            subtitle=str(preview_task.task_type or "").replace("_", " ").title() or None,
            status=str(preview_task.status or "pending"),
            confidence=float(preview_task.confidence_score)
            if preview_task.confidence_score is not None
            else None,
            entity_type="task",
        )

    return OpsHomeSnapshotOut(
        ops_workspace=resolved_ops_workspace,
        ops_domain=resolved_ops_workspace,
        business_profile_id=resolved_business_profile_id,
        business_name=profile.name,
        month=month,
        fetched_at=datetime.utcnow(),
        headline_label="Open work",
        headline_value=queue_count + active_count,
        buckets=[
            OpsHomeSnapshotBucketOut(key="queue", label="Queue", count=queue_count),
            OpsHomeSnapshotBucketOut(key="active", label="In Progress", count=active_count),
            OpsHomeSnapshotBucketOut(key="done", label="Done", count=done_count),
            OpsHomeSnapshotBucketOut(key="issues", label="Issues", count=issue_count),
        ],
        preview=preview,
    )
