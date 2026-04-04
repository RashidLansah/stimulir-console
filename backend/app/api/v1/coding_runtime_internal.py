from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.services.capabilities_gateway import (
    CapabilityExecutionError,
    _get_engineering_integration_config,
    _github_api_request,
    _resolve_github_access_token,
    _resolve_github_repo_targets,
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
