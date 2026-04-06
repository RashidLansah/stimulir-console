from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.business_scope import BusinessScope, authorize_business_profile_access_or_superadmin
from app.core.config import settings
from app.core.database import get_db
from app.models.user import User
from app.services.capabilities_gateway import (
    CapabilityExecutionError,
    _get_engineering_integration_config,
    _github_api_request,
    _resolve_github_access_token,
    _resolve_github_repo_targets,
    execute_capability,
)

router = APIRouter()


def _require_internal_runtime_key(request: Request) -> None:
    expected = str(getattr(settings, "CODE_RUNTIME_API_KEY", "") or "").strip()
    if not expected:
        raise HTTPException(status_code=500, detail="CODE_RUNTIME_API_KEY not configured")

    header = str(request.headers.get("X-Internal-API-Key") or "").strip()
    auth = str(request.headers.get("Authorization") or "").strip()
    token = header
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if token != expected:
        raise HTTPException(status_code=401, detail="Invalid internal API key")


class GitHubRuntimeContextRequest(BaseModel):
    user_id: str
    business_profile_id: str
    repo_full_name: str


class GitHubDraftPrRequest(BaseModel):
    user_id: str
    business_profile_id: str
    repo_full_name: str
    title: str
    body: str | None = None
    head_branch: str
    base_branch: str | None = None


class GrowthRuntimeRequest(BaseModel):
    user_id: str
    business_profile_id: str


class GrowthSignalsRuntimeRequest(GrowthRuntimeRequest):
    query: str | None = None
    source: str | None = None
    stage: str | None = None
    limit: int | None = None


class GrowthLeadsRuntimeRequest(GrowthRuntimeRequest):
    search: str | None = None
    stage: str | None = None
    enrichment_status: str | None = None
    limit: int | None = None


class GrowthRadarSearchRuntimeRequest(GrowthRuntimeRequest):
    platform: str
    keywords: list[str]
    subreddits: list[str] | None = None
    hashtags: list[str] | None = None
    publications: list[str] | None = None
    substack_publications: list[str] | None = None
    linkedin_keywords: list[str] | None = None
    lookback_window: str | None = None
    use_auth: bool | None = None
    max_results: int | None = None
    exa_max_results: int | None = None


async def _resolve_runtime_github_context(
    *,
    db: AsyncSession,
    user_id: str,
    business_profile_id: str,
    repo_full_name: str,
) -> dict[str, Any]:
    try:
        business_uuid = UUID(str(business_profile_id))
        user_uuid = UUID(str(user_id))
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid runtime GitHub context identifiers") from exc

    current_user = {"id": str(user_uuid)}
    config_row = await _get_engineering_integration_config(
        db=db,
        business_profile_id=business_uuid,
        provider="github_mcp",
        current_user=current_user,
    )
    if config_row is None:
        raise HTTPException(status_code=404, detail="GitHub integration not connected for this workspace")

    try:
        token = await _resolve_github_access_token(config_row)
        repo_target = _resolve_github_repo_targets(
            config_row.config if isinstance(config_row.config, dict) else {},
            str(repo_full_name or "").strip(),
        )[0]
        repo_payload = await _github_api_request(
            token=token,
            method="GET",
            path=f"/repos/{repo_target['owner']}/{repo_target['name']}",
        )
    except CapabilityExecutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    default_branch = "main"
    if isinstance(repo_payload, dict):
        default_branch = str(repo_payload.get("default_branch") or "").strip() or "main"

    return {
        "token": token,
        "repo_full_name": repo_target["full_name"],
        "default_branch": default_branch,
    }


async def _resolve_runtime_growth_scope(
    *,
    db: AsyncSession,
    user_id: str,
    business_profile_id: str,
) -> tuple[dict[str, Any], BusinessScope]:
    try:
        business_uuid = UUID(str(business_profile_id))
        user_uuid = UUID(str(user_id))
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid runtime growth identifiers") from exc

    current_user = {"id": str(user_uuid)}
    profile = await authorize_business_profile_access_or_superadmin(
        db=db,
        business_profile_id=business_uuid,
        current_user=current_user,
    )
    user_result = await db.execute(select(User.is_superadmin).where(User.id == user_uuid))
    current_user["is_superadmin"] = bool(user_result.scalar_one_or_none())
    return current_user, BusinessScope(
        business_profile_id=business_uuid,
        profile=profile,
    )


async def _execute_runtime_growth_capability(
    *,
    db: AsyncSession,
    request: Request,
    payload: GrowthRuntimeRequest,
    capability_key: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    current_user, authorized_scope = await _resolve_runtime_growth_scope(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
    )
    invocation, result = await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=capability_key,
        scope={
            "opsDomain": "growth_ops",
            "businessProfileId": str(authorized_scope.business_profile_id),
            "modeContext": "workspace",
            "surfaceMode": "chat",
        },
        args=args,
        authorized_scope=authorized_scope,
    )
    return {
        "invocation_id": str(invocation.id),
        **(result if isinstance(result, dict) else {"result": result}),
    }


@router.post("/github/context")
async def github_context(
    payload: GitHubRuntimeContextRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _resolve_runtime_github_context(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
        repo_full_name=payload.repo_full_name,
    )


@router.post("/github/draft-pr")
async def create_github_draft_pr(
    payload: GitHubDraftPrRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    context = await _resolve_runtime_github_context(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
        repo_full_name=payload.repo_full_name,
    )
    owner, repo = str(context["repo_full_name"]).split("/", 1)
    base_branch = str(payload.base_branch or context["default_branch"]).strip() or str(context["default_branch"])
    head_branch = str(payload.head_branch or "").strip()
    if not head_branch:
        raise HTTPException(status_code=422, detail="head_branch is required")
    if head_branch == base_branch:
        raise HTTPException(status_code=422, detail="head_branch must differ from base_branch")

    try:
        pr = await _github_api_request(
            token=str(context["token"]),
            method="POST",
            path=f"/repos/{owner}/{repo}/pulls",
            json_body={
                "title": str(payload.title).strip(),
                "body": str(payload.body or "").strip() or None,
                "head": head_branch,
                "base": base_branch,
                "draft": True,
            },
        )
    except CapabilityExecutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return {
        "repo_full_name": context["repo_full_name"],
        "head_branch": head_branch,
        "base_branch": base_branch,
        "number": int((pr or {}).get("number") or 0),
        "url": str((pr or {}).get("html_url") or "").strip() or None,
        "title": str((pr or {}).get("title") or payload.title).strip(),
        "draft": True,
    }


@router.post("/growth/signals/list")
async def growth_list_signals(
    payload: GrowthSignalsRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="list_growth_signals",
        args={
            "query": payload.query,
            "source": payload.source,
            "stage": payload.stage,
            "limit": payload.limit,
        },
    )


@router.post("/growth/signals/search")
async def growth_search_signals(
    payload: GrowthSignalsRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="search_growth_signals",
        args={
            "query": payload.query,
            "source": payload.source,
            "stage": payload.stage,
            "limit": payload.limit,
        },
    )


@router.post("/growth/leads/list")
async def growth_list_leads(
    payload: GrowthLeadsRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="list_growth_leads",
        args={
            "search": payload.search,
            "stage": payload.stage,
            "enrichmentStatus": payload.enrichment_status,
            "limit": payload.limit,
        },
    )


@router.post("/growth/radar/search")
async def growth_run_radar_search(
    payload: GrowthRadarSearchRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="run_growth_radar_search",
        args={
            "platform": payload.platform,
            "keywords": payload.keywords,
            "subreddits": payload.subreddits,
            "hashtags": payload.hashtags,
            "publications": payload.publications,
            "substackPublications": payload.substack_publications,
            "linkedinKeywords": payload.linkedin_keywords,
            "lookbackWindow": payload.lookback_window,
            "useAuth": payload.use_auth,
            "maxResults": payload.max_results,
            "exaMaxResults": payload.exa_max_results,
        },
    )
