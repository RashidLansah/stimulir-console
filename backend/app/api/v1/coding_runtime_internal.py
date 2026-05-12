from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
from pathlib import Path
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
    list_capability_definitions,
    serialize_definition,
)
from app.services.browser_use import browser_use_service

router = APIRouter()
logger = logging.getLogger(__name__)
AI_PRICING_SKILL_DIR = Path(__file__).resolve().parents[3] / "skills" / "ai_pricing_analysis"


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


class CapabilityRuntimeRequest(BaseModel):
    user_id: str
    business_profile_id: str
    ops_domain: str | None = "engineering_ops"
    scope: dict[str, Any] | None = None


class CapabilityExecuteRuntimeRequest(CapabilityRuntimeRequest):
    key: str
    args: dict[str, Any] | None = None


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


class GrowthLeadCreateRuntimeRequest(GrowthRuntimeRequest):
    lead: dict[str, Any]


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


class GrowthQuickSearchRuntimeRequest(GrowthRuntimeRequest):
    query: str
    source: str | None = None
    stage: str | None = None
    limit: int | None = None
    fresh: bool | None = False
    platform: str | None = "web_search"
    keywords: list[str] | None = None
    lookbackWindow: str | None = None
    useAuth: bool | None = None
    maxResults: int | None = None
    exaMaxResults: int | None = None


class GrowthResearchRuntimeRequest(GrowthRuntimeRequest):
    query: str | None = None
    companies: list[str] | None = None
    targetUrls: list[str] | None = None
    icpContext: str | None = None
    maxResults: int | None = None
    artifactName: str | None = None
    useBrowser: bool | None = None
    browserEnrichmentLimit: int | None = None
    browserTimeoutSeconds: int | None = None


class BrowserUseRuntimeRequest(CapabilityRuntimeRequest):
    task: str
    cookies: list[dict[str, Any]] | None = None
    localStorage: list[dict[str, Any]] | None = None
    extensionContext: dict[str, Any] | None = None
    userProvidedInput: dict[str, Any] | None = None
    taskId: str | None = None
    recordSession: bool | None = True
    attemptCount: int | None = None
    browserServiceUrl: str | None = None


class AiPricingAnalysisRuntimeRequest(CapabilityRuntimeRequest):
    workload: dict[str, Any]
    outputDir: str | None = None
    noHybrie: bool | None = True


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
        repo_full_name=repo_full_name,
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
    canonical_repo_full_name = repo_target["full_name"]
    if isinstance(repo_payload, dict):
        default_branch = str(repo_payload.get("default_branch") or "").strip() or "main"
        canonical_repo_full_name = str(repo_payload.get("full_name") or "").strip() or canonical_repo_full_name

    return {
        "token": token,
        "repo_full_name": canonical_repo_full_name,
        "default_branch": default_branch,
    }


async def _find_runtime_github_pr_by_head(
    *,
    token: str,
    owner: str,
    repo: str,
    head_branch: str,
    head_owner: str | None = None,
    base_branch: str | None = None,
) -> dict[str, Any] | None:
    params: dict[str, Any] = {
        "state": "open",
        "head": f"{str(head_owner or owner).strip() or owner}:{head_branch}",
    }
    if str(base_branch or "").strip():
        params["base"] = str(base_branch).strip()

    pulls = await _github_api_request(
        token=token,
        method="GET",
        path=f"/repos/{owner}/{repo}/pulls",
        params=params,
    )
    if not isinstance(pulls, list):
        return None

    normalized_head = str(head_branch or "").strip()
    normalized_base = str(base_branch or "").strip()
    for pull in pulls:
        if not isinstance(pull, dict):
            continue
        head = pull.get("head") if isinstance(pull.get("head"), dict) else {}
        base = pull.get("base") if isinstance(pull.get("base"), dict) else {}
        if str(head.get("ref") or "").strip() != normalized_head:
            continue
        if normalized_base and str(base.get("ref") or "").strip() != normalized_base:
            continue
        return pull

    return None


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


async def _resolve_runtime_business_scope(
    *,
    db: AsyncSession,
    user_id: str,
    business_profile_id: str,
) -> tuple[dict[str, Any], BusinessScope]:
    try:
        business_uuid = UUID(str(business_profile_id))
        user_uuid = UUID(str(user_id))
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid runtime capability identifiers") from exc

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


def _runtime_capability_scope(
    *,
    payload: CapabilityRuntimeRequest,
    authorized_scope: BusinessScope,
) -> dict[str, Any]:
    ops_domain = str(payload.ops_domain or "engineering_ops").strip() or "engineering_ops"
    scope = dict(payload.scope or {})
    scope.update(
        {
            "opsDomain": ops_domain,
            "businessProfileId": str(authorized_scope.business_profile_id),
            "modeContext": scope.get("modeContext") or "workspace",
            "surfaceMode": scope.get("surfaceMode") or "chat",
            "runtime": "code-runtime",
            "agentRuntime": "agent-os-pi",
        }
    )
    return scope


async def _execute_runtime_capability(
    *,
    db: AsyncSession,
    request: Request,
    payload: CapabilityRuntimeRequest,
    capability_key: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    current_user, authorized_scope = await _resolve_runtime_business_scope(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
    )
    invocation, result = await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=capability_key,
        scope=_runtime_capability_scope(payload=payload, authorized_scope=authorized_scope),
        args=args,
        authorized_scope=authorized_scope,
    )
    return {
        "invocation_id": str(invocation.id),
        "capability_key": capability_key,
        **(result if isinstance(result, dict) else {"result": result}),
    }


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


@router.post("/capabilities/list")
async def capability_list(
    payload: CapabilityRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    current_user, authorized_scope = await _resolve_runtime_business_scope(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
    )
    definitions = list_capability_definitions(
        scope=_runtime_capability_scope(payload=payload, authorized_scope=authorized_scope),
        current_user=current_user,
    )
    return {
        "capabilities": [serialize_definition(definition) for definition in definitions],
        "count": len(definitions),
        "ops_domain": str(payload.ops_domain or "engineering_ops").strip() or "engineering_ops",
        "business_profile_id": str(authorized_scope.business_profile_id),
    }


@router.post("/capabilities/execute")
async def capability_execute(
    payload: CapabilityExecuteRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    key = str(payload.key or "").strip()
    if not key:
        raise HTTPException(status_code=422, detail="key is required")
    return await _execute_runtime_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key=key,
        args=payload.args or {},
    )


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

    token = str(context["token"])
    pr: dict[str, Any] | None = None
    create_error: CapabilityExecutionError | None = None

    verify_owner = owner
    verify_repo = repo
    verify_head_owner = owner

    try:
        created_pr = await _github_api_request(
            token=token,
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
        if isinstance(created_pr, dict):
            pr = created_pr
            base_payload = created_pr.get("base") if isinstance(created_pr.get("base"), dict) else {}
            base_repo_payload = base_payload.get("repo") if isinstance(base_payload.get("repo"), dict) else {}
            base_full_name = str(base_repo_payload.get("full_name") or "").strip()
            if "/" in base_full_name:
                verify_owner, verify_repo = base_full_name.split("/", 1)

            head_payload = created_pr.get("head") if isinstance(created_pr.get("head"), dict) else {}
            head_user_payload = head_payload.get("user") if isinstance(head_payload.get("user"), dict) else {}
            verify_head_owner = str(head_user_payload.get("login") or "").strip() or verify_owner
    except CapabilityExecutionError as exc:
        create_error = exc

    try:
        verified_pr = await _find_runtime_github_pr_by_head(
            token=token,
            owner=verify_owner,
            repo=verify_repo,
            head_branch=head_branch,
            head_owner=verify_head_owner,
            base_branch=base_branch,
        )
    except CapabilityExecutionError as exc:
        if create_error is not None:
            raise HTTPException(status_code=create_error.status_code, detail=create_error.message) from create_error
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    if verified_pr is None and create_error is not None:
        raise HTTPException(status_code=create_error.status_code, detail=create_error.message) from create_error

    if verified_pr is None:
        logger.error(
            "coding-runtime github draft-pr was not observable after create repo=%s head=%s base=%s create_payload=%s",
            context["repo_full_name"],
            head_branch,
            base_branch,
            pr,
        )
        raise HTTPException(status_code=502, detail="GitHub did not report a persisted draft PR for this branch")

    pr = verified_pr

    if not isinstance(pr, dict):
        logger.error(
            "coding-runtime github draft-pr returned non-dict payload repo=%s head=%s base=%s payload_type=%s",
            context["repo_full_name"],
            head_branch,
            base_branch,
            type(pr).__name__,
        )
        raise HTTPException(status_code=502, detail="GitHub API returned an invalid draft PR response")

    pr_number = int(pr.get("number") or 0)
    pr_url = str(pr.get("html_url") or "").strip() or None
    if pr_number <= 0 or not pr_url:
        logger.error(
            "coding-runtime github draft-pr missing required fields repo=%s head=%s base=%s payload=%s",
            context["repo_full_name"],
            head_branch,
            base_branch,
            pr,
        )
        raise HTTPException(status_code=502, detail="GitHub API returned an incomplete draft PR response")

    return {
        "repo_full_name": context["repo_full_name"],
        "head_branch": head_branch,
        "base_branch": base_branch,
        "number": pr_number,
        "url": pr_url,
        "title": str(pr.get("title") or payload.title).strip(),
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


@router.post("/growth/leads/create")
async def growth_create_lead(
    payload: GrowthLeadCreateRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="create_growth_lead",
        args={"lead": payload.lead},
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


@router.post("/growth/search/quick")
async def growth_quick_search(
    payload: GrowthQuickSearchRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    if payload.fresh:
        keywords = payload.keywords or [payload.query]
        return await _execute_runtime_growth_capability(
            db=db,
            request=request,
            payload=payload,
            capability_key="run_choreo_growth_radar_search",
            args={
                "platform": payload.platform or "web_search",
                "keywords": keywords,
                "lookbackWindow": payload.lookbackWindow,
                "useAuth": payload.useAuth,
                "maxResults": payload.maxResults or payload.limit,
                "exaMaxResults": payload.exaMaxResults,
            },
        )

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


@router.post("/growth/research")
async def growth_research(
    payload: GrowthResearchRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    return await _execute_runtime_growth_capability(
        db=db,
        request=request,
        payload=payload,
        capability_key="run_choreo_growth_research",
        args={
            "query": payload.query,
            "companies": payload.companies,
            "targetUrls": payload.targetUrls,
            "icpContext": payload.icpContext,
            "maxResults": payload.maxResults,
            "artifactName": payload.artifactName,
            "useBrowser": payload.useBrowser,
            "browserEnrichmentLimit": payload.browserEnrichmentLimit,
            "browserTimeoutSeconds": payload.browserTimeoutSeconds,
        },
    )


@router.post("/browser/task")
async def browser_task(
    payload: BrowserUseRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    current_user, authorized_scope = await _resolve_runtime_business_scope(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
    )
    task = str(payload.task or "").strip()
    if not task:
        raise HTTPException(status_code=422, detail="task is required")
    extension_context = dict(payload.extensionContext or {})
    extension_context.setdefault("runtime", "code-runtime")
    extension_context.setdefault("agentRuntime", "agent-os-pi")
    extension_context.setdefault("opsDomain", str(payload.ops_domain or "engineering_ops"))
    extension_context.setdefault("businessProfileId", str(authorized_scope.business_profile_id))
    extension_context.setdefault("userId", str(current_user.get("id") or payload.user_id))
    result = await browser_use_service.execute_task(
        task_description=task,
        cookies=payload.cookies or [],
        local_storage=payload.localStorage or [],
        extension_context=extension_context,
        user_provided_input=payload.userProvidedInput,
        task_id=payload.taskId,
        record_session=payload.recordSession is not False,
        attempt_count=payload.attemptCount,
        browser_service_url=payload.browserServiceUrl,
    )
    return {
        "success": bool(isinstance(result, dict) and result.get("success")),
        "browser_use": result,
        "business_profile_id": str(authorized_scope.business_profile_id),
    }


@router.post("/skills/ai-pricing-analysis/run")
async def run_ai_pricing_analysis(
    payload: AiPricingAnalysisRuntimeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_internal_runtime_key(request)
    _, authorized_scope = await _resolve_runtime_business_scope(
        db=db,
        user_id=payload.user_id,
        business_profile_id=payload.business_profile_id,
    )
    if not isinstance(payload.workload, dict) or not payload.workload:
        raise HTTPException(status_code=422, detail="workload is required")

    runner = AI_PRICING_SKILL_DIR / "scripts" / "run_analysis.py"
    if not runner.exists():
        raise HTTPException(status_code=500, detail="AI pricing analysis runner is not installed")

    output_dir = Path(payload.outputDir).expanduser() if payload.outputDir else Path(
        tempfile.mkdtemp(prefix="stimulir-ai-pricing-")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    workload_path = output_dir / "workload.json"
    workload_path.write_text(json.dumps(payload.workload, indent=2) + "\n", encoding="utf-8")

    cmd = [sys.executable, str(runner), str(workload_path), str(output_dir)]
    if payload.noHybrie is not False:
        cmd.append("--no-hybrie")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(AI_PRICING_SKILL_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_raw, stderr_raw = await proc.communicate()
    stdout = stdout_raw.decode("utf-8", errors="replace")
    stderr = stderr_raw.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise HTTPException(
            status_code=502,
            detail={
                "message": "AI pricing analysis runner failed",
                "exit_code": proc.returncode,
                "stdout": stdout[-4000:],
                "stderr": stderr[-4000:],
            },
        )

    manifest: dict[str, Any] = {}
    try:
        parsed = json.loads(stdout)
        if isinstance(parsed, dict):
            manifest = parsed
    except Exception:
        manifest = {"stdout": stdout}

    return {
        "success": True,
        "skill": "ai_pricing_analysis",
        "business_profile_id": str(authorized_scope.business_profile_id),
        "output_dir": str(output_dir),
        "workload_path": str(workload_path),
        "manifest": manifest,
        "stderr": stderr[-4000:],
    }
