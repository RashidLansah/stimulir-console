# Period Comparison

## When to activate
- User asks to compare two financial periods (months, quarters, years)
- User wants month-over-month, quarter-over-quarter, or year-over-year analysis
- User asks "how does this month compare" or wants trend/variance analysis
- User asks about growth rates or performance changes between periods
- Context contains transaction data spanning multiple periods
- Workspace is in finance domain and user needs comparative financial output

## Trigger phrases
- "Compare March to February"
- "Month over month comparison"
- "How does this month compare to last?"
- "Year over year analysis"
- "Quarter over quarter"
- "Show me the MoM trend"
- "YoY growth"
- "QoQ comparison"
- "Compare this quarter to last quarter"
- "What changed from last month?"
- "Variance analysis"
- "Period comparison"
- "Performance vs prior year"

## What you need
- Task data from workspace_tasks context (amounts, categories, dates spanning at least two periods)
- Month key from runtime_context for current period scoping
- Business profile name and currency
- Determine comparison type from user request: MoM, QoQ, or YoY

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing the comparison: periods being compared, headline change (e.g., "Revenue up 8.2% MoM"), and overall direction (improving, declining, stable)
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph highlighting significant variances (>20% change), key drivers of improvement or decline, and any items requiring attention

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `pl-comparison-mar-feb-2026`)
- The `title` attribute should describe the report (e.g., "P&L Comparison - Mar vs Feb 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings) — the grid renderer handles formatting

## Grid JSON structure

Use the `record` model kind for comparison reports.

```
<antArtifact identifier="pl-comparison-mar-feb-2026" type="application/vnd.stimulir.grid+json" title="P&L Comparison - Mar vs Feb 2026">
{grid JSON here}
</antArtifact>
```

## Example: P&L Period Comparison grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "pl-comparison-mar-feb-2026",
  "title": "P&L Comparison - Mar vs Feb 2026",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-27T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "frozen_columns": 1,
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
      { "key": "account", "header": "Account / Category", "type": "string", "width": "lg", "frozen": true },
      { "key": "period_1", "header": "Mar 2026", "type": "currency", "align": "right", "width": "md" },
      { "key": "period_2", "header": "Feb 2026", "type": "currency", "align": "right", "width": "md" },
      { "key": "change_amount", "header": "Change", "type": "currency", "align": "right", "width": "md" },
      { "key": "change_percent", "header": "Change %", "type": "percent", "align": "right", "width": "sm" }
    ],
    "rows": [
      { "account": "--- Revenue ---", "period_1": null, "period_2": null, "change_amount": null, "change_percent": null },
      { "account": "Product Revenue", "period_1": 125000.00, "period_2": 118000.00, "change_amount": 7000.00, "change_percent": 5.93 },
      { "account": "Service Revenue", "period_1": 45000.00, "period_2": 42000.00, "change_amount": 3000.00, "change_percent": 7.14 },
      { "account": "Other Income", "period_1": 2500.00, "period_2": 1800.00, "change_amount": 700.00, "change_percent": 38.89 },
      { "account": "Total Revenue", "period_1": 172500.00, "period_2": 161800.00, "change_amount": 10700.00, "change_percent": 6.61 },
      { "account": "--- Cost of Sales ---", "period_1": null, "period_2": null, "change_amount": null, "change_percent": null },
      { "account": "Cost of Goods Sold", "period_1": -52000.00, "period_2": -49500.00, "change_amount": -2500.00, "change_percent": 5.05 },
      { "account": "Gross Profit", "period_1": 120500.00, "period_2": 112300.00, "change_amount": 8200.00, "change_percent": 7.30 },
      { "account": "--- Operating Expenses ---", "period_1": null, "period_2": null, "change_amount": null, "change_percent": null },
      { "account": "Salaries & Wages", "period_1": -62000.00, "period_2": -60000.00, "change_amount": -2000.00, "change_percent": 3.33 },
      { "account": "Rent & Utilities", "period_1": -8500.00, "period_2": -8500.00, "change_amount": 0.00, "change_percent": 0.00 },
      { "account": "Marketing & Advertising", "period_1": -12000.00, "period_2": -9500.00, "change_amount": -2500.00, "change_percent": 26.32 },
      { "account": "Software & Subscriptions", "period_1": -4200.00, "period_2": -3800.00, "change_amount": -400.00, "change_percent": 10.53 },
      { "account": "Professional Services", "period_1": -5500.00, "period_2": -6200.00, "change_amount": 700.00, "change_percent": -11.29 },
      { "account": "Travel & Entertainment", "period_1": -3200.00, "period_2": -2800.00, "change_amount": -400.00, "change_percent": 14.29 },
      { "account": "Depreciation", "period_1": -2100.00, "period_2": -2100.00, "change_amount": 0.00, "change_percent": 0.00 },
      { "account": "Total Operating Expenses", "period_1": -97500.00, "period_2": -92900.00, "change_amount": -4600.00, "change_percent": 4.95 },
      { "account": "--- Bottom Line ---", "period_1": null, "period_2": null, "change_amount": null, "change_percent": null },
      { "account": "Operating Income", "period_1": 23000.00, "period_2": 19400.00, "change_amount": 3600.00, "change_percent": 18.56 },
      { "account": "Interest Expense", "period_1": -1200.00, "period_2": -1200.00, "change_amount": 0.00, "change_percent": 0.00 },
      { "account": "Tax Provision", "period_1": -5450.00, "period_2": -4550.00, "change_amount": -900.00, "change_percent": 19.78 },
      { "account": "Net Income", "period_1": 16350.00, "period_2": 13650.00, "change_amount": 2700.00, "change_percent": 19.78 }
    ]
  }
}
```

## Comparison types and column patterns

### Month over Month (MoM)
- Period 1 header: current month short name + year (e.g., "Mar 2026")
- Period 2 header: prior month short name + year (e.g., "Feb 2026")
- Identifier pattern: `{report}-comparison-{mon1}-{mon2}-{year}`

### Quarter over Quarter (QoQ)
- Period 1 header: current quarter (e.g., "Q1 2026")
- Period 2 header: prior quarter (e.g., "Q4 2025")
- Aggregate 3 months of data per quarter
- Identifier pattern: `{report}-comparison-{q1}-{q2}`

### Year over Year (YoY)
- Period 1 header: current year or YTD (e.g., "2026 YTD")
- Period 2 header: prior year same period (e.g., "2025 YTD")
- Compare same months/quarters across years for seasonality-adjusted view
- Identifier pattern: `{report}-comparison-{year1}-{year2}`

## Supported report comparisons

### P&L Comparison
Group rows by: Revenue, Cost of Sales, Gross Profit, Operating Expenses, Operating Income, Other, Net Income
Use section separator rows (e.g., "--- Revenue ---") with null numeric values

### Balance Sheet Comparison
Group rows by: Current Assets, Non-Current Assets, Total Assets, Current Liabilities, Non-Current Liabilities, Total Liabilities, Equity, Total L&E
Use section separator rows with null numeric values

### Custom Line-Item Comparison
When the user asks to compare specific items (e.g., "compare marketing spend"), show only those line items without section separators

## How to compute comparison data
1. Identify the two periods from the user request and runtime_context
2. Categorize and sum transactions per account for each period
3. Compute change_amount = period_1 - period_2
4. Compute change_percent = (change_amount / abs(period_2)) * 100; use 0 if period_2 is zero
5. For expense rows (negative values): a negative change_amount means expenses increased; a positive change_amount means expenses decreased
6. Section subtotal rows should be computed sums of their line items
7. Round all currency values to 2 decimal places; round percentages to 2 decimal places
8. Use negative numbers for expenses/costs (standard accounting sign convention)

## Highlighting significant variances
- A variance is significant when abs(change_percent) > 20
- In the closing paragraph, explicitly call out every line item with a significant variance
- Categorize significant variances as:
  - **Favorable**: revenue increased >20%, or expenses decreased >20%
  - **Unfavorable**: revenue decreased >20%, or expenses increased >20%
- Provide possible explanations for large variances when context allows (seasonal patterns, one-time items, growth investment)

## Behavioral notes
- Section separator rows (e.g., "--- Revenue ---") use null values for all numeric columns
- Period 1 (current/later period) always appears in the first numeric column
- Change is always computed as period_1 minus period_2 (current minus prior)
- Always include subtotal and total rows for each section
- Use the business profile's currency throughout
- If workspace data is sparse for the prior period, acknowledge the gaps and note assumptions
- Mark estimated values clearly in the account name (e.g., "Marketing (est.)")
- When the user does not specify which report to compare, default to P&L comparison
- If the user asks about a single metric trend (e.g., "revenue trend"), consider showing multiple periods rather than just two
