---
name: cashflow-forecasting
description: Produce and maintain cashflow forecasts for UK SMBs and startups. Covers 13-week rolling direct forecasts for operational cash, 12-24 month indirect forecasts for planning and investor reporting, scenario analysis (base / upside / downside), runway calculation, working capital cycle (DSO, DPO, DIO), AR/AP ageing integration, and sensitivity testing. Trigger on "cashflow forecast", "13-week forecast", "runway", "months of runway", "burn rate", "gross burn", "net burn", "scenario analysis", "DSO DPO", "cash conversion cycle", "working capital", "receivables ageing", "payables ageing", "investor cashflow model", "board cashflow pack", "indirect cashflow", "direct cashflow method", "sensitivity analysis", "fundraise runway". Also softer phrases like "how long before we run out of cash", "when's our next tax payment", "can we afford this hire", "what if our biggest customer pays late". Do not use for statutory accounts, tax returns, or live bank reconciliation.
---

# Cashflow Forecasting

## What this skill does

Build, maintain and present cashflow forecasts for UK SMBs and startups — from the 13-week weekly operational view that a finance lead uses on a Monday morning, up to the 12-24 month investor model that goes in a board pack. Both the **direct method** (list every expected receipt and disbursement) and the **indirect method** (P&L forecast adjusted for non-cash items and working capital) are supported, and the skill switches between them depending on horizon and audience.

Forecasting is not prediction. The output is a defensible model with explicit assumptions, scenario-tested, that lets the user answer three questions: *when do we run out of cash*, *what has to be true for us to be fine*, and *what breaks us*. Every figure in a forecast must be traceable to a ledger export, a signed contract, a written policy, or a named assumption — no fabricated benchmarks.

This skill depends on clean ledger data (bank reconciliation completed) and integrates with `hmrc-tax-calendar` for lumpy statutory disbursements. Outputs are usually an XLSX workbook plus a short narrative commentary; for investor/board audiences, a PDF export or `pptx` slide section may also be produced.

## When to use which horizon and method

Pick the combination based on the question being answered. Full details in the per-topic references.

- **13-week direct forecast** — operational cash management, surviving the next quarter, covers the next VAT payment cycle. Weekly granularity. `references/13-week-direct.md`.
- **12-24 month indirect forecast** — annual planning, budget-vs-actual, investor reporting. Monthly granularity, bridged from the P&L forecast. `references/monthly-forecast.md`.
- **Scenario set (base / upside / downside)** — always layered on top of whichever horizon. `references/scenario-building.md`.
- **Runway number** — a single headline figure derived from either horizon, not a forecast on its own. `references/runway-calculation.md`.
- **Sensitivity / tornado analysis** — single-variable shocks on top of the base case. `references/sensitivity-analysis.md`.

If the user says only "build me a cashflow forecast", clarify: *operational (13-week) or planning (12-month)?* Most of the time the answer is "both, but let's start with 13-week".

## Core workflow

Every forecast engagement follows the same skeleton. The variations between horizons and methods live in the per-topic references.

1. **Clarify scope and audience.** Confirm with the user: which entity, functional currency (`<CURRENCY>`), horizon, method, and who will consume the output (internal ops / board / investor / lender). Audience determines format and the level of narrative required. Investor-ready outputs need explicit assumption locking — see `references/investor-reporting.md`.

2. **Ingest the inputs.** The forecast is only as good as the ledger underneath it. Required inputs, in priority order:
   - **Opening cash position** — reconciled to bank statements as of the forecast start date. If the ledger hasn't been reconciled, stop and run the `bank-reconciliation` skill first.
   - **AR ageing** — current, 0-30d, 31-60d, 61-90d, 91-120d, 120d+. Exported from Xero / QuickBooks / Jenesys / Sage.
   - **AP ageing** — same buckets, plus supplier payment terms.
   - **Recurring revenue contracts** — MRR roster, renewal dates, churn assumptions.
   - **Recurring costs** — subscription list, rent, insurance.
   - **Payroll schedule** — pay date, gross, employer NI, pension, net pay split.
   - **Tax payment calendar** — next VAT quarter, PAYE monthly, Corporation Tax instalments, CT due date. Pull from `hmrc-tax-calendar`.
   - **Financing cashflows** — loan drawdowns/repayments, grant tranches, investment tranches.
   - **Capex plan** — scheduled purchases with expected payment date.

3. **Build the base case forecast.** Use the method appropriate to the horizon (see step 4 on method selection). Populate week-by-week (13w) or month-by-month (12m) receipts and disbursements. Collection probability is applied by ageing bucket — see `references/ar-ap-integration.md`. Tax disbursements land on their statutory dates — see `references/hmrc-deadlines-in-forecast.md`.

4. **Choose the method.**
   - **Direct method** for 13-week: list every expected cash movement. Driven by invoice due dates, supplier payment policy, and the tax calendar. Best for operational cash management because it matches how cash actually arrives in a bank account.
   - **Indirect method** for 12-month+: start from a P&L forecast, add back non-cash items (depreciation, amortisation), adjust for working capital changes (ΔAR, ΔAP, ΔInventory), then layer capex and financing. Best for investor audiences because it reconciles to the P&L they're also being shown.
   - Both methods on the same horizon should reconcile to the same closing cash figure. A gap means an assumption mismatch — hunt it down before sharing anything.

5. **Layer scenarios.** Build base / upside / downside as a **mutually exclusive tree, not contradictory numbers in the same sheet**. One scenario per tab (or one driver switcher cell, never both). See `references/scenario-building.md` for driver choices. Default scenarios:
   - **Base** — most likely path, 50-60% confidence.
   - **Upside** — +20% revenue, sales cycle -10%, no churn uplift.
   - **Downside** — -20% revenue, -30% new customer acquisition, 30-day payment slippage on top 5 customers.

6. **Calculate runway and burn.** Gross burn = total opex; net burn = gross burn - revenue. Runway = (cash + guaranteed inflows) / net monthly burn. See `references/runway-calculation.md` for the nuances — the formula looks simple and is routinely misapplied.

7. **Run sensitivities.** For each material driver, test a single-variable shock while holding everything else constant. Revenue -20%, costs +10%, customer-pays-30-days-late, hire-delayed-1-month, FX -5% on non-sterling revenue. Produce a tornado chart ranking the shocks by cash impact. See `references/sensitivity-analysis.md`.

8. **Working capital diagnostic.** Calculate DSO, DPO, DIO and the cash conversion cycle on historical data. If any metric is deteriorating, flag it in the narrative — working capital drag is the most common reason forecasts miss. See `references/working-capital.md`.

9. **Review with the user.** Before any external circulation: walk the user through the base case, the runway number, the downside, and the top-3 sensitivities. **Ask for explicit sign-off before sending anything to a board, investor, or lender** — forecasts circulated externally become a reference point that variance is measured against, so the assumptions must be ones the user is willing to defend.

10. **Lock assumptions and snapshot.** For any forecast circulated externally, save a dated snapshot (e.g. `cashflow_v1.0_2026-04-21_board.xlsx`) with the assumptions sheet frozen. This makes variance explicable in the next period. See `references/investor-reporting.md` and `references/templates.md`.

## Cross-cutting principles (read these before every forecast)

### 13 weeks is the standard short-term horizon for a reason

A 13-week forecast covers a full quarterly cycle, which means it includes the next VAT payment. Below 13 weeks, the forecast is too operational to add value over a simple bank balance view. Above 13 weeks, weekly granularity becomes speculative — customer payment dates and discretionary spend aren't knowable that far out. The 13-week view is the one that catches the "we can't pay the VAT bill" crisis early enough to do something about it.

For horizons beyond 13 weeks, switch to monthly granularity and the indirect method — see `references/monthly-forecast.md`.

### Runway is a formula that's routinely misapplied

The correct formula is:

> Runway (months) = (current cash + guaranteed inflows - guaranteed outflows over horizon) / net monthly burn

**Guaranteed inflows** are signed contracts with payment due within the horizon. Pipeline is not guaranteed. Verbal commitments are not guaranteed. A grant that hasn't been drawn is not guaranteed until the drawdown notice has cleared internal approval.

**Net burn** is gross opex minus revenue. Investors usually ask about net burn unless the company is pre-revenue. A company with £100k/month opex and £80k/month revenue has a £20k net burn, not a £100k burn — confusing the two overstates the urgency by 5x. See `references/runway-calculation.md`.

### Collection probability by ageing bucket

Default starting probabilities for a healthy UK SMB AR book (calibrate per customer before relying on them):

| Ageing bucket | Collection probability | Expected collection week |
|---------------|------------------------|--------------------------|
| Current (not yet due) | 95% | On due date |
| 0-30 days overdue | 90% | Within 2 weeks |
| 31-60 days overdue | 75% | Within 4 weeks |
| 61-90 days overdue | 55% | Within 8 weeks |
| 91-120 days overdue | 35% | Within 12 weeks |
| 120+ days overdue | 15% | Not within horizon |

For the top 5 customers by AR balance, override the bucket default with customer-specific history. A FTSE-listed customer on 60-day terms might be 95% likely to pay — just 60 days late by policy. See `references/ar-ap-integration.md`.

### Tax payments are large and lumpy — miss one and the forecast is wrong

UK statutory disbursements that must appear in every forecast:

- **VAT** — quarterly, typically 1 month + 7 days after quarter-end. A full quarter's VAT can be 10-20% of revenue.
- **PAYE/NIC** — monthly, by the 22nd (electronic) after the tax month ends.
- **Corporation Tax** — annually for small companies (9 months + 1 day after year-end), or quarterly instalments if `taxable profit > £1.5m`.
- **PAYE settlement agreements, P11D Class 1A NIC, Apprenticeship Levy** — annual, easy to miss.

Integration with `hmrc-tax-calendar` is not optional. A forecast that says "we're fine" because it forgot the VAT payment is worse than no forecast. See `references/hmrc-deadlines-in-forecast.md`.

### Scenarios are a mutually exclusive tree, not contradictory numbers

A common mistake is building a sheet where revenue is base but costs are downside. Every scenario must be internally consistent: in the downside, if revenue drops by 20% you probably also delay the planned hire, so costs move too. Pick a driver set per scenario, apply it consistently, and document what is and isn't changing. See `references/scenario-building.md`.

### Working capital mismatch flags growth risk

An SMB growing at 50% year-over-year typically needs **10-15% of revenue as working capital investment** (funding AR growth minus AP growth plus inventory). If the forecast shows 50% growth but no working capital drag, either growth is overstated or the forecast has missed the AR build-up. See `references/working-capital.md`.

### Approval gate before sharing externally

Before any forecast leaves the user's hands — to a board, investor, lender, or auditor — stop and ask for explicit sign-off. The exact form of words that counts as approval is "approved to circulate" or equivalent. Until you have that, the forecast is a draft, even if it looks finished. Circulated forecasts become baselines that variance is explained against for months afterward — treat them with the same care as a filing.

### Never fabricate industry benchmarks

Don't make up numbers like "SaaS companies typically have a DSO of 45 days". If a benchmark is needed, either the user provides it, it comes from a named public source (e.g. BVCA portfolio data), or it's flagged as an assumption to stress-test. Placeholder values in templates use `<CURRENCY>`, `<PERIOD>`, `<COMPANY>` and are never left in a final deliverable.

## Per-topic references

Read only the references relevant to the current engagement — SKILL.md plus two references is enough for most sessions.

- 13-week direct forecast methodology, weekly template, receipt timing: `references/13-week-direct.md`
- 12-24 month monthly indirect forecast, P&L bridge, management accounts link: `references/monthly-forecast.md`
- Scenario building — base / upside / downside driver trees, assumption locking: `references/scenario-building.md`
- Runway calculation — cash / net burn, gross vs net, runway guardrails by funding type: `references/runway-calculation.md`
- Working capital — DSO / DPO / DIO formulas, cash conversion cycle, forecast feeds: `references/working-capital.md`
- AR / AP integration — collection probability by ageing, supplier payment policy, early-payment discounts: `references/ar-ap-integration.md`
- Sensitivity analysis — single-variable shocks, tornado charts, Monte Carlo for VC-grade: `references/sensitivity-analysis.md`
- Investor reporting — format expected by SEIS/EIS/Tide/Seedrs/VC, narrative structure, assumption locking: `references/investor-reporting.md`
- Treasury integration — FX hedging, cash sweeping, cash management policy: `references/treasury-integration.md`
- HMRC deadlines baked into disbursements — link to `hmrc-tax-calendar`: `references/hmrc-deadlines-in-forecast.md`
- XLSX template structure, sheet naming, file naming conventions: `references/templates.md`

## Tools and skill dependencies expected

- **`xlsx` skill** — for every forecast workbook output. Sheet layouts and formulas live there; this skill references structure only.
- **`pptx` skill** — for board/investor slide sections summarising the forecast.
- **`pdf` skill** — for final read-only board-pack exports.
- **`hmrc-tax-calendar` skill** — upstream dependency for statutory disbursement dates.
- **`bank-reconciliation` skill** — upstream dependency. If ledger isn't reconciled, the opening cash balance is wrong and every number after it is wrong.
- **Ledger data access** — Jenesys, Xero, QuickBooks, or Sage exports. CSV ageing reports at minimum.
- **AskUserQuestion** — for the pre-circulation approval gate and for disambiguating horizon / method / audience.
- **TaskCreate / TaskUpdate** — useful when the forecast engagement spans multiple days (ingest on day 1, model on day 2, review on day 3).

## When not to use this skill

- **Statutory accounts preparation** — different framework (FRS 102 / FRS 105), separate skill.
- **Corporation Tax or VAT return preparation** — use `hmrc-tax-calendar` for dates and a dedicated tax-return skill for the filings.
- **Live bank reconciliation** — upstream, handled by `bank-reconciliation`. This skill consumes a reconciled ledger.
- **Long-range strategic financial models (5+ years)** — the assumption density beyond 24 months is so high that a DCF or strategic model is a different exercise; use a dedicated valuation skill.
- **Personal cashflow / household budgeting** — this skill is tuned to UK SMBs and startups; personal finance has different conventions.
- **Real-time treasury execution** (booking FX trades, sweeping funds) — the forecast informs those decisions but doesn't execute them. See `references/treasury-integration.md` for the boundary.
