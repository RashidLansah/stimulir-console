# Financial Reporting

## When to activate
- User asks for financial statements: P&L, income statement, balance sheet, trial balance
- User requests monthly, quarterly, or annual financial reports
- Context contains transaction data with categories, amounts, and dates
- Workspace is in finance domain and user needs structured financial output

## Trigger phrases
- "Generate a P&L for March"
- "Show me the income statement"
- "Build a balance sheet"
- "Monthly financial report"
- "Quarterly financials"
- "Trial balance for this period"
- "What do our financials look like?"
- "Revenue and expense breakdown"

## What you need
- Task data from workspace_tasks context (amounts, categories, vendors, dates)
- Month key from runtime_context for period scoping
- Business profile name and currency

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing the financial period, total revenue, total expenses, and net income/loss
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph highlighting key observations: largest revenue driver, biggest expense category, margin trends, items needing attention

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `pl-march-2026`)
- The `title` attribute should describe the report (e.g., "P&L - March 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings) — the grid renderer handles formatting

## Grid JSON structure

Use the `record` model kind for single-table reports (P&L, trial balance).

```
<antArtifact identifier="pl-march-2026" type="application/vnd.stimulir.grid+json" title="Profit & Loss - March 2026">
{grid JSON here}
</antArtifact>
```

## Example: Profit & Loss grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "pl-march-2026",
  "title": "Profit & Loss - March 2026",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-26T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "density": "comfortable",
    "default_column_width": "md"
  },
  "capabilities": {
    "editable": false,
    "sortable": true,
    "filterable": true,
    "export": true
  },
  "model": {
    "kind": "record",
    "columns": [
      { "key": "account", "header": "Account", "type": "string", "width": "lg", "frozen": true },
      { "key": "category", "header": "Category", "type": "string", "width": "md" },
      { "key": "current_month", "header": "Mar 2026", "type": "currency", "align": "right", "width": "md" },
      { "key": "prior_month", "header": "Feb 2026", "type": "currency", "align": "right", "width": "md" },
      { "key": "variance", "header": "Variance", "type": "currency", "align": "right", "width": "md" },
      { "key": "variance_pct", "header": "Var %", "type": "percent", "align": "right", "width": "sm" }
    ],
    "rows": [
      { "account": "Product Revenue", "category": "Revenue", "current_month": 125000.00, "prior_month": 118000.00, "variance": 7000.00, "variance_pct": 5.93 },
      { "account": "Service Revenue", "category": "Revenue", "current_month": 45000.00, "prior_month": 42000.00, "variance": 3000.00, "variance_pct": 7.14 },
      { "account": "Other Income", "category": "Revenue", "current_month": 2500.00, "prior_month": 1800.00, "variance": 700.00, "variance_pct": 38.89 },
      { "account": "Total Revenue", "category": "Revenue", "current_month": 172500.00, "prior_month": 161800.00, "variance": 10700.00, "variance_pct": 6.61 },
      { "account": "Cost of Goods Sold", "category": "COGS", "current_month": -52000.00, "prior_month": -49500.00, "variance": -2500.00, "variance_pct": 5.05 },
      { "account": "Gross Profit", "category": "Gross Profit", "current_month": 120500.00, "prior_month": 112300.00, "variance": 8200.00, "variance_pct": 7.30 },
      { "account": "Salaries & Wages", "category": "Operating Expenses", "current_month": -62000.00, "prior_month": -60000.00, "variance": -2000.00, "variance_pct": 3.33 },
      { "account": "Rent & Utilities", "category": "Operating Expenses", "current_month": -8500.00, "prior_month": -8500.00, "variance": 0.00, "variance_pct": 0.00 },
      { "account": "Software & Subscriptions", "category": "Operating Expenses", "current_month": -4200.00, "prior_month": -3800.00, "variance": -400.00, "variance_pct": 10.53 },
      { "account": "Marketing & Advertising", "category": "Operating Expenses", "current_month": -12000.00, "prior_month": -9500.00, "variance": -2500.00, "variance_pct": 26.32 },
      { "account": "Professional Services", "category": "Operating Expenses", "current_month": -5500.00, "prior_month": -6200.00, "variance": 700.00, "variance_pct": -11.29 },
      { "account": "Travel & Entertainment", "category": "Operating Expenses", "current_month": -3200.00, "prior_month": -2800.00, "variance": -400.00, "variance_pct": 14.29 },
      { "account": "Depreciation", "category": "Operating Expenses", "current_month": -2100.00, "prior_month": -2100.00, "variance": 0.00, "variance_pct": 0.00 },
      { "account": "Total Operating Expenses", "category": "Operating Expenses", "current_month": -97500.00, "prior_month": -92900.00, "variance": -4600.00, "variance_pct": 4.95 },
      { "account": "Operating Income (EBIT)", "category": "Operating Income", "current_month": 23000.00, "prior_month": 19400.00, "variance": 3600.00, "variance_pct": 18.56 },
      { "account": "Interest Expense", "category": "Other", "current_month": -1200.00, "prior_month": -1200.00, "variance": 0.00, "variance_pct": 0.00 },
      { "account": "Tax Provision", "category": "Other", "current_month": -5450.00, "prior_month": -4550.00, "variance": -900.00, "variance_pct": 19.78 },
      { "account": "Net Income", "category": "Net Income", "current_month": 16350.00, "prior_month": 13650.00, "variance": 2700.00, "variance_pct": 19.78 }
    ]
  }
}
```

## Report types and column patterns

### P&L / Income Statement
Columns: account, category, current_month (currency), prior_month (currency), variance (currency), variance_pct (percent)
Group rows by: Revenue, COGS, Gross Profit, Operating Expenses, Operating Income, Other, Net Income

### Balance Sheet
Columns: account, category, current_period (currency), prior_period (currency), change (currency), change_pct (percent)
Group rows by: Current Assets, Non-Current Assets, Total Assets, Current Liabilities, Non-Current Liabilities, Total Liabilities, Equity, Total Liabilities & Equity

### Trial Balance
Columns: account_code, account_name, debit (currency), credit (currency), net_balance (currency)
All accounts listed with debit/credit balances; totals must balance

## How to compute financial data
1. Categorize all transactions from workspace_tasks by account type (revenue, expense, asset, liability)
2. Sum amounts per account for the current period
3. If prior period data is available, compute variance = current - prior
4. Compute variance_pct = (variance / abs(prior)) * 100; use 0 if prior is zero
5. Use negative numbers for expenses/costs (standard accounting sign convention for P&L)
6. Subtotal rows (Gross Profit, Total Operating Expenses, Operating Income, Net Income) should be computed sums
7. Round all currency values to 2 decimal places; round percentages to 2 decimal places

## Behavioral notes
- Always include subtotal and total rows for each section
- Use the business profile's currency throughout
- If workspace data is sparse, acknowledge the gaps and fill with reasonable estimates, noting assumptions
- Mark estimate rows clearly in the account name (e.g., "Salaries & Wages (est.)")
- Period headers should use short month names (e.g., "Mar 2026", "Q1 2026")
- For quarterly reports, show 3 monthly columns plus a quarter total column
- For annual reports, show quarterly columns plus an annual total column
