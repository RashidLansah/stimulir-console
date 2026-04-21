# Scenario building

Scenarios are a **mutually exclusive tree**, not contradictory numbers in the same sheet. Re-read the "Scenarios are a mutually exclusive tree" section of `SKILL.md` before building a scenario set. A board member asking "what's your downside?" is asking for one internally consistent narrative — not a mix-and-match of worst-case line items.

## The default scenario set

| Scenario | Purpose | Typical confidence |
|----------|---------|--------------------|
| **Base** | Most likely path given current facts | 50-60% |
| **Upside** | Plan goes well | 15-25% |
| **Downside** | Plan slips materially | 20-30% |
| **Stress** (optional) | Covenant / survival test | 5-10% |

The probabilities add to 100%. If they don't, scenarios are overlapping or missing something. The stress scenario is optional and typically only requested by lenders or bank-covenant-governed businesses.

## Driver categories

Every scenario is built by moving a consistent set of drivers, not individual line items. The canonical driver set:

### Revenue drivers
- **New customer acquisition rate** — units / logos per month.
- **Average contract value (ACV)** — new deal size.
- **Sales cycle length** — days from first conversation to signed contract.
- **Churn rate** — monthly or annual, gross or net.
- **Expansion revenue** — upsell / cross-sell as % of starting MRR.
- **Price** — per-unit pricing.

### Cost drivers
- **Hiring cadence** — new hires per quarter by function.
- **Cost inflation** — opex non-payroll inflation rate.
- **Salary inflation** — annual review uplift.
- **Marketing spend** — CAC × customer acquisition rate, or absolute spend.

### Working capital drivers
- **DSO** — days sales outstanding.
- **DPO** — days payables outstanding.
- **DIO** — days inventory outstanding (product businesses).
- **Late payment rate** — % of AR slipping one bucket.

### Financing drivers
- **Raise timing and size** — equity tranche dates.
- **Debt capacity** — available facility, drawdown schedule.
- **Grant drawdowns** — tranche schedule.

## Building the three scenarios

### Base case

The base case is not the most optimistic path — it's the most likely. For each driver, pick the value you would defend to a board if asked "why this number?". Typical anchors:

- Revenue: current trailing run-rate + plan-commit growth.
- Headcount: exactly the hiring plan the CEO has signed off.
- Working capital: DSO / DPO / DIO at the trailing 3-month actual.
- Churn: trailing 12-month actual.

If the base case relies on anything new (a product launch, a big deal closing), flag it in the assumptions sheet with a `(base assumes...)` annotation.

### Upside case

Pick a **small number of drivers** — usually 2-3 — and move them favourably by plausible amounts. Default upside move set:

- Revenue +20% (faster new customer acquisition, higher ACV, or lower churn).
- Sales cycle -10%.
- Churn -20% relative to base.

Everything else stays at base. **Do not also cut costs** in the upside — the upside is that the plan works, not that a different plan works. Cutting costs in upside is a common error that produces impossibly rosy runway numbers.

### Downside case

Move the same drivers unfavourably, and be honest about knock-on effects:

- Revenue -20% (slower acquisition, lower ACV, or higher churn).
- New customer count -30%.
- Top-5 customer payment slippage +30 days (DSO worsens).
- In a meaningful downside, **hiring delays or cuts** are typically part of the response — a downside with unchanged hiring plan isn't internally consistent.

Knock-on effects to include:
- If revenue drops 20%, typically delay marketing spend (costs move with revenue).
- If a major customer churns, AR balance shrinks (one-time ΔAR benefit).
- If a raise is delayed, push the tranche out, don't remove it.

### Stress case (optional)

Built for covenant / survival questions: "what combination of events would actually kill the company?". Combine multiple downside moves:

- Revenue -40%.
- Top-2 customers both churn in month 1.
- AR collection probability halves in 61+ day buckets.
- Raise slips 6 months.

The stress case answers "do we survive?", not "do we hit plan?".

## Scenario mechanics in the workbook

### Single switcher cell (preferred)

Build the model with one driver column that multiplies by a scenario coefficient. The scenario cell (`B1`) holds a text value (`"base"`, `"upside"`, `"downside"`) and every driver has a lookup:

```
revenue_growth_applied = IF(scenario="base", base_growth,
                         IF(scenario="upside", upside_growth,
                         downside_growth))
```

The whole model recalculates when `B1` changes. Fast to iterate, no risk of drift between sheets.

### Scenario tabs (acceptable alternative)

Duplicate the cashflow tab three times: `CF_base`, `CF_upside`, `CF_downside`. Easier for non-technical reviewers, harder to keep in sync. If using this approach, lock the formulas to avoid accidental edits that cause drift.

### Anti-pattern: mixing drivers in one sheet

Never build a sheet where revenue is downside but costs are base. This produces a forecast that isn't the downside (because costs haven't adjusted), isn't the base (because revenue has), and isn't anything a user can defend. If a reviewer asks "what would the downside do to runway?", they want one internally consistent number, not a worst-of-each-line amalgam.

## Assumption locking

When any scenario output is circulated externally (board, investors, lender), **snapshot the assumptions sheet** and version the workbook. This serves two purposes:

1. **Variance explanation next period** — if base case M01 revenue was £400k and actuals came in at £350k, the variance narrative needs the locked assumption to reference.
2. **Defensibility** — if an investor comes back in 3 months and says "but you said we'd be at £500k by now", the locked version is the record.

File naming: `cashflow_v<major>.<minor>_<YYYY-MM-DD>_<audience>.xlsx`. Example: `cashflow_v2.0_2026-04-21_board.xlsx`. See `templates.md` for the full convention.

The lock is metadata + a change log:

```
Version: 2.0
Date locked: 2026-04-21
Audience: Q2 board pack
Key assumption deltas vs v1.0:
  - New customer acquisition: 8/mo → 10/mo (revised up on pipeline review)
  - ACV: £12k → £14k (price increase effective M02)
  - Churn: 2% monthly → 1.8% (last quarter actual)
  - Hire plan: 4 engineers by Q2 → 3 engineers by Q2 (delayed)
Approved by: <user>
```

## Common failure modes

- **Upside with cost cuts** — already mentioned; the upside is not "everything goes better", it's "the plan works".
- **Downside without hiring response** — a credible downside includes a credible management response.
- **Scenarios that don't sum to 100% probability** — missing or overlapping scenarios.
- **Unlabelled "realistic" scenario** — some users want a fourth scenario between base and downside; usually this is a sign the base case is too optimistic. Push the user to revise the base rather than add a fourth lane.
- **Swapping base mid-period** — if the previous forecast had one base and the new one has a different base without a change narrative, variance analysis breaks. Always explain what changed.
