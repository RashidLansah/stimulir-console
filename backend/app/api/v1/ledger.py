from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.business_scope import resolve_authorized_business_scope
from app.api.v1.tool_accounting import _assert_accounting_provider_access
from app.core.config import settings
from app.core.database import get_db
from app.models.ledger import (
    ExternalAccountMapping,
    ExternalTaxMapping,
    JournalEntry,
    JournalLine,
    JournalProposal,
    LedgerAccount,
    LedgerDriftItem,
    SourceObject,
    TaxCode,
    TaxPeriod,
    TaxReturn,
)
from app.services.ledger.core import (
    append_provider_event,
    approve_journal_proposal,
    approve_vat_return,
    build_balance_sheet,
    build_ledger_overview,
    build_or_refresh_vat_return,
    build_projection_feed,
    build_profit_and_loss,
    build_trial_balance,
    connect_ledger,
    disconnect_ledger,
    ensure_default_chart_of_accounts,
    get_ledger_connection,
    import_liquidity_sources,
    import_provider_accounts,
    import_provider_tax_codes,
    list_liquidity_sources,
    reject_journal_proposal,
    reverse_journal_entry,
    upsert_external_account_mapping,
    upsert_external_tax_mapping,
)
from app.services.ledger.tax import ensure_default_tax_setup, ensure_vat_periods

router = APIRouter()


def _require_accounting_tool_key(request: Request) -> None:
    token = request.headers.get("X-Internal-API-Key")
    expected = str(settings.ACCOUNTINGCLI_INTERNAL_API_KEY or "").strip()
    if not expected:
        raise HTTPException(status_code=500, detail="ACCOUNTINGCLI_INTERNAL_API_KEY not configured")
    if token != expected:
        raise HTTPException(status_code=401, detail="Invalid internal API key")


async def _resolve_business_profile_id(
    *,
    request: Request,
    db: AsyncSession,
    current_user: dict,
    x_business_profile_id: str | None,
    body_business_profile_id: UUID | str | None,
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


def _serialize_account(row: LedgerAccount) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "code": row.code,
        "name": row.name,
        "account_type": row.account_type,
        "default_tax_code": row.default_tax_code,
        "normal_balance": row.normal_balance,
        "reporting_group": row.reporting_group,
        "conversation_tags": row.conversation_tags or [],
        "external_mappings": row.external_mappings or {},
        "currency": row.currency,
        "active": row.active,
        "metadata": row.metadata_ or {},
    }


def _serialize_tax_code(row: TaxCode) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "code": row.code,
        "name": row.name,
        "label": row.name,
        "regime": row.regime,
        "direction": row.direction,
        "rate": row.rate,
        "price_basis": row.price_basis,
        "treatment_kind": row.treatment_kind,
        "box_mapping": row.box_mapping or {},
        "allowed_account_types": row.allowed_account_types or [],
        "posting_components": row.posting_components or [],
        "recoverability": row.recoverability,
        "review_required": row.review_required,
        "active": row.active,
        "metadata": row.metadata_ or {},
    }


def _serialize_account_mapping(row: ExternalAccountMapping) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "provider": row.provider,
        "account_id": str(row.account_id),
        "external_account_id": row.external_account_id,
        "external_code": row.external_code,
        "external_name": row.external_name,
        "metadata": row.metadata_ or {},
    }


def _serialize_tax_mapping(row: ExternalTaxMapping) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "provider": row.provider,
        "tax_code_id": str(row.tax_code_id),
        "external_tax_id": row.external_tax_id,
        "external_code": row.external_code,
        "external_name": row.external_name,
        "external_rate": row.external_rate,
        "metadata": row.metadata_ or {},
    }


def _serialize_liquidity_source(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "provider": row.get("provider"),
        "source_kind": row.get("source_kind"),
        "external_account_id": row.get("external_account_id"),
        "external_code": row.get("external_code"),
        "display_name": row.get("display_name"),
        "provider_label": row.get("provider_label"),
        "currency": row.get("currency"),
        "connection_status": row.get("connection_status"),
        "mapped_account_id": row.get("mapped_account_id"),
        "mapped_account_code": row.get("mapped_account_code"),
        "mapped_account_name": row.get("mapped_account_name"),
        "suggested_account_id": row.get("suggested_account_id"),
        "suggested_account_code": row.get("suggested_account_code"),
        "suggested_account_name": row.get("suggested_account_name"),
        "metadata": row.get("metadata") or {},
    }


def _serialize_journal_proposal(row: JournalProposal) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "source_object_id": str(row.source_object_id) if row.source_object_id else None,
        "provider": row.provider,
        "summary": row.summary,
        "status": row.status,
        "confidence_score": row.confidence_score,
        "currency": row.currency,
        "gross_amount": row.gross_amount,
        "net_amount": row.net_amount,
        "tax_amount": row.tax_amount,
        "explanation": row.explanation or {},
        "proposed_entry": row.proposed_entry or {},
        "task_id": str(row.task_id) if row.task_id else None,
        "approved_by": str(row.approved_by) if row.approved_by else None,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "rejected_by": str(row.rejected_by) if row.rejected_by else None,
        "rejected_at": row.rejected_at.isoformat() if row.rejected_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_journal_entry(row: JournalEntry) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "posting_batch_id": str(row.posting_batch_id) if row.posting_batch_id else None,
        "proposal_id": str(row.proposal_id) if row.proposal_id else None,
        "reversal_of_id": str(row.reversal_of_id) if row.reversal_of_id else None,
        "status": row.status,
        "entry_date": row.entry_date.isoformat(),
        "memo": row.memo,
        "currency": row.currency,
        "posted_at": row.posted_at.isoformat() if row.posted_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _serialize_source_object(row: SourceObject) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "source_stream_id": str(row.source_stream_id) if row.source_stream_id else None,
        "provider": row.provider,
        "object_type": row.object_type,
        "external_id": row.external_id,
        "provider_updated_at": row.provider_updated_at.isoformat() if row.provider_updated_at else None,
        "observed_at": row.observed_at.isoformat() if row.observed_at else None,
        "description": row.description,
        "currency": row.currency,
        "amount": row.amount,
        "tax_amount": row.tax_amount,
        "tax_code_hint": row.tax_code_hint,
    }


def _serialize_tax_period(row: TaxPeriod) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "regime": row.regime,
        "start_date": row.start_date.isoformat(),
        "end_date": row.end_date.isoformat(),
        "due_date": row.due_date.isoformat() if row.due_date else None,
        "status": row.status,
    }


def _serialize_tax_return(row: TaxReturn) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "tax_period_id": str(row.tax_period_id),
        "status": row.status,
        "summary": row.summary or {},
        "variance": row.variance or {},
        "task_id": str(row.task_id) if row.task_id else None,
        "approved_by": str(row.approved_by) if row.approved_by else None,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_drift_item(row: LedgerDriftItem) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "business_profile_id": str(row.business_profile_id),
        "provider": row.provider,
        "status": row.status,
        "external_reference": row.external_reference,
        "summary": row.summary,
        "details": row.details or {},
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
        "resolved_by": str(row.resolved_by) if row.resolved_by else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


class ProviderEventIn(BaseModel):
    business_profile_id: UUID
    provider: str
    provider_account_id: str | None = None
    idempotency_key: str
    source: str
    type: str
    subject: str | None = None
    time: datetime | None = None
    headers: dict[str, Any] = Field(default_factory=dict)
    data: dict[str, Any] = Field(default_factory=dict)
    signature_verified: bool = False
    object_type: str | None = None
    external_id: str | None = None
    provider_updated_at: datetime | None = None
    auto_create_proposal: bool = False
    stream_kind: str | None = None


class ProviderCatalogImportIn(BaseModel):
    provider: str
    business_profile_id: UUID | None = None


class LiquiditySourceImportIn(BaseModel):
    business_profile_id: UUID | None = None
    providers: list[str] | None = None


class LedgerConnectionToggleIn(BaseModel):
    business_profile_id: UUID | None = None


class AccountMappingUpsertIn(BaseModel):
    provider: str
    business_profile_id: UUID | None = None
    account_id: UUID
    external_account_id: str
    external_code: str | None = None
    external_name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TaxMappingUpsertIn(BaseModel):
    provider: str
    business_profile_id: UUID | None = None
    tax_code_id: UUID
    external_tax_id: str
    external_code: str | None = None
    external_name: str | None = None
    external_rate: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


@router.post("/internal/ledger/provider-events")
async def ingest_provider_event(
    payload: ProviderEventIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _require_accounting_tool_key(request)
    result = await append_provider_event(db, payload=payload.model_dump(mode="json"))
    await db.commit()
    return {
        "success": True,
        "event_id": str(result["event"].id),
        "source_object_id": str(result["source_object"].id) if result.get("source_object") else None,
        "journal_proposal_id": str(result["journal_proposal"].id) if result.get("journal_proposal") else None,
        "deduplicated": bool(result["deduplicated"]),
    }


@router.get("/ledger/connection")
async def ledger_connection(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="ledger connection",
    )
    return await get_ledger_connection(db, business_profile_id=business_uuid)


@router.post("/ledger/connect")
async def connect_ledger_endpoint(
    payload: LedgerConnectionToggleIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="connect ledger",
    )
    connection = await connect_ledger(db, business_profile_id=business_uuid)
    await db.commit()
    return connection


@router.post("/ledger/disconnect")
async def disconnect_ledger_endpoint(
    payload: LedgerConnectionToggleIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="disconnect ledger",
    )
    connection = await disconnect_ledger(db, business_profile_id=business_uuid)
    await db.commit()
    return connection


@router.get("/ledger/overview")
async def ledger_overview(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="ledger overview",
    )
    return await build_ledger_overview(db, business_profile_id=business_uuid)


@router.get("/ledger/accounts")
async def list_accounts(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list ledger accounts",
    )
    await ensure_default_chart_of_accounts(db, business_profile_id=business_uuid)
    rows = (
        await db.execute(
            select(LedgerAccount)
            .where(LedgerAccount.business_profile_id == business_uuid)
            .order_by(LedgerAccount.code.asc())
        )
    ).scalars().all()
    await db.commit()
    return [_serialize_account(row) for row in rows]


@router.post("/ledger/accounts/import-provider")
async def import_accounts_from_provider(
    payload: ProviderCatalogImportIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context=f"{payload.provider} ledger account import",
    )
    await _assert_accounting_provider_access(db, payload.provider, business_uuid, current_user)
    result = await import_provider_accounts(
        db,
        business_profile_id=business_uuid,
        provider=payload.provider,
        user_id=current_user["id"],
    )
    await db.commit()
    return {
        "provider": result["provider"],
        "imported_accounts": result["imported_accounts"],
        "mapped_accounts": result["mapped_accounts"],
        "accounts": [_serialize_account(row) for row in result["accounts"]],
    }


@router.get("/ledger/liquidity-sources")
async def list_ledger_liquidity_sources(
    request: Request,
    providers: str | None = Query(default=None, description="Comma-separated providers, e.g. truelayer,stripe"),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list ledger liquidity sources",
    )
    provider_set = {
        item.strip().lower()
        for item in str(providers or "").split(",")
        if item.strip()
    } or None
    rows = await list_liquidity_sources(
        db,
        business_profile_id=business_uuid,
        providers=provider_set,
    )
    return [_serialize_liquidity_source(row) for row in rows]


@router.post("/ledger/liquidity-sources/import")
async def import_ledger_liquidity_sources(
    payload: LiquiditySourceImportIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="import ledger liquidity sources",
    )
    provider_set = {
        item.strip().lower()
        for item in (payload.providers or [])
        if str(item).strip()
    } or None
    result = await import_liquidity_sources(
        db,
        business_profile_id=business_uuid,
        providers=provider_set,
    )
    await db.commit()
    return {
        "imported_accounts": result["imported_accounts"],
        "mapped_sources": result["mapped_sources"],
        "sources": [_serialize_liquidity_source(row) for row in result["sources"]],
    }


@router.get("/ledger/account-mappings")
async def list_account_mappings(
    request: Request,
    provider: str | None = None,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list account mappings",
    )
    stmt = select(ExternalAccountMapping).where(ExternalAccountMapping.business_profile_id == business_uuid)
    if provider:
        stmt = stmt.where(ExternalAccountMapping.provider == str(provider).strip().lower())
    rows = (await db.execute(stmt.order_by(ExternalAccountMapping.provider.asc()))).scalars().all()
    return [_serialize_account_mapping(row) for row in rows]


@router.post("/ledger/account-mappings")
async def save_account_mapping(
    payload: AccountMappingUpsertIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="save account mapping",
    )
    normalized_provider = str(payload.provider or "").strip().lower()
    if normalized_provider not in {"truelayer", "stripe"}:
        await _assert_accounting_provider_access(db, normalized_provider, business_uuid, current_user)
    mapping = await upsert_external_account_mapping(
        db,
        business_profile_id=business_uuid,
        provider=normalized_provider,
        account_id=payload.account_id,
        external_account_id=payload.external_account_id,
        external_code=payload.external_code,
        external_name=payload.external_name,
        metadata=payload.metadata,
    )
    await db.commit()
    return _serialize_account_mapping(mapping)


@router.get("/ledger/tax-codes")
async def list_tax_codes(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list tax codes",
    )
    await ensure_default_tax_setup(db, business_profile_id=business_uuid)
    rows = (
        await db.execute(
            select(TaxCode)
            .where(TaxCode.business_profile_id == business_uuid)
            .order_by(TaxCode.code.asc())
        )
    ).scalars().all()
    await db.commit()
    return [_serialize_tax_code(row) for row in rows]


@router.post("/ledger/tax-codes/import-provider")
async def import_tax_codes_from_provider(
    payload: ProviderCatalogImportIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context=f"{payload.provider} tax code import",
    )
    await _assert_accounting_provider_access(db, payload.provider, business_uuid, current_user)
    result = await import_provider_tax_codes(
        db,
        business_profile_id=business_uuid,
        provider=payload.provider,
        user_id=current_user["id"],
    )
    await db.commit()
    return {
        "provider": result["provider"],
        "mapped_tax_codes": result["mapped_tax_codes"],
        "tax_codes": [_serialize_tax_code(row) for row in result["tax_codes"]],
    }


@router.get("/ledger/tax-mappings")
async def list_tax_mappings(
    request: Request,
    provider: str | None = None,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list tax mappings",
    )
    stmt = select(ExternalTaxMapping).where(ExternalTaxMapping.business_profile_id == business_uuid)
    if provider:
        stmt = stmt.where(ExternalTaxMapping.provider == provider)
    rows = (await db.execute(stmt.order_by(ExternalTaxMapping.provider.asc()))).scalars().all()
    return [_serialize_tax_mapping(row) for row in rows]


@router.post("/ledger/tax-mappings")
async def save_tax_mapping(
    payload: TaxMappingUpsertIn,
    request: Request,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=payload.business_profile_id,
        context="save tax mapping",
    )
    await _assert_accounting_provider_access(db, payload.provider, business_uuid, current_user)
    mapping = await upsert_external_tax_mapping(
        db,
        business_profile_id=business_uuid,
        provider=payload.provider,
        tax_code_id=payload.tax_code_id,
        external_tax_id=payload.external_tax_id,
        external_code=payload.external_code,
        external_name=payload.external_name,
        external_rate=payload.external_rate,
        metadata=payload.metadata,
    )
    await db.commit()
    return _serialize_tax_mapping(mapping)


@router.get("/ledger/journal-proposals")
async def list_journal_proposals(
    request: Request,
    status: str | None = Query(default=None),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list journal proposals",
    )
    stmt = select(JournalProposal).where(JournalProposal.business_profile_id == business_uuid)
    if status:
        stmt = stmt.where(JournalProposal.status == status)
    rows = (
        await db.execute(stmt.order_by(JournalProposal.created_at.desc()))
    ).scalars().all()
    return [_serialize_journal_proposal(row) for row in rows]


@router.get("/ledger/source-objects")
async def list_source_objects(
    request: Request,
    object_type: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=250),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list source objects",
    )
    stmt = select(SourceObject).where(SourceObject.business_profile_id == business_uuid)
    if object_type:
        stmt = stmt.where(SourceObject.object_type == object_type)
    if provider:
        stmt = stmt.where(SourceObject.provider == provider)
    rows = (
        await db.execute(
            stmt.order_by(SourceObject.observed_at.desc(), SourceObject.provider_updated_at.desc().nullslast()).limit(limit)
        )
    ).scalars().all()
    return [_serialize_source_object(row) for row in rows]


@router.get("/ledger/journal-entries")
async def list_journal_entries(
    request: Request,
    limit: int = Query(default=50, ge=1, le=250),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list journal entries",
    )
    rows = (
        await db.execute(
            select(JournalEntry)
            .where(JournalEntry.business_profile_id == business_uuid)
            .order_by(JournalEntry.posted_at.desc(), JournalEntry.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    entry_ids = [row.id for row in rows]
    line_rows = []
    if entry_ids:
        line_rows = (
            await db.execute(
                select(JournalLine).where(JournalLine.journal_entry_id.in_(entry_ids))
            )
        ).scalars().all()
    by_entry_id: dict[UUID, list[JournalLine]] = {}
    for line in line_rows:
        by_entry_id.setdefault(line.journal_entry_id, []).append(line)

    payload = []
    for row in rows:
        base = _serialize_journal_entry(row)
        lines = by_entry_id.get(row.id, [])
        base["line_count"] = len(lines)
        base["debit_total"] = round(sum(float(line.debit or 0.0) for line in lines), 2)
        base["credit_total"] = round(sum(float(line.credit or 0.0) for line in lines), 2)
        payload.append(base)
    return payload


@router.post("/ledger/journal-proposals/{proposal_id}/approve")
async def approve_proposal(
    proposal_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="approve journal proposal",
    )
    proposal = (
        await db.execute(
            select(JournalProposal).where(
                JournalProposal.id == proposal_id,
                JournalProposal.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(status_code=404, detail="Journal proposal not found")
    entry = await approve_journal_proposal(
        db,
        proposal=proposal,
        reviewer_id=UUID(str(current_user["id"])),
    )
    await db.commit()
    return _serialize_journal_entry(entry)


@router.post("/ledger/journal-proposals/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="reject journal proposal",
    )
    proposal = (
        await db.execute(
            select(JournalProposal).where(
                JournalProposal.id == proposal_id,
                JournalProposal.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if proposal is None:
        raise HTTPException(status_code=404, detail="Journal proposal not found")
    rejected = await reject_journal_proposal(
        db,
        proposal=proposal,
        reviewer_id=UUID(str(current_user["id"])),
    )
    await db.commit()
    return _serialize_journal_proposal(rejected)


@router.post("/ledger/journal-entries/{entry_id}/reverse")
async def reverse_entry(
    entry_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="reverse journal entry",
    )
    entry = (
        await db.execute(
            select(JournalEntry).where(
                JournalEntry.id == entry_id,
                JournalEntry.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    reversal = await reverse_journal_entry(
        db,
        entry=entry,
        reviewer_id=UUID(str(current_user["id"])),
    )
    await db.commit()
    return _serialize_journal_entry(reversal)


@router.get("/ledger/reports/trial-balance")
async def trial_balance(
    request: Request,
    as_of: date | None = Query(default=None),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="trial balance",
    )
    return await build_trial_balance(db, business_profile_id=business_uuid, as_of=as_of)


@router.get("/ledger/reports/profit-and-loss")
async def profit_and_loss(
    request: Request,
    as_of: date | None = Query(default=None),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="profit and loss",
    )
    return await build_profit_and_loss(db, business_profile_id=business_uuid, as_of=as_of)


@router.get("/ledger/reports/balance-sheet")
async def balance_sheet(
    request: Request,
    as_of: date | None = Query(default=None),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="balance sheet",
    )
    return await build_balance_sheet(db, business_profile_id=business_uuid, as_of=as_of)


@router.get("/ledger/vat-periods")
async def list_vat_periods(
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list vat periods",
    )
    await ensure_default_tax_setup(db, business_profile_id=business_uuid)
    periods = await ensure_vat_periods(db, business_profile_id=business_uuid)
    await db.commit()
    return [_serialize_tax_period(row) for row in periods]


@router.post("/ledger/vat-periods/{period_id}/draft-return")
async def draft_vat_return(
    period_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="draft vat return",
    )
    period = (
        await db.execute(
            select(TaxPeriod).where(
                TaxPeriod.id == period_id,
                TaxPeriod.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if period is None:
        raise HTTPException(status_code=404, detail="VAT period not found")
    tax_return = await build_or_refresh_vat_return(
        db,
        business_profile_id=business_uuid,
        period=period,
    )
    await db.commit()
    return _serialize_tax_return(tax_return)


@router.get("/ledger/vat-returns/{tax_return_id}")
async def get_vat_return(
    tax_return_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="get vat return",
    )
    row = (
        await db.execute(
            select(TaxReturn).where(
                TaxReturn.id == tax_return_id,
                TaxReturn.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="VAT return not found")
    return _serialize_tax_return(row)


@router.get("/ledger/vat-returns")
async def list_vat_returns(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=250),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list vat returns",
    )
    stmt = select(TaxReturn).where(TaxReturn.business_profile_id == business_uuid)
    if status:
        stmt = stmt.where(TaxReturn.status == status)
    rows = (
        await db.execute(
            stmt.order_by(TaxReturn.updated_at.desc(), TaxReturn.created_at.desc()).limit(limit)
        )
    ).scalars().all()
    return [_serialize_tax_return(row) for row in rows]


@router.post("/ledger/vat-returns/{tax_return_id}/approve")
async def approve_vat_return_endpoint(
    tax_return_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="approve vat return",
    )
    row = (
        await db.execute(
            select(TaxReturn).where(
                TaxReturn.id == tax_return_id,
                TaxReturn.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="VAT return not found")
    approved = await approve_vat_return(
        db,
        tax_return=row,
        reviewer_id=UUID(str(current_user["id"])),
    )
    await db.commit()
    return _serialize_tax_return(approved)


@router.get("/ledger/drift")
async def list_drift_items(
    request: Request,
    status: Optional[str] = Query(default=None),
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="list drift items",
    )
    stmt = select(LedgerDriftItem).where(LedgerDriftItem.business_profile_id == business_uuid)
    if status:
        stmt = stmt.where(LedgerDriftItem.status == status)
    rows = (await db.execute(stmt.order_by(LedgerDriftItem.created_at.desc()))).scalars().all()
    return [_serialize_drift_item(row) for row in rows]


@router.post("/ledger/drift/{drift_item_id}/resolve")
async def resolve_drift_item(
    drift_item_id: UUID,
    request: Request,
    business_profile_id: UUID | None = None,
    x_business_profile_id: str | None = Header(default=None, alias="X-Business-Profile-Id"),
    db: AsyncSession = Depends(get_db),
    current_user: dict = Depends(deps.get_current_user),
):
    business_uuid = await _resolve_business_profile_id(
        request=request,
        db=db,
        current_user=current_user,
        x_business_profile_id=x_business_profile_id,
        body_business_profile_id=business_profile_id,
        context="resolve drift item",
    )
    row = (
        await db.execute(
            select(LedgerDriftItem).where(
                LedgerDriftItem.id == drift_item_id,
                LedgerDriftItem.business_profile_id == business_uuid,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Drift item not found")
    row.status = "resolved"
    row.resolved_by = UUID(str(current_user["id"]))
    row.resolved_at = datetime.utcnow()
    row.updated_at = datetime.utcnow()
    await db.commit()
    return _serialize_drift_item(row)


@router.get("/internal/ledger/projection-feed")
async def projection_feed(
    request: Request,
    business_profile_id: UUID,
    after: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    _require_accounting_tool_key(request)
    return await build_projection_feed(
        db,
        business_profile_id=business_profile_id,
        after=after,
        limit=limit,
    )
