from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any


_TWOPLACES = Decimal("0.01")


def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value or 0)).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def _to_float(value: Decimal) -> float:
    return float(value.quantize(_TWOPLACES, rounding=ROUND_HALF_UP))


def _signed_balance(entry: dict[str, Any]) -> Decimal:
    return _money(entry.get("debit")) - _money(entry.get("credit"))


def build_trial_balance_report(accounts: list[dict[str, Any]], lines: list[dict[str, Any]]) -> dict[str, Any]:
    balances: dict[str, dict[str, Any]] = {}
    for account in accounts:
        balances[str(account["id"])] = {
            "account_id": str(account["id"]),
            "code": account.get("code"),
            "name": account.get("name"),
            "account_type": account.get("account_type"),
            "net": Decimal("0.00"),
        }

    for line in lines:
        account_id = str(line.get("account_id"))
        if account_id not in balances:
            continue
        balances[account_id]["net"] += _signed_balance(line)

    rows: list[dict[str, Any]] = []
    total_debits = Decimal("0.00")
    total_credits = Decimal("0.00")
    for item in sorted(balances.values(), key=lambda row: (str(row.get("code") or ""), str(row.get("name") or ""))):
        net = item["net"]
        debit_balance = net if net > 0 else Decimal("0.00")
        credit_balance = abs(net) if net < 0 else Decimal("0.00")
        total_debits += debit_balance
        total_credits += credit_balance
        rows.append(
            {
                "account_id": item["account_id"],
                "code": item["code"],
                "name": item["name"],
                "account_type": item["account_type"],
                "debit_balance": _to_float(debit_balance),
                "credit_balance": _to_float(credit_balance),
            }
        )

    return {
        "rows": rows,
        "totals": {
            "debits": _to_float(total_debits),
            "credits": _to_float(total_credits),
            "balanced": total_debits == total_credits,
        },
    }


def build_profit_and_loss_report(accounts: list[dict[str, Any]], lines: list[dict[str, Any]]) -> dict[str, Any]:
    account_by_id = {str(account["id"]): account for account in accounts}
    revenue = Decimal("0.00")
    contra_revenue = Decimal("0.00")
    cost_of_sales = Decimal("0.00")
    expenses = Decimal("0.00")
    rows: list[dict[str, Any]] = []

    grouped: dict[str, Decimal] = {}
    for line in lines:
        account_id = str(line.get("account_id"))
        if account_id not in account_by_id:
            continue
        grouped.setdefault(account_id, Decimal("0.00"))
        grouped[account_id] += _signed_balance(line)

    for account_id, net in grouped.items():
        account = account_by_id[account_id]
        account_type = str(account.get("account_type") or "")
        display_amount = Decimal("0.00")
        if account_type == "revenue":
            display_amount = abs(net)
            revenue += display_amount
        elif account_type == "contra_revenue":
            display_amount = abs(net)
            contra_revenue += display_amount
            revenue -= display_amount
        elif account_type in {"cost_of_sales", "cogs"}:
            display_amount = net
            cost_of_sales += display_amount
        elif account_type == "expense":
            display_amount = net
            expenses += display_amount
        else:
            continue
        rows.append(
            {
                "account_id": account_id,
                "code": account.get("code"),
                "name": account.get("name"),
                "account_type": account_type,
                "amount": _to_float(display_amount),
            }
        )

    gross_profit = revenue - cost_of_sales
    net_profit = gross_profit - expenses
    return {
        "rows": sorted(rows, key=lambda row: (str(row["account_type"]), str(row.get("code") or ""))),
        "totals": {
            "revenue": _to_float(revenue),
            "contra_revenue": _to_float(contra_revenue),
            "cost_of_sales": _to_float(cost_of_sales),
            "gross_profit": _to_float(gross_profit),
            "expenses": _to_float(expenses),
            "net_profit": _to_float(net_profit),
        },
    }


def build_balance_sheet_report(accounts: list[dict[str, Any]], lines: list[dict[str, Any]]) -> dict[str, Any]:
    account_by_id = {str(account["id"]): account for account in accounts}
    grouped: dict[str, Decimal] = {}
    for line in lines:
        account_id = str(line.get("account_id"))
        if account_id not in account_by_id:
            continue
        grouped.setdefault(account_id, Decimal("0.00"))
        grouped[account_id] += _signed_balance(line)

    assets: list[dict[str, Any]] = []
    liabilities: list[dict[str, Any]] = []
    equity: list[dict[str, Any]] = []

    totals = {
        "assets": Decimal("0.00"),
        "liabilities": Decimal("0.00"),
        "equity": Decimal("0.00"),
    }

    profit_and_loss = build_profit_and_loss_report(accounts, lines)
    retained_earnings = Decimal(str(profit_and_loss["totals"]["net_profit"]))

    for account_id, net in grouped.items():
        account = account_by_id[account_id]
        account_type = str(account.get("account_type") or "")
        if account_type == "asset":
            amount = net
            assets.append(
                {
                    "account_id": account_id,
                    "code": account.get("code"),
                    "name": account.get("name"),
                    "amount": _to_float(amount),
                }
            )
            totals["assets"] += amount
        elif account_type in {"liability", "tax"}:
            amount = abs(net)
            liabilities.append(
                {
                    "account_id": account_id,
                    "code": account.get("code"),
                    "name": account.get("name"),
                    "amount": _to_float(amount),
                }
            )
            totals["liabilities"] += amount
        elif account_type == "equity":
            amount = abs(net)
            equity.append(
                {
                    "account_id": account_id,
                    "code": account.get("code"),
                    "name": account.get("name"),
                    "amount": _to_float(amount),
                }
            )
            totals["equity"] += amount

    if retained_earnings != Decimal("0.00"):
        equity.append(
            {
                "account_id": "retained-earnings",
                "code": "RE",
                "name": "Retained Earnings",
                "amount": _to_float(retained_earnings),
            }
        )
        totals["equity"] += retained_earnings

    return {
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "totals": {
            "assets": _to_float(totals["assets"]),
            "liabilities": _to_float(totals["liabilities"]),
            "equity": _to_float(totals["equity"]),
            "balanced": totals["assets"] == (totals["liabilities"] + totals["equity"]),
        },
    }
