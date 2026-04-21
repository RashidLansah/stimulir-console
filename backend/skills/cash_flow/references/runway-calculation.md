# Runway calculation

Runway is the single most-quoted cashflow number and the most routinely miscalculated. Re-read the "Runway is a formula that's routinely misapplied" section of `SKILL.md` before quoting a runway figure.

## The formula

```
Runway (months) = (current_cash + guaranteed_inflows - guaranteed_outflows) / net_monthly_burn
```

Three inputs, each with its own trap.

### current_cash

Total across all accounts (operating, reserve, FX accounts, high-yield sweeps). Must tie to a reconciled bank statement as of the forecast date. **Do not include**:

- Cash committed to a specific purpose (e.g. deposit ring-fenced for a lease).
- VAT or tax collected not yet remitted (it's the business's cash mechanically, but it belongs to HMRC within weeks).
- Customer deposits / prepayments if the service hasn't been delivered and the cash is refundable.

For conservative runway, subtract customer prepayments and net VAT liability from current cash to get "free cash".

### guaranteed_inflows

Signed contracts with payment due within the horizon. The test is:

- **Signed** — contract executed, not verbally agreed.
- **Payment due within horizon** — the contract specifies a payment on a date within the runway window.
- **No material condition precedent** — if the inflow requires a milestone the business hasn't yet hit, it's not guaranteed.

**Not guaranteed**:
- Pipeline at any stage (no matter how weighted).
- Verbal commitments.
- Grants awarded but not drawn-down.
- Invoices that haven't been raised yet.
- Renewals not yet signed.

### guaranteed_outflows

Contractual cash commitments due within the horizon: lease payments, loan repayments, scheduled tax (from `hmrc-tax-calendar`), vesting bonuses, committed capex. Discretionary opex is **not** in this bucket — it's captured in net burn.

### net_monthly_burn

See the next section. This is the number that divides into everything else, so getting it wrong distorts runway disproportionately.

## Gross vs net burn

| Metric | Formula | When to quote it |
|--------|---------|------------------|
| **Gross burn** | Total monthly opex (all cash outflows from operations, excluding one-offs) | Pre-revenue companies; some early-stage VC framing |
| **Net burn** | Gross burn − recurring revenue (cash basis) | Post-revenue companies; default investor metric |

A company with £100k/month gross opex and £80k/month collected revenue has a **£20k/month net burn**. Quoting the £100k gross burn would imply 5x the urgency and mislead on runway.

**Which to use:**
- Pre-revenue (no customers yet): gross burn only. Net burn is meaningless at zero revenue.
- Post-revenue (paying customers, even small): net burn is the headline. Gross burn is a secondary disclosure.
- Seasonal business: quote trailing-3-month average net burn, not last month only.

**Cash burn vs P&L loss** — they're not the same. Net burn is cash-based; P&L loss includes D&A and working capital accruals. An investor-ready forecast typically discloses both. The gap between them is a working capital diagnostic — see `working-capital.md`.

## Picking the burn denominator

Three choices, in order of preference:

1. **Trailing 3-month average net burn** — captures current reality, smooths one-off months. Default choice.
2. **Trailing 6-month average** — for seasonal businesses or where Q2 was anomalous.
3. **Forward 3-month forecast burn** — if the business has just changed shape (hired, launched, raised), use the forecast rather than the trailing actual.

Never use last month alone. A single unusually good or bad month produces a runway number that isn't representative.

## Runway guardrails by funding type

Minimum runway targets vary by how the business is funded. These aren't rules of physics — they're investor expectations.

| Funding type | Runway target | Rationale |
|--------------|---------------|-----------|
| **Pre-seed VC** | 18 months | Target next raise with 6 months of buffer; raises take 3-6 months |
| **Seed VC** | 18-24 months | Same logic, more time needed to prove milestones |
| **Series A+ VC** | 18-24 months | Same investor convention |
| **Angel / SEIS** | 12-18 months | Smaller rounds, more frequent raises |
| **Bootstrapped / profitable** | 6 months | No fundraise dependency; runway is covenant with self |
| **Revenue-based / lender-covenant** | 6-12 months minimum | Often contractually set in loan covenants |
| **Grant-funded** | Matched to grant tranche schedule | Runway must bridge between tranches |

**Runway falling below guardrail = immediate action**. For VC-backed, starting a raise at 12 months left (to close by 6 months left) is the standard cadence. At 9 months left without a raise process underway, the situation is urgent.

## Worked example

A SaaS startup with:

- Current cash: £1,200,000
- Signed contract inflow due M03: £150,000 (Enterprise contract, annual prepay, contract countersigned 2 weeks ago)
- Pipeline M02-M04: £400,000 weighted (not guaranteed)
- Tax payments in horizon (VAT + PAYE): £180,000
- Trailing 3-month gross burn: £145,000/mo
- Trailing 3-month cash revenue: £42,000/mo
- Net burn: £103,000/mo

```
Runway = (1,200,000 + 150,000 - 180,000) / 103,000
       = 1,170,000 / 103,000
       = 11.4 months
```

The naive calculation (`cash / gross burn`) would give `1,200,000 / 145,000 = 8.3 months` — understating runway by 3 months.

Including the pipeline in guaranteed inflows would give `(1,200,000 + 150,000 + 400,000 - 180,000) / 103,000 = 15.2 months` — overstating by 4 months, which is exactly the mistake that makes founders miss the right moment to start fundraising.

## Runway disclosure format

In a board or investor pack, always show runway with its derivation:

```
Runway: 11 months (as of 2026-04-21)
  Current cash:              £1,200,000
  Signed inflows (M01-M12):   £150,000
  Scheduled outflows:         £180,000 (VAT + PAYE)
  Net burn (trailing 3m avg): £103,000/mo
Runway guardrail (VC-backed, seed): 18 months target
Status: below guardrail — fundraise process to commence by M03
```

Never quote runway as a single number without its derivation. The number is defensible; the number in isolation is misleading.

## Common failure modes

- **Quoting gross burn when net burn is the right metric** — see the example; changes runway by ~40% in that case.
- **Including pipeline in guaranteed inflows** — founders do this unconsciously when optimistic. Pipeline is an upside scenario, not base runway.
- **Forgetting tax payments** — VAT quarterly can cut runway by a full month in one payment. Always include.
- **Using last month's burn** — a single unusual month distorts the denominator. Trailing 3-month average is the default.
- **Ignoring runway guardrail status** — a 14-month runway for a bootstrapped business is great; for a Series A startup it means start raising now. Context matters.
- **Quoting runway without a date** — runway is a point-in-time measure. Always date-stamp it.
