from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.models.ledger import LedgerAccount, SourceObject
from app.services.ledger import core as ledger_core


class _ScalarOneOrNoneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.mark.asyncio
async def test_bank_transaction_receipt_uses_mapped_liquidity_account_for_settlement() -> None:
    business_profile_id = uuid4()
    receivable_id = uuid4()
    revenue_id = uuid4()
    bank_id = uuid4()
    output_vat_id = uuid4()
    tax_code_id = uuid4()

    receivable = LedgerAccount(
        id=receivable_id,
        business_profile_id=business_profile_id,
        code="1100",
        name="Accounts Receivable",
        account_type="asset",
        default_tax_code="UK_NO_VAT",
        normal_balance="debit",
        reporting_group="Working Capital",
        conversation_tags=["ar"],
        external_mappings={},
        active=True,
    )
    revenue = LedgerAccount(
        id=revenue_id,
        business_profile_id=business_profile_id,
        code="4000",
        name="SaaS Revenue - Subscriptions",
        account_type="revenue",
        default_tax_code="UK_OUTPUT_STD_20",
        normal_balance="credit",
        reporting_group="Revenue - SaaS",
        conversation_tags=["subscription"],
        external_mappings={},
        active=True,
    )
    bank = LedgerAccount(
        id=bank_id,
        business_profile_id=business_profile_id,
        code="1050",
        name="Cash at Bank - Revolut GBP",
        account_type="asset",
        default_tax_code="UK_NO_VAT",
        normal_balance="debit",
        reporting_group="Cash",
        conversation_tags=["bank", "cash"],
        external_mappings={},
        active=True,
    )
    output_vat = LedgerAccount(
        id=output_vat_id,
        business_profile_id=business_profile_id,
        code="2200",
        name="Output VAT Liability",
        account_type="liability",
        default_tax_code="UK_NO_VAT",
        normal_balance="credit",
        reporting_group="VAT",
        conversation_tags=["vat"],
        external_mappings={},
        active=True,
    )
    chart = {row.code: row for row in (receivable, revenue, bank, output_vat)}

    source_object = SourceObject(
        id=uuid4(),
        business_profile_id=business_profile_id,
        provider="truelayer",
        object_type="bank_transaction",
        external_id="tx-123",
        description="Client subscription payment",
        currency="GBP",
        amount=120.0,
        tax_amount=20.0,
        tax_code_hint=None,
        payload_hash="hash",
        payload={
            "bank_account_id": "acct-1",
            "bank_account": "Revolut GBP",
            "date": "2026-03-12",
        },
    )

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _ScalarOneOrNoneResult(None),
            _ScalarOneOrNoneResult(SimpleNamespace(account_id=bank_id)),
        ]
    )

    tax_code = SimpleNamespace(
        id=tax_code_id,
        code="UK_OUTPUT_STD_20",
        rate=20.0,
        price_basis="exclusive",
        review_required=False,
        posting_components=[],
        allowed_account_types=["revenue", "contra_revenue"],
    )

    with patch.object(
        ledger_core,
        "ensure_default_chart_of_accounts",
        new=AsyncMock(return_value=chart),
    ), patch.object(
        ledger_core,
        "_resolve_internal_tax_code",
        new=AsyncMock(return_value=tax_code),
    ), patch.object(
        ledger_core,
        "_create_task_for_journal_proposal",
        new=AsyncMock(return_value=None),
    ), patch.object(
        ledger_core,
        "project_journal_proposal",
        new=AsyncMock(return_value=None),
    ):
        proposal = await ledger_core._build_journal_proposal_from_source_object(
            db,
            business_profile_id=business_profile_id,
            source_object=source_object,
            source_event_id=None,
        )

    assert proposal is not None
    lines = proposal.proposed_entry["lines"]
    assert lines[0]["account_code"] == "1050"
    assert lines[0]["description"] == "Settlement"
    assert lines[0]["debit"] == 120.0
    assert lines[1]["account_code"] == "4000"
    assert lines[1]["credit"] == 100.0
