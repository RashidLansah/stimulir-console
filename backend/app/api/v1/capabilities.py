from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.services.capabilities_gateway import (
    confirm_capability,
    execute_capability,
    handle_ui_event,
    list_capability_definitions,
    serialize_definition,
)

router = APIRouter()


class CapabilityFilters(BaseModel):
    statuses: List[str] = Field(default_factory=list)
    assignee: List[str] = Field(default_factory=list)
    taskTypes: List[str] = Field(default_factory=list)
    search: Optional[str] = None


class CapabilityScope(BaseModel):
    businessProfileId: Optional[str] = None
    opsDomain: Literal["finance_ops", "growth_ops", "engineering_ops"]
    monthKey: Optional[str] = None
    taskId: Optional[str] = None
    topicId: Optional[str] = None
    sessionId: Optional[str] = None
    mode: Literal["chat", "govern"]
    modeContext: Optional[Literal["workspace", "task", "swipe", "list", "board", "setup"]] = None
    filters: CapabilityFilters = Field(default_factory=CapabilityFilters)


class CapabilityDefinitionOut(BaseModel):
    key: str
    kind: Literal["query", "action", "ui"]
    title: str
    description: str
    domains: List[str]
    mutates: bool
    requiresConfirmation: bool
    auditLevel: Literal["none", "standard", "high"]
    extAppSupported: bool
    inputSchema: Dict[str, Any]
    outputSchema: Dict[str, Any]


class CapabilityListResponse(BaseModel):
    capabilities: List[CapabilityDefinitionOut]


class ExtAppCard(BaseModel):
    cardId: str
    type: Literal[
        "business_profile_confirm",
        "plan_selection",
        "integration_connect",
        "domain_preferences",
        "enter_workspace",
        "pending_confirmation",
    ]
    status: Literal["pending", "in_progress", "complete", "failed", "dismissed"]
    title: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    resumeToken: Optional[str] = None
    requiresConfirmation: Optional[bool] = None


class CapabilityUiAction(BaseModel):
    type: Literal["navigate", "refresh", "toast"]
    path: Optional[str] = None
    targets: Optional[List[str]] = None
    tone: Optional[Literal["info", "success", "warning", "error"]] = None
    message: Optional[str] = None


class CapabilityConfirmation(BaseModel):
    invocationId: str
    title: str
    message: str


class CapabilityResult(BaseModel):
    success: bool
    data: Optional[Dict[str, Any]] = None
    uiActions: List[CapabilityUiAction] = Field(default_factory=list)
    cards: List[ExtAppCard] = Field(default_factory=list)
    requiresConfirmation: Optional[CapabilityConfirmation] = None
    auditId: Optional[str] = None
    error: Optional[str] = None


class CapabilityExecuteRequest(BaseModel):
    key: str
    scope: CapabilityScope
    args: Dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class CapabilityExecuteResponse(BaseModel):
    invocationId: str
    result: CapabilityResult


class CapabilityConfirmRequest(BaseModel):
    invocationId: UUID
    scope: CapabilityScope


class CapabilityUiEventRequest(BaseModel):
    invocationId: UUID
    scope: CapabilityScope
    eventType: Literal["submit", "dismiss", "oauth_callback", "resume"]
    cardId: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)


def _scope_context(scope: CapabilityScope) -> dict[str, Any]:
    return scope.model_dump(exclude_none=True)


@router.get("", response_model=CapabilityListResponse)
async def list_capabilities(
    request: Request,
    ops_domain: Literal["finance_ops", "growth_ops", "engineering_ops"] = Query(alias="opsDomain"),
    business_profile_id: Optional[str] = Query(default=None, alias="businessProfileId"),
    month_key: Optional[str] = Query(default=None, alias="monthKey"),
    task_id: Optional[str] = Query(default=None, alias="taskId"),
    topic_id: Optional[str] = Query(default=None, alias="topicId"),
    session_id: Optional[str] = Query(default=None, alias="sessionId"),
    mode: Literal["chat", "govern"] = Query(default="chat"),
    mode_context: Optional[Literal["workspace", "task", "swipe", "list", "board", "setup"]] = Query(default=None, alias="modeContext"),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> CapabilityListResponse:
    scope = CapabilityScope(
        businessProfileId=business_profile_id,
        opsDomain=ops_domain,
        monthKey=month_key,
        taskId=task_id,
        topicId=topic_id,
        sessionId=session_id,
        mode=mode,
        modeContext=mode_context,
    )
    if scope.businessProfileId:
        await resolve_authorized_business_scope(
            db=db,
            current_user=current_user,
            request=request,
            x_business_profile_id=x_business_profile_id,
            body_context=_scope_context(scope),
            required=False,
            context="capability discovery",
        )
    definitions = list_capability_definitions(scope=_scope_context(scope), current_user=current_user)
    return CapabilityListResponse(capabilities=[CapabilityDefinitionOut(**serialize_definition(item)) for item in definitions])


@router.post("/execute", response_model=CapabilityExecuteResponse)
async def execute_capability_route(
    payload: CapabilityExecuteRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> CapabilityExecuteResponse:
    authorized_scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_context=_scope_context(payload.scope),
        required=False,
        context=f"capability execute:{payload.key}",
    )
    invocation, result = await execute_capability(
        db=db,
        request=request,
        current_user=current_user,
        key=payload.key,
        scope=_scope_context(payload.scope),
        args=payload.args,
        authorized_scope=authorized_scope,
        confirmed=payload.confirmed,
    )
    await db.commit()
    return CapabilityExecuteResponse(
        invocationId=str(invocation.id),
        result=CapabilityResult(
            success=bool(result.get("success")),
            data=result.get("data"),
            uiActions=[CapabilityUiAction(**item) for item in (result.get("uiActions") or [])],
            cards=[ExtAppCard(**item) for item in (result.get("cards") or [])],
            requiresConfirmation=CapabilityConfirmation(**result["requiresConfirmation"]) if result.get("requiresConfirmation") else None,
            auditId=str(invocation.id),
            error=result.get("error"),
        ),
    )


@router.post("/confirm", response_model=CapabilityExecuteResponse)
async def confirm_capability_route(
    payload: CapabilityConfirmRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> CapabilityExecuteResponse:
    authorized_scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_context=_scope_context(payload.scope),
        required=False,
        context="capability confirm",
    )
    invocation, result = await confirm_capability(
        db=db,
        request=request,
        current_user=current_user,
        invocation_id=payload.invocationId,
        authorized_scope=authorized_scope,
    )
    await db.commit()
    return CapabilityExecuteResponse(
        invocationId=str(invocation.id),
        result=CapabilityResult(
            success=bool(result.get("success")),
            data=result.get("data"),
            uiActions=[CapabilityUiAction(**item) for item in (result.get("uiActions") or [])],
            cards=[ExtAppCard(**item) for item in (result.get("cards") or [])],
            requiresConfirmation=CapabilityConfirmation(**result["requiresConfirmation"]) if result.get("requiresConfirmation") else None,
            auditId=str(invocation.id),
            error=result.get("error"),
        ),
    )


@router.post("/ui-events", response_model=CapabilityExecuteResponse)
async def capability_ui_events(
    payload: CapabilityUiEventRequest,
    request: Request,
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> CapabilityExecuteResponse:
    await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        body_context=_scope_context(payload.scope),
        required=False,
        context="capability ui-event",
    )
    invocation, result = await handle_ui_event(
        db=db,
        current_user=current_user,
        invocation_id=payload.invocationId,
        event_type=payload.eventType,
        card_id=payload.cardId,
        payload=payload.payload,
    )
    await db.commit()
    return CapabilityExecuteResponse(
        invocationId=str(invocation.id),
        result=CapabilityResult(
            success=bool(result.get("success", True)),
            data=result.get("data"),
            uiActions=[CapabilityUiAction(**item) for item in (result.get("uiActions") or [])],
            cards=[ExtAppCard(**item) for item in (result.get("cards") or [])],
            requiresConfirmation=CapabilityConfirmation(**result["requiresConfirmation"]) if result.get("requiresConfirmation") else None,
            auditId=str(invocation.id),
            error=result.get("error"),
        ),
    )
