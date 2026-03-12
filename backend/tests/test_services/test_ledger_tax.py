from __future__ import annotations

from app.services.ledger.tax import build_vat_return_summary, calculate_tax_breakdown, is_tax_code_compatible


def test_calculate_tax_breakdown_for_exclusive_amounts() -> None:
    breakdown = calculate_tax_breakdown(amount=100.0, rate=20.0, is_tax_inclusive=False)

    assert breakdown.net_amount == 100.0
    assert breakdown.tax_amount == 20.0
    assert breakdown.gross_amount == 120.0
    assert breakdown.is_tax_inclusive is False


def test_calculate_tax_breakdown_for_inclusive_amounts() -> None:
    breakdown = calculate_tax_breakdown(amount=120.0, rate=20.0, is_tax_inclusive=True)

    assert breakdown.net_amount == 100.0
    assert breakdown.tax_amount == 20.0
    assert breakdown.gross_amount == 120.0
    assert breakdown.is_tax_inclusive is True


def test_calculate_tax_breakdown_accepts_decimal_rates() -> None:
    breakdown = calculate_tax_breakdown(amount=100.0, rate=0.2, is_tax_inclusive=False)

    assert breakdown.net_amount == 100.0
    assert breakdown.tax_amount == 20.0
    assert breakdown.gross_amount == 120.0


def test_tax_code_account_compatibility_uses_allowed_account_types() -> None:
    assert is_tax_code_compatible("expense", {"allowed_account_types": ["expense", "asset"]}) is True
    assert is_tax_code_compatible("revenue", {"allowed_account_types": ["expense", "asset"]}) is False
    assert is_tax_code_compatible("cogs", {"allowed_account_types": ["cost_of_sales"]}) is True


def test_build_vat_return_summary_computes_output_input_and_net_boxes() -> None:
    summary = build_vat_return_summary(
        [
            {
                "journal_entry_id": "je-sales",
                "journal_line_id": "jl-sales",
                "taxable_amount": 100.0,
                "tax_amount": 20.0,
                "account_type": "revenue",
                "tax_code": {
                    "code": "UK_OUTPUT_STD_20",
                    "direction": "output",
                    "box_mapping": {"box1": "vat_amount", "box6": "net_amount"},
                },
            },
            {
                "journal_entry_id": "je-purchase",
                "journal_line_id": "jl-purchase",
                "taxable_amount": 50.0,
                "tax_amount": 10.0,
                "account_type": "expense",
                "tax_code": {
                    "code": "UK_INPUT_STD_20",
                    "direction": "input",
                    "box_mapping": {"box4": "vat_amount", "box7": "net_amount"},
                },
            },
        ]
    )

    assert summary["boxes"]["1"] == 20.0
    assert summary["boxes"]["3"] == 20.0
    assert summary["boxes"]["4"] == 10.0
    assert summary["boxes"]["5"] == 10.0
    assert summary["boxes"]["6"] == 100.0
    assert summary["boxes"]["7"] == 50.0
    assert summary["breakdowns"]["1"][0]["type"] == "tax"
    assert summary["breakdowns"]["7"][0]["type"] == "net"


def test_build_vat_return_summary_handles_reverse_charge_and_pva() -> None:
    summary = build_vat_return_summary(
        [
            {
                "journal_entry_id": "je-rc",
                "journal_line_id": "jl-rc",
                "taxable_amount": 100.0,
                "tax_amount": 20.0,
                "account_type": "expense",
                "tax_code": {
                    "code": "UK_RC_SERVICES_20",
                    "direction": "both",
                    "box_mapping": {
                        "box1": "vat_amount",
                        "box4": "vat_amount",
                        "box6": "net_amount",
                        "box7": "net_amount",
                    },
                },
            },
            {
                "journal_entry_id": "je-pva",
                "journal_line_id": "jl-pva",
                "taxable_amount": 1000.0,
                "tax_amount": 200.0,
                "account_type": "asset",
                "tax_code": {
                    "code": "UK_IMPORT_PVA",
                    "direction": "both",
                    "box_mapping": {"box1": "vat_amount", "box4": "vat_amount", "box7": "net_amount"},
                },
            },
        ]
    )

    assert summary["boxes"]["1"] == 220.0
    assert summary["boxes"]["4"] == 220.0
    assert summary["boxes"]["6"] == 100.0
    assert summary["boxes"]["7"] == 1100.0


def test_build_vat_return_summary_routes_dual_direction_zero_tax_codes_by_account_type() -> None:
    summary = build_vat_return_summary(
        [
            {
                "journal_entry_id": "je-exempt-sale",
                "journal_line_id": "jl-exempt-sale",
                "taxable_amount": 300.0,
                "tax_amount": 0.0,
                "account_type": "revenue",
                "tax_code": {
                    "code": "UK_EXEMPT",
                    "direction": "both",
                    "box_mapping": {"box6": "net_amount", "box7": "net_amount"},
                },
            },
            {
                "journal_entry_id": "je-exempt-buy",
                "journal_line_id": "jl-exempt-buy",
                "taxable_amount": 90.0,
                "tax_amount": 0.0,
                "account_type": "expense",
                "tax_code": {
                    "code": "UK_EXEMPT",
                    "direction": "both",
                    "box_mapping": {"box6": "net_amount", "box7": "net_amount"},
                },
            },
        ]
    )

    assert summary["boxes"]["6"] == 300.0
    assert summary["boxes"]["7"] == 90.0
