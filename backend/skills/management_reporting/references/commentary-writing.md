# Variance commentary writing style

Commentary is where management reports earn their keep. Numbers tell you *what*; commentary tells you *why* and *what's being done*. Three sentences max per flagged line. Three parts: **cause, impact, action**.

## The cause / impact / action pattern

```
[Cause]     What drove the variance — volume, price, timing, rate, scope, one-off, FX.
[Impact]    Financial scale, in £ and %, and whether it recurs.
[Action]    What's being done, by when, or when the variance naturally reverses.
```

Every flagged line follows this pattern. If you can't fill all three fields, you haven't investigated enough — go back to the ledger.

## Good examples

### Revenue favourable

> Revenue beat budget by £48k (+9%) in `<PERIOD>`, driven by two enterprise deals that slipped from Q2 closing in the first week of Q3. The Q3 target is unchanged; we've pulled forward revenue rather than added it. Pipeline review next week to assess whether Q4 needs reforecasting up or down.

**Cause** (timing from Q2). **Impact** (£48k / +9%, non-recurring). **Action** (pipeline review, potential reforecast).

### Cost adverse — scope

> S&M programmes overran by £32k (+18%) on paid acquisition spend. The test-and-learn budget for the new ICP segment was £15k/month higher than plan for two months; CAC in that segment is currently £X vs £Y target, so the spend is either under-performing or the test needs longer. Marketing is proposing a hard cap at £10k/month incremental pending the November cohort read.

**Cause** (scope change — new segment test). **Impact** (£32k / +18%, ongoing at current rate). **Action** (cap and review window).

### Cost favourable — timing

> R&D salaries are £40k under YTD (−6%), driven by hiring lag on two senior engineering roles. Both roles are now offered and start in October; the YTD underspend will reverse over Q4 and Q1. Reforecast reflects an FY underspend of £80k (not £120k annualised from YTD run-rate).

**Cause** (hiring timing). **Impact** (£40k YTD, partial reversal). **Action** (reforecast already done).

## Bad examples — what to avoid

### Description without cause

> S&M was £32k over budget. We will monitor this.

This says nothing. It describes the variance and commits to watching it. It doesn't explain what drove it or what's being done.

### Passive voice / hedging

> Increased spend was observed in the marketing category, which may relate to seasonal factors.

"Was observed", "may relate", "seasonal factors" — all hedges. Say *who* decided *what* happened and *what's next*.

### No numbers

> R&D came in light this month, mainly due to hiring timing.

Without the £ and % the reader has to go back to the table. Always name the numbers.

### Padding

> As anticipated and communicated in prior periods, and in line with our ongoing strategic focus on operational excellence, S&M saw some continued elevation in programme spend above our baseline budget expectations.

Zero information, 30 words. Delete.

## Prose vs bullets

**Bullets** — use for variance summary pages (one-line summaries, 5-10 items) and KPI dashboard commentary (one bullet per metric).

**Prose** — use for paragraph commentary on the P&L summary slide, the board-pack exec summary, and the monthly narrative. Prose forces complete sentences and discourages lazy fragments.

Avoid mixed styles within a section.

## Tone

- **Active voice** — "Marketing cut spend by £15k" not "Spend was reduced by marketing".
- **Named decisions** — "we chose to", "the exec team decided", "CRO approved" — attribute decisions.
- **Numbers in context** — always paired with a comparator (vs budget, vs prior period, vs target).
- **Honest about uncertainty** — if you don't know why a variance happened yet, say so and name the investigation deadline. "Root cause unclear; engineering to debug by <DATE>" beats a made-up explanation.
- **No corporate-speak** — "leverage", "synergies", "at this juncture", "going forward" — delete on sight.

## Continuity across months

Good commentary builds a narrative across months. Investors and boards compare this month's commentary to last month's.

- If last month you said "we expect this to reverse in Q3", this month either confirm the reversal or explain why it didn't.
- If last month you committed to an action ("cap the spend", "hire the role", "write off the bad debt"), this month report the status.
- If a variance has been flagged for three months running without action, escalate the commentary — it's not a variance any more, it's a structural issue.

Maintain an open-items log across months so this continuity isn't accidental.

## Commentary by audience

Adjust depth for the reader.

### Management pack (internal)

Most detailed. Every flagged line gets the full cause / impact / action treatment. Include root-cause analysis where useful (which customer churned, which hire slipped, which supplier raised prices).

### Board pack

Condensed. 3-5 lines per section, not per line. Name the biggest movers and aggregate the rest ("other variances are within materiality or timing-related").

### Investor update

Narrative, not line-by-line. "Burn was £Xk, up £Yk MoM driven by <cause>. Runway remains X months."

Same underlying analysis, three levels of compression. Don't do the analysis three times — do it once and compress.

## Common pitfalls

| Pitfall | Fix |
|---------|-----|
| Commentary that restates the table | Remove if it adds nothing. If the variance needs no explanation, don't flag it. |
| "TBD" or "under investigation" for multiple months | One month is acceptable. Two is a problem. Three means escalate. |
| Blaming external factors without specifics | "FX moved against us" is weak. "GBP/USD moved 4% in the period; we have $X exposed unhedged, impact £Y" is useful. |
| Listing every cost centre | Group by theme. A board doesn't care about six £1k legal variances — they care that legal is £Xk over YTD and what the driver is. |
| Commentary that contradicts the numbers | Sanity-check before sending. "S&M came in favourable" while the table shows +£20k over is an embarrassing error. |
