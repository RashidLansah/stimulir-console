# Management accounts template

The core financials pack: P&L, balance sheet, cashflow statement, and working-capital schedule. Produce the workbook via the `xlsx` skill (see `xlsx-output.md`). Structure below applies to most UK SMBs and startups.

Management accounts are accrual-basis. If the ledger is cash-basis, post accrual adjustments first (see `month-end-close.md`).

## Presentation conventions

- Columns: `<PERIOD>` actual | `<PERIOD>` budget | Variance £ | Variance % | Prior year `<PERIOD>` | YTD actual | YTD budget | Variance £ | Variance %.
- UK English: "£" not "GBP" in numbers; use `(1,234)` for negatives in the workbook, minus sign in prose.
- Round to the nearest £ for SMBs, nearest £000 for revenue > £10m.
- Same chart of accounts as the ledger — don't reshape the COA in the management pack.
- Every line footing ties to the TB. If it doesn't tie, don't print the report.

## P&L (income statement) — structure

Standard SaaS / services P&L. Adjust section names for non-SaaS businesses (trading, agency, product) but keep the GP / operating-costs / EBITDA / operating-profit / NPAT stack.

```
Revenue
  Subscription revenue
  Services revenue
  Other revenue
Total revenue

Cost of goods sold (COGS)
  Hosting & infrastructure
  Third-party software / APIs
  Direct staff costs (customer success, implementation)
  Payment processing fees
Total COGS

GROSS PROFIT
Gross margin %

Operating expenses
  Sales & marketing (S&M)
    Sales salaries & commissions
    Marketing programmes
    Events, travel, content
    Marketing tools
  Research & development (R&D)
    Engineering salaries
    Product & design salaries
    Dev tools & infrastructure (non-COGS)
  General & administrative (G&A)
    Exec & admin salaries
    Finance, legal, HR
    Office & occupancy
    Professional fees
    IT & software (general)
    Insurance
    Other G&A
Total operating expenses

EBITDA
EBITDA margin %

Depreciation & amortisation
EBIT

Net finance costs (interest receivable / payable)
Profit before tax (PBT)

Taxation
NET PROFIT AFTER TAX (NPAT)
```

Show each subtotal in bold. Gross margin % and EBITDA margin % should appear on the face of the P&L — not buried in a KPI tab.

### Capitalisation policy

If the company capitalises any element of R&D (rare for early-stage, common for later-stage SaaS under FRS 102), disclose the policy in a footnote. The P&L line is then R&D expensed minus capitalised; the BS line is intangibles with matching amortisation. Don't capitalise quietly — management will ignore it, the board won't.

## Balance sheet — structure

```
Non-current assets
  Tangible fixed assets (net)
  Intangible assets (net)
  Right-of-use assets (leases)
Total non-current assets

Current assets
  Inventory
  Trade receivables
  Other receivables & prepayments
  Cash & cash equivalents
Total current assets

Current liabilities
  Trade payables
  Other payables & accruals
  Deferred revenue (current portion)
  Lease liabilities (current portion)
  Tax payable (VAT, PAYE, CT)
Total current liabilities

Net current assets (working capital)

Non-current liabilities
  Deferred revenue (non-current)
  Lease liabilities (non-current)
  Loans & borrowings
Total non-current liabilities

Net assets

Equity
  Share capital
  Share premium
  Retained earnings
  Other reserves
Total equity
```

Net assets must equal total equity — print the tie-out. A balance sheet that doesn't balance is not a balance sheet.

## Cashflow statement — structure

Indirect method is standard for management accounts (derived from P&L + working-capital movements). Direct method is acceptable if the ledger produces it cleanly.

```
Operating activities
  Net profit after tax
  Add back: depreciation & amortisation
  Add back: net finance costs
  Working capital movement
    (Increase) / decrease in receivables
    (Increase) / decrease in inventory
    (Increase) / decrease in prepayments
    Increase / (decrease) in payables
    Increase / (decrease) in accruals
    Increase / (decrease) in deferred revenue
  Tax paid
Cash from operating activities

Investing activities
  Purchase of fixed assets (capex)
  Purchase / capitalised intangibles
  Disposals
Cash from investing activities

Financing activities
  Proceeds from share issues
  Proceeds from loans
  Loan repayments
  Lease principal payments
  Interest paid
Cash from financing activities

Net change in cash
Opening cash
Closing cash
```

Closing cash must agree to the reconciled bank balance on the BS. If it doesn't, the CF statement has a mechanical error — find it before reporting.

## Working-capital schedule

A one-page view of the current-asset and current-liability movement. Goes alongside the BS.

| Line | Opening | Movement | Closing | Days |
|------|---------|----------|---------|------|
| Trade receivables | £X | £Y | £Z | DSO |
| Inventory | £X | £Y | £Z | DIO |
| Trade payables | £X | £Y | £Z | DPO |
| Deferred revenue | £X | £Y | £Z | — |

Working-capital ratios:

- **DSO (days sales outstanding)** = (trade receivables / revenue) × days in period. Target varies by business, but a rising DSO without a billing-terms change means collections are slipping.
- **DPO (days payables outstanding)** = (trade payables / COGS + opex) × days in period. A rising DPO can indicate cash stress.
- **DIO (days inventory outstanding)** = (inventory / COGS) × days in period. For product businesses.

Flag any ratio that has moved > 5 days period-over-period — that's cash moving in or out of working capital for a reason.

## Prior-period and prior-year columns

Always show:

- `<PERIOD>` actual
- `<PERIOD>` budget
- Variance (£ and %) — see `budget-vs-actual.md`
- Prior-year `<PERIOD>` actual (for growth % YoY)
- YTD actual / budget / variance

For monthly packs, also consider a 13-month rolling trend tab (current month + prior 12) — useful for spotting drift that month-over-month comparisons miss.

## Sign-off and footnotes

- Page footer: `<COMPANY_NAME> | Management accounts | <PERIOD> | Prepared <DATE> | DRAFT / FINAL`.
- Prepared-by / reviewed-by initials if multiple finance people touch the pack.
- Footnote any one-offs (restructuring costs, legal settlements, fundraise costs) so readers can normalise.
- Footnote the accounting-policy basis if non-obvious (cash-to-accrual adjustments, capitalisation policy, FX rate source).

## Common mechanical errors

| Symptom | Fix |
|---------|-----|
| BS doesn't balance | Usually a missing accrual, a half-posted journal, or FX retranslation error. Work line-by-line. |
| Cash on BS ≠ closing cash on CF | Working-capital movements wrong, or an investing/financing item missed. Rebuild the CF from the two BS snapshots. |
| Gross margin moves sharply | COGS misallocation (S&M / R&D creeping into COGS or vice versa). Review the COGS accounts line-by-line. |
| Revenue line shows negative | Credit notes posted without matching invoices, or deferred-revenue release going the wrong way. |
| Retained earnings jumps | Prior-period adjustment or a reclass that should have been in the P&L. Investigate before publishing. |
