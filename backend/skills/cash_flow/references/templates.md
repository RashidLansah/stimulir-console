# Templates and workbook structure

Every cashflow forecast produced by this skill is delivered as an XLSX workbook. The workbook is built using the `xlsx` skill — see that skill for implementation mechanics (cell formulas, formatting, charts, protection). This reference defines the expected **structure, naming, and conventions** so forecasts from different engagements are recognisable and comparable.

## File naming convention

`cashflow_v<major>.<minor>_<YYYY-MM-DD>_<audience>.xlsx`

Examples:
- `cashflow_v1.0_2026-04-21_internal.xlsx` — first internal draft.
- `cashflow_v1.1_2026-04-23_internal.xlsx` — minor revision, still internal.
- `cashflow_v2.0_2026-04-28_board.xlsx` — major revision, circulated to board.
- `cashflow_v2.0_2026-04-28_investor.xlsx` — same model, different audience cut.

Rules:
- Major version bump for any assumption change. Minor bump for bug fixes, formatting, narrative changes that don't move numbers.
- Date is the date the file is frozen for circulation, not the date of creation.
- Audience tag makes it unambiguous which version goes where. Options: `internal`, `board`, `investor`, `lender`, `auditor`.

## Sheet structure

Standard sheet order (left to right in the workbook):

| # | Sheet name | Purpose | Protected? |
|---|-----------|---------|------------|
| 1 | `Cover` | Title, version, date, audience, approval | Yes |
| 2 | `Summary` | Headline metrics, runway, charts | Yes |
| 3 | `Commentary` | Written narrative | Yes |
| 4 | `Assumptions` | All driver inputs | No (editable in drafts; yes when locked) |
| 5 | `Scenario Switcher` | Single-cell scenario selector | No |
| 6 | `P&L` | 12-24 month P&L forecast (indirect method input) | Yes (formula-driven) |
| 7 | `BS Roll` | Balance sheet roll-forward | Yes |
| 8 | `CF Monthly` | Monthly cashflow (indirect method) | Yes |
| 9 | `CF 13w` | 13-week direct cashflow | Yes |
| 10 | `Scenarios` | Scenario comparison table | Yes |
| 11 | `Sensitivities` | Single-variable shocks + tornado data | Yes |
| 12 | `Runway` | Runway calculation with full derivation | Yes |
| 13 | `AR Detail` | AR ageing by customer, probability-weighted | Yes |
| 14 | `AP Detail` | AP ageing by supplier, payment policy | Yes |
| 15 | `Working Capital` | DSO / DPO / DIO calculations and forecast | Yes |
| 16 | `Tax Schedule` | VAT / PAYE / CT payment schedule | Yes |
| 17 | `Charts` | Chart source data (hidden or visible) | Yes |
| 18 | `Change Log` | Version history, assumption deltas | Yes |

Not every engagement needs every sheet. Minimum viable forecast: Cover, Summary, Assumptions, CF Monthly or CF 13w (depending on horizon), Runway. Add others as scope demands.

## Assumption sheet structure

The assumptions sheet is the most important sheet in the workbook. It's where every input lives, named and versioned.

Minimum layout:

```
Section              Variable                    Value      Units     Source              Notes
REVENUE
                     New customers / month       10         count     Sales plan v3       Base; upside 12, downside 7
                     ACV                         14,000     GBP       Avg signed 6m       Increased M02
                     Churn (monthly)             1.8%       %         Trailing 12m        Customer-weighted
                     Sales cycle                 60         days      CRM median
COSTS
                     Gross salary inflation      4%         % annual  Policy              Applied Jan each year
                     Marketing spend             12%        % rev     Plan                Capped at £50k/mo
                     Opex inflation (non-pay)    3%         % annual  Assumption          CPI proxy
HEADCOUNT
                     Headcount M00               18         FTE       Current
                     Hires M01-M12               6          FTE       Plan v3             2xEng, 2xSales, 1xCS, 1xOps
WORKING CAPITAL
                     DSO target                  45         days      Trailing 3m         Range 42-48
                     DPO target                  30         days      Policy              Contractual
                     DIO                         0          days      Service business
TAX
                     CT rate                     25%        %         HMRC                Main rate; threshold £50k-£250k
                     VAT rate (blended)          20%        %         Standard rated
                     Next VAT due                2026-05-07 date      hmrc-tax-calendar   Q/E Mar 2026
                     Next CT due                 2027-01-01 date      hmrc-tax-calendar   Y/E Mar 2026
FX
                     GBP/USD forecast            1.25       ratio     Spot 2026-04-21     ±10% sensitivity
                     % USD revenue               15%        %         Ledger              Hedged: no
FINANCING
                     Next raise target           500,000    GBP       Board plan          M06 close
                     Debt repayment (monthly)    3,000      GBP       Existing facility
```

Source column discipline: every driver must cite either a policy, a contract, a ledger extract, or an assumption explicitly flagged as an assumption.

## Scenario switcher

Single cell (typically `B1` on a dedicated sheet) holding one of: `"base"`, `"upside"`, `"downside"`, `"stress"`.

All drivers in the assumptions sheet have scenario-aware formulas:

```
=IF(Scenario_Switcher!$B$1="base",   base_value,
 IF(Scenario_Switcher!$B$1="upside", upside_value,
 IF(Scenario_Switcher!$B$1="downside", downside_value,
                                       stress_value)))
```

Named ranges (`base_value`, etc.) make the formulas readable. The switcher triggers a full workbook recalculation.

## Colour and formatting conventions

- **Input cells** (hardcoded assumptions): light blue fill, black text. Only place where hardcoded numbers live.
- **Formula cells**: white fill, black text. Never edit.
- **Output cells** (headline metrics): light yellow fill, bold.
- **Actuals** (closed historical periods): bold, dark grey fill.
- **Forecast**: no special fill, white background.
- **Variance columns**: light red for negative (unfavourable), light green for positive.
- **Currency format**: `£#,##0;(£#,##0);-` — negatives in parentheses, dash for zero.
- **Percentages**: `0.0%` (one decimal) for precision metrics; `0%` for disclosures.
- **Dates**: ISO format `YYYY-MM-DD` or UK format `DD-MMM-YYYY`. Consistent across the workbook.

## Chart set

Standard charts for any forecast:

1. **Cash balance over time** — line chart, one line per scenario, 12-24 month horizon.
2. **Monthly burn trend** — column chart, gross burn (red) and net burn (orange), with revenue line.
3. **Runway gauge** — horizontal bar showing runway months vs guardrail.
4. **AR ageing** — stacked bar, one column per ageing bucket.
5. **Tornado chart** — horizontal bars ranked by sensitivity impact (see `sensitivity-analysis.md`).
6. **Scenario comparison** — side-by-side column chart of closing cash under each scenario at horizon end.

Charts live on the `Charts` sheet (source data) and are referenced into `Summary` and `Commentary`.

## Protection model

Before circulating:

- `Cover`, `Summary`, `Commentary`, `Change Log` — protect structure only (users can read, copy, not edit).
- `Assumptions` — leave editable in internal drafts, protect when locked for circulation.
- All other sheets — protect structure and formulas (users can read, copy values, not edit).

Password protection is typical for externally-circulated versions. Document the password in a separate channel to the recipients.

## Change log

Last sheet in the workbook. Records every version's material changes.

```
Version  Date        Audience    Changed drivers                            Approved by
1.0      2026-04-14  internal    initial build                              user
1.1      2026-04-16  internal    ACV raised 12k → 14k (pricing review)      user
2.0      2026-04-21  board       hire plan pushed 1m (M02 → M03);           user
                                 raise target 400k → 500k (board decision)
2.1      2026-04-23  internal    sensitivity on FX -10% added                user
3.0      2026-05-15  investor    Q1 actuals in; DSO actual 48 (vs 45);      user
                                 churn revised 1.8% → 2.1% on Q1 data
```

Every major version tag (`X.0`) is a circulated version. Minor versions (`X.1`, `X.2`) are working drafts.

## PDF and PPTX exports

Produced via the `pdf` and `pptx` skills:

- **PDF export** — full workbook as read-only PDF for board packs. Typically generated from `Summary`, `Commentary`, `CF Monthly`, `Scenarios`, `Runway`, `Sensitivities`. Backup tabs excluded.
- **PPTX slide section** — 3-5 slides for a board pack's cashflow section:
  1. Headline metrics + runway number.
  2. Cash balance chart with scenarios.
  3. Variance commentary.
  4. Tornado sensitivity chart.
  5. Key risks and mitigations.

See `investor-reporting.md` for the narrative structure that fills those slides.

## Template starter kit

For a new engagement, start from a previous locked forecast of the same company if one exists — assumptions carry over, only variance drives changes. For a brand-new company with no prior forecast, build from the structure above using the `xlsx` skill.

Don't start from a generic internet template. Every UK SMB's tax calendar, payroll cadence, and working capital pattern differs enough that a generic template introduces more work to clean up than to build from the structure above.

## Common failure modes

- **Hardcoded numbers in formula cells** — violates the one-place-per-input rule. Every number traces to the assumptions sheet.
- **Multiple versions of the same assumption across sheets** — DSO appears in three tabs, each with a different number. Single source of truth on the assumptions sheet; everything else references.
- **Unprotected formulas** — a reviewer accidentally overwrites a formula and the workbook is broken for everyone downstream. Protect.
- **No change log** — next period's variance analysis is impossible because nobody remembers what the previous assumptions were.
- **Audience mismatch in file name** — a version labelled `internal` accidentally sent to the board; the label is the first line of defence against misdirected circulation.
- **Password shared in the same email as the file** — defeats the protection. Separate channels.
