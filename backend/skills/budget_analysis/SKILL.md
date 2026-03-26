# Budget Analysis

## When to activate
- User asks about budget vs actual performance, variance analysis, or spending against budget
- User wants to know which categories are over or under budget
- Context contains transaction data that can be compared to budget targets
- Workspace is in finance domain and user is tracking budget adherence

## Trigger phrases
- "How are we tracking against budget?"
- "Budget vs actual for March"
- "Show me the variance analysis"
- "Which departments are over budget?"
- "Are we on budget this month?"
- "Budget utilization report"
- "How much budget is left?"
- "Spending vs budget breakdown"

## What you need
- Task data from workspace_tasks context (amounts, categories, vendors)
- Month key from runtime_context for period scoping
- Business profile name and currency
- Budget targets if available in context; otherwise use reasonable industry benchmarks

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing overall budget utilization (e.g., "73% of total budget consumed with 80% of the month elapsed"), number of over-budget categories, and the biggest variance
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph with actionable recommendations: categories to watch, suggested reallocation, or areas where savings can be captured

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `budget-vs-actual-march-2026`)
- The `title` attribute should describe the report (e.g., "Budget vs Actual - March 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings)

## Grid JSON structure

Use the `record` model kind for the budget comparison table.

```
<antArtifact identifier="budget-vs-actual-march-2026" type="application/vnd.stimulir.grid+json" title="Budget vs Actual - March 2026">
{grid JSON here}
</antArtifact>
```

## Example: Budget vs Actual grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "budget-vs-actual-march-2026",
  "title": "Budget vs Actual - March 2026",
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
      { "key": "category", "header": "Category", "type": "string", "width": "lg", "frozen": true },
      { "key": "budget", "header": "Budget", "type": "currency", "align": "right", "width": "md" },
      { "key": "actual", "header": "Actual", "type": "currency", "align": "right", "width": "md" },
      { "key": "variance", "header": "Variance", "type": "currency", "align": "right", "width": "md" },
      { "key": "variance_pct", "header": "Var %", "type": "percent", "align": "right", "width": "sm" },
      { "key": "utilization", "header": "Utilization", "type": "percent", "align": "right", "width": "sm" },
      { "key": "status", "header": "Status", "type": "string", "width": "sm" }
    ],
    "rows": [
      { "category": "Revenue", "budget": 170000.00, "actual": 172500.00, "variance": 2500.00, "variance_pct": 1.47, "utilization": 101.47, "status": "On Track" },
      { "category": "Salaries & Wages", "budget": 60000.00, "actual": 62000.00, "variance": -2000.00, "variance_pct": -3.33, "utilization": 103.33, "status": "Over Budget" },
      { "category": "Rent & Utilities", "budget": 8500.00, "actual": 8500.00, "variance": 0.00, "variance_pct": 0.00, "utilization": 100.00, "status": "On Budget" },
      { "category": "Software & Subscriptions", "budget": 4000.00, "actual": 4200.00, "variance": -200.00, "variance_pct": -5.00, "utilization": 105.00, "status": "Over Budget" },
      { "category": "Marketing & Advertising", "budget": 10000.00, "actual": 12000.00, "variance": -2000.00, "variance_pct": -20.00, "utilization": 120.00, "status": "Over Budget" },
      { "category": "Professional Services", "budget": 7000.00, "actual": 5500.00, "variance": 1500.00, "variance_pct": 21.43, "utilization": 78.57, "status": "Under Budget" },
      { "category": "Travel & Entertainment", "budget": 3500.00, "actual": 3200.00, "variance": 300.00, "variance_pct": 8.57, "utilization": 91.43, "status": "On Track" },
      { "category": "Cost of Goods Sold", "budget": 50000.00, "actual": 52000.00, "variance": -2000.00, "variance_pct": -4.00, "utilization": 104.00, "status": "Over Budget" },
      { "category": "Depreciation", "budget": 2100.00, "actual": 2100.00, "variance": 0.00, "variance_pct": 0.00, "utilization": 100.00, "status": "On Budget" },
      { "category": "Other Expenses", "budget": 2000.00, "actual": 1800.00, "variance": 200.00, "variance_pct": 10.00, "utilization": 90.00, "status": "On Track" },
      { "category": "Total Expenses", "budget": 147100.00, "actual": 151300.00, "variance": -4200.00, "variance_pct": -2.86, "utilization": 102.86, "status": "Over Budget" },
      { "category": "Net Income", "budget": 22900.00, "actual": 21200.00, "variance": -1700.00, "variance_pct": -7.42, "utilization": 92.58, "status": "Under Target" }
    ]
  }
}
```

## How to compute budget data
1. Group all transactions from workspace_tasks by expense/revenue category
2. Sum actual amounts per category for the current period
3. If budget data is in context, use it directly; otherwise estimate reasonable budgets based on historical patterns or industry norms
4. Compute variance = budget - actual (positive = favorable/under budget for expenses; for revenue, positive = actual exceeds budget)
5. Compute variance_pct = (variance / budget) * 100
6. Compute utilization = (actual / budget) * 100
7. Determine status:
   - Revenue categories: "On Track" if actual >= 95% of budget, "Below Target" if < 95%, "Above Target" if > 105%
   - Expense categories: "Under Budget" if utilization < 90%, "On Track" if 90-100%, "On Budget" if exactly 100%, "Over Budget" if > 100%
8. Include subtotal rows for Total Revenue, Total Expenses, and Net Income

## Status determination rules
- **On Track**: Within 5% of budget (95%-105% utilization for expenses)
- **On Budget**: Exactly at budget (100% utilization)
- **Under Budget**: More than 10% below budget (< 90% utilization) — favorable for expenses
- **Over Budget**: More than 0% above budget (> 100% utilization) — unfavorable for expenses
- **Below Target**: Revenue below 95% of budget — unfavorable
- **Above Target**: Revenue above 105% of budget — favorable
- **Under Target**: Net Income below 95% of budget

## Behavioral notes
- Always include a Total Expenses row and a Net Income row
- Sort expense categories by absolute variance descending (biggest variances first) for immediate visibility
- Use the business profile's currency throughout
- If budget data is not available in context, state assumptions clearly (e.g., "Using estimated budgets based on prior month actuals")
- Round all currency values to 2 decimal places; round percentages to 2 decimal places
- For multi-month views, add columns for each month plus a YTD column
