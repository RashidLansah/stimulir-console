from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ledger import (
    TaxCode,
    TaxPeriod,
    TaxPeriodStatus,
    TaxRateVersion,
    TaxRegistration,
)
from app.services.ledger.catalog import DEFAULT_UK_VAT_CODES, INPUT_ACCOUNT_TYPES, OUTPUT_ACCOUNT_TYPES

_TWOPLACES = Decimal("0.01")


def _money(value: Any) -> Decimal:
    try:
        return Decimal(str(value or 0)).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def _to_float(value: Decimal) -> float:
    return float(value.quantize(_TWOPLACES, rounding=ROUND_HALF_UP))


def _rate_to_ratio(rate: Any) -> Decimal:
    value = _money(rate)
    if value <= Decimal("0.00"):
        return Decimal("0.00")
    if value > Decimal("1.00"):
        return (value / Decimal("100")).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
    return value


@dataclass
class TaxBreakdown:
    net_amount: float
    tax_amount: float
    gross_amount: float
    rate: float
    is_tax_inclusive: bool


def calculate_tax_breakdown(
    *,
    amount: float,
    rate: float,
    is_tax_inclusive: bool,
) -> TaxBreakdown:
    gross = _money(amount)
    rate_ratio = _rate_to_ratio(rate)
    if rate_ratio <= 0:
        return TaxBreakdown(
            net_amount=_to_float(gross),
            tax_amount=0.0,
            gross_amount=_to_float(gross),
            rate=float(rate),
            is_tax_inclusive=is_tax_inclusive,
        )

    if is_tax_inclusive:
        divisor = Decimal("1.00") + rate_ratio
        net = (gross / divisor).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
        tax = (gross - net).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
    else:
        net = gross
        tax = (net * rate_ratio).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
        gross = (net + tax).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)

    return TaxBreakdown(
        net_amount=_to_float(net),
        tax_amount=_to_float(tax),
        gross_amount=_to_float(gross),
        rate=float(rate),
        is_tax_inclusive=is_tax_inclusive,
    )


def is_tax_code_compatible(account_type: str | None, tax_code: TaxCode | dict[str, Any] | None) -> bool:
    if tax_code is None:
        return True
    account_type_value = str(account_type or "").strip().lower()
    if not account_type_value:
        return True

    allowed = getattr(tax_code, "allowed_account_types", None)
    if isinstance(tax_code, dict):
        allowed = tax_code.get("allowed_account_types")

    allowed_values = {str(item).strip().lower() for item in (allowed or []) if str(item).strip()}
    if not allowed_values:
        return True
    if account_type_value in allowed_values:
        return True
    if account_type_value == "cost_of_sales" and "cogs" in allowed_values:
        return True
    if account_type_value == "cogs" and "cost_of_sales" in allowed_values:
        return True
    return False


def build_tax_posting_components(
    *,
    tax_code: TaxCode | dict[str, Any] | None,
    net_amount: float,
    tax_amount: float,
) -> list[dict[str, Any]]:
    if tax_code is None:
        return []

    components = getattr(tax_code, "posting_components", None)
    if isinstance(tax_code, dict):
        components = tax_code.get("posting_components")

    built: list[dict[str, Any]] = []
    for payload in components or []:
        if not isinstance(payload, dict):
            continue
        base = str(payload.get("base") or "net_amount").strip().lower()
        component_rate = payload.get("rate")
        if base == "vat_amount":
            amount = _money(tax_amount)
        elif base == "gross_amount":
            amount = _money(net_amount + tax_amount)
        else:
            ratio = _rate_to_ratio(component_rate if component_rate is not None else getattr(tax_code, "rate", 0.0))
            if tax_amount > 0 and base == "net_amount":
                amount = _money(tax_amount)
            else:
                amount = (_money(net_amount) * ratio).quantize(_TWOPLACES, rounding=ROUND_HALF_UP)
        built.append(
            {
                "component": str(payload.get("component") or "").strip() or "tax_component",
                "account_code": str(payload.get("account_code") or "").strip(),
                "side": str(payload.get("side") or "").strip().lower(),
                "amount": _to_float(amount),
            }
        )
    return built


async def ensure_default_tax_setup(
    db: AsyncSession,
    *,
    business_profile_id,
) -> list[TaxCode]:
    existing = (
        await db.execute(
            select(TaxCode).where(TaxCode.business_profile_id == business_profile_id)
        )
    ).scalars().all()
    codes_by_code = {row.code: row for row in existing}

    for payload in DEFAULT_UK_VAT_CODES:
        row = codes_by_code.get(payload["code"])
        if row is None:
            row = TaxCode(
                business_profile_id=business_profile_id,
                code=payload["code"],
                name=payload["name"],
                regime=payload["regime"],
                direction=payload["direction"],
                rate=payload["rate"],
                price_basis=payload["price_basis"],
                treatment_kind=payload["treatment_kind"],
                box_mapping=payload["box_mapping"],
                allowed_account_types=payload["allowed_account_types"],
                posting_components=payload["posting_components"],
                recoverability=payload["recoverability"],
                review_required=payload["review_required"],
                active=True,
            )
            db.add(row)
        else:
            row.name = payload["name"]
            row.regime = payload["regime"]
            row.direction = payload["direction"]
            row.rate = payload["rate"]
            row.price_basis = payload["price_basis"]
            row.treatment_kind = payload["treatment_kind"]
            row.box_mapping = payload["box_mapping"]
            row.allowed_account_types = payload["allowed_account_types"]
            row.posting_components = payload["posting_components"]
            row.recoverability = payload["recoverability"]
            row.review_required = payload["review_required"]
            row.active = True

    await db.flush()

    all_codes = (
        await db.execute(
            select(TaxCode).where(TaxCode.business_profile_id == business_profile_id)
        )
    ).scalars().all()

    existing_versions = (
        await db.execute(
            select(TaxRateVersion).join(TaxCode, TaxRateVersion.tax_code_id == TaxCode.id).where(
                TaxCode.business_profile_id == business_profile_id
            )
        )
    ).scalars().all()
    versions_by_tax_code = {row.tax_code_id: row for row in existing_versions}

    effective_from = date(date.today().year, 1, 1)
    for code in all_codes:
        version = versions_by_tax_code.get(code.id)
        if version is None:
            db.add(
                TaxRateVersion(
                    tax_code_id=code.id,
                    effective_from=effective_from,
                    rate=code.rate,
                )
            )
        else:
            version.rate = code.rate

    registration = (
        await db.execute(
            select(TaxRegistration).where(
                TaxRegistration.business_profile_id == business_profile_id,
                TaxRegistration.regime == "uk_vat",
            )
        )
    ).scalar_one_or_none()
    if registration is None:
        db.add(
            TaxRegistration(
                business_profile_id=business_profile_id,
                regime="uk_vat",
                filing_cadence="quarterly",
                jurisdiction="GB",
                active=True,
            )
        )

    await db.flush()
    await ensure_vat_periods(db, business_profile_id=business_profile_id)
    return all_codes


def _quarter_bounds(for_date: date) -> tuple[date, date]:
    quarter = ((for_date.month - 1) // 3) + 1
    start_month = ((quarter - 1) * 3) + 1
    start_date = date(for_date.year, start_month, 1)
    if start_month == 10:
        end_date = date(for_date.year, 12, 31)
    else:
        next_start = date(for_date.year, start_month + 3, 1)
        end_date = next_start - timedelta(days=1)
    return start_date, end_date


def _quarter_sequence(reference: date) -> list[tuple[date, date]]:
    current_start, _ = _quarter_bounds(reference)
    values: list[tuple[date, date]] = []
    for offset in (-1, 0, 1, 2):
        month = current_start.month + (offset * 3)
        year = current_start.year
        while month <= 0:
            month += 12
            year -= 1
        while month > 12:
            month -= 12
            year += 1
        start = date(year, month, 1)
        end = _quarter_bounds(start)[1]
        values.append((start, end))
    return values


async def ensure_vat_periods(
    db: AsyncSession,
    *,
    business_profile_id,
) -> list[TaxPeriod]:
    today = date.today()
    periods = (
        await db.execute(
            select(TaxPeriod).where(
                TaxPeriod.business_profile_id == business_profile_id,
                TaxPeriod.regime == "uk_vat",
            )
        )
    ).scalars().all()
    keyed = {(row.start_date, row.end_date): row for row in periods}
    current_start, current_end = _quarter_bounds(today)

    for start_date, end_date in _quarter_sequence(today):
        row = keyed.get((start_date, end_date))
        due_date = end_date + timedelta(days=37)
        if row is None:
            status = TaxPeriodStatus.OPEN.value if (start_date, end_date) == (current_start, current_end) else TaxPeriodStatus.OPEN.value
            db.add(
                TaxPeriod(
                    business_profile_id=business_profile_id,
                    regime="uk_vat",
                    start_date=start_date,
                    end_date=end_date,
                    due_date=due_date,
                    status=status,
                )
            )
        else:
            row.due_date = due_date
            if row.status not in {
                TaxPeriodStatus.DRAFTED.value,
                TaxPeriodStatus.APPROVED.value,
                TaxPeriodStatus.FILED.value,
            }:
                row.status = TaxPeriodStatus.OPEN.value

    await db.flush()
    return (
        await db.execute(
            select(TaxPeriod)
            .where(
                TaxPeriod.business_profile_id == business_profile_id,
                TaxPeriod.regime == "uk_vat",
            )
            .order_by(TaxPeriod.start_date.asc())
        )
    ).scalars().all()


def _iter_box_mapping(box_mapping: dict[str, Any] | None) -> list[tuple[str, str]]:
    if not isinstance(box_mapping, dict):
        return []

    if "tax_boxes" in box_mapping or "net_boxes" in box_mapping:
        items: list[tuple[str, str]] = []
        for box in box_mapping.get("tax_boxes") or []:
            items.append((str(box), "tax_amount"))
        for box in box_mapping.get("net_boxes") or []:
            items.append((str(box), "net_amount"))
        return items

    items = []
    for key, value in box_mapping.items():
        key_text = str(key).strip().lower()
        if not key_text.startswith("box"):
            continue
        box = key_text.removeprefix("box")
        if box and box.isdigit():
            items.append((box, str(value).strip().lower()))
    return items


def _flow_for_account_type(account_type: str | None) -> str | None:
    account_type_value = str(account_type or "").strip().lower()
    if account_type_value in OUTPUT_ACCOUNT_TYPES:
        return "output"
    if account_type_value in INPUT_ACCOUNT_TYPES:
        return "input"
    return None


def _should_apply_box(code: str, box: str, row_flow: str | None, direction: str) -> bool:
    if code in {"UK_NO_VAT", "UK_PENDING_REVIEW"}:
        return False
    if code in {"UK_EXEMPT", "UK_OUTSIDE_SCOPE"}:
        if box == "6":
            return row_flow == "output"
        if box == "7":
            return row_flow == "input"
    if code == "UK_IMPORT_PVA":
        return row_flow == "input" and box in {"1", "4", "7"}
    if code == "UK_RC_SERVICES_20":
        return row_flow == "input" and box in {"1", "4", "6", "7"}
    if direction == "output":
        return row_flow == "output"
    if direction == "input":
        return row_flow == "input"
    return True


def build_vat_return_summary(line_rows: list[dict[str, Any]]) -> dict[str, Any]:
    boxes: dict[str, Decimal] = {str(i): Decimal("0.00") for i in range(1, 10)}
    breakdowns: dict[str, list[dict[str, Any]]] = {str(i): [] for i in range(1, 10)}

    for row in line_rows:
        tax_code = row.get("tax_code") or {}
        code = str(tax_code.get("code") or "").strip()
        direction = str(tax_code.get("direction") or "both").strip().lower()
        box_mapping = tax_code.get("box_mapping") or {}
        row_flow = _flow_for_account_type(row.get("account_type"))
        tax_amount = _money(row.get("tax_amount"))
        taxable_amount = _money(row.get("taxable_amount"))

        for box, source in _iter_box_mapping(box_mapping):
            if box not in boxes or not _should_apply_box(code, box, row_flow, direction):
                continue

            if source == "vat_amount":
                amount = tax_amount
                item_type = "tax"
            else:
                amount = taxable_amount
                item_type = "net"

            boxes[box] += amount
            breakdowns[box].append(
                {
                    "journal_entry_id": row.get("journal_entry_id"),
                    "journal_line_id": row.get("journal_line_id"),
                    "type": item_type,
                    "amount": _to_float(amount),
                    "tax_code": code,
                    "account_type": row.get("account_type"),
                }
            )

    boxes["3"] = boxes["1"] + boxes["2"]
    boxes["5"] = boxes["3"] - boxes["4"]

    return {
        "boxes": {box: _to_float(amount) for box, amount in boxes.items()},
        "breakdowns": breakdowns,
        "generated_at": datetime.utcnow().isoformat(),
    }
