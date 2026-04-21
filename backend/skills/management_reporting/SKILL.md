---
name: management-reporting
description: Produce monthly management accounts and board-ready reporting for UK SMBs and startups from a closed ledger (Jenesys / Xero / QuickBooks). Covers month-end close, management accounts (P&L, BS, cashflow, working-capital schedule), budget-vs-actual variance analysis with commentary, SaaS KPI dashboards (gross margin, CAC, LTV, LTV:CAC, payback, NRR, GRR, magic number, burn multiple, rule of 40), by-function P&Ls (S&M, R&D, G&A, COGS), rolling 12-month forecast, board pack compilation, and monthly investor updates. Trigger on "management accounts", "month-end close", "board pack", "investor update", "budget vs actual", "variance analysis", "KPI dashboard", "CAC LTV", "burn multiple", "rule of 40", "magic number", "NRR", "GRR", "rolling forecast", "departmental P&L", or phrases like "pull the numbers for the board" or "draft my investor email". Outputs via pptx, xlsx, docx skills. Do not use for statutory accounts, tax, audit, or bookkeeping.
---

# Management Reporting

## What this skill does

Turn a closed ledger into a set of management reports that a founder, FD, or board actually reads: management accounts, variance commentary, a KPI dashboard, department-level P&Ls, an updated rolling 12-month forecast, a full board pack, and a shorter monthly investor update. Outputs are produced via the `pptx`, `xlsx`, and `docx` skills depending on audience.

This skill assumes the ledger is closed for the reporting period. If it isn't, run the month-end close checklist in `references/month-end-close.md` first — the reports are only as good as the ledger behind them. Where the company keeps books on cash basis, adjustments to accrual basis are required before the numbers are reliable (see `references/management-accounts-template.md`).

## When to use which output

Match the output to the audience — don't over-produce.

- **Management accounts pack (internal)** — P&L, BS, CF, working capital schedule, variance. Monthly, shared with the leadership team. XLSX + short PDF.
- **Board pack (board + investors)** — 15-25 slides covering exec summary, financials, KPIs, customer metrics, people, cash/runway, risks, asks. Quarterly (minimum) or monthly for VC-backed. PPTX.
- **Investor update (monthly)** — shorter narrative: highlights, lowlights, MRR, burn, runway, asks. DOCX or email body.
- **KPI dashboard standalone** — operational teams, weekly cadence. XLSX.
- **Rolling 12-month forecast** — FP&A / FD, updated monthly from actuals. XLSX.

If the user says only "the board pack" or "numbers for investors", map to the appropriate artefact — don't make them list the sections.

## Inputs required

Before producing anything, confirm these are available:

- **Ledger / trial balance** for `<PERIOD>` from Jenesys, Xero, or QuickBooks — fully closed (see `month-end-close.md`).
- **Prior period comparatives** — prior month and same month last year, at minimum.
- **Budget / plan** for the current financial year, loaded against the same chart of accounts as actuals.
- **Bank reconciliation** completed — otherwise cash balances and the cashflow statement are unreliable. Depends on the `bank-reconciliation` skill.
- **Cashflow forecast** for the runway section — depends on the `cashflow-forecasting` skill for the forward view.
- **Operational data** for KPIs: ARR schedule, customer list with MRR, new/churn/expansion movements, S&M spend by period, headcount.
- **Prior board pack / investor update** — so narrative continuity is preserved (what you said you'd do last month → what happened).

If any of these are missing, pause and tell the user. Don't fabricate.

## Core workflow

Every engagement follows the same skeleton. Variations per output are covered in the per-artefact references.

1. **Confirm the period and the audience.** Which month or quarter (`<PERIOD>`), which company (`<COMPANY_NAME>`), which artefact(s), and who will receive it. Close cadence sets the deadline: SMB = 10-15 working days post month-end; VC-backed = 5-7 days; enterprise = 3-5 days. State the target and flag if the request slips it.

2. **Verify the close.** Run the checklist in `references/month-end-close.md`. If any step is outstanding (bank rec, payroll journal, accruals, VAT control, period locked), stop and fix before reporting. Cash-basis ledgers need accrual adjustments — don't skip this.

3. **Build the core financials.** P&L, balance sheet, cashflow statement, working-capital schedule using the structure in `references/management-accounts-template.md`. Use the `xlsx` skill for the workbook.

4. **Compute variance vs budget.** Apply the materiality rule: flag variances > 5% of the line **or** > £500 absolute, whichever is larger. Below that threshold is noise and gets no commentary. See `references/budget-vs-actual.md`.

5. **Write variance commentary.** For each flagged line: cause (what happened), impact (financial scale), action (what's being done). Three sentences max per line. See `references/commentary-writing.md`.

6. **Refresh the KPI dashboard.** Recalculate every KPI against the new-period data — don't roll forward last month's numbers. Formulas and benchmarks in `references/kpi-definitions.md`.

7. **Build departmental P&Ls.** Allocate shared costs per the chosen basis (people, revenue, or usage) and stack by function: S&M, R&D, G&A, COGS. See `references/departmental-pl.md`.

8. **Update the rolling 12-month forecast.** Replace the oldest forecast month with the new actual, extend by one month, reforecast the next 3 months on latest run-rate. Don't touch the approved annual budget — forecasts sit alongside it.

9. **Compile the audience-specific artefact(s).** Board pack via `pptx` skill (structure in `references/board-pack-structure.md`). Investor update via `docx` skill (structure in `references/investor-update.md`). Dashboards and financial workbooks via `xlsx` skill.

10. **Approval gate before distribution.** Show the audience list and the artefact summary. Require explicit confirmation before sending. Then distribute securely — board portal, dataroom, or Google Drive share with restricted access. Never email a board pack to a personal address without the user's approval.

## Cross-cutting principles (read before every engagement)

### Close before you report

Management reports built on an un-closed ledger are worse than no reports — they embed errors that compound downstream (variance against wrong actuals, KPIs against wrong revenue, forecasts against wrong run-rate). The checklist in `references/month-end-close.md` is non-negotiable: bank rec done, supplier bills posted, sales invoices posted, payroll journal, accruals & prepayments, depreciation, VAT control reconciled, trial balance reviewed, period locked.

If the company keeps books on cash basis, post accrual adjustments before running reports. Cash-basis management accounts miss timing (unbilled revenue, unpaid accruals, prepayments) and make variance analysis meaningless.

### Materiality — 5% or £500, whichever is larger

The single most common mistake in variance commentary is explaining noise. A £180 overspend on office supplies is not a board-level variance, even if it's 50% over line. Apply the rule: flag > 5% of the line **or** > £500 absolute, whichever is larger. Below that threshold, the line gets no commentary — leave it uncoloured. Above that threshold, write cause / impact / action.

For larger companies the absolute floor scales (e.g. £5k for >£10m revenue). Confirm the threshold with the user upfront if unsure.

### KPI benchmarks — use only what's well-established

Use these well-known benchmarks and no others:

- **Rule of 40** (SaaS): revenue growth % + EBITDA margin % ≥ 40%.
- **Burn multiple** (Klinger): net burn / net new ARR. < 1 = great, 1–2 = good, 2–3 = suspect, > 3 = struggling.
- **Magic number** (Mamoon Hamid): (current-Q ARR − prior-Q ARR) × 4 / prior-Q S&M spend. > 1 = spend more, < 0.5 = rethink GTM.
- **LTV:CAC ≥ 3** and **CAC payback < 12 months** — common SaaS targets.
- **NRR > 100%** means expansion beats churn. **NRR ≥ 110%** is excellent.
- **GRR** caps at 100%; anything below shows churn + contraction severity.

Don't invent benchmarks for a specific sector or stage unless the user provides them. Formulas and definitions in `references/kpi-definitions.md`.

### Commentary format — cause, impact, action

Three sentences maximum per flagged line. Cause (what drove the variance), impact (financial scale in £ and %), action (what's being done about it or when it reverses). No hedging, no passive voice, no padding. Full pattern and examples in `references/commentary-writing.md`.

### Honesty in board packs

Board packs that bury bad news lose investor trust faster than bad news itself. If burn is up, say burn is up and why. If a customer churned, name the revenue impact. If a KPI missed target, state the miss and the plan. The pack should have specific asks — intros, hiring help, pricing feedback, strategic advice — not just "thanks for your support".

This is a tone rule, not a format rule. It applies equally to the board pack, investor update, and commentary.

### Approval gate before distribution

Before sending a board pack or investor update, use `AskUserQuestion` to confirm. Show the audience list (names or roles), the artefact(s), and the distribution channel. The user needs to explicitly say yes. Management reports are durable — once sent, they're in dataroom history and can be cited back to the founder for years. Treat distribution with the same care as a public filing.

### Investor update cadence

Monthly minimum for VC-backed companies. Quarterly is acceptable for angel / family-office-only cap tables. Missing months are worse than short updates — investors extrapolate silence into concern. If the user asks to skip a month, push back once.

## Per-artefact instructions

For the detailed structure of a specific output, read the relevant reference file:

- Month-end close checklist: `references/month-end-close.md`
- Management accounts (P&L, BS, CF, working capital): `references/management-accounts-template.md`
- Budget vs actual & variance: `references/budget-vs-actual.md`
- KPI definitions & benchmarks: `references/kpi-definitions.md`
- Department / function P&Ls: `references/departmental-pl.md`
- Board pack structure: `references/board-pack-structure.md`
- Investor update: `references/investor-update.md`
- Variance commentary writing style: `references/commentary-writing.md`
- Producing the board pack via pptx skill: `references/pptx-output.md`
- Producing the financial workbook via xlsx skill: `references/xlsx-output.md`

Read only the references relevant to the current request — SKILL.md plus two or three references is enough for most engagements.

## Dependent skills

- **`bank-reconciliation`** — required for ledger integrity before reporting. Cash balances, receivables, and payables aren't trustable without a completed bank rec.
- **`cashflow-forecasting`** — required for the runway and rolling-forecast sections of the board pack.
- **`xlsx`** — for the financials workbook, KPI dashboard, and underlying schedules.
- **`pptx`** — for the board pack deck.
- **`docx`** — for the investor update narrative.

If any of these are missing, surface it before starting — don't improvise a substitute.

## Tools expected

- **xlsx, pptx, docx skills** — for the actual artefact production.
- **AskUserQuestion** — for the pre-distribution confirmation gate, and to disambiguate period, audience, or threshold.
- **TaskCreate/TaskUpdate** — useful when producing multiple artefacts (e.g. full month-end pack = close checklist + management accounts + KPI dashboard + board pack + investor update).
- **Ledger access** — Jenesys / Xero / QuickBooks. Either via an API connector or by the user exporting a trial balance and supporting schedules.

## When not to use this skill

- **Statutory year-end accounts** — different framework (FRS 102 / FRS 105 for UK SMBs), statutory formats, requires an accountant and an audit (where applicable). Management accounts are a derivative, not a replacement.
- **Tax computations** — Corporation Tax, VAT returns, PAYE. Use a tax-specific skill or an accountant.
- **Audit packs** — auditors need specific lead schedules, walkthroughs, and evidence. Out of scope.
- **Transactional bookkeeping** — posting invoices, reconciling suppliers, payroll runs. That's the ledger's job and happens upstream.
- **One-off deep-dive analysis** (e.g. pricing study, M&A diligence pack) — these aren't monthly management reports; treat them as bespoke FP&A.
- **Public-company reporting** (listed-company earnings, IFRS filings) — different regime entirely.
