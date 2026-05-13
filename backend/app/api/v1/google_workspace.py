from __future__ import annotations

from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.services.google_workspace import (
    GoogleWorkspaceError,
    GoogleWorkspaceScopeError,
    ensure_google_workspace_access_token,
    get_google_workspace_config,
    google_workspace_status_payload,
    google_scope_metadata_available,
    publish_document_artifact_to_google_doc,
    publish_grid_artifact_to_google_sheet,
)

router = APIRouter(prefix="/google-workspace", tags=["google-workspace"])

Domain = Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]


class GoogleWorkspaceStatusOut(BaseModel):
    connected: bool
    ready: bool
    docs_export_ready: bool = False
    status: str
    enabled: bool
    has_refresh_token: bool
    connection_scope: str
    connected_email: Optional[str] = None
    scope_metadata_available: bool = False
    scopes: list[str] = Field(default_factory=list)
    missing_scopes: list[str] = Field(default_factory=list)
    docs_export_missing_scopes: list[str] = Field(default_factory=list)
    connected_at: Optional[str] = None
    provider: str


class GoogleWorkspaceArtifactIn(BaseModel):
    business_profile_id: UUID
    domain: Domain
    artifact_title: str = Field(default="Generated artifact", min_length=1, max_length=2000)
    artifact_type: str = Field(default="text/markdown", max_length=120)
    artifact_content: str = Field(default="", max_length=1000000)
    artifact_rendered_html: Optional[str] = Field(default=None, max_length=400000)
    artifact_rendered_text: Optional[str] = Field(default=None, max_length=250000)


class PublishGoogleDocOut(BaseModel):
    success: bool
    document_id: Optional[str] = None
    url: Optional[str] = None
    error: Optional[str] = None


class PublishGoogleSheetOut(BaseModel):
    success: bool
    spreadsheet_id: Optional[str] = None
    url: Optional[str] = None
    sheet_count: int = 0
    error: Optional[str] = None


async def _resolve_required_business_profile_id(
    *,
    request: Request,
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
    db: AsyncSession,
    current_user: dict,
    context: str,
) -> UUID:
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=body_business_profile_id,
        required=True,
        context=context,
    )
    if scope is None:
        raise HTTPException(status_code=400, detail=f"business_profile_id is required for {context}")
    return scope.business_profile_id


def _current_user_uuid(current_user: dict) -> UUID:
    raw = str(current_user.get("id") or "").strip()
    try:
        return UUID(raw)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid authenticated user id") from exc


def _scope_error_to_http_exception(
    db: AsyncSession,
    business_profile_id: UUID,
    exc: GoogleWorkspaceScopeError,
) -> HTTPException:
    """Turn a scope error into a 409 with a needs_reconnect payload.

    `missing_scopes` is best-effort: we use the value attached to the exception
    if present, and otherwise fall back to an empty list (the frontend treats
    missing_scopes=[] + needs_reconnect=true as 'reconnect to grant updated
    permissions').
    """
    return HTTPException(
        status_code=exc.status_code or 409,
        detail={
            "detail": exc.message,
            "status": "needs_reconnect",
            "needs_reconnect": True,
            "missing_scopes": list(exc.missing_scopes or []),
            "business_profile_id": str(business_profile_id),
        },
    )


@router.get("/status", response_model=GoogleWorkspaceStatusOut)
async def google_workspace_status(
    request: Request,
    business_profile_id: UUID,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        db=db,
        current_user=current_user,
        context="google workspace status",
    )
    row = await get_google_workspace_config(
        db,
        business_profile_id=resolved_business_profile_id,
        owner_user_id=_current_user_uuid(current_user),
    )
    if row and row.enabled and row.token_encrypted and not google_scope_metadata_available(row):
        try:
            _, row = await ensure_google_workspace_access_token(
                db,
                business_profile_id=resolved_business_profile_id,
                owner_user_id=_current_user_uuid(current_user),
            )
            await db.commit()
        except Exception:
            await db.rollback()
    return GoogleWorkspaceStatusOut(**google_workspace_status_payload(row))


@router.post("/artifacts/publish-doc", response_model=PublishGoogleDocOut)
async def publish_google_doc(
    payload: GoogleWorkspaceArtifactIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="google docs artifact publish",
    )
    try:
        result = await publish_document_artifact_to_google_doc(
            db,
            business_profile_id=resolved_business_profile_id,
            owner_user_id=_current_user_uuid(current_user),
            artifact_title=payload.artifact_title,
            artifact_type=payload.artifact_type,
            artifact_content=payload.artifact_content,
            artifact_rendered_text=payload.artifact_rendered_text,
            artifact_rendered_html=payload.artifact_rendered_html,
        )
    except GoogleWorkspaceScopeError as exc:
        raise _scope_error_to_http_exception(
            db, resolved_business_profile_id, exc
        ) from exc
    except GoogleWorkspaceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return PublishGoogleDocOut(success=True, **result)


@router.post("/artifacts/publish-sheet", response_model=PublishGoogleSheetOut)
async def publish_google_sheet(
    payload: GoogleWorkspaceArtifactIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    resolved_business_profile_id = await _resolve_required_business_profile_id(
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        db=db,
        current_user=current_user,
        context="google sheets artifact publish",
    )
    try:
        result = await publish_grid_artifact_to_google_sheet(
            db,
            business_profile_id=resolved_business_profile_id,
            owner_user_id=_current_user_uuid(current_user),
            artifact_title=payload.artifact_title,
            artifact_content=payload.artifact_content,
        )
    except GoogleWorkspaceScopeError as exc:
        raise _scope_error_to_http_exception(
            db, resolved_business_profile_id, exc
        ) from exc
    except GoogleWorkspaceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return PublishGoogleSheetOut(success=True, **result)
