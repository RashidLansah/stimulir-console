# Producing the financials workbook via the xlsx skill

The financials workbook is the source of truth for every number in every other artefact. Build via the `xlsx` skill. This reference covers the specifics of the management-reporting workbook; for general xlsx mechanics, the `xlsx` skill has its own instructions.

## Why xlsx

- Finance teams work in spreadsheets. The pack must be auditable and drill-downable.
- The board pack, investor update, and KPI dashboard all source from this one workbook.
- Version control is easier than re-typing numbers into slides.
- Investors asking for underlying data get this file, not a PDF.

## Workbook structure

One file per `<PERIOD>`. Named `<COMPANY_NAME>_management_accounts_<PERIOD>.xlsx`.

### Standard tab order

1. **Cover** — company name, period, preparer, reviewer, version, disclaimer.
2. **Contents** — linked list of tabs with a one-line description of each.
3. **TB** — trial balance as exported from the ledger (raw, no edits — this is the audit trail).
4. **P&L** — management P&L per `management-accounts-template.md`.
5. **BS** — balance sheet.
6. **CF** — cashflow statement.
7. **Working capital** — DSO / DPO / DIO schedule.
8. **Variance summary** — one-page favourable / adverse summary with commentary.
9. **P&L by function** — departmental P&L per `departmental-pl.md`.
10. **KPI dashboard** — KPI block per `kpi-definitions.md`.
11. **Cohorts** — customer retention cohorts (if tracked).
12. **Rolling forecast** — 12-month rolling forecast, actuals + projection.
13. **Assumptions** — key assumption log (FX rates, run-rates, hiring plan).
14. **Appendix / workings** — any schedule too detailed for the main tabs.

Not every workbook needs every tab. Drop what's not relevant, keep the numbering.

### Cover tab

- `<COMPANY_NAME>` management accounts, `<PERIOD>`.
- Prepared by, reviewed by, date.
- Version (v1.0 draft / v1.1 / v2.0 final).
- Basis of preparation (accrual / cash-adjusted), functional currency (GBP), reporting convention.
- Disclaimer: management accounts are for internal use; not audited.

## Sheet-level conventions

### Formulas, not hard-coded numbers

Every reported number on P&L / BS / CF / KPI tabs links back to the TB or to a calculation sheet. Hard-coded numbers in management accounts are how errors persist month after month.

Exception: cover / contents / assumptions / narrative text — those are typed.

### Named ranges for key inputs

Name the ranges that feed multiple tabs:

- `period_end` — `<PERIOD>` end date.
- `period_days` — days in period, for DSO etc.
- `tb_current` — the current period TB range.
- `tb_prior` — the prior period TB range.
- `budget_current` — current period budget.
- `fx_gbp_usd` — etc.

Refer to named ranges in formulas, not cell addresses.

### Formatting

- Numbers: nearest £ (or £000 / £m depending on scale). Negatives in `(1,234)`.
- Percentages: one decimal place (12.3%).
- Dates: `dd-mmm-yyyy` (UK format).
- Headers: bold, single fill colour.
- Subtotals: bold, top border.
- Key totals (revenue, GP, EBITDA): bold, double top border.
- Variance columns: conditional formatting per materiality rule — green for fav, red for adv, no fill for below-threshold.
- Freeze panes on the top row + label column of every tab with a table.

### No merged cells in data ranges

Merged cells break sorting, filtering, pivots, and any automation that reads the workbook. Headers are allowed; data ranges aren't.

## Links between tabs

- The P&L / BS / CF tabs read from the TB tab (one source, one recalc).
- The KPI dashboard reads from the P&L and from the operational data tab (ARR schedule, headcount).
- The variance summary reads from the P&L and from the budget.
- The by-function P&L reads from the TB via an allocation map.
- The rolling forecast reads actuals from the P&L and forecast from assumptions.

Draw the dependency graph once (on paper or in a notes cell) and build left-to-right along it. No circular references.

## Version control

- Save each month's workbook as a separate file. Don't overwrite.
- Copy forward from prior month — keeps formulas stable — then replace the TB and comparatives.
- Name files `<COMPANY_NAME>_management_accounts_<PERIOD>_v<N>.xlsx`.
- Final version marked `_FINAL` and locked (protected sheets, read-only share link).

## Protecting the workbook

- Lock the formula cells on the reporting tabs. Leave input cells (assumptions, budget, narrative) unlocked.
- Password is the same across months — this protects against accidental edits, not malicious ones.
- On final versions, consider saving as .xlsx AND exporting PDF for each board-facing tab, attached as an appendix to the board pack.

## Charts in the workbook

Build charts directly in the workbook (for the KPI dashboard and for data feeding the pptx board pack). Chart data should live on the same tab as the chart or on a dedicated chart-data tab.

For the board pack, import charts into pptx as native PowerPoint charts (linked to the workbook) rather than static images — the `pptx` skill handles the mechanics.

## Approval gate

The workbook is the source of truth. Before circulating:

- User reviews the cover + TL;DR.
- Flagged variances reviewed line by line.
- Commentary approved.
- Version marked final.

Only the final version goes into the board portal / dataroom.

## Common pitfalls

| Pitfall | Fix |
|---------|-----|
| Numbers don't tie across tabs | Every tab reads from one source (TB). Don't hard-code. |
| P&L summary number ≠ sum of function P&Ls | The allocation map must balance. Build a total-check row that sums the function columns and matches back to the master P&L. |
| Prior period comparatives don't match last month's workbook | Copy prior period from the *prior* workbook's final, not from the ledger — the ledger may have been re-opened and re-closed. |
| Circular references | Reorder dependencies. A proper management workbook is DAG, not circular. |
| Paste-values over a formula by accident | Locked cells + review before sending. |
| Different units across tabs (some in £, some in £k) | Pick one per tab and label the column header. |
| Formulas refer to cells in other users' copies | Avoid external links. Everything in one file. |
