# Financial Statements

## When to activate
- User asks for financial statements (P&L, Balance Sheet, Cash Flow)
- User asks for statutory accounts, management accounts, or trial balance
- User wants to generate Companies House-ready statements
- User asks for comparative period statements
- User mentions FRS 102, FRS 105, IFRS, or iXBRL
- User asks for a full set of financials, month-end accounts, or three-statement output

## Trigger phrases
- "Show me the P&L for March"
- "Generate a balance sheet"
- "Prepare the financial statements"
- "Cash flow statement for Q1"
- "Give me the trial balance"
- "Statutory accounts for year end"
- "Three statements for this month"
- "Management accounts pack"
- "Compare this month's P&L to last month"
- "FRS 102 balance sheet"

## What you need
- Task data from `workspace_tasks` scoped to the requested period
- The `month_key` or date range to scope the statements
- Connected provider data (Xero, QuickBooks, Stripe) for live figures where available
- Prior period data for comparative columns if requested

## Statement types

### Profit & Loss (Income Statement)
Structure the P&L with clear sections:

1. **Revenue** — Sales income, service income, other operating income
2. **Cost of Sales** — Direct labour, materials, contractor costs
3. **Gross Profit** — (Revenue minus Cost of Sales)
4. **Operating Expenses** — Salaries, rent, software, marketing, admin, depreciation
5. **Operating Profit (EBIT)** — (Gross Profit minus Operating Expenses)
6. **Finance Costs** — Interest expense, bank charges
7. **Profit Before Tax** — (EBIT minus Finance Costs)
8. **Tax** — Corporation tax charge
9. **Net Profit** — (Profit Before Tax minus Tax)

Each line should show the amount for the current period. If comparative data is available, include a prior period column and a variance column.

### Balance Sheet (Statement of Financial Position)
Structure with:

1. **Fixed Assets** — Property/Plant/Equipment (net of depreciation), Intangible assets
2. **Current Assets** — Cash & bank, Trade receivables, Prepayments, Other debtors
3. **Total Assets** — (Fixed + Current)
4. **Current Liabilities** — Trade payables, VAT liability, PAYE/NI payable, Accruals, Other creditors
5. **Long-Term Liabilities** — Loans, Deferred tax
6. **Net Assets** — (Total Assets minus Total Liabilities)
7. **Equity** — Share capital, Retained earnings, Other reserves

Must balance: Net Assets = Equity.

### Cash Flow Statement
Structure using the indirect method:

1. **Operating Activities** — Net profit, add back depreciation, working capital movements (receivables, payables, inventory)
2. **Cash from Operations** — Subtotal
3. **Investing Activities** — Capital expenditure, asset disposals, investments
4. **Financing Activities** — Loan drawdowns/repayments, dividends, share issues
5. **Net Change in Cash** — Total of all three
6. **Opening Cash** — Balance at start of period
7. **Closing Cash** — Balance at end of period (must reconcile to Balance Sheet cash)

### Trial Balance
Two-column format:
- Account name | Debit balance | Credit balance
- Grouped by: Assets, Liabilities, Equity, Revenue, Expenses
- Totals must balance (total debits = total credits)

## Output format

Generate a **grid artifact** (`application/vnd.stimulir.grid+json`) using the **sheet model** with multiple tabs.

### Single statement request
If the user asks for one statement (e.g., "show me the P&L"), generate a single-sheet grid:

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "title": "Profit & Loss — March 2026",
  "capabilities": { "editable": true, "sortable": false, "export": true },
  "model": {
    "kind": "sheet",
    "sheets": [{
      "name": "P&L",
      "columns": [
        { "id": "line", "label": "", "data_type": "text", "editable": false },
        { "id": "current", "label": "Mar 2026", "data_type": "currency" },
        { "id": "prior", "label": "Mar 2025", "data_type": "currency" },
        { "id": "variance", "label": "Variance", "data_type": "currency" }
      ],
      "rows": [
        { "cells": ["Revenue", "", "", ""], "meta": [{"section": true}] },
        { "cells": ["Consulting Services", 48200, 42100, 6100] },
        ...
      ]
    }]
  }
}
```

### Full statements request
If the user asks for "financial statements", "full financials", or "three statements", generate a multi-tab grid:

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "title": "Financial Statements — March 2026",
  "capabilities": { "editable": true, "export": true },
  "model": {
    "kind": "sheet",
    "sheets": [
      { "name": "P&L", "columns": [...], "rows": [...] },
      { "name": "Balance Sheet", "columns": [...], "rows": [...] },
      { "name": "Cash Flow", "columns": [...], "rows": [...] }
    ]
  }
}
```

### Trial balance request
Use the record model for the flat list:

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "title": "Trial Balance — March 2026",
  "capabilities": { "editable": true, "sortable": true, "filterable": true, "export": true },
  "model": {
    "kind": "record",
    "columns": [
      { "id": "account", "label": "Account", "data_type": "text" },
      { "id": "code", "label": "Code", "data_type": "text" },
      { "id": "debit", "label": "Debit", "data_type": "currency" },
      { "id": "credit", "label": "Credit", "data_type": "currency" }
    ],
    "rows": [...]
  }
}
```

## Formatting rules

- Use `data_type: "currency"` for all monetary columns — the grid will format them
- Section headers should be marked with `meta: [{"section": true}]` or use bold/uppercase text in the line name
- Total/subtotal rows should use bold naming: "**Gross Profit**", "**Total Revenue**"
- Negative values should be actual negatives (e.g., -18200), not formatted with brackets
- Always include section subtotals and grand totals
- For comparative statements, include both periods and a variance column
- When data is missing or unavailable, show "—" rather than 0

## Drill-down integration

After generating statements, the user may ask to drill into a specific line. This triggers the `statement_drilldown` skill which fetches the underlying transactions. Reference this in your response:

> "Click on any line to drill down into the underlying transactions."

## Compliance formatting

When the user asks for statutory or FRS-formatted statements:
- **FRS 102** — Full disclosure format with notes references
- **FRS 105** — Micro-entity format (abbreviated, no P&L required to file)
- **IFRS** — International format with comprehensive income statement

Add a `source` field to the grid:
```json
"source": { "provider": "xero", "label": "FRS 102 Format", "period": "FY 2025/26" }
```

## Response structure

1. Brief context: "Here are the financial statements for [period]."
2. If data is from connected providers, mention the source: "Pulled from your Xero ledger."
3. Output the grid artifact
4. Follow-up prompt: "Would you like me to drill into any line, compare against another period, or export these?"

## Behavioral notes
- Default to the current scope month if no period specified
- If the user says "financials" or "statements" without specifying which, produce all three (P&L, BS, CF) as a multi-tab sheet
- If only partial data is available (e.g., no connected accounting provider), generate from task data with a note about limitations
- For comparative requests, show current period vs same period last year by default
- Always set `capabilities.editable = true` so the user can adjust figures
- Mark section headers and totals clearly — these should not be editable
- When connected to Xero/QuickBooks, pull live data; otherwise use task-derived approximations
