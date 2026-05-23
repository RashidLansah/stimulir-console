"""
Growth Engine API Endpoints

Provides endpoints for:
- Demand Radar (topics, signals)
- ICP & Lead Discovery
- Playbooks & Artifacts
- Pipeline management
- Growth Scorecard (metrics, bottlenecks, recommendations)
- Experiment Lab (personas, experiments)
- Notion Integration
"""
from __future__ import annotations

import asyncio
import json
import inspect
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks, Body, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, func, desc, update, cast, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api import deps
from app.api.business_scope import (
    authorize_business_profile_access_or_superadmin,
    ensure_business_profile_matches_scope,
    resolve_authorized_business_scope,
)
from app.core.config import settings
from app.core.tenant_scope import pop_growth_scope, push_growth_scope
from app.core.database import get_async_session, get_db
from app.services.persona_router import PersonaSelection, select_persona
from app.services.business_provider_context import augment_business_provider_prompt_context
from app.services.growth_prompt_context import augment_growth_prompt_context as _augment_growth_prompt_context
from app.services.chat_capability_manifest import build_capability_scope
from app.services.prompt_assembly import assemble_prompt, render_xml_evidence_sections
from app.services.prompt_evidence import append_evidence_to_prompt, build_provider_evidence_bundle
from app.services.prompt_calibration import (
    build_behavioral_prompt_variables,
    build_prompt_calibration_variables,
)
from app.services.adaptive_execution_runtime import (
    AdaptiveExecutionSelectionError,
    adaptive_inference_overrides,
    maybe_select_adaptive_execution,
    merge_adaptive_execution_context,
    PLATFORM_MODEL_MODE_D2L_CHAIN,
    record_adaptive_execution_executed,
    record_adaptive_execution_failed,
    record_adaptive_execution_loaded,
    resolve_platform_model_mode,
)
from app.services.adaptive_execution_chain import (
    AdaptiveContextGenerationError,
    generate_adaptive_context_block,
)
from app.services.response_quality_gate import (
    QualityFailureCode,
    QualityGateError,
    enforce_quality,
)
from app.services.workspace_runtime_identity import build_workspace_runtime_identity_block
from app.services.workspace_runtime_skill_override import build_workspace_runtime_skill_override
from app.services.workspace_tool_runtime_orchestrator import workspace_tool_runtime_orchestrator
from app.services.context_studio_run_store import persist_context_studio_stream
from app.services.credit_meter import (
    guard_cloud_query_credits,
    prepare_cloud_query_charge,
    track_cloud_query_credits,
)
from app.models.growth import (
    GrowthProject,
    GrowthTopic,
    DemandSignal,
    GrowthICP,
    GrowthLead,
    GrowthPlaybook,
    GrowthArtifact,
    GrowthMetric,
    GrowthBottleneck,
    GrowthPersona,
    GrowthExperiment,
    GrowthNotionConfig,
    GrowthWorkerTask,
    GrowthTaskType,
    GrowthTaskStatus,
    GrowthInsight,
    GrowthAnalysisConfig,
    GrowthAnalysisTask,
    SignalSource,
    PipelineStage,
    ArtifactType,
    ArtifactStatus,
    ExperimentStatus,
    PersonaType,
    NetworkRegion,
    AnalysisStep,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# =============================================================================
# DEPENDENCIES
# =============================================================================

async def superadmin_only(
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Require business scope and enforce growth tenant isolation."""
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="growth endpoints (query param or X-Business-Profile-Id header)",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing growth business scope")

    scope_token = push_growth_scope(scope.business_profile_id)
    scoped_user = dict(current_user)
    scoped_user["business_profile_id"] = str(scope.business_profile_id)

    try:
        yield scoped_user
    finally:
        pop_growth_scope(scope_token)


def _scoped_business_profile_id(current_user: dict) -> UUID:
    raw_business_profile_id = str(current_user.get("business_profile_id") or "").strip()
    if not raw_business_profile_id:
        raise HTTPException(status_code=500, detail="Missing scoped business profile")
    try:
        return UUID(raw_business_profile_id)
    except Exception:
        raise HTTPException(status_code=500, detail="Invalid scoped business profile")


def _resolved_growth_business_profile_id(
    current_user: dict,
    requested_business_profile_id: Optional[UUID],
    *,
    context: str,
) -> UUID:
    raw_business_profile_id = str(current_user.get("business_profile_id") or "").strip()
    if raw_business_profile_id:
        try:
            scoped_business_profile_id = UUID(raw_business_profile_id)
        except Exception:
            raise HTTPException(status_code=500, detail="Invalid scoped business profile")
        return ensure_business_profile_matches_scope(
            scoped_business_profile_id,
            requested_business_profile_id,
            context=context,
        )

    if requested_business_profile_id is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")
    return requested_business_profile_id


async def _require_growth_business_access_or_superadmin(
    db: AsyncSession,
    business_profile_id: UUID,
    current_user: dict,
) -> None:
    await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def build_topic_response(db_topic, signal_count: int = 0) -> dict:
    """Build a properly formatted topic response with defaults for list fields."""
    def _list_of_strings(value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            trimmed = value.strip()
            return [trimmed] if trimmed else []
        if isinstance(value, (list, tuple, set)):
            out: List[str] = []
            for item in value:
                if item is None:
                    continue
                text = str(item).strip()
                if text:
                    out.append(text)
            return out
        text = str(value).strip()
        return [text] if text else []

    def _list_of_dicts(value: Any) -> List[dict]:
        if value is None:
            return []
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        return []

    return {
        "id": db_topic.id,
        "project_id": db_topic.project_id,
        "name": db_topic.name,
        "description": db_topic.description,
        "platform": db_topic.platform,
        "keywords": _list_of_strings(db_topic.keywords),
        "subreddits": _list_of_strings(db_topic.subreddits),
        "hn_tags": _list_of_strings(db_topic.hn_tags),
        "twitter_hashtags": _list_of_strings(db_topic.twitter_hashtags),
        "linkedin_keywords": _list_of_strings(db_topic.linkedin_keywords),
        "people_filters": _list_of_strings(db_topic.people_filters),
        "exa_max_results": int(getattr(db_topic, "exa_max_results", 10) or 10),
        "linkedin_groups": _list_of_dicts(db_topic.linkedin_groups),
        "substack_publications": _list_of_strings(db_topic.substack_publications),
        "is_active": db_topic.is_active,
        "lookback_window": db_topic.lookback_window or "30d",
        "last_run_at": db_topic.last_run_at,
        "created_at": db_topic.created_at,
        "updated_at": db_topic.updated_at,
        "signal_count": signal_count,
    }


ALLOWED_LOOKBACK_WINDOWS = {"24h", "3d", "7d", "30d"}
ALLOWED_PEOPLE_FILTERS = {"all", "web_search", "linkedin", "other"}
EXA_MAX_RESULTS_MIN = 1
EXA_MAX_RESULTS_MAX = 25


def normalize_lookback_window(value: Optional[str]) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return "30d"
    if raw not in ALLOWED_LOOKBACK_WINDOWS:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid lookback_window '{value}'. Allowed: 24h, 3d, 7d, 30d",
        )
    return raw


def _lookback_label(lookback_window: str) -> str:
    if lookback_window == "24h":
        return "last 24 hours"
    if lookback_window == "3d":
        return "last 3 days"
    if lookback_window == "7d":
        return "last 7 days"
    return "last 30 days"


def _reddit_time_param(lookback_window: str) -> str:
    if lookback_window == "24h":
        return "day"
    if lookback_window in {"3d", "7d"}:
        return "week"
    return "month"


def normalize_people_filters(values: Optional[List[str]], *, default_all: bool = False) -> List[str]:
    if values is None:
        return ["all"] if default_all else []

    cleaned: List[str] = []
    for raw in values:
        value = str(raw or "").strip().lower().replace(" ", "_")
        if not value:
            continue
        if value not in ALLOWED_PEOPLE_FILTERS:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid people filter '{raw}'. Allowed: all, web_search, linkedin, other",
            )
        if value not in cleaned:
            cleaned.append(value)

    if not cleaned:
        return ["all"] if default_all else []
    if "all" in cleaned:
        return ["all"]
    return cleaned


def normalize_exa_max_results(value: Optional[int]) -> int:
    try:
        normalized = int(value) if value is not None else 10
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid exa_max_results '{value}'. Allowed range: "
                f"{EXA_MAX_RESULTS_MIN}-{EXA_MAX_RESULTS_MAX}"
            ),
        ) from exc

    if normalized < EXA_MAX_RESULTS_MIN or normalized > EXA_MAX_RESULTS_MAX:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid exa_max_results '{value}'. Allowed range: "
                f"{EXA_MAX_RESULTS_MIN}-{EXA_MAX_RESULTS_MAX}"
            ),
        )
    return normalized


def _to_iso_now() -> str:
    return datetime.utcnow().isoformat()


def _activity_timestamp_value(entry: Dict[str, Any]) -> float:
    raw = str(entry.get("timestamp") or "").strip()
    if not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def normalize_lead_activity_log(raw_activity: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_activity, list):
        return []

    normalized: List[Dict[str, Any]] = []
    for item in raw_activity:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or item.get("event") or "updated").strip() or "updated"
        timestamp = str(item.get("timestamp") or "").strip() or _to_iso_now()
        row: Dict[str, Any] = {
            "action": action,
            "timestamp": timestamp,
        }
        for key in ("by", "user_id", "notes", "details", "from", "to"):
            value = item.get(key)
            if value is not None:
                row[key] = value
        normalized.append(row)

    normalized.sort(key=_activity_timestamp_value, reverse=True)
    return normalized


def append_lead_activity(
    db_lead: GrowthLead,
    *,
    action: str,
    by: Optional[str] = None,
    notes: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    from_stage: Optional[str] = None,
    to_stage: Optional[str] = None,
) -> None:
    existing = list(db_lead.activity_log or []) if isinstance(db_lead.activity_log, list) else []
    entry: Dict[str, Any] = {
        "action": action,
        "timestamp": _to_iso_now(),
    }
    if by:
        entry["by"] = by
    if notes:
        entry["notes"] = notes
    if details is not None:
        entry["details"] = details
    if from_stage:
        entry["from"] = from_stage
    if to_stage:
        entry["to"] = to_stage
    existing.append(entry)
    # Keep activity log bounded to avoid unbounded JSON growth.
    db_lead.activity_log = existing[-200:]


def build_lead_response(db_lead, icp_name: Optional[str] = None) -> dict:
    """Build a properly formatted lead response with defaults for list/dict fields."""
    activity_log = normalize_lead_activity_log(db_lead.activity_log)
    last_activity_at = activity_log[0].get("timestamp") if activity_log else None
    return {
        "id": db_lead.id,
        "email": db_lead.email,
        "name": db_lead.name,
        "linkedin_url": db_lead.linkedin_url,
        "twitter_handle": db_lead.twitter_handle,
        "company_name": db_lead.company_name,
        "company_url": db_lead.company_domain,
        "title": db_lead.job_title,
        "icp_id": db_lead.icp_id,
        "icp_name": icp_name,
        "icp_score": db_lead.icp_score or 0.0,
        "icp_match_reasons": db_lead.icp_match_reasons or [],
        "enrichment_data": db_lead.enrichment_data or {},
        "enrichment_status": db_lead.enrichment_status or "pending",
        "stage": db_lead.stage or "qualified",
        "assigned_to": db_lead.assigned_to or [],
        "last_contacted_at": db_lead.last_contacted_at,
        "next_action": db_lead.next_action,
        "next_action_at": db_lead.next_action_at,
        "activity_log": activity_log,
        "last_activity_at": last_activity_at,
        "notes": db_lead.notes,
        "tags": db_lead.tags or [],
        "created_at": db_lead.created_at,
        "updated_at": db_lead.updated_at,
    }


async def _get_scoped_icp(
    db: AsyncSession,
    *,
    icp_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthICP]:
    if icp_id is None:
        return None

    result = await db.execute(
        select(GrowthICP).where(
            and_(
                GrowthICP.id == icp_id,
                GrowthICP.business_profile_id == business_profile_id,
            )
        )
    )
    icp = result.scalar_one_or_none()
    if not icp:
        raise HTTPException(status_code=404, detail="ICP not found")
    return icp


async def _get_scoped_lead(
    db: AsyncSession,
    *,
    lead_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthLead]:
    if lead_id is None:
        return None

    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    lead = result.scalar_one_or_none()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


async def _get_scoped_playbook(
    db: AsyncSession,
    *,
    playbook_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthPlaybook]:
    if playbook_id is None:
        return None

    result = await db.execute(
        select(GrowthPlaybook).where(
            and_(
                GrowthPlaybook.id == playbook_id,
                GrowthPlaybook.business_profile_id == business_profile_id,
            )
        )
    )
    playbook = result.scalar_one_or_none()
    if not playbook:
        raise HTTPException(status_code=404, detail="Playbook not found")
    return playbook


async def _get_scoped_artifact(
    db: AsyncSession,
    *,
    artifact_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthArtifact]:
    if artifact_id is None:
        return None

    result = await db.execute(
        select(GrowthArtifact).where(
            and_(
                GrowthArtifact.id == artifact_id,
                GrowthArtifact.business_profile_id == business_profile_id,
            )
        )
    )
    artifact = result.scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return artifact


async def _get_scoped_persona(
    db: AsyncSession,
    *,
    persona_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthPersona]:
    if persona_id is None:
        return None

    result = await db.execute(
        select(GrowthPersona).where(
            and_(
                GrowthPersona.id == persona_id,
                GrowthPersona.business_profile_id == business_profile_id,
            )
        )
    )
    persona = result.scalar_one_or_none()
    if not persona:
        raise HTTPException(status_code=404, detail="Persona not found")
    return persona


async def _get_scoped_experiment(
    db: AsyncSession,
    *,
    experiment_id: Optional[UUID],
    business_profile_id: UUID,
) -> Optional[GrowthExperiment]:
    if experiment_id is None:
        return None

    result = await db.execute(
        select(GrowthExperiment).where(
            and_(
                GrowthExperiment.id == experiment_id,
                GrowthExperiment.business_profile_id == business_profile_id,
            )
        )
    )
    experiment = result.scalar_one_or_none()
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    return experiment


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

# --- Projects ---
class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    color: Optional[str] = "#6366F1"
    icon: Optional[str] = None

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None
    is_active: Optional[bool] = None

class ProjectResponse(BaseModel):
    id: UUID
    name: str
    description: Optional[str]
    color: Optional[str]
    icon: Optional[str]
    is_active: bool
    is_default: bool
    topic_count: int = 0
    signal_count: int = 0
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# --- Topics ---
class TopicCreate(BaseModel):
    project_id: Optional[UUID] = None
    name: str
    platform: str  # Required: reddit, linkedin, web_search, twitter, hackernews, instagram, producthunt, substack
    description: Optional[str] = None
    keywords: List[str] = []
    subreddits: List[str] = []
    hn_tags: List[str] = []
    twitter_hashtags: List[str] = []
    linkedin_keywords: List[str] = []
    people_filters: List[str] = []
    exa_max_results: int = Field(10, ge=EXA_MAX_RESULTS_MIN, le=EXA_MAX_RESULTS_MAX)
    linkedin_groups: List[dict] = []
    substack_publications: List[str] = []
    is_active: bool = True
    lookback_window: str = "30d"

class TopicUpdate(BaseModel):
    project_id: Optional[UUID] = None
    name: Optional[str] = None
    platform: Optional[str] = None
    description: Optional[str] = None
    keywords: Optional[List[str]] = None
    subreddits: Optional[List[str]] = None
    hn_tags: Optional[List[str]] = None
    twitter_hashtags: Optional[List[str]] = None
    linkedin_keywords: Optional[List[str]] = None
    people_filters: Optional[List[str]] = None
    exa_max_results: Optional[int] = Field(None, ge=EXA_MAX_RESULTS_MIN, le=EXA_MAX_RESULTS_MAX)
    linkedin_groups: Optional[List[dict]] = None
    substack_publications: Optional[List[str]] = None
    is_active: Optional[bool] = None
    lookback_window: Optional[str] = None

class TopicResponse(BaseModel):
    id: UUID
    project_id: Optional[UUID]
    name: str
    description: Optional[str]
    platform: Optional[str] = None  # reddit, linkedin, web_search, twitter, hackernews, etc.
    keywords: List[str]
    subreddits: List[str]
    hn_tags: List[str]
    twitter_hashtags: List[str]
    linkedin_keywords: List[str]
    people_filters: List[str] = []
    exa_max_results: int = 10
    linkedin_groups: List[dict] = []
    substack_publications: List[str] = []
    is_active: bool
    lookback_window: str = "30d"
    signal_count: int = 0  # Number of signals for this topic
    last_run_at: Optional[datetime]
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- Radar Run ---
class RadarRunRequest(BaseModel):
    topic_ids: Optional[List[UUID]] = None
    platforms: Optional[List[str]] = None  # Filter by platforms: reddit, linkedin, twitter, etc.
    business_profile_id: Optional[UUID] = None

class PlatformSearchRequest(BaseModel):
    """Request for direct platform search without pre-defined topics."""
    platform: str = Field(
        ...,
        description="Platform to search: reddit, linkedin, web_search, twitter, hackernews, instagram, producthunt, substack",
    )
    keywords: List[str] = Field(..., description="Keywords to search for")
    subreddits: Optional[List[str]] = Field(None, description="Subreddits to search (Reddit only)")
    hashtags: Optional[List[str]] = Field(None, description="Hashtags to include (Twitter/Instagram)")
    publications: Optional[List[str]] = Field(None, description="Substack publications to scope search")
    substack_publications: Optional[List[str]] = Field(None, description="Alias for Substack publications")
    linkedin_keywords: Optional[List[str]] = Field(None, description="LinkedIn-specific keywords")
    lookback_window: Optional[str] = Field(None, description="Optional lookback hint such as 24h, 3d, 7d, or 30d")
    exa_max_results: Optional[int] = Field(None, description="Optional Exa-specific result cap", ge=1, le=50)
    use_auth: bool = Field(False, description="Use authenticated browser context if available")
    max_results: int = Field(10, description="Maximum results to return", ge=1, le=50)


RADAR_WORKER_TASK_TYPES = (
    GrowthTaskType.RADAR_SCAN.value,
    GrowthTaskType.ADHOC_RADAR_SEARCH.value,
)

SIGNAL_WORKER_TASK_TYPES = (
    *RADAR_WORKER_TASK_TYPES,
    GrowthTaskType.COMPANY_RESEARCH.value,
)

class BrowserContextStatusResponse(BaseModel):
    """Response for browser context availability check."""
    platform: str
    has_context: bool
    cookie_count: int
    domains: List[str]
    last_updated: Optional[datetime] = None

# --- Signals ---
class SignalCreate(BaseModel):
    project_id: Optional[UUID] = None
    topic_id: Optional[UUID] = None
    source: str = SignalSource.MANUAL.value
    source_url: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    author: Optional[str] = None
    pain_points: List[str] = []
    buying_triggers: List[str] = []


class SignalUpdate(BaseModel):
    source: Optional[str] = None
    source_url: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    author: Optional[str] = None
    stage: Optional[str] = None
    pain_points: Optional[List[str]] = None
    buying_triggers: Optional[List[str]] = None

class CommentResponse(BaseModel):
    author: str
    text: str
    score: Optional[int] = None
    posted_ago: Optional[str] = None

class SignalResponse(BaseModel):
    id: UUID
    project_id: Optional[UUID] = None
    topic_id: Optional[UUID]
    source: str
    source_url: Optional[str]
    source_id: Optional[str]
    title: Optional[str]
    content: Optional[str]
    author: Optional[str]
    author_profile_url: Optional[str]
    author_title: Optional[str] = None  # Job title from profile
    author_company: Optional[str] = None  # Company from profile
    author_bio: Optional[str] = None  # Bio/headline from profile
    author_data: Optional[dict] = None  # Additional profile metadata
    comments: List[CommentResponse] = []
    score: Optional[int] = None
    num_comments: Optional[int] = None
    posted_ago: Optional[str] = None  # Original relative time e.g. "22h ago"
    pain_points: List[str]
    buying_triggers: List[str]
    sentiment: Optional[float]
    urgency_score: Optional[float]
    stage: str
    dismissed: bool
    lead_id: Optional[UUID]
    captured_at: Optional[datetime]
    created_at: datetime
    # Analysis insight info
    has_insight: bool = False
    insight_id: Optional[UUID] = None

    class Config:
        from_attributes = True

# --- ICPs ---
class ICPCreate(BaseModel):
    name: str
    description: Optional[str] = None
    industries: List[str] = []
    company_sizes: List[str] = []
    titles: List[str] = []
    tech_stack: List[str] = []
    trigger_signals: List[str] = []
    regions: List[str] = []
    scoring_weights: dict = {}
    is_active: bool = True

class ICPGenerateRequest(BaseModel):
    """Request to generate an ICP using AI based on a description."""
    description: str
    product_context: Optional[str] = None
    industry_focus: Optional[str] = None

class ICPUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    industries: Optional[List[str]] = None
    company_sizes: Optional[List[str]] = None
    titles: Optional[List[str]] = None
    tech_stack: Optional[List[str]] = None
    trigger_signals: Optional[List[str]] = None
    regions: Optional[List[str]] = None
    scoring_weights: Optional[dict] = None
    is_active: Optional[bool] = None

class ICPResponse(BaseModel):
    id: UUID
    name: str
    description: Optional[str]
    industries: List[str]
    company_sizes: List[str]
    titles: List[str]
    tech_stack: List[str]
    trigger_signals: List[str]
    regions: List[str]
    scoring_weights: dict
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True

# --- Leads ---
class LeadCreate(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    linkedin_url: Optional[str] = None
    twitter_handle: Optional[str] = None
    company_name: Optional[str] = None
    company_url: Optional[str] = None  # Frontend uses company_url
    company_domain: Optional[str] = None  # Alias for company_url
    title: Optional[str] = None  # Frontend uses title
    job_title: Optional[str] = None  # Alias for title
    icp_id: Optional[UUID] = None
    stage: str = PipelineStage.QUALIFIED.value
    assigned_to: List[str] = []
    notes: Optional[str] = None
    tags: List[str] = []

    def get_title(self) -> Optional[str]:
        """Get title from either field."""
        return self.title or self.job_title

    def get_company_url(self) -> Optional[str]:
        """Get company URL from either field."""
        return self.company_url or self.company_domain

class LeadUpdate(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    linkedin_url: Optional[str] = None
    twitter_handle: Optional[str] = None
    company_name: Optional[str] = None
    company_domain: Optional[str] = None
    job_title: Optional[str] = None
    icp_id: Optional[UUID] = None
    notes: Optional[str] = None
    tags: Optional[List[str]] = None

class LeadStageUpdate(BaseModel):
    stage: str
    notes: Optional[str] = None

class LeadAssignUpdate(BaseModel):
    assigned_to: List[str]
    assigned_by: str

class LeadResponse(BaseModel):
    id: UUID
    email: Optional[str] = None
    name: Optional[str] = None
    linkedin_url: Optional[str] = None
    twitter_handle: Optional[str] = None
    company_name: Optional[str] = None
    company_url: Optional[str] = None  # Alias for frontend (same as company_domain)
    title: Optional[str] = None  # Maps from job_title via build_lead_response
    icp_id: Optional[UUID] = None
    icp_name: Optional[str] = None  # For display
    icp_score: float = 0.0
    icp_match_reasons: List[str] = []
    enrichment_data: dict = {}
    enrichment_status: str = "pending"
    stage: str = "qualified"
    assigned_to: List[str] = []
    last_contacted_at: Optional[datetime] = None
    next_action: Optional[str] = None
    next_action_at: Optional[datetime] = None
    activity_log: List[dict] = []
    last_activity_at: Optional[datetime] = None
    notes: Optional[str] = None
    tags: List[str] = []
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
        populate_by_name = True  # Allow both field name and alias

# --- Playbooks ---
class PlaybookCreate(BaseModel):
    name: str
    description: Optional[str] = None
    icp_id: Optional[UUID] = None
    positioning_statement: Optional[str] = None
    tagline: Optional[str] = None
    value_props: List[dict] = []
    objection_handlers: dict = {}
    proof_points: List[dict] = []
    discovery_questions: List[str] = []

class PlaybookUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icp_id: Optional[UUID] = None
    positioning_statement: Optional[str] = None
    tagline: Optional[str] = None
    value_props: Optional[List[dict]] = None
    objection_handlers: Optional[dict] = None
    proof_points: Optional[List[dict]] = None
    discovery_questions: Optional[List[str]] = None
    status: Optional[str] = None  # draft, active, archived

class PlaybookResponse(BaseModel):
    id: UUID
    name: str
    description: Optional[str]
    icp_id: Optional[UUID]
    icp_name: Optional[str] = None  # For display
    positioning_statement: Optional[str]
    tagline: Optional[str]
    value_props: List[dict]
    objection_handlers: dict
    proof_points: List[dict]
    discovery_questions: List[str]
    status: str = "active"  # draft, active, archived
    version: float
    notion_page_id: Optional[str]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# --- Artifacts ---
class ArtifactCreate(BaseModel):
    name: str
    artifact_type: str = ArtifactType.EMAIL_SEQUENCE.value
    description: Optional[str] = None
    playbook_id: Optional[UUID] = None
    lead_id: Optional[UUID] = None
    icp_id: Optional[UUID] = None
    content: dict = {}

class ArtifactGenerateRequest(BaseModel):
    playbook_id: Optional[UUID] = None  # Optional - can use lead context instead
    lead_id: Optional[UUID] = None  # Generate personalized content for this lead
    icp_id: Optional[UUID] = None  # Use ICP for messaging context
    artifact_type: str
    name: Optional[str] = None
    context: Optional[str] = None  # Additional context for generation
    lead_context: Optional[dict] = None  # Snapshot of lead data at generation time


class ContentChainGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=1)
    angle: Optional[str] = None
    audience: Optional[str] = None
    anchor: Optional[str] = None
    platforms: Optional[List[str]] = None
    source_title: Optional[str] = None
    source_url: Optional[str] = None
    source_material: Optional[str] = None
    additional_context: Optional[str] = None
    artifact_name: Optional[str] = None
    simulate: bool = True


class CompanyResearchRequest(BaseModel):
    query: Optional[str] = Field(None, description="Company research or discovery brief")
    companies: Optional[List[str]] = Field(None, description="Specific company names to research")
    target_urls: Optional[List[str]] = Field(None, description="Specific company URLs to research")
    icp_context: Optional[str] = Field(None, description="ICP criteria used to score company fit")
    max_results: int = Field(50, ge=1, le=50)
    artifact_name: Optional[str] = None
    use_browser: bool = True
    browser_enrichment_limit: int = Field(5, ge=0, le=10)
    browser_timeout_seconds: int = Field(90, ge=15, le=300)

class ArtifactUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    content: Optional[dict] = None
    status: Optional[str] = None
    lead_id: Optional[UUID] = None
    icp_id: Optional[UUID] = None

class ArtifactResponse(BaseModel):
    id: UUID
    name: str
    artifact_type: str
    description: Optional[str]
    playbook_id: Optional[UUID]
    lead_id: Optional[UUID] = None
    lead_name: Optional[str] = None  # Denormalized for display
    icp_id: Optional[UUID] = None
    icp_name: Optional[str] = None  # Denormalized for display
    lead_context: Optional[dict] = None  # Snapshot at generation time
    content: dict
    status: str
    version: float
    notion_page_id: Optional[str]
    published_at: Optional[datetime]
    metrics: dict
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# --- Metrics & Bottlenecks ---
class MetricResponse(BaseModel):
    id: UUID
    date: date
    signals_captured: int
    signals_dismissed: int
    leads_qualified: int
    leads_contacted: int
    leads_engaged: int
    demos_booked: int
    conversions: int
    leads_lost: int
    signal_to_qualified_rate: Optional[float]
    qualified_to_contacted_rate: Optional[float]
    contacted_to_engaged_rate: Optional[float]
    engaged_to_demo_rate: Optional[float]
    demo_to_conversion_rate: Optional[float]
    by_channel: Optional[dict] = {}
    by_icp: Optional[dict] = {}

    class Config:
        from_attributes = True

class BottleneckResponse(BaseModel):
    id: UUID
    title: str
    description: Optional[str]
    funnel_stage: Optional[str]
    severity: str
    impact_score: Optional[float]
    evidence: dict
    recommendation: Optional[str]
    recommended_actions: List[str]
    status: str
    detected_at: datetime

    class Config:
        from_attributes = True

# --- Personas ---
class PersonaCreate(BaseModel):
    name: str
    persona_type: str = PersonaType.CFO.value
    company_size: Optional[str] = None
    industry: Optional[str] = None
    years_experience: Optional[int] = None
    region: str = NetworkRegion.US_WEST.value
    pain_points: List[str] = []
    goals: List[str] = []
    objections: List[str] = []
    communication_style: str = "formal"
    decision_factors: List[str] = []
    engagement_probability: float = 0.5
    skepticism_level: float = 0.5
    research_depth: str = "moderate"
    preferred_platforms: List[str] = []
    platform_activity_levels: dict = {}

class PersonaUpdate(BaseModel):
    name: Optional[str] = None
    persona_type: Optional[str] = None
    company_size: Optional[str] = None
    industry: Optional[str] = None
    years_experience: Optional[int] = None
    region: Optional[str] = None
    pain_points: Optional[List[str]] = None
    goals: Optional[List[str]] = None
    objections: Optional[List[str]] = None
    communication_style: Optional[str] = None
    decision_factors: Optional[List[str]] = None
    engagement_probability: Optional[float] = None
    skepticism_level: Optional[float] = None
    research_depth: Optional[str] = None
    preferred_platforms: Optional[List[str]] = None
    platform_activity_levels: Optional[dict] = None

class PersonaResponse(BaseModel):
    id: UUID
    name: str
    persona_type: str
    company_size: Optional[str]
    industry: Optional[str]
    years_experience: Optional[int]
    region: str
    pain_points: List[str]
    goals: List[str]
    objections: List[str]
    communication_style: str
    decision_factors: List[str]
    engagement_probability: float
    skepticism_level: float
    research_depth: str
    preferred_platforms: List[str]
    platform_activity_levels: dict
    is_default: bool
    created_at: datetime

    class Config:
        from_attributes = True

# --- Experiments ---
class ExperimentCreate(BaseModel):
    name: str
    hypothesis: Optional[str] = None
    description: Optional[str] = None
    artifact_ids: List[UUID] = []
    persona_ids: List[UUID] = []  # Empty = use defaults
    config: dict = Field(default_factory=lambda: {
        "num_personas": 50,
        "rounds": 5,
        "regions": ["us_west"],
        "platforms": ["linkedin"],
        "simulation_mode": "manual",
        "schedule": None,
        "platform_weights": {},
        "persona_distribution": {},
        "scenario_templates": [],
        "lead_outcomes": {},
        "playbook_variants": [],
        "artifact_variants": [],
        "platform_scan_enabled": True,
        "platform_scan_mode": "browser",
        "platform_scan_lookback_days": 30,
        "society_node_count": 120,
    })

class ExperimentUpdate(BaseModel):
    name: Optional[str] = None
    hypothesis: Optional[str] = None
    description: Optional[str] = None
    artifact_ids: Optional[List[UUID]] = None
    persona_ids: Optional[List[UUID]] = None
    config: Optional[dict] = None


class SocietyGenerateRequest(BaseModel):
    name: str
    description: Optional[str] = None
    hypothesis: Optional[str] = None
    artifact_ids: Optional[List[UUID]] = None
    persona_ids: Optional[List[UUID]] = None
    platforms: Optional[List[str]] = None
    regions: Optional[List[str]] = None

class ExperimentResponse(BaseModel):
    id: UUID
    name: str
    hypothesis: Optional[str]
    description: Optional[str]
    artifact_ids: List[UUID]
    persona_ids: List[UUID]
    config: dict
    status: str
    progress: float
    results: dict
    raw_results: Optional[dict] = None
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: datetime

    class Config:
        from_attributes = True

# --- Notion ---
class NotionSetupRequest(BaseModel):
    parent_page_id: str

class NotionConfigResponse(BaseModel):
    id: UUID
    root_page_id: Optional[str]
    playbooks_db_id: Optional[str]
    artifacts_db_id: Optional[str]
    pipeline_db_id: Optional[str]
    experiments_db_id: Optional[str]
    is_connected: bool
    last_sync_at: Optional[datetime]
    last_sync_status: Optional[str]

    class Config:
        from_attributes = True

# --- Pipeline ---
class PipelineStatsResponse(BaseModel):
    total_leads: int
    by_stage: dict
    by_icp: dict
    avg_time_in_stage: dict

# --- Analysis Worker / Insights ---
class AnalysisConfigCreate(BaseModel):
    enabled: bool = True
    min_engagement_score: int = 0
    required_keywords: List[str] = []
    excluded_keywords: List[str] = []
    analyze_pain_points: bool = True
    analyze_competitors: bool = True
    analyze_trends: bool = True
    generate_responses: bool = True
    use_playbook: bool = True
    playbook_id: Optional[UUID] = None
    model_name: str = "anthropic/claude-sonnet-4-5"
    temperature: float = 0.7
    max_tokens: int = 4096

class AnalysisConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    min_engagement_score: Optional[int] = None
    required_keywords: Optional[List[str]] = None
    excluded_keywords: Optional[List[str]] = None
    analyze_pain_points: Optional[bool] = None
    analyze_competitors: Optional[bool] = None
    analyze_trends: Optional[bool] = None
    generate_responses: Optional[bool] = None
    use_playbook: Optional[bool] = None
    playbook_id: Optional[UUID] = None
    model_name: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None

class AnalysisConfigResponse(BaseModel):
    id: UUID
    project_id: UUID
    enabled: bool
    min_engagement_score: int
    required_keywords: List[str]
    excluded_keywords: List[str]
    analyze_pain_points: bool
    analyze_competitors: bool
    analyze_trends: bool
    generate_responses: bool
    use_playbook: bool
    playbook_id: Optional[UUID]
    model_name: str
    temperature: float
    max_tokens: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class PainPointResponse(BaseModel):
    pain: str
    matched_trigger: Optional[str] = None
    severity: str = "medium"
    icp_match: bool = False

class CompetitorMentionResponse(BaseModel):
    competitor: str
    sentiment: str = "neutral"
    context: Optional[str] = None
    positioning_advice: Optional[str] = None

class ContentOpportunityResponse(BaseModel):
    topic: str
    format: str = "blog_post"
    urgency: str = "medium"
    seed_content: Optional[str] = None
    target_keywords: List[str] = []

class InsightResponse(BaseModel):
    id: UUID
    signal_id: UUID
    project_id: Optional[UUID]
    intent_score: int
    recommended_action: str
    action_rationale: Optional[str]
    pain_points: List[PainPointResponse]
    suggested_response: Optional[str]
    response_platform: Optional[str]
    response_rationale: Optional[str]
    competitor_mentions: List[CompetitorMentionResponse]
    content_opportunities: List[ContentOpportunityResponse]
    trend_tags: List[str]
    playbook_used: bool
    playbook_id: Optional[UUID]
    model_used: Optional[str]
    tokens_used: Optional[int]
    analysis_duration_ms: Optional[int]
    status: str
    created_at: datetime

    class Config:
        from_attributes = True

class AnalysisTaskResponse(BaseModel):
    id: UUID
    signal_id: UUID
    project_id: Optional[UUID]
    current_step: str
    step_progress: int
    step_message: Optional[str]
    completed_steps: List[str]
    total_steps: int
    insight_id: Optional[UUID]
    error_message: Optional[str]
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True

class AnalyzeSignalsRequest(BaseModel):
    signal_ids: List[UUID]
    mode: str = Field(
        default="inline",
        description="Execution mode: 'inline' (default) or 'queue'",
    )

class AnalysisWorkerStatusResponse(BaseModel):
    """Status of the analysis worker for UI display."""
    is_running: bool
    current_step: Optional[str]
    step_message: Optional[str]
    queued_count: int
    processing_count: int
    completed_count: int
    failed_count: int


class GrowthOpsWorkerSectionResponse(BaseModel):
    running: bool
    last_tick: Optional[str] = None
    last_error: Optional[str] = None
    queued: int = 0
    active: int = 0
    completed_24h: int = 0
    failed_24h: int = 0
    active_task: Optional[Dict[str, Any]] = None
    milestones: Optional[Dict[str, Any]] = None


class GrowthOpsRecentActivityItem(BaseModel):
    id: str
    source_worker: str
    entity_type: str
    entity_id: Optional[str] = None
    stage: Optional[str] = None
    status: str
    title: str
    timestamp: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class GrowthOpsStatusResponse(BaseModel):
    success: bool = True
    pipeline_counts: Dict[str, int]
    workers: Dict[str, GrowthOpsWorkerSectionResponse]
    recent_activity: List[GrowthOpsRecentActivityItem]


class GrowthOpsWorkerTasksResponse(BaseModel):
    success: bool = True
    worker: str
    count: int
    tasks: List[Dict[str, Any]]


# =============================================================================
# PROJECT ENDPOINTS
# =============================================================================

@router.get("/projects", response_model=List[ProjectResponse])
async def list_projects(
    active_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all growth projects with topic and signal counts."""
    query = select(GrowthProject)
    if active_only:
        query = query.where(GrowthProject.is_active)
    query = query.order_by(GrowthProject.is_default.desc(), desc(GrowthProject.created_at))
    result = await db.execute(query)
    projects = result.scalars().all()

    # Add counts
    response = []
    for project in projects:
        topic_count = await db.execute(
            select(func.count()).select_from(GrowthTopic).where(GrowthTopic.project_id == project.id)
        )
        signal_count = await db.execute(
            select(func.count()).select_from(DemandSignal).where(DemandSignal.project_id == project.id)
        )

        project_dict = {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "color": project.color,
            "icon": project.icon,
            "is_active": project.is_active,
            "is_default": project.is_default,
            "topic_count": topic_count.scalar() or 0,
            "signal_count": signal_count.scalar() or 0,
            "created_at": project.created_at,
            "updated_at": project.updated_at,
        }
        response.append(project_dict)

    return response


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a single project by ID."""
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    topic_count = await db.execute(
        select(func.count()).select_from(GrowthTopic).where(GrowthTopic.project_id == project.id)
    )
    signal_count = await db.execute(
        select(func.count()).select_from(DemandSignal).where(DemandSignal.project_id == project.id)
    )

    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "color": project.color,
        "icon": project.icon,
        "is_active": project.is_active,
        "is_default": project.is_default,
        "topic_count": topic_count.scalar() or 0,
        "signal_count": signal_count.scalar() or 0,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


@router.post("/projects", response_model=ProjectResponse)
async def create_project(
    project: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new project."""
    db_project = GrowthProject(**project.model_dump())
    db.add(db_project)
    await db.commit()
    await db.refresh(db_project)

    return {
        "id": db_project.id,
        "name": db_project.name,
        "description": db_project.description,
        "color": db_project.color,
        "icon": db_project.icon,
        "is_active": db_project.is_active,
        "is_default": db_project.is_default,
        "topic_count": 0,
        "signal_count": 0,
        "created_at": db_project.created_at,
        "updated_at": db_project.updated_at,
    }


@router.put("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: UUID,
    project: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a project."""
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    db_project = result.scalar_one_or_none()
    if not db_project:
        raise HTTPException(status_code=404, detail="Project not found")

    for field, value in project.model_dump(exclude_unset=True).items():
        setattr(db_project, field, value)

    db_project.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_project)

    topic_count = await db.execute(
        select(func.count()).select_from(GrowthTopic).where(GrowthTopic.project_id == db_project.id)
    )
    signal_count = await db.execute(
        select(func.count()).select_from(DemandSignal).where(DemandSignal.project_id == db_project.id)
    )

    return {
        "id": db_project.id,
        "name": db_project.name,
        "description": db_project.description,
        "color": db_project.color,
        "icon": db_project.icon,
        "is_active": db_project.is_active,
        "is_default": db_project.is_default,
        "topic_count": topic_count.scalar() or 0,
        "signal_count": signal_count.scalar() or 0,
        "created_at": db_project.created_at,
        "updated_at": db_project.updated_at,
    }


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete a project. Cannot delete the default project."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    db_project = result.scalar_one_or_none()
    if not db_project:
        raise HTTPException(status_code=404, detail="Project not found")

    if db_project.is_default:
        raise HTTPException(status_code=400, detail="Cannot delete the default project")

    # Move topics and signals to default project
    default_result = await db.execute(select(GrowthProject).where(GrowthProject.is_default))
    default_project = default_result.scalar_one_or_none()

    if default_project:
        await db.execute(
            GrowthTopic.__table__.update().where(
                and_(
                    GrowthTopic.project_id == project_id,
                    GrowthTopic.business_profile_id == business_profile_id,
                )
            ).values(project_id=default_project.id)
        )
        await db.execute(
            DemandSignal.__table__.update().where(
                and_(
                    DemandSignal.project_id == project_id,
                    DemandSignal.business_profile_id == business_profile_id,
                )
            ).values(project_id=default_project.id)
        )

    await db.delete(db_project)
    await db.commit()
    return {"success": True}


@router.post("/projects/{project_id}/assign-topics")
async def assign_topics_to_project(
    project_id: UUID,
    topic_ids: List[UUID],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Assign multiple topics to a project."""
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    updated = 0
    for topic_id in topic_ids:
        result = await db.execute(select(GrowthTopic).where(GrowthTopic.id == topic_id))
        topic = result.scalar_one_or_none()
        if topic:
            topic.project_id = project_id
            updated += 1

    await db.commit()
    return {"success": True, "updated_count": updated}


@router.post("/projects/{project_id}/assign-signals")
async def assign_signals_to_project(
    project_id: UUID,
    signal_ids: List[UUID],
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Assign multiple signals to a project."""
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    updated = 0
    for signal_id in signal_ids:
        result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
        signal = result.scalar_one_or_none()
        if signal:
            signal.project_id = project_id
            updated += 1

    await db.commit()
    return {"success": True, "updated_count": updated}


@router.put("/topics/{topic_id}/move-to-project/{project_id}")
async def move_topic_to_project(
    topic_id: UUID,
    project_id: UUID,
    move_signals: bool = Query(True, description="Also move all signals under this topic"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Move a topic to a different project. Optionally moves all associated signals too."""
    # Verify project exists
    result = await db.execute(select(GrowthProject).where(GrowthProject.id == project_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    # Get topic
    result = await db.execute(select(GrowthTopic).where(GrowthTopic.id == topic_id))
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    # Update topic's project
    old_project_id = topic.project_id
    topic.project_id = project_id

    signals_moved = 0
    if move_signals:
        # Move all signals under this topic to the new project
        result = await db.execute(
            select(DemandSignal).where(DemandSignal.topic_id == topic_id)
        )
        signals = result.scalars().all()
        for signal in signals:
            signal.project_id = project_id
            signals_moved += 1

    await db.commit()
    return {
        "success": True,
        "topic_id": str(topic_id),
        "old_project_id": str(old_project_id) if old_project_id else None,
        "new_project_id": str(project_id),
        "signals_moved": signals_moved,
    }


# =============================================================================
# DEMAND RADAR ENDPOINTS
# =============================================================================

@router.get("/topics", response_model=List[TopicResponse])
async def list_topics(
    active_only: bool = Query(True),
    project_id: Optional[UUID] = Query(None, description="Filter by project"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all growth topics, optionally filtered by project, with signal counts."""
    query = select(GrowthTopic)
    if active_only:
        query = query.where(GrowthTopic.is_active)
    if project_id:
        query = query.where(GrowthTopic.project_id == project_id)
    query = query.order_by(desc(GrowthTopic.created_at))
    result = await db.execute(query)
    topics = result.scalars().all()

    # Add signal count for each topic
    response = []
    for topic in topics:
        signal_count_result = await db.execute(
            select(func.count()).select_from(DemandSignal).where(DemandSignal.topic_id == topic.id)
        )
        response.append(build_topic_response(topic, signal_count_result.scalar() or 0))

    return response


@router.get("/topics/{topic_id}", response_model=TopicResponse)
async def get_topic(
    topic_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a single growth topic by ID."""
    result = await db.execute(select(GrowthTopic).where(GrowthTopic.id == topic_id))
    db_topic = result.scalar_one_or_none()
    if not db_topic:
        raise HTTPException(status_code=404, detail="Topic not found")

    # Get signal count
    signal_count_result = await db.execute(
        select(func.count()).select_from(DemandSignal).where(DemandSignal.topic_id == topic_id)
    )

    return build_topic_response(db_topic, signal_count_result.scalar() or 0)


@router.post("/topics", response_model=TopicResponse)
async def create_topic(
    topic: TopicCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new growth topic."""
    payload = topic.model_dump()
    payload["lookback_window"] = normalize_lookback_window(payload.get("lookback_window"))
    payload["people_filters"] = normalize_people_filters(
        payload.get("people_filters"),
        default_all=payload.get("platform") == "web_search",
    )
    payload["exa_max_results"] = normalize_exa_max_results(payload.get("exa_max_results"))
    db_topic = GrowthTopic(**payload)
    db.add(db_topic)
    await db.commit()
    await db.refresh(db_topic)
    return build_topic_response(db_topic, 0)


@router.put("/topics/{topic_id}", response_model=TopicResponse)
async def update_topic(
    topic_id: UUID,
    topic: TopicUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a growth topic."""
    try:
        update_data = topic.model_dump(exclude_unset=True)
        logger.info(f"Updating topic {topic_id} with data: {update_data}")

        business_profile_id = _scoped_business_profile_id(current_user)

        result = await db.execute(select(GrowthTopic).where(GrowthTopic.id == topic_id))
        db_topic = result.scalar_one_or_none()
        if not db_topic:
            raise HTTPException(status_code=404, detail="Topic not found")
        if db_topic.business_profile_id and db_topic.business_profile_id != business_profile_id:
            raise HTTPException(status_code=403, detail="Topic is outside your scoped business profile")

        next_platform = update_data.get("platform", db_topic.platform)

        for field, value in update_data.items():
            if field == "lookback_window":
                value = normalize_lookback_window(value)
            if field == "people_filters":
                value = normalize_people_filters(
                    value,
                    default_all=next_platform == "web_search",
                )
            if field == "exa_max_results":
                value = normalize_exa_max_results(value)
            setattr(db_topic, field, value)

        db_topic.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(db_topic)

        # Get signal count for response
        signal_count_result = await db.execute(
            select(func.count()).select_from(DemandSignal).where(DemandSignal.topic_id == topic_id)
        )

        logger.info(f"Successfully updated topic {topic_id}")
        return build_topic_response(db_topic, signal_count_result.scalar() or 0)
    except HTTPException:
        raise
    except IntegrityError as e:
        logger.error(f"Integrity error updating topic {topic_id}: {str(e)}")
        raise HTTPException(status_code=422, detail="Failed to update topic due to invalid related data")
    except Exception as e:
        logger.error(f"Error updating topic {topic_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to update topic: {str(e)}")


@router.delete("/topics/{topic_id}")
async def delete_topic(
    topic_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete a growth topic and all related data."""
    from sqlalchemy import delete as sql_delete

    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(select(GrowthTopic).where(GrowthTopic.id == topic_id))
    db_topic = result.scalar_one_or_none()
    if not db_topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    if db_topic.business_profile_id and db_topic.business_profile_id != business_profile_id:
        raise HTTPException(status_code=403, detail="Topic is outside your scoped business profile")

    # Get all signal IDs for this topic (needed for cascading deletes)
    signal_result = await db.execute(
        select(DemandSignal.id).where(
            DemandSignal.topic_id == topic_id
        )
    )
    signal_ids = [row[0] for row in signal_result.fetchall()]

    # Delete in correct FK order:
    # 1. Analysis tasks (have FK to insights and signals)
    if signal_ids:
        await db.execute(
            sql_delete(GrowthAnalysisTask).where(
                GrowthAnalysisTask.signal_id.in_(signal_ids)
            )
        )

    # 2. Insights (have FK to signals)
    if signal_ids:
        await db.execute(
            sql_delete(GrowthInsight).where(
                GrowthInsight.signal_id.in_(signal_ids)
            )
        )

    # 3. Signals (have FK to topic)
    await db.execute(
        sql_delete(DemandSignal).where(
            DemandSignal.topic_id == topic_id
        )
    )

    # 4. Worker tasks (have FK to topic)
    await db.execute(
        sql_delete(GrowthWorkerTask).where(
            GrowthWorkerTask.topic_id == topic_id
        )
    )

    # 5. Finally delete the topic
    await db.delete(db_topic)
    await db.commit()
    return {"success": True, "deleted_signals": len(signal_ids)}


@router.post("/radar/run")
async def run_demand_radar(
    request: Optional[RadarRunRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Trigger demand radar batch run manually.

    This creates tasks in the growth worker queue for reliable execution:
    - Tasks are persisted in the database
    - Worker picks them up with lease-based execution
    - Automatic retry on failure
    - Survives server restarts

    Requires the growth-browser-service to be running.
    """
    from app.services.growth_worker_executor import create_radar_scan_tasks, start_growth_worker

    topic_ids = request.topic_ids if request else None
    platforms = request.platforms if request and hasattr(request, 'platforms') else None
    business_profile_id = _resolved_growth_business_profile_id(
        current_user,
        request.business_profile_id if request else None,
        context="growth radar run",
    )

    # Create tasks in the queue
    task_ids = await create_radar_scan_tasks(topic_ids=topic_ids, platforms=platforms, business_profile_id=business_profile_id)

    if not task_ids:
        return {
            "success": False,
            "message": "No tasks created. Check that you have active topics with keywords configured."
        }

    # Start the worker immediately (it will return quickly if already running)
    try:
        await start_growth_worker()
        worker_started = True
    except Exception as e:
        logger.warning(f"Failed to start growth worker: {e}")
        worker_started = False

    return {
        "success": True,
        "message": f"Created {len(task_ids)} radar scan tasks",
        "task_count": len(task_ids),
        "task_ids": [str(tid) for tid in task_ids],
        "worker_started": worker_started,
    }


async def queue_platform_search_request(
    *,
    request: PlatformSearchRequest,
    business_profile_id: UUID,
) -> dict[str, Any]:
    """Queue a durable ad hoc radar search task using the shared platform search specification."""
    from app.services.growth_worker_executor import create_adhoc_radar_search_task, start_growth_worker

    platform = str(request.platform or "").strip().lower()
    if platform not in VALID_PLATFORM_SEARCH_PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid platform. Must be one of: {', '.join(sorted(VALID_PLATFORM_SEARCH_PLATFORMS))}",
        )

    keywords = _normalized_platform_search_keywords(request)
    if not keywords:
        raise HTTPException(status_code=422, detail="At least one keyword is required")

    task_info = await create_adhoc_radar_search_task(
        request=request.model_copy(update={"platform": platform, "keywords": keywords}),
        business_profile_id=business_profile_id,
    )

    try:
        await start_growth_worker()
        worker_started = True
    except Exception as e:
        logger.warning(f"Failed to start growth worker for ad hoc radar search: {e}")
        worker_started = False

    task_id = task_info.get("task_id")
    keywords = [str(item).strip() for item in (task_info.get("keywords") or keywords) if str(item).strip()]
    platform_label = str(task_info.get("platform") or platform).replace("_", " ").strip()
    return {
        "success": True,
        "message": (
            f"Queued ad hoc {platform_label or 'market'} radar search"
            + (f" for {', '.join(keywords)}." if keywords else ".")
        ),
        "task_count": 1,
        "task_ids": [str(task_id)] if task_id else [],
        "worker_started": worker_started,
        "platform": str(task_info.get("platform") or platform).strip().lower(),
        "keywords": keywords,
    }


VALID_PLATFORM_SEARCH_PLATFORMS = {
    "reddit",
    "linkedin",
    "web_search",
    "twitter",
    "hackernews",
    "instagram",
    "producthunt",
    "substack",
}


def _normalized_platform_search_keywords(request: PlatformSearchRequest) -> List[str]:
    keywords = [str(keyword).strip() for keyword in (request.keywords or []) if str(keyword).strip()]
    if request.platform == "linkedin":
        linkedin_keywords = [
            str(keyword).strip()
            for keyword in (request.linkedin_keywords or [])
            if str(keyword).strip()
        ]
        if linkedin_keywords:
            keywords = linkedin_keywords + [keyword for keyword in keywords if keyword not in linkedin_keywords]
    return keywords[:5]


def _normalized_substack_publications(request: PlatformSearchRequest) -> List[str]:
    values = request.substack_publications or request.publications or []
    publications: List[str] = []
    for value in values:
        cleaned = str(value).strip()
        if cleaned:
            publications.append(cleaned)
    return publications[:5]


def _extract_signal_entries(parsed: Any) -> List[dict[str, Any]]:
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        for key in ("signals", "results", "posts", "items"):
            values = parsed.get(key)
            if isinstance(values, list):
                return [item for item in values if isinstance(item, dict)]
    return []


async def execute_platform_search_request(
    *,
    request: PlatformSearchRequest,
    business_profile_id: UUID | None,
    db: AsyncSession | None = None,
    progress_callback: Optional[Callable[[dict[str, Any]], Awaitable[None] | None]] = None,
) -> dict[str, Any]:
    """
    Execute an ad hoc platform search and persist scoped signals.

    This helper is shared by the public growth route, direct capabilities, and
    the internal coding-runtime bridge so they all use the same search logic.
    """
    from app.models.growth import DemandSignal
    from app.services.exa_search import exa_results_to_signal_payloads, search_exa
    from app.services.growth_prompt_loader import get_prompt_loader
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

    platform = str(request.platform or "").strip().lower()
    if platform not in VALID_PLATFORM_SEARCH_PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid platform. Must be one of: {', '.join(sorted(VALID_PLATFORM_SEARCH_PLATFORMS))}",
        )

    keywords = _normalized_platform_search_keywords(request)
    if not keywords:
        raise HTTPException(status_code=422, detail="At least one keyword is required")

    publications = _normalized_substack_publications(request)
    lookback_window = normalize_lookback_window(request.lookback_window)
    lookback_label = _lookback_label(lookback_window)
    reddit_time = _reddit_time_param(lookback_window)
    max_results = int(request.exa_max_results or request.max_results or 10)
    max_results = max(1, min(max_results, 50))
    loader = get_prompt_loader()
    raw_results: List[dict[str, Any]] = []

    async def _emit_progress(payload: dict[str, Any]) -> None:
        if progress_callback is None:
            return
        try:
            maybe_result = progress_callback(payload)
            if inspect.isawaitable(maybe_result):
                await maybe_result
        except Exception:
            logger.debug("Growth platform-search progress callback failed", exc_info=True)

    def _raw_signal_count(payload: Any) -> int:
        if isinstance(payload, dict):
            rows = payload.get("signals")
            if isinstance(rows, list):
                return len(rows)
        if isinstance(payload, list):
            return len(payload)
        return 0

    for keyword in keywords:
        if platform == "web_search":
            try:
                await _emit_progress(
                    {
                        "phase": "running",
                        "platform": platform,
                        "keyword": keyword,
                        "status_text": f'Searching the web for "{keyword}"',
                    }
                )
                people_results = await search_exa(
                    query=keyword,
                    category="people",
                    num_results=max_results,
                    search_type="auto",
                )
                company_results = await search_exa(
                    query=keyword,
                    category="company",
                    num_results=max(5, min(max_results, 15)),
                    search_type="auto",
                )
                people_signals = exa_results_to_signal_payloads(
                    people_results,
                    source="web_search",
                    query=keyword,
                )
                company_signals = exa_results_to_signal_payloads(
                    company_results,
                    source="company",
                    query=keyword,
                )
                web_signals = people_signals + company_signals
                raw_results.append({"signals": web_signals})
                await _emit_progress(
                    {
                        "phase": "partial_result",
                        "platform": platform,
                        "keyword": keyword,
                        "result_count": len(web_signals),
                        "status_text": f'Collected {len(web_signals)} web result(s) for "{keyword}"',
                    }
                )
            except Exception as exc:
                logger.error("Web search failed for keyword '%s': %s", keyword, exc)
                raw_results.append({"error": f"web_search_failed:{exc}"})
            continue

        if platform == "reddit":
            from app.services.reddit_json_search import (
                extract_reddit_source_id_from_url,
                reddit_multi_source_search,
            )

            subreddits = [str(item).strip() for item in (request.subreddits or []) if str(item).strip()]

            # Auto-expand subreddits via reddit_graph if fewer than 5 provided
            if len(subreddits) < 5:
                try:
                    from app.services.reddit_graph import get_reddit_graph
                    graph = await get_reddit_graph()
                    suggestions = graph.suggest_for_topic(
                        keywords, existing_subreddits=subreddits, max_results=5,
                    )
                    existing_lower = {s.lower() for s in subreddits}
                    for suggestion in suggestions:
                        name = str(suggestion.get("name", "")).strip()
                        if name and name.lower() not in existing_lower:
                            subreddits.append(name)
                            existing_lower.add(name.lower())
                except Exception:
                    pass

            target_subreddits = subreddits[:10] or ["all"]

            await _emit_progress(
                {
                    "phase": "running",
                    "platform": platform,
                    "keyword": keyword,
                    "status_text": f'Searching {len(target_subreddits)} subreddit(s) for "{keyword}" ({lookback_label})',
                }
            )

            # Build parallel search coroutines: JSON API per subreddit + Exa
            async def _reddit_json_one(sub: str) -> List[dict]:
                try:
                    return await reddit_multi_source_search(
                        sub, keyword, sort="new", time_filter=reddit_time,
                    )
                except Exception as exc:
                    logger.error("Reddit JSON search failed for r/%s: %s", sub, exc)
                    return []

            async def _reddit_exa() -> List[dict]:
                try:
                    exa_rows = await search_exa(
                        query=keyword,
                        include_domains=["reddit.com"],
                        num_results=min(max_results, 15),
                        search_type="auto",
                    )
                    payloads = exa_results_to_signal_payloads(exa_rows, source="reddit", query=keyword)
                    # Fix source_id to match Reddit post IDs for proper dedup
                    for payload in payloads:
                        url = payload.get("source_url") or ""
                        extracted = extract_reddit_source_id_from_url(url)
                        if extracted:
                            payload["source_id"] = extracted
                    return payloads
                except Exception as exc:
                    logger.error("Exa Reddit search failed: %s", exc)
                    return []

            search_coros = [_reddit_json_one(sub) for sub in target_subreddits]
            search_coros.append(_reddit_exa())

            all_results = await asyncio.gather(*search_coros, return_exceptions=True)

            # Merge + dedup by source_id
            seen_ids: set[str] = set()
            merged_signals: List[dict] = []
            for result_batch in all_results:
                if isinstance(result_batch, BaseException):
                    logger.error("Reddit search coroutine failed: %s", result_batch)
                    continue
                for signal in result_batch:
                    sid = signal.get("source_id")
                    if sid and sid in seen_ids:
                        continue
                    if sid:
                        seen_ids.add(sid)
                    merged_signals.append(signal)

            if merged_signals:
                raw_results.append({"signals": merged_signals})
                await _emit_progress(
                    {
                        "phase": "partial_result",
                        "platform": platform,
                        "keyword": keyword,
                        "result_count": len(merged_signals),
                        "status_text": f'Collected {len(merged_signals)} Reddit signal(s) for "{keyword}"',
                    }
                )
            else:
                # Fallback: browser-use when all API sources returned nothing
                for subreddit in target_subreddits[:3]:
                    prompt = loader.get_prompt(
                        "reddit",
                        "signal_search",
                        subreddit=subreddit,
                        keyword=keyword,
                        lookback_reddit=reddit_time,
                        lookback_label=lookback_label,
                    )
                    if not prompt:
                        continue
                    result = await execute_growth_browser_task(
                        prompt=prompt.prompt,
                        task_name=prompt.name,
                        platform="reddit",
                        use_auth=False,
                    )
                    parsed_result = parse_browser_result(result)
                    raw_results.append(parsed_result)
                await _emit_progress(
                    {
                        "phase": "partial_result",
                        "platform": platform,
                        "keyword": keyword,
                        "result_count": sum(_raw_signal_count(r) for r in raw_results),
                        "status_text": f'Browser fallback finished for "{keyword}"',
                    }
                )
            continue

        if platform == "linkedin":
            await _emit_progress(
                {
                    "phase": "running",
                    "platform": platform,
                    "keyword": keyword,
                    "status_text": f'Searching LinkedIn for "{keyword}" ({lookback_label})',
                }
            )
            prompt = loader.get_prompt(
                "linkedin",
                "signal_search",
                keyword=keyword,
                lookback_label=lookback_label,
            )
            if prompt:
                result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform="linkedin",
                    use_auth=request.use_auth,
                )
                parsed_result = parse_browser_result(result)
                raw_results.append(parsed_result)
                await _emit_progress(
                    {
                        "phase": "partial_result",
                        "platform": platform,
                        "keyword": keyword,
                        "result_count": _raw_signal_count(parsed_result),
                        "status_text": f'Finished LinkedIn search for "{keyword}"',
                    }
                )
            continue

        if platform == "twitter":
            hashtags = " ".join(str(item).strip() for item in (request.hashtags or []) if str(item).strip())
            prompt = loader.get_prompt("twitter", "signal_search", keyword=keyword, hashtags=hashtags)
            if prompt:
                result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform="twitter",
                    use_auth=request.use_auth,
                )
                raw_results.append(parse_browser_result(result))
            continue

        if platform == "hackernews":
            prompt = loader.get_prompt("hackernews", "signal_search", keyword=keyword)
            if prompt:
                result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform="hackernews",
                    use_auth=False,
                )
                raw_results.append(parse_browser_result(result))
            continue

        if platform == "instagram":
            hashtag = next((str(item).strip() for item in (request.hashtags or []) if str(item).strip()), keyword)
            prompt = loader.get_prompt("instagram", "hashtag_search", hashtag=hashtag)
            if prompt:
                result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform="instagram",
                    use_auth=request.use_auth,
                )
                raw_results.append(parse_browser_result(result))
            continue

        if platform == "producthunt":
            prompt = loader.get_prompt("producthunt", "signal_search", keyword=keyword, category="saas")
            if prompt:
                result = await execute_growth_browser_task(
                    prompt=prompt.prompt,
                    task_name=prompt.name,
                    platform="producthunt",
                    use_auth=False,
                )
                raw_results.append(parse_browser_result(result))
            continue

        if platform == "substack":
            if publications:
                for publication in publications[:3]:
                    cleaned_publication = re.sub(r"^https?://", "", publication.strip().lower())
                    cleaned_publication = cleaned_publication.split("/")[0]
                    if cleaned_publication.endswith(".substack.com"):
                        cleaned_publication = cleaned_publication[: -len(".substack.com")]
                    cleaned_publication = cleaned_publication.strip(".")
                    if not cleaned_publication:
                        continue
                    prompt = loader.get_prompt(
                        "substack",
                        "publication_search",
                        publication=cleaned_publication,
                        keyword=keyword,
                    )
                    if not prompt:
                        continue
                    result = await execute_growth_browser_task(
                        prompt=prompt.prompt,
                        task_name=prompt.name,
                        platform="substack",
                        use_auth=False,
                    )
                    raw_results.append(parse_browser_result(result))
            else:
                prompt = loader.get_prompt("substack", "signal_search", keyword=keyword)
                if prompt:
                    result = await execute_growth_browser_task(
                        prompt=prompt.prompt,
                        task_name=prompt.name,
                        platform="substack",
                        use_auth=False,
                    )
                    raw_results.append(parse_browser_result(result))

    async def _store_results(session: AsyncSession) -> List[DemandSignal]:
        stored_signals: List[DemandSignal] = []
        seen_source_ids: set[str] = set()
        for parsed in raw_results:
            if isinstance(parsed, dict) and "error" in parsed:
                continue
            for signal_data in _extract_signal_entries(parsed)[:max_results]:
                try:
                    source_id = signal_data.get("source_id")
                    signal_source = signal_data.get("source") or platform

                    # In-batch dedup
                    if source_id and source_id in seen_source_ids:
                        continue

                    # DB-level dedup (matches parse_and_store_signals in growth_worker.py)
                    if source_id and business_profile_id:
                        existing = await session.execute(
                            select(DemandSignal).where(
                                DemandSignal.business_profile_id == business_profile_id,
                                DemandSignal.source_id == source_id,
                                DemandSignal.source == signal_source,
                            )
                        )
                        if existing.scalar_one_or_none():
                            if source_id:
                                seen_source_ids.add(source_id)
                            continue

                    if source_id:
                        seen_source_ids.add(source_id)

                    # Normalize comments
                    raw_comments = signal_data.get("comments", [])
                    structured_comments = []
                    if isinstance(raw_comments, list):
                        for c in raw_comments:
                            if isinstance(c, dict) and c.get("text"):
                                structured_comments.append({
                                    "author": c.get("author", "anonymous"),
                                    "text": c["text"],
                                    "score": c.get("score"),
                                    "posted_ago": c.get("posted_ago"),
                                })

                    signal = DemandSignal(
                        business_profile_id=business_profile_id,
                        source=signal_source,
                        source_url=signal_data.get("source_url"),
                        source_id=source_id,
                        title=signal_data.get("title"),
                        content=signal_data.get("content"),
                        author=signal_data.get("author"),
                        author_profile_url=signal_data.get("author_profile_url"),
                        author_title=signal_data.get("author_title"),
                        author_company=signal_data.get("author_company"),
                        author_bio=signal_data.get("author_bio"),
                        comments=structured_comments or None,
                        pain_points=signal_data.get("pain_points", []),
                        buying_triggers=signal_data.get("buying_triggers", []),
                        sentiment=signal_data.get("sentiment"),
                        urgency_score=signal_data.get("urgency_score"),
                        captured_at=datetime.utcnow(),
                        posted_ago=signal_data.get("posted_ago"),
                        score=signal_data.get("score"),
                        num_comments=signal_data.get("num_comments"),
                    )
                    session.add(signal)
                    stored_signals.append(signal)
                except Exception as exc:
                    logger.error("Error storing signal from %s search: %s", platform, exc)
                    continue
        await session.commit()
        return stored_signals

    if db is None:
        async with get_async_session() as session:
            stored_signals = await _store_results(session)
    else:
        stored_signals = await _store_results(db)

    await _emit_progress(
        {
            "phase": "synthesizing",
            "platform": platform,
            "stored_count": len(stored_signals),
            "status_text": f"Persisted {len(stored_signals)} signal(s) and prepared the result summary",
        }
    )

    serialized_signals = [
        {
            "id": str(signal.id),
            "title": signal.title,
            "source": signal.source,
            "source_url": signal.source_url,
            "author": signal.author,
            "author_company": signal.author_company,
            "author_title": signal.author_title,
            "urgency_score": signal.urgency_score,
            "sentiment": signal.sentiment,
            "posted_ago": signal.posted_ago,
            "stage": signal.stage,
            "pain_points": list(signal.pain_points or []),
        }
        for signal in stored_signals
    ]
    return {
        "success": True,
        "platform": platform,
        "keywords": keywords,
        "use_auth": request.use_auth,
        "max_results": max_results,
        "lookback_window": lookback_window,
        "stored_count": len(serialized_signals),
        "signals": serialized_signals,
        "signal_models": stored_signals,
    }


def _growth_worker_card_phase(task: GrowthWorkerTask) -> tuple[str, str]:
    status = str(task.status or "").strip().lower()
    result_payload = dict(task.result or {})
    progress = result_payload.get("progress")
    if status == GrowthTaskStatus.RUNNING.value and isinstance(progress, dict):
        progress_phase = str(progress.get("phase") or "").strip().lower()
        progress_status = str(progress.get("status_text") or "").strip()
        if progress_phase in {
            "running",
            "partial_result",
            "synthesizing",
            "loading_skill_graph",
            "generating_content",
            "loading_skill",
            "discovering",
            "researching",
            "storing_artifact",
        }:
            return progress_phase, progress_status or "Worker is actively running"
    if status == GrowthTaskStatus.PENDING.value:
        return "queued", "Queued for worker pickup"
    if status == GrowthTaskStatus.LEASED.value:
        return "leased", "Worker claimed the task and is preparing execution"
    if status == GrowthTaskStatus.RUNNING.value:
        return "running", "Worker is actively running"
    if status == GrowthTaskStatus.COMPLETED.value:
        return "completed", "Worker completed successfully"
    if status == GrowthTaskStatus.CANCELLED.value:
        return "failed", "Task was cancelled"
    return "failed", str(task.last_error or "Task failed").strip() or "Task failed"


def _truncate_card_text(value: str, limit: int = 120) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[: max(limit - 1, 0)].rstrip()}…"


def _format_metric_value(value: Any, *, percentage: bool = False) -> str:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return "N/A"
    if percentage:
        return f"{numeric * 100:.0f}%"
    if numeric.is_integer():
        return str(int(numeric))
    return f"{numeric:.2f}"


def _growth_signal_highlights(signal_models: list[DemandSignal]) -> list[dict[str, Any]]:
    highlights: list[dict[str, Any]] = []
    ranked = sorted(
        signal_models,
        key=lambda item: (
            float(item.urgency_score or 0),
            str(item.posted_ago or ""),
            str(item.created_at or ""),
        ),
        reverse=True,
    )
    for signal in ranked[:3]:
        pain_points = [
            str(item).strip()
            for item in (signal.pain_points or [])
            if str(item).strip()
        ][:2]
        highlights.append(
            {
                "id": str(signal.id),
                "title": _truncate_card_text(
                    str(
                        signal.title
                        or getattr(signal, "summary", None)
                        or signal.content
                        or "Untitled signal"
                    ),
                    90,
                ),
                "source": str(signal.source or "").replace("_", " ").strip().title() or "Unknown",
                "sourceUrl": str(signal.source_url or "").strip() or None,
                "stage": str(signal.stage or "").replace("_", " ").strip().title() or "Signal",
                "urgencyLabel": _format_metric_value(signal.urgency_score, percentage=True),
                "painPoints": pain_points,
            }
        )
    return highlights


def _growth_experiment_payload(task: GrowthWorkerTask, experiment: GrowthExperiment | None) -> dict[str, Any]:
    experiment_result = dict((task.result or {}).get("result") or {})
    aggregate = dict(experiment_result.get("aggregate") or {})
    by_platform = dict(experiment_result.get("by_platform") or {})
    by_region = dict(experiment_result.get("by_region") or {})
    by_persona_type = dict(experiment_result.get("by_persona_type") or {})
    insights = [
        _truncate_card_text(str(item), 160)
        for item in (experiment_result.get("insights") or [])
        if str(item).strip()
    ][:3]

    def _best_segment_name(segments: dict[str, Any], metric_keys: tuple[str, ...]) -> str | None:
        winner: tuple[str, float] | None = None
        for name, payload in segments.items():
            if not isinstance(payload, dict):
                continue
            for key in metric_keys:
                raw = payload.get(key)
                try:
                    score = float(raw)
                except (TypeError, ValueError):
                    continue
                if winner is None or score > winner[1]:
                    winner = (str(name).replace("_", " ").strip().title(), score)
                    break
        return winner[0] if winner else None

    return {
        "taskId": str(task.id),
        "experimentId": str(task.experiment_id) if task.experiment_id else None,
        "experimentName": str(getattr(experiment, "name", "") or "Growth experiment").strip(),
        "hypothesis": _truncate_card_text(str(getattr(experiment, "hypothesis", "") or ""), 220) or None,
        "phase": "completed",
        "conversionScore": aggregate.get("conversion_score"),
        "openRate": aggregate.get("open_rate"),
        "clickRate": aggregate.get("click_rate"),
        "replyRate": aggregate.get("reply_rate"),
        "topPlatform": _best_segment_name(by_platform, ("conversion_score", "engagement", "engagement_rate", "open_rate")),
        "topRegion": _best_segment_name(by_region, ("conversion_score", "avg_score")),
        "topPersona": _best_segment_name(by_persona_type, ("avg_score", "conversion_score")),
        "insights": insights,
    }


def _is_content_chain_task(task: GrowthWorkerTask, config: dict[str, Any]) -> bool:
    from app.services.growth_content_skill_graph import CONTENT_CHAIN_SKILL_ID

    return (
        task.task_type == GrowthTaskType.ARTIFACT_GENERATION.value
        and str(config.get("skill_id") or config.get("worker_skill") or "").strip() == CONTENT_CHAIN_SKILL_ID
    )


def _is_company_research_task(task: GrowthWorkerTask, config: dict[str, Any]) -> bool:
    return task.task_type == GrowthTaskType.COMPANY_RESEARCH.value


def _growth_content_chain_payload(task: GrowthWorkerTask, artifact: GrowthArtifact | None) -> dict[str, Any]:
    from app.services.growth_content_skill_graph import build_content_chain_markdown_artifact

    config = dict(task.config or {})
    result_payload = dict(task.result or {})
    content = getattr(artifact, "content", None)
    content_payload = dict(content or {}) if isinstance(content, dict) else {}
    artifact_id = str(getattr(artifact, "id", "") or task.artifact_id or result_payload.get("artifact_id") or "").strip()
    artifact_name = str(getattr(artifact, "name", "") or result_payload.get("artifact_name") or "Content chain").strip()
    raw_platforms = content_payload.get("platforms") or result_payload.get("platforms") or config.get("platforms") or []
    platforms = [str(item).strip() for item in raw_platforms if str(item).strip()] if isinstance(raw_platforms, list) else []
    raw_outputs = content_payload.get("platform_outputs") or result_payload.get("platform_outputs") or []
    platform_outputs = [
        {
            "platform": str(item.get("platform") or "").strip(),
            "title": _truncate_card_text(str(item.get("title") or item.get("hook") or ""), 90),
            "format": str(item.get("format") or "").replace("_", " ").strip().title(),
        }
        for item in raw_outputs
        if isinstance(item, dict)
    ][:8]
    summary = str(content_payload.get("summary") or result_payload.get("summary") or "").strip()
    markdown_artifact = None
    if content_payload:
        markdown_artifact = build_content_chain_markdown_artifact(
            content_payload,
            title=artifact_name,
            identifier=f"growth-content-chain-{artifact_id or task.id}",
        )
    return {
        "taskId": str(task.id),
        "artifactId": artifact_id or None,
        "artifactName": artifact_name,
        "artifactType": str(getattr(artifact, "artifact_type", "") or result_payload.get("artifact_type") or "content_chain").strip(),
        "topic": str(content_payload.get("topic") or result_payload.get("topic") or config.get("topic") or "").strip(),
        "summary": _truncate_card_text(summary, 220),
        "phase": "completed",
        "skillId": str(content_payload.get("skill_id") or result_payload.get("skill_id") or config.get("skill_id") or "").strip(),
        "platforms": platforms,
        "platformCount": len(platforms),
        "platformOutputs": platform_outputs,
        "markdownArtifact": markdown_artifact,
    }


def _growth_company_research_payload(task: GrowthWorkerTask, artifact: GrowthArtifact | None) -> dict[str, Any]:
    from app.services.growth_company_research import (
        COMPANY_RESEARCH_ARTIFACT_TYPE,
        COMPANY_RESEARCH_SKILL_ID,
        build_company_research_html_artifact,
    )
    from app.services.growth_grid_artifacts import build_growth_company_research_grid_artifact

    config = dict(task.config or {})
    result_payload = dict(task.result or {})
    content = getattr(artifact, "content", None)
    content_payload = dict(content or {}) if isinstance(content, dict) else {}
    artifact_id = str(getattr(artifact, "id", "") or task.artifact_id or result_payload.get("artifact_id") or "").strip()
    artifact_name = str(getattr(artifact, "name", "") or result_payload.get("artifact_name") or "Company research").strip()
    query = str(content_payload.get("query") or result_payload.get("query") or config.get("query") or "").strip()
    rows = [
        row
        for row in (content_payload.get("companies") or [])
        if isinstance(row, dict)
    ]
    row_count = int(content_payload.get("row_count") or result_payload.get("row_count") or len(rows) or 0)
    grid_artifact = content_payload.get("grid_artifact")
    if not isinstance(grid_artifact, dict) and rows:
        grid_artifact = build_growth_company_research_grid_artifact(
            rows,
            title=f"{artifact_name} - Grid",
            identifier=f"growth-company-research-grid-{task.id}",
        )
    html_artifact = content_payload.get("artifact_payload") or content_payload.get("html_artifact")
    if not isinstance(html_artifact, dict) and content_payload:
        html_artifact = build_company_research_html_artifact(
            content_payload,
            title=artifact_name,
            identifier=f"growth-company-research-html-{task.id}",
        )
    top_companies = [
        {
            "companyName": _truncate_card_text(str(row.get("company_name") or ""), 80),
            "website": str(row.get("website") or "").strip(),
            "icpFitScore": row.get("icp_fit_score"),
            "fitReasoning": _truncate_card_text(str(row.get("icp_fit_reasoning") or ""), 120),
        }
        for row in rows[:5]
    ]
    return {
        "taskId": str(task.id),
        "artifactId": artifact_id or None,
        "artifactName": artifact_name,
        "artifactType": str(getattr(artifact, "artifact_type", "") or result_payload.get("artifact_type") or COMPANY_RESEARCH_ARTIFACT_TYPE).strip(),
        "query": query,
        "summary": _truncate_card_text(str(content_payload.get("summary") or result_payload.get("summary") or ""), 220),
        "phase": "completed",
        "skillId": str(content_payload.get("skill_id") or result_payload.get("skill_id") or COMPANY_RESEARCH_SKILL_ID).strip(),
        "rowCount": row_count,
        "topCompanies": top_companies,
        "gridArtifact": grid_artifact,
        "artifactPayload": html_artifact,
    }


def _growth_company_research_pending_artifacts(
    task: GrowthWorkerTask,
    *,
    query: str,
    config: dict[str, Any],
) -> dict[str, dict[str, str]]:
    from app.services.growth_company_research import HTML_ARTIFACT_TYPE
    from app.services.growth_grid_artifacts import GRID_ARTIFACT_TYPE

    task_id = str(task.id)
    artifact_name = str(config.get("artifact_name") or config.get("artifactName") or "").strip()
    base_title = artifact_name or f"{query or 'Company Research'} - Research"
    return {
        "gridArtifact": {
            "id": f"growth-company-research-grid-{task_id}",
            "identifier": f"growth-company-research-grid-{task_id}",
            "title": f"{base_title} - Grid",
            "type": GRID_ARTIFACT_TYPE,
            "content": "",
        },
        "artifactPayload": {
            "id": f"growth-company-research-html-{task_id}",
            "identifier": f"growth-company-research-html-{task_id}",
            "title": base_title,
            "type": HTML_ARTIFACT_TYPE,
            "content": "",
        },
    }


def _growth_worker_capability_keys_for_task(task: GrowthWorkerTask) -> tuple[str, ...]:
    if task.task_type == GrowthTaskType.COMPANY_RESEARCH.value:
        return ("run_choreo_growth_research",)
    if task.task_type == GrowthTaskType.ARTIFACT_GENERATION.value:
        config = dict(task.config or {})
        if _is_content_chain_task(task, config):
            return ("run_choreo_growth_content_chain",)
    return ()


async def _mark_stale_growth_worker_task_if_needed(
    db: AsyncSession,
    task: GrowthWorkerTask,
    *,
    now: datetime | None = None,
) -> bool:
    status = str(task.status or "").strip().lower()
    if status != GrowthTaskStatus.RUNNING.value:
        return False

    from app.services.growth_worker_executor import GrowthWorkerExecutor
    from app.models.capability_invocation import CapabilityInvocation

    current_time = now or datetime.utcnow()
    timeout_seconds = GrowthWorkerExecutor._task_running_timeout_seconds(task)
    started_at = task.started_at or task.leased_at or task.updated_at or task.created_at
    if not started_at or started_at >= current_time - timedelta(seconds=timeout_seconds):
        return False

    reason = f"Task timed out after {timeout_seconds}s in RUNNING state"
    task.status = GrowthTaskStatus.FAILED.value
    task.last_error = reason
    task.completed_at = current_time
    task.lease_id = None
    task.leased_by = None
    task.lease_expires_at = None
    task.updated_at = current_time

    capability_keys = _growth_worker_capability_keys_for_task(task)
    if capability_keys:
        task_id = str(task.id)
        await db.execute(
            update(CapabilityInvocation)
            .where(
                CapabilityInvocation.capability_key.in_(capability_keys),
                CapabilityInvocation.status.in_(("pending", "running", "pending_confirmation")),
                cast(CapabilityInvocation.result, String).contains(task_id),
            )
            .values(
                status="failed",
                error=reason,
                completed_at=current_time,
                updated_at=current_time,
            )
        )
    return True


def _growth_worker_runtime_card(
    task: GrowthWorkerTask,
    *,
    signal_models: list[DemandSignal] | None = None,
    experiment: GrowthExperiment | None = None,
    artifact: GrowthArtifact | None = None,
) -> dict[str, Any]:
    phase, status_text = _growth_worker_card_phase(task)
    config = dict(task.config or {})
    result_payload = dict(task.result or {})
    progress = result_payload.get("progress") if isinstance(result_payload.get("progress"), dict) else {}
    keywords = [str(item).strip() for item in (config.get("keywords") or []) if str(item).strip()]
    task_id = str(task.id)
    is_content_chain_task = _is_content_chain_task(task, config)
    is_company_research_task = _is_company_research_task(task, config)
    lookback_window = normalize_lookback_window(str(config.get("lookback_window") or "").strip() or "30d")
    lookback_label = "" if is_content_chain_task or is_company_research_task else _lookback_label(lookback_window)
    platform_label = str(task.platform or config.get("platform") or "market").replace("_", " ").strip().title()
    signal_count = int(task.signals_captured or progress.get("stored_count") or 0)
    completed_platforms = [
        str(item).strip()
        for item in (progress.get("completed_platforms") or [])
        if str(item).strip()
    ] if isinstance(progress.get("completed_platforms"), list) else []
    failed_platforms = [
        str(item).strip()
        for item in (progress.get("failed_platforms") or [])
        if str(item).strip()
    ] if isinstance(progress.get("failed_platforms"), list) else []
    completed_platform_count = int(progress.get("completed_platform_count") or len(completed_platforms) or 0)
    current_platform = str(progress.get("current_platform") or "").strip()
    result_count = (
        int(progress.get("platform_count") or len(config.get("platforms") or []) or 0)
        if is_content_chain_task
        else int(progress.get("result_count") or signal_count or 0)
    )
    signal_ids = [str(item).strip() for item in (result_payload.get("signal_ids") or []) if str(item).strip()]

    if phase == "completed" and is_content_chain_task:
        content_payload = _growth_content_chain_payload(task, artifact)
        topic = str(content_payload.get("topic") or "Content chain").strip()
        platform_outputs = [
            item
            for item in (content_payload.get("platformOutputs") or [])
            if isinstance(item, dict)
        ]
        return {
            "cardId": f"growth-worker-progress:{task_id}",
            "type": "growth_content_chain",
            "status": "complete",
            "title": "Content chain ready",
            "subtitle": "Content Skill Graph",
            "description": (
                str(content_payload.get("summary") or "").strip()
                or f"Generated {content_payload.get('platformCount') or 0} platform-native draft(s) for {topic}."
            ),
            "payload": content_payload,
            "sections": [
                {
                    "id": f"growth-content-chain-summary:{task_id}",
                    "title": "Content chain",
                    "kind": "summary",
                    "items": [
                        {"label": "Topic", "value": topic},
                        {"label": "Platforms", "value": ", ".join(content_payload.get("platforms") or []) or "N/A"},
                        {"label": "Artifact", "value": str(content_payload.get("artifactName") or "N/A")},
                        {"label": "Markdown", "value": "Ready" if content_payload.get("markdownArtifact") else "N/A"},
                        {"label": "Skill", "value": str(content_payload.get("skillId") or "N/A")},
                    ],
                },
                *(
                    [
                        {
                            "id": f"growth-content-chain-outputs:{task_id}",
                            "title": "Platform outputs",
                            "kind": "summary",
                            "items": [
                                {
                                    "label": str(item.get("platform") or "Platform").replace("_", " ").title(),
                                    "value": " · ".join(
                                        part
                                        for part in [
                                            str(item.get("format") or "").strip(),
                                            str(item.get("title") or "").strip(),
                                        ]
                                        if part
                                    )
                                    or "Draft ready",
                                }
                                for item in platform_outputs
                            ],
                        }
                    ]
                    if platform_outputs
                    else []
                ),
            ],
            "actions": [],
        }

    if phase == "completed" and is_company_research_task:
        research_payload = _growth_company_research_payload(task, artifact)
        top_companies = [
            item
            for item in (research_payload.get("topCompanies") or [])
            if isinstance(item, dict)
        ]
        return {
            "cardId": f"growth-worker-progress:{task_id}",
            "type": "growth_research",
            "status": "complete",
            "title": "Research ready",
            "subtitle": "Signal · Research",
            "description": (
                str(research_payload.get("summary") or "").strip()
                or f"Researched {research_payload.get('rowCount') or 0} target companie(s)."
            ),
            "payload": research_payload,
            "sections": [
                {
                    "id": f"growth-research-summary:{task_id}",
                    "title": "Research summary",
                    "kind": "summary",
                    "items": [
                        {"label": "Query", "value": str(research_payload.get("query") or "N/A")},
                        {"label": "Companies", "value": str(research_payload.get("rowCount") or 0)},
                        {"label": "Artifact", "value": str(research_payload.get("artifactName") or "N/A")},
                        {"label": "Grid", "value": "Ready" if research_payload.get("gridArtifact") else "N/A"},
                        {"label": "HTML report", "value": "Ready" if research_payload.get("artifactPayload") else "N/A"},
                        {"label": "Skill", "value": str(research_payload.get("skillId") or "N/A")},
                    ],
                },
                *(
                    [
                        {
                            "id": f"growth-research-companies:{task_id}",
                            "title": "Top companies",
                            "kind": "summary",
                            "items": [
                                {
                                    "label": str(item.get("companyName") or "Company"),
                                    "value": " · ".join(
                                        part
                                        for part in [
                                            f"ICP {item.get('icpFitScore')}" if item.get("icpFitScore") is not None else "",
                                            str(item.get("fitReasoning") or "").strip(),
                                        ]
                                        if part
                                    )
                                    or "Research ready",
                                }
                                for item in top_companies
                            ],
                        }
                    ]
                    if top_companies
                    else []
                ),
            ],
            "actions": [],
        }

    if phase == "completed" and task.task_type == GrowthTaskType.ADHOC_RADAR_SEARCH.value:
        from app.services.growth_grid_artifacts import build_growth_signals_grid_artifact

        signal_highlights = _growth_signal_highlights(signal_models or [])
        no_results = signal_count <= 0
        grid_artifact = build_growth_signals_grid_artifact(
            signal_models or [],
            title=f"Demand Radar Signals - {platform_label}",
            identifier=f"growth-radar-signals-{task_id}",
        )
        return {
            "cardId": f"growth-worker-progress:{task_id}",
            "type": "growth_radar_results",
            "status": "complete",
            "title": "No signals found" if no_results else "Ad hoc radar results ready",
            "subtitle": "Demand Radar",
            "description": (
                (
                    f"No qualifying signals were found on {platform_label} for "
                    f"{', '.join(keywords) if keywords else 'your search brief'} in the {lookback_label} window."
                )
                if no_results
                else (
                    f"Captured {signal_count} signal(s) from {platform_label} for "
                    f"{', '.join(keywords) if keywords else 'your search brief'}."
                )
            ),
            "payload": {
                "taskId": task_id,
                "platform": str(task.platform or "").strip().lower(),
                "keywords": keywords,
                "lookbackWindow": lookback_window,
                "lookbackLabel": lookback_label,
                "phase": "completed",
                "signalCount": signal_count,
                "signalIds": signal_ids,
                "signalHighlights": signal_highlights,
                "gridArtifact": grid_artifact,
            },
            "sections": [
                {
                    "id": f"growth-radar-results-summary:{task_id}",
                    "title": "Result summary",
                    "kind": "summary",
                    "items": [
                        {"label": "Platform", "value": platform_label},
                        {"label": "Signals found", "value": str(signal_count)},
                        {"label": "Lookback", "value": lookback_label},
                        {"label": "Keywords", "value": ", ".join(keywords) if keywords else "N/A"},
                        *(
                            [{"label": "Outcome", "value": "No qualifying signals found"}]
                            if no_results
                            else []
                        ),
                    ],
                },
                *(
                    [
                        {
                            "id": f"growth-radar-results-highlights:{task_id}",
                            "title": "Top signals",
                            "kind": "summary",
                            "items": [
                                {
                                    "label": item["title"],
                                    "value": " · ".join(
                                        part
                                        for part in [
                                            item["source"],
                                            item["stage"],
                                            f"Urgency {item['urgencyLabel']}" if item.get("urgencyLabel") and item["urgencyLabel"] != "N/A" else "",
                                            ", ".join(item.get("painPoints") or []),
                                        ]
                                        if part
                                    ),
                                }
                                for item in signal_highlights
                            ],
                        }
                    ]
                    if signal_highlights
                    else []
                ),
            ],
            "actions": [],
        }

    if phase == "completed" and task.task_type == GrowthTaskType.EXPERIMENT_RUN.value:
        experiment_payload = _growth_experiment_payload(task, experiment)
        return {
            "cardId": f"growth-worker-progress:{task_id}",
            "type": "growth_experiment_summary",
            "status": "complete",
            "title": str(experiment_payload.get("experimentName") or "Experiment complete"),
            "subtitle": "Experiment Runner",
            "description": "Simulation completed and produced a summarized experiment readout.",
            "payload": experiment_payload,
            "sections": [
                {
                    "id": f"growth-experiment-summary:{task_id}",
                    "title": "Experiment summary",
                    "kind": "summary",
                    "items": [
                        {"label": "Conversion score", "value": _format_metric_value(experiment_payload.get("conversionScore"))},
                        {"label": "Open rate", "value": _format_metric_value(experiment_payload.get("openRate"), percentage=True)},
                        {"label": "Click rate", "value": _format_metric_value(experiment_payload.get("clickRate"), percentage=True)},
                        {"label": "Reply rate", "value": _format_metric_value(experiment_payload.get("replyRate"), percentage=True)},
                        {"label": "Best platform", "value": str(experiment_payload.get("topPlatform") or "N/A")},
                        {"label": "Best persona", "value": str(experiment_payload.get("topPersona") or "N/A")},
                    ],
                },
                *(
                    [
                        {
                            "id": f"growth-experiment-insights:{task_id}",
                            "title": "Top insights",
                            "kind": "summary",
                            "items": [
                                {"label": f"Insight {index + 1}", "value": value}
                                for index, value in enumerate(experiment_payload.get("insights") or [])
                            ],
                        }
                    ]
                    if experiment_payload.get("insights")
                    else []
                ),
            ],
            "actions": [],
        }

    card_status = "active"
    if phase in {"leased", "running", "partial_result", "synthesizing"}:
        card_status = "in_progress"
    elif phase in {"loading_skill_graph", "generating_content", "loading_skill", "discovering", "researching", "storing_artifact"}:
        card_status = "in_progress"
    elif phase == "completed":
        card_status = "complete"
    elif phase == "failed":
        card_status = "failed"

    worker_type = (
        "Content Skill Graph"
        if is_content_chain_task
        else "Research"
        if is_company_research_task
        else "Demand Radar"
    )
    card_title = (
        "Content chain generation dispatched"
        if is_content_chain_task
        else "Research dispatched"
        if is_company_research_task
        else "Ad hoc radar search dispatched"
    )
    content_topic = str(config.get("topic") or result_payload.get("topic") or "").strip()
    research_query = str(config.get("query") or result_payload.get("query") or "").strip()
    description = str(task.last_error or "").strip() if phase == "failed" else status_text
    if is_content_chain_task and phase != "failed" and content_topic and description:
        normalized_description = description.lower()
        if content_topic.lower() not in normalized_description:
            description = f"{description} for {content_topic}."
    elif is_company_research_task and phase != "failed" and research_query and description:
        normalized_description = description.lower()
        if research_query.lower()[:80] not in normalized_description:
            description = f"{description} for {research_query}."
    elif phase != "failed" and keywords and description:
        normalized_description = description.lower()
        if not any(keyword.lower() in normalized_description for keyword in keywords):
            description = f"{description} for {', '.join(keywords)}."

    pending_research_artifacts = (
        _growth_company_research_pending_artifacts(task, query=research_query, config=config)
        if is_company_research_task and phase != "failed"
        else {}
    )

    return {
        "cardId": f"growth-worker-progress:{task_id}",
        "type": "worker_dispatch_progress",
        "status": card_status,
        "title": card_title,
        "subtitle": "Growth worker",
        "description": description,
        "payload": {
            "workerType": worker_type,
            "taskId": task_id,
            "phase": phase,
            "statusText": status_text,
            "platform": str(task.platform or "").strip().lower(),
            "keywords": (
                [content_topic]
                if is_content_chain_task and content_topic
                else [research_query]
                if is_company_research_task and research_query
                else keywords
            ),
            "lookbackWindow": "" if is_content_chain_task or is_company_research_task else lookback_window,
            "lookbackLabel": lookback_label,
            "attemptCount": int(task.attempt_count or 0),
            "maxAttempts": int(task.max_attempts or 0),
            "resultCount": result_count if is_company_research_task else 0 if is_content_chain_task else result_count,
            "platformCount": result_count if is_content_chain_task else 0,
            "completedPlatformCount": completed_platform_count if is_content_chain_task else 0,
            "completedPlatforms": completed_platforms if is_content_chain_task else [],
            "failedPlatforms": failed_platforms if is_content_chain_task else [],
            "currentPlatform": current_platform if is_content_chain_task else "",
            "signalCount": signal_count,
            "output": str(task.last_error or "").strip() if phase == "failed" else "",
            **pending_research_artifacts,
        },
        "sections": [
            {
                "id": f"growth-worker-progress-summary:{task_id}",
                "title": "Worker status",
                "kind": "summary",
                "items": [
                    {"label": "Platform", "value": "Multi Platform" if is_content_chain_task else "Signal" if is_company_research_task else platform_label},
                    {"label": "Phase", "value": phase.replace("_", " ").title()},
                    *(
                        [
                            {"label": "Platforms requested", "value": str(result_count)},
                            *(
                                [{"label": "Platforms completed", "value": f"{completed_platform_count} / {result_count}"}]
                                if completed_platform_count or completed_platforms
                                else []
                            ),
                            *(
                                [{"label": "Current platform", "value": current_platform.replace("_", " ").title()}]
                                if current_platform
                                else []
                            ),
                        ]
                        if is_content_chain_task
                        else [
                            {"label": "Query", "value": _truncate_card_text(research_query, 100) or "N/A"},
                            {"label": "Companies seen", "value": str(result_count)},
                            {"label": "Grid", "value": "Queued" if phase != "failed" else "N/A"},
                            {"label": "HTML report", "value": "Queued" if phase != "failed" else "N/A"},
                        ]
                        if is_company_research_task
                        else [
                            {"label": "Lookback", "value": lookback_label},
                            {"label": "Results seen", "value": str(result_count)},
                        ]
                    ),
                    {"label": "Attempt", "value": f"{int(task.attempt_count or 0)} / {int(task.max_attempts or 0)}"},
                ],
            }
        ],
        "actions": [],
    }


class GrowthWorkerTaskCardResponse(BaseModel):
    success: bool
    task_id: str
    task_status: str
    card: Optional[Dict[str, Any]] = None


@router.post("/radar/search")
async def search_platform_direct(
    background_tasks: BackgroundTasks,
    request: PlatformSearchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Execute a direct keyword search on a specific platform.

    Unlike /radar/run which uses pre-defined topics, this endpoint allows
    ad-hoc searches with custom keywords. Useful for quick exploration.

    Supported platforms:
    - reddit: Search subreddits for keywords
    - web_search: Search people + companies from the web index
    - linkedin: Search LinkedIn posts/content (auth recommended)
    - twitter: Search Twitter/X (auth recommended)
    - hackernews: Search HN stories and comments
    - instagram: Search hashtags (auth required)
    - producthunt: Search products and discussions
    - substack: Search publications and notes

    The search runs in the background and results are stored as signals.
    """
    business_profile_id = _resolved_growth_business_profile_id(
        current_user,
        None,
        context="growth radar search",
    )

    async def run_search() -> None:
        await execute_platform_search_request(
            request=request,
            business_profile_id=business_profile_id,
            db=None,
        )

    background_tasks.add_task(run_search)

    return {
        "success": True,
        "message": f"Search started on {request.platform} for keywords: {', '.join(request.keywords)}",
        "platform": request.platform,
        "keywords": request.keywords,
        "use_auth": request.use_auth,
        "business_profile_id": str(business_profile_id) if business_profile_id else None,
    }


@router.get("/radar/context-status")
async def get_browser_context_status(
    platform: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Check if browser context (cookies) is available for platform searches.

    Returns information about what authenticated sessions are available
    from the stimulir-browser extension.
    """
    from app.models.browser_context import StoredBrowserContext
    from app.services.storage_state import filter_cookies_for_domains

    PLATFORM_DOMAINS = {
        'linkedin': ['.linkedin.com'],
        'twitter': ['.twitter.com', '.x.com'],
        'reddit': ['.reddit.com'],
        'hackernews': ['.ycombinator.com'],
        'instagram': ['.instagram.com'],
        'producthunt': ['.producthunt.com'],
        'substack': ['.substack.com'],
    }

    # Get stored context
    result = await db.execute(
        select(StoredBrowserContext)
        .order_by(StoredBrowserContext.updated_at.desc())
        .limit(1)
    )
    stored_ctx = result.scalar_one_or_none()

    if not stored_ctx or not stored_ctx.cookies:
        return {
            "success": True,
            "has_any_context": False,
            "platforms": {p: {"has_context": False, "cookie_count": 0} for p in PLATFORM_DOMAINS},
            "message": "No browser context stored. Install stimulir-browser extension and sync cookies."
        }

    platforms_to_check = [platform] if platform else list(PLATFORM_DOMAINS.keys())
    platform_status = {}

    for p in platforms_to_check:
        if p not in PLATFORM_DOMAINS:
            continue

        domains = PLATFORM_DOMAINS[p]
        filtered = filter_cookies_for_domains(stored_ctx.cookies, domains)
        platform_status[p] = {
            "has_context": len(filtered) > 0,
            "cookie_count": len(filtered),
            "domains": domains,
        }

    return {
        "success": True,
        "has_any_context": any(ps["has_context"] for ps in platform_status.values()),
        "platforms": platform_status,
        "last_updated": stored_ctx.updated_at,
    }


class CommunityDiscoveryRequest(BaseModel):
    """Request for browser-based community discovery."""
    platform: str = Field(
        ...,
        description="Platform to discover communities: reddit, linkedin, twitter, instagram, producthunt, substack, hackernews",
    )
    keywords: List[str] = Field(..., description="Keywords to search for communities")
    seed_communities: Optional[List[str]] = Field(None, description="Existing communities to find related ones")
    use_auth: bool = Field(True, description="Use authenticated browser context")
    max_results: int = Field(20, description="Maximum communities to return", ge=1, le=50)


class DiscoveredCommunity(BaseModel):
    """A discovered community/group/hashtag."""
    name: str
    platform: str
    url: Optional[str] = None
    description: Optional[str] = None
    member_count: Optional[int] = None
    relevance_score: Optional[float] = None
    discovery_method: str = "browser"  # "browser" or "graph"


@router.post("/radar/discover-communities")
async def discover_communities_browser(
    request: CommunityDiscoveryRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Discover communities/groups using the browser agent.

    This is an alternative to Map-of-Reddit that works for any platform.
    The browser agent will search the platform for relevant communities,
    groups, hashtags, or influencers based on the provided keywords.

    Supported platforms:
    - reddit: Discover subreddits (alternative to graph-based discovery)
    - linkedin: Discover LinkedIn groups, company pages, influencers
    - twitter: Discover hashtags, influential accounts, lists
    - instagram: Discover hashtags, influential accounts
    - producthunt: Discover Product Hunt topics, makers, and collections
    - substack: Discover newsletters/publications and writers
    - hackernews: Discover HN threads and recurring themes

    Results are returned immediately via WebSocket or can be polled.
    """
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

    valid_platforms = ['reddit', 'linkedin', 'twitter', 'instagram', 'producthunt', 'substack', 'hackernews']
    if request.platform not in valid_platforms:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid platform. Must be one of: {', '.join(valid_platforms)}"
        )

    # Build discovery prompt based on platform
    keywords_str = ', '.join(request.keywords)
    seeds_str = ', '.join(request.seed_communities) if request.seed_communities else 'none'

    prompts = {
        'reddit': f"""You are discovering Reddit communities (subreddits) for market research.

<task>
Find subreddits related to these keywords: {keywords_str}
{f"Starting from these seed subreddits: {seeds_str}" if request.seed_communities else ""}
</task>

<instructions>
1. Go to https://www.reddit.com/search/?q={request.keywords[0]}&type=sr
2. Look at the search results for subreddits
3. For each relevant subreddit, note:
   - Name (e.g., r/accounting)
   - Description/tagline
   - Member count
   - How relevant it is to the keywords (0-1 score)
4. Also check the sidebar of found subreddits for "Related Communities"
5. Return up to {request.max_results} most relevant subreddits
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "accounting", "url": "https://reddit.com/r/accounting", "description": "...", "member_count": 150000, "relevance_score": 0.9}},
  ...
]
</output_format>
""",
        'linkedin': f"""You are discovering LinkedIn communities for B2B market research.

<task>
Find LinkedIn groups, company pages, and influential people related to: {keywords_str}
</task>

<instructions>
1. Go to https://www.linkedin.com/search/results/groups/?keywords={request.keywords[0]}
2. Note relevant groups with their:
   - Name
   - Member count
   - Description
   - URL
3. Also search for company pages: https://www.linkedin.com/search/results/companies/?keywords={request.keywords[0]}
4. Note top companies in the space
5. Search for people/influencers: https://www.linkedin.com/search/results/people/?keywords={request.keywords[0]}
6. Note influential voices (high follower count, relevant content)
7. Return up to {request.max_results} most relevant communities/pages/people
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "Finance Automation Professionals", "type": "group", "url": "...", "description": "...", "member_count": 5000, "relevance_score": 0.85}},
  {{"name": "Xero", "type": "company", "url": "...", "description": "...", "follower_count": 100000, "relevance_score": 0.9}},
  {{"name": "John Doe", "type": "influencer", "url": "...", "title": "CFO at ...", "follower_count": 50000, "relevance_score": 0.8}},
  ...
]
</output_format>
""",
        'twitter': f"""You are discovering Twitter/X communities for market research.

<task>
Find Twitter hashtags, influential accounts, and lists related to: {keywords_str}
</task>

<instructions>
1. Go to https://twitter.com/search?q={request.keywords[0]}&src=typed_query&f=user
2. Note relevant accounts with:
   - Handle
   - Display name
   - Follower count
   - Bio/description
3. Search hashtags: https://twitter.com/search?q=%23{request.keywords[0]}&src=typed_query
4. Note trending/active hashtags
5. Look for Twitter Lists related to the topic
6. Return up to {request.max_results} most relevant accounts/hashtags
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "@financetwitter", "type": "account", "url": "...", "description": "...", "follower_count": 25000, "relevance_score": 0.85}},
  {{"name": "#FinanceAutomation", "type": "hashtag", "url": "...", "recent_tweets": 500, "relevance_score": 0.9}},
  ...
]
</output_format>
""",
        'instagram': f"""You are discovering Instagram hashtags and accounts for market research.

<task>
Find Instagram hashtags and influential accounts related to: {keywords_str}
</task>

<instructions>
1. Go to https://www.instagram.com/explore/tags/{request.keywords[0].replace(' ', '')}/
2. Note the hashtag's post count
3. Look at related hashtags suggested by Instagram
4. Find accounts that frequently post with these hashtags
5. Note influential accounts with:
   - Handle
   - Follower count
   - Bio
6. Return up to {request.max_results} most relevant hashtags/accounts
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "#fintech", "type": "hashtag", "url": "...", "post_count": 1000000, "relevance_score": 0.9}},
  {{"name": "@fintechinsider", "type": "account", "url": "...", "follower_count": 50000, "relevance_score": 0.85}},
  ...
]
</output_format>
""",
        'producthunt': f"""You are discovering Product Hunt communities for market research.

<task>
Find relevant Product Hunt topics, collections, makers, and active products related to: {keywords_str}
</task>

<instructions>
1. Go to https://www.producthunt.com/search?q={request.keywords[0]}
2. Identify relevant products and topic pages
3. Search related topic hubs on Product Hunt
4. Note makers/communities with strong engagement
5. Return up to {request.max_results} relevant items
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "AI for Accounting", "type": "topic", "url": "...", "description": "...", "follower_count": 12000, "relevance_score": 0.9}},
  {{"name": "Maker Community", "type": "community", "url": "...", "description": "...", "member_count": 3500, "relevance_score": 0.8}}
]
</output_format>
""",
        'substack': f"""You are discovering Substack communities for market research.

<task>
Find Substack publications, writers, and discussion threads related to: {keywords_str}
</task>

<instructions>
1. Go to https://substack.com/search/{request.keywords[0]}
2. Identify relevant publications and recurring authors
3. Open top publications and review recent posts/notes
4. Capture subscriber/follower signals where available
5. Return up to {request.max_results} relevant publications/voices
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "Finance Ops Weekly", "type": "publication", "url": "...", "description": "...", "subscriber_count": 25000, "relevance_score": 0.9}},
  {{"name": "Jane Writer", "type": "author", "url": "...", "description": "...", "follower_count": 8000, "relevance_score": 0.82}}
]
</output_format>
""",
        'hackernews': f"""You are discovering Hacker News communities for market research.

<task>
Find Hacker News threads, recurring topics, and influential posters related to: {keywords_str}
</task>

<instructions>
1. Go to https://news.ycombinator.com/
2. Search for relevant stories/comments using HN search
3. Identify recurring threads and keywords with high engagement
4. Capture top posters or linked communities where relevant
5. Return up to {request.max_results} relevant items
</instructions>

<output_format>
Return JSON array:
[
  {{"name": "Ask HN: Accounting automation tools", "type": "thread", "url": "...", "description": "...", "score": 450, "relevance_score": 0.88}},
  {{"name": "HN Fintech Builders", "type": "community", "url": "...", "description": "...", "member_count": 1200, "relevance_score": 0.74}}
]
</output_format>
"""
    }

    prompt = prompts.get(request.platform, prompts['reddit'])

    # Execute discovery
    result = await execute_growth_browser_task(
        prompt=prompt,
        task_name=f"discover_{request.platform}_communities",
        platform=request.platform,
        use_auth=request.use_auth,
    )

    parsed = parse_browser_result(result)

    if "error" in parsed:
        return {
            "success": False,
            "error": parsed.get("error"),
            "message": parsed.get("message", "Discovery failed"),
            "platform": request.platform,
            "communities": [],
        }

    # Extract communities from result
    communities = []
    if isinstance(parsed, list):
        communities = parsed
    elif isinstance(parsed, dict):
        for key in ["communities", "results", "groups", "accounts", "hashtags", "publications", "threads", "topics"]:
            if key in parsed and isinstance(parsed[key], list):
                communities = parsed[key]
                break

    # Normalize and return
    normalized = []
    for c in communities[:request.max_results]:
        normalized.append({
            "name": c.get("name", ""),
            "platform": request.platform,
            "url": c.get("url"),
            "description": c.get("description"),
            "member_count": c.get("member_count") or c.get("follower_count") or c.get("post_count") or c.get("subscriber_count") or c.get("score"),
            "relevance_score": c.get("relevance_score"),
            "type": c.get("type", "community"),
            "discovery_method": "browser",
        })

    return {
        "success": True,
        "platform": request.platform,
        "keywords": request.keywords,
        "communities": normalized,
        "count": len(normalized),
    }


@router.get("/signals", response_model=List[SignalResponse])
async def list_signals(
    project_id: Optional[UUID] = Query(None, description="Filter by project"),
    topic_id: Optional[UUID] = None,
    source: Optional[str] = None,
    stage: Optional[str] = None,
    dismissed: Optional[bool] = False,
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List demand signals with filters, including insight status."""
    business_profile_id = _scoped_business_profile_id(current_user)
    # Query signals with insight info via left join
    query = (
        select(DemandSignal, GrowthInsight.id.label("insight_id"))
        .outerjoin(GrowthInsight, DemandSignal.id == GrowthInsight.signal_id)
    )

    conditions = [DemandSignal.business_profile_id == business_profile_id]
    if project_id:
        conditions.append(DemandSignal.project_id == project_id)
    if topic_id:
        conditions.append(DemandSignal.topic_id == topic_id)
    if source:
        conditions.append(DemandSignal.source == source)
    if stage:
        conditions.append(DemandSignal.stage == stage)
    if dismissed is not None:
        conditions.append(DemandSignal.dismissed == dismissed)

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(DemandSignal.created_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    rows = result.all()

    # Convert to response with has_insight flag
    signals = []
    for row in rows:
        signal = row[0]  # DemandSignal object
        insight_id = row[1]  # insight_id or None

        # Convert to dict and add insight info
        signal_dict = {
            "id": signal.id,
            "project_id": signal.project_id,
            "topic_id": signal.topic_id,
            "source": signal.source,
            "source_url": signal.source_url,
            "source_id": signal.source_id,
            "title": signal.title,
            "content": signal.content,
            "author": signal.author,
            "author_profile_url": signal.author_profile_url,
            "author_title": signal.author_title,
            "author_company": signal.author_company,
            "author_bio": signal.author_bio,
            "author_data": signal.author_data,
            "comments": signal.comments or [],
            "score": signal.score,
            "num_comments": signal.num_comments,
            "posted_ago": signal.posted_ago,
            "pain_points": signal.pain_points or [],
            "buying_triggers": signal.buying_triggers or [],
            "sentiment": signal.sentiment,
            "urgency_score": signal.urgency_score,
            "stage": signal.stage,
            "dismissed": signal.dismissed,
            "lead_id": signal.lead_id,
            "captured_at": signal.captured_at,
            "created_at": signal.created_at,
            "has_insight": insight_id is not None,
            "insight_id": insight_id,
        }
        signals.append(signal_dict)

    return signals


@router.get("/signals/{signal_id}", response_model=SignalResponse)
async def get_signal(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a single signal by ID with insight status."""
    business_profile_id = _scoped_business_profile_id(current_user)
    # Query signal with insight info via left join
    query = (
        select(DemandSignal, GrowthInsight.id.label("insight_id"))
        .outerjoin(GrowthInsight, DemandSignal.id == GrowthInsight.signal_id)
        .where(
            and_(
                DemandSignal.id == signal_id,
                DemandSignal.business_profile_id == business_profile_id,
            )
        )
    )
    result = await db.execute(query)
    row = result.one_or_none()

    if not row:
        raise HTTPException(status_code=404, detail="Signal not found")

    signal = row[0]
    insight_id = row[1]

    # Convert to dict and add insight info
    return {
        "id": signal.id,
        "project_id": signal.project_id,
        "topic_id": signal.topic_id,
        "source": signal.source,
        "source_url": signal.source_url,
        "source_id": signal.source_id,
        "title": signal.title,
        "content": signal.content,
        "author": signal.author,
        "author_profile_url": signal.author_profile_url,
        "author_title": signal.author_title,
        "author_company": signal.author_company,
        "author_bio": signal.author_bio,
        "author_data": signal.author_data,
        "comments": signal.comments or [],
        "score": signal.score,
        "num_comments": signal.num_comments,
        "posted_ago": signal.posted_ago,
        "pain_points": signal.pain_points or [],
        "buying_triggers": signal.buying_triggers or [],
        "sentiment": signal.sentiment,
        "urgency_score": signal.urgency_score,
        "stage": signal.stage,
        "dismissed": signal.dismissed,
        "lead_id": signal.lead_id,
        "captured_at": signal.captured_at,
        "created_at": signal.created_at,
        "has_insight": insight_id is not None,
        "insight_id": insight_id,
    }


@router.post("/signals", response_model=SignalResponse)
async def create_signal(
    signal: SignalCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a manual demand signal."""
    db_signal = DemandSignal(**signal.model_dump())
    db_signal.captured_at = datetime.utcnow()
    db.add(db_signal)
    await db.commit()
    await db.refresh(db_signal)
    return db_signal


@router.put("/signals/{signal_id}", response_model=SignalResponse)
async def update_signal(
    signal_id: UUID,
    signal: SignalUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update editable signal fields."""
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    db_signal = result.scalar_one_or_none()
    if not db_signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    payload = signal.model_dump(exclude_unset=True)

    if "source" in payload and payload["source"] is not None:
        normalized_source = str(payload["source"]).strip().lower().replace("-", "_").replace(" ", "_")
        source_aliases = {
            "twitter": "twitter_x",
            "x": "twitter_x",
            "hn": "hackernews",
            "product_hunt": "producthunt",
        }
        normalized_source = source_aliases.get(normalized_source, normalized_source)
        valid_sources = {item.value for item in SignalSource}
        if normalized_source not in valid_sources:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid source '{payload['source']}'. Allowed: {', '.join(sorted(valid_sources))}",
            )
        db_signal.source = normalized_source

    if "stage" in payload and payload["stage"] is not None:
        normalized_stage = str(payload["stage"]).strip().lower()
        if normalized_stage == "signals":
            normalized_stage = PipelineStage.SIGNAL.value
        # Signal stage transitions should use qualify/unqualify endpoints.
        if normalized_stage not in {PipelineStage.SIGNAL.value}:
            raise HTTPException(
                status_code=422,
                detail="Signal stage can only be set to 'signal' via this endpoint. Use qualify/unqualify actions for pipeline transitions.",
            )
        db_signal.stage = normalized_stage

    for key in ("title", "content", "source_url", "author"):
        if key in payload:
            value = payload[key]
            if value is None:
                setattr(db_signal, key, None)
            else:
                trimmed = str(value).strip()
                setattr(db_signal, key, trimmed or None)

    if "pain_points" in payload and payload["pain_points"] is not None:
        db_signal.pain_points = [str(item).strip() for item in payload["pain_points"] if str(item).strip()]
    if "buying_triggers" in payload and payload["buying_triggers"] is not None:
        db_signal.buying_triggers = [str(item).strip() for item in payload["buying_triggers"] if str(item).strip()]

    db_signal.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_signal)

    return await get_signal(signal_id=signal_id, db=db, current_user=current_user)


@router.post("/signals/{signal_id}/qualify", response_model=LeadResponse)
async def qualify_signal(
    signal_id: UUID,
    lead_data: LeadCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Qualify a signal into a lead."""
    try:
        business_profile_id = _scoped_business_profile_id(current_user)
        result = await db.execute(
            select(DemandSignal).where(
                and_(
                    DemandSignal.id == signal_id,
                    DemandSignal.business_profile_id == business_profile_id,
                )
            )
        )
        signal = result.scalar_one_or_none()
        if not signal:
            raise HTTPException(status_code=404, detail="Signal not found")

        # Create lead - map frontend field names to model field names
        lead_dict = lead_data.model_dump(exclude={'company_url', 'title'})
        lead_dict['company_domain'] = lead_data.company_url or lead_data.company_domain
        lead_dict['job_title'] = lead_data.title or lead_data.job_title

        # Auto-populate from signal's author profile data if not provided
        if not lead_dict.get('name') and signal.author:
            lead_dict['name'] = signal.author
        if not lead_dict.get('job_title') and signal.author_title:
            lead_dict['job_title'] = signal.author_title
        if not lead_dict.get('company_name') and signal.author_company:
            lead_dict['company_name'] = signal.author_company

        # Extract LinkedIn URL from signal if available
        if not lead_dict.get('linkedin_url') and signal.author_profile_url:
            lead_dict['linkedin_url'] = signal.author_profile_url

        # Store signal's author data in enrichment_data for reference
        enrichment_data = lead_dict.get('enrichment_data') or {}
        enrichment_data['source_signal'] = {
            'id': str(signal.id),
            'platform': signal.source,
            'source_url': signal.source_url,
            'author': signal.author,
            'author_profile_url': signal.author_profile_url,
            'author_title': signal.author_title,
            'author_company': signal.author_company,
            'author_bio': signal.author_bio,
            'author_data': signal.author_data,
        }
        lead_dict['enrichment_data'] = enrichment_data

        await _get_scoped_icp(
            db,
            icp_id=lead_dict.get("icp_id"),
            business_profile_id=business_profile_id,
        )

        db_lead = GrowthLead(**lead_dict, business_profile_id=business_profile_id)
        db.add(db_lead)
        await db.flush()

        # Update signal
        signal.stage = PipelineStage.QUALIFIED.value
        signal.lead_id = db_lead.id

        await db.commit()
        await db.refresh(db_lead)

        return build_lead_response(db_lead)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error qualifying signal {signal_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to qualify signal: {str(e)}")


@router.post("/signals/{signal_id}/dismiss")
async def dismiss_signal(
    signal_id: UUID,
    reason: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Dismiss a signal."""
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    signal = result.scalar_one_or_none()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    signal.dismissed = True
    signal.dismissed_reason = reason
    await db.commit()
    return {"success": True}


@router.post("/signals/{signal_id}/unqualify")
async def unqualify_signal(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Unqualify a signal - revert it from qualified back to signal stage.
    Optionally deletes the associated lead.
    """
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    signal = result.scalar_one_or_none()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    if signal.stage != PipelineStage.QUALIFIED.value:
        raise HTTPException(status_code=400, detail="Signal is not qualified")

    # Delete the associated lead if exists
    lead_id = signal.lead_id
    if lead_id:
        lead_result = await db.execute(select(GrowthLead).where(GrowthLead.id == lead_id))
        lead = lead_result.scalar_one_or_none()
        if lead:
            await db.delete(lead)

    # Revert signal to signal stage
    signal.stage = PipelineStage.SIGNAL.value
    signal.lead_id = None

    await db.commit()
    return {"success": True, "message": "Signal unqualified and lead removed"}


@router.post("/leads/{lead_id}/unqualify")
async def unqualify_lead(
    lead_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Unqualify a lead - delete the lead and revert associated signal to signal stage.
    """
    # Find the lead
    business_profile_id = _scoped_business_profile_id(current_user)
    lead_result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    lead = lead_result.scalar_one_or_none()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    # Find and update associated signal
    signal_result = await db.execute(
        select(DemandSignal).where(
            and_(
                DemandSignal.lead_id == lead_id,
                DemandSignal.business_profile_id == business_profile_id,
            )
        )
    )
    signal = signal_result.scalar_one_or_none()
    if signal:
        signal.stage = PipelineStage.SIGNAL.value
        signal.lead_id = None

    # Delete the lead
    await db.delete(lead)
    await db.commit()

    return {"success": True, "message": "Lead deleted and signal reverted"}


@router.delete("/signals/{signal_id}")
async def delete_signal(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete a single signal and its related data (analysis tasks, insights)."""
    from sqlalchemy import delete as sql_delete

    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    signal = result.scalar_one_or_none()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    # Delete in correct order due to foreign key constraints:
    # 1. Analysis tasks (have insight_id FK to insights, signal_id FK to signals)
    await db.execute(
        sql_delete(GrowthAnalysisTask).where(
            and_(
                GrowthAnalysisTask.business_profile_id == business_profile_id,
                GrowthAnalysisTask.signal_id == signal_id,
            )
        )
    )

    # 2. Insights (have signal_id FK to signals)
    await db.execute(
        sql_delete(GrowthInsight).where(
            and_(
                GrowthInsight.business_profile_id == business_profile_id,
                GrowthInsight.signal_id == signal_id,
            )
        )
    )

    # 3. Now delete the signal
    await db.delete(signal)
    await db.commit()
    return {"success": True, "deleted_id": str(signal_id)}


@router.delete("/signals")
async def delete_all_signals(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete all demand signals and related data. Use with caution."""
    from sqlalchemy import delete as sql_delete

    business_profile_id = _scoped_business_profile_id(current_user)
    # Delete in correct order due to foreign key constraints:
    # 1. Analysis tasks first (reference insights and signals)
    await db.execute(
        sql_delete(GrowthAnalysisTask).where(
            GrowthAnalysisTask.business_profile_id == business_profile_id
        )
    )

    # 2. Insights (reference signals)
    await db.execute(
        sql_delete(GrowthInsight).where(
            GrowthInsight.business_profile_id == business_profile_id
        )
    )

    # 3. Signals
    result = await db.execute(
        sql_delete(DemandSignal).where(
            DemandSignal.business_profile_id == business_profile_id
        )
    )
    await db.commit()
    return {"success": True, "deleted_count": result.rowcount}


@router.delete("/cleanup/logs")
async def cleanup_growth_logs(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Clear all growth engine agent logs, debug traces, and worker tasks."""
    from sqlalchemy import delete as sql_delete
    from app.models.agent_trace import AgentChat, AgentDebugLog

    business_profile_id = _scoped_business_profile_id(current_user)
    deleted = {}

    scoped_chat_ids_subquery = select(AgentChat.id).where(
        AgentChat.business_profile_id == business_profile_id
    )

    # Delete agent debug logs for scoped chats
    result = await db.execute(
        sql_delete(AgentDebugLog).where(AgentDebugLog.chat_id.in_(scoped_chat_ids_subquery))
    )
    deleted["agent_debug_logs"] = result.rowcount

    # Delete scoped agent chats (growth-related)
    result = await db.execute(
        sql_delete(AgentChat).where(
            and_(
                AgentChat.business_profile_id == business_profile_id,
                AgentChat.context_type == "growth_radar",
            )
        )
    )
    deleted["agent_chats"] = result.rowcount

    # Clear completed/failed worker tasks
    result = await db.execute(
        sql_delete(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.status.in_(["completed", "failed", "cancelled"]),
            )
        )
    )
    deleted["worker_tasks"] = result.rowcount

    await db.commit()
    return {"success": True, "deleted": deleted}


@router.delete("/cleanup/all")
async def cleanup_all_growth_data(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Nuclear option: Clear all signals, logs, and worker tasks. Use with extreme caution."""
    from sqlalchemy import delete as sql_delete
    from app.models.agent_trace import AgentChat, AgentDebugLog

    business_profile_id = _scoped_business_profile_id(current_user)
    deleted = {}

    # Delete all signals
    result = await db.execute(
        sql_delete(DemandSignal).where(
            DemandSignal.business_profile_id == business_profile_id
        )
    )
    deleted["signals"] = result.rowcount

    scoped_chat_ids_subquery = select(AgentChat.id).where(
        AgentChat.business_profile_id == business_profile_id
    )

    # Delete all scoped agent debug logs
    result = await db.execute(
        sql_delete(AgentDebugLog).where(AgentDebugLog.chat_id.in_(scoped_chat_ids_subquery))
    )
    deleted["agent_debug_logs"] = result.rowcount

    # Delete scoped growth-related agent chats
    result = await db.execute(
        sql_delete(AgentChat).where(
            and_(
                AgentChat.business_profile_id == business_profile_id,
                AgentChat.context_type == "growth_radar",
            )
        )
    )
    deleted["agent_chats"] = result.rowcount

    # Delete all worker tasks
    result = await db.execute(
        sql_delete(GrowthWorkerTask).where(
            GrowthWorkerTask.business_profile_id == business_profile_id
        )
    )
    deleted["worker_tasks"] = result.rowcount

    await db.commit()
    return {"success": True, "deleted": deleted}


@router.post("/signals/{signal_id}/fetch-content")
async def fetch_signal_content(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Fetch full content for a signal on-demand.

    Uses the browser agent to navigate to the signal's source URL and extract:
    - Full post/thread content
    - Top comments/replies
    - Author details
    - Engagement metrics

    This is called when user clicks "Load Content" in the signal detail modal.
    """
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

    # Get the signal
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    signal = result.scalar_one_or_none()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    # Need source_url or source_id to fetch content
    if not signal.source_url and not signal.source_id:
        raise HTTPException(
            status_code=400,
            detail="Signal has no source URL or ID to fetch content from"
        )

    # Build the URL if we only have source_id
    source_url = signal.source_url
    if not source_url and signal.source_id:
        if signal.source == "reddit":
            # Strip t3_ prefix if present (Reddit fullname format)
            post_id = signal.source_id.replace('t3_', '')
            source_url = f"https://www.reddit.com/comments/{post_id}"
        elif signal.source == "hackernews":
            source_url = f"https://news.ycombinator.com/item?id={signal.source_id}"

    if not source_url:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot construct URL for source: {signal.source}"
        )

    # Build prompt based on source platform
    if signal.source == "reddit":
        prompt = f"""QUICK TASK - Extract Reddit post content:

1. Navigate to: {source_url}

2. Extract from the post:
   - The full post content/body text
   - The author's username
   - The subreddit name
   - Post score (upvotes)
   - Number of comments
   - The top 3-5 most upvoted comments (author and text)

3. Return this JSON:
{{
  "content": "FULL_POST_BODY_TEXT",
  "author": "AUTHOR_USERNAME",
  "subreddit": "SUBREDDIT_NAME",
  "score": 123,
  "num_comments": 45,
  "top_comments": [
    {{"author": "commenter1", "text": "comment text...", "score": 50}},
    {{"author": "commenter2", "text": "comment text...", "score": 30}}
  ]
}}

Return ONLY the JSON object."""

    elif signal.source == "hackernews":
        prompt = f"""QUICK TASK - Extract Hacker News post content:

1. Navigate to: {source_url}

2. Extract from the post:
   - The post title
   - The post URL (if link) or text content (if Ask/Show HN)
   - The author's username
   - Points (score)
   - Number of comments
   - The top 3-5 comments (author and text)

3. Return this JSON:
{{
  "title": "POST_TITLE",
  "content": "POST_CONTENT_OR_LINKED_URL",
  "author": "AUTHOR_USERNAME",
  "score": 123,
  "num_comments": 45,
  "top_comments": [
    {{"author": "commenter1", "text": "comment text..."}},
    {{"author": "commenter2", "text": "comment text..."}}
  ]
}}

Return ONLY the JSON object."""

    else:
        prompt = f"""QUICK TASK - Extract post content:

1. Navigate to: {source_url}

2. Extract:
   - The main content/body text
   - The author (if visible)
   - Any engagement metrics (likes, comments, shares)
   - Top comments if available

3. Return a JSON object with the extracted data.

Return ONLY the JSON object."""

    # Execute browser task
    logger.info(f"Fetching content for signal {signal_id} from {source_url}")

    browser_result = await execute_growth_browser_task(
        prompt=prompt,
        task_name=f"fetch_content_{signal.source}_{signal_id}",
        platform=signal.source,
        use_auth=False,
    )

    parsed = parse_browser_result(browser_result)

    if "error" in parsed:
        logger.error(f"Failed to fetch content for signal {signal_id}: {parsed.get('error')}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch content: {parsed.get('error')}"
        )

    # Update the signal with fetched content
    if isinstance(parsed, dict):
        if parsed.get("content"):
            signal.content = parsed["content"]
        if parsed.get("author") and not signal.author:
            signal.author = parsed["author"]

        # Store top comments in content
        if parsed.get("top_comments"):
            comments_text = "\n\n--- Top Comments ---\n"
            for comment in parsed["top_comments"][:5]:
                comments_text += f"\n@{comment.get('author', 'anon')}: {comment.get('text', '')}\n"
            if signal.content:
                signal.content += comments_text
            else:
                signal.content = comments_text

        await db.commit()
        await db.refresh(signal)

    return {
        "success": True,
        "signal_id": str(signal_id),
        "content": signal.content,
        "author": signal.author,
        "fetched_data": parsed if isinstance(parsed, dict) else {"raw": str(parsed)},
    }


@router.post("/signals/{signal_id}/auto-convert")
async def auto_convert_signal_to_lead(
    signal_id: UUID,
    background_tasks: BackgroundTasks,
    use_browser: bool = Query(True, description="Use browser agent for LinkedIn enrichment"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Auto-convert a signal to an enriched lead.

    This will:
    1. Extract author information from the signal
    2. Search LinkedIn for the author's profile (using browser agent)
    3. Create a lead with enrichment data
    4. Score against ICPs

    The conversion runs in the background. Poll the signal to check if lead_id is set.
    """
    from app.services.signal_to_lead import auto_convert_signal_to_lead as convert_signal

    # Verify signal exists
    result = await db.execute(select(DemandSignal).where(DemandSignal.id == signal_id))
    signal = result.scalar_one_or_none()
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    if signal.lead_id:
        raise HTTPException(
            status_code=400,
            detail=f"Signal already converted to lead {signal.lead_id}"
        )

    if not signal.author and not signal.author_profile_url:
        raise HTTPException(
            status_code=400,
            detail="Signal has no author information for conversion"
        )

    # Run conversion in background
    background_tasks.add_task(convert_signal, signal_id, use_browser)

    return {
        "success": True,
        "message": "Signal conversion started",
        "signal_id": str(signal_id),
    }


@router.post("/signals/batch-convert")
async def batch_convert_signals_to_leads(
    background_tasks: BackgroundTasks,
    min_urgency_score: float = Query(0.7, ge=0, le=1, description="Minimum urgency score"),
    limit: int = Query(10, ge=1, le=50, description="Maximum signals to convert"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Batch convert high-intent signals to leads.

    Finds signals with:
    - High urgency score (>= min_urgency_score)
    - Author information available
    - Not yet converted to leads

    Each signal is processed: LinkedIn lookup -> Lead creation -> ICP scoring
    """
    from app.services.signal_to_lead import batch_convert_signals

    background_tasks.add_task(batch_convert_signals, min_urgency_score, limit)

    return {
        "success": True,
        "message": f"Batch conversion started for signals with urgency >= {min_urgency_score}",
        "limit": limit,
    }


# =============================================================================
# MAP OF LINKEDIN - Community Discovery for Demand Radar
# =============================================================================

class LinkedInCommunityDiscoveryRequest(BaseModel):
    """Request for LinkedIn community/group discovery."""
    keywords: List[str] = Field(..., description="Keywords to find related LinkedIn communities")
    seed_companies: Optional[List[str]] = Field(None, description="Seed company names to find related communities")
    seed_groups: Optional[List[str]] = Field(None, description="Seed LinkedIn group names")
    industry_filter: Optional[str] = Field(None, description="Filter by industry")
    max_results: int = Field(25, ge=1, le=100, description="Maximum results per category")


class LinkedInCommunity(BaseModel):
    """A discovered LinkedIn community/group/company."""
    name: str
    type: str  # "group", "company", "influencer", "hashtag"
    url: Optional[str] = None
    description: Optional[str] = None
    member_count: Optional[int] = None
    follower_count: Optional[int] = None
    relevance_score: Optional[float] = None
    industry: Optional[str] = None


@router.post("/radar/linkedin-discover")
async def discover_linkedin_communities(
    request: LinkedInCommunityDiscoveryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Map of LinkedIn - Discover LinkedIn communities for Demand Radar.

    Unlike Map of Reddit (which uses a pre-computed graph), Map of LinkedIn
    uses the browser agent to actively discover:
    - LinkedIn Groups related to keywords
    - Companies in the space
    - Influential people/thought leaders
    - Popular hashtags

    Results can be used to configure topic monitoring for LinkedIn signals.
    """
    from app.services.growth_worker import execute_growth_browser_task, parse_browser_result

    keywords_str = ', '.join(request.keywords)
    ', '.join(request.seed_companies or []) if request.seed_companies else 'none'

    # Build comprehensive LinkedIn discovery prompt
    prompt = f"""You are mapping the LinkedIn ecosystem for B2B market research.

<task>
Find LinkedIn groups related to: {keywords_str}
</task>

<instructions>
1. Go to https://www.linkedin.com/search/results/groups/?keywords={request.keywords[0].replace(' ', '%20')}
2. Extract up to {request.max_results} groups you can see on the page
3. For each group, note: name, URL, member count
4. Return the results as JSON immediately - do NOT navigate to multiple pages

IMPORTANT: Complete this task quickly. Just extract what's visible on the first page.
</instructions>

<output_format>
Return ONLY valid JSON (no markdown, no explanation):
{{
  "groups": [
    {{"name": "Group Name", "url": "https://linkedin.com/groups/...", "members": 15000}},
    {{"name": "Another Group", "url": "https://linkedin.com/groups/...", "members": 8000}}
  ]
}}
</output_format>
"""

    try:
        result = await execute_growth_browser_task(
            prompt=prompt,
            task_name="map_of_linkedin_discovery",
            platform="linkedin",
            use_auth=True,  # LinkedIn discovery works best with auth
        )

        parsed = parse_browser_result(result)

        if "error" in parsed:
            return {
                "success": False,
                "error": parsed.get("error"),
                "message": "LinkedIn discovery failed. Ensure browser agent is running and LinkedIn cookies are synced.",
            }

        # Normalize results
        communities = []

        # Process groups
        for group in parsed.get("groups", []):
            communities.append({
                "name": group.get("name", ""),
                "type": "group",
                "url": group.get("url"),
                "description": group.get("description"),
                "member_count": group.get("members"),
                "relevance_score": group.get("relevance"),
            })

        # Process companies
        for company in parsed.get("companies", []):
            communities.append({
                "name": company.get("name", ""),
                "type": "company",
                "url": company.get("url"),
                "description": company.get("industry"),
                "follower_count": company.get("followers"),
                "industry": company.get("industry"),
                "relevance_score": company.get("relevance"),
            })

        # Process influencers
        for influencer in parsed.get("influencers", []):
            communities.append({
                "name": influencer.get("name", ""),
                "type": "influencer",
                "url": influencer.get("url"),
                "description": f"{influencer.get('title', '')} at {influencer.get('company', '')}",
                "follower_count": influencer.get("followers"),
                "relevance_score": influencer.get("relevance"),
            })

        # Process hashtags
        for hashtag in parsed.get("hashtags", []):
            communities.append({
                "name": hashtag.get("tag", ""),
                "type": "hashtag",
                "member_count": hashtag.get("post_count"),
                "relevance_score": hashtag.get("relevance"),
            })

        return {
            "success": True,
            "keywords": request.keywords,
            "communities": communities,
            "count": len(communities),
            "breakdown": {
                "groups": len(parsed.get("groups", [])),
                "companies": len(parsed.get("companies", [])),
                "influencers": len(parsed.get("influencers", [])),
                "hashtags": len(parsed.get("hashtags", [])),
            },
        }

    except Exception as e:
        logger.error(f"LinkedIn discovery failed: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"LinkedIn discovery failed: {str(e)}"
        )


@router.get("/radar/linkedin-graph-status")
async def get_linkedin_graph_status(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Check status of LinkedIn community mapping.

    Unlike Reddit (which has a static graph), LinkedIn mapping is dynamic
    and requires browser agent + authentication.
    """
    from app.models.browser_context import StoredBrowserContext
    from app.services.storage_state import filter_cookies_for_domains

    # Check if we have LinkedIn cookies
    result = await db.execute(
        select(StoredBrowserContext)
        .order_by(StoredBrowserContext.updated_at.desc())
        .limit(1)
    )
    stored_ctx = result.scalar_one_or_none()

    has_linkedin_auth = False
    cookie_count = 0

    if stored_ctx and stored_ctx.cookies:
        linkedin_cookies = filter_cookies_for_domains(
            stored_ctx.cookies,
            ['.linkedin.com']
        )
        has_linkedin_auth = len(linkedin_cookies) > 0
        cookie_count = len(linkedin_cookies)

    return {
        "success": True,
        "platform": "linkedin",
        "discovery_method": "browser_agent",
        "has_auth": has_linkedin_auth,
        "cookie_count": cookie_count,
        "status": "ready" if has_linkedin_auth else "needs_auth",
        "message": (
            "LinkedIn discovery ready. Browser agent will search for communities."
            if has_linkedin_auth else
            "LinkedIn authentication needed. Login to LinkedIn in browser and sync cookies via stimulir-browser extension."
        ),
        "capabilities": [
            "Discover LinkedIn Groups by keyword",
            "Find companies in target market",
            "Identify thought leaders/influencers",
            "Map popular hashtags",
        ] if has_linkedin_auth else [],
    }


# =============================================================================
# ICP & LEAD ENDPOINTS
# =============================================================================

@router.get("/icps", response_model=List[ICPResponse])
async def list_icps(
    active_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all ICPs."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthICP).where(GrowthICP.business_profile_id == business_profile_id)
    if active_only:
        query = query.where(GrowthICP.is_active)
    query = query.order_by(desc(GrowthICP.created_at))
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/icps", response_model=ICPResponse)
async def create_icp(
    icp: ICPCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new ICP."""
    business_profile_id = _scoped_business_profile_id(current_user)
    db_icp = GrowthICP(
        **icp.model_dump(),
        business_profile_id=business_profile_id,
    )
    db.add(db_icp)
    await db.commit()
    await db.refresh(db_icp)
    return db_icp


@router.put("/icps/{icp_id}", response_model=ICPResponse)
async def update_icp(
    icp_id: UUID,
    icp: ICPUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update an ICP."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthICP).where(
            and_(
                GrowthICP.id == icp_id,
                GrowthICP.business_profile_id == business_profile_id,
            )
        )
    )
    db_icp = result.scalar_one_or_none()
    if not db_icp:
        raise HTTPException(status_code=404, detail="ICP not found")

    for field, value in icp.model_dump(exclude_unset=True).items():
        setattr(db_icp, field, value)

    db_icp.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_icp)
    return db_icp


@router.post("/icps/generate", response_model=ICPResponse)
async def generate_icp(
    request: ICPGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Generate an ICP using AI based on a description.

    The AI will suggest:
    - ICP Name
    - Industries
    - Company Sizes
    - Job Titles
    - Regions
    - Pain Points (as trigger signals)
    - Tech Stack
    """
    from app.services.growth_llm import get_growth_llm

    llm_client = get_growth_llm()
    if not llm_client.api_key:
        raise HTTPException(status_code=503, detail="LLM service not configured")

    # Build the prompt for ICP generation
    prompt = f"""Generate an Ideal Customer Profile (ICP) based on the following description:

**Customer Description:**
{request.description}

**Product/Service Context:**
{request.product_context or 'Not specified'}

**Industry Focus:**
{request.industry_focus or 'Open to suggestions'}

Based on this, create a detailed ICP with the following fields:
- name: A concise name for this ICP (e.g., "Mid-Market SaaS CFO", "Enterprise Finance Leader")
- description: A 2-3 sentence description of this ideal customer
- industries: List of 3-5 relevant industries
- company_sizes: List of company size ranges (e.g., "51-200", "201-500", "501-1000", "1000+")
- titles: List of 5-8 job titles that match this ICP
- regions: List of geographic regions (e.g., "US", "Europe", "APAC")
- tech_stack: List of 3-5 technologies they likely use
- trigger_signals: List of 3-5 pain points or buying signals

Return as JSON with this exact structure:
{{
  "name": "string",
  "description": "string",
  "industries": ["string"],
  "company_sizes": ["string"],
  "titles": ["string"],
  "regions": ["string"],
  "tech_stack": ["string"],
  "trigger_signals": ["string"]
}}"""

    try:
        result = await llm_client.generate(
            prompt=prompt,
            system_prompt="You are an expert B2B sales strategist who creates detailed Ideal Customer Profiles. Always respond with valid JSON.",
            temperature=0.7,
            max_tokens=2048,
            response_format="json",
        )

        if not result.get("success"):
            raise HTTPException(status_code=500, detail=f"LLM generation failed: {result.get('error')}")

        icp_data = result.get("content", {})

        # Create the ICP in the database
        business_profile_id = _scoped_business_profile_id(current_user)
        db_icp = GrowthICP(
            name=icp_data.get("name", "Generated ICP"),
            description=icp_data.get("description"),
            industries=icp_data.get("industries", []),
            company_sizes=icp_data.get("company_sizes", []),
            titles=icp_data.get("titles", []),
            regions=icp_data.get("regions", []),
            tech_stack=icp_data.get("tech_stack", []),
            trigger_signals=icp_data.get("trigger_signals", []),
            scoring_weights={},
            is_active=True,
            business_profile_id=business_profile_id,
        )
        db.add(db_icp)
        await db.commit()
        await db.refresh(db_icp)

        logger.info(f"Generated ICP: {db_icp.name} (id={db_icp.id})")
        return db_icp

    except Exception as e:
        logger.error(f"ICP generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"ICP generation failed: {str(e)}")


@router.get("/leads", response_model=List[LeadResponse])
async def list_leads(
    stage: Optional[str] = None,
    icp_id: Optional[UUID] = None,
    assigned_to: Optional[str] = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List leads with filters."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthLead)

    conditions = [GrowthLead.business_profile_id == business_profile_id]
    if stage:
        conditions.append(GrowthLead.stage == stage)
    if icp_id:
        conditions.append(GrowthLead.icp_id == icp_id)
    # For assigned_to, check if value is in JSONB array
    # This requires PostgreSQL-specific syntax

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(GrowthLead.created_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    leads = result.scalars().all()

    # Get ICP names for all leads with ICP
    icp_ids = [lead.icp_id for lead in leads if lead.icp_id]
    icp_names = {}
    if icp_ids:
        icp_result = await db.execute(select(GrowthICP.id, GrowthICP.name).where(GrowthICP.id.in_(icp_ids)))
        icp_names = {row[0]: row[1] for row in icp_result.fetchall()}

    return [build_lead_response(lead, icp_names.get(lead.icp_id)) for lead in leads]


@router.get("/leads/{lead_id}", response_model=LeadResponse)
async def get_lead(
    lead_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a single lead by ID."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    lead = result.scalar_one_or_none()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    # Get ICP name if available
    icp_name = None
    if lead.icp_id:
        icp_result = await db.execute(select(GrowthICP.name).where(GrowthICP.id == lead.icp_id))
        icp_name = icp_result.scalar_one_or_none()

    return build_lead_response(lead, icp_name)


@router.post("/leads", response_model=LeadResponse)
async def create_lead(
    lead: LeadCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new lead."""
    business_profile_id = _scoped_business_profile_id(current_user)
    # Map frontend field names to model field names
    lead_dict = lead.model_dump(exclude={'company_url', 'title'})
    lead_dict['company_domain'] = lead.company_url or lead.company_domain
    lead_dict['job_title'] = lead.title or lead.job_title

    await _get_scoped_icp(
        db,
        icp_id=lead_dict.get("icp_id"),
        business_profile_id=business_profile_id,
    )

    db_lead = GrowthLead(**lead_dict, business_profile_id=business_profile_id)
    append_lead_activity(
        db_lead,
        action="lead_created",
        by=current_user.get("email", "unknown"),
        notes="Lead created",
    )
    db.add(db_lead)
    await db.commit()
    await db.refresh(db_lead)
    return build_lead_response(db_lead)


@router.put("/leads/{lead_id}", response_model=LeadResponse)
async def update_lead(
    lead_id: UUID,
    lead: LeadUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a lead."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    db_lead = result.scalar_one_or_none()
    if not db_lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    updates = lead.model_dump(exclude_unset=True)
    if "icp_id" in updates:
        await _get_scoped_icp(
            db,
            icp_id=updates.get("icp_id"),
            business_profile_id=business_profile_id,
        )
    changed_fields: List[str] = []
    for field, value in updates.items():
        if getattr(db_lead, field, None) != value:
            setattr(db_lead, field, value)
            changed_fields.append(field)

    if changed_fields:
        append_lead_activity(
            db_lead,
            action="lead_updated",
            by=current_user.get("email", "unknown"),
            notes="Lead details updated",
            details={"changed_fields": changed_fields},
        )

    db_lead.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_lead)
    return build_lead_response(db_lead)


@router.post("/leads/{lead_id}/stage", response_model=LeadResponse)
async def update_lead_stage(
    lead_id: UUID,
    stage_update: LeadStageUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a lead's pipeline stage."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    db_lead = result.scalar_one_or_none()
    if not db_lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    old_stage = db_lead.stage
    db_lead.stage = stage_update.stage
    db_lead.updated_at = datetime.utcnow()

    append_lead_activity(
        db_lead,
        action="stage_change",
        by=current_user.get("email", "unknown"),
        notes=stage_update.notes,
        from_stage=old_stage,
        to_stage=stage_update.stage,
    )

    # Update timestamps based on stage
    if stage_update.stage == PipelineStage.CONVERTED.value:
        db_lead.converted_at = datetime.utcnow()
    elif stage_update.stage == PipelineStage.LOST.value:
        db_lead.lost_at = datetime.utcnow()

    await db.commit()
    await db.refresh(db_lead)
    return build_lead_response(db_lead)


@router.post("/leads/{lead_id}/assign", response_model=LeadResponse)
async def assign_lead(
    lead_id: UUID,
    assignment: LeadAssignUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Assign lead to team members (multiple assignees supported)."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    db_lead = result.scalar_one_or_none()
    if not db_lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    db_lead.assigned_to = assignment.assigned_to
    db_lead.updated_at = datetime.utcnow()

    # Log assignment history
    history_entry = {
        "assignees": assignment.assigned_to,
        "assigned_at": datetime.utcnow().isoformat(),
        "assigned_by": assignment.assigned_by,
    }
    db_lead.assignment_history = (db_lead.assignment_history or []) + [history_entry]
    append_lead_activity(
        db_lead,
        action="assignees_updated",
        by=assignment.assigned_by or current_user.get("email", "unknown"),
        notes="Assignees updated",
        details={"assigned_to": assignment.assigned_to},
    )

    await db.commit()
    await db.refresh(db_lead)
    return build_lead_response(db_lead)


@router.post("/leads/{lead_id}/enrich")
async def enrich_lead(
    lead_id: UUID,
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Trigger browser-based enrichment for a lead."""
    resolved_business_profile_id = _resolved_growth_business_profile_id(
        current_user,
        business_profile_id,
        context="growth lead enrichment",
    )
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id == lead_id,
                GrowthLead.business_profile_id == resolved_business_profile_id,
            )
        )
    )
    db_lead = result.scalar_one_or_none()
    if not db_lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    # Update status
    db_lead.enrichment_status = "in_progress"
    append_lead_activity(
        db_lead,
        action="enrichment_started",
        by=current_user.get("email", "unknown"),
        notes="Lead enrichment started",
    )
    await db.commit()

    from app.services.growth_worker_executor import create_lead_enrichment_task, start_growth_worker

    # Queue worker task (reliable execution + status visibility)
    task_id = await create_lead_enrichment_task(
        lead_id,
        priority=0,
        business_profile_id=resolved_business_profile_id,
    )
    try:
        await start_growth_worker()
    except Exception as e:
        logger.warning("Failed to start growth worker after enqueue: %s", e)

    return {"success": True, "message": "Enrichment queued", "task_id": str(task_id)}


# =============================================================================
# PLAYBOOK & ARTIFACT ENDPOINTS
# =============================================================================

@router.get("/playbooks", response_model=List[PlaybookResponse])
async def list_playbooks(
    icp_id: Optional[UUID] = None,
    status: Optional[str] = Query(None, description="Filter by status: draft, active, archived"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all playbooks with optional filters."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthPlaybook, GrowthICP.name.label("icp_name")).outerjoin(
        GrowthICP, GrowthPlaybook.icp_id == GrowthICP.id
    )

    conditions = [GrowthPlaybook.business_profile_id == business_profile_id]
    if icp_id:
        conditions.append(GrowthPlaybook.icp_id == icp_id)
    if status:
        conditions.append(GrowthPlaybook.status == status)

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(GrowthPlaybook.created_at))
    result = await db.execute(query)
    rows = result.all()

    # Build response with icp_name
    playbooks = []
    for row in rows:
        playbook = row[0]
        icp_name = row[1]
        playbook_dict = {
            "id": playbook.id,
            "name": playbook.name,
            "description": playbook.description,
            "icp_id": playbook.icp_id,
            "icp_name": icp_name,
            "positioning_statement": playbook.positioning_statement,
            "tagline": playbook.tagline,
            "value_props": playbook.value_props or [],
            "objection_handlers": playbook.objection_handlers or {},
            "proof_points": playbook.proof_points or [],
            "discovery_questions": playbook.discovery_questions or [],
            "status": playbook.status or "active",
            "version": playbook.version,
            "notion_page_id": playbook.notion_page_id,
            "created_at": playbook.created_at,
            "updated_at": playbook.updated_at,
        }
        playbooks.append(playbook_dict)

    return playbooks


@router.post("/playbooks", response_model=PlaybookResponse)
async def create_playbook(
    playbook: PlaybookCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new playbook."""
    business_profile_id = _scoped_business_profile_id(current_user)
    await _get_scoped_icp(
        db,
        icp_id=playbook.icp_id,
        business_profile_id=business_profile_id,
    )
    db_playbook = GrowthPlaybook(
        **playbook.model_dump(),
        business_profile_id=business_profile_id,
    )
    db.add(db_playbook)
    await db.commit()
    await db.refresh(db_playbook)
    return db_playbook


@router.put("/playbooks/{playbook_id}", response_model=PlaybookResponse)
async def update_playbook(
    playbook_id: UUID,
    playbook: PlaybookUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a playbook."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthPlaybook).where(
            and_(
                GrowthPlaybook.id == playbook_id,
                GrowthPlaybook.business_profile_id == business_profile_id,
            )
        )
    )
    db_playbook = result.scalar_one_or_none()
    if not db_playbook:
        raise HTTPException(status_code=404, detail="Playbook not found")

    updates = playbook.model_dump(exclude_unset=True)
    if "icp_id" in updates:
        await _get_scoped_icp(
            db,
            icp_id=updates.get("icp_id"),
            business_profile_id=business_profile_id,
        )

    for field, value in updates.items():
        setattr(db_playbook, field, value)

    db_playbook.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_playbook)
    return db_playbook


@router.delete("/playbooks/{playbook_id}")
async def delete_playbook(
    playbook_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete a playbook. Only archived playbooks can be deleted."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthPlaybook).where(
            and_(
                GrowthPlaybook.id == playbook_id,
                GrowthPlaybook.business_profile_id == business_profile_id,
            )
        )
    )
    db_playbook = result.scalar_one_or_none()
    if not db_playbook:
        raise HTTPException(status_code=404, detail="Playbook not found")

    # Only allow deletion of archived playbooks
    if db_playbook.status != "archived":
        raise HTTPException(
            status_code=400,
            detail="Only archived playbooks can be deleted. Archive the playbook first."
        )

    await db.delete(db_playbook)
    await db.commit()
    return {"success": True, "message": "Playbook deleted"}


# =============================================================================
# LLM PLAYBOOK GENERATION (Kimi K2)
# =============================================================================

class PlaybookGenerateRequest(BaseModel):
    """Request for LLM-powered playbook generation."""
    icp_id: UUID = Field(..., description="ICP to generate playbook for")
    name: Optional[str] = Field(None, description="Custom name for the playbook")
    competitors: Optional[List[str]] = Field(None, description="Competitors to position against")
    sections: Optional[List[str]] = Field(
        None,
        description="Sections to generate: value_props, objection_handlers, discovery_questions, competitive_positioning"
    )


@router.post("/playbooks/generate", response_model=PlaybookResponse)
async def generate_playbook(
    request: PlaybookGenerateRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Generate a playbook using LLM (HybrIE Kimi K2 Thinking).

    This will use AI to generate:
    - Value propositions tailored to the ICP
    - Objection handlers for common concerns
    - Discovery questions for sales conversations
    - Competitive positioning against specified competitors

    The playbook is created as a new version if one already exists for the ICP.
    """
    from app.services.playbook_generator import create_or_update_playbook

    # Verify ICP exists
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthICP).where(
            and_(
                GrowthICP.id == request.icp_id,
                GrowthICP.business_profile_id == business_profile_id,
            )
        )
    )
    icp = result.scalar_one_or_none()
    if not icp:
        raise HTTPException(status_code=404, detail="ICP not found")

    try:
        playbook = await create_or_update_playbook(
            session=db,
            icp_id=request.icp_id,
            name=request.name,
            competitors=request.competitors,
        )
        await db.commit()
        await db.refresh(playbook)
        return playbook

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Playbook generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Playbook generation failed: {str(e)}")


@router.post("/playbooks/{playbook_id}/regenerate-section")
async def regenerate_playbook_section(
    playbook_id: UUID,
    section: str = Query(..., description="Section to regenerate: value_props, objection_handlers, discovery_questions, competitive_positioning"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Regenerate a specific section of a playbook using LLM.

    Useful for refining individual sections without regenerating the entire playbook.
    """
    from app.services.playbook_generator import (
        generate_value_props,
        generate_objection_handlers,
        generate_discovery_questions,
        generate_competitive_positioning,
    )

    # Get playbook and ICP
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthPlaybook).where(
            and_(
                GrowthPlaybook.id == playbook_id,
                GrowthPlaybook.business_profile_id == business_profile_id,
            )
        )
    )
    playbook = result.scalar_one_or_none()
    if not playbook:
        raise HTTPException(status_code=404, detail="Playbook not found")

    result = await db.execute(
        select(GrowthICP).where(
            and_(
                GrowthICP.id == playbook.icp_id,
                GrowthICP.business_profile_id == business_profile_id,
            )
        )
    )
    icp = result.scalar_one_or_none()
    if not icp:
        raise HTTPException(status_code=404, detail="Associated ICP not found")

    valid_sections = ["value_props", "objection_handlers", "discovery_questions", "competitive_positioning"]
    if section not in valid_sections:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid section. Must be one of: {', '.join(valid_sections)}"
        )

    try:
        if section == "value_props":
            playbook.value_props = await generate_value_props(icp)
        elif section == "objection_handlers":
            playbook.objection_handlers = await generate_objection_handlers(icp)
        elif section == "discovery_questions":
            playbook.discovery_questions = await generate_discovery_questions(icp, "initial")
        elif section == "competitive_positioning":
            competitors = list(playbook.competitive_matrix.keys()) if playbook.competitive_matrix else []
            result = await generate_competitive_positioning(icp, competitors or ["Status Quo", "Incumbent"])
            playbook.competitive_matrix = result.get("competitors", {})
            playbook.positioning_statement = result.get("positioning_statement")

        playbook.updated_at = datetime.utcnow()
        await db.commit()

        return {
            "success": True,
            "section": section,
            "playbook_id": str(playbook_id),
            "message": f"Successfully regenerated {section}",
        }

    except Exception as e:
        logger.error(f"Section regeneration failed: {e}")
        raise HTTPException(status_code=500, detail=f"Regeneration failed: {str(e)}")


async def queue_content_chain_request(
    *,
    request: ContentChainGenerateRequest,
    business_profile_id: UUID,
    current_user: dict,
) -> Dict[str, Any]:
    topic = str(request.topic or "").strip()
    if not topic:
        raise HTTPException(status_code=422, detail="topic is required")

    from app.services.growth_content_skill_graph import normalize_content_platforms
    from app.services.growth_worker_executor import create_content_chain_task, start_growth_worker

    queue_result = await create_content_chain_task(
        request=request,
        business_profile_id=business_profile_id,
        created_by=str(current_user.get("email") or current_user.get("sub") or "").strip() or None,
    )
    try:
        await start_growth_worker()
    except Exception as exc:
        logger.warning("Failed to auto-start growth worker for content chain task: %s", exc)

    platforms = normalize_content_platforms(request.platforms)
    return {
        "success": True,
        "message": f"Queued Content Skill Graph for {len(platforms)} platform(s)",
        "task_id": str(queue_result.get("task_id")),
        "task_ids": [str(item) for item in (queue_result.get("task_ids") or [])],
        "topic": topic,
        "platforms": platforms,
        "platform_count": len(platforms),
        "skill_id": str(queue_result.get("skill_id") or ""),
    }


@router.post("/content-chain/generate")
async def queue_content_chain_generation(
    request: ContentChainGenerateRequest,
    current_user: dict = Depends(superadmin_only),
):
    """Queue a Content Skill Graph artifact generation task."""
    business_profile_id = _scoped_business_profile_id(current_user)
    return await queue_content_chain_request(
        request=request,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )


async def queue_company_research_request(
    *,
    request: CompanyResearchRequest,
    business_profile_id: UUID,
    current_user: dict,
) -> Dict[str, Any]:
    query = str(request.query or "").strip()
    companies = [str(item).strip() for item in (request.companies or []) if str(item).strip()]
    target_urls = [str(item).strip() for item in (request.target_urls or []) if str(item).strip()]
    if not query and not companies and not target_urls:
        raise HTTPException(status_code=422, detail="query, companies, or target_urls is required")
    known_seed_count = len(companies) + len(target_urls)
    from app.services.growth_company_research import is_serper_api_key_configured

    if query and known_seed_count < int(request.max_results or 50) and not is_serper_api_key_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "SERPER_API_KEY is not configured for Growth Research discovery. "
                "Add SERPER_API_KEY to the backend environment or the backend/growth secret before running discovery queries."
            ),
        )

    from app.services.growth_worker_executor import create_company_research_task, start_growth_worker

    queue_result = await create_company_research_task(
        request=request,
        business_profile_id=business_profile_id,
        created_by=str(current_user.get("email") or current_user.get("sub") or "").strip() or None,
    )
    try:
        await start_growth_worker()
    except Exception as exc:
        logger.warning("Failed to auto-start growth worker for Research task: %s", exc)

    return {
        "success": True,
        "message": f"Queued Research for up to {int(queue_result.get('max_results') or request.max_results)} companie(s)",
        "task_id": str(queue_result.get("task_id")),
        "task_ids": [str(item) for item in (queue_result.get("task_ids") or [])],
        "query": query,
        "companies": companies,
        "target_urls": target_urls,
        "max_results": int(queue_result.get("max_results") or request.max_results),
        "skill_id": str(queue_result.get("skill_id") or ""),
    }


@router.post("/research/generate")
async def queue_company_research_generation(
    request: CompanyResearchRequest,
    current_user: dict = Depends(superadmin_only),
):
    """Queue a Growth Research artifact generation task under Signal."""
    business_profile_id = _scoped_business_profile_id(current_user)
    return await queue_company_research_request(
        request=request,
        business_profile_id=business_profile_id,
        current_user=current_user,
    )


@router.get("/artifacts", response_model=List[ArtifactResponse])
async def list_artifacts(
    playbook_id: Optional[UUID] = None,
    lead_id: Optional[UUID] = None,
    icp_id: Optional[UUID] = None,
    artifact_type: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all artifacts with optional filtering by lead, ICP, playbook, type, or status."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthArtifact)

    conditions = [GrowthArtifact.business_profile_id == business_profile_id]
    if playbook_id:
        conditions.append(GrowthArtifact.playbook_id == playbook_id)
    if lead_id:
        conditions.append(GrowthArtifact.lead_id == lead_id)
    if icp_id:
        conditions.append(GrowthArtifact.icp_id == icp_id)
    if artifact_type:
        conditions.append(GrowthArtifact.artifact_type == artifact_type)
    if status:
        conditions.append(GrowthArtifact.status == status)

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(GrowthArtifact.created_at))
    result = await db.execute(query)
    artifacts = result.scalars().all()

    # Enrich with lead/ICP names for display
    enriched = []
    for artifact in artifacts:
        artifact_dict = {
            "id": artifact.id,
            "name": artifact.name,
            "artifact_type": artifact.artifact_type,
            "description": artifact.description,
            "playbook_id": artifact.playbook_id,
            "lead_id": artifact.lead_id,
            "lead_name": None,
            "icp_id": artifact.icp_id,
            "icp_name": None,
            "lead_context": artifact.lead_context,
            "content": artifact.content,
            "status": artifact.status,
            "version": artifact.version,
            "notion_page_id": artifact.notion_page_id,
            "published_at": artifact.published_at,
            "metrics": artifact.metrics,
            "created_at": artifact.created_at,
            "updated_at": artifact.updated_at,
        }

        # Get lead name if present
        if artifact.lead_id:
            lead = await _get_scoped_lead(
                db,
                lead_id=artifact.lead_id,
                business_profile_id=business_profile_id,
            )
            if lead:
                artifact_dict["lead_name"] = lead.name

        # Get ICP name if present
        if artifact.icp_id:
            icp = await _get_scoped_icp(
                db,
                icp_id=artifact.icp_id,
                business_profile_id=business_profile_id,
            )
            if icp:
                artifact_dict["icp_name"] = icp.name

        enriched.append(artifact_dict)

    return enriched


@router.post("/artifacts", response_model=ArtifactResponse)
async def create_artifact(
    artifact: ArtifactCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new artifact manually."""
    business_profile_id = _scoped_business_profile_id(current_user)
    lead = await _get_scoped_lead(
        db,
        lead_id=artifact.lead_id,
        business_profile_id=business_profile_id,
    )
    await _get_scoped_icp(
        db,
        icp_id=artifact.icp_id,
        business_profile_id=business_profile_id,
    )
    await _get_scoped_playbook(
        db,
        playbook_id=artifact.playbook_id,
        business_profile_id=business_profile_id,
    )

    db_artifact = GrowthArtifact(
        **artifact.model_dump(),
        business_profile_id=business_profile_id,
    )
    db_artifact.created_by = current_user.get("email")
    db.add(db_artifact)
    await db.commit()
    await db.refresh(db_artifact)

    if db_artifact.lead_id:
        lead = await _get_scoped_lead(
            db,
            lead_id=db_artifact.lead_id,
            business_profile_id=business_profile_id,
        )

    if lead:
        append_lead_activity(
            lead,
            action="artifact_generated",
            by=current_user.get("email", "unknown"),
            notes="Artifact generated",
            details={
                "artifact_id": str(db_artifact.id),
                "artifact_type": db_artifact.artifact_type,
                "artifact_name": db_artifact.name,
            },
        )
        await db.commit()

    # Build response with lead/ICP names
    response = {
        "id": db_artifact.id,
        "name": db_artifact.name,
        "artifact_type": db_artifact.artifact_type,
        "description": db_artifact.description,
        "playbook_id": db_artifact.playbook_id,
        "lead_id": db_artifact.lead_id,
        "lead_name": None,
        "icp_id": db_artifact.icp_id,
        "icp_name": None,
        "lead_context": db_artifact.lead_context,
        "content": db_artifact.content,
        "status": db_artifact.status,
        "version": db_artifact.version,
        "notion_page_id": db_artifact.notion_page_id,
        "published_at": db_artifact.published_at,
        "metrics": db_artifact.metrics,
        "created_at": db_artifact.created_at,
        "updated_at": db_artifact.updated_at,
    }

    if lead:
        response["lead_name"] = lead.name
    elif db_artifact.lead_id:
        lead = await _get_scoped_lead(
            db,
            lead_id=db_artifact.lead_id,
            business_profile_id=business_profile_id,
        )
        if lead:
            response["lead_name"] = lead.name

    if db_artifact.icp_id:
        icp = await _get_scoped_icp(
            db,
            icp_id=db_artifact.icp_id,
            business_profile_id=business_profile_id,
        )
        if icp:
            response["icp_name"] = icp.name

    return response


@router.post("/artifacts/generate", response_model=ArtifactResponse)
async def generate_artifact(
    request: ArtifactGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Generate an artifact using LLM based on playbook and/or lead context.

    Can be called with:
    - playbook_id only: Generic artifact for ICP
    - lead_id only: Personalized artifact using lead's ICP
    - playbook_id + lead_id: Personalized artifact using specific playbook
    """
    business_profile_id = _scoped_business_profile_id(current_user)
    playbook = None
    lead = None
    icp = None
    lead_context_snapshot = request.lead_context or {}

    # Get lead if provided
    if request.lead_id:
        lead = await _get_scoped_lead(
            db,
            lead_id=request.lead_id,
            business_profile_id=business_profile_id,
        )

        # Build lead context snapshot if not provided
        if not lead_context_snapshot:
            # Get enrichment data for additional context
            enrichment = lead.enrichment_data or {}
            source_signal = enrichment.get('source_signal', {})

            lead_context_snapshot = {
                "name": lead.name,
                "company": lead.company_name,
                "title": lead.job_title,
                "email": lead.email,
                "linkedin_url": lead.linkedin_url,
                "company_domain": lead.company_domain,
                "notes": lead.notes,
                "source_signal": source_signal,
                "enrichment_data": enrichment,
            }

        # Get lead's ICP if no explicit ICP provided
        if not request.icp_id and lead.icp_id:
            request.icp_id = lead.icp_id

    # Get ICP if provided
    if request.icp_id:
        icp = await _get_scoped_icp(
            db,
            icp_id=request.icp_id,
            business_profile_id=business_profile_id,
        )

    # Get playbook if provided
    if request.playbook_id:
        playbook = await _get_scoped_playbook(
            db,
            playbook_id=request.playbook_id,
            business_profile_id=business_profile_id,
        )
    elif request.icp_id:
        # Try to find a playbook for this ICP
        playbook_result = await db.execute(
            select(GrowthPlaybook).where(
                and_(
                    GrowthPlaybook.icp_id == request.icp_id,
                    GrowthPlaybook.business_profile_id == business_profile_id,
                )
            ).limit(1)
        )
        playbook = playbook_result.scalar_one_or_none()

    # Must have either playbook or lead context to generate
    if not playbook and not lead:
        raise HTTPException(
            status_code=400,
            detail="Must provide either playbook_id or lead_id for artifact generation"
        )

    # Generate artifact content using LLM
    from app.services.growth_worker import generate_artifact_content

    # Build generation context string
    generation_context = request.context or ""
    if lead:
        lead_info = f"\n\nLead Context:\n- Name: {lead.name}\n- Company: {lead.company_name}\n- Title: {lead.job_title}"
        if lead.company_domain:
            lead_info += f"\n- Company Domain: {lead.company_domain}"
        if lead.linkedin_url:
            lead_info += f"\n- LinkedIn: {lead.linkedin_url}"
        # Get source signal info from enrichment data
        enrichment = lead.enrichment_data or {}
        source_signal = enrichment.get('source_signal', {})
        if source_signal:
            lead_info += f"\n- Source Platform: {source_signal.get('platform', 'unknown')}"
            if source_signal.get('author_bio'):
                lead_info += f"\n- Bio: {source_signal.get('author_bio')}"
        if lead.notes:
            lead_info += f"\n- Notes: {lead.notes}"
        generation_context += lead_info

    content = await generate_artifact_content(playbook, request.artifact_type, generation_context, lead_context_snapshot)

    # Determine artifact name
    if request.name:
        artifact_name = request.name
    elif lead:
        artifact_name = f"{lead.name} - {request.artifact_type}"
    elif playbook:
        artifact_name = f"{playbook.name} - {request.artifact_type}"
    else:
        artifact_name = f"Artifact - {request.artifact_type}"

    # Create artifact
    db_artifact = GrowthArtifact(
        name=artifact_name,
        artifact_type=request.artifact_type,
        playbook_id=request.playbook_id,
        lead_id=request.lead_id,
        icp_id=request.icp_id,
        lead_context=lead_context_snapshot,
        content=content,
        created_by=current_user.get("email", "unknown"),
        business_profile_id=business_profile_id,
    )
    db.add(db_artifact)
    await db.commit()
    await db.refresh(db_artifact)

    if lead:
        append_lead_activity(
            lead,
            action="artifact_generated",
            by=current_user.get("email", "unknown"),
            notes="Artifact generated",
            details={
                "artifact_id": str(db_artifact.id),
                "artifact_type": db_artifact.artifact_type,
                "artifact_name": db_artifact.name,
            },
        )
        await db.commit()

    # Build response with lead/ICP names
    response = {
        "id": db_artifact.id,
        "name": db_artifact.name,
        "artifact_type": db_artifact.artifact_type,
        "description": db_artifact.description,
        "playbook_id": db_artifact.playbook_id,
        "lead_id": db_artifact.lead_id,
        "lead_name": lead.name if lead else None,
        "icp_id": db_artifact.icp_id,
        "icp_name": icp.name if icp else None,
        "lead_context": db_artifact.lead_context,
        "content": db_artifact.content,
        "status": db_artifact.status,
        "version": db_artifact.version,
        "notion_page_id": db_artifact.notion_page_id,
        "published_at": db_artifact.published_at,
        "metrics": db_artifact.metrics,
        "created_at": db_artifact.created_at,
        "updated_at": db_artifact.updated_at,
    }

    return response


@router.put("/artifacts/{artifact_id}", response_model=ArtifactResponse)
async def update_artifact(
    artifact_id: UUID,
    artifact: ArtifactUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update an artifact."""
    business_profile_id = _scoped_business_profile_id(current_user)
    db_artifact = await _get_scoped_artifact(
        db,
        artifact_id=artifact_id,
        business_profile_id=business_profile_id,
    )

    updated_fields: List[str] = []
    for field, value in artifact.model_dump(exclude_unset=True).items():
        if getattr(db_artifact, field, None) != value:
            setattr(db_artifact, field, value)
            updated_fields.append(field)

    if db_artifact.lead_id and updated_fields:
        lead = await _get_scoped_lead(
            db,
            lead_id=db_artifact.lead_id,
            business_profile_id=business_profile_id,
        )
        if lead:
            append_lead_activity(
                lead,
                action="artifact_updated",
                by=current_user.get("email", "unknown"),
                notes="Artifact updated",
                details={
                    "artifact_id": str(db_artifact.id),
                    "artifact_type": db_artifact.artifact_type,
                    "artifact_name": db_artifact.name,
                    "changed_fields": updated_fields,
                },
            )

    db_artifact.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_artifact)
    return db_artifact


@router.post("/artifacts/{artifact_id}/publish")
async def publish_artifact(
    artifact_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Publish an artifact to Notion."""
    business_profile_id = _scoped_business_profile_id(current_user)
    db_artifact = await _get_scoped_artifact(
        db,
        artifact_id=artifact_id,
        business_profile_id=business_profile_id,
    )

    # Publish to Notion
    from app.services.growth_notion_sync import publish_growth_artifact
    notion_page_id = await publish_growth_artifact(db, artifact_id=str(db_artifact.id))

    # Update artifact
    db_artifact.notion_page_id = notion_page_id
    db_artifact.published_at = datetime.utcnow()
    db_artifact.status = ArtifactStatus.PUBLISHED.value
    if db_artifact.lead_id:
        lead = await _get_scoped_lead(
            db,
            lead_id=db_artifact.lead_id,
            business_profile_id=business_profile_id,
        )
        if lead:
            append_lead_activity(
                lead,
                action="artifact_published",
                by=current_user.get("email", "unknown"),
                notes="Artifact published",
                details={
                    "artifact_id": str(db_artifact.id),
                    "artifact_type": db_artifact.artifact_type,
                    "artifact_name": db_artifact.name,
                    "notion_page_id": notion_page_id,
                },
            )
    await db.commit()

    return {"success": True, "notion_page_id": notion_page_id}


@router.delete("/artifacts/{artifact_id}")
async def delete_artifact(
    artifact_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete an artifact."""
    business_profile_id = _scoped_business_profile_id(current_user)
    db_artifact = await _get_scoped_artifact(
        db,
        artifact_id=artifact_id,
        business_profile_id=business_profile_id,
    )

    if db_artifact.lead_id:
        lead = await _get_scoped_lead(
            db,
            lead_id=db_artifact.lead_id,
            business_profile_id=business_profile_id,
        )
        if lead:
            append_lead_activity(
                lead,
                action="artifact_deleted",
                by=current_user.get("email", "unknown"),
                notes="Artifact deleted",
                details={
                    "artifact_id": str(db_artifact.id),
                    "artifact_type": db_artifact.artifact_type,
                    "artifact_name": db_artifact.name,
                },
            )

    await db.delete(db_artifact)
    await db.commit()

    return {"success": True, "message": "Artifact deleted"}


# =============================================================================
# PIPELINE ENDPOINTS
# =============================================================================

@router.get("/pipeline")
async def get_pipeline(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get pipeline data for kanban view."""
    business_profile_id = _scoped_business_profile_id(current_user)

    # Get all leads grouped by stage
    result = await db.execute(
        select(GrowthLead)
        .where(GrowthLead.business_profile_id == business_profile_id)
        .order_by(desc(GrowthLead.updated_at))
    )
    leads = result.scalars().all()

    # Group by stage
    pipeline = {stage.value: [] for stage in PipelineStage}
    for lead in leads:
        if lead.stage in pipeline:
            pipeline[lead.stage].append(LeadResponse.model_validate(lead).model_dump())

    return pipeline


@router.get("/pipeline/stats", response_model=PipelineStatsResponse)
async def get_pipeline_stats(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get pipeline statistics."""
    business_profile_id = _scoped_business_profile_id(current_user)

    # Count by stage
    stage_counts = {}
    for stage in PipelineStage:
        result = await db.execute(
            select(func.count())
            .select_from(GrowthLead)
            .where(
                and_(
                    GrowthLead.business_profile_id == business_profile_id,
                    GrowthLead.stage == stage.value,
                )
            )
        )
        stage_counts[stage.value] = result.scalar()

    total = sum(stage_counts.values())

    # Count by ICP
    icp_result = await db.execute(
        select(GrowthLead.icp_id, func.count())
        .where(GrowthLead.business_profile_id == business_profile_id)
        .group_by(GrowthLead.icp_id)
    )
    by_icp = {str(r[0]) if r[0] else "unassigned": r[1] for r in icp_result.fetchall()}

    return PipelineStatsResponse(
        total_leads=total,
        by_stage=stage_counts,
        by_icp=by_icp,
        avg_time_in_stage={},  # TODO: Calculate from activity log
    )


@router.post("/pipeline/bulk-move")
async def bulk_move_leads(
    lead_ids: List[UUID],
    target_stage: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Bulk move leads to a new stage."""
    business_profile_id = _scoped_business_profile_id(current_user)
    result = await db.execute(
        select(GrowthLead).where(
            and_(
                GrowthLead.id.in_(lead_ids),
                GrowthLead.business_profile_id == business_profile_id,
            )
        )
    )
    leads = result.scalars().all()

    for lead in leads:
        old_stage = lead.stage
        lead.stage = target_stage
        lead.updated_at = datetime.utcnow()
        append_lead_activity(
            lead,
            action="stage_change",
            by=current_user.get("email", "unknown"),
            notes="Bulk move",
            from_stage=old_stage,
            to_stage=target_stage,
        )

    await db.commit()
    return {"success": True, "moved": len(leads)}


# =============================================================================
# GROWTH SCORECARD ENDPOINTS
# =============================================================================

@router.get("/metrics", response_model=List[MetricResponse])
async def list_metrics(
    days: int = Query(30, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List metrics for the last N days."""
    business_profile_id = _scoped_business_profile_id(current_user)
    start_date = date.today() - timedelta(days=days)
    result = await db.execute(
        select(GrowthMetric)
        .where(
            and_(
                GrowthMetric.business_profile_id == business_profile_id,
                GrowthMetric.date >= start_date,
            )
        )
        .order_by(desc(GrowthMetric.date))
    )
    return result.scalars().all()


@router.get("/metrics/current", response_model=MetricResponse)
async def get_current_metrics(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get today's metrics (or create if doesn't exist)."""
    business_profile_id = _scoped_business_profile_id(current_user)
    today = date.today()
    result = await db.execute(
        select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == business_profile_id,
                GrowthMetric.date == today,
            )
        )
    )
    metric = result.scalar_one_or_none()

    if not metric:
        # Calculate today's metrics from actual data
        metric = await _calculate_daily_metrics(db, today, business_profile_id)

    return metric


@router.get("/metrics/trends")
async def get_metric_trends(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get 7-day and 30-day trends."""
    business_profile_id = _scoped_business_profile_id(current_user)
    today = date.today()
    week_ago = today - timedelta(days=7)
    month_ago = today - timedelta(days=30)

    # Get metrics for periods
    result_7d = await db.execute(
        select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == business_profile_id,
                GrowthMetric.date >= week_ago,
            )
        )
    )
    metrics_7d = result_7d.scalars().all()

    result_30d = await db.execute(
        select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == business_profile_id,
                GrowthMetric.date >= month_ago,
            )
        )
    )
    metrics_30d = result_30d.scalars().all()

    # Calculate trends
    def calc_trend(metrics, field):
        if not metrics:
            return 0
        values = [getattr(m, field) for m in metrics]
        if len(values) < 2:
            return 0
        return ((values[0] - values[-1]) / max(values[-1], 1)) * 100

    return {
        "7d": {
            "signals": sum(m.signals_captured for m in metrics_7d),
            "leads": sum(m.leads_qualified for m in metrics_7d),
            "conversions": sum(m.conversions for m in metrics_7d),
        },
        "30d": {
            "signals": sum(m.signals_captured for m in metrics_30d),
            "leads": sum(m.leads_qualified for m in metrics_30d),
            "conversions": sum(m.conversions for m in metrics_30d),
        },
    }


@router.get("/bottlenecks", response_model=List[BottleneckResponse])
async def list_bottlenecks(
    status: str = Query("open"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List identified bottlenecks."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthBottleneck).where(
        GrowthBottleneck.business_profile_id == business_profile_id
    )
    if status:
        query = query.where(GrowthBottleneck.status == status)
    query = query.order_by(desc(GrowthBottleneck.severity), desc(GrowthBottleneck.detected_at))
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/recommendations")
async def get_recommendations(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get AI-generated recommendations based on current metrics and bottlenecks."""
    business_profile_id = _scoped_business_profile_id(current_user)
    # Get open bottlenecks
    result = await db.execute(
        select(GrowthBottleneck).where(
            and_(
                GrowthBottleneck.business_profile_id == business_profile_id,
                GrowthBottleneck.status == "open",
            )
        )
    )
    bottlenecks = result.scalars().all()

    # Get recent metrics
    today = date.today()
    week_ago = today - timedelta(days=7)
    result = await db.execute(
        select(GrowthMetric).where(
            and_(
                GrowthMetric.business_profile_id == business_profile_id,
                GrowthMetric.date >= week_ago,
            )
        )
    )
    result.scalars().all()

    # Generate recommendations (simplified - real version would use LLM)
    recommendations = []

    for bottleneck in bottlenecks:
        recommendations.append({
            "priority": "high" if bottleneck.severity == "critical" else "medium",
            "action": bottleneck.recommendation,
            "impact": f"Fix {bottleneck.funnel_stage} bottleneck",
            "source": "bottleneck",
            "bottleneck_id": str(bottleneck.id),
        })

    return recommendations


# =============================================================================
# EXPERIMENT LAB ENDPOINTS
# =============================================================================

@router.get("/personas", response_model=List[PersonaResponse])
async def list_personas(
    include_defaults: bool = Query(True),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all personas."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthPersona).where(
        GrowthPersona.business_profile_id == business_profile_id
    )
    if not include_defaults:
        query = query.where(not GrowthPersona.is_default)
    query = query.order_by(GrowthPersona.is_default.desc(), desc(GrowthPersona.created_at))
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/personas", response_model=PersonaResponse)
async def create_persona(
    persona: PersonaCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new persona."""
    db_persona = GrowthPersona(
        **persona.model_dump(),
        business_profile_id=_scoped_business_profile_id(current_user),
    )
    db.add(db_persona)
    await db.commit()
    await db.refresh(db_persona)
    return db_persona


@router.put("/personas/{persona_id}", response_model=PersonaResponse)
async def update_persona(
    persona_id: UUID,
    persona: PersonaUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update a persona."""
    db_persona = await _get_scoped_persona(
        db,
        persona_id=persona_id,
        business_profile_id=_scoped_business_profile_id(current_user),
    )

    for field, value in persona.model_dump(exclude_unset=True).items():
        setattr(db_persona, field, value)

    db_persona.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_persona)
    return db_persona


@router.get("/personas/defaults")
async def get_default_personas(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get or create default persona library."""
    from app.services.experiment_personas import ensure_default_personas
    personas = await ensure_default_personas(
        db,
        business_profile_id=_scoped_business_profile_id(current_user),
    )
    return [PersonaResponse.model_validate(p).model_dump() for p in personas]


@router.get("/experiments", response_model=List[ExperimentResponse])
async def list_experiments(
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List all experiments."""
    business_profile_id = _scoped_business_profile_id(current_user)
    query = select(GrowthExperiment).where(
        GrowthExperiment.business_profile_id == business_profile_id
    )
    if status:
        query = query.where(GrowthExperiment.status == status)
    query = query.order_by(desc(GrowthExperiment.created_at))
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/experiments", response_model=ExperimentResponse)
async def create_experiment(
    experiment: ExperimentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create a new experiment."""
    business_profile_id = _scoped_business_profile_id(current_user)
    user_email = current_user.get("email")
    if experiment.artifact_ids:
        for artifact_id in experiment.artifact_ids:
            await _get_scoped_artifact(
                db,
                artifact_id=artifact_id,
                business_profile_id=business_profile_id,
            )
    if experiment.persona_ids:
        for persona_id in experiment.persona_ids:
            await _get_scoped_persona(
                db,
                persona_id=persona_id,
                business_profile_id=business_profile_id,
            )
    try:
        db_experiment = GrowthExperiment(
            **experiment.model_dump(mode="json"),
            created_by=user_email,
            business_profile_id=business_profile_id,
        )
        db.add(db_experiment)
        await db.commit()
        await db.refresh(db_experiment)
        return db_experiment
    except Exception as exc:
        await db.rollback()
        logger.exception("Failed to create experiment")
        raise HTTPException(status_code=500, detail=f"Failed to create experiment: {exc}") from exc


@router.put("/experiments/{experiment_id}", response_model=ExperimentResponse)
async def update_experiment(
    experiment_id: UUID,
    experiment: ExperimentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Update an experiment."""
    business_profile_id = _scoped_business_profile_id(current_user)
    db_experiment = await _get_scoped_experiment(
        db,
        experiment_id=experiment_id,
        business_profile_id=business_profile_id,
    )

    if db_experiment.status == ExperimentStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Cannot edit an experiment while it is running")

    updates = experiment.model_dump(exclude_unset=True, mode="json")
    if not updates:
        raise HTTPException(status_code=400, detail="No changes provided")
    if "artifact_ids" in updates and updates["artifact_ids"]:
        for artifact_id in updates["artifact_ids"]:
            await _get_scoped_artifact(
                db,
                artifact_id=artifact_id,
                business_profile_id=business_profile_id,
            )
    if "persona_ids" in updates and updates["persona_ids"]:
        for persona_id in updates["persona_ids"]:
            await _get_scoped_persona(
                db,
                persona_id=persona_id,
                business_profile_id=business_profile_id,
            )
    try:
        for field, value in updates.items():
            setattr(db_experiment, field, value)

        # Existing runs become stale after edits. Reset to draft and clear prior output.
        db_experiment.status = ExperimentStatus.DRAFT.value
        db_experiment.progress = 0.0
        db_experiment.started_at = None
        db_experiment.completed_at = None
        db_experiment.results = {}
        db_experiment.raw_results = {}

        db_experiment.updated_at = datetime.utcnow()
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.exception("Failed to update experiment %s", experiment_id)
        raise HTTPException(status_code=500, detail=f"Failed to update experiment: {exc}") from exc

    await db.refresh(db_experiment)
    return db_experiment


@router.post("/experiments/{experiment_id}/run")
async def run_experiment(
    experiment_id: UUID,
    business_profile_id: Optional[UUID] = None,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Start running an experiment."""
    resolved_business_profile_id = _resolved_growth_business_profile_id(
        current_user,
        business_profile_id,
        context="growth experiment run",
    )
    result = await db.execute(
        select(GrowthExperiment).where(
            and_(
                GrowthExperiment.id == experiment_id,
                GrowthExperiment.business_profile_id == resolved_business_profile_id,
            )
        )
    )
    db_experiment = result.scalar_one_or_none()
    if not db_experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")

    if db_experiment.status == ExperimentStatus.RUNNING.value:
        raise HTTPException(status_code=400, detail="Experiment is already running")

    from app.services.growth_worker_executor import create_experiment_task, start_growth_worker

    try:
        task_id = await create_experiment_task(
            experiment_id,
            priority=0,
            business_profile_id=resolved_business_profile_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to queue experiment task %s: %s", experiment_id, exc)
        raise HTTPException(status_code=500, detail="Failed to queue experiment run") from exc

    # Mark running only after enqueue succeeds.
    db_experiment.status = ExperimentStatus.RUNNING.value
    db_experiment.started_at = datetime.utcnow()
    db_experiment.progress = 0.0
    await db.commit()
    try:
        await start_growth_worker()
    except Exception as e:
        logger.warning("Failed to start growth worker after enqueue: %s", e)

    return {"success": True, "message": "Experiment queued", "task_id": str(task_id)}


@router.post("/experiments/generate-society")
async def generate_society_profile(
    request: SocietyGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    from app.models.growth import GrowthArtifact, GrowthPersona, DemandSignal, GrowthLead
    from app.services.society_generator import generate_society_profile
    business_profile_id = _scoped_business_profile_id(current_user)

    personas: List[GrowthPersona] = []
    if request.persona_ids:
        result = await db.execute(
            select(GrowthPersona).where(
                and_(
                    GrowthPersona.id.in_(request.persona_ids),
                    GrowthPersona.business_profile_id == business_profile_id,
                )
            )
        )
        personas = list(result.scalars().all())

    artifacts: List[GrowthArtifact] = []
    if request.artifact_ids:
        result = await db.execute(
            select(GrowthArtifact).where(
                and_(
                    GrowthArtifact.id.in_(request.artifact_ids),
                    GrowthArtifact.business_profile_id == business_profile_id,
                )
            )
        )
        artifacts = list(result.scalars().all())

    signals_result = await db.execute(
        select(DemandSignal)
        .where(DemandSignal.business_profile_id == business_profile_id)
        .order_by(DemandSignal.created_at.desc())
        .limit(10)
    )
    signals = list(signals_result.scalars().all())

    leads_result = await db.execute(
        select(GrowthLead)
        .where(GrowthLead.business_profile_id == business_profile_id)
        .order_by(GrowthLead.created_at.desc())
        .limit(10)
    )
    leads = list(leads_result.scalars().all())

    platforms = request.platforms or []
    regions = request.regions or []

    profile = await generate_society_profile(
        name=request.name,
        description=request.description or "",
        hypothesis=request.hypothesis or "",
        platforms=platforms,
        regions=regions,
        personas=personas,
        artifacts=artifacts,
        signals=signals,
        leads=leads,
    )

    return profile


@router.get("/experiments/{experiment_id}/results")
async def get_experiment_results(
    experiment_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get experiment results."""
    db_experiment = await _get_scoped_experiment(
        db,
        experiment_id=experiment_id,
        business_profile_id=_scoped_business_profile_id(current_user),
    )

    return {
        "status": db_experiment.status,
        "progress": db_experiment.progress,
        "results": db_experiment.results,
        "raw_results": db_experiment.raw_results,
        "started_at": db_experiment.started_at,
        "completed_at": db_experiment.completed_at,
    }


# =============================================================================
# NOTION INTEGRATION ENDPOINTS
# =============================================================================

@router.post("/notion/setup", response_model=NotionConfigResponse)
async def setup_notion(
    request: NotionSetupRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Set up Notion workspace structure."""
    from app.services.growth_notion_sync import setup_growth_notion_workspace

    await setup_growth_notion_workspace(
        db,
        parent_page_id=request.parent_page_id,
        integration_token=request.integration_token,
    )

    result = await db.execute(select(GrowthNotionConfig))
    config = result.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=500, detail="Notion setup failed to persist config")
    return config


@router.get("/notion/status", response_model=NotionConfigResponse)
async def get_notion_status(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get Notion connection status."""
    result = await db.execute(select(GrowthNotionConfig))
    config = result.scalar_one_or_none()

    if not config:
        raise HTTPException(status_code=404, detail="Notion not configured")

    return config


@router.post("/notion/sync")
async def sync_to_notion(
    background_tasks: BackgroundTasks,
    options: Dict[str, Any] = Body(default={}),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Sync Growth Ops data to Notion.

    Scoped: artifacts + playbooks only. (No leads/pipeline/experiments in v1.)
    """
    from app.services.growth_notion_sync import sync_growth_to_notion

    sync_artifacts = bool(options.get("sync_artifacts", True))
    sync_playbooks = bool(options.get("sync_playbooks", True))

    background_tasks.add_task(
        sync_growth_to_notion,
        db,
        sync_artifacts=sync_artifacts,
        sync_playbooks=sync_playbooks,
        integration_token=options.get("integration_token"),
    )
    return {"success": True, "message": "Sync started", "scope": {"artifacts": sync_artifacts, "playbooks": sync_playbooks}}


# =============================================================================
# SUBREDDIT DISCOVERY ENDPOINTS (Map of Reddit Integration)
# =============================================================================

class SubredditDiscoverRequest(BaseModel):
    seed_subreddits: List[str] = Field(..., description="Starting subreddits to find related ones")
    depth: int = Field(2, ge=1, le=3, description="Search depth (1-3)")
    min_weight: float = Field(10.0, ge=1.0, description="Minimum relationship weight")
    max_results: int = Field(30, ge=1, le=100, description="Maximum results to return")


class SubredditSuggestRequest(BaseModel):
    keywords: List[str] = Field(..., description="Topic keywords to search for")
    existing_subreddits: List[str] = Field(default=[], description="Already selected subreddits")
    max_results: int = Field(20, ge=1, le=50, description="Maximum results to return")


class SubredditResult(BaseModel):
    name: str
    score: float
    connection_count: int
    via: Optional[List[str]] = None  # For discover endpoint - shows path


@router.get("/subreddits/discover")
async def discover_subreddits(
    seeds: str = Query(..., description="Comma-separated seed subreddits"),
    depth: int = Query(2, ge=1, le=3),
    min_weight: float = Query(10.0, ge=1.0),
    max_results: int = Query(30, ge=1, le=100),
    current_user: dict = Depends(superadmin_only),
):
    """
    Discover related subreddits using the Map of Reddit graph.

    This uses data from ~115K subreddits with relationships based on
    user overlap (Jaccard Similarity from 176M+ comments).

    Args:
        seeds: Comma-separated seed subreddits (e.g., "programming,webdev,learnpython")
        depth: How many hops to traverse (1 = direct connections, 2 = recommended)
        min_weight: Minimum relationship weight (higher = stronger connection)
        max_results: Maximum results to return

    Returns:
        List of related subreddits with relevance scores
    """
    from app.services.reddit_graph import discover_subreddits as do_discover

    seed_list = [s.strip() for s in seeds.split(',') if s.strip()]
    if not seed_list:
        raise HTTPException(status_code=400, detail="At least one seed subreddit required")

    try:
        results = await do_discover(
            seed_subreddits=seed_list,
            depth=depth,
            min_weight=min_weight,
            max_results=max_results,
        )
        return {
            "success": True,
            "seeds": seed_list,
            "count": len(results),
            "subreddits": results,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to discover subreddits: {str(e)}")


@router.post("/subreddits/discover")
async def discover_subreddits_post(
    request: SubredditDiscoverRequest,
    current_user: dict = Depends(superadmin_only),
):
    """
    Discover related subreddits (POST version with request body).

    Same as GET but allows more complex input via request body.
    """
    from app.services.reddit_graph import discover_subreddits as do_discover

    if not request.seed_subreddits:
        raise HTTPException(status_code=400, detail="At least one seed subreddit required")

    try:
        results = await do_discover(
            seed_subreddits=request.seed_subreddits,
            depth=request.depth,
            min_weight=request.min_weight,
            max_results=request.max_results,
        )
        return {
            "success": True,
            "seeds": request.seed_subreddits,
            "count": len(results),
            "subreddits": results,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to discover subreddits: {str(e)}")


@router.post("/subreddits/suggest")
async def suggest_subreddits(
    request: SubredditSuggestRequest,
    current_user: dict = Depends(superadmin_only),
):
    """
    Suggest subreddits for a topic based on keywords and existing selections.

    Combines keyword search with graph traversal for intelligent suggestions.

    Args:
        keywords: Topic keywords (e.g., ["automation", "browser", "testing"])
        existing_subreddits: Already selected subreddits (used as additional seeds)
        max_results: Maximum results to return

    Returns:
        List of suggested subreddits with relevance scores
    """
    from app.services.reddit_graph import suggest_subreddits_for_topic

    if not request.keywords:
        raise HTTPException(status_code=400, detail="At least one keyword required")

    try:
        results = await suggest_subreddits_for_topic(
            keywords=request.keywords,
            existing_subreddits=request.existing_subreddits,
            max_results=request.max_results,
        )
        return {
            "success": True,
            "keywords": request.keywords,
            "existing": request.existing_subreddits,
            "count": len(results),
            "subreddits": results,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to suggest subreddits: {str(e)}")


@router.get("/subreddits/search")
async def search_subreddits(
    q: str = Query(..., min_length=2, description="Search query"),
    max_results: int = Query(20, ge=1, le=50),
    current_user: dict = Depends(superadmin_only),
):
    """
    Search subreddits by name.

    Args:
        q: Search query (partial match, minimum 2 characters)
        max_results: Maximum results to return

    Returns:
        List of matching subreddits sorted by relevance and popularity
    """
    from app.services.reddit_graph import search_subreddits as do_search

    try:
        results = await do_search(query=q, max_results=max_results)
        return {
            "success": True,
            "query": q,
            "count": len(results),
            "subreddits": results,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to search subreddits: {str(e)}")


@router.get("/subreddits/popular")
async def get_popular_subreddits(
    max_results: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(superadmin_only),
):
    """
    Get the most connected (popular) subreddits in the graph.

    Useful for understanding which subreddits have the most user overlap
    with other communities.
    """
    from app.services.reddit_graph import get_reddit_graph

    try:
        graph = await get_reddit_graph()
        results = graph.get_popular(max_results=max_results, exclude_nsfw=True)
        return {
            "success": True,
            "count": len(results),
            "total_subreddits": graph.node_count,
            "subreddits": results,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get popular subreddits: {str(e)}")


@router.get("/subreddits/graph-status")
async def get_graph_status(
    current_user: dict = Depends(superadmin_only),
):
    """
    Get the status of the Reddit graph (loaded, node count, etc.)
    """
    from app.services.reddit_graph import get_reddit_graph

    try:
        graph = await get_reddit_graph()
        return {
            "success": True,
            "loaded": graph.loaded,
            "node_count": graph.node_count,
            "source": "map-of-reddit (anvaka/map-of-reddit-data)",
        }
    except Exception as e:
        return {
            "success": False,
            "loaded": False,
            "error": str(e),
        }


# =============================================================================
# BROWSER SERVICE STATUS
# =============================================================================

@router.get("/browser-service/status")
async def get_browser_service_status(
    current_user: dict = Depends(superadmin_only),
):
    """
    Check if the growth browser service is running and reachable.
    """
    import httpx
    from app.core.config import settings

    browser_url = settings.GROWTH_BROWSER_SERVICE_URL
    novnc_url = settings.GROWTH_NOVNC_URL

    if not browser_url:
        return {
            "success": False,
            "configured": False,
            "message": "GROWTH_BROWSER_SERVICE_URL not configured. Set it in .env",
            "browser_url": None,
            "novnc_url": novnc_url,
        }

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{browser_url.rstrip('/')}/health")
            if response.status_code == 200:
                return {
                    "success": True,
                    "configured": True,
                    "running": True,
                    "browser_url": browser_url,
                    "novnc_url": novnc_url,
                    "message": "Browser service is running",
                }
            else:
                return {
                    "success": False,
                    "configured": True,
                    "running": False,
                    "browser_url": browser_url,
                    "novnc_url": novnc_url,
                    "message": f"Browser service returned status {response.status_code}",
                }
    except httpx.ConnectError:
        return {
            "success": False,
            "configured": True,
            "running": False,
            "browser_url": browser_url,
            "novnc_url": novnc_url,
            "message": "Cannot connect to browser service. Start with: docker-compose up growth-browser-service",
        }
    except Exception as e:
        return {
            "success": False,
            "configured": True,
            "running": False,
            "browser_url": browser_url,
            "novnc_url": novnc_url,
            "message": f"Error checking browser service: {str(e)}",
        }


# =============================================================================
# GROWTH WORKER STATUS & CONTROL ENDPOINTS
# =============================================================================

@router.get("/worker/status")
async def get_growth_worker_status(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Get the status of the growth worker.

    Returns:
    - running: Whether the worker is actively processing tasks
    - heartbeat: Last heartbeat timestamp
    - tasks_processed: Total tasks completed successfully
    - tasks_failed: Total tasks that failed
    - queue_stats: Breakdown of pending tasks by status and type
    """
    from app.services.growth_worker_executor import get_worker_status, get_task_queue_stats

    business_profile_id = _scoped_business_profile_id(current_user)
    worker_status = get_worker_status()
    queue_stats = await get_task_queue_stats(business_profile_id)

    return {
        "success": True,
        "worker": worker_status,
        "queue": queue_stats,
    }


@router.get("/worker/activity")
async def get_growth_worker_activity(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Normalized activity payload for Live indicators across ops domains.

    Cached for ~10s per business profile because the frontend polls this
    endpoint every 15s × N open tabs and the underlying queue stats only
    change at task transitions.
    """
    from app.core.cache import cache_get_json, cache_set_json
    from app.services.growth_worker_executor import get_worker_status, get_task_queue_stats

    business_profile_id = _scoped_business_profile_id(current_user)
    cache_key = f"growth_worker_activity:{business_profile_id or 'global'}"
    cached = await cache_get_json(cache_key)
    if cached is not None:
        return cached

    worker_status = get_worker_status()
    queue_stats = await get_task_queue_stats(business_profile_id)
    tasks_pending = int(queue_stats.get("total_pending") or 0)
    tasks_running = int(queue_stats.get("total_running") or 0)
    has_activity = bool(tasks_pending > 0 or tasks_running > 0)

    payload = {
        "success": True,
        "has_activity": has_activity,
        "tasks_pending": tasks_pending,
        "tasks_running": tasks_running,
        "currently_executing": has_activity,
        "queued_tasks": queue_stats.get("pending_by_type", {}),
        "last_tick": worker_status.get("heartbeat"),
        "last_error": worker_status.get("last_error"),
        "worker": worker_status,
        "queue": queue_stats,
    }
    # 10s TTL — fresh enough for a Live indicator, kills repeat polling.
    await cache_set_json(cache_key, payload, ttl=10)
    return payload


@router.get("/ops/status", response_model=GrowthOpsStatusResponse)
async def get_growth_ops_status(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Unified GrowthOps status payload for DesktopSplitView.

    Includes:
    - Pipeline lane counts (signals + lead stages)
    - Worker sections (radar, experiment, growth monitor)
    - Recent unified activity list
    """
    from app.services.growth_worker_executor import get_worker_status

    business_profile_id = _scoped_business_profile_id(current_user)

    # Pipeline counts
    signals_count_q = await db.execute(
        select(func.count()).select_from(DemandSignal).where(
            and_(
                DemandSignal.business_profile_id == business_profile_id,
                DemandSignal.dismissed.is_(False),
                or_(DemandSignal.lead_id.is_(None), DemandSignal.stage == PipelineStage.SIGNAL.value),
            )
        )
    )
    signals_count = int(signals_count_q.scalar() or 0)

    lead_stage_rows = await db.execute(
        select(GrowthLead.stage, func.count(GrowthLead.id))
        .where(GrowthLead.business_profile_id == business_profile_id)
        .group_by(GrowthLead.stage)
    )
    lead_stage_counts = {str(stage or "").lower(): int(count) for stage, count in lead_stage_rows.fetchall()}

    pipeline_counts = {
        "signals": signals_count,
        "qualified": lead_stage_counts.get("qualified", 0),
        "contacted": lead_stage_counts.get("contacted", 0),
        "engaged": lead_stage_counts.get("engaged", 0),
        "demo": lead_stage_counts.get("demo", 0),
        "converted": lead_stage_counts.get("converted", 0) + lead_stage_counts.get("closed_won", 0),
        "lost": lead_stage_counts.get("lost", 0) + lead_stage_counts.get("closed_lost", 0),
    }

    worker_status = get_worker_status()
    now_utc = datetime.utcnow()
    since_24h = now_utc - timedelta(hours=24)

    radar_queued_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type.in_(RADAR_WORKER_TASK_TYPES),
                GrowthWorkerTask.status == "pending",
            )
        )
    )
    radar_active_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type.in_(RADAR_WORKER_TASK_TYPES),
                GrowthWorkerTask.status.in_(["leased", "running"]),
            )
        )
    )
    radar_completed_24h_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type.in_(RADAR_WORKER_TASK_TYPES),
                GrowthWorkerTask.status == "completed",
                GrowthWorkerTask.updated_at >= since_24h,
            )
        )
    )
    radar_failed_24h_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type.in_(RADAR_WORKER_TASK_TYPES),
                GrowthWorkerTask.status == "failed",
                GrowthWorkerTask.updated_at >= since_24h,
            )
        )
    )

    experiment_queued_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type == "experiment_run",
                GrowthWorkerTask.status == "pending",
            )
        )
    )
    experiment_active_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type == "experiment_run",
                GrowthWorkerTask.status.in_(["leased", "running"]),
            )
        )
    )
    experiment_completed_24h_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type == "experiment_run",
                GrowthWorkerTask.status == "completed",
                GrowthWorkerTask.updated_at >= since_24h,
            )
        )
    )
    experiment_failed_24h_q = await db.execute(
        select(func.count()).select_from(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type == "experiment_run",
                GrowthWorkerTask.status == "failed",
                GrowthWorkerTask.updated_at >= since_24h,
            )
        )
    )

    latest_metric_q = await db.execute(
        select(GrowthMetric)
        .where(GrowthMetric.business_profile_id == business_profile_id)
        .order_by(desc(GrowthMetric.date))
        .limit(1)
    )
    prev_metric_q = await db.execute(
        select(GrowthMetric)
        .where(GrowthMetric.business_profile_id == business_profile_id)
        .order_by(desc(GrowthMetric.date))
        .offset(1)
        .limit(1)
    )
    latest_metric = latest_metric_q.scalar_one_or_none()
    prev_metric = prev_metric_q.scalar_one_or_none()

    conversion_delta = 0
    if latest_metric and prev_metric:
        conversion_delta = int((latest_metric.conversions or 0) - (prev_metric.conversions or 0))

    radar_active_task_q = await db.execute(
        select(GrowthWorkerTask)
        .where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type.in_(RADAR_WORKER_TASK_TYPES),
                GrowthWorkerTask.status.in_(["leased", "running"]),
            )
        )
        .order_by(desc(GrowthWorkerTask.updated_at), desc(GrowthWorkerTask.created_at))
        .limit(1)
    )
    radar_active_task = radar_active_task_q.scalar_one_or_none()

    experiment_active_task_q = await db.execute(
        select(GrowthWorkerTask)
        .where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.task_type == "experiment_run",
                GrowthWorkerTask.status.in_(["leased", "running"]),
            )
        )
        .order_by(desc(GrowthWorkerTask.updated_at), desc(GrowthWorkerTask.created_at))
        .limit(1)
    )
    experiment_active_task = experiment_active_task_q.scalar_one_or_none()

    workers = {
        "radar": GrowthOpsWorkerSectionResponse(
            running=bool(worker_status.get("running")),
            last_tick=worker_status.get("heartbeat"),
            last_error=worker_status.get("last_error"),
            queued=int(radar_queued_q.scalar() or 0),
            active=int(radar_active_q.scalar() or 0),
            completed_24h=int(radar_completed_24h_q.scalar() or 0),
            failed_24h=int(radar_failed_24h_q.scalar() or 0),
            active_task=(
                {
                    "id": str(radar_active_task.id),
                    "task_type": radar_active_task.task_type,
                    "status": radar_active_task.status,
                    "topic_id": str(radar_active_task.topic_id) if radar_active_task.topic_id else None,
                    "platform": radar_active_task.platform,
                    "updated_at": radar_active_task.updated_at.isoformat() if radar_active_task.updated_at else None,
                }
                if radar_active_task
                else None
            ),
        ),
        "experiment": GrowthOpsWorkerSectionResponse(
            running=bool(worker_status.get("running")),
            last_tick=worker_status.get("heartbeat"),
            last_error=worker_status.get("last_error"),
            queued=int(experiment_queued_q.scalar() or 0),
            active=int(experiment_active_q.scalar() or 0),
            completed_24h=int(experiment_completed_24h_q.scalar() or 0),
            failed_24h=int(experiment_failed_24h_q.scalar() or 0),
            active_task=(
                {
                    "id": str(experiment_active_task.id),
                    "task_type": experiment_active_task.task_type,
                    "status": experiment_active_task.status,
                    "experiment_id": str(experiment_active_task.experiment_id) if experiment_active_task.experiment_id else None,
                    "updated_at": experiment_active_task.updated_at.isoformat() if experiment_active_task.updated_at else None,
                }
                if experiment_active_task
                else None
            ),
        ),
        "monitor": GrowthOpsWorkerSectionResponse(
            running=True if latest_metric else False,
            last_tick=latest_metric.created_at.isoformat() if latest_metric and latest_metric.created_at else None,
            last_error=None,
            queued=0,
            active=0,
            completed_24h=int(latest_metric.conversions or 0) if latest_metric else 0,
            failed_24h=0,
            milestones={
                "signals_today": int(latest_metric.signals_captured or 0) if latest_metric else 0,
                "qualified_today": int(latest_metric.leads_qualified or 0) if latest_metric else 0,
                "conversion_delta": conversion_delta,
            },
        ),
    }

    recent_tasks_q = await db.execute(
        select(GrowthWorkerTask).order_by(desc(GrowthWorkerTask.updated_at), desc(GrowthWorkerTask.created_at)).limit(25)
    )
    recent_tasks = recent_tasks_q.scalars().all()

    recent_activity: List[GrowthOpsRecentActivityItem] = []
    for task in recent_tasks:
        source_worker = "monitor"
        if task.task_type in RADAR_WORKER_TASK_TYPES:
            source_worker = "radar"
        elif task.task_type == "experiment_run":
            source_worker = "experiment"

        entity_type = "monitor_event"
        entity_id: Optional[str] = None
        if task.lead_id:
            entity_type = "lead"
            entity_id = str(task.lead_id)
        elif task.signal_id:
            entity_type = "signal"
            entity_id = str(task.signal_id)
        elif task.experiment_id:
            entity_type = "experiment"
            entity_id = str(task.experiment_id)
        elif task.topic_id:
            entity_type = "topic"
            entity_id = str(task.topic_id)

        timestamp = task.updated_at or task.completed_at or task.started_at or task.created_at
        recent_activity.append(
            GrowthOpsRecentActivityItem(
                id=str(task.id),
                source_worker=source_worker,
                entity_type=entity_type,
                entity_id=entity_id,
                stage=None,
                status=task.status,
                title=f"{task.task_type.replace('_', ' ')}",
                timestamp=timestamp.isoformat() if timestamp else None,
                metadata={
                    "platform": task.platform,
                    "prompt_name": task.prompt_name,
                    "conversion_delta": conversion_delta,
                },
            )
        )
    return GrowthOpsStatusResponse(
        success=True,
        pipeline_counts=pipeline_counts,
        workers=workers,
        recent_activity=recent_activity[:15],
    )


@router.get("/ops/worker-tasks", response_model=GrowthOpsWorkerTasksResponse)
async def get_growth_ops_worker_tasks(
    worker: str = Query("radar"),
    status: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Lightweight worker-task feed for GrowthOps popover tabs.
    """
    worker_key = (worker or "").strip().lower()
    business_profile_id = _scoped_business_profile_id(current_user)
    task_type_map = {
        "radar": list(RADAR_WORKER_TASK_TYPES),
        "signal": list(SIGNAL_WORKER_TASK_TYPES),
        "research": [GrowthTaskType.COMPANY_RESEARCH.value],
        "experiment": ["experiment_run"],
        "monitor": ["growth_overview_update", "overview_update", "monitor_update"],
    }
    task_types = task_type_map.get(worker_key)
    if not task_types:
        raise HTTPException(status_code=400, detail="Invalid worker. Expected one of: signal, radar, research, experiment, monitor")

    query = select(GrowthWorkerTask).where(
        and_(
            GrowthWorkerTask.business_profile_id == business_profile_id,
            GrowthWorkerTask.task_type.in_(task_types),
        )
    )
    if status:
        query = query.where(GrowthWorkerTask.status == status)

    query = query.order_by(desc(GrowthWorkerTask.updated_at), desc(GrowthWorkerTask.created_at)).limit(limit)
    result = await db.execute(query)
    tasks = result.scalars().all()

    stale_changed = False
    for task in tasks:
        stale_changed = await _mark_stale_growth_worker_task_if_needed(db, task) or stale_changed
    if stale_changed:
        await db.commit()

    payload: List[Dict[str, Any]] = []
    for task in tasks:
        payload.append(
            {
                "id": str(task.id),
                "task_type": task.task_type,
                "status": task.status,
                "platform": task.platform,
                "topic_id": str(task.topic_id) if task.topic_id else None,
                "lead_id": str(task.lead_id) if task.lead_id else None,
                "signal_id": str(task.signal_id) if task.signal_id else None,
                "experiment_id": str(task.experiment_id) if task.experiment_id else None,
                "attempt_count": task.attempt_count,
                "max_attempts": task.max_attempts,
                "last_error": task.last_error,
                "created_at": task.created_at.isoformat() if task.created_at else None,
                "started_at": task.started_at.isoformat() if task.started_at else None,
                "completed_at": task.completed_at.isoformat() if task.completed_at else None,
                "updated_at": task.updated_at.isoformat() if task.updated_at else None,
            }
        )

    return GrowthOpsWorkerTasksResponse(success=True, worker=worker_key, count=len(payload), tasks=payload)


@router.post("/worker/start")
async def start_growth_worker_endpoint(
    current_user: dict = Depends(superadmin_only),
):
    """
    Start the growth worker if not already running.

    The worker will poll for pending tasks and execute them.
    """
    from app.services.growth_worker_executor import start_growth_worker, get_worker_status

    already_running = bool(get_worker_status().get("running"))
    await start_growth_worker()

    return {
        "success": True,
        "message": "Growth worker is already running" if already_running else "Growth worker started",
    }


@router.post("/worker/stop")
async def stop_growth_worker_endpoint(
    current_user: dict = Depends(superadmin_only),
):
    """
    Stop the growth worker gracefully.

    The worker will finish its current task before stopping.
    """
    from app.services.growth_worker_executor import stop_growth_worker

    await stop_growth_worker()

    return {"success": True, "message": "Growth worker stopped"}


@router.get("/worker/tasks")
async def list_growth_worker_tasks(
    status: Optional[str] = None,
    task_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    List growth worker tasks with optional filtering.

    Parameters:
    - status: Filter by task status (pending, leased, running, completed, failed)
    - task_type: Filter by task type (radar_scan, lead_enrichment, etc.)
    - limit: Max tasks to return (default 50)
    - offset: Pagination offset
    """
    from app.models.growth import GrowthWorkerTask
    business_profile_id = _scoped_business_profile_id(current_user)

    query = select(GrowthWorkerTask).where(GrowthWorkerTask.business_profile_id == business_profile_id)

    if status:
        query = query.where(GrowthWorkerTask.status == status)
    if task_type:
        query = query.where(GrowthWorkerTask.task_type == task_type)

    query = query.order_by(GrowthWorkerTask.created_at.desc()).limit(limit).offset(offset)

    result = await db.execute(query)
    tasks = result.scalars().all()

    return {
        "success": True,
        "count": len(tasks),
        "tasks": [
            {
                "id": str(t.id),
                "task_type": t.task_type,
                "status": t.status,
                "platform": t.platform,
                "prompt_name": t.prompt_name,
                "keyword": (t.config or {}).get("keyword"),
                "subreddit": (t.config or {}).get("subreddit"),
                "group_name": ((t.config or {}).get("group") or {}).get("name") if isinstance((t.config or {}).get("group"), dict) else None,
                "topic_id": str(t.topic_id) if t.topic_id else None,
                "lead_id": str(t.lead_id) if t.lead_id else None,
                "attempt_count": t.attempt_count,
                "max_attempts": t.max_attempts,
                "last_error": t.last_error,
                "signals_captured": t.signals_captured,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "started_at": t.started_at.isoformat() if t.started_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                "leased_by": t.leased_by,
            }
            for t in tasks
        ],
    }


@router.get("/worker/tasks/{task_id}/ext-card", response_model=GrowthWorkerTaskCardResponse)
async def get_growth_worker_task_card(
    task_id: UUID,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="growth worker task card",
    )
    if scope is None:
        raise HTTPException(status_code=500, detail="Missing growth business scope")
    business_profile_id = scope.business_profile_id
    result = await db.execute(
        select(GrowthWorkerTask).where(
            and_(
                GrowthWorkerTask.id == task_id,
                GrowthWorkerTask.business_profile_id == business_profile_id,
            )
        )
    )
    task = result.scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail="Growth worker task not found")

    if await _mark_stale_growth_worker_task_if_needed(db, task):
        await db.commit()

    signal_models: list[DemandSignal] = []
    experiment: GrowthExperiment | None = None
    artifact: GrowthArtifact | None = None
    if str(task.status or "").strip().lower() == GrowthTaskStatus.COMPLETED.value:
        result_payload = dict(task.result or {})
        if task.task_type == GrowthTaskType.ADHOC_RADAR_SEARCH.value:
            signal_ids: list[UUID] = []
            for raw_id in result_payload.get("signal_ids") or []:
                try:
                    signal_ids.append(UUID(str(raw_id)))
                except Exception:
                    continue
            if signal_ids:
                signal_result = await db.execute(
                    select(DemandSignal).where(
                        and_(
                            DemandSignal.id.in_(signal_ids),
                            DemandSignal.business_profile_id == business_profile_id,
                        )
                    )
                )
                signal_models = list(signal_result.scalars().all())
        elif task.task_type == GrowthTaskType.EXPERIMENT_RUN.value and task.experiment_id:
            experiment_result = await db.execute(
                select(GrowthExperiment).where(
                    and_(
                        GrowthExperiment.id == task.experiment_id,
                        GrowthExperiment.business_profile_id == business_profile_id,
                    )
                )
            )
            experiment = experiment_result.scalar_one_or_none()
        elif task.task_type in {GrowthTaskType.ARTIFACT_GENERATION.value, GrowthTaskType.COMPANY_RESEARCH.value} and task.artifact_id:
            artifact_result = await db.execute(
                select(GrowthArtifact).where(
                    and_(
                        GrowthArtifact.id == task.artifact_id,
                        GrowthArtifact.business_profile_id == business_profile_id,
                    )
                )
            )
            artifact = artifact_result.scalar_one_or_none()

    return GrowthWorkerTaskCardResponse(
        success=True,
        task_id=str(task.id),
        task_status=str(task.status or ""),
        card=_growth_worker_runtime_card(
            task,
            signal_models=signal_models,
            experiment=experiment,
            artifact=artifact,
        ),
    )


@router.post("/worker/tasks/{task_id}/retry")
async def retry_growth_worker_task(
    task_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Retry a failed task by resetting its status to pending.
    """
    from app.models.growth import GrowthWorkerTask, GrowthTaskStatus

    result = await db.execute(
        select(GrowthWorkerTask).where(GrowthWorkerTask.id == task_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status not in [GrowthTaskStatus.FAILED.value, GrowthTaskStatus.CANCELLED.value]:
        raise HTTPException(status_code=400, detail=f"Cannot retry task with status: {task.status}")

    task.status = GrowthTaskStatus.PENDING.value
    task.attempt_count = 0
    task.last_error = None
    task.lease_id = None
    task.leased_by = None
    task.lease_expires_at = None

    await db.commit()

    # Best-effort sync to Ops Task feed (if the task was created with business_profile_id).
    try:
        from app.services.growth_ops_task_sync import ensure_growth_ops_task
        raw_bp = (task.config or {}).get("business_profile_id")
        bp_id = UUID(str(raw_bp)) if raw_bp else None
        ops_task_id = await ensure_growth_ops_task(
            db,
            business_profile_id=bp_id,
            growth_worker_task_id=task.id,
            growth_task_type=task.task_type,
            growth_status=task.status,
            platform=task.platform,
            prompt_name=task.prompt_name,
            topic_id=task.topic_id,
            lead_id=task.lead_id,
            signal_id=task.signal_id,
            experiment_id=task.experiment_id,
            config=task.config or {},
        )
        if ops_task_id:
            task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            await db.commit()
    except Exception:
        pass

    return {"success": True, "message": f"Task {task_id} queued for retry"}


@router.delete("/worker/tasks/{task_id}")
async def cancel_growth_worker_task(
    task_id: UUID,
    force: bool = Query(False, description="Force cancel even if running"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Cancel a pending, failed, or running task.
    Use force=true to cancel running tasks.
    """
    from app.models.growth import GrowthWorkerTask, GrowthTaskStatus

    result = await db.execute(
        select(GrowthWorkerTask).where(GrowthWorkerTask.id == task_id)
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status in [GrowthTaskStatus.LEASED.value, GrowthTaskStatus.RUNNING.value] and not force:
        raise HTTPException(status_code=400, detail="Cannot cancel a running task. Use force=true to override.")

    task.status = GrowthTaskStatus.CANCELLED.value
    await db.commit()

    # Best-effort sync CANCELLED -> rejected
    try:
        from app.services.growth_ops_task_sync import ensure_growth_ops_task
        raw_bp = (task.config or {}).get("business_profile_id")
        bp_id = UUID(str(raw_bp)) if raw_bp else None
        ops_task_id = await ensure_growth_ops_task(
            db,
            business_profile_id=bp_id,
            growth_worker_task_id=task.id,
            growth_task_type=task.task_type,
            growth_status=task.status,
            platform=task.platform,
            prompt_name=task.prompt_name,
            topic_id=task.topic_id,
            lead_id=task.lead_id,
            signal_id=task.signal_id,
            experiment_id=task.experiment_id,
            config=task.config or {},
        )
        if ops_task_id:
            task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
            await db.commit()
    except Exception:
        pass

    return {"success": True, "message": f"Task {task_id} cancelled"}


@router.post("/worker/tasks/cancel-all")
async def cancel_all_growth_worker_tasks(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Cancel all pending and running radar tasks.
    """
    from app.models.growth import GrowthWorkerTask, GrowthTaskStatus
    from sqlalchemy import update

    business_profile_id = _scoped_business_profile_id(current_user)

    # Cancel all pending and running tasks
    result = await db.execute(
        update(GrowthWorkerTask)
        .where(
            and_(
                GrowthWorkerTask.business_profile_id == business_profile_id,
                GrowthWorkerTask.status.in_([
                    GrowthTaskStatus.PENDING.value,
                    GrowthTaskStatus.RUNNING.value,
                    GrowthTaskStatus.LEASED.value,
                ]),
            )
        )
        .values(status=GrowthTaskStatus.CANCELLED.value)
        .returning(GrowthWorkerTask.id)
    )
    cancelled_ids = result.scalars().all()
    await db.commit()

    # Best-effort sync for each cancelled task (only if it had ops linkage in config).
    # Avoid failing the endpoint if sync has issues.
    try:
        from app.services.growth_ops_task_sync import ensure_growth_ops_task
        for tid in cancelled_ids:
            row = await db.execute(select(GrowthWorkerTask).where(GrowthWorkerTask.id == tid))
            task = row.scalar_one_or_none()
            if not task:
                continue
            raw_bp = (task.config or {}).get("business_profile_id")
            bp_id = UUID(str(raw_bp)) if raw_bp else None
            ops_task_id = await ensure_growth_ops_task(
                db,
                business_profile_id=bp_id,
                growth_worker_task_id=task.id,
                growth_task_type=task.task_type,
                growth_status=task.status,
                platform=task.platform,
                prompt_name=task.prompt_name,
                topic_id=task.topic_id,
                lead_id=task.lead_id,
                signal_id=task.signal_id,
                experiment_id=task.experiment_id,
                config=task.config or {},
            )
            if ops_task_id:
                task.config = {**(task.config or {}), "ops_task_id": str(ops_task_id)}
        await db.commit()
    except Exception:
        pass

    return {
        "success": True,
        "message": f"Cancelled {len(cancelled_ids)} tasks",
        "cancelled_count": len(cancelled_ids)
    }


# =============================================================================
# PROMPTS MANAGEMENT ENDPOINTS
# =============================================================================

@router.get("/prompts")
async def list_prompts(
    current_user: dict = Depends(superadmin_only),
):
    """
    List all available research prompts organized by platform.

    Prompts are loaded from YAML files in the prompts directory.
    """
    from app.services.growth_prompt_loader import get_prompt_loader

    loader = get_prompt_loader()
    platforms = loader.get_platforms()

    result = {}
    for platform in platforms:
        prompt_types = loader.get_prompt_types(platform)
        result[platform] = {}
        for prompt_type in prompt_types:
            template = loader.get_raw_template(platform, prompt_type)
            if template:
                result[platform][prompt_type] = {
                    "name": template.get("name", ""),
                    "description": template.get("description", ""),
                    "platform": template.get("platform", platform),
                    "estimated_duration_seconds": template.get("estimated_duration_seconds", 120),
                    "requires_auth": template.get("requires_auth", False),
                    # Don't include full prompt in list view - it can be large
                    "prompt_preview": template.get("prompt", "")[:200] + "..." if len(template.get("prompt", "")) > 200 else template.get("prompt", ""),
                }

    return {
        "success": True,
        "platforms": platforms,
        "prompts": result,
    }


@router.get("/prompts/{platform}/{prompt_type}")
async def get_prompt_template(
    platform: str,
    prompt_type: str,
    current_user: dict = Depends(superadmin_only),
):
    """
    Get a specific prompt template with full content.

    Args:
        platform: Platform name (e.g., 'reddit', 'twitter')
        prompt_type: Prompt type (e.g., 'signal_search', 'community_analysis')
    """
    from app.services.growth_prompt_loader import get_prompt_loader

    loader = get_prompt_loader()
    template = loader.get_raw_template(platform, prompt_type)

    if not template:
        raise HTTPException(status_code=404, detail=f"Prompt not found: {platform}/{prompt_type}")

    return {
        "success": True,
        "platform": platform,
        "prompt_type": prompt_type,
        "template": template,
    }


@router.post("/prompts/preview")
async def preview_prompt(
    platform: str = Query(...),
    prompt_type: str = Query(...),
    variables: dict = {},
    current_user: dict = Depends(superadmin_only),
):
    """
    Preview a prompt with variables substituted.

    Useful for testing prompt templates before running them.
    """
    from app.services.growth_prompt_loader import get_prompt_loader

    loader = get_prompt_loader()
    prompt = loader.get_prompt(platform, prompt_type, **variables)

    if not prompt:
        raise HTTPException(status_code=404, detail=f"Prompt not found or invalid variables: {platform}/{prompt_type}")

    return {
        "success": True,
        "platform": platform,
        "prompt_type": prompt_type,
        "variables": variables,
        "result": {
            "name": prompt.name,
            "description": prompt.description,
            "target_platform": prompt.target_platform,
            "estimated_duration_seconds": prompt.estimated_duration_seconds,
            "requires_auth": prompt.requires_auth,
            "prompt": prompt.prompt,
        },
    }


@router.post("/prompts/reload")
async def reload_prompts(
    current_user: dict = Depends(superadmin_only),
):
    """
    Reload all prompts from YAML files.

    Call this after editing prompt files to pick up changes without restarting.
    """
    from app.services.growth_prompt_loader import get_prompt_loader

    loader = get_prompt_loader()
    loader.reload()

    platforms = loader.get_platforms()
    total_prompts = sum(len(loader.get_prompt_types(p)) for p in platforms)

    return {
        "success": True,
        "message": f"Reloaded {total_prompts} prompts from {len(platforms)} platforms",
        "platforms": platforms,
    }


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def _calculate_daily_metrics(
    db: AsyncSession,
    target_date: date,
    business_profile_id: UUID,
) -> GrowthMetric:
    """Calculate metrics for a specific date."""
    # Count signals created on this date
    signals_result = await db.execute(
        select(func.count()).select_from(DemandSignal).where(
            and_(
                DemandSignal.business_profile_id == business_profile_id,
                func.date(DemandSignal.created_at) == target_date,
                DemandSignal.dismissed.is_(False),
            )
        )
    )
    signals_captured = signals_result.scalar()

    dismissed_result = await db.execute(
        select(func.count()).select_from(DemandSignal).where(
            and_(
                DemandSignal.business_profile_id == business_profile_id,
                func.date(DemandSignal.created_at) == target_date,
                DemandSignal.dismissed.is_(True),
            )
        )
    )
    signals_dismissed = dismissed_result.scalar()

    # Count leads by stage change on this date (from activity_log)
    # For now, just count leads created on this date
    leads_result = await db.execute(
        select(func.count()).select_from(GrowthLead).where(
            and_(
                GrowthLead.business_profile_id == business_profile_id,
                func.date(GrowthLead.created_at) == target_date,
            )
        )
    )
    leads_qualified = leads_result.scalar()

    # Create metric record
    metric = GrowthMetric(
        id=uuid.uuid4(),
        business_profile_id=business_profile_id,
        date=target_date,
        signals_captured=signals_captured or 0,
        signals_dismissed=signals_dismissed or 0,
        leads_qualified=leads_qualified or 0,
        leads_contacted=0,
        leads_engaged=0,
        demos_booked=0,
        conversions=0,
        leads_lost=0,
        by_channel={},
        by_icp={},
    )

    # Calculate conversion rates
    if signals_captured and signals_captured > 0:
        metric.signal_to_qualified_rate = leads_qualified / signals_captured

    db.add(metric)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        try:
            existing_result = await db.execute(
                select(GrowthMetric).where(
                    and_(
                        GrowthMetric.business_profile_id == business_profile_id,
                        GrowthMetric.date == target_date,
                    )
                )
            )
            existing_metric = existing_result.scalar_one_or_none()
            if existing_metric is not None:
                return existing_metric
        except Exception as e:
            logger.warning(
                "Failed to query existing metric for business %s on %s: %s; "
                "returning transient metric payload.",
                business_profile_id,
                target_date,
                str(e),
            )

        # Legacy local databases may still enforce a global unique(date) index.
        # Return the computed metric without persisting so the scorecard can render
        # until the tenant-aware migration is applied.
        logger.warning(
            "Unable to persist growth metric for business %s on %s due to integrity conflict; "
            "returning transient metric payload. Apply the growth metrics tenant index migration.",
            business_profile_id,
            target_date,
        )
        metric.created_at = datetime.utcnow()
        return metric
    except Exception as e:
        logger.error(
            "Failed to calculate/save growth metric for business %s on %s: %s; "
            "returning transient metric payload.",
            business_profile_id,
            target_date,
            str(e),
        )
        metric.created_at = datetime.utcnow()
        return metric
    await db.refresh(metric)
    return metric


# =============================================================================
# HUMAN-AGENT COLLABORATION ENDPOINTS
# =============================================================================

class AgentActionResponse(BaseModel):
    """Response model for agent actions."""
    id: UUID
    action_type: str
    title: str
    description: Optional[str] = None
    target_type: Optional[str] = None
    target_id: Optional[UUID] = None
    payload: Dict[str, Any] = {}
    reasoning: Optional[str] = None
    confidence: float = 0.0
    context: Dict[str, Any] = {}
    status: str
    priority: str = "medium"
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_notes: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ActionReviewRequest(BaseModel):
    """Request for reviewing an action."""
    notes: Optional[str] = Field(None, description="Review notes")


@router.get("/agent-actions")
async def list_agent_actions(
    status: Optional[str] = Query(None, description="Filter by status: pending, approved, rejected, executed, failed"),
    action_type: Optional[str] = Query(None, description="Filter by action type"),
    priority: Optional[str] = Query(None, description="Filter by priority: low, medium, high, urgent"),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    List agent-proposed actions.

    By default returns pending actions that need review.
    """
    from app.models.agent_actions import AgentAction

    query = select(AgentAction)

    conditions = []
    if status:
        conditions.append(AgentAction.status == status)
    else:
        # Default to pending if no status specified
        conditions.append(AgentAction.status == "pending")

    if action_type:
        conditions.append(AgentAction.action_type == action_type)
    if priority:
        conditions.append(AgentAction.priority == priority)

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(AgentAction.created_at)).limit(limit)

    result = await db.execute(query)
    actions = result.scalars().all()

    return [AgentActionResponse.model_validate(a) for a in actions]


@router.get("/agent-actions/{action_id}")
async def get_agent_action(
    action_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a specific agent action by ID."""
    from app.models.agent_actions import AgentAction

    result = await db.execute(
        select(AgentAction).where(AgentAction.id == action_id)
    )
    action = result.scalar_one_or_none()

    if not action:
        raise HTTPException(status_code=404, detail="Action not found")

    return AgentActionResponse.model_validate(action)


@router.post("/agent-actions/{action_id}/approve")
async def approve_agent_action(
    action_id: UUID,
    request: ActionReviewRequest = ActionReviewRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Approve an agent-proposed action.

    Once approved, the action will be queued for execution.
    """
    from app.services.agent_collaboration import approve_action

    reviewer = current_user.get("email", current_user.get("sub", "unknown"))

    try:
        await approve_action(db, action_id, reviewer, request.notes)
        await db.commit()

        return {
            "success": True,
            "action_id": str(action_id),
            "status": "approved",
            "message": "Action approved and queued for execution",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/agent-actions/{action_id}/reject")
async def reject_agent_action(
    action_id: UUID,
    request: ActionReviewRequest = ActionReviewRequest(),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Reject an agent-proposed action.

    The action will not be executed.
    """
    from app.services.agent_collaboration import reject_action

    reviewer = current_user.get("email", current_user.get("sub", "unknown"))

    try:
        await reject_action(db, action_id, reviewer, request.notes)
        await db.commit()

        return {
            "success": True,
            "action_id": str(action_id),
            "status": "rejected",
            "message": "Action rejected",
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/agent-actions/execute-approved")
async def execute_approved_actions(
    limit: int = Query(10, le=50, description="Maximum actions to execute"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Execute approved actions.

    This processes approved actions and executes them (e.g., sending messages, updating leads).
    """
    from app.services.agent_collaboration import execute_approved_actions as execute_actions

    results = await execute_actions(db, limit)
    await db.commit()

    successful = sum(1 for r in results if r.get("success"))
    failed = len(results) - successful

    return {
        "success": True,
        "executed": len(results),
        "successful": successful,
        "failed": failed,
        "results": results,
    }


@router.post("/signals/{signal_id}/suggest-actions")
async def suggest_actions_for_signal(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Get AI-suggested actions for a signal.

    Uses Kimi K2 to analyze the signal and suggest appropriate actions.
    """
    from app.services.agent_collaboration import suggest_actions_for_signal as suggest_actions

    # Verify signal exists
    result = await db.execute(
        select(DemandSignal).where(DemandSignal.id == signal_id)
    )
    signal = result.scalar_one_or_none()

    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    suggestions = await suggest_actions(db, signal_id)

    return {
        "success": True,
        "signal_id": str(signal_id),
        "suggestions": suggestions,
    }


@router.post("/signals/{signal_id}/create-proposed-actions")
async def create_proposed_actions_for_signal(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Create agent actions from AI suggestions for a signal.

    This:
    1. Gets AI suggestions
    2. Creates AgentAction records for each suggestion
    3. Returns the created actions for review
    """
    from app.services.agent_collaboration import suggest_actions_for_signal, propose_action
    from app.models.agent_actions import ActionType

    # Verify signal exists
    result = await db.execute(
        select(DemandSignal).where(DemandSignal.id == signal_id)
    )
    signal = result.scalar_one_or_none()

    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")

    # Get suggestions
    suggestions = await suggest_actions_for_signal(db, signal_id)

    if not suggestions:
        return {
            "success": True,
            "signal_id": str(signal_id),
            "actions_created": 0,
            "message": "No actions suggested",
        }

    # Map action type strings to enum
    action_type_map = {
        "qualify_signal": ActionType.QUALIFY_SIGNAL,
        "dismiss_signal": ActionType.DISMISS_SIGNAL,
        "create_lead": ActionType.CREATE_LEAD,
        "send_linkedin_message": ActionType.SEND_LINKEDIN_MESSAGE,
        "reply_to_thread": ActionType.REPLY_TO_THREAD,
        "send_email": ActionType.SEND_EMAIL,
    }

    created_actions = []
    for suggestion in suggestions:
        action_type_str = suggestion.get("action_type", "").lower()
        action_type = action_type_map.get(action_type_str)

        if not action_type:
            continue

        action = await propose_action(
            session=db,
            action_type=action_type,
            title=suggestion.get("title", f"Action: {action_type_str}"),
            payload=suggestion.get("payload", {}),
            reasoning=suggestion.get("reasoning", ""),
            confidence=suggestion.get("confidence", 0.5),
            target_type="signal",
            target_id=signal_id,
            context={"signal_title": signal.title, "signal_source": signal.source},
            priority=suggestion.get("priority", "medium"),
        )
        created_actions.append(str(action.id))

    await db.commit()

    return {
        "success": True,
        "signal_id": str(signal_id),
        "actions_created": len(created_actions),
        "action_ids": created_actions,
    }


class BatchActionRequest(BaseModel):
    """Request for batch action operations."""
    action_ids: List[UUID] = Field(..., description="List of action IDs to process")
    notes: Optional[str] = Field(None, description="Optional notes for approval")
    reason: Optional[str] = Field(None, description="Optional reason for rejection")


@router.post("/agent-actions/batch-approve")
async def batch_approve_actions(
    request: BatchActionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Approve multiple agent actions at once.
    """
    from app.models.agent_actions import AgentAction, ActionStatus

    reviewer = current_user.get("email", current_user.get("sub", "unknown"))
    now = datetime.utcnow()

    approved = 0
    failed = 0

    for action_id in request.action_ids:
        result = await db.execute(
            select(AgentAction).where(
                AgentAction.id == action_id,
                AgentAction.status == ActionStatus.PENDING.value
            )
        )
        action = result.scalar_one_or_none()

        if action:
            action.status = ActionStatus.APPROVED.value
            action.reviewed_by = reviewer
            action.reviewed_at = now
            action.review_notes = request.notes
            approved += 1
        else:
            failed += 1

    await db.commit()

    return {
        "success": True,
        "approved": approved,
        "failed": failed,
    }


@router.post("/agent-actions/batch-reject")
async def batch_reject_actions(
    request: BatchActionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Reject multiple agent actions at once.
    """
    from app.models.agent_actions import AgentAction, ActionStatus

    reviewer = current_user.get("email", current_user.get("sub", "unknown"))
    now = datetime.utcnow()

    rejected = 0
    failed = 0

    for action_id in request.action_ids:
        result = await db.execute(
            select(AgentAction).where(
                AgentAction.id == action_id,
                AgentAction.status == ActionStatus.PENDING.value
            )
        )
        action = result.scalar_one_or_none()

        if action:
            action.status = ActionStatus.REJECTED.value
            action.reviewed_by = reviewer
            action.reviewed_at = now
            action.review_notes = request.reason
            rejected += 1
        else:
            failed += 1

    await db.commit()

    return {
        "success": True,
        "rejected": rejected,
        "failed": failed,
    }


# =============================================================================
# BROWSER WORKER POOL ENDPOINTS (Multi-worker mode)
# =============================================================================

class WorkerInfoResponse(BaseModel):
    """Response schema for worker information."""
    id: str
    status: str
    task_id: Optional[str]
    task_name: Optional[str]
    platform: Optional[str]
    started_at: Optional[str]
    last_active_at: str
    recording: bool
    stream_clients: int


class WorkerListResponse(BaseModel):
    """Response schema for list of workers."""
    workers: List[WorkerInfoResponse]
    pool_stats: Dict[str, Any]


class GrowthRecordingResponse(BaseModel):
    """Response schema for growth recording information."""
    task_id: str
    video_url: Optional[str]
    trace_url: Optional[str]
    video_size_bytes: int
    trace_size_bytes: int
    created_at: datetime


@router.get("/workers")
async def list_browser_workers(
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """
    List all browser workers and their status.
    Requires the growth-browser-service to be running with worker pool enabled.
    """
    import httpx
    from app.core.config import settings

    browser_service_url = settings.GROWTH_BROWSER_SERVICE_URL
    if not browser_service_url:
        return {"error": "browser_service_not_configured", "workers": [], "pool_stats": {}}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{browser_service_url.rstrip('/')}/workers")
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 400:
                # Worker pool not enabled
                return {"error": "worker_pool_not_enabled", "workers": [], "pool_stats": {}}
            else:
                return {"error": f"browser_service_error_{response.status_code}", "workers": [], "pool_stats": {}}
    except httpx.ConnectError:
        return {"error": "browser_service_unreachable", "workers": [], "pool_stats": {}}
    except Exception as e:
        logger.error(f"Failed to get workers: {e}")
        return {"error": str(e), "workers": [], "pool_stats": {}}


@router.get("/workers/{worker_id}")
async def get_browser_worker(
    worker_id: str,
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Get status of a specific browser worker."""
    import httpx
    from app.core.config import settings

    browser_service_url = settings.GROWTH_BROWSER_SERVICE_URL
    if not browser_service_url:
        raise HTTPException(status_code=400, detail="GROWTH_BROWSER_SERVICE_URL not configured")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{browser_service_url.rstrip('/')}/workers/{worker_id}")
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 404:
                raise HTTPException(status_code=404, detail=f"Worker {worker_id} not found")
            else:
                raise HTTPException(status_code=response.status_code, detail=response.text)
    except httpx.ConnectError:
        raise HTTPException(status_code=503, detail="Browser service unreachable")


@router.delete("/workers/{worker_id}")
async def terminate_browser_worker(
    worker_id: str,
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Force terminate a browser worker."""
    import httpx
    from app.core.config import settings

    browser_service_url = settings.GROWTH_BROWSER_SERVICE_URL
    if not browser_service_url:
        raise HTTPException(status_code=400, detail="GROWTH_BROWSER_SERVICE_URL not configured")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.delete(f"{browser_service_url.rstrip('/')}/workers/{worker_id}")
            if response.status_code == 200:
                return response.json()
            elif response.status_code == 404:
                raise HTTPException(status_code=404, detail=f"Worker {worker_id} not found")
            else:
                raise HTTPException(status_code=response.status_code, detail=response.text)
    except httpx.ConnectError:
        raise HTTPException(status_code=503, detail="Browser service unreachable")


# =============================================================================
# GROWTH RECORDINGS ENDPOINTS
# =============================================================================

@router.get("/recordings", response_model=List[GrowthRecordingResponse])
async def list_growth_recordings(
    current_user: dict = Depends(superadmin_only),
) -> List[Dict[str, Any]]:
    """
    List all growth recordings stored in Supabase.
    Returns recordings with video and trace URLs for playback/download.
    """
    from app.services.supabase_storage import supabase_storage_service

    try:
        recordings = await supabase_storage_service.list_growth_recordings()
        return [
            {
                "task_id": r.task_id,
                "video_url": r.video_url,
                "trace_url": r.trace_url,
                "video_size_bytes": r.video_size_bytes,
                "trace_size_bytes": r.trace_size_bytes,
                "created_at": r.created_at,
            }
            for r in recordings
        ]
    except Exception as e:
        logger.error(f"Failed to list recordings: {e}")
        return []


@router.get("/recordings/{task_id}")
async def get_growth_recording(
    task_id: str,
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Get recording URLs for a specific task."""
    from app.services.supabase_storage import supabase_storage_service

    urls = await supabase_storage_service.get_growth_recording_urls(task_id)
    if not urls.get("video_url") and not urls.get("trace_url"):
        raise HTTPException(status_code=404, detail=f"Recording not found for task {task_id}")

    return {
        "task_id": task_id,
        "video_url": urls.get("video_url"),
        "trace_url": urls.get("trace_url"),
    }


@router.delete("/recordings/{task_id}")
async def delete_growth_recording(
    task_id: str,
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Delete a growth recording (video + trace) from Supabase."""
    from app.services.supabase_storage import supabase_storage_service

    success = await supabase_storage_service.delete_growth_recording(task_id)
    return {"deleted": success, "task_id": task_id}


@router.delete("/recordings")
async def delete_all_growth_recordings(
    confirm: bool = Query(False, description="Must be True to confirm deletion"),
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Delete all growth recordings. Requires confirm=True."""
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail="Must set confirm=True to delete all recordings"
        )

    from app.services.supabase_storage import supabase_storage_service

    recordings = await supabase_storage_service.list_growth_recordings()
    deleted = 0
    failed = 0

    for recording in recordings:
        success = await supabase_storage_service.delete_growth_recording(recording.task_id)
        if success:
            deleted += 1
        else:
            failed += 1

    return {
        "deleted": deleted,
        "failed": failed,
        "total": len(recordings),
    }


@router.get("/active-tasks")
async def get_active_growth_tasks(
    current_user: dict = Depends(superadmin_only),
) -> Dict[str, Any]:
    """Get currently active growth tasks and their worker assignments."""
    from app.services.growth_worker_executor import GROWTH_ACTIVE_TASK_WORKERS

    return {
        "active_tasks": [
            {
                "task_id": task_id,
                **task_info,
                "started_at": task_info.get("started_at").isoformat() if task_info.get("started_at") else None,
            }
            for task_id, task_info in GROWTH_ACTIVE_TASK_WORKERS.items()
        ],
        "count": len(GROWTH_ACTIVE_TASK_WORKERS),
    }


# =============================================================================
# ANALYSIS WORKER / INSIGHTS ENDPOINTS
# =============================================================================

@router.get("/analysis/status", response_model=AnalysisWorkerStatusResponse)
async def get_analysis_worker_status(
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Get the current status of the analysis worker.
    Used by the frontend to display real-time worker status.
    """
    # Count tasks by status - extract scalar values immediately (can only be consumed once)
    queued_result = await db.execute(
        select(func.count()).select_from(GrowthAnalysisTask)
        .where(GrowthAnalysisTask.current_step == AnalysisStep.QUEUED.value)
    )
    queued_count = queued_result.scalar() or 0

    processing_result = await db.execute(
        select(func.count()).select_from(GrowthAnalysisTask)
        .where(GrowthAnalysisTask.current_step.in_([
            AnalysisStep.LOADING_CONTEXT.value,
            AnalysisStep.LOADING_PLAYBOOK.value,
            AnalysisStep.ANALYZING.value,
            AnalysisStep.GENERATING_RESPONSE.value,
            AnalysisStep.STORING.value,
        ]))
    )
    processing_count = processing_result.scalar() or 0

    completed_result = await db.execute(
        select(func.count()).select_from(GrowthAnalysisTask)
        .where(GrowthAnalysisTask.current_step == AnalysisStep.COMPLETED.value)
    )
    completed_count = completed_result.scalar() or 0

    failed_result = await db.execute(
        select(func.count()).select_from(GrowthAnalysisTask)
        .where(GrowthAnalysisTask.current_step == AnalysisStep.FAILED.value)
    )
    failed_count = failed_result.scalar() or 0

    # Get latest active task for current step info
    latest_active = await db.execute(
        select(GrowthAnalysisTask)
        .where(GrowthAnalysisTask.current_step.notin_([
            AnalysisStep.QUEUED.value,
            AnalysisStep.COMPLETED.value,
            AnalysisStep.FAILED.value,
        ]))
        .order_by(desc(GrowthAnalysisTask.started_at))
        .limit(1)
    )
    active_task = latest_active.scalar_one_or_none()

    return {
        "is_running": processing_count > 0,
        "current_step": active_task.current_step if active_task else None,
        "step_message": active_task.step_message if active_task else None,
        "queued_count": queued_count,
        "processing_count": processing_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
    }


@router.get("/projects/{project_id}/analysis-config", response_model=AnalysisConfigResponse)
async def get_analysis_config(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get analysis configuration for a project."""
    result = await db.execute(
        select(GrowthAnalysisConfig).where(GrowthAnalysisConfig.project_id == project_id)
    )
    config = result.scalar_one_or_none()

    if not config:
        # Return default config (not yet created)
        return {
            "id": uuid.uuid4(),  # Placeholder
            "project_id": project_id,
            "enabled": True,
            "min_engagement_score": 0,
            "required_keywords": [],
            "excluded_keywords": [],
            "analyze_pain_points": True,
            "analyze_competitors": True,
            "analyze_trends": True,
            "generate_responses": True,
            "use_playbook": True,
            "playbook_id": None,
            "model_name": "anthropic/claude-sonnet-4-5",
            "temperature": 0.7,
            "max_tokens": 4096,
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
        }

    return config


@router.post("/projects/{project_id}/analysis-config", response_model=AnalysisConfigResponse)
async def create_or_update_analysis_config(
    project_id: UUID,
    config_data: AnalysisConfigCreate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Create or update analysis configuration for a project."""
    # Check project exists
    project_result = await db.execute(
        select(GrowthProject).where(GrowthProject.id == project_id)
    )
    if not project_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    # Check for existing config
    result = await db.execute(
        select(GrowthAnalysisConfig).where(GrowthAnalysisConfig.project_id == project_id)
    )
    config = result.scalar_one_or_none()

    if config:
        # Update existing
        for field, value in config_data.model_dump().items():
            setattr(config, field, value)
        config.updated_at = datetime.utcnow()
    else:
        # Create new
        config = GrowthAnalysisConfig(
            project_id=project_id,
            **config_data.model_dump()
        )
        db.add(config)

    await db.commit()
    await db.refresh(config)
    return config


@router.patch("/projects/{project_id}/analysis-config", response_model=AnalysisConfigResponse)
async def patch_analysis_config(
    project_id: UUID,
    config_data: AnalysisConfigUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Partially update analysis configuration for a project."""
    result = await db.execute(
        select(GrowthAnalysisConfig).where(GrowthAnalysisConfig.project_id == project_id)
    )
    config = result.scalar_one_or_none()

    if not config:
        raise HTTPException(status_code=404, detail="Analysis config not found. Create it first with POST.")

    for field, value in config_data.model_dump(exclude_unset=True).items():
        setattr(config, field, value)

    config.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(config)
    return config


@router.get("/insights", response_model=List[InsightResponse])
async def list_insights(
    project_id: Optional[UUID] = Query(None, description="Filter by project"),
    signal_id: Optional[UUID] = Query(None, description="Filter by signal"),
    recommended_action: Optional[str] = Query(None, description="Filter by action: respond, qualify, monitor, ignore"),
    min_intent_score: Optional[int] = Query(None, description="Minimum intent score (0-100)"),
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List insights with filters."""
    query = select(GrowthInsight)

    conditions = []
    if project_id:
        conditions.append(GrowthInsight.project_id == project_id)
    if signal_id:
        conditions.append(GrowthInsight.signal_id == signal_id)
    if recommended_action:
        conditions.append(GrowthInsight.recommended_action == recommended_action)
    if min_intent_score is not None:
        conditions.append(GrowthInsight.intent_score >= min_intent_score)

    if conditions:
        query = query.where(and_(*conditions))

    query = query.order_by(desc(GrowthInsight.created_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/insights/{insight_id}", response_model=InsightResponse)
async def get_insight(
    insight_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get a single insight by ID."""
    result = await db.execute(
        select(GrowthInsight).where(GrowthInsight.id == insight_id)
    )
    insight = result.scalar_one_or_none()
    if not insight:
        raise HTTPException(status_code=404, detail="Insight not found")
    return insight


@router.get("/signals/{signal_id}/insight", response_model=InsightResponse)
async def get_signal_insight(
    signal_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Get the insight for a specific signal."""
    result = await db.execute(
        select(GrowthInsight).where(GrowthInsight.signal_id == signal_id)
    )
    insight = result.scalar_one_or_none()
    if not insight:
        raise HTTPException(status_code=404, detail="No insight found for this signal")
    return insight


@router.post("/insights/analyze", response_model=Dict[str, Any])
async def analyze_signals(
    request: AnalyzeSignalsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """
    Enqueue signals for analysis.

    Two execution modes:
    - inline (default): process immediately in request flow
    - queue: enqueue GrowthAnalysisTask rows for queue worker
    """
    mode = (request.mode or "inline").strip().lower()
    if mode not in {"inline", "queue"}:
        raise HTTPException(status_code=400, detail="Invalid mode. Expected 'inline' or 'queue'.")

    # Validate signals exist
    result = await db.execute(
        select(DemandSignal).where(DemandSignal.id.in_(request.signal_ids))
    )
    signals = result.scalars().all()

    if not signals:
        raise HTTPException(status_code=404, detail="No signals found")

    if mode == "queue":
        from app.services.analysis_queue_worker import enqueue_analysis
        from app.models.growth import GrowthAnalysisTask, QueueStatus

        # Check for existing pending/processing tasks to avoid duplicates
        existing_result = await db.execute(
            select(GrowthAnalysisTask.signal_id)
            .where(
                GrowthAnalysisTask.signal_id.in_([s.id for s in signals]),
                GrowthAnalysisTask.status.in_([QueueStatus.PENDING.value, QueueStatus.PROCESSING.value])
            )
        )
        existing_signal_ids = {row[0] for row in existing_result}

        # Enqueue tasks for signals not already queued
        tasks_created = []
        for signal in signals:
            if signal.id not in existing_signal_ids:
                task = enqueue_analysis(
                    db,
                    signal_id=signal.id,
                    project_id=signal.project_id,
                    priority=0,
                    business_profile_id=signal.business_profile_id,
                )
                tasks_created.append(task)

        await db.commit()

        return {
            "success": True,
            "mode": "queue",
            "message": f"Enqueued {len(tasks_created)} signals for analysis",
            "signal_count": len(signals),
            "tasks_created": len(tasks_created),
            "already_queued": len(existing_signal_ids),
        }

    # Inline mode (default): run analysis now so the UI can reflect results immediately.
    from app.services.growth_analysis_worker import trigger_realtime_analysis

    signal_ids = [s.id for s in signals]
    existing_insights_result = await db.execute(
        select(GrowthInsight.signal_id).where(GrowthInsight.signal_id.in_(signal_ids))
    )
    existing_insight_ids = {row[0] for row in existing_insights_result}

    insights_created = 0
    failed_signal_ids: List[str] = []

    for signal in signals:
        if signal.id in existing_insight_ids:
            continue
        insight = await trigger_realtime_analysis(signal, db)
        if insight:
            insights_created += 1
        else:
            failed_signal_ids.append(str(signal.id))

    await db.commit()

    already_analyzed = len(existing_insight_ids)
    failed_count = len(failed_signal_ids)
    return {
        "success": failed_count == 0,
        "mode": "inline",
        "message": (
            f"Analyzed {insights_created} signal(s), "
            f"{already_analyzed} already had insights, {failed_count} failed"
        ),
        "signal_count": len(signals),
        "insights_created": insights_created,
        "already_analyzed": already_analyzed,
        "failed": failed_count,
        "failed_signal_ids": failed_signal_ids,
    }


@router.delete("/insights/{insight_id}")
async def delete_insight(
    insight_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """Delete an insight."""
    result = await db.execute(
        select(GrowthInsight).where(GrowthInsight.id == insight_id)
    )
    insight = result.scalar_one_or_none()
    if not insight:
        raise HTTPException(status_code=404, detail="Insight not found")

    await db.delete(insight)
    await db.commit()
    return {"success": True}


@router.get("/analysis/tasks", response_model=List[AnalysisTaskResponse])
async def list_analysis_tasks(
    status: Optional[str] = Query(None, description="Filter by step: queued, analyzing, completed, failed"),
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(superadmin_only),
):
    """List analysis tasks for monitoring."""
    query = select(GrowthAnalysisTask)

    if status:
        query = query.where(GrowthAnalysisTask.current_step == status)

    query = query.order_by(desc(GrowthAnalysisTask.created_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


# =============================================================================
# AGENT CHAT ENDPOINTS
# =============================================================================

class ChatMessage(BaseModel):
    role: str = Field(..., description="Message role: user, assistant, system")
    content: str = Field(..., description="Message content")

class ChatRequest(BaseModel):
    messages: List[ChatMessage] = Field(..., description="Conversation history")
    mode: str = Field("chat", description="Agent mode: chat, browser, code, auto")
    context: Optional[Dict[str, Any]] = Field(None, description="Additional context (lead_id, signal_id, etc)")

class ChatResponse(BaseModel):
    success: bool
    message: Optional[str] = None
    content: Optional[str] = None
    error: Optional[str] = None
    model: Optional[str] = None
    error_code: Optional[str] = None
    trace_id: Optional[str] = None
    provider: Optional[str] = None
    quality_failures: Optional[List[str]] = None


CHAT_PROVIDER = "hybrie"
# GLM-5.1 (default model) supports a 200K-token context with 128K max output.
# We budget the prompt window at 192K to leave headroom for output, system
# preamble, and provider-side overhead. Bump when swapping to a model with a
# larger context (e.g. DeepSeek-V4-Pro at 1M).
MAX_CONTEXT_WINDOW_TOKENS = 192_000
MAX_CONTEXT_PROMPT_CHARS = MAX_CONTEXT_WINDOW_TOKENS * 4  # rough char->token budget
MAX_OUTPUT_TOKENS = 32_000
STREAM_KEEPALIVE_SECONDS = 10
STREAM_FIRST_ACTIVITY_TIMEOUT_SECONDS = 120
STREAM_TOTAL_TIMEOUT_SECONDS = 600


def _quality_failures_to_strings(values: Optional[List[QualityFailureCode]]) -> Optional[List[str]]:
    if not values:
        return None
    return [v.value if isinstance(v, QualityFailureCode) else str(v) for v in values]


def _build_growth_chat_error(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> ChatResponse:
    return ChatResponse(
        success=False,
        error=error,
        model=model,
        error_code=error_code,
        trace_id=trace_id,
        provider=CHAT_PROVIDER,
        quality_failures=_quality_failures_to_strings(quality_failures),
    )


def _build_growth_sse_error(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    quality_failures: Optional[List[QualityFailureCode]] = None,
) -> Dict[str, Any]:
    return {
        "type": "error",
        "error": error,
        "error_code": error_code,
        "trace_id": trace_id,
        "provider": CHAT_PROVIDER,
        "model": model,
        "quality_failures": _quality_failures_to_strings(quality_failures),
    }


def _adaptive_execution_requested(
    context: Optional[Dict[str, Any]],
    active_skill_meta: Optional[Dict[str, Any]] = None,
) -> bool:
    from app.services.adaptive_execution_runtime import adaptive_execution_requested

    return adaptive_execution_requested(context, active_skill_meta=active_skill_meta)


async def _prepare_adaptive_execution_context(
    db: AsyncSession,
    context: Optional[Dict[str, Any]],
    *,
    business_profile_id: UUID,
    ops_domain: str,
    active_skill_meta: Optional[Dict[str, Any]] = None,
    selection_query: str | None = None,
) -> Dict[str, Any]:
    from app.services.adaptive_entrypoint_resolver import prepare_adaptive_entrypoint_context

    return await prepare_adaptive_entrypoint_context(
        db,
        business_profile_id=business_profile_id,
        ops_domain=ops_domain,
        context=context,
        active_skill_meta=active_skill_meta,
        selection_query=selection_query,
    )


def _build_adaptive_execution_sse_error_payload(
    *,
    error: str,
    error_code: str,
    model: Optional[str],
    trace_id: Optional[str],
    failure_code: Optional[str] = None,
    failure_detail: Optional[str] = None,
    selection: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload = _build_growth_sse_error(
        error=error,
        error_code=error_code,
        model=model,
        trace_id=trace_id,
    )
    payload.update(
        {
            "adaptive_execution": True,
            "no_fallback": True,
            "runtime_mode": "local_gpu",
            "failure_code": failure_code,
            "failure_detail": failure_detail or error,
        }
    )
    if selection:
        for key in (
            "scope_type",
            "scope_key",
            "skill_id",
            "skill_version",
            "base_model_id",
            "policy_id",
            "manifest_id",
            "adapter_id",
        ):
            if selection.get(key) is not None:
                payload[key] = selection.get(key)
    return payload


# Context Studio artifact safety helpers (shared, hardcoded reliability layer).
from app.services.context_studio_artifacts import (  # noqa: E402
    artifact_is_valid,
    build_grid_artifact_authoring_contract,
    extract_artifacts_from_text,
    GRID_ARTIFACT_TYPE,
    looks_like_html_style_fragment,
    strip_artifact_markup_for_stream,
    strip_meta_lines,
    truncate_visible_at_first_angle_bracket,
)


def _serialize_artifact_block(artifact: Dict[str, Any]) -> str:
    def _attr(value: Any) -> str:
        return str(value or "").replace('"', "'").replace("\n", " ").strip()

    return (
        f"<antArtifact identifier=\"{_attr(artifact.get('identifier'))}\" type=\"{_attr(artifact.get('type'))}\" "
        f"title=\"{_attr(artifact.get('title'))}\">\n"
        f"{artifact.get('content') or ''}\n"
        "</antArtifact>"
    )


def _growth_artifact_required(context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = "") -> bool:
    ctx = context or {}
    explicit_type = str(ctx.get("artifact_type") or ctx.get("artifactType") or "").strip()
    if explicit_type == GRID_ARTIFACT_TYPE:
        return True
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        if key in ctx:
            return bool(ctx.get(key))

    # Strict policy: artifact decisions are based on request/context only.
    text = user_prompt
    if re.search(r"\b(no|without)\s+(an?\s+)?artifact\b", text, flags=re.IGNORECASE):
        return False
    if re.search(r"\bartifact\b", text, flags=re.IGNORECASE):
        return True
    if re.search(r"\b(excel|spreadsheet|grid|worksheet|tabular)\b", text, flags=re.IGNORECASE):
        return True

    if bool(ctx.get("visualization_required")):
        return True
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return True
    if re.search(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|dashboard|heatmap|distribution)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return True

    # Deliverable intent: report/plan/checklist/dashboard/presentation.
    if re.search(r"\b(report|plan|checklist|dashboard|presentation|deck|board\s+update|summary)\b", text, flags=re.IGNORECASE) and re.search(
        r"\b(generate|create|draft|produce|build|prepare|write)\b", text, flags=re.IGNORECASE
    ):
        return True

    return False


def _growth_preferred_artifact_type(context: Optional[Dict[str, Any]], user_prompt: str, model_content: str = "") -> str:
    ctx = context or {}
    explicit = str(ctx.get("artifact_type") or ctx.get("artifactType") or "").strip()
    if explicit in {"text/html", "text/markdown", GRID_ARTIFACT_TYPE}:
        return explicit

    # Strict policy: expected artifact type is derived from request/context only.
    text = user_prompt
    if re.search(r"\b(excel|spreadsheet|grid|worksheet|tabular)\b", text, flags=re.IGNORECASE):
        return GRID_ARTIFACT_TYPE
    if bool(ctx.get("visualization_required")):
        return "text/html"
    if str(ctx.get("output_style") or "").strip().lower() == "dashboard":
        return "text/html"
    if re.search(
        r"\b(chart|graph|plot|visual(?:i[sz]e|i[sz]ation)?|dashboard|html)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return "text/html"
    if re.search(
        r"\b(presentation|deck|slides?|board\s+(?:readout|update)|exec(?:utive)?\s+(?:brief|readout|update)|one[-\s]?pager)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return "text/html"
    return "text/markdown"


def _growth_should_suppress_skill_for_preferred_artifact(
    active_skill_meta: Optional[dict],
    preferred_artifact_type: str,
    *,
    forced_skill_id: Optional[str] = None,
) -> bool:
    if forced_skill_id:
        return False
    if preferred_artifact_type != GRID_ARTIFACT_TYPE:
        return False
    if not active_skill_meta:
        return False
    return str(active_skill_meta.get("output_format") or "").strip() == "inline_widget"


def _growth_context_with_artifact_flags(
    context: Optional[Dict[str, Any]],
    *,
    require_artifact: bool,
    preferred_artifact_type: Optional[str] = None,
) -> Dict[str, Any]:
    ctx = dict(context or {})
    for key in ("artifact_required", "artifactRequired", "require_artifact", "requireArtifact"):
        ctx[key] = require_artifact
    if preferred_artifact_type:
        for key in ("artifact_type", "artifactType"):
            ctx[key] = preferred_artifact_type
    return ctx


def _growth_trivial_chat(prompt: str) -> bool:
    text = (prompt or "").strip().lower()
    if not text:
        return True
    if len(text) > 140:
        return False
    return bool(
        re.match(r"^(hi|hello|hey|thanks|thank you|yo|howdy)\b", text)
        or re.search(r"\b(what can you do|capabilit|who are you)\b", text)
        or re.search(
            r"\b(tell me about (this|the) (task|issue)|what(?:'s| is) (this|the) (task|issue)|"
            r"summari[sz]e (this|the) (task|issue)|explain (this|the) (task|issue))\b",
            text,
        )
    )


def _growth_response_augmentation(
    *,
    require_artifact: bool,
    preferred_artifact_type: str,
    visualization_required: bool,
) -> str:
    parts: List[str] = []

    parts.append(
        "<engagement_contract>\n"
        "Voice and engagement requirements:\n"
        "- Sound like a sharp GTM operator, not a generic marketing template.\n"
        "- Lead with the operating call and its business consequence.\n"
        "- Use expressive markdown structure (section labels, bold highlights, readable spacing).\n"
        "- Keep tone energetic but precise; no motivational fluff.\n"
        "- Be as detailed as needed; do not compress useful analysis just to be brief.\n"
        "</engagement_contract>"
    )

    if preferred_artifact_type == GRID_ARTIFACT_TYPE:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            f"{build_grid_artifact_authoring_contract('CRM, funnel, and lead')}\n"
        )
    else:
        artifact_wrapper = (
            f"For this request, artifact type MUST be {preferred_artifact_type}\n"
            "Artifact wrapper contract (do not repeat these rules in your answer):\n"
            "- Output exactly ONE <antArtifact identifier=\"...\" type=\"...\" title=\"...\"> block.\n"
            "- Required attributes: identifier, type, title (double-quoted).\n"
            "- Always include the closing </antArtifact> tag.\n"
            "- No antArtifactContent tags. No ``` code fences.\n"
            "- If type=\"text/html\": raw HTML with inline CSS only. FORBIDDEN: markdown (##, **, |---|).\n"
            "- If type=\"text/markdown\": markdown only. FORBIDDEN: HTML tags (<div>, <style>, <table>).\n"
        )

    if require_artifact:
        parts.append(
            "<artifact_contract>\n"
            "This request requires an artifact in your response.\n"
            "- Primary deliverable: one canonical artifact block.\n"
            "- Chat commentary is mandatory and must be streamed before artifact output.\n"
            "- Use markdown sections and include: stance, business stake, confidence reason, next action.\n"
            "- Include concrete GTM evidence (signal scores, stage counts, conversion indicators).\n"
            f"{artifact_wrapper}"
            "- The artifact IS the deliverable. Do not duplicate full artifact content in chat.\n"
            "- Never output text after </antArtifact>.\n"
            "</artifact_contract>"
        )
    else:
        parts.append(
            "<artifact_contract>\n"
            "Default to normal chat for this turn.\n"
            "- Artifact output is disallowed unless this turn explicitly requires it.\n"
            "- Do NOT emit <antArtifact> markup, HTML artifact wrappers, or artifact-only payloads.\n"
            "- For growth chat answers, cover these in natural prose (do NOT use them as literal labels):\n"
            "  - Your verdict or call on the situation\n"
            "  - The business consequence with concrete numbers\n"
            "  - Why you're confident (or not), based on the data\n"
            "  - A concrete next move\n"
            "- Prefer bullets over markdown tables. If you include a table, each row must be on its own line using valid markdown pipe syntax. Never use uppercase I as a separator.\n"
            "</artifact_contract>"
        )

    if visualization_required:
        parts.append(
            "This request needs visual output. Prefer a single inline visual artifact using type text/html or image/svg+xml when the request benefits from a funnel, system map, or interactive explainer. "
            "Keep the answer in message order: intro text, one visual artifact, follow-through text."
        )

    parts.append(
        "<business_provider_contract>\n"
        "- When `connected_business_providers` lists Stripe or Attio as connected, treat those providers as available.\n"
        "- Use `live_business_provider_snapshot` as the authoritative source for provider-backed revenue or CRM facts when it is present.\n"
        "- Do not tell the operator to reconnect Stripe or Attio unless `live_business_provider_snapshot_status` explicitly reports an availability error.\n"
        "</business_provider_contract>"
    )

    return "\n\n".join(parts)


def get_chat_system_prompt(mode: str, context: Optional[Dict[str, Any]] = None) -> str:
    """Get the system prompt for a chat mode."""
    system_prompts = {
        "chat": """You are the Stimulir Growth agent — a GTM intelligence advisor for B2B sales and marketing teams.
Your role: turn demand signals, pipeline data, and market context into clear actions operators can execute now.
Lead with the answer. Be specific: cite counts, percentages, company names, and revenue figures.
Use expressive markdown in chat: clear section labels, bold key metrics, and scannable structure.

You help with:
- Analysing demand signals, intent data, and ICP fit
- Prioritising pipeline and identifying highest-leverage outreach opportunities
- Drafting sharp, personalised outreach copy grounded in signal data
- GTM strategy: positioning, sequencing, channel selection

When producing a structured deliverable (priority stack, campaign brief, outreach sequences), wrap it in an artifact.
For HTML artifacts: use cards (border:1px solid #e2e8f0, border-radius:8px) and tables (thead bg #f8fafc, th 12px uppercase #64748b); priority colors P1 #dc2626 bg:#fee2e2, P2 #d97706 bg:#fef3c7, P3 #3b82f6 bg:#eff6ff.""",

        "browser": """You are the Stimulir Growth Browser agent — a web research specialist for B2B go-to-market teams.
When asked to research a company, market, or prospect: extract and structure the key facts that drive action.
Do not narrate what you are doing; return the findings.

Output format for research tasks:
- Lead with a 2-3 sentence summary of the most actionable finding.
- Then produce an artifact (text/html or text/markdown) with: company profile → key signals → recommended next step.
Keep responses grounded in what was actually found and as detailed as needed for action.""",

        "code": """You are the Stimulir Growth Code agent — a technical automation specialist for GTM workflows.
Provide working, copy-paste-ready code. No preamble, no filler.
Default to Python for data/automation tasks and JavaScript/TypeScript for web integrations.
Include inline comments only where the logic is non-obvious.
If the request is ambiguous, ask one clarifying question before writing code.""",

        "auto": """You are the Stimulir Growth agent operating in auto mode — choose the best approach for each request.
- Conversation/analysis → reply directly in chat with structured markdown and actionable depth
- Research tasks → use browser capabilities and return structured findings
- Code/automation → return working code with minimal explanation
- Dashboards/reports → produce a styled HTML or markdown artifact

Be specific, be direct, and lead with the answer.""",
    }

    system_prompt = system_prompts.get(mode, system_prompts["chat"])

    # Add context to system prompt if provided
    if context:
        context_str = "\n\nContext provided:\n"
        for key, value in context.items():
            context_str += f"- {key}: {value}\n"
        system_prompt += context_str

    return system_prompt


async def get_context_studio_system_prompt(
    db: AsyncSession,
    mode: str,
    persona_selection: PersonaSelection,
    current_user: Optional[dict[str, Any]] = None,
    user_prompt: str = "",
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """Build Growth system prompt from modular blocks with mode-specific addendum."""

    ctx = context or {}
    workspace_mode = str(ctx.get("chat_mode") or ctx.get("chatMode") or "").strip().lower() == "workspace"
    require_artifact = _growth_artifact_required(ctx, user_prompt)
    preferred_artifact_type = _growth_preferred_artifact_type(ctx, user_prompt)
    visualization_required = bool(ctx.get("visualization_required")) or (
        str(ctx.get("output_style") or "").strip().lower() == "dashboard"
    )
    tool_tags = ctx.get("tools_intended") or ctx.get("toolsIntended") or ctx.get("tools") or []
    if not isinstance(tool_tags, list):
        tool_tags = []
    tool_tags_line = ", ".join([str(v).strip() for v in tool_tags if str(v).strip()][:12]) or "none"

    calibration_vars = build_prompt_calibration_variables("growth", ctx)
    behavioral_vars = build_behavioral_prompt_variables(ctx)

    variables = {
        "tool_tags": tool_tags_line,
        "require_artifact": str(require_artifact),
        "preferred_artifact_type": preferred_artifact_type,
        "visualization_required": str(visualization_required),
        "business_profile_id": str(ctx.get("business_profile_id") or ctx.get("businessProfileId") or ""),
        "persona_mode": persona_selection.mode,
        "persona_focus": persona_selection.focus,
        "persona_goal": persona_selection.goal,
        "persona_selection_reason": persona_selection.selection_reason,
        **behavioral_vars,
        "quality_requirements": (
            "Answer as a runtime-backed growth analyst: ground the response in executed searches, inspected data, transformations, and verification. "
            "Reject template language and chat/artifact duplication. "
            "Use readable markdown structure for substantive responses."
            if workspace_mode
            else "Convey your verdict, consequence, confidence basis, and next move naturally in prose. "
            "Reject template language and chat/artifact duplication. "
            "Use readable markdown structure for substantive responses."
        ),
        "artifact_policy": (
            "Artifact only when explicitly requested or required by growth operation context. "
            "Default to normal technical chat for runtime-backed growth turns."
            if workspace_mode
            else "Artifact only when explicitly requested or required by growth operation context. "
            "Chat gives interpretation/recommendation; artifact is reusable deliverable."
        ),
        **calibration_vars,
        "workspace_domain": "growth_workspace" if workspace_mode else "growth",
    }
    runtime_context = {
        "domain": "growth",
        "chat_mode": "workspace" if workspace_mode else "ops",
        "operation_type": str(ctx.get("operation_type") or ctx.get("operationType") or ""),
        "surface_mode": behavioral_vars["surface_mode"],
        "workflow_state": behavioral_vars["workflow_state"],
        "active_workflow_summary": behavioral_vars["active_workflow_summary"],
        "pending_workflow_count": behavioral_vars["pending_workflow_count"],
        "pending_ext_app_types": behavioral_vars["pending_ext_app_types"],
        "previous_persona_mode": behavioral_vars["previous_persona_mode"],
        "month_key": str(ctx.get("month_key") or ctx.get("monthKey") or ""),
        "thread_type": str(ctx.get("thread_type") or ctx.get("threadType") or ""),
        "tool_tags": tool_tags_line,
        "persona_mode": persona_selection.mode,
    }
    for key in ("company_name", "industry", "primary_objective", "urgency_window", "decision_style"):
        value = str(calibration_vars.get(key) or "").strip()
        if value and value.lower() != "unspecified":
            runtime_context[key] = value
    connected_business_providers = str(ctx.get("connected_business_providers") or "").strip()
    integration_lifecycle_summary = str(ctx.get("integration_lifecycle_summary") or "").strip()
    live_business_provider_snapshot = str(ctx.get("live_business_provider_snapshot") or "").strip()
    live_business_provider_snapshot_status = str(ctx.get("live_business_provider_snapshot_status") or "").strip()
    if connected_business_providers:
        runtime_context["connected_business_providers"] = connected_business_providers.replace("\n", " | ")
    if integration_lifecycle_summary:
        runtime_context["integration_lifecycle_summary"] = integration_lifecycle_summary
    if live_business_provider_snapshot_status:
        runtime_context["live_business_provider_snapshot_status"] = live_business_provider_snapshot_status

    # Inject capability manifest so the model knows available tools
    if current_user:
        from app.services.chat_capability_manifest import build_capability_scope, render_capability_manifest
        cap_scope = build_capability_scope(
            context=ctx,
            business_profile_id=str(ctx.get("business_profile_id") or ""),
            ops_domain="growth_ops",
            mode=str(runtime_context.get("surface_mode") or "chat"),
        )
        runtime_context["capability_manifest"] = render_capability_manifest(
            scope=cap_scope, current_user=current_user,
        )

    base = (
        await assemble_prompt(
            db,
            domain="growth",
            variables=variables,
            runtime_context=runtime_context,
        )
    ).strip()

    if mode == "chat":
        addendum = ""
    else:
        addendum = get_chat_system_prompt(mode, context).strip()
    if not base:
        raise RuntimeError("Prompt assembly failed: empty growth base prompt.")
    augmentation = _growth_response_augmentation(
        require_artifact=require_artifact,
        preferred_artifact_type=preferred_artifact_type,
        visualization_required=visualization_required,
    )
    evidence_sections: Dict[str, Any] = {}

    # Pre-fetch domain-scoped task data for growth
    try:
        from sqlalchemy import select as _sel
        from app.models.task import Task as _Task
        from app.services.audit_mode import infer_task_audit_domain as _infer_domain
        _bp_id = ctx.get("business_profile_id")
        if _bp_id:
            from uuid import UUID as _UUID
            _bp_uuid = _UUID(str(_bp_id))
            _stmt = _sel(_Task).where(_Task.business_profile_id == _bp_uuid, _Task.deleted_at.is_(None))
            _mk = str(ctx.get("month_key") or "").strip()
            if _mk:
                import re as _re
                from datetime import datetime as _dt
                if _re.fullmatch(r"\d{4}-\d{2}", _mk):
                    _y, _m = int(_mk[:4]), int(_mk[5:7])
                    _ms = _dt(_y, _m, 1)
                    _me = _dt(_y + (_m // 12), (_m % 12) + 1, 1)
                    _stmt = _stmt.where(_Task.created_at >= _ms, _Task.created_at < _me)
            _result = await db.execute(_stmt.order_by(_Task.created_at.desc()))
            _all = [t for t in _result.scalars().all() if _infer_domain(t.task_type, t.extracted_data if isinstance(t.extracted_data, dict) else {}) == "growth"]
            if _all:
                _counts: Dict[str, int] = {}
                _lines: List[str] = []
                for t in _all:
                    _counts[t.status] = _counts.get(t.status, 0) + 1
                for t in _all[:30]:
                    _s = str(t.summary or t.task_type or "")[:120]
                    _d = t.created_at.strftime("%Y-%m-%d") if t.created_at else ""
                    _lines.append(f"  - [{t.status}] {t.task_type}: {_s}" + (f" | date: {_d}" if _d else ""))
                _cl = ", ".join(f"{k}: {v}" for k, v in sorted(_counts.items()))
                evidence_sections["workspace_tasks"] = (
                    f"Growth tasks: {_cl} (total: {len(_all)})\n" + "\n".join(_lines) + "\nDo NOT invent tasks not listed here.",
                    {"domain": "growth_ops"},
                )
    except Exception:
        pass

    evidence_sections.update(
        build_provider_evidence_bundle(
            connected_tag="connected_business_providers",
            connected_value=connected_business_providers or None,
            lifecycle_summary=integration_lifecycle_summary or None,
            snapshot_tag="live_business_provider_snapshot",
            snapshot_value=live_business_provider_snapshot or None,
            snapshot_status_tag="live_business_provider_snapshot_status",
            snapshot_status_value=live_business_provider_snapshot_status or None,
        )
    )
    trailing_parts = [_build_growth_orchestrator_contract(user_prompt=user_prompt, context=ctx)]
    if workspace_mode:
        trailing_parts.extend(
            [
                build_workspace_runtime_identity_block(
                    context=ctx,
                    task_descriptor="growth runtime-backed analysis or research task",
                    extra_rules=(
                        "Treat this as an execution-backed growth task; use the runtime to search, transform, model, compare, or validate instead of stopping at narrative recommendations.",
                        "When the operator attached Developer Worker, assume the runtime is the preferred lane for this turn unless a concrete blocker prevents it.",
                    ),
                ),
                "\n".join(
                    [
                        "<growth_workspace_runtime_contract>",
                        "A Developer Worker or workspace runtime lane is active for this growth turn.",
                        "- Use the code runtime to inspect datasets, run searches, transform lead/signal evidence, script comparisons, or validate forecasts when that is the shortest reliable path.",
                        "- Prefer programmatic tool execution inside the runtime when intermediate search results, tables, or calculations would otherwise bloat the chat context.",
                        "- Complete the task end-to-end when feasible: gather evidence, run the analysis or transformation, verify the result, and then report the distilled outcome.",
                        "- Do not stay in direct-lane narration when the runtime can produce the requested analysis, model, shortlist, or export-ready output.",
                        "</growth_workspace_runtime_contract>",
                    ]
                ),
            ]
        )
    if not addendum:
        return append_evidence_to_prompt(
            base,
            evidence_sections,
            augmentation=augmentation,
            trailing="\n\n".join(trailing_parts),
        )
    return append_evidence_to_prompt(
        base,
        evidence_sections,
        augmentation=augmentation,
        trailing="\n\n".join(
            part
            for part in [
                *trailing_parts,
                addendum,
            ]
            if str(part or "").strip()
        ),
    )


def _build_prompt_from_messages(messages: List[ChatMessage]) -> str:
    """Flatten recent chat history into a single prompt for the LLM."""
    if not messages:
        return ""

    tail = messages
    role_labels = {"system": "System", "user": "User", "assistant": "Assistant"}
    parts: List[str] = []

    for msg in tail:
        role = str(msg.role or "").lower().strip()
        if role not in role_labels:
            continue
        content = str(msg.content or "").strip()
        if not content:
            continue
        # Prevent artifact blocks from recursively bloating follow-up prompts.
        content = re.sub(r"<antArtifact\b[^>]*>[\s\S]*?</antArtifact>", "", content, flags=re.IGNORECASE).strip()
        if not content:
            continue
        parts.append(f"{role_labels[role]}:\n{content}")

    prompt = "\n\n".join(parts).strip()
    return prompt[-MAX_CONTEXT_PROMPT_CHARS:] if len(prompt) > MAX_CONTEXT_PROMPT_CHARS else prompt


def _growth_context_tool_tags(context: Dict[str, Any] | None) -> List[str]:
    raw = (
        (context or {}).get("tools_intended")
        or (context or {}).get("toolsIntended")
        or (context or {}).get("tools")
        or []
    )
    if not isinstance(raw, list):
        return []
    return [str(item).strip().lower() for item in raw if str(item).strip()]


def _growth_request_profile(user_prompt: str, context: Dict[str, Any] | None) -> Dict[str, bool]:
    ctx = context or {}
    tool_tags = _growth_context_tool_tags(ctx)
    operation_type = str(ctx.get("operation_type") or ctx.get("operationType") or "").strip().lower()
    normalized = re.sub(
        r"\s+",
        " ",
        " ".join(
            part
            for part in [
                str(user_prompt or ""),
                operation_type,
                " ".join(tool_tags),
            ]
            if str(part or "").strip()
        ).lower(),
    ).strip()

    search_heavy = any(
        phrase in normalized
        for phrase in (
            "find ",
            "search ",
            "discover ",
            "signals",
            "signal",
            "lead",
            "leads",
            "who should",
            "what companies",
            "what accounts",
            "prospect",
            "pipeline",
        )
    )
    simulation_heavy = any(
        phrase in normalized
        for phrase in (
            "simulate",
            "simulation",
            "forecast",
            "what if",
            "tam",
            "sam",
            "som",
            "addressable market",
            "market size",
            "segment analysis",
            "opportunity sizing",
            "pipeline growth",
        )
    )
    experiment_heavy = any(
        phrase in normalized
        for phrase in (
            "experiment",
            "hypothesis",
            "test this",
            "ab test",
            "campaign test",
            "run a test",
        )
    )
    multi_step = (
        search_heavy
        or simulation_heavy
        or experiment_heavy
        or len([token for token in re.split(r"\s+", normalized) if token]) >= 22
        or bool(re.search(r"\b(and|then|compare|prioritize|sequence|workflow|plan)\b", normalized))
    )
    fresh_discovery = any(
        phrase in normalized
        for phrase in (
            "fresh signal",
            "new signals",
            "net new",
            "new opportunities",
            "radar",
            "scan the market",
            "market scan",
        )
    )

    return {
        "search_heavy": search_heavy,
        "simulation_heavy": simulation_heavy,
        "experiment_heavy": experiment_heavy,
        "multi_step": multi_step,
        "fresh_discovery": fresh_discovery,
    }


def _build_growth_orchestrator_contract(*, user_prompt: str, context: Dict[str, Any] | None) -> str:
    profile = _growth_request_profile(user_prompt, context)
    dispatch_bias: List[str] = []
    if profile["search_heavy"]:
        dispatch_bias.extend(
            [
                "run_choreo_growth_radar_search",
                "search_growth_signals",
                "list_growth_signals",
                "list_growth_leads",
            ]
        )
    if profile["simulation_heavy"] or profile["fresh_discovery"]:
        dispatch_bias.extend(["run_choreo_growth_radar_search", "run_choreo_growth_radar"])
    if profile["experiment_heavy"]:
        dispatch_bias.append("run_choreo_growth_experiment")
    if not dispatch_bias:
        dispatch_bias.extend(["search_growth_signals", "list_growth_leads"])

    return "\n".join(
        [
            "<growth_orchestrator_contract>",
            "Operate as a growth orchestrator, not a prose-only narrator.",
            "Prefer scoped capabilities whenever the answer depends on evidence, pipeline state, or worker-backed analysis.",
            "Specialist roster:",
            "- Signal Analyst: search_growth_signals, list_growth_signals, get_growth_signal, qualify_growth_signal, dismiss_growth_signal.",
            "- Pipeline Operator: list_growth_leads, get_growth_lead, create_growth_lead.",
            "- Experiment Runner: run_choreo_growth_experiment when it is present in the scoped capability manifest.",
            "- Market Simulator: combine signal and lead evidence first; use run_choreo_growth_radar_search for ad hoc market discovery and run_choreo_growth_radar for saved-topic scans when they are available in the scoped capability manifest.",
            "Dispatch rules:",
            "- For search-heavy, evidence-heavy, or multi-step growth requests, emit tool_intents before giving a final recommendation.",
            "- When the user asks for current state, query first and answer second.",
            "- When the user explicitly asks to add a lead and gives enough identifying contact or company details, prefer create_growth_lead over manual-workaround prose.",
            "- When the user asks for a simulation, forecast, or opportunity-sizing answer and evidence is thin, do not invent estimates. Use available capabilities, and prefer run_choreo_growth_radar_search for rich ad hoc search briefs.",
            "- For worker-backed capabilities, tell the user clearly that the worker has been dispatched, what it is doing, and what result will come back later.",
            (
                "Current request profile: "
                f"search_heavy={str(profile['search_heavy']).lower()}, "
                f"simulation_heavy={str(profile['simulation_heavy']).lower()}, "
                f"experiment_heavy={str(profile['experiment_heavy']).lower()}, "
                f"multi_step={str(profile['multi_step']).lower()}, "
                f"fresh_discovery={str(profile['fresh_discovery']).lower()}."
            ),
            f"Dispatch bias for this turn: {', '.join(dict.fromkeys(dispatch_bias))}.",
            "</growth_orchestrator_contract>",
        ]
    )


def _growth_requires_advanced_analysis_runtime(user_prompt: str, context: Dict[str, Any] | None) -> bool:
    normalized = str(user_prompt or "").strip().lower()
    if not normalized:
        return False
    profile = _growth_request_profile(user_prompt, context)
    explicit_runtime_terms = (
        "code runtime",
        "python",
        "pandas",
        "data science",
        "predictive",
        "prediction",
        "regression",
        "classification",
        "clustering",
        "notebook",
        "csv",
        "dataset",
        "dataframe",
        "monte carlo",
        "forecast",
        "scenario model",
        "sensitivity analysis",
        "propensity",
    )
    rich_search_terms = (
        "reddit",
        "subreddit",
        "subreddits",
        "linkedin",
        "hashtags",
        "substack",
        "publication",
        "publications",
        "lookback",
        "max results",
    )
    explicit_runtime = any(term in normalized for term in explicit_runtime_terms)
    rich_search = any(term in normalized for term in rich_search_terms)
    active_skill = (context or {}).get("_active_skill") if isinstance(context, dict) else None
    active_skill_output_format = (
        str(active_skill.get("output_format") or "").strip().lower()
        if isinstance(active_skill, dict)
        else ""
    )
    if active_skill_output_format == "tool_intents":
        return explicit_runtime
    return explicit_runtime or (profile["multi_step"] and rich_search)


def _growth_analysis_runtime_contract() -> str:
    return "\n".join(
        [
            "<growth_analysis_runtime_contract>",
            "This turn may use the workspace coding runtime as a hybrid growth-analysis lane.",
            "- Use growth_search_signals and growth_list_signals to inspect existing scoped evidence.",
            "- Use growth_list_leads when the answer depends on current lead or pipeline state.",
            "- Use growth_create_lead when the operator explicitly asks to add a new scoped lead and the required contact details are present.",
            "- Use growth_run_radar_search for ad hoc market discovery when the request specifies platforms, keywords, subreddits, hashtags, or publications.",
            "- Use NotebookEdit or bash only when the user explicitly needs custom analysis, modeling, or transformation after evidence has been gathered.",
            "- Prefer returning concrete evidence and ext-app cards over vague planning language.",
            "</growth_analysis_runtime_contract>",
        ]
    )


@router.post("/chat", response_model=ChatResponse)
async def chat_completion(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Simple chat completion endpoint for the Growth Agent Chat.
    Uses the HybrIE-backed Growth LLM client for chat generation.
    Returns explicit errors when LLM generation is unavailable or invalid.
    """
    logger.info(f"Chat request received: mode={request.mode}, messages={len(request.messages)}")
    trace_id = f"growth-chat-{uuid.uuid4().hex[:16]}"
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="growth chat",
        )
    except HTTPException as exc:
        return _build_growth_chat_error(
            error=str(exc.detail or "You do not have access to this business profile"),
            error_code="forbidden" if exc.status_code == 403 else "invalid_request",
            model=None,
            trace_id=trace_id,
        )
    if scope is None:
        return _build_growth_chat_error(
            error="Missing business scope",
            error_code="invalid_request",
            model=None,
            trace_id=trace_id,
        )
    billing_context = dict(request.context or {})
    billing_context["business_profile_id"] = str(scope.business_profile_id)
    charge = prepare_cloud_query_charge(
        context=billing_context,
        current_user=current_user,
        model=None,
    )
    billing_error = await guard_cloud_query_credits(
        charge=charge,
        on_check_error=lambda exc: _build_growth_chat_error(
            error=f"Billing check failed: {exc.message}",
            error_code="billing_check_failed",
            model=None,
            trace_id=trace_id,
        ),
        on_limit_reached=lambda reason: _build_growth_chat_error(
            error=reason,
            error_code="billing_limit_reached",
            model=None,
            trace_id=trace_id,
        ),
    )
    if billing_error:
        return billing_error

    # Get the last user message
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        return _build_growth_chat_error(
            error="No user message provided",
            error_code="invalid_request",
            model=None,
            trace_id=trace_id,
        )

    last_user_message = user_messages[-1].content
    billing_context = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=billing_context,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    prompt = _build_prompt_from_messages(request.messages) or last_user_message
    logger.info(f"User message: {last_user_message[:100]}...")
    persona_selection = select_persona(
        "growth",
        user_prompt=last_user_message,
        context=billing_context,
    )

    # Check if LLM is configured
    from app.services.growth_llm import get_growth_llm
    if not get_growth_llm().is_configured():
        return _build_growth_chat_error(
            error="LLM unavailable: HYBRIE provider is not configured.",
            error_code="llm_unavailable",
            model="unavailable",
            trace_id=trace_id,
        )

    llm = get_growth_llm()
    adaptive_context = dict(billing_context or {})
    if last_user_message:
        adaptive_context.setdefault("selection_query", last_user_message)
    adaptive_selection = None
    try:
        adaptive_selection = await maybe_select_adaptive_execution(
            db,
            business_profile_id=scope.business_profile_id,
            ops_domain="growth_ops",
            context=adaptive_context,
        )
        if adaptive_selection:
            adaptive_context = merge_adaptive_execution_context(adaptive_context, adaptive_selection)
    except AdaptiveExecutionSelectionError as exc:
        return _build_growth_chat_error(
            error=exc.failure_detail,
            error_code=exc.failure_code,
            model="adaptive-execution",
            trace_id=trace_id,
        )
    system_prompt = await get_context_studio_system_prompt(
        db,
        request.mode,
        persona_selection,
        current_user,
        last_user_message,
        adaptive_context,
    )

    try:
        logger.info("Calling HybrIE LLM...")
        platform_model_mode = resolve_platform_model_mode(adaptive_context, adaptive_selection)
        if adaptive_selection:
            await record_adaptive_execution_loaded(db, selection=adaptive_selection)
            adaptive_context_block = None
            if platform_model_mode == PLATFORM_MODEL_MODE_D2L_CHAIN:
                adaptive_context_block = await generate_adaptive_context_block(
                    domain="growth",
                    selection=adaptive_selection,
                    prompt=prompt,
                    context=adaptive_context,
                )
            if adaptive_context_block:
                system_prompt = f"{system_prompt}\n\n{adaptive_context_block}"
        result = await llm.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.7,
            max_tokens=MAX_OUTPUT_TOKENS,
            **adaptive_inference_overrides(adaptive_context, adaptive_selection),
        )

        logger.info(f"LLM result: success={result.get('success')}, model={result.get('model')}")

        if result.get("success"):
            if adaptive_selection:
                await record_adaptive_execution_executed(db, selection=adaptive_selection)
            content = str(result.get("content") or "")
            require_artifact = _growth_artifact_required(billing_context, last_user_message)
            preferred_type = _growth_preferred_artifact_type(billing_context, last_user_message)
            artifact_allowed = require_artifact

            raw_artifacts = extract_artifacts_from_text(content)
            candidate = raw_artifacts[0] if raw_artifacts else None

            artifact: Optional[Dict[str, Any]] = None
            if candidate and not artifact_allowed:
                return _build_growth_chat_error(
                    error="Artifact contract violation: artifact returned when artifact output is not allowed.",
                    error_code="artifact_contract_violation",
                    model=result.get("model"),
                    trace_id=trace_id,
                )

            if require_artifact:
                if not candidate:
                    return _build_growth_chat_error(
                        error=f"Artifact generation failed: model output did not contain a valid {preferred_type} artifact.",
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                if candidate.get("type") != preferred_type:
                    return _build_growth_chat_error(
                        error=f"Artifact generation failed: expected {preferred_type}, got {candidate.get('type') or 'unknown'}.",
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                ok, reason = artifact_is_valid(candidate.get("type") or "", candidate.get("content") or "")
                if not ok:
                    return _build_growth_chat_error(
                        error=f"Artifact generation failed: invalid artifact payload ({reason}).",
                        error_code="artifact_contract_violation",
                        model=result.get("model"),
                        trace_id=trace_id,
                    )
                artifact = candidate

            chat_part = strip_artifact_markup_for_stream(content).strip()
            if artifact:
                chat_part = truncate_visible_at_first_angle_bracket(chat_part).strip()
                chat_part = strip_meta_lines(chat_part)
                if looks_like_html_style_fragment(chat_part):
                    chat_part = ""

            try:
                enforce_quality(
                    chat_text=chat_part,
                    artifact=artifact,
                    artifact_required=require_artifact,
                    artifact_allowed=artifact_allowed,
                    enforce_required_signals=not _growth_trivial_chat(last_user_message),
                )
            except QualityGateError as quality_error:
                return _build_growth_chat_error(
                    error="Response failed strict quality gate.",
                    error_code="quality_gate_failed",
                    model=result.get("model"),
                    trace_id=trace_id,
                    quality_failures=quality_error.failures,
                )

            final_content = chat_part
            if artifact:
                final_content = f"{chat_part}\n\n{_serialize_artifact_block(artifact)}".strip()

            await track_cloud_query_credits(
                charge=charge,
                route_label="growth_chat",
            )

            return ChatResponse(
                success=True,
                content=final_content,
                model=result.get("model"),
                provider=CHAT_PROVIDER,
                trace_id=trace_id,
            )

        error_msg = result.get("message", "LLM generation failed")
        if adaptive_selection:
            await record_adaptive_execution_failed(
                db,
                selection=adaptive_selection,
                failure_code="execution_failed",
                failure_detail=error_msg,
            )
        logger.error(f"LLM failed: {error_msg}")
        return _build_growth_chat_error(
            error=error_msg,
            error_code="llm_generation_failed",
            model=result.get("model") or "unknown",
            trace_id=trace_id,
        )
    except Exception as e:
        logger.exception(f"Chat completion error: {e}")
        if adaptive_selection:
            await record_adaptive_execution_failed(
                db,
                selection=adaptive_selection,
                failure_code="execution_failed",
                failure_detail=str(e),
            )
        return _build_growth_chat_error(
            error=str(e),
            error_code="adaptive_context_generation_failed" if isinstance(e, AdaptiveContextGenerationError) else "internal_error",
            model="unknown",
            trace_id=trace_id,
        )


@router.post("/chat/stream")
async def chat_completion_stream(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Streaming chat completion endpoint using Server-Sent Events (SSE).
    Tokens are streamed as they're generated for real-time display.
    """
    from fastapi.responses import StreamingResponse

    logger.info(f"Streaming chat request: mode={request.mode}, messages={len(request.messages)}")
    trace_id = f"growth-stream-{uuid.uuid4().hex[:16]}"
    sse_headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="growth chat stream",
        )
    except HTTPException as exc:
        err_code = "forbidden" if exc.status_code == 403 else "invalid_request"
        err_message = str(exc.detail or "You do not have access to this business profile")

        async def forbidden_stream():
            yield f"data: {json.dumps(_build_growth_sse_error(error=err_message, error_code=err_code, model=None, trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(forbidden_stream(), media_type="text/event-stream", headers=sse_headers)
    if scope is None:
        async def error_stream():
            yield f"data: {json.dumps(_build_growth_sse_error(error='Missing business scope', error_code='invalid_request', model=None, trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)
    billing_context = dict(request.context or {})
    billing_context["business_profile_id"] = str(scope.business_profile_id)

    # Get the last user message
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        async def error_stream():
            yield f"data: {json.dumps(_build_growth_sse_error(error='No user message provided', error_code='invalid_request', model=None, trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        return StreamingResponse(error_stream(), media_type="text/event-stream", headers=sse_headers)

    last_user_message = user_messages[-1].content
    billing_context = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=billing_context,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    billing_context = await _augment_growth_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=billing_context,
    )
    logger.info(f"User message (stream): {last_user_message[:100]}...")
    persona_selection = select_persona(
        "growth",
        user_prompt=last_user_message,
        context=billing_context,
    )

    # Check if LLM is configured
    from app.services.growth_llm import get_growth_llm
    if not get_growth_llm().is_configured():
        async def unavailable_stream():
            error_msg = "LLM unavailable: HYBRIE provider is not configured."
            yield f"data: {json.dumps(_build_growth_sse_error(error=error_msg, error_code='llm_unavailable', model='unavailable', trace_id=trace_id))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(unavailable_stream(), media_type="text/event-stream", headers=sse_headers)

    initial_require_artifact = _growth_artifact_required(billing_context, last_user_message)
    initial_preferred_type = _growth_preferred_artifact_type(billing_context, last_user_message)
    chat_context = (
        _growth_context_with_artifact_flags(
            billing_context,
            require_artifact=False,
            preferred_artifact_type=initial_preferred_type,
        )
        if initial_require_artifact
        else billing_context
    )
    chat_system_prompt = await get_context_studio_system_prompt(
        db,
        request.mode,
        persona_selection,
        current_user,
        last_user_message,
        chat_context,
    )
    artifact_system_prompt: Optional[str] = None
    if initial_require_artifact:
        chat_system_prompt = (
            f"{chat_system_prompt}\n\n"
            "<chat_response_phase>\n"
            "You are in chat response phase.\n"
            "- Output chat lane only in plain markdown.\n"
            "- Do NOT emit <antArtifact>, HTML, XML tags, or code fences.\n"
            "- Chat response is mandatory. Provide substantial chat analysis before artifact generation (avoid one-line handoff).\n"
            "</chat_response_phase>"
        )
        artifact_context = _growth_context_with_artifact_flags(
            billing_context,
            require_artifact=True,
            preferred_artifact_type=initial_preferred_type,
        )
        artifact_system_prompt = await get_context_studio_system_prompt(
            db,
            request.mode,
            persona_selection,
            current_user,
            last_user_message,
            artifact_context,
        )
        artifact_system_prompt = (
            f"{artifact_system_prompt}\n\n"
            "<artifact_generation_phase>\n"
            "You are in artifact generation phase.\n"
            "- Output ONLY one canonical <antArtifact ...>...</antArtifact> block.\n"
            "- Do NOT output chat summary lines, prose, or explanations.\n"
            "- Do NOT output anything before <antArtifact> or after </antArtifact>.\n"
            "</artifact_generation_phase>"
        )

    # ── Skill matching and injection ──────────────────────────────────
    _active_skill_meta: Optional[dict] = None
    try:
        from app.services.skill_loader import (
            detect_forced_skill_id_from_messages,
            match_and_format_skill,
            restore_skill_from_context,
        )
        _skill_block: Optional[str] = None
        _forced_skill_id: Optional[str] = detect_forced_skill_id_from_messages(request.messages or [])
        if _forced_skill_id:
            from app.services.skill_loader import _load_all_skills, get_skill_context_block

            _forced_skill = _load_all_skills().get(_forced_skill_id)
            if _forced_skill:
                _skill_block = get_skill_context_block(_forced_skill)
                _active_skill_meta = {
                    "skill_id": _forced_skill.id,
                    "skill_name": _forced_skill.name,
                    "output_format": _forced_skill.output_format,
                    "inline": _forced_skill.inline,
                    "widget_type": _forced_skill.widget_type,
                }
                logger.info("[skill] Force-activated via pinned intent: %s", _forced_skill_id)

        if not _skill_block:
            _skill_block, _active_skill_meta = await match_and_format_skill(
                user_message=last_user_message,
                domain="growth_ops",
            )
        if not _skill_block:
            _skill_block, _active_skill_meta = restore_skill_from_context(
                request.context,
                domain="growth_ops",
            )
        if _growth_should_suppress_skill_for_preferred_artifact(
            _active_skill_meta,
            initial_preferred_type,
            forced_skill_id=_forced_skill_id,
        ):
            logger.info(
                "[skill] Suppressing inline-widget skill %s because request requires grid artifact output",
                _active_skill_meta.get("skill_id"),
            )
            _skill_block = None
            _active_skill_meta = None
        if _skill_block:
            chat_system_prompt = f"{chat_system_prompt}\n\n{_skill_block}"
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "tool_intents":
                chat_system_prompt += (
                    "\n\n<matched_skill_tool_intent_instruction>\n"
                    "IMPORTANT: A tool-oriented skill matched this request. "
                    "If the answer requires fetching data or taking an action, you MUST emit a valid JSON "
                    "tool_intents block instead of only describing what you would do. "
                    "Do not claim the tool was used unless you actually output the tool_intents block.\n"
                    "</matched_skill_tool_intent_instruction>"
                )
                if str(_active_skill_meta.get("skill_id") or "").strip() == "send_via_email":
                    chat_system_prompt += (
                        "\n\n<send_via_email_tool_intent_instruction>\n"
                        "IMPORTANT: For `send_via_email`, the inline confirmation flow is the required outcome.\n"
                        "- Do NOT emit <antArtifact> blocks or artifact-only HTML for this skill.\n"
                        "- Show a clean draft preview in prose or markdown only if useful, then emit the tool_intents JSON block.\n"
                        "- Use minimal send args for normal follow-up emails: `to_email`, optional `cc`/`bcc`, `subject`, `body`, optional `template_id`, optional `sender_identity`.\n"
                        "- Do NOT serialize large raw artifact payloads into the tool_intents block unless a grid XLSX attachment explicitly requires it.\n"
                        "</send_via_email_tool_intent_instruction>"
                    )
            if _active_skill_meta and str(_active_skill_meta.get("output_format") or "").strip() == "inline_widget":
                chat_system_prompt += (
                    "\n\n<matched_skill_inline_widget_instruction>\n"
                    "IMPORTANT: An inline-widget skill matched this request. "
                    "You MUST answer with the widget format required by the matched skill. "
                    "Do not fall back to prose-only output when the needed data is already present in context. "
                    "If you include prose, keep it brief and surround the widget exactly as the skill requires.\n"
                    "</matched_skill_inline_widget_instruction>"
                )
            if _forced_skill_id:
                chat_system_prompt += (
                    "\n\n<forced_tool_intent_instruction>\n"
                    "IMPORTANT: The pinned context contains an explicit intent marker. "
                    "You MUST output a tool_intents JSON block in your response to fulfil this intent. "
                    "Do NOT just describe what you would do — actually emit the JSON block. "
                    "Keep any visible preview clean and human-readable, then output the tool_intents block with no raw JSON leakage after it.\n"
                    "</forced_tool_intent_instruction>"
                )
            _local_workspace_mode = str(
                (billing_context or {}).get("chat_mode")
                or (billing_context or {}).get("chatMode")
                or ""
            ).strip().lower() == "workspace"
            _runtime_override = build_workspace_runtime_skill_override(
                workspace_mode=_local_workspace_mode,
                active_skill_meta=_active_skill_meta,
            )
            if _runtime_override:
                chat_system_prompt = f"{chat_system_prompt}\n\n{_runtime_override}"
            logger.info("[skill] Matched: %s for message: %s", _active_skill_meta.get("skill_id") if _active_skill_meta else "?", last_user_message[:60])
            try:
                from app.services.skill_feedback import record_skill_execution

                _skill_exec = await record_skill_execution(
                    db,
                    business_profile_id=scope.business_profile_id,
                    skill_id=_active_skill_meta.get("skill_id", ""),
                    skill_version=_active_skill_meta.get("skill_version"),
                    match_tier="forced" if _forced_skill_id else None,
                    match_score=None,
                    user_message=last_user_message,
                    ops_domain="growth_ops",
                    chat_session_id=str((request.context or {}).get("sessionId", "") or ""),
                )
                billing_context["_skill_execution_id"] = str(_skill_exec.id)
                # Streaming responses can outlive the request-scoped DB dependency.
                # Persist the activation before returning the stream so the
                # feedback dispatcher can later observe the outcome update.
                await db.commit()
            except Exception as _rec_exc:
                logger.debug("Skill execution recording failed: %s", _rec_exc)
    except Exception as _skill_exc:
        logger.debug("Skill matching failed: %s", _skill_exc)

    _stream_context = dict(billing_context)
    if _active_skill_meta:
        _stream_context["_active_skill"] = _active_skill_meta

    _stream_context = await _prepare_adaptive_execution_context(
        db,
        _stream_context,
        business_profile_id=scope.business_profile_id,
        ops_domain="growth_ops",
        active_skill_meta=_active_skill_meta,
        selection_query=last_user_message,
    )
    _adaptive_required = _adaptive_execution_requested(_stream_context, _active_skill_meta)

    use_growth_analysis_runtime = _growth_requires_advanced_analysis_runtime(
        last_user_message,
        _stream_context,
    )
    if _adaptive_required and use_growth_analysis_runtime:
        async def adaptive_runtime_error_stream():
            yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error='Adaptive execution requires the local_gpu runtime and cannot run in growth analysis runtime mode.', error_code='adaptive_execution_runtime_unavailable', model=get_growth_llm().model, trace_id=trace_id, failure_code='runtime_unavailable', failure_detail='Adaptive execution requests are fail-closed and do not fall back to growth analysis runtime.'))}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        return StreamingResponse(adaptive_runtime_error_stream(), media_type="text/event-stream", headers=sse_headers)
    if _adaptive_required:
        try:
            from app.services.adaptive_execution_runtime import (
                AdaptiveExecutionSelectionError,
                maybe_select_adaptive_execution,
                merge_adaptive_execution_context,
            )

            _skill_execution_id = None
            _skill_execution_raw = str(_stream_context.get("_skill_execution_id") or "").strip()
            if _skill_execution_raw:
                try:
                    _skill_execution_id = UUID(_skill_execution_raw)
                except Exception:
                    _skill_execution_id = None

            _selection = await maybe_select_adaptive_execution(
                db,
                business_profile_id=scope.business_profile_id,
                ops_domain="growth_ops",
                context=_stream_context,
                active_skill_meta=_active_skill_meta,
                skill_execution_id=_skill_execution_id,
            )
            if _selection is None:
                async def adaptive_unavailable_stream():
                    yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error='Adaptive execution is required but not enabled for this request.', error_code='adaptive_execution_unavailable', model=get_growth_llm().model, trace_id=trace_id, failure_code='adaptive_execution_unavailable', failure_detail='Adaptive execution is required but no strict local_gpu selection could be resolved.'))}\n\n"
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"

                return StreamingResponse(adaptive_unavailable_stream(), media_type="text/event-stream", headers=sse_headers)
            _stream_context = merge_adaptive_execution_context(_stream_context, _selection)
        except AdaptiveExecutionSelectionError as exc:
            failure_detail = exc.failure_detail
            failure_code = exc.failure_code
            failure_selection = exc.selection.as_metadata()
            async def adaptive_error_stream():
                yield f"data: {json.dumps(_build_adaptive_execution_sse_error_payload(error=failure_detail, error_code='adaptive_execution_selection_failed', model=get_growth_llm().model, trace_id=trace_id, failure_code=failure_code, failure_detail=failure_detail, selection=failure_selection))}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"

            return StreamingResponse(adaptive_error_stream(), media_type="text/event-stream", headers=sse_headers)
    requested_workspace_mode = (
        str(_stream_context.get("chat_mode") or _stream_context.get("chatMode") or "").strip().lower()
        == "workspace"
    )
    if use_growth_analysis_runtime and not workspace_tool_runtime_orchestrator.coding_runtime.is_configured():
        use_growth_analysis_runtime = False
    runtime_context = dict(_stream_context or {})
    if use_growth_analysis_runtime:
        runtime_context.update(
            {
                "sandbox_enabled": True,
                "sandbox_mode": "force",
                "chat_mode": "workspace",
                "coding_intent": "growth_analysis",
            }
        )
    else:
        runtime_context["chat_mode"] = "workspace" if requested_workspace_mode else "ops"
    runtime_system_prompt = chat_system_prompt
    if use_growth_analysis_runtime:
        runtime_system_prompt = f"{chat_system_prompt}\n\n{_growth_analysis_runtime_contract()}"
        stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
            domain="growth",
            context=runtime_context,
            messages=[message.model_dump() for message in request.messages],
            system_prompt=runtime_system_prompt,
            db=db,
            current_user=current_user,
            http_request=http_request,
        )
        return StreamingResponse(
            persist_context_studio_stream(
                source=stream,
                domain="growth",
                context=runtime_context,
                messages=[message.model_dump() for message in request.messages],
                system_prompt=runtime_system_prompt,
                current_user=current_user,
            ),
            media_type="text/event-stream",
            headers=sse_headers,
        )

    lane_decision = workspace_tool_runtime_orchestrator.resolve_lane(
        domain="growth",
        context=runtime_context,
    )
    if lane_decision.use_sandbox:
        stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
            domain="growth",
            context=runtime_context,
            messages=[message.model_dump() for message in request.messages],
            system_prompt=chat_system_prompt,
            db=db,
            current_user=current_user,
            http_request=http_request,
        )
        return StreamingResponse(
            persist_context_studio_stream(
                source=stream,
                domain="growth",
                context=_stream_context,
                messages=[message.model_dump() for message in request.messages],
                system_prompt=chat_system_prompt,
                current_user=current_user,
            ),
            media_type="text/event-stream",
            headers=sse_headers,
        )
    # Direct LLM path: sandbox not available — stream via orchestrator's
    # direct LLM lane with native tool loop.
    stream = workspace_tool_runtime_orchestrator.stream_chat_turn(
        domain="growth",
        context=runtime_context,
        messages=[message.model_dump() for message in request.messages],
        system_prompt=chat_system_prompt,
        db=db,
        current_user=current_user,
        http_request=http_request,
    )
    return StreamingResponse(
        persist_context_studio_stream(
            source=stream,
            domain="growth",
            context=runtime_context,
            messages=[message.model_dump() for message in request.messages],
            system_prompt=chat_system_prompt,
            current_user=current_user,
        ),
        media_type="text/event-stream",
        headers=sse_headers,
    )


# =============================================================================
# ACTION-AWARE CHAT ENDPOINTS
# =============================================================================

class ChatAttachment(BaseModel):
    """Attachment in chat message"""
    id: str
    type: str  # lead, signal, playbook, artifact
    name: str
    content: Optional[str] = None  # JSON-serialized data

class ActionProposal(BaseModel):
    """Proposed action from the AI"""
    action_type: str  # send_email, send_linkedin_message, etc.
    title: str
    description: str
    target_type: Optional[str] = None  # lead, signal, etc.
    target_id: Optional[str] = None
    payload: Dict[str, Any]  # Action-specific data
    confidence: float = 0.8
    reasoning: str

class ActionChatRequest(BaseModel):
    """Request for action-aware chat"""
    messages: List[ChatMessage]
    mode: str = "chat"
    attachments: Optional[List[ChatAttachment]] = None
    context: Optional[Dict[str, Any]] = None

class ActionChatResponse(BaseModel):
    """Response that may include proposed actions"""
    success: bool
    content: Optional[str] = None  # Text response
    proposed_actions: Optional[List[ActionProposal]] = None  # Actions to confirm
    error: Optional[str] = None
    model: Optional[str] = None


class PromptDebugResponse(BaseModel):
    success: bool
    system_prompt: str
    runtime_context: Dict[str, Any]
    evidence_xml: Optional[str] = None

# Action intent keywords for detection
ACTION_INTENTS = {
    "send_email": ["send email", "email them", "send an email", "compose email", "draft email", "email this lead"],
    "send_linkedin_message": ["send linkedin", "linkedin message", "dm on linkedin", "message on linkedin", "reach out on linkedin"],
    "send_twitter_dm": ["twitter dm", "tweet them", "dm on twitter"],
    "update_lead_stage": ["move to", "update stage", "change stage", "move lead", "advance lead"],
    "qualify_signal": ["qualify", "mark as qualified", "this is qualified"],
    "dismiss_signal": ["dismiss", "ignore", "not relevant", "mark as irrelevant"],
    "generate_artifact": ["generate", "create content", "write email", "draft outreach", "create sequence"],
}

def detect_action_intent(message: str, attachments: List[ChatAttachment] = None) -> Optional[Dict[str, Any]]:
    """
    Detect if the user wants to perform an action based on their message and attachments.
    Returns action type and extracted parameters if detected.
    """
    message_lower = message.lower()

    for action_type, keywords in ACTION_INTENTS.items():
        for keyword in keywords:
            if keyword in message_lower:
                # Found an intent - extract context from attachments
                return {
                    "action_type": action_type,
                    "keyword_matched": keyword,
                    "has_attachments": bool(attachments and len(attachments) > 0),
                }

    return None


def get_action_system_prompt(
    mode: str,
    attachments: List[ChatAttachment] = None,
) -> str:
    """Get system prompt for action-aware chat."""

    base_prompt = """You are a Growth Engine AI assistant that can both answer questions AND propose actions.

When the user asks you to DO something (send email, reach out, move a lead, etc.), you should:
1. Analyze the attached data (if any)
2. Determine the specific action needed
3. Return a JSON action proposal in your response

IMPORTANT: When proposing an action, include a JSON block in your response like this:
```json
{
  "action_type": "send_email|send_linkedin_message|update_lead_stage|qualify_signal|dismiss_signal|generate_artifact",
  "title": "Brief action title",
  "description": "What this action will do",
  "target_type": "lead|signal|playbook|artifact",
  "target_id": "id from attachment if available",
  "payload": {
    "to": "recipient email or name",
    "subject": "email subject if applicable",
    "body": "message content",
    ... other relevant fields
  },
  "confidence": 0.8,
  "reasoning": "Why this action is appropriate"
}
```

If the user is just asking a question (not requesting an action), respond normally without a JSON block.

Keep non-action responses structured, specific, and complete; do not force a short word cap."""

    # Add mode-specific instructions
    mode_instructions = {
        "chat": "\n\nYou are in Chat mode - focus on answering questions and proposing simple actions.",
        "browser": "\n\nYou are in Browser mode - you can propose web actions like sending LinkedIn messages, researching profiles, etc.",
        "code": "\n\nYou are in Code mode - you can propose generating scripts, automation code, or data transformations.",
        "auto": "\n\nYou are in Auto mode - intelligently determine whether to answer questions or propose actions based on context.",
    }

    prompt = base_prompt + mode_instructions.get(mode, mode_instructions["chat"])
    # Add attachment context
    if attachments:
        prompt += "\n\n--- ATTACHED DATA ---\n"
        for att in attachments:
            prompt += f"\n[{att.type.upper()}: {att.name}]\n"
            if att.content:
                try:
                    parsed = json.loads(att.content)
                    # Extract key fields based on type
                    if att.type == "lead":
                        prompt += f"Email: {parsed.get('email', 'N/A')}\n"
                        prompt += f"LinkedIn: {parsed.get('linkedin_url', 'N/A')}\n"
                        prompt += f"Company: {parsed.get('company_name', 'N/A')}\n"
                        prompt += f"Title: {parsed.get('job_title', 'N/A')}\n"
                        prompt += f"Stage: {parsed.get('stage', 'N/A')}\n"
                    elif att.type == "signal":
                        prompt += f"Platform: {parsed.get('platform', 'N/A')}\n"
                        prompt += f"Content: {parsed.get('content', parsed.get('original_content', 'N/A'))[:500]}\n"
                        prompt += f"Author: {parsed.get('author_name', 'N/A')}\n"
                    elif att.type == "playbook":
                        prompt += f"Description: {parsed.get('description', 'N/A')}\n"
                        prompt += f"ICP: {parsed.get('icp', 'N/A')}\n"
                        prompt += f"Trigger: {parsed.get('trigger_source', 'N/A')}\n"
                    elif att.type == "artifact":
                        prompt += f"Type: {parsed.get('artifact_type', 'N/A')}\n"
                        content = parsed.get('content', {})
                        if isinstance(content, dict) and 'emails' in content:
                            prompt += f"Email count: {len(content.get('emails', []))}\n"
                        prompt += f"Content preview: {str(content)[:300]}...\n"
                    prompt += f"ID: {att.id}\n"
                except Exception:
                    prompt += f"Content: {att.content[:500] if att.content else 'N/A'}\n"
        prompt += "--- END ATTACHED DATA ---\n"

    return prompt


async def execute_growth_action_proposal(
    *,
    db: AsyncSession,
    current_user: dict[str, Any],
    action: ActionProposal,
    source: str = "chat_action",
) -> ExecuteActionResponse:
    from app.models.agent_actions import AgentAction, ActionStatus
    from app.services.agent_collaboration import execute_action

    logger.info(f"Executing action: {action.action_type} - {action.title}")

    try:
        agent_action = AgentAction(
            action_type=action.action_type,
            title=action.title,
            description=action.description,
            target_type=action.target_type,
            target_id=UUID(action.target_id) if action.target_id else None,
            payload=action.payload,
            reasoning=action.reasoning,
            confidence=action.confidence,
            status=ActionStatus.APPROVED.value,
            reviewed_by=current_user.get("email", "unknown"),
            reviewed_at=datetime.utcnow(),
            context={"source": source},
        )
        db.add(agent_action)
        await db.flush()

        try:
            result = await execute_action(db, agent_action)
            agent_action.status = ActionStatus.EXECUTED.value
            agent_action.executed_at = datetime.utcnow()
            agent_action.execution_result = result
            await db.commit()

            return ExecuteActionResponse(
                success=True,
                message=f"Action '{action.title}' executed successfully",
                result=result,
            )
        except Exception as exec_error:
            agent_action.status = ActionStatus.FAILED.value
            agent_action.error_message = str(exec_error)
            await db.commit()

            logger.exception(f"Action execution failed: {exec_error}")
            return ExecuteActionResponse(
                success=False,
                error=f"Action execution failed: {str(exec_error)}",
            )

    except Exception as e:
        await db.rollback()
        logger.exception(f"Execute action error: {e}")
        return ExecuteActionResponse(
            success=False,
            error=str(e),
        )


def extract_action_from_response(content: str) -> Optional[ActionProposal]:
    """Extract action proposal from LLM response if present."""
    import re

    # Look for JSON block in response
    json_pattern = r'```json\s*([\s\S]*?)\s*```'
    matches = re.findall(json_pattern, content)

    for match in matches:
        try:
            data = json.loads(match)
            if "action_type" in data:
                return ActionProposal(
                    action_type=data.get("action_type"),
                    title=data.get("title", "Proposed Action"),
                    description=data.get("description", ""),
                    target_type=data.get("target_type"),
                    target_id=data.get("target_id"),
                    payload=data.get("payload", {}),
                    confidence=data.get("confidence", 0.8),
                    reasoning=data.get("reasoning", ""),
                )
        except json.JSONDecodeError:
            continue

    return None


def clean_response_content(content: str) -> str:
    """Remove JSON action blocks from response for cleaner display."""
    import re
    # Remove JSON blocks that contain action_type
    pattern = r'```json\s*\{[^}]*"action_type"[^}]*\}[\s\S]*?```'
    cleaned = re.sub(pattern, '', content)
    cleaned = strip_artifact_markup_for_stream(cleaned)
    # Clean up extra whitespace
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()


@router.post("/chat/action", response_model=ActionChatResponse)
async def action_aware_chat(
    request: ActionChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Action-aware chat endpoint.
    Detects action intents from user messages and attachments,
    returns text responses AND/OR proposed actions for confirmation.
    """

    logger.info(f"Action chat request: mode={request.mode}, attachments={len(request.attachments or [])}")
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=request.context,
            required=True,
            context="growth action chat",
        )
    except HTTPException as exc:
        return ActionChatResponse(
            success=False,
            error=str(exc.detail or "You do not have access to this business profile"),
        )
    if scope is None:
        return ActionChatResponse(success=False, error="Missing business scope")
    billing_context = dict(request.context or {})
    billing_context["business_profile_id"] = str(scope.business_profile_id)
    charge = prepare_cloud_query_charge(
        context=billing_context,
        current_user=current_user,
        model=None,
    )
    billing_error = await guard_cloud_query_credits(
        charge=charge,
        on_check_error=lambda exc: ActionChatResponse(success=False, error=f"Billing check failed: {exc.message}"),
        on_limit_reached=lambda reason: ActionChatResponse(success=False, error=reason),
    )
    if billing_error:
        return billing_error

    # Get the last user message
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        return ActionChatResponse(success=False, error="No user message provided")

    last_user_message = user_messages[-1].content

    # Detect if this looks like an action request
    intent = detect_action_intent(last_user_message, request.attachments)
    logger.info(f"Detected intent: {intent}")

    # Check if LLM is configured
    from app.services.growth_llm import get_growth_llm
    if not get_growth_llm().is_configured():
        return ActionChatResponse(
            success=False,
            error="LLM unavailable: HYBRIE provider is not configured.",
            model="unavailable",
        )

    llm = get_growth_llm()
    action_context = dict(request.context or {})
    action_context["business_profile_id"] = str(scope.business_profile_id)
    action_context.setdefault("surface_mode", "govern" if request.mode != "chat" else "chat")
    action_context.setdefault("mode_context", request.mode or "chat")
    action_context.setdefault("thread_type", "action_thread")
    augmented_action_context = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=action_context,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    persona_selection = select_persona(
        "growth",
        user_prompt=last_user_message,
        context=augmented_action_context,
    )
    assembled_action_prompt = await get_context_studio_system_prompt(
        db=db,
        mode=request.mode,
        persona_selection=persona_selection,
        current_user=current_user,
        user_prompt=last_user_message,
        context=augmented_action_context,
    )
    system_prompt = (
        f"{assembled_action_prompt}\n\n"
        "<action_output_contract>\n"
        "If the user is asking to DO something, return the strongest applicable action proposal as a JSON code block following the action chat schema.\n"
        "If the user is only asking a question, answer normally and do not emit an action JSON block.\n"
        "Ground any action in the attached data and current business/provider context.\n"
        "</action_output_contract>"
    )

    try:
        result = await llm.generate(
            prompt=last_user_message,
            system_prompt=system_prompt,
            temperature=0.5,  # Lower temperature for more consistent action extraction
            max_tokens=MAX_OUTPUT_TOKENS,
        )

        if result.get("success"):
            raw_content = result.get("content", "")

            # Try to extract action proposal
            proposed_action = extract_action_from_response(raw_content)

            # Clean the response content (remove JSON blocks)
            display_content = clean_response_content(raw_content)

            response = ActionChatResponse(
                success=True,
                content=display_content if display_content else None,
                proposed_actions=[proposed_action] if proposed_action else None,
                model=result.get("model"),
            )

            await track_cloud_query_credits(
                charge=charge,
                route_label="growth_action_chat",
            )

            logger.info(f"Action chat response: has_content={bool(display_content)}, has_actions={bool(proposed_action)}")
            return response
        else:
            return ActionChatResponse(
                success=False,
                error=result.get("message", "LLM generation failed"),
            )
    except Exception as e:
        logger.exception(f"Action chat error: {e}")
        return ActionChatResponse(
            success=False,
            error=str(e),
        )


class ExecuteActionRequest(BaseModel):
    """Request to execute a proposed action"""
    action: ActionProposal
    confirmed: bool = True  # User confirmed the action


class ExecuteActionResponse(BaseModel):
    """Response from action execution"""
    success: bool
    message: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@router.post("/chat/action/execute", response_model=ExecuteActionResponse)
async def execute_chat_action(
    request: ExecuteActionRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Execute a confirmed action from the chat interface.
    Creates an AgentAction record and executes it.
    """
    if not request.confirmed:
        return ExecuteActionResponse(
            success=False,
            error="Action not confirmed by user",
        )

    from app.services.capabilities_gateway import execute_capability

    action_context = dict(request.action.payload or {})
    try:
        scope = await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=http_request,
            x_business_profile_id=x_business_profile_id,
            body_context=action_context,
            required=False,
            context="growth action execution",
        )
    except HTTPException as exc:
        return ExecuteActionResponse(
            success=False,
            error=str(exc.detail or "You do not have access to this business profile"),
        )

    if scope is None:
        return await execute_growth_action_proposal(
            db=db,
            current_user=current_user,
            action=request.action,
            source="chat_action_legacy",
        )

    invocation, result = await execute_capability(
        db=db,
        request=http_request,
        current_user=current_user,
        key="execute_action_proposal",
        scope=build_capability_scope(
            context=action_context,
            business_profile_id=str(scope.business_profile_id),
            ops_domain="growth_ops",
            mode="chat",
            default_mode_context="workspace",
        ),
        args={"action": request.action.model_dump()},
        authorized_scope=scope,
        confirmed=True,
    )
    await db.commit()
    return ExecuteActionResponse(
        success=bool(result.get("success")),
        message=(result.get("data") or {}).get("message"),
        result=(result.get("data") or {}).get("result"),
        error=result.get("error"),
    )


@router.post("/chat/prompt-debug", response_model=PromptDebugResponse)
async def growth_chat_prompt_debug(
    request: ChatRequest,
    http_request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_context=request.context,
        required=True,
        context="growth prompt debug",
    )
    user_messages = [m for m in request.messages if m.role == "user"]
    if not user_messages:
        raise HTTPException(status_code=400, detail="No user message provided")
    last_user_message = user_messages[-1].content
    ctx = dict(request.context or {})
    ctx["business_profile_id"] = str(scope.business_profile_id)
    augmented = await augment_business_provider_prompt_context(
        db=db,
        business_profile_id=scope.business_profile_id,
        context=ctx,
        user_prompt=last_user_message,
        current_user=current_user,
    )
    persona_selection = select_persona("growth", user_prompt=last_user_message, context=augmented)
    system_prompt = await get_context_studio_system_prompt(
        db=db,
        mode=request.mode,
        persona_selection=persona_selection,
        current_user=current_user,
        user_prompt=last_user_message,
        context=augmented,
    )
    evidence = build_provider_evidence_bundle(
        connected_tag="connected_business_providers",
        connected_value=str(augmented.get("connected_business_providers") or "").strip() or None,
        lifecycle_summary=str(augmented.get("integration_lifecycle_summary") or "").strip() or None,
        snapshot_tag="live_business_provider_snapshot",
        snapshot_value=str(augmented.get("live_business_provider_snapshot") or "").strip() or None,
        snapshot_status_tag="live_business_provider_snapshot_status",
        snapshot_status_value=str(augmented.get("live_business_provider_snapshot_status") or "").strip() or None,
    )
    return PromptDebugResponse(
        success=True,
        system_prompt=system_prompt,
        runtime_context={k: v for k, v in augmented.items() if v is not None},
        evidence_xml=render_xml_evidence_sections(evidence) or None,
    )


# =============================================================================
# AUTO MODE ENDPOINTS
# =============================================================================

class AutoModeAttachment(BaseModel):
    """Attachment for auto mode messages."""
    id: str
    type: str  # lead, signal, playbook, artifact
    name: str
    content: Optional[str] = None  # JSON serialized data


class AutoModeRequest(BaseModel):
    """Request for auto mode processing."""
    chat_session_id: str
    message: str
    attachments: Optional[List[AutoModeAttachment]] = None
    conversation_history: Optional[List[ChatMessage]] = None


class AutoModeActionProposal(BaseModel):
    """Action proposal from auto mode."""
    id: str
    action_type: str
    title: str
    description: str
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    target_name: Optional[str] = None
    payload: Dict[str, Any] = {}
    confidence: float = 0.0
    reasoning: str = ""
    requires_confirmation: bool = True
    auto_execute_eligible: bool = False


class AutoModeExecutionStep(BaseModel):
    """A single step in auto mode execution."""
    action: str
    description: str
    url: Optional[str] = None
    element: Optional[str] = None
    duration_ms: Optional[int] = None
    success: bool = True
    error: Optional[str] = None


class AutoModeResponse(BaseModel):
    """Response from auto mode processing."""
    success: bool
    intent_type: str  # question, browser_action, code_action, data_action
    content: Optional[str] = None  # For questions - the answer
    action_proposal: Optional[AutoModeActionProposal] = None  # For data_action only
    session_id: Optional[str] = None
    auto_execute_enabled: bool = False
    error: Optional[str] = None
    model: Optional[str] = None
    intent_confidence: float = 0.0

    # Direct execution results (for browser_action, code_action)
    execution_id: Optional[str] = None
    thinking: Optional[str] = None  # LLM reasoning (collapsible)
    thinking_duration_ms: Optional[int] = None  # How long thinking took
    steps: Optional[List[AutoModeExecutionStep]] = None  # Execution steps (collapsible)
    trace_id: Optional[str] = None  # Link to full trace
    extracted_data: Optional[Dict[str, Any]] = None  # Data extracted from execution


@router.post("/chat/auto", response_model=AutoModeResponse)
async def auto_mode_chat(
    request: AutoModeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Process a message in Auto mode with intelligent intent routing.

    Auto mode:
    - Classifies user intent (question, browser_action, code_action, data_action)
    - For questions: Returns a helpful answer
    - For actions: Returns an action proposal for confirmation

    Supports attachments (leads, signals, playbooks, artifacts) for context.
    """
    from app.services.auto_mode import process_auto_mode_message

    logger.info(f"Auto mode request: session={request.chat_session_id}, attachments={len(request.attachments or [])}")

    # Convert attachments to dict format
    attachments = None
    if request.attachments:
        attachments = [
            {
                "id": att.id,
                "type": att.type,
                "name": att.name,
                "content": att.content,
            }
            for att in request.attachments
        ]

    # Convert conversation history
    conversation_history = None
    if request.conversation_history:
        conversation_history = [
            {"role": msg.role, "content": msg.content}
            for msg in request.conversation_history
        ]

    # Process with Auto mode orchestrator
    result = await process_auto_mode_message(
        db=db,
        chat_session_id=request.chat_session_id,
        message=request.message,
        attachments=attachments,
        conversation_history=conversation_history,
        user_id=current_user.get("email"),
    )

    await db.commit()

    # Convert response
    action_proposal = None
    if result.action_proposal:
        action_proposal = AutoModeActionProposal(
            id=result.action_proposal.id,
            action_type=result.action_proposal.action_type,
            title=result.action_proposal.title,
            description=result.action_proposal.description,
            target_type=result.action_proposal.target_type,
            target_id=result.action_proposal.target_id,
            target_name=result.action_proposal.target_name,
            payload=result.action_proposal.payload,
            confidence=result.action_proposal.confidence,
            reasoning=result.action_proposal.reasoning,
            requires_confirmation=result.action_proposal.requires_confirmation,
            auto_execute_eligible=result.action_proposal.auto_execute_eligible,
        )

    # Convert execution steps if present
    steps = None
    if result.steps:
        steps = [
            AutoModeExecutionStep(
                action=step.action,
                description=step.description,
                url=step.url,
                element=step.element,
                duration_ms=step.duration_ms,
                success=step.success,
                error=step.error,
            )
            for step in result.steps
        ]

    return AutoModeResponse(
        success=result.success,
        intent_type=result.intent_type,
        content=result.content,
        action_proposal=action_proposal,
        session_id=result.session_id,
        auto_execute_enabled=result.auto_execute_enabled,
        error=result.error,
        model=result.model,
        intent_confidence=result.intent_confidence,
        # Direct execution fields
        execution_id=result.execution_id,
        thinking=result.thinking,
        thinking_duration_ms=result.thinking_duration_ms,
        steps=steps,
        trace_id=result.trace_id,
        extracted_data=result.extracted_data,
    )


class ExecuteAutoActionRequest(BaseModel):
    """Request to execute an auto mode action."""
    action_id: str
    auto_executed: bool = False  # Was this auto-executed?


class ExecuteAutoActionResponse(BaseModel):
    """Response from auto action execution."""
    success: bool
    message: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@router.post("/chat/auto/execute", response_model=ExecuteAutoActionResponse)
async def execute_auto_action(
    request: ExecuteAutoActionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Execute a confirmed action from auto mode.

    Called when user clicks "Approve" on an action proposal,
    or automatically if auto-execute is enabled.
    """
    from app.services.auto_mode import AutoModeOrchestrator

    logger.info(f"Execute auto action: {request.action_id}, auto_executed={request.auto_executed}")

    orchestrator = AutoModeOrchestrator(db)
    result = await orchestrator.execute_action(
        action_log_id=request.action_id,
        auto_executed=request.auto_executed,
    )

    await db.commit()

    return ExecuteAutoActionResponse(
        success=result.get("success", False),
        message=result.get("summary") or result.get("message"),
        result=result if result.get("success") else None,
        error=result.get("error"),
    )


class CancelAutoActionRequest(BaseModel):
    """Request to cancel an auto mode action."""
    action_id: str


@router.post("/chat/auto/cancel", response_model=ExecuteAutoActionResponse)
async def cancel_auto_action(
    request: CancelAutoActionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Cancel a proposed action from auto mode."""
    from app.services.auto_mode import AutoModeOrchestrator

    logger.info(f"Cancel auto action: {request.action_id}")

    orchestrator = AutoModeOrchestrator(db)
    result = await orchestrator.cancel_action(request.action_id)

    await db.commit()

    return ExecuteAutoActionResponse(
        success=result.get("success", False),
        message=result.get("message"),
        error=result.get("error"),
    )


class ToggleAutoExecuteRequest(BaseModel):
    """Request to toggle auto-execute."""
    chat_session_id: str
    enabled: bool


class ToggleAutoExecuteResponse(BaseModel):
    """Response from toggle auto-execute."""
    success: bool
    auto_execute: bool = False
    error: Optional[str] = None


@router.post("/chat/auto/toggle-auto-execute", response_model=ToggleAutoExecuteResponse)
async def toggle_auto_execute(
    request: ToggleAutoExecuteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """Toggle auto-execute mode for a chat session."""
    from app.services.auto_mode import AutoModeOrchestrator

    logger.info(f"Toggle auto-execute: session={request.chat_session_id}, enabled={request.enabled}")

    orchestrator = AutoModeOrchestrator(db)
    result = await orchestrator.toggle_auto_execute(
        chat_session_id=request.chat_session_id,
        enabled=request.enabled,
    )

    await db.commit()

    return ToggleAutoExecuteResponse(
        success=result.get("success", False),
        auto_execute=result.get("auto_execute", False),
        error=result.get("error"),
    )


# =============================================================================
# AGENT CHAT BROWSER MODE ENDPOINTS
# =============================================================================

CODE_MODEL_OPTIONS = {
    "zai-org/GLM-5.1": {
        "id": "zai-org/GLM-5.1",
        "name": "GLM 5.1",
        "description": "Default (200K context, strong agentic tool-calling, MIT-licensed)",
    },
    "deepseek-ai/DeepSeek-V4-Pro": {
        "id": "deepseek-ai/DeepSeek-V4-Pro",
        "name": "DeepSeek V4 Pro",
        "description": "Reasoning lane (1M context — requires thinking-mode tuning)",
    },
    "deepseek-ai/DeepSeek-V4-Flash": {
        "id": "deepseek-ai/DeepSeek-V4-Flash",
        "name": "DeepSeek V4 Flash",
        "description": "Fast lane (lower-latency variant of V4)",
    },
    "MiniMaxAI/MiniMax-M2.5": {
        "id": "MiniMaxAI/MiniMax-M2.5",
        "name": "MiniMax M2.5",
        "description": "Legacy fallback",
    },
    "minimax-m2.1": {
        "id": "MiniMaxAI/MiniMax-M2.1",
        "name": "MiniMax M2.1",
        "description": "Legacy fallback (fast)",
    },
    "glm-4.7": {
        "id": "zai-org/GLM-4.7-FP8",
        "name": "GLM 4.7",
        "description": "Previous-generation GLM (fallback)",
    },
    "kimi-k2.5": {
        "id": "zai-org/GLM-5.1",
        "name": "GLM 5.1",
        "description": "Legacy alias for the default model",
    },
    "kimi-k2": {
        "id": "zai-org/GLM-5.1",
        "name": "GLM 5.1",
        "description": "Legacy alias for the default model",
    },
}


def _resolve_agent_model_selection(model: Optional[str]) -> str:
    selected = str(model or settings.DEFAULT_AGENT_MODEL).strip()
    option = CODE_MODEL_OPTIONS.get(selected)
    if option:
        return str(option["id"])
    return selected


class BrowserExecuteRequest(BaseModel):
    """Request for agent chat browser execution."""
    chat_session_id: str
    message: str  # User's browser task request
    platform: Optional[str] = None  # Target platform for auth (linkedin, twitter, etc.)
    target_url: Optional[str] = None  # Specific URL to navigate to
    business_profile_id: Optional[str] = None  # For fetching stored browser context
    conversation_history: Optional[List[ChatMessage]] = None
    model: Optional[str] = None  # Model selection key or provider model id


class BrowserExecutionStep(BaseModel):
    """A single step in browser execution."""
    action: str  # navigate, click, type, extract, etc.
    description: str  # Human-readable description
    url: Optional[str] = None
    element: Optional[str] = None
    duration_ms: Optional[int] = None
    screenshot: Optional[str] = None  # base64 if captured
    success: bool = True
    error: Optional[str] = None


class BrowserExecuteResponse(BaseModel):
    """Response from agent chat browser execution."""
    success: bool
    status: str  # pending, running, completed, failed
    execution_id: Optional[str] = None
    vnc_url: Optional[str] = None  # noVNC URL for live viewing

    # Structured response fields
    content: Optional[str] = None  # Clean summary for display (no raw logs)
    thinking: Optional[str] = None  # LLM reasoning (collapsible)
    thinking_duration_ms: Optional[int] = None  # How long thinking took
    steps: Optional[List[BrowserExecutionStep]] = None  # Navigation steps (collapsible)

    # Trace integration
    trace_id: Optional[str] = None  # Link to full trace in Traces tab

    # Additional data
    extracted_data: Optional[Dict[str, Any]] = None  # Data extracted from browser
    error: Optional[str] = None
    model: Optional[str] = None


class BrowserStatusResponse(BaseModel):
    """Browser execution status response."""
    success: bool
    status: str  # pending, running, completed, failed
    execution_id: str
    vnc_url: Optional[str] = None
    progress: Optional[Dict[str, Any]] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


@router.post("/chat/browser/execute", response_model=BrowserExecuteResponse)
async def execute_browser_task(
    request: BrowserExecuteRequest,
    http_request: Request,
    background_tasks: BackgroundTasks,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Execute a browser automation task from Agent Chat.

    This endpoint:
    1. Loads the browser agent prompt from PromptManager
    2. Injects stored browser context (cookies) for authenticated access
    3. Routes to AGENT_BROWSER_SERVICE_URL (headed, with noVNC)
    4. Returns vnc_url for live viewing via Eye icon toggle

    The browser container runs in headed mode with noVNC for visibility.
    """
    import uuid
    from app.services.growth_worker import execute_growth_browser_task

    logger.info(f"Browser execute request: session={request.chat_session_id}, platform={request.platform}")
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=http_request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=request.business_profile_id,
        required=False,
        context="growth browser execute",
    )

    execution_id = f"browser-{uuid.uuid4().hex[:12]}"

    # Get browser service URL - use AGENT service for agent chat (headed with noVNC)
    agent_browser_url = settings.AGENT_BROWSER_SERVICE_URL or settings.GROWTH_BROWSER_SERVICE_URL

    if not agent_browser_url:
        return BrowserExecuteResponse(
            success=False,
            status="failed",
            error="AGENT_BROWSER_SERVICE_URL or GROWTH_BROWSER_SERVICE_URL not configured.",
        )

    # Get noVNC URL for live viewing - use AGENT_NOVNC_URL for agent browser service
    vnc_url = settings.AGENT_NOVNC_URL or settings.GROWTH_NOVNC_URL
    if not vnc_url and agent_browser_url:
        # Try to derive noVNC URL from browser service URL
        # Default noVNC runs on port 6081
        try:
            from urllib.parse import urlparse
            parsed = urlparse(agent_browser_url)
            vnc_url = f"http://{parsed.hostname}:6081/vnc_lite.html?autoconnect=true"
        except Exception:
            pass

    # Load browser agent prompt from PromptManager (strict: no fallback).
    from app.services.prompt_manager import render_prompt

    system_prompt = None
    try:
        system_prompt = await render_prompt(
            db,
            "agent_chat_browser_system",
            {
                "user_request": request.message,
                "context_info": f"Platform: {request.platform}" if request.platform else "General web task",
            }
        )
    except Exception as e:
        logger.error(f"Failed to load browser prompt from PromptManager: {e}")

    if not system_prompt:
        return BrowserExecuteResponse(
            success=False,
            status="failed",
            error="Missing required prompt 'agent_chat_browser_system' in PromptManager.",
        )

    # Build the task prompt
    task_prompt = f"""{system_prompt}

User Request: {request.message}
"""
    if request.target_url:
        task_prompt += f"\nTarget URL: {request.target_url}"
    if request.platform:
        task_prompt += f"\nPlatform: {request.platform}"

    # Determine platform for auth context
    platform = request.platform

    # Try to detect platform from URL first
    if not platform and request.target_url:
        url_lower = (request.target_url or "").lower()
        if "linkedin" in url_lower:
            platform = "linkedin"
        elif "twitter" in url_lower or "x.com" in url_lower:
            platform = "twitter"
        elif "reddit" in url_lower:
            platform = "reddit"
        elif "gmail" in url_lower or "mail.google" in url_lower or "google.com" in url_lower:
            platform = "gmail"

    # If still no platform, try to detect from message content
    if not platform:
        message_lower = request.message.lower()
        if any(kw in message_lower for kw in ['email', 'gmail', 'inbox', 'mail']):
            platform = "gmail"
        elif any(kw in message_lower for kw in ['linkedin', 'profile', 'connection']):
            platform = "linkedin"
        elif any(kw in message_lower for kw in ['twitter', 'tweet', 'x.com']):
            platform = "twitter"
        elif any(kw in message_lower for kw in ['reddit', 'subreddit', 'r/']):
            platform = "reddit"
        elif any(kw in message_lower for kw in ['calendar', 'schedule', 'meeting', 'event']):
            platform = "calendar"

    logger.info(f"Browser task platform detection: platform={platform}, message_preview={request.message[:50]}...")

    # Execute browser task with auth context
    business_profile_uuid = scope.business_profile_id if scope else None

    # Create trace for this execution
    from app.services.trace_logger import ChatTraceLogger
    import time

    trace_id = None
    start_time = time.time()

    try:
        # Start trace logging
        async with ChatTraceLogger(
            db,
            business_profile_id=business_profile_uuid,
            context_type="agent_chat_browser",
        ) as trace:
            trace.set_model("browser-agent", "browser-use")
            await trace.log_user_message(request.message)

            trace_id = str(trace.chat.id) if trace.chat else None

            # Execute with the agent browser service (headed mode with noVNC)
            # Model selection: use request.model or default from settings
            selected_model = _resolve_agent_model_selection(request.model)

            result = await execute_growth_browser_task(
                prompt=task_prompt,
                task_name=execution_id,
                platform=platform,
                use_auth=True,  # Always try to use stored auth
                business_profile_id=business_profile_uuid,
                record_session=True,  # Record for agent chat visibility
                service_url=agent_browser_url,
                model=selected_model,  # Pass model to browser service
            )

            if result.get("error"):
                await trace.log_error(result.get("message") or result.get("error"))
                return BrowserExecuteResponse(
                    success=False,
                    status="failed",
                    execution_id=execution_id,
                    vnc_url=vnc_url,
                    trace_id=trace_id,
                    error=result.get("message") or result.get("error"),
                )

            # Parse result - separate thinking from content
            raw_output = result.get("output", "")
            history = result.get("history", [])

            # Extract thinking and clean content
            thinking = None
            content = raw_output

            # Parse thinking from model_output if present
            if isinstance(raw_output, str):
                # Look for thinking patterns: "thinking=..." or "<thinking>..." blocks
                import re
                thinking_match = re.search(
                    r'(?:thinking[=:"\']|<thinking>)(.*?)(?:["\']|</thinking>|(?=\n\n|\nUser Request:))',
                    raw_output,
                    re.DOTALL | re.IGNORECASE
                )
                if thinking_match:
                    thinking = thinking_match.group(1).strip()

                # Clean content: remove raw execution logs, keep summary
                # Look for clean summary patterns
                summary_patterns = [
                    r'(?:I attempted|I navigated|Current status|To complete|Summary)[:\s]+(.*?)(?=\n\nExecution Steps:|$)',
                    r'^(.*?)(?=\n\n(?:Execution Steps|1\. model_output|<step_info>))',
                ]
                for pattern in summary_patterns:
                    match = re.search(pattern, raw_output, re.DOTALL)
                    if match:
                        content = match.group(1).strip()
                        break
                else:
                    # If no pattern matched, just take first 500 chars and truncate
                    if len(raw_output) > 500:
                        content = raw_output[:500] + "..."

            # Build structured steps from history
            # browser-use returns history in different formats depending on version
            steps = []
            for entry in history:
                if isinstance(entry, dict):
                    # Extract action from various possible formats
                    action = entry.get("action") or entry.get("type") or "navigate"
                    description = entry.get("description", "")

                    # Handle browser-use ActionResult format
                    if not description:
                        # Try to build description from result data
                        if "result" in entry:
                            result_data = entry.get("result")
                            if isinstance(result_data, str):
                                description = result_data[:200]
                            elif isinstance(result_data, list) and result_data:
                                # ActionResult list
                                first_result = result_data[0] if result_data else {}
                                if isinstance(first_result, dict):
                                    description = first_result.get("extracted_content", "") or str(first_result)[:200]
                        elif "model_output" in entry:
                            model_out = entry.get("model_output")
                            if model_out:
                                description = str(model_out)[:200]

                    # Try to extract URL from various sources
                    url = entry.get("url")
                    if not url and "state" in entry:
                        state = entry.get("state", {})
                        if isinstance(state, dict):
                            url = state.get("url")

                    # Determine success from result
                    success = entry.get("success", True)
                    if "result" in entry:
                        result_data = entry.get("result")
                        if isinstance(result_data, list) and result_data:
                            first_result = result_data[0] if result_data else {}
                            if isinstance(first_result, dict):
                                success = first_result.get("is_done", True) or first_result.get("success", True)

                    steps.append(BrowserExecutionStep(
                        action=action if action != "unknown" else "navigate",
                        description=description or f"Step {len(steps) + 1}",
                        url=url,
                        element=entry.get("element"),
                        duration_ms=entry.get("duration_ms"),
                        success=success if success is not None else True,
                        error=entry.get("error"),
                    ))

            # Log to trace
            await trace.log_assistant_message(content)
            for step in steps:
                await trace.log_info(f"Step: {step.action} - {step.description}")

            thinking_duration = int((time.time() - start_time) * 1000)

            return BrowserExecuteResponse(
                success=True,
                status="completed",
                execution_id=execution_id,
                vnc_url=vnc_url,
                content=content,
                thinking=thinking,
                thinking_duration_ms=thinking_duration,
                steps=steps if steps else None,
                trace_id=trace_id,
                extracted_data=result.get("extracted_data"),
                model="browser-agent",
            )

    except Exception as e:
        logger.exception(f"Browser execution error: {e}")
        return BrowserExecuteResponse(
            success=False,
            status="failed",
            execution_id=execution_id,
            vnc_url=vnc_url,
            error=str(e),
        )


@router.get("/chat/browser/status/{execution_id}", response_model=BrowserStatusResponse)
async def get_browser_status(
    execution_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Get the status of a browser execution task.

    This allows the frontend to poll for completion and display progress.
    """
    # For now, since we execute synchronously above, this is mostly for future async support
    # In production, you'd store execution state in DB or Redis

    vnc_url = settings.GROWTH_NOVNC_URL

    return BrowserStatusResponse(
        success=True,
        status="unknown",  # Would be fetched from state store
        execution_id=execution_id,
        vnc_url=vnc_url,
        progress=None,
        result=None,
    )


@router.get("/chat/browser/vnc-url")
async def get_browser_vnc_url(
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Get the noVNC URL for the agent browser service.

    Used by the frontend Eye icon toggle to show/hide live browser view.
    """
    # Use AGENT_NOVNC_URL for the agent browser (headed with noVNC on port 6082)
    vnc_url = settings.AGENT_NOVNC_URL or settings.GROWTH_NOVNC_URL
    agent_browser_url = settings.AGENT_BROWSER_SERVICE_URL or settings.GROWTH_BROWSER_SERVICE_URL

    # Try to check if browser service is available
    browser_ok = False
    if agent_browser_url:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{agent_browser_url.rstrip('/')}/status")
                browser_ok = response.status_code == 200
        except Exception:
            pass

    return {
        "vnc_url": vnc_url,
        "browser_service_url": agent_browser_url,
        "browser_service_available": browser_ok,
        "live_view_enabled": bool(vnc_url and browser_ok),
    }


# =============================================================================
# AGENT CHAT CODE MODE ENDPOINTS
# =============================================================================

class CodeExecuteRequest(BaseModel):
    """Request for agent chat code execution."""
    chat_session_id: str
    code: str  # Code to execute
    language: str = "python"  # python, javascript, shell
    show_in_terminal: bool = True  # Display in terminal window
    timeout: float = 60.0  # Timeout in seconds
    model: Optional[str] = None  # Model key for code generation


class CodeGenerateRequest(BaseModel):
    """Request for code generation + execution."""
    chat_session_id: str
    prompt: str  # Natural language prompt
    language: str = "python"  # Target language
    execute: bool = True  # Execute after generation
    show_in_terminal: bool = True
    timeout: float = 60.0
    model: Optional[str] = None  # Model selection key or provider model id
    # File content for analysis (from attachments)
    file_content: Optional[str] = None
    file_name: Optional[str] = None


class CodeExecuteResponse(BaseModel):
    """Response from code execution."""
    success: bool
    output: Optional[str] = None
    error: Optional[str] = None
    exit_code: int = 0
    language: str = "python"
    duration_ms: Optional[int] = None
    execution_id: Optional[str] = None
    generated_code: Optional[str] = None
    model_used: Optional[str] = None


@router.post("/chat/code/execute", response_model=CodeExecuteResponse)
async def execute_code_task(
    request: CodeExecuteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Execute code via the unified agent container.

    Code is executed in the container's terminal (xterm/tmux) and
    output is captured and returned.
    """
    import httpx

    agent_service_url = settings.AGENT_BROWSER_SERVICE_URL

    if not agent_service_url:
        return CodeExecuteResponse(
            success=False,
            error="Agent service not configured. Set AGENT_BROWSER_SERVICE_URL.",
        )

    execute_url = f"{agent_service_url.rstrip('/')}/code/execute"
    selected_model = _resolve_agent_model_selection(request.model)

    logger.info(f"Code execute request: language={request.language}, model={selected_model}")

    try:
        async with httpx.AsyncClient(timeout=request.timeout + 10) as client:
            response = await client.post(
                execute_url,
                json={
                    "code": request.code,
                    "language": request.language,
                    "show_in_terminal": request.show_in_terminal,
                    "timeout": request.timeout,
                    "model": selected_model,
                }
            )

            if response.status_code == 200:
                result = response.json()
                return CodeExecuteResponse(
                    success=result.get("success", False),
                    output=result.get("output"),
                    error=result.get("error"),
                    exit_code=result.get("exit_code", 0),
                    language=result.get("language", request.language),
                    duration_ms=result.get("duration_ms"),
                    execution_id=result.get("execution_id"),
                )
            else:
                return CodeExecuteResponse(
                    success=False,
                    error=f"Agent service error: {response.status_code}",
                )

    except httpx.ConnectError as e:
        logger.error(f"Cannot connect to agent service: {e}")
        return CodeExecuteResponse(
            success=False,
            error="Cannot connect to agent service. Is the container running?",
        )
    except Exception as e:
        logger.exception(f"Code execution error: {e}")
        return CodeExecuteResponse(
            success=False,
            error=str(e),
        )


@router.post("/chat/code/generate", response_model=CodeExecuteResponse)
async def generate_code_task(
    request: CodeGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    """
    Generate code from natural language prompt and optionally execute it.

    Uses the selected LLM model to generate code, then executes it
    in the unified agent container if execute=True.
    """
    import httpx

    agent_service_url = settings.AGENT_BROWSER_SERVICE_URL

    if not agent_service_url:
        return CodeExecuteResponse(
            success=False,
            error="Agent service not configured. Set AGENT_BROWSER_SERVICE_URL.",
        )

    generate_url = f"{agent_service_url.rstrip('/')}/code/generate"
    selected_model = _resolve_agent_model_selection(request.model)

    logger.info(f"Code generate request: language={request.language}, model={selected_model}")

    try:
        async with httpx.AsyncClient(timeout=request.timeout + 30) as client:
            response = await client.post(
                generate_url,
                json={
                    "prompt": request.prompt,
                    "language": request.language,
                    "execute": request.execute,
                    "show_in_terminal": request.show_in_terminal,
                    "timeout": request.timeout,
                    "model": selected_model,
                    "file_content": request.file_content,
                    "file_name": request.file_name,
                }
            )

            if response.status_code == 200:
                result = response.json()
                return CodeExecuteResponse(
                    success=result.get("success", False),
                    output=result.get("output"),
                    error=result.get("error"),
                    exit_code=result.get("exit_code", 0),
                    language=result.get("language", request.language),
                    duration_ms=result.get("duration_ms"),
                    execution_id=result.get("execution_id"),
                    generated_code=result.get("generated_code"),
                    model_used=result.get("model_used"),
                )
            else:
                return CodeExecuteResponse(
                    success=False,
                    error=f"Agent service error: {response.status_code}",
                )

    except httpx.ConnectError as e:
        logger.error(f"Cannot connect to agent service: {e}")
        return CodeExecuteResponse(
            success=False,
            error="Cannot connect to agent service. Is the container running?",
        )
    except Exception as e:
        logger.exception(f"Code generation error: {e}")
        return CodeExecuteResponse(
            success=False,
            error=str(e),
        )


@router.get("/chat/code/models")
async def list_code_models(
    current_user: dict = Depends(deps.get_current_user),
):
    """
    List available models for code generation.
    """
    return {
        "default": settings.DEFAULT_AGENT_MODEL,
        "models": CODE_MODEL_OPTIONS,
    }
