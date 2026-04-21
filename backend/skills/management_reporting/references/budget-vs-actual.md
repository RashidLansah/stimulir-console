# Budget vs actual & variance analysis

Every P&L line in the management pack gets a variance computed vs budget. Only *material* variances get flagged and commented on. The rule below is the single most important discipline in this skill — get it wrong and the pack is either noise-heavy or hiding real issues.

## Materiality threshold

Flag a variance only if **both** of these are true:

- Variance £ > **£500 absolute** (or a user-set floor — for larger businesses, £5k above £10m revenue).
- Variance % > **5% of the line**.

Written as a single rule: **flag if variance > 5% of the line OR > £500, whichever is larger.**

The point is to avoid two failure modes:

- **Small line, huge %** — a £100 line ends up 200% over for a £200 variance. Not material.
- **Big line, small %** — a £500k line is 1% over for £5k. Material in absolute terms, worth a sentence.

Below the threshold, the variance is noise. Don't colour it, don't comment on it, don't draw the eye to it.

## Computation

For each P&L line, in the current period and YTD:

```
Variance £  = Actual − Budget
Variance %  = Variance £ / abs(Budget)
```

Handle signs correctly:

- **Revenue / income lines** — positive variance (actual > budget) is favourable.
- **Cost lines** — positive variance (actual > budget) is *un*favourable.

Use "Fav" / "Adv" labels rather than just +/− to avoid reader confusion. Or put a `(F)` / `(A)` in the variance column. Don't rely on colour alone — printed packs and colour-blind readers lose the signal.

## Colour-coding convention

Apply conditional formatting in the workbook:

- **Green** — favourable variance above materiality.
- **Red** — adverse variance above materiality.
- **No colour** — variance below materiality (noise).
- **Amber** — optional, for variances near the threshold (e.g. 3-5%) on strategically important lines (revenue, burn, headcount cost).

Don't colour every cell. The point of colour is signal, not decoration.

## Variance causes — taxonomy

Every material variance has a cause. Classify before writing commentary — it forces clarity.

| Cause | Meaning | Typical lines affected |
|-------|---------|------------------------|
| **Volume** | More or fewer units / customers / deals than plan | Revenue, COGS, sales commission |
| **Price / mix** | ASP, discount, or product-mix shift vs plan | Revenue, gross margin |
| **Timing** | Expense or revenue hit a different period than planned | Marketing programmes, professional fees, one-offs |
| **Rate** | Unit cost different from plan (hosting, salary, FX) | Hosting, salaries, benefits |
| **Phasing** | Budget assumed straight-line but reality is lumpy | Marketing, events, travel |
| **Scope change** | New project, hire, or initiative not in plan | Any opex line, capex |
| **One-off** | Non-recurring event (legal, fundraise, M&A, restructuring) | G&A, legal, professional fees |
| **FX** | Currency retranslation | Revenue, foreign-currency costs |
| **Budget error** | Plan was wrong / unreasonable in hindsight | Any line — flag for reforecast |

A line can have more than one cause (e.g. revenue: volume + price). Commentary should say which dominates.

## Commentary rules

For every flagged line, write commentary per `commentary-writing.md`: cause, impact, action. Three sentences max.

Do **not** explain unflagged lines. A 3% overrun on office supplies gets zero words — it's noise, and including it tells the board you can't triage.

Group related lines in the commentary where it reads better. Example: if S&M headcount is under budget and S&M programmes are over, explain them together as a mix shift, not as two independent variances.

## YTD vs period variance

Comment on both, but prioritise the one that tells the real story:

- **In-period variance dominates** for timing-driven lines. "The £40k marketing overrun in `<PERIOD>` is the Q3 event we pulled forward from Q4. YTD is in line with plan."
- **YTD variance dominates** for run-rate lines. "Hosting costs are £15k over YTD (+12%), driven by enterprise customer onboarding in Q1 — reforecast reflects the new run-rate."

Don't repeat yourself. If in-period and YTD have the same cause, one sentence covers both.

## When to reforecast mid-year

Variance analysis triggers a reforecast when:

- Revenue variance > 10% YTD with no path back to plan.
- Total opex variance > 10% YTD, especially if driven by scope changes (unplanned hires, new initiatives).
- A structural change has occurred (major customer churn, large customer onboarded, fundraise, M&A).
- The cumulative EBITDA / burn variance pushes runway outside tolerance.

The reforecast doesn't overwrite the approved annual budget — variance is still reported against the original plan. The reforecast sits alongside, usually labelled "latest estimate" or "LE". Most companies LE twice a year; VC-backed often quarterly.

## Variance summary page

The management pack should have a one-page variance summary so readers don't read every line. Structure:

```
Favourable variances (> materiality)
  Line              £ variance    % variance    Cause
  ...

Adverse variances (> materiality)
  Line              £ variance    % variance    Cause
  ...

Net variance:  £X (F / A) vs budget, £Y (F / A) YTD
```

This is the page the board actually reads. Keep it under 10 lines each side — if it's longer, you're flagging noise.

## Common mistakes

| Mistake | Fix |
|---------|-----|
| Flagging every variance regardless of size | Apply the 5% / £500 rule strictly. Below it is noise. |
| Commentary that describes the variance without explaining it | Every flagged line needs cause / impact / action, not "S&M was £12k over". |
| Reporting only YTD or only in-period | Report both; commentary on whichever tells the story. |
| Colour-coding only on currency, not on % | Do both, or pick one — consistency matters. |
| Confusing favourable cost variance as bad | Under-spend on cost is favourable. Label F / A, not +/−. |
| Reforecasting silently | If you update the forecast, disclose it. The board compares actuals to the *original* budget. |
