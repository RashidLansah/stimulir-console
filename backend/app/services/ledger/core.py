from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.business_settings import BusinessSettings, get_default_settings
from app.models.finance_oauth import FinanceOAuthConnection
from app.models.integration import ConnectionStatus, IntegrationConnection
from app.models.ledger import (
    AuditChain,
    ExternalAccountMapping,
    ExternalTaxMapping,
    JournalEntry,
    JournalLine,
    JournalProposal,
    LedgerAccount,
    LedgerAccountType,
    LedgerEntryStatus,
    LedgerEvent,
    LedgerProposalStatus,
    PostingBatch,
    SourceObject,
    SourceStream,
    TaxCode,
    TaxPeriod,
    TaxPeriodStatus,
    TaxReturn,
    TaxReturnLine,
    TaxReturnStatus,
)
from app.models.open_banking import OpenBankingConnection
from app.models.task import Task, TaskStatus, TaskType
from app.services.ledger.catalog import (
    DEFAULT_BANK_ACCOUNT_CODE,
    DEFAULT_CARD_PAYABLE_ACCOUNT_CODE,
    DEFAULT_CHART_OF_ACCOUNTS,
    DEFAULT_EXPENSE_ACCOUNT_CODE,
    DEFAULT_PAYABLE_ACCOUNT_CODE,
    DEFAULT_RECEIVABLE_ACCOUNT_CODE,
    DEFAULT_REVENUE_ACCOUNT_CODE,
    INPUT_ACCOUNT_TYPES,
    INPUT_VAT_ACCOUNT_CODE,
    MAIN_ACCOUNT_EXCLUDED_CODES,
    OUTPUT_ACCOUNT_TYPES,
    OUTPUT_VAT_ACCOUNT_CODE,
)
from app.services.ledger.reports import (
    build_balance_sheet_report,
    build_profit_and_loss_report,
    build_trial_balance_report,
)
from app.services.ledger.tax import (
    build_tax_posting_components,
    build_vat_return_summary,
    calculate_tax_breakdown,
    ensure_default_tax_setup,
    ensure_vat_periods,
    is_tax_code_compatible,
)
from app.services.tool_endpoint_resolver import resolve_tool_base_url


LOCAL_LIQUIDITY_PROVIDERS = {"truelayer", "stripe"}


async def project_ledger_account(*_args: Any, **_kwargs: Any) -> None:
    """Compatibility shim for removed memory projection hooks."""


async def project_journal_proposal(*_args: Any, **_kwargs: Any) -> None:
    """Compatibility shim for removed memory projection hooks."""


async def project_source_object(*_args: Any, **_kwargs: Any) -> None:
    """Compatibility shim for removed memory projection hooks."""


async def project_journal_entry(*_args: Any, **_kwargs: Any) -> None:
    """Compatibility shim for removed memory projection hooks."""


async def project_journal_line(*_args: Any, **_kwargs: Any) -> None:
    """Compatibility shim for removed memory projection hooks."""


def _round_money(value: Any) -> float:
    try:
        return round(float(value or 0.0), 2)
    except Exception:
        return 0.0


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _to_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = _to_text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except Exception:
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").date()
        except Exception:
            return None


def _to_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = _to_text(value)
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def _coerce_uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except Exception:
        return None


def _normalize_search_text(value: Any) -> str:
    return "".join(ch for ch in _to_text(value).lower() if ch.isalnum())


def _tokenize_search_text(*values: Any) -> set[str]:
    tokens: set[str] = set()
    for value in values:
        text = _to_text(value).lower()
        for token in text.replace("/", " ").replace("-", " ").replace("_", " ").split():
            cleaned = "".join(ch for ch in token if ch.isalnum())
            if cleaned:
                tokens.add(cleaned)
        normalized = _normalize_search_text(text)
        if normalized:
            tokens.add(normalized)
    return tokens


def _account_match_score(account: LedgerAccount, haystack: set[str]) -> int:
    score = 0
    for tag in account.conversation_tags or []:
        tag_tokens = _tokenize_search_text(tag)
        if tag_tokens and tag_tokens.issubset(haystack):
            score += 8
        elif any(token in haystack for token in tag_tokens):
            score += 4
    name_tokens = _tokenize_search_text(account.name, account.reporting_group)
    score += sum(1 for token in name_tokens if token in haystack)
    return score


def _payload_hash(payload: Any) -> str:
    data = json.dumps(payload or {}, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _truelayer_account_name(account: dict[str, Any]) -> str:
    for key in ("display_name", "account_name", "name", "account_number"):
        value = _to_text(account.get(key))
        if value:
            return value
    return "Bank account"


def _next_cash_account_code(chart: dict[str, LedgerAccount]) -> str:
    used = {str(code) for code in chart.keys()}
    candidate = 1050
    while str(candidate) in used:
        candidate += 1
    return str(candidate)


def _liquidity_source_id(provider: str, external_account_id: str) -> str:
    return f"{provider}:{external_account_id}"


def _extract_liquidity_source_ref(source_object: SourceObject) -> tuple[str | None, str | None, str | None]:
    provider = _to_text(source_object.provider).lower()
    payload = source_object.payload or {}
    if provider == "truelayer":
        account_id = _to_text(
            payload.get("bank_account_id")
            or payload.get("account_id")
            or payload.get("accountId")
            or ((payload.get("raw_account") or {}).get("account_id") if isinstance(payload.get("raw_account"), dict) else None)
            or ((payload.get("raw_account") or {}).get("accountId") if isinstance(payload.get("raw_account"), dict) else None)
            or ((payload.get("raw_account") or {}).get("id") if isinstance(payload.get("raw_account"), dict) else None)
        )
        account_name = _to_text(payload.get("bank_account"))
        return provider, account_id or None, account_name or None
    if provider == "stripe":
        account_id = _to_text(
            payload.get("stripe_account_id")
            or payload.get("external_account_id")
            or payload.get("connected_account_id")
            or payload.get("account_id")
            or payload.get("account")
        )
        account_name = _to_text(payload.get("stripe_account_name") or payload.get("account_name"))
        return provider, account_id or None, account_name or None
    return None, None, None


def _uses_liquidity_settlement(source_object: SourceObject) -> bool:
    object_type = _to_text(source_object.object_type).lower()
    if any(token in object_type for token in ("bank_transaction", "payout", "balance_transaction", "cash_receipt")):
        return True
    provider, external_account_id, _ = _extract_liquidity_source_ref(source_object)
    return bool(provider and external_account_id)


def _internal_accounting_headers() -> dict[str, str]:
    api_key = str(settings.ACCOUNTINGCLI_INTERNAL_API_KEY or "").strip()
    if not api_key:
        raise RuntimeError("ACCOUNTINGCLI_INTERNAL_API_KEY not configured")
    return {"X-Internal-API-Key": api_key}


def _accountingcli_base_url() -> str:
    base = resolve_tool_base_url(str(settings.ACCOUNTINGCLI_URL or "").strip())
    if not base:
        raise RuntimeError("ACCOUNTINGCLI_URL not configured")
    return base.rstrip("/")


async def _accountingcli_get(path: str, *, params: dict[str, Any]) -> Any:
    base = _accountingcli_base_url()
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.get(
            f"{base}{path}",
            headers=_internal_accounting_headers(),
            params=params,
        )
        response.raise_for_status()
        return response.json()


async def get_or_create_business_settings(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> BusinessSettings:
    settings_row = (
        await db.execute(
            select(BusinessSettings).where(BusinessSettings.business_profile_id == business_profile_id)
        )
    ).scalar_one_or_none()
    if settings_row is not None:
        return settings_row

    defaults = get_default_settings()
    settings_row = BusinessSettings(
        business_profile_id=business_profile_id,
        firewall_enabled=defaults["firewall_enabled"],
        firewall_allow_list=defaults["firewall_allow_list"],
        firewall_deny_list=defaults["firewall_deny_list"],
        agent_max_steps=defaults["agent_max_steps"],
        agent_max_actions_per_step=defaults["agent_max_actions_per_step"],
        agent_max_failures=defaults["agent_max_failures"],
        agent_use_vision=defaults["agent_use_vision"],
        agent_use_vision_for_planner=defaults["agent_use_vision_for_planner"],
        agent_planning_interval=defaults["agent_planning_interval"],
        agent_display_highlights=defaults["agent_display_highlights"],
        agent_min_wait_page_load=defaults["agent_min_wait_page_load"],
        agent_replay_historical_tasks=defaults["agent_replay_historical_tasks"],
        llm_providers=defaults["llm_providers"],
        agent_models=defaults["agent_models"],
        auto_approve_threshold=defaults["auto_approve_threshold"],
        auto_reject_threshold=defaults["auto_reject_threshold"],
        require_human_review=defaults["require_human_review"],
        audit_mode_finance=defaults.get("audit_mode_finance", "timeline"),
        audit_mode_growth=defaults.get("audit_mode_growth", "timeline"),
        worker_queue_paused=defaults["worker_queue_paused"],
        integrations_enabled=defaults.get("integrations_enabled", True),
        integration_provider_overrides=defaults.get("integration_provider_overrides", {}),
        ledger_enabled=defaults.get("ledger_enabled", False),
    )
    db.add(settings_row)
    await db.flush()
    return settings_row


def _ledger_connection_payload(settings_row: BusinessSettings, *, business_profile_id: UUID) -> dict[str, Any]:
    return {
        "business_profile_id": str(business_profile_id),
        "enabled": bool(settings_row.ledger_enabled),
        "status": "connected" if settings_row.ledger_enabled else "disconnected",
        "connected_at": settings_row.ledger_connected_at.isoformat() if settings_row.ledger_connected_at else None,
        "disconnected_at": settings_row.ledger_disconnected_at.isoformat() if settings_row.ledger_disconnected_at else None,
    }


async def connect_ledger(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, Any]:
    settings_row = await get_or_create_business_settings(db, business_profile_id=business_profile_id)
    now = datetime.utcnow()
    if not settings_row.ledger_enabled:
        settings_row.ledger_connected_at = now
    settings_row.ledger_enabled = True
    settings_row.ledger_disconnected_at = None
    await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
    await ensure_vat_periods(db, business_profile_id=business_profile_id)
    await import_liquidity_sources(db, business_profile_id=business_profile_id)
    await db.flush()
    return _ledger_connection_payload(settings_row, business_profile_id=business_profile_id)


async def disconnect_ledger(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, Any]:
    settings_row = await get_or_create_business_settings(db, business_profile_id=business_profile_id)
    settings_row.ledger_enabled = False
    settings_row.ledger_disconnected_at = datetime.utcnow()
    await db.flush()
    return _ledger_connection_payload(settings_row, business_profile_id=business_profile_id)


async def get_ledger_connection(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, Any]:
    settings_row = await get_or_create_business_settings(db, business_profile_id=business_profile_id)
    return _ledger_connection_payload(settings_row, business_profile_id=business_profile_id)


async def build_ledger_overview(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, Any]:
    settings_row = await get_or_create_business_settings(db, business_profile_id=business_profile_id)
    connection = _ledger_connection_payload(settings_row, business_profile_id=business_profile_id)
    if settings_row.ledger_enabled:
        await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
        await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
        await ensure_vat_periods(db, business_profile_id=business_profile_id)

    accounts_count = int(
        (await db.execute(select(func.count()).select_from(LedgerAccount).where(LedgerAccount.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    tax_codes_count = int(
        (await db.execute(select(func.count()).select_from(TaxCode).where(TaxCode.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    source_objects_count = int(
        (await db.execute(select(func.count()).select_from(SourceObject).where(SourceObject.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    liquidity_sources_count = len(
        await list_liquidity_sources(
            db,
            business_profile_id=business_profile_id,
        )
    )
    journal_proposals_count = int(
        (await db.execute(select(func.count()).select_from(JournalProposal).where(JournalProposal.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    pending_journal_proposals_count = int(
        (
            await db.execute(
                select(func.count()).select_from(JournalProposal).where(
                    JournalProposal.business_profile_id == business_profile_id,
                    JournalProposal.status == LedgerProposalStatus.PENDING.value,
                )
            )
        ).scalar()
        or 0
    )
    journal_entries_count = int(
        (await db.execute(select(func.count()).select_from(JournalEntry).where(JournalEntry.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    vat_periods_count = int(
        (await db.execute(select(func.count()).select_from(TaxPeriod).where(TaxPeriod.business_profile_id == business_profile_id))).scalar()
        or 0
    )
    draft_vat_returns_count = int(
        (
            await db.execute(
                select(func.count()).select_from(TaxReturn).where(
                    TaxReturn.business_profile_id == business_profile_id,
                    TaxReturn.status == TaxReturnStatus.DRAFT.value,
                )
            )
        ).scalar()
        or 0
    )
    last_posted_at = (
        await db.execute(
            select(func.max(JournalEntry.posted_at)).where(JournalEntry.business_profile_id == business_profile_id)
        )
    ).scalar_one_or_none()

    return {
        "connection": connection,
        "summary": {
            "accounts_count": accounts_count,
            "tax_codes_count": tax_codes_count,
            "source_objects_count": source_objects_count,
            "liquidity_sources_count": liquidity_sources_count,
            "journal_proposals_count": journal_proposals_count,
            "pending_journal_proposals_count": pending_journal_proposals_count,
            "journal_entries_count": journal_entries_count,
            "vat_periods_count": vat_periods_count,
            "draft_vat_returns_count": draft_vat_returns_count,
            "last_posted_at": last_posted_at.isoformat() if last_posted_at else None,
        },
    }


async def ensure_default_chart_of_accounts(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
) -> dict[str, LedgerAccount]:
    existing = (
        await db.execute(
            select(LedgerAccount).where(LedgerAccount.business_profile_id == business_profile_id)
        )
    ).scalars().all()
    by_code = {row.code: row for row in existing}
    for payload in DEFAULT_CHART_OF_ACCOUNTS:
        row = by_code.get(payload["code"])
        if row is None:
            row = LedgerAccount(
                business_profile_id=business_profile_id,
                code=payload["code"],
                name=payload["name"],
                account_type=payload["account_type"],
                default_tax_code=payload.get("default_tax_code"),
                normal_balance=payload.get("normal_balance"),
                reporting_group=payload.get("reporting_group"),
                conversation_tags=payload.get("conversation_tags") or [],
                external_mappings=payload.get("external_mappings") or {},
                active=True,
            )
            db.add(row)
            by_code[payload["code"]] = row
        else:
            row.name = payload["name"]
            row.account_type = payload["account_type"]
            row.default_tax_code = payload.get("default_tax_code")
            row.normal_balance = payload.get("normal_balance")
            row.reporting_group = payload.get("reporting_group")
            row.conversation_tags = payload.get("conversation_tags") or []
            row.external_mappings = payload.get("external_mappings") or {}
            row.active = True
    await db.flush()
    refreshed = (
        await db.execute(
            select(LedgerAccount).where(LedgerAccount.business_profile_id == business_profile_id)
        )
    ).scalars().all()
    return {row.code: row for row in refreshed}


def _map_provider_account_type(row: dict[str, Any]) -> str:
    raw = f"{_to_text(row.get('type'))} {_to_text(row.get('name'))} {_to_text(row.get('code'))}".lower()
    if "contra" in raw and "revenue" in raw:
        return LedgerAccountType.CONTRA_REVENUE.value
    if any(token in raw for token in ("revenue", "income", "sales", "turnover")):
        return LedgerAccountType.REVENUE.value
    if any(token in raw for token in ("directcost", "cost of sales", "cogs")):
        return LedgerAccountType.COGS.value
    if any(token in raw for token in ("expense", "overhead", "operating expense")):
        return LedgerAccountType.EXPENSE.value
    if any(token in raw for token in ("bank", "cash", "receivable", "debtors", "asset", "current asset", "fixed asset")):
        return LedgerAccountType.ASSET.value
    if any(token in raw for token in ("payable", "creditor", "liability", "loan", "tax", "vat")):
        return LedgerAccountType.LIABILITY.value
    if "equity" in raw:
        return LedgerAccountType.EQUITY.value
    return LedgerAccountType.EXPENSE.value


async def upsert_external_account_mapping(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    account_id: UUID,
    external_account_id: str,
    external_code: str | None = None,
    external_name: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ExternalAccountMapping:
    mapping = (
        await db.execute(
            select(ExternalAccountMapping).where(
                ExternalAccountMapping.business_profile_id == business_profile_id,
                ExternalAccountMapping.provider == provider,
                ExternalAccountMapping.external_account_id == external_account_id,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        mapping = ExternalAccountMapping(
            business_profile_id=business_profile_id,
            provider=provider,
            account_id=account_id,
            external_account_id=external_account_id,
        )
        db.add(mapping)
    mapping.account_id = account_id
    mapping.external_code = external_code
    mapping.external_name = external_name
    mapping.metadata_ = metadata or {}
    await db.flush()
    return mapping


async def list_liquidity_sources(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    providers: set[str] | None = None,
) -> list[dict[str, Any]]:
    normalized_providers = {str(provider).strip().lower() for provider in (providers or LOCAL_LIQUIDITY_PROVIDERS)}
    chart = await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    account_by_id = {row.id: row for row in chart.values()}
    mapping_rows = (
        await db.execute(
            select(ExternalAccountMapping).where(
                ExternalAccountMapping.business_profile_id == business_profile_id,
                ExternalAccountMapping.provider.in_(tuple(normalized_providers)),
            )
        )
    ).scalars().all()
    mapping_by_key = {(row.provider, row.external_account_id): row for row in mapping_rows}

    items: list[dict[str, Any]] = []

    if "truelayer" in normalized_providers:
        truelayer_rows = (
            await db.execute(
                select(OpenBankingConnection, IntegrationConnection)
                .join(
                    IntegrationConnection,
                    IntegrationConnection.id == OpenBankingConnection.integration_connection_id,
                )
                .where(
                    OpenBankingConnection.business_profile_id == business_profile_id,
                    IntegrationConnection.status != ConnectionStatus.DISCONNECTED.value,
                    IntegrationConnection.disconnected_at.is_(None),
                )
                .order_by(IntegrationConnection.updated_at.desc(), OpenBankingConnection.updated_at.desc())
            )
        ).all()
        for open_banking, connection in truelayer_rows:
            metadata = open_banking.metadata_json if isinstance(open_banking.metadata_json, dict) else {}
            accounts = metadata.get("accounts")
            if not isinstance(accounts, list):
                accounts = []
            for account in accounts:
                if not isinstance(account, dict):
                    continue
                external_account_id = _to_text(
                    account.get("account_id") or account.get("accountId") or account.get("id")
                )
                if not external_account_id:
                    continue
                mapping = mapping_by_key.get(("truelayer", external_account_id))
                mapped_account = account_by_id.get(mapping.account_id) if mapping is not None else None
                items.append(
                    {
                        "id": _liquidity_source_id("truelayer", external_account_id),
                        "provider": "truelayer",
                        "source_kind": "bank_account",
                        "external_account_id": external_account_id,
                        "external_code": _to_text(account.get("account_number")) or None,
                        "display_name": _truelayer_account_name(account),
                        "provider_label": _to_text(open_banking.provider_display_name or connection.tenant_name) or "TrueLayer",
                        "currency": _to_text(account.get("currency")) or None,
                        "connection_status": _to_text(connection.status) or ConnectionStatus.ACTIVE.value,
                        "mapped_account_id": str(mapped_account.id) if mapped_account is not None else None,
                        "mapped_account_code": mapped_account.code if mapped_account is not None else None,
                        "mapped_account_name": mapped_account.name if mapped_account is not None else None,
                        "suggested_account_id": None,
                        "suggested_account_code": None,
                        "suggested_account_name": None,
                        "metadata": {
                            "connection_id": str(connection.id),
                            "raw_account": account,
                        },
                    }
                )

    if "stripe" in normalized_providers:
        stripe_rows = (
            await db.execute(
                select(FinanceOAuthConnection).where(
                    FinanceOAuthConnection.business_profile_id == business_profile_id,
                    FinanceOAuthConnection.provider == "stripe",
                    FinanceOAuthConnection.status != ConnectionStatus.DISCONNECTED.value,
                    FinanceOAuthConnection.enabled.is_(True),
                )
                .order_by(FinanceOAuthConnection.updated_at.desc())
            )
        ).scalars().all()
        for connection in stripe_rows:
            external_account_id = _to_text(connection.external_account_id or connection.id)
            if not external_account_id:
                continue
            mapping = mapping_by_key.get(("stripe", external_account_id))
            mapped_account = account_by_id.get(mapping.account_id) if mapping is not None else None
            suggested_account = chart.get("1020")
            metadata = connection.metadata_json if isinstance(connection.metadata_json, dict) else {}
            account_payload = metadata.get("account") if isinstance(metadata.get("account"), dict) else {}
            currency = _to_text(account_payload.get("default_currency") or account_payload.get("defaultCurrency")) or None
            items.append(
                {
                    "id": _liquidity_source_id("stripe", external_account_id),
                    "provider": "stripe",
                    "source_kind": "clearing_account",
                    "external_account_id": external_account_id,
                    "external_code": _to_text(connection.external_workspace_id) or None,
                    "display_name": _to_text(connection.external_account_name) or "Stripe",
                    "provider_label": "Stripe",
                    "currency": currency,
                    "connection_status": _to_text(connection.status) or ConnectionStatus.ACTIVE.value,
                    "mapped_account_id": str(mapped_account.id) if mapped_account is not None else None,
                    "mapped_account_code": mapped_account.code if mapped_account is not None else None,
                    "mapped_account_name": mapped_account.name if mapped_account is not None else None,
                    "suggested_account_id": str(suggested_account.id) if suggested_account is not None else None,
                    "suggested_account_code": suggested_account.code if suggested_account is not None else None,
                    "suggested_account_name": suggested_account.name if suggested_account is not None else None,
                    "metadata": {
                        "connection_id": str(connection.id),
                        "livemode": connection.is_livemode,
                    },
                }
            )

    items.sort(key=lambda item: (str(item.get("provider") or ""), str(item.get("display_name") or "")))
    return items


async def import_liquidity_sources(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    providers: set[str] | None = None,
) -> dict[str, Any]:
    chart = await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    sources = await list_liquidity_sources(db, business_profile_id=business_profile_id, providers=providers)

    imported_accounts = 0
    mapped_sources = 0

    for source in sources:
        provider = _to_text(source.get("provider")).lower()
        external_account_id = _to_text(source.get("external_account_id"))
        if provider not in LOCAL_LIQUIDITY_PROVIDERS or not external_account_id:
            continue

        mapping = (
            await db.execute(
                select(ExternalAccountMapping).where(
                    ExternalAccountMapping.business_profile_id == business_profile_id,
                    ExternalAccountMapping.provider == provider,
                    ExternalAccountMapping.external_account_id == external_account_id,
                )
            )
        ).scalar_one_or_none()

        target_account: LedgerAccount | None = None
        if mapping is not None:
            target_account = (
                await db.execute(select(LedgerAccount).where(LedgerAccount.id == mapping.account_id))
            ).scalar_one_or_none()

        if target_account is None:
            if provider == "stripe":
                target_account = chart.get("1020")
            else:
                account_name = _to_text(source.get("display_name")) or "Bank account"
                target_name = account_name if account_name.lower().startswith("cash at bank") else f"Cash at Bank - {account_name}"
                target_account = next(
                    (
                        account
                        for account in chart.values()
                        if _normalize_search_text(account.name) == _normalize_search_text(target_name)
                    ),
                    None,
                )
                if target_account is None:
                    account_tag = _normalize_search_text(account_name)
                    target_account = LedgerAccount(
                        business_profile_id=business_profile_id,
                        code=_next_cash_account_code(chart),
                        name=target_name,
                        account_type=LedgerAccountType.ASSET.value,
                        default_tax_code="UK_NO_VAT",
                        normal_balance="debit",
                        reporting_group="Cash",
                        conversation_tags=[tag for tag in ("bank", "cash", account_tag) if tag],
                        external_mappings={provider: {"code": source.get("external_code"), "id": external_account_id}},
                        active=True,
                        metadata_={
                            "provider_imported": True,
                            "provider": provider,
                            "source_kind": source.get("source_kind"),
                        },
                    )
                    db.add(target_account)
                    await db.flush()
                    chart[target_account.code] = target_account
                    imported_accounts += 1

        if target_account is None:
            continue

        current_external = dict(target_account.external_mappings or {})
        current_external[provider] = {
            "code": source.get("external_code"),
            "id": external_account_id,
        }
        target_account.external_mappings = current_external
        target_account.default_tax_code = target_account.default_tax_code or "UK_NO_VAT"

        await upsert_external_account_mapping(
            db,
            business_profile_id=business_profile_id,
            provider=provider,
            account_id=target_account.id,
            external_account_id=external_account_id,
            external_code=_to_text(source.get("external_code")) or None,
            external_name=_to_text(source.get("display_name")) or None,
            metadata={
                "source_kind": source.get("source_kind"),
                "provider_label": source.get("provider_label"),
                **(source.get("metadata") if isinstance(source.get("metadata"), dict) else {}),
            },
        )
        mapped_sources += 1

    await db.flush()
    refreshed_sources = await list_liquidity_sources(db, business_profile_id=business_profile_id, providers=providers)
    return {
        "imported_accounts": imported_accounts,
        "mapped_sources": mapped_sources,
        "sources": refreshed_sources,
    }


async def import_provider_accounts(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    user_id: UUID | str,
) -> dict[str, Any]:
    chart = await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
    rows = await _accountingcli_get(
        "/internal/data/account-codes",
        params={
            "business_profile_id": str(business_profile_id),
            "provider": provider,
            "user_id": str(user_id),
        },
    )
    if not isinstance(rows, list):
        rows = []

    imported = 0
    mapped = 0
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        code = _to_text(raw.get("code")) or f"{provider}-{_to_text(raw.get('platform_record_id')) or uuid.uuid4().hex[:8]}"
        name = _to_text(raw.get("name")) or code
        account = chart.get(code)
        if account is None:
            account = LedgerAccount(
                business_profile_id=business_profile_id,
                code=code,
                name=name,
                account_type=_map_provider_account_type(raw),
                conversation_tags=[],
                external_mappings={provider: {"code": _to_text(raw.get("code")) or None, "id": _to_text(raw.get("platform_record_id") or raw.get("id")) or None}},
                active=True,
                metadata_={"provider_imported": True, "provider": provider},
            )
            db.add(account)
            await db.flush()
            chart[code] = account
            imported += 1
        else:
            account.name = name
            account.account_type = _map_provider_account_type(raw)
            current_external = dict(account.external_mappings or {})
            current_external[provider] = {
                "code": _to_text(raw.get("code")) or None,
                "id": _to_text(raw.get("platform_record_id") or raw.get("id")) or None,
            }
            account.external_mappings = current_external

        external_id = _to_text(raw.get("platform_record_id") or raw.get("id") or raw.get("code"))
        if external_id:
            await upsert_external_account_mapping(
                db,
                business_profile_id=business_profile_id,
                provider=provider,
                account_id=account.id,
                external_account_id=external_id,
                external_code=_to_text(raw.get("code")) or None,
                external_name=name,
                metadata={"raw": raw},
            )
            mapped += 1

    await db.flush()
    return {
        "provider": provider,
        "imported_accounts": imported,
        "mapped_accounts": mapped,
        "provider_rows": rows,
        "accounts": list(chart.values()),
    }


def _match_internal_tax_code(provider_row: dict[str, Any], codes_by_code: dict[str, TaxCode]) -> TaxCode:
    raw = f"{_to_text(provider_row.get('code'))} {_to_text(provider_row.get('name'))}".lower()
    rate = _round_money(provider_row.get("rate"))
    if "pending" in raw or "review" in raw:
        return codes_by_code["UK_PENDING_REVIEW"]
    if "blocked" in raw or "non reclaimable" in raw or "not reclaimable" in raw:
        return codes_by_code["UK_BLOCKED_INPUT"]
    if "pva" in raw or "postponed" in raw or "import vat" in raw:
        return codes_by_code["UK_IMPORT_PVA"]
    if "reverse" in raw:
        return codes_by_code["UK_RC_SERVICES_20"]
    if "reduced" in raw or rate == 5.0 or abs(rate - 0.05) < 0.001:
        if any(token in raw for token in ("purchase", "input", "expense")):
            return codes_by_code["UK_INPUT_RED_5"]
        return codes_by_code["UK_OUTPUT_RED_5"]
    if "outside" in raw or "no vat" in raw or "none" == raw.strip():
        return codes_by_code["UK_OUTSIDE_SCOPE"]
    if "exempt" in raw:
        return codes_by_code["UK_EXEMPT"]
    if rate == 0.0 and ("sale" in raw or "output" in raw or "income" in raw):
        return codes_by_code["UK_OUTPUT_ZERO"]
    if rate == 0.0 and ("purchase" in raw or "input" in raw or "expense" in raw):
        return codes_by_code["UK_INPUT_ZERO"]
    if rate >= 19.5 and ("purchase" in raw or "input" in raw or "expense" in raw):
        return codes_by_code["UK_INPUT_STD_20"]
    if rate >= 19.5:
        return codes_by_code["UK_OUTPUT_STD_20"]
    if rate == 0.0:
        return codes_by_code["UK_OUTSIDE_SCOPE"]
    return codes_by_code["UK_OUTPUT_STD_20"]


async def upsert_external_tax_mapping(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    tax_code_id: UUID,
    external_tax_id: str,
    external_code: str | None = None,
    external_name: str | None = None,
    external_rate: float | None = None,
    metadata: dict[str, Any] | None = None,
) -> ExternalTaxMapping:
    mapping = (
        await db.execute(
            select(ExternalTaxMapping).where(
                ExternalTaxMapping.business_profile_id == business_profile_id,
                ExternalTaxMapping.provider == provider,
                ExternalTaxMapping.external_tax_id == external_tax_id,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        mapping = ExternalTaxMapping(
            business_profile_id=business_profile_id,
            provider=provider,
            tax_code_id=tax_code_id,
            external_tax_id=external_tax_id,
        )
        db.add(mapping)
    mapping.tax_code_id = tax_code_id
    mapping.external_code = external_code
    mapping.external_name = external_name
    mapping.external_rate = external_rate
    mapping.metadata_ = metadata or {}
    await db.flush()
    return mapping


async def import_provider_tax_codes(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    user_id: UUID | str,
) -> dict[str, Any]:
    local_tax_codes = await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
    codes_by_code = {row.code: row for row in local_tax_codes}
    rows = await _accountingcli_get(
        "/internal/data/tax-codes",
        params={
            "business_profile_id": str(business_profile_id),
            "provider": provider,
            "user_id": str(user_id),
        },
    )
    if not isinstance(rows, list):
        rows = []

    mapped = 0
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        internal_tax_code = _match_internal_tax_code(raw, codes_by_code)
        external_id = _to_text(raw.get("platform_record_id") or raw.get("id") or raw.get("code"))
        if not external_id:
            continue
        await upsert_external_tax_mapping(
            db,
            business_profile_id=business_profile_id,
            provider=provider,
            tax_code_id=internal_tax_code.id,
            external_tax_id=external_id,
            external_code=_to_text(raw.get("code")) or None,
            external_name=_to_text(raw.get("name")) or None,
            external_rate=_round_money(raw.get("rate")),
            metadata={"raw": raw},
        )
        mapped += 1

    await db.flush()
    return {
        "provider": provider,
        "mapped_tax_codes": mapped,
        "provider_rows": rows,
        "tax_codes": local_tax_codes,
    }


def _select_primary_account(
    *,
    chart: dict[str, LedgerAccount],
    source_object: SourceObject,
    expense_like: bool,
    sales_like: bool,
) -> LedgerAccount:
    payload = source_object.payload or {}
    haystack = _tokenize_search_text(
        source_object.description,
        source_object.external_id,
        source_object.object_type,
        payload.get("merchant"),
        payload.get("vendor"),
        payload.get("vendor_name"),
        payload.get("customer"),
        payload.get("customer_name"),
        payload.get("name"),
        payload.get("memo"),
        payload.get("description"),
    )

    candidates: list[LedgerAccount] = []
    for account in chart.values():
        if expense_like:
            if account.account_type not in INPUT_ACCOUNT_TYPES:
                continue
            if account.code in MAIN_ACCOUNT_EXCLUDED_CODES:
                continue
        elif sales_like:
            if account.account_type not in OUTPUT_ACCOUNT_TYPES:
                continue
        else:
            continue
        candidates.append(account)

    scored = sorted(
        ((account, _account_match_score(account, haystack)) for account in candidates),
        key=lambda item: (item[1], item[0].code),
        reverse=True,
    )
    if scored and scored[0][1] > 0:
        return scored[0][0]

    if sales_like:
        if any(token in haystack for token in {"refund", "refunds", "credit", "chargeback"}):
            return chart.get("4300") or chart[DEFAULT_REVENUE_ACCOUNT_CODE]
        return chart[DEFAULT_REVENUE_ACCOUNT_CODE]
    return chart.get(DEFAULT_EXPENSE_ACCOUNT_CODE) or chart["6100"]


def _default_settlement_account_code(object_type: str, payload: dict[str, Any]) -> str:
    lowered = object_type.lower()
    if any(token in lowered for token in ("bill", "purchase_invoice", "vendor_bill")):
        return DEFAULT_PAYABLE_ACCOUNT_CODE
    payment_method = _to_text(payload.get("payment_method") or payload.get("paymentMethod")).lower()
    if "card" in payment_method or "creditcard" in lowered or "card_transaction" in lowered:
        return DEFAULT_CARD_PAYABLE_ACCOUNT_CODE
    return DEFAULT_BANK_ACCOUNT_CODE


async def _resolve_internal_tax_code(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    provider: str,
    source_object: SourceObject,
    preferred_code: str | None = None,
) -> TaxCode:
    local_tax_codes = await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
    by_code = {row.code: row for row in local_tax_codes}
    payload = source_object.payload or {}

    for candidate in (
        payload.get("tax_code"),
        payload.get("taxCode"),
        payload.get("TaxType"),
        payload.get("TaxCodeRef"),
        source_object.tax_code_hint,
    ):
        candidate_text = _to_text(candidate)
        if not candidate_text:
            continue
        mapping = (
            await db.execute(
                select(ExternalTaxMapping).where(
                    ExternalTaxMapping.business_profile_id == business_profile_id,
                    ExternalTaxMapping.provider == provider,
                    or_(
                        ExternalTaxMapping.external_tax_id == candidate_text,
                        ExternalTaxMapping.external_code == candidate_text,
                    ),
                )
            )
        ).scalar_one_or_none()
        if mapping is not None:
            matched = (
                await db.execute(select(TaxCode).where(TaxCode.id == mapping.tax_code_id))
            ).scalar_one_or_none()
            if matched is not None:
                return matched
        if candidate_text in by_code:
            return by_code[candidate_text]

    preferred = _to_text(preferred_code)
    if preferred and preferred in by_code:
        return by_code[preferred]

    object_type = source_object.object_type.lower()
    description = _to_text(source_object.description).lower()
    if "pva" in description or "postponed" in description or "import vat" in description:
        return by_code["UK_IMPORT_PVA"]
    if "reverse" in description:
        return by_code["UK_RC_SERVICES_20"]
    if any(token in description for token in ("salary", "wages", "payroll", "pension", "nic")):
        return by_code["UK_NO_VAT"]
    if any(token in description for token in ("insurance",)):
        return by_code["UK_PENDING_REVIEW"]
    if any(token in description for token in ("bank fee", "bankfees", "charge", "merchant fee")):
        return by_code["UK_EXEMPT"]
    if source_object.tax_amount and source_object.tax_amount > 0:
        if any(token in object_type for token in ("bank_transaction", "bill", "expense", "purchase")):
            return by_code["UK_INPUT_STD_20"]
        return by_code["UK_OUTPUT_STD_20"]
    if any(token in object_type for token in ("invoice", "sale")):
        return by_code["UK_OUTPUT_ZERO"]
    if any(token in object_type for token in ("bill", "expense", "purchase")):
        return by_code["UK_INPUT_ZERO"]
    return by_code["UK_PENDING_REVIEW"]


async def _create_task_for_journal_proposal(
    db: AsyncSession,
    *,
    proposal: JournalProposal,
    source_object: SourceObject | None,
) -> Task:
    if proposal.task_id:
        existing = (
            await db.execute(select(Task).where(Task.id == proposal.task_id))
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    summary = proposal.summary
    extracted_data = {
        "ledger_journal_proposal_id": str(proposal.id),
        "provider": proposal.provider,
        "source_object_id": str(source_object.id) if source_object else None,
        "gross_amount": proposal.gross_amount,
        "net_amount": proposal.net_amount,
        "tax_amount": proposal.tax_amount,
        "currency": proposal.currency,
    }
    confidence = proposal.confidence_score
    if confidence <= 1:
        confidence *= 100.0
    task = Task(
        task_type=TaskType.BOOKKEEPING.value,
        summary=summary,
        status=TaskStatus.PENDING.value,
        confidence_score=_round_money(confidence),
        extracted_data=extracted_data,
        business_profile_id=proposal.business_profile_id,
        origin_kind="ledger_journal_proposal",
        origin_id=proposal.id,
        execution_mode="api",
        tags=["ledger", "journal_proposal"],
    )
    db.add(task)
    await db.flush()
    proposal.task_id = task.id
    return task


def _default_liquidity_account_code(object_type: str, payload: dict[str, Any]) -> str:
    lowered = object_type.lower()
    if any(token in lowered for token in ("bill", "purchase_invoice", "vendor_bill")):
        return DEFAULT_PAYABLE_ACCOUNT_CODE
    payment_method = _to_text(payload.get("payment_method") or payload.get("paymentMethod")).lower()
    if "card" in payment_method or "creditcard" in lowered or "card_transaction" in lowered:
        return DEFAULT_CARD_PAYABLE_ACCOUNT_CODE
    return DEFAULT_BANK_ACCOUNT_CODE


async def _resolve_liquidity_account(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    chart: dict[str, LedgerAccount],
    source_object: SourceObject,
) -> LedgerAccount:
    provider, external_account_id, external_name = _extract_liquidity_source_ref(source_object)
    if provider and external_account_id:
        mapping = (
            await db.execute(
                select(ExternalAccountMapping).where(
                    ExternalAccountMapping.business_profile_id == business_profile_id,
                    ExternalAccountMapping.provider == provider,
                    or_(
                        ExternalAccountMapping.external_account_id == external_account_id,
                        ExternalAccountMapping.external_code == external_account_id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if mapping is not None:
            for account in chart.values():
                if account.id == mapping.account_id:
                    return account

        if provider == "stripe" and "1020" in chart:
            return chart["1020"]

        if provider == "truelayer" and external_name:
            normalized_name = _normalize_search_text(f"Cash at Bank - {external_name}")
            for account in chart.values():
                if _normalize_search_text(account.name) == normalized_name:
                    return account

    payload = source_object.payload or {}
    return chart[_default_liquidity_account_code(source_object.object_type, payload)]


async def _build_journal_proposal_from_source_object(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    source_object: SourceObject,
    source_event_id: UUID | None,
) -> JournalProposal | None:
    existing = (
        await db.execute(
            select(JournalProposal).where(
                JournalProposal.business_profile_id == business_profile_id,
                JournalProposal.source_object_id == source_object.id,
                JournalProposal.status.in_(
                    [
                        LedgerProposalStatus.PENDING.value,
                        LedgerProposalStatus.APPROVED.value,
                        LedgerProposalStatus.POSTED.value,
                    ]
                ),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    amount = _round_money(source_object.amount)
    if amount == 0:
        return None

    chart = await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    payload = source_object.payload or {}
    object_type = source_object.object_type.lower()
    is_tax_inclusive = bool(
        payload.get("is_tax_inclusive")
        or payload.get("tax_inclusive")
        or payload.get("TaxInclusive")
    )

    expense_like = any(token in object_type for token in ("bill", "purchase", "expense", "spend"))
    sales_like = any(token in object_type for token in ("invoice", "sale"))
    if "bank_transaction" in object_type:
        expense_like = amount < 0
        sales_like = amount > 0
    if not expense_like and not sales_like:
        expense_like = amount < 0
        sales_like = not expense_like

    primary_account = _select_primary_account(
        chart=chart,
        source_object=source_object,
        expense_like=expense_like,
        sales_like=sales_like,
    )
    tax_code = await _resolve_internal_tax_code(
        db,
        business_profile_id=business_profile_id,
        provider=source_object.provider,
        source_object=source_object,
        preferred_code=primary_account.default_tax_code,
    )
    if not is_tax_code_compatible(primary_account.account_type, tax_code):
        tax_code = await _resolve_internal_tax_code(
            db,
            business_profile_id=business_profile_id,
            provider=source_object.provider,
            source_object=source_object,
            preferred_code="UK_PENDING_REVIEW",
        )

    if source_object.tax_amount is not None:
        gross_amount = abs(amount)
        tax_amount = abs(_round_money(source_object.tax_amount))
        net_amount = _round_money(gross_amount - tax_amount)
    else:
        breakdown = calculate_tax_breakdown(
            amount=abs(amount),
            rate=float(tax_code.rate),
            is_tax_inclusive=is_tax_inclusive or str(tax_code.price_basis or "").lower() == "inclusive",
        )
        gross_amount = breakdown.gross_amount
        net_amount = breakdown.net_amount
        tax_amount = breakdown.tax_amount

    if primary_account.default_tax_code == "UK_NO_VAT":
        tax_amount = 0.0
        gross_amount = abs(amount)
        net_amount = gross_amount

    settlement_account = await _resolve_liquidity_account(
        db,
        business_profile_id=business_profile_id,
        chart=chart,
        source_object=source_object,
    )
    lines: list[dict[str, Any]] = []
    tax_components = build_tax_posting_components(
        tax_code=tax_code,
        net_amount=net_amount,
        tax_amount=tax_amount,
    )
    if expense_like:
        lines.append(
            {
                "line_number": 1,
                "account_id": str(primary_account.id),
                "account_code": primary_account.code,
                "description": source_object.description,
                "debit": net_amount,
                "credit": 0.0,
                "tax_code_id": str(tax_code.id),
                "taxable_amount": net_amount,
                "tax_amount": tax_amount,
                "is_tax_inclusive": is_tax_inclusive,
            }
        )
        for component in tax_components:
            lines.append(
                {
                    "line_number": len(lines) + 1,
                    "account_id": str(chart[component["account_code"]].id),
                    "account_code": component["account_code"],
                    "description": component["component"].replace("_", " ").title(),
                    "debit": component["amount"] if component["side"] == "debit" else 0.0,
                    "credit": component["amount"] if component["side"] == "credit" else 0.0,
                    "tax_code_id": None,
                    "taxable_amount": 0.0,
                    "tax_amount": 0.0,
                    "is_tax_inclusive": False,
                }
            )
        if tax_amount > 0 and not tax_components:
            lines.append(
                {
                    "line_number": len(lines) + 1,
                    "account_id": str(chart[INPUT_VAT_ACCOUNT_CODE].id),
                    "account_code": INPUT_VAT_ACCOUNT_CODE,
                    "description": "VAT review placeholder",
                    "debit": tax_amount,
                    "credit": 0.0,
                    "tax_code_id": None,
                    "taxable_amount": 0.0,
                    "tax_amount": 0.0,
                    "is_tax_inclusive": False,
                }
            )
        lines.append(
            {
                "line_number": len(lines) + 1,
                "account_id": str(settlement_account.id),
                "account_code": settlement_account.code,
                "description": "Settlement",
                "debit": 0.0,
                "credit": gross_amount,
                "tax_code_id": None,
                "taxable_amount": 0.0,
                "tax_amount": 0.0,
                "is_tax_inclusive": False,
            }
        )
        summary = f"Review expense journal for {source_object.description or source_object.external_id}"
    else:
        is_contra_revenue = primary_account.account_type == LedgerAccountType.CONTRA_REVENUE.value
        settlement_uses_liquidity = _uses_liquidity_settlement(source_object)
        lines.append(
            {
                "line_number": 1,
                "account_id": str((settlement_account if settlement_uses_liquidity else chart[DEFAULT_RECEIVABLE_ACCOUNT_CODE]).id),
                "account_code": settlement_account.code if settlement_uses_liquidity else DEFAULT_RECEIVABLE_ACCOUNT_CODE,
                "description": "Settlement" if settlement_uses_liquidity else "Accounts receivable",
                "debit": 0.0 if is_contra_revenue else gross_amount,
                "credit": gross_amount if is_contra_revenue else 0.0,
                "tax_code_id": None,
                "taxable_amount": 0.0,
                "tax_amount": 0.0,
                "is_tax_inclusive": False,
            }
        )
        lines.append(
            {
                "line_number": 2,
                "account_id": str(primary_account.id),
                "account_code": primary_account.code,
                "description": source_object.description,
                "debit": net_amount if is_contra_revenue else 0.0,
                "credit": 0.0 if is_contra_revenue else net_amount,
                "tax_code_id": str(tax_code.id),
                "taxable_amount": net_amount,
                "tax_amount": tax_amount,
                "is_tax_inclusive": is_tax_inclusive,
            }
        )
        for component in tax_components:
            lines.append(
                {
                    "line_number": len(lines) + 1,
                    "account_id": str(chart[component["account_code"]].id),
                    "account_code": component["account_code"],
                    "description": component["component"].replace("_", " ").title(),
                    "debit": component["amount"] if ((component["side"] == "debit") != is_contra_revenue) else 0.0,
                    "credit": component["amount"] if ((component["side"] == "credit") != is_contra_revenue) else 0.0,
                    "tax_code_id": None,
                    "taxable_amount": 0.0,
                    "tax_amount": 0.0,
                    "is_tax_inclusive": False,
                }
            )
        if tax_amount > 0 and not tax_components:
            lines.append(
                {
                    "line_number": len(lines) + 1,
                    "account_id": str(chart[OUTPUT_VAT_ACCOUNT_CODE].id),
                    "account_code": OUTPUT_VAT_ACCOUNT_CODE,
                    "description": "VAT review placeholder",
                    "debit": tax_amount if is_contra_revenue else 0.0,
                    "credit": 0.0 if is_contra_revenue else tax_amount,
                    "tax_code_id": None,
                    "taxable_amount": 0.0,
                    "tax_amount": 0.0,
                    "is_tax_inclusive": False,
                }
            )
        summary = f"Review sales journal for {source_object.description or source_object.external_id}"

    debit_total = _round_money(sum(line["debit"] for line in lines))
    credit_total = _round_money(sum(line["credit"] for line in lines))
    if abs(debit_total - credit_total) > 0.01:
        return None

    proposal = JournalProposal(
        business_profile_id=business_profile_id,
        source_object_id=source_object.id,
        provider=source_object.provider,
        summary=summary,
        status=LedgerProposalStatus.PENDING.value,
        confidence_score=0.72 if (tax_code.review_required or primary_account.code == DEFAULT_EXPENSE_ACCOUNT_CODE) else 0.88,
        currency=source_object.currency,
        gross_amount=gross_amount,
        net_amount=net_amount,
        tax_amount=tax_amount,
        explanation={
            "source_event_id": str(source_event_id) if source_event_id else None,
            "matched_tax_code": tax_code.code,
            "matched_account_code": primary_account.code,
            "strategy": "rules_first_v1",
            "object_type": source_object.object_type,
            "review_required": bool(tax_code.review_required or primary_account.code == DEFAULT_EXPENSE_ACCOUNT_CODE),
        },
        proposed_entry={
            "entry_date": (
                _to_date(payload.get("date"))
                or _to_date(payload.get("transaction_date"))
                or _to_date(payload.get("invoice_date"))
                or date.today()
            ).isoformat(),
            "memo": summary,
            "currency": source_object.currency,
            "lines": lines,
        },
    )
    db.add(proposal)
    await db.flush()
    await _create_task_for_journal_proposal(db, proposal=proposal, source_object=source_object)
    return proposal


async def append_provider_event(
    db: AsyncSession,
    *,
    payload: dict[str, Any],
) -> dict[str, Any]:
    business_profile_id = _coerce_uuid(payload.get("business_profile_id"))
    if business_profile_id is None:
        raise ValueError("business_profile_id is required")
    provider = _to_text(payload.get("provider")).lower()
    if not provider:
        raise ValueError("provider is required")
    idempotency_key = _to_text(payload.get("idempotency_key"))
    if not idempotency_key:
        raise ValueError("idempotency_key is required")

    existing_event = (
        await db.execute(
            select(LedgerEvent).where(
                LedgerEvent.business_profile_id == business_profile_id,
                LedgerEvent.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if existing_event is not None:
        return {
            "event": existing_event,
            "source_object": None,
            "journal_proposal": None,
            "created": False,
            "deduplicated": True,
        }

    await ensure_default_chart_of_accounts(db, business_profile_id=business_profile_id)
    await ensure_default_tax_setup(db, business_profile_id=business_profile_id)

    event = LedgerEvent(
        business_profile_id=business_profile_id,
        provider=provider,
        provider_account_id=_to_text(payload.get("provider_account_id")) or None,
        source=_to_text(payload.get("source")) or f"connector.{provider}",
        event_type=_to_text(payload.get("type") or payload.get("event_type")),
        subject=_to_text(payload.get("subject")) or None,
        occurred_at=_to_datetime(payload.get("time") or payload.get("occurred_at")) or datetime.utcnow(),
        raw_headers=payload.get("headers") or {},
        payload=payload.get("data") or {},
        signature_verified=bool(payload.get("signature_verified")),
        idempotency_key=idempotency_key,
        sha256=_payload_hash(payload),
    )
    db.add(event)
    await db.flush()

    stream = (
        await db.execute(
            select(SourceStream).where(
                SourceStream.business_profile_id == business_profile_id,
                SourceStream.provider == provider,
                SourceStream.external_stream_id == (_to_text(payload.get("provider_account_id")) or "default"),
                SourceStream.kind == (_to_text(payload.get("stream_kind")) or "provider_events"),
            )
        )
    ).scalar_one_or_none()
    if stream is None:
        stream = SourceStream(
            business_profile_id=business_profile_id,
            provider=provider,
            external_stream_id=_to_text(payload.get("provider_account_id")) or "default",
            kind=_to_text(payload.get("stream_kind")) or "provider_events",
            status="active",
        )
        db.add(stream)
        await db.flush()

    object_type = _to_text(payload.get("object_type") or payload.get("object_kind") or payload.get("type") or "event")
    external_id = _to_text(payload.get("external_id") or payload.get("subject") or event.subject or event.id)
    object_payload = payload.get("data") or {}
    source_object = (
        await db.execute(
            select(SourceObject).where(
                SourceObject.business_profile_id == business_profile_id,
                SourceObject.provider == provider,
                SourceObject.object_type == object_type,
                SourceObject.external_id == external_id,
            )
        )
    ).scalar_one_or_none()

    provider_updated_at = _to_datetime(
        payload.get("provider_updated_at")
        or object_payload.get("updated_at")
        or object_payload.get("lastUpdated")
        or object_payload.get("UpdatedDateUTC")
    )
    observed_at = event.occurred_at
    if source_object is None:
        source_object = SourceObject(
            business_profile_id=business_profile_id,
            source_stream_id=stream.id,
            provider=provider,
            object_type=object_type,
            external_id=external_id,
            provider_updated_at=provider_updated_at,
            observed_at=observed_at,
            description=_to_text(object_payload.get("description") or object_payload.get("memo") or object_payload.get("name")) or None,
            currency=_to_text(object_payload.get("currency") or object_payload.get("CurrencyCode")) or None,
            amount=_round_money(object_payload.get("amount") or object_payload.get("total")),
            tax_amount=_round_money(object_payload.get("tax_amount") or object_payload.get("tax")),
            tax_code_hint=_to_text(object_payload.get("tax_code") or object_payload.get("taxCode") or object_payload.get("TaxType")) or None,
            payload_hash=_payload_hash(object_payload),
            payload=object_payload,
        )
        db.add(source_object)
        await db.flush()
    else:
        if provider_updated_at and source_object.provider_updated_at and provider_updated_at < source_object.provider_updated_at:
            provider_updated_at = source_object.provider_updated_at
        else:
            source_object.provider_updated_at = provider_updated_at
            source_object.observed_at = observed_at
            source_object.description = _to_text(object_payload.get("description") or object_payload.get("memo") or object_payload.get("name")) or source_object.description
            source_object.currency = _to_text(object_payload.get("currency") or object_payload.get("CurrencyCode")) or source_object.currency
            if any(key in object_payload for key in ("amount", "total")):
                source_object.amount = _round_money(object_payload.get("amount") or object_payload.get("total"))
            if any(key in object_payload for key in ("tax_amount", "tax")):
                source_object.tax_amount = _round_money(object_payload.get("tax_amount") or object_payload.get("tax"))
            source_object.tax_code_hint = _to_text(object_payload.get("tax_code") or object_payload.get("taxCode") or object_payload.get("TaxType")) or source_object.tax_code_hint
            source_object.payload_hash = _payload_hash(object_payload)
            source_object.payload = object_payload

    proposal = None
    if bool(payload.get("auto_create_proposal")):
        proposal = await _build_journal_proposal_from_source_object(
            db,
            business_profile_id=business_profile_id,
            source_object=source_object,
            source_event_id=event.id,
        )

    prev_chain = (
        await db.execute(
            select(AuditChain)
            .where(AuditChain.business_profile_id == business_profile_id)
            .order_by(AuditChain.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    prev_hash = prev_chain.hash if prev_chain is not None else None
    chain_payload = f"{prev_hash or ''}|{event.id}|{event.sha256}"
    db.add(
        AuditChain(
            business_profile_id=business_profile_id,
            event_id=event.id,
            prev_hash=prev_hash,
            hash=hashlib.sha256(chain_payload.encode("utf-8")).hexdigest(),
        )
    )
    await db.flush()
    return {
        "event": event,
        "source_object": source_object,
        "journal_proposal": proposal,
        "created": True,
        "deduplicated": False,
    }


def _validate_balanced(lines: list[dict[str, Any]]) -> None:
    debits = _round_money(sum(_round_money(line.get("debit")) for line in lines))
    credits = _round_money(sum(_round_money(line.get("credit")) for line in lines))
    if abs(debits - credits) > 0.01:
        raise ValueError(f"journal entry is not balanced: debits={debits} credits={credits}")


async def approve_journal_proposal(
    db: AsyncSession,
    *,
    proposal: JournalProposal,
    reviewer_id: UUID | None,
) -> JournalEntry:
    if proposal.status not in {
        LedgerProposalStatus.PENDING.value,
        LedgerProposalStatus.APPROVED.value,
    }:
        raise ValueError("journal proposal is not pending approval")

    payload = proposal.proposed_entry or {}
    lines = payload.get("lines") or []
    if not isinstance(lines, list) or not lines:
        raise ValueError("journal proposal has no lines")
    _validate_balanced(lines)

    existing = (
        await db.execute(
            select(JournalEntry).where(JournalEntry.proposal_id == proposal.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    batch = PostingBatch(
        business_profile_id=proposal.business_profile_id,
        created_by=reviewer_id,
        source="journal_proposal_approval",
        metadata_={"proposal_id": str(proposal.id)},
    )
    db.add(batch)
    await db.flush()

    entry = JournalEntry(
        business_profile_id=proposal.business_profile_id,
        posting_batch_id=batch.id,
        proposal_id=proposal.id,
        status=LedgerEntryStatus.POSTED.value,
        entry_date=_to_date(payload.get("entry_date")) or date.today(),
        memo=_to_text(payload.get("memo")) or proposal.summary,
        currency=proposal.currency,
        created_by=reviewer_id,
    )
    db.add(entry)
    await db.flush()
    for idx, line in enumerate(lines, start=1):
        jl = JournalLine(
                journal_entry_id=entry.id,
                line_number=int(line.get("line_number") or idx),
                account_id=_coerce_uuid(line.get("account_id")),
                description=_to_text(line.get("description")) or None,
                debit=_round_money(line.get("debit")),
                credit=_round_money(line.get("credit")),
                currency=proposal.currency,
                tax_code_id=_coerce_uuid(line.get("tax_code_id")),
                taxable_amount=_round_money(line.get("taxable_amount")),
                tax_amount=_round_money(line.get("tax_amount")),
                is_tax_inclusive=bool(line.get("is_tax_inclusive")),
                metadata_={"account_code": line.get("account_code")},
            )
        db.add(jl)
        await db.flush()
    proposal.status = LedgerProposalStatus.POSTED.value
    proposal.approved_by = reviewer_id
    proposal.approved_at = datetime.utcnow()
    proposal.updated_at = datetime.utcnow()

    if proposal.task_id:
        task = (
            await db.execute(select(Task).where(Task.id == proposal.task_id))
        ).scalar_one_or_none()
        if task is not None:
            task.status = TaskStatus.APPROVED.value
            task.verified_by = reviewer_id
            task.verified_at = datetime.utcnow()

    prev_chain = (
        await db.execute(
            select(AuditChain)
            .where(AuditChain.business_profile_id == proposal.business_profile_id)
            .order_by(AuditChain.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    prev_hash = prev_chain.hash if prev_chain is not None else None
    chain_payload = f"{prev_hash or ''}|{entry.id}|{proposal.id}"
    db.add(
        AuditChain(
            business_profile_id=proposal.business_profile_id,
            journal_entry_id=entry.id,
            prev_hash=prev_hash,
            hash=hashlib.sha256(chain_payload.encode("utf-8")).hexdigest(),
        )
    )
    await db.flush()
    return entry


async def reject_journal_proposal(
    db: AsyncSession,
    *,
    proposal: JournalProposal,
    reviewer_id: UUID | None,
) -> JournalProposal:
    proposal.status = LedgerProposalStatus.REJECTED.value
    proposal.rejected_by = reviewer_id
    proposal.rejected_at = datetime.utcnow()
    proposal.updated_at = datetime.utcnow()
    if proposal.task_id:
        task = (
            await db.execute(select(Task).where(Task.id == proposal.task_id))
        ).scalar_one_or_none()
        if task is not None:
            task.status = TaskStatus.REJECTED.value
            task.verified_by = reviewer_id
            task.verified_at = datetime.utcnow()
    await db.flush()
    return proposal


async def reverse_journal_entry(
    db: AsyncSession,
    *,
    entry: JournalEntry,
    reviewer_id: UUID | None,
) -> JournalEntry:
    existing_reversal = (
        await db.execute(
            select(JournalEntry).where(JournalEntry.reversal_of_id == entry.id)
        )
    ).scalar_one_or_none()
    if existing_reversal is not None:
        return existing_reversal

    lines = (
        await db.execute(
            select(JournalLine).where(JournalLine.journal_entry_id == entry.id).order_by(JournalLine.line_number.asc())
        )
    ).scalars().all()
    reversal = JournalEntry(
        business_profile_id=entry.business_profile_id,
        reversal_of_id=entry.id,
        status=LedgerEntryStatus.POSTED.value,
        entry_date=date.today(),
        memo=f"Reversal of {entry.memo or entry.id}",
        currency=entry.currency,
        created_by=reviewer_id,
    )
    db.add(reversal)
    await db.flush()

    for idx, line in enumerate(lines, start=1):
        db.add(
            JournalLine(
                journal_entry_id=reversal.id,
                line_number=idx,
                account_id=line.account_id,
                description=line.description,
                debit=_round_money(line.credit),
                credit=_round_money(line.debit),
                currency=line.currency,
                tax_code_id=line.tax_code_id,
                tax_rate_version_id=line.tax_rate_version_id,
                taxable_amount=_round_money(line.taxable_amount),
                tax_amount=_round_money(line.tax_amount),
                is_tax_inclusive=line.is_tax_inclusive,
                metadata_=line.metadata_ or {},
            )
        )

    entry.status = LedgerEntryStatus.REVERSED.value

    prev_chain = (
        await db.execute(
            select(AuditChain)
            .where(AuditChain.business_profile_id == entry.business_profile_id)
            .order_by(AuditChain.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    prev_hash = prev_chain.hash if prev_chain is not None else None
    chain_payload = f"{prev_hash or ''}|{reversal.id}|reverse:{entry.id}"
    db.add(
        AuditChain(
            business_profile_id=entry.business_profile_id,
            journal_entry_id=reversal.id,
            prev_hash=prev_hash,
            hash=hashlib.sha256(chain_payload.encode("utf-8")).hexdigest(),
        )
    )
    await db.flush()
    return reversal


async def _load_accounts_and_lines(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    as_of: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accounts = (
        await db.execute(
            select(LedgerAccount).where(LedgerAccount.business_profile_id == business_profile_id)
        )
    ).scalars().all()
    stmt = (
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
        .where(
            JournalEntry.business_profile_id == business_profile_id,
            JournalEntry.status.in_([LedgerEntryStatus.POSTED.value, LedgerEntryStatus.REVERSED.value]),
        )
    )
    if as_of is not None:
        stmt = stmt.where(JournalEntry.entry_date <= as_of)
    rows = (await db.execute(stmt)).all()
    line_payloads = [
        {
            "journal_line_id": str(line.id),
            "journal_entry_id": str(entry.id),
            "account_id": str(line.account_id),
            "debit": line.debit,
            "credit": line.credit,
            "taxable_amount": line.taxable_amount,
            "tax_amount": line.tax_amount,
        }
        for line, entry in rows
    ]
    account_payloads = [
        {
            "id": str(account.id),
            "code": account.code,
            "name": account.name,
            "account_type": account.account_type,
        }
        for account in accounts
    ]
    return account_payloads, line_payloads


async def build_trial_balance(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    as_of: date | None = None,
) -> dict[str, Any]:
    accounts, lines = await _load_accounts_and_lines(db, business_profile_id=business_profile_id, as_of=as_of)
    return build_trial_balance_report(accounts, lines)


async def build_profit_and_loss(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    as_of: date | None = None,
) -> dict[str, Any]:
    accounts, lines = await _load_accounts_and_lines(db, business_profile_id=business_profile_id, as_of=as_of)
    return build_profit_and_loss_report(accounts, lines)


async def build_balance_sheet(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    as_of: date | None = None,
) -> dict[str, Any]:
    accounts, lines = await _load_accounts_and_lines(db, business_profile_id=business_profile_id, as_of=as_of)
    return build_balance_sheet_report(accounts, lines)


async def build_or_refresh_vat_return(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    period: TaxPeriod,
) -> TaxReturn:
    await ensure_default_tax_setup(db, business_profile_id=business_profile_id)
    stmt = (
        select(JournalLine, JournalEntry, TaxCode, LedgerAccount)
        .join(JournalEntry, JournalLine.journal_entry_id == JournalEntry.id)
        .join(TaxCode, JournalLine.tax_code_id == TaxCode.id, isouter=True)
        .join(LedgerAccount, JournalLine.account_id == LedgerAccount.id)
        .where(
            JournalEntry.business_profile_id == business_profile_id,
            JournalEntry.status.in_([LedgerEntryStatus.POSTED.value, LedgerEntryStatus.REVERSED.value]),
            JournalEntry.entry_date >= period.start_date,
            JournalEntry.entry_date <= period.end_date,
            JournalLine.tax_code_id.is_not(None),
        )
    )
    rows = (await db.execute(stmt)).all()
    summary_payload = build_vat_return_summary(
        [
            {
                "journal_entry_id": str(entry.id),
                "journal_line_id": str(line.id),
                "taxable_amount": line.taxable_amount or 0.0,
                "tax_amount": line.tax_amount or 0.0,
                "account_type": account.account_type if account else None,
                "tax_code": {
                    "code": tax_code.code if tax_code else None,
                    "direction": tax_code.direction if tax_code else None,
                    "box_mapping": tax_code.box_mapping if tax_code else {},
                },
            }
            for line, entry, tax_code, account in rows
        ]
    )

    tax_return = (
        await db.execute(
            select(TaxReturn).where(
                TaxReturn.business_profile_id == business_profile_id,
                TaxReturn.tax_period_id == period.id,
            )
        )
    ).scalar_one_or_none()
    if tax_return is None:
        tax_return = TaxReturn(
            business_profile_id=business_profile_id,
            tax_period_id=period.id,
            status=TaxReturnStatus.DRAFT.value,
            summary=summary_payload["boxes"],
            variance={},
        )
        db.add(tax_return)
        await db.flush()
    else:
        tax_return.status = TaxReturnStatus.DRAFT.value
        tax_return.summary = summary_payload["boxes"]
        tax_return.variance = {}

    existing_lines = (
        await db.execute(select(TaxReturnLine).where(TaxReturnLine.tax_return_id == tax_return.id))
    ).scalars().all()
    for row in existing_lines:
        await db.delete(row)
    await db.flush()

    for box_code, amount in summary_payload["boxes"].items():
        db.add(
            TaxReturnLine(
                tax_return_id=tax_return.id,
                box_code=str(box_code),
                amount=_round_money(amount),
                breakdown={"items": summary_payload["breakdowns"].get(str(box_code), [])},
            )
        )

    period.status = TaxPeriodStatus.DRAFTED.value

    if not tax_return.task_id:
        review_task = Task(
            task_type=TaskType.TAX_REVIEW.value,
            summary=f"Review VAT return for {period.start_date.isoformat()} to {period.end_date.isoformat()}",
            status=TaskStatus.PENDING.value,
            confidence_score=100.0,
            extracted_data={
                "tax_return_id": str(tax_return.id),
                "tax_period_id": str(period.id),
                "boxes": summary_payload["boxes"],
            },
            business_profile_id=business_profile_id,
            origin_kind="ledger_vat_return",
            origin_id=tax_return.id,
            execution_mode="api",
            tags=["ledger", "vat", "tax_review"],
        )
        db.add(review_task)
        await db.flush()
        tax_return.task_id = review_task.id

    await db.flush()
    return tax_return


async def approve_vat_return(
    db: AsyncSession,
    *,
    tax_return: TaxReturn,
    reviewer_id: UUID | None,
) -> TaxReturn:
    tax_return.status = TaxReturnStatus.APPROVED.value
    tax_return.approved_by = reviewer_id
    tax_return.approved_at = datetime.utcnow()
    period = (
        await db.execute(select(TaxPeriod).where(TaxPeriod.id == tax_return.tax_period_id))
    ).scalar_one_or_none()
    if period is not None:
        period.status = TaxPeriodStatus.APPROVED.value
    if tax_return.task_id:
        task = (
            await db.execute(select(Task).where(Task.id == tax_return.task_id))
        ).scalar_one_or_none()
        if task is not None:
            task.status = TaskStatus.APPROVED.value
            task.verified_by = reviewer_id
            task.verified_at = datetime.utcnow()
    await db.flush()
    return tax_return


def _parse_cursor(after: str | None) -> tuple[datetime | None, str | None]:
    if not after:
        return None, None
    timestamp_text, _, identifier = after.partition("|")
    try:
        return datetime.fromisoformat(timestamp_text), identifier or None
    except Exception:
        return None, None


def _format_cursor(created_at: datetime, identifier: str) -> str:
    return f"{created_at.isoformat()}|{identifier}"


async def build_projection_feed(
    db: AsyncSession,
    *,
    business_profile_id: UUID,
    after: str | None,
    limit: int,
) -> dict[str, Any]:
    cursor_time, cursor_id = _parse_cursor(after)
    feed_items: list[dict[str, Any]] = []

    source_stmt = select(SourceObject).where(SourceObject.business_profile_id == business_profile_id)
    proposal_stmt = select(JournalProposal).where(JournalProposal.business_profile_id == business_profile_id)
    entry_stmt = select(JournalEntry).where(JournalEntry.business_profile_id == business_profile_id)
    tax_stmt = select(TaxReturn).where(TaxReturn.business_profile_id == business_profile_id)
    if cursor_time is not None:
        source_stmt = source_stmt.where(SourceObject.observed_at >= cursor_time)
        proposal_stmt = proposal_stmt.where(JournalProposal.created_at >= cursor_time)
        entry_stmt = entry_stmt.where(JournalEntry.created_at >= cursor_time)
        tax_stmt = tax_stmt.where(TaxReturn.created_at >= cursor_time)

    source_rows = (await db.execute(source_stmt)).scalars().all()
    proposal_rows = (await db.execute(proposal_stmt)).scalars().all()
    entry_rows = (await db.execute(entry_stmt)).scalars().all()
    tax_rows = (await db.execute(tax_stmt)).scalars().all()

    for row in source_rows:
        identifier = f"source_object:{row.id}"
        if cursor_time and row.observed_at == cursor_time and cursor_id and identifier <= cursor_id:
            continue
        feed_items.append(
            {
                "cursor": _format_cursor(row.observed_at, identifier),
                "type": "source_object.upsert.v1",
                "created_at": row.observed_at,
                "data": {
                    "id": str(row.id),
                    "provider": row.provider,
                    "object_type": row.object_type,
                    "external_id": row.external_id,
                    "amount": row.amount,
                    "currency": row.currency,
                },
            }
        )

    for row in proposal_rows:
        identifier = f"journal_proposal:{row.id}"
        if cursor_time and row.created_at == cursor_time and cursor_id and identifier <= cursor_id:
            continue
        feed_items.append(
            {
                "cursor": _format_cursor(row.created_at, identifier),
                "type": "journal_proposal.upsert.v1",
                "created_at": row.created_at,
                "data": {
                    "id": str(row.id),
                    "status": row.status,
                    "summary": row.summary,
                    "confidence_score": row.confidence_score,
                },
            }
        )

    for row in entry_rows:
        identifier = f"journal_entry:{row.id}"
        if cursor_time and row.created_at == cursor_time and cursor_id and identifier <= cursor_id:
            continue
        feed_items.append(
            {
                "cursor": _format_cursor(row.created_at, identifier),
                "type": "journal_entry.reversed.v1" if row.reversal_of_id else "journal_entry.posted.v1",
                "created_at": row.created_at,
                "data": {
                    "id": str(row.id),
                    "entry_date": row.entry_date.isoformat(),
                    "memo": row.memo,
                    "reversal_of_id": str(row.reversal_of_id) if row.reversal_of_id else None,
                },
            }
        )

    for row in tax_rows:
        identifier = f"tax_return:{row.id}"
        if cursor_time and row.created_at == cursor_time and cursor_id and identifier <= cursor_id:
            continue
        feed_items.append(
            {
                "cursor": _format_cursor(row.created_at, identifier),
                "type": "tax_return.upsert.v1",
                "created_at": row.created_at,
                "data": {
                    "id": str(row.id),
                    "status": row.status,
                    "summary": row.summary,
                },
            }
        )

    feed_items.sort(key=lambda item: item["cursor"])
    sliced = feed_items[: max(1, min(int(limit or 100), 500))]
    next_cursor = sliced[-1]["cursor"] if sliced else after
    return {
        "items": [
            {
                "cursor": item["cursor"],
                "type": item["type"],
                "data": item["data"],
            }
            for item in sliced
        ],
        "next_cursor": next_cursor,
    }
