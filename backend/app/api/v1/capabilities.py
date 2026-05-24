from __future__ import annotations

import logging
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.core.database import get_db
from app.models.integration import ConnectionStatus, IntegrationConnection
from app.services.capabilities_gateway import (
    _enrich_ext_app_card,
    confirm_capability,
    execute_capability,
    handle_ui_event,
    list_capability_definitions,
    serialize_definition,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _safe_enrich(
    card: Dict[str, Any],
    *,
    invocation: Any,
    ui_state: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Best-effort wrapper around ``_enrich_ext_app_card`` for the read path.

    Returns the enriched card dict on success, ``None`` if enrichment raises
    (in which case the caller should fall back to the raw card so we never
    drop the user's chat history just because enrichment found a shape it
    didn't expect).
    """
    try:
        return _enrich_ext_app_card(
            card,
            invocation=invocation,
            ui_state=ui_state,
        )
    except Exception:
        logger.debug(
            "Card enrichment failed during session-cards rehydration for invocation %s",
            getattr(invocation, "id", "?"),
            exc_info=True,
        )
        return None

_TERMINAL_INVOCATION_RESULT_STATUSES = {"completed", "failed", "dismissed", "superseded", "abandoned"}

# Provider classification for onboarding status logic.
# Accounting providers are the primary onboarding gate; bank feed providers
# are a secondary recommendation.
_ACCOUNTING_PROVIDERS = {"xero", "quickbooks", "free_agent"}
_BANK_FEED_PROVIDERS = {"truelayer"}


class CapabilityFilters(BaseModel):
    statuses: List[str] = Field(default_factory=list)
    assignee: List[str] = Field(default_factory=list)
    taskTypes: List[str] = Field(default_factory=list)
    search: Optional[str] = None


class CapabilityScope(BaseModel):
    businessProfileId: Optional[str] = None
    opsWorkspace: Optional[Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]] = None
    opsDomain: Optional[Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]] = None
    monthKey: Optional[str] = None
    taskId: Optional[str] = None
    topicId: Optional[str] = None
    sessionId: Optional[str] = None
    mode: Literal["chat", "govern"]
    modeContext: Optional[Literal["workspace", "task", "swipe", "list", "board", "setup"]] = None
    filters: CapabilityFilters = Field(default_factory=CapabilityFilters)

    def model_post_init(self, __context: Any) -> None:
        resolved = self.opsWorkspace or self.opsDomain or "finance_ops"
        self.opsWorkspace = resolved
        self.opsDomain = resolved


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
    version: str = "1.0"
    deprecated: bool = False
    deprecatedMessage: str = ""


class CapabilityListResponse(BaseModel):
    capabilities: List[CapabilityDefinitionOut]


class ExtAppFieldOption(BaseModel):
    label: str
    value: str
    description: Optional[str] = None


class ExtAppFieldDefinition(BaseModel):
    id: str
    type: Literal["text", "textarea", "number", "select", "radio", "hidden"]
    label: str
    description: Optional[str] = None
    placeholder: Optional[str] = None
    value: Optional[Any] = None
    required: Optional[bool] = None
    disabled: Optional[bool] = None
    options: List[ExtAppFieldOption] = Field(default_factory=list)


class ExtAppSection(BaseModel):
    id: str
    title: Optional[str] = None
    description: Optional[str] = None
    kind: Optional[Literal["summary", "form", "status", "list", "table"]] = None
    fields: List[ExtAppFieldDefinition] = Field(default_factory=list)
    items: List[Dict[str, Any]] = Field(default_factory=list)


class ExtAppAction(BaseModel):
    id: str
    label: str
    kind: Literal["primary", "secondary", "destructive", "external"]
    eventType: Literal[
        "initialize",
        "input",
        "change",
        "select",
        "submit",
        "step",
        "resume",
        "dismiss",
        "retry",
        "oauth_callback",
    ]
    payload: Dict[str, Any] = Field(default_factory=dict)
    externalUrl: Optional[str] = None
    confirmText: Optional[str] = None
    disabled: Optional[bool] = None


class ExtAppCard(BaseModel):
    cardId: str
    # Card types evolve faster than the REST response model; keep this forward
    # compatible so new capability cards do not 500 until the API layer is updated.
    type: str = Field(min_length=1)
    status: Literal["pending", "active", "in_progress", "awaiting_external", "complete", "failed", "dismissed"]
    title: str
    subtitle: Optional[str] = None
    description: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    version: Optional[int] = None
    instanceId: Optional[str] = None
    sections: List[ExtAppSection] = Field(default_factory=list)
    actions: List[ExtAppAction] = Field(default_factory=list)
    viewModel: Dict[str, Any] = Field(default_factory=dict)
    serverState: Dict[str, Any] = Field(default_factory=dict)
    clientState: Dict[str, Any] = Field(default_factory=dict)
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


class DiagnosticCompleteness(BaseModel):
    """Assessment of whether enough data exists for a reliable capability result."""

    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Overall confidence in result quality, 0.0-1.0",
    )
    hasPrimaryData: bool = Field(
        default=True,
        description="Core data for this capability was available",
    )
    hasSupportingContext: bool = Field(
        default=True,
        description="Supporting context (filters, scope) resolved",
    )
    hasAuthorization: bool = Field(
        default=True,
        description="Full authorization chain resolved",
    )
    shouldAskUser: bool = Field(
        default=False,
        description="Enough ambiguity that user input would help",
    )
    missing: List[str] = Field(
        default_factory=list,
        description="List of missing data categories",
    )
    suggestions: List[str] = Field(
        default_factory=list,
        description="Suggested next steps to improve completeness",
    )


class CapabilityResult(BaseModel):
    success: bool
    data: Optional[Dict[str, Any]] = None
    uiActions: List[CapabilityUiAction] = Field(default_factory=list)
    cards: List[ExtAppCard] = Field(default_factory=list)
    requiresConfirmation: Optional[CapabilityConfirmation] = None
    auditId: Optional[str] = None
    error: Optional[str] = None
    diagnostics: Optional[DiagnosticCompleteness] = None


class CapabilityExecuteRequest(BaseModel):
    key: str
    scope: CapabilityScope
    args: Dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class CapabilityExecuteResponse(BaseModel):
    invocationId: str
    chainId: Optional[str] = None
    parentInvocationId: Optional[str] = None
    result: CapabilityResult


class CapabilityConfirmRequest(BaseModel):
    invocationId: UUID
    scope: CapabilityScope


class CapabilityUiEventRequest(BaseModel):
    invocationId: UUID
    scope: CapabilityScope
    eventType: Literal[
        "initialize",
        "input",
        "change",
        "select",
        "submit",
        "step",
        "resume",
        "dismiss",
        "retry",
        "oauth_callback",
    ]
    cardId: Optional[str] = None
    actionId: Optional[str] = None
    instanceId: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)


class OnboardingStatusResponse(BaseModel):
    onboardingComplete: bool
    hasConnectedIntegrations: bool
    connectedProviders: List[str]
    suggestedNextStep: Optional[str] = None


def _scope_context(scope: CapabilityScope) -> dict[str, Any]:
    return scope.model_dump(exclude_none=True)


def _draft_value_diff_from_invocation(invocation: Any) -> dict[str, dict[str, Any]]:
    """Build a before/after diff from confirmation-card draft values."""
    args = dict(getattr(invocation, "args", {}) or {})
    ui_state = dict(getattr(invocation, "ui_state", {}) or {})
    ext_apps = dict(ui_state.get("ext_apps") or {}) if isinstance(ui_state.get("ext_apps"), dict) else {}
    draft_values: dict[str, Any] = {}
    for ext_state in ext_apps.values():
        if not isinstance(ext_state, dict):
            continue
        values = ext_state.get("values")
        if isinstance(values, dict):
            draft_values.update(values)

    diff: dict[str, dict[str, Any]] = {}
    for key, after in draft_values.items():
        before = args.get(key)
        if before != after:
            diff[str(key)] = {"before": before, "after": after}
    return diff


def _build_diagnostics(result: dict[str, Any]) -> DiagnosticCompleteness | None:
    """Extract and validate the diagnostics payload from a capability result dict.

    Handlers may return a ``diagnostics`` key containing either a dict (with
    camelCase keys matching ``DiagnosticCompleteness``) or ``None``.  This
    helper converts that dict into a validated Pydantic model, returning
    ``None`` when the handler did not provide diagnostics.
    """
    raw = result.get("diagnostics")
    if raw is None:
        return None
    if isinstance(raw, dict):
        return DiagnosticCompleteness(**raw)
    return None


def _build_capability_result(
    result: dict[str, Any],
    *,
    audit_id: str,
) -> CapabilityResult:
    """Construct a ``CapabilityResult`` from the raw handler result dict.

    Centralises the repeated construction logic used across the execute,
    confirm, and ui-events routes.
    """
    return CapabilityResult(
        success=bool(result.get("success")),
        data=result.get("data"),
        uiActions=[CapabilityUiAction(**item) for item in (result.get("uiActions") or [])],
        cards=[ExtAppCard(**item) for item in (result.get("cards") or [])],
        requiresConfirmation=(
            CapabilityConfirmation(**result["requiresConfirmation"])
            if result.get("requiresConfirmation")
            else None
        ),
        auditId=audit_id,
        error=result.get("error"),
        diagnostics=_build_diagnostics(result),
    )


# ── Onboarding status endpoint ──────────────────────────────────────────


@router.get("/onboarding-status", response_model=OnboardingStatusResponse)
async def get_onboarding_status(
    request: Request,
    business_profile_id: Optional[str] = Query(default=None, alias="businessProfileId"),
    x_business_profile_id: Optional[str] = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> OnboardingStatusResponse:
    """Return lightweight onboarding progress for a business profile.

    Checks whether at least one accounting provider (Xero, QuickBooks,
    FreeAgent) and/or bank feed provider (TrueLayer) is connected and
    active, then derives a suggested next step when setup is incomplete.
    """
    scope = await resolve_authorized_business_scope(
        db=db,
        current_user=current_user,
        request=request,
        x_business_profile_id=x_business_profile_id,
        required=True,
        context="onboarding status",
    )
    if scope is None:
        raise HTTPException(status_code=400, detail="business_profile_id is required")

    # Single query: fetch provider names for all non-disconnected connections
    # belonging to this business profile.
    result = await db.execute(
        select(IntegrationConnection.provider)
        .where(
            IntegrationConnection.business_profile_id == scope.business_profile_id,
            IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
        )
    )
    active_providers: list[str] = [row[0] for row in result.all()]

    connected_providers = sorted(set(active_providers))
    has_connected = len(connected_providers) > 0
    has_accounting = bool(set(active_providers) & _ACCOUNTING_PROVIDERS)
    has_bank_feed = bool(set(active_providers) & _BANK_FEED_PROVIDERS)

    # Derive suggested next step
    suggested_next_step: str | None = None
    if not has_accounting:
        suggested_next_step = "connect_accounting"
    elif not has_bank_feed:
        suggested_next_step = "connect_bank"

    onboarding_complete = has_accounting

    return OnboardingStatusResponse(
        onboardingComplete=onboarding_complete,
        hasConnectedIntegrations=has_connected,
        connectedProviders=connected_providers,
        suggestedNextStep=suggested_next_step,
    )


# ── Capability discovery & execution endpoints ──────────────────────────


@router.get("", response_model=CapabilityListResponse)
async def list_capabilities(
    request: Request,
    ops_workspace: Optional[Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]] = Query(default=None),
    ops_workspace_camel: Optional[Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]] = Query(default=None, alias="opsWorkspace"),
    ops_domain: Optional[Literal["finance_ops", "growth_ops", "engineering_ops", "legal_ops"]] = Query(default=None, alias="opsDomain"),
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
    resolved_ops_workspace = ops_workspace or ops_workspace_camel or ops_domain or "finance_ops"
    scope = CapabilityScope(
        businessProfileId=business_profile_id,
        opsWorkspace=resolved_ops_workspace,
        opsDomain=resolved_ops_workspace,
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
        chainId=str(invocation.chain_id) if getattr(invocation, "chain_id", None) else None,
        parentInvocationId=str(invocation.parent_invocation_id) if getattr(invocation, "parent_invocation_id", None) else None,
        result=_build_capability_result(result, audit_id=str(invocation.id)),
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
    try:
        from app.services.skill_feedback import (
            record_skill_correction,
            update_skill_execution_outcome_for_invocation,
        )

        correction_diff = _draft_value_diff_from_invocation(invocation)
        if correction_diff:
            await record_skill_correction(
                db,
                invocation_id=payload.invocationId,
                correction_diff=correction_diff,
            )
        await update_skill_execution_outcome_for_invocation(
            db,
            invocation_id=payload.invocationId,
            outcome="completed" if bool((result or {}).get("success")) else "failed",
            capability_keys=[str(invocation.capability_key or "").strip()],
        )
    except Exception:
        logger.debug(
            "Failed to persist skill feedback for confirmed invocation %s",
            payload.invocationId,
            exc_info=True,
        )
    await db.commit()
    return CapabilityExecuteResponse(
        invocationId=str(invocation.id),
        chainId=str(invocation.chain_id) if getattr(invocation, "chain_id", None) else None,
        parentInvocationId=str(invocation.parent_invocation_id) if getattr(invocation, "parent_invocation_id", None) else None,
        result=_build_capability_result(result, audit_id=str(invocation.id)),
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
        action_id=payload.actionId,
        instance_id=payload.instanceId,
        payload=payload.payload,
    )
    try:
        if str(payload.eventType or "").strip().lower() == "dismiss":
            from app.services.skill_feedback import update_skill_execution_outcome_for_invocation

            await update_skill_execution_outcome_for_invocation(
                db,
                invocation_id=payload.invocationId,
                outcome="dismissed",
                capability_keys=[str(invocation.capability_key or "").strip()],
            )
    except Exception:
        logger.debug(
            "Failed to persist skill feedback for ui-event invocation %s",
            payload.invocationId,
            exc_info=True,
        )
    await db.commit()
    return CapabilityExecuteResponse(
        invocationId=str(invocation.id),
        chainId=str(invocation.chain_id) if getattr(invocation, "chain_id", None) else None,
        parentInvocationId=str(invocation.parent_invocation_id) if getattr(invocation, "parent_invocation_id", None) else None,
        result=_build_capability_result(result, audit_id=str(invocation.id)),
    )


# ── Invocation status polling endpoints ──────────────────────────────────

class InvocationStatusResponse(BaseModel):
    invocationId: str
    status: str
    capabilityKey: str
    updatedAt: str
    cards: List[ExtAppCard] = Field(default_factory=list)
    result: Optional[Dict[str, Any]] = None


class BatchStatusRequest(BaseModel):
    invocationIds: List[str]


class BatchStatusResponse(BaseModel):
    invocations: List[InvocationStatusResponse]


@router.get("/invocations/{invocation_id}/status", response_model=InvocationStatusResponse)
async def get_invocation_status(
    invocation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> InvocationStatusResponse:
    from sqlalchemy import select
    from app.models.capability_invocation import CapabilityInvocation

    row = await db.execute(
        select(CapabilityInvocation).where(CapabilityInvocation.id == invocation_id)
    )
    invocation = row.scalar_one_or_none()
    if invocation is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Invocation not found")

    inv_result = invocation.result if isinstance(invocation.result, dict) else {}
    cards_raw = inv_result.get("cards") or []

    return InvocationStatusResponse(
        invocationId=str(invocation.id),
        status=invocation.status or "unknown",
        capabilityKey=invocation.capability_key or "",
        updatedAt=invocation.updated_at.isoformat() if invocation.updated_at else "",
        cards=[ExtAppCard(**c) for c in cards_raw if isinstance(c, dict)],
        result=inv_result if invocation.status in _TERMINAL_INVOCATION_RESULT_STATUSES else None,
    )


@router.post("/invocations/batch-status", response_model=BatchStatusResponse)
async def batch_invocation_status(
    payload: BatchStatusRequest,
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> BatchStatusResponse:
    from sqlalchemy import select
    from app.models.capability_invocation import CapabilityInvocation

    if not payload.invocationIds:
        return BatchStatusResponse(invocations=[])

    uuids = []
    for raw_id in payload.invocationIds[:50]:  # Cap at 50
        try:
            uuids.append(UUID(raw_id))
        except (ValueError, TypeError):
            continue

    rows = await db.execute(
        select(CapabilityInvocation).where(CapabilityInvocation.id.in_(uuids))
    )
    invocations = rows.scalars().all()

    items = []
    for inv in invocations:
        inv_result = inv.result if isinstance(inv.result, dict) else {}
        cards_raw = inv_result.get("cards") or []
        items.append(InvocationStatusResponse(
            invocationId=str(inv.id),
            status=inv.status or "unknown",
            capabilityKey=inv.capability_key or "",
            updatedAt=inv.updated_at.isoformat() if inv.updated_at else "",
            cards=[ExtAppCard(**c) for c in cards_raw if isinstance(c, dict)],
            result=inv_result if inv.status in _TERMINAL_INVOCATION_RESULT_STATUSES else None,
        ))

    return BatchStatusResponse(invocations=items)


# ── Session cards rehydration endpoint ───────────────────────────────────

_SESSION_CARDS_LIMIT = 20


class SessionCardRecord(BaseModel):
    """A single invocation that produced ext-app cards, scoped to a session."""

    invocationId: str
    capabilityKey: str
    status: str
    cards: List[ExtAppCard] = Field(default_factory=list)
    createdAt: str


class SessionCardsResponse(BaseModel):
    records: List[SessionCardRecord]


@router.get("/session-cards", response_model=SessionCardsResponse)
async def get_session_cards(
    session_id: str = Query(alias="sessionId"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
) -> SessionCardsResponse:
    """Return ext-app cards produced during a chat session.

    Queries ``CapabilityInvocation`` rows whose ``scope`` JSONB contains
    the given ``sessionId`` and whose ``result`` JSON includes a non-empty
    ``cards`` array.  Results are ordered newest-first, capped at
    ``_SESSION_CARDS_LIMIT`` rows.

    The frontend calls this on mount/reconnect to rehydrate card state
    that would otherwise be lost on page refresh.
    """
    from app.models.capability_invocation import CapabilityInvocation

    session_id_stripped = session_id.strip()
    if not session_id_stripped:
        raise HTTPException(status_code=400, detail="sessionId is required")

    # Use the JSONB ->> text extraction operator to match scope.sessionId.
    # This generates:  scope->>'sessionId' = :val
    # which is index-friendly on a GIN-indexed JSONB column.
    session_filter = CapabilityInvocation.scope["sessionId"].astext == session_id_stripped

    # Only return invocations created by the requesting user to prevent
    # cross-user data leakage within a shared session id namespace.
    raw_user_id = str(current_user.get("id") or "").strip()
    try:
        user_uuid = UUID(raw_user_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid authenticated user")

    rows = await db.execute(
        select(CapabilityInvocation)
        .where(
            session_filter,
            CapabilityInvocation.created_by == user_uuid,
        )
        .order_by(CapabilityInvocation.created_at.desc())
        .limit(_SESSION_CARDS_LIMIT)
    )
    invocations = rows.scalars().all()

    records: list[SessionCardRecord] = []
    for inv in invocations:
        inv_result = inv.result if isinstance(inv.result, dict) else {}
        cards_raw = inv_result.get("cards") or []
        if not cards_raw:
            continue

        # Pull the ui_state snapshot once per invocation. handle_ui_event
        # writes successful form submissions (e.g. ApiKeyCreateForm's mint
        # marker) into ui_state.ext_apps[card_id].values, but the cards
        # stored under invocation.result are only re-enriched at the moment
        # of the event — a later schema rev to _enrich_ext_app_card (or a
        # transactional failure between the cards-write and the ui_state
        # write) could leave invocation.result lagging behind ui_state.
        # Re-running enrichment on the read path makes rehydration
        # idempotent: whatever's in ui_state always wins.
        ui_state_snapshot = inv.ui_state if isinstance(inv.ui_state, dict) else {}

        # Safely parse each card, skipping malformed entries
        parsed_cards: list[ExtAppCard] = []
        for c in cards_raw:
            if not isinstance(c, dict):
                continue
            # Try the enriched version first so persisted ui_state
            # (form draftValues, mint markers, etc.) is merged back in
            # on rehydration. If enrichment somehow yields an invalid
            # shape, fall back to the raw card rather than dropping the
            # whole card — the user would rather see the empty form than
            # have it disappear from chat history entirely.
            for candidate in (
                _safe_enrich(c, invocation=inv, ui_state=ui_state_snapshot),
                c,
            ):
                if candidate is None:
                    continue
                try:
                    parsed_cards.append(ExtAppCard(**candidate))
                    break
                except Exception:
                    logger.debug(
                        "Skipping malformed card in invocation %s: %s",
                        inv.id,
                        candidate,
                    )
                    continue

        if not parsed_cards:
            continue

        records.append(SessionCardRecord(
            invocationId=str(inv.id),
            capabilityKey=inv.capability_key or "",
            status=inv.status or "unknown",
            cards=parsed_cards,
            createdAt=inv.created_at.isoformat() if inv.created_at else "",
        ))

    return SessionCardsResponse(records=records)
