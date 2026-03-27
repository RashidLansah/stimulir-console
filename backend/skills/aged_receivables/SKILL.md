# Aged Receivables & Payables

## When to activate
- User asks about aged receivables, AR aging, or who owes the business
- User asks about aged payables, AP aging, or what the business owes
- User wants an aging report showing overdue invoices by time bucket
- User asks about outstanding balances, past-due amounts, or collections
- Context contains invoice or bill data with amounts, due dates, and counterparties
- Workspace is in finance domain and user needs visibility into outstanding obligations

## Trigger phrases
- "Show me the aged receivables"
- "Who owes us money?"
- "AR aging report"
- "Outstanding invoices"
- "What's overdue?"
- "Aged debtors report"
- "What do we owe?"
- "AP aging report"
- "Aged payables"
- "Collections report"
- "Past due balances"
- "Aging analysis"

## What you need
- Task data from workspace_tasks context (invoice amounts, due dates, customer/vendor names, payment status)
- Month key from runtime_context for period scoping
- Business profile name and currency
- Determine direction from user request: "receivables" (who owes us) or "payables" (what we owe)

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing the total outstanding amount, number of counterparties, and the most critical aging bucket (e.g., "Total outstanding receivables of GBP 87,400 across 12 customers, with GBP 14,200 overdue beyond 90 days")
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph highlighting action items: largest overdue amounts, customers/vendors needing follow-up, and any concentration risk (single counterparty representing >30% of total)

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `ar-aging-march-2026` or `ap-aging-march-2026`)
- The `title` attribute should describe the report (e.g., "Aged Receivables - March 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings) — the grid renderer handles formatting

## Grid JSON structure

Use the `record` model kind for aging reports.

```
<antArtifact identifier="ar-aging-march-2026" type="application/vnd.stimulir.grid+json" title="Aged Receivables - March 2026">
{grid JSON here}
</antArtifact>
```

## Example: Aged Receivables grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "ar-aging-march-2026",
  "title": "Aged Receivables - March 2026",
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
      { "key": "counterparty", "header": "Customer", "type": "string", "width": "lg", "frozen": true },
      { "key": "current", "header": "Current (0-30)", "type": "currency", "align": "right", "width": "md" },
      { "key": "days_31_60", "header": "31-60 Days", "type": "currency", "align": "right", "width": "md" },
      { "key": "days_61_90", "header": "61-90 Days", "type": "currency", "align": "right", "width": "md" },
      { "key": "days_90_plus", "header": "90+ Days", "type": "currency", "align": "right", "width": "md" },
      { "key": "total", "header": "Total", "type": "currency", "align": "right", "width": "md" },
      { "key": "status", "header": "Status", "type": "string", "width": "sm" }
    ],
    "rows": [
      { "counterparty": "Acme Corp", "current": 12500.00, "days_31_60": 0.00, "days_61_90": 0.00, "days_90_plus": 0.00, "total": 12500.00, "status": "Current" },
      { "counterparty": "Bright Solutions Ltd", "current": 8200.00, "days_31_60": 4500.00, "days_61_90": 0.00, "days_90_plus": 0.00, "total": 12700.00, "status": "Overdue" },
      { "counterparty": "Cedar Consulting", "current": 0.00, "days_31_60": 6800.00, "days_61_90": 3200.00, "days_90_plus": 0.00, "total": 10000.00, "status": "Overdue" },
      { "counterparty": "Delta Industries", "current": 5600.00, "days_31_60": 0.00, "days_61_90": 0.00, "days_90_plus": 0.00, "total": 5600.00, "status": "Current" },
      { "counterparty": "Evergreen Partners", "current": 0.00, "days_31_60": 0.00, "days_61_90": 4100.00, "days_90_plus": 7800.00, "total": 11900.00, "status": "At Risk" },
      { "counterparty": "Falcon Media", "current": 9800.00, "days_31_60": 3200.00, "days_61_90": 0.00, "days_90_plus": 0.00, "total": 13000.00, "status": "Overdue" },
      { "counterparty": "Granite Tech", "current": 0.00, "days_31_60": 0.00, "days_61_90": 0.00, "days_90_plus": 6400.00, "total": 6400.00, "status": "At Risk" },
      { "counterparty": "Horizon Retail", "current": 15300.00, "days_31_60": 0.00, "days_61_90": 0.00, "days_90_plus": 0.00, "total": 15300.00, "status": "Current" },
      { "counterparty": "--- Totals ---", "current": 51400.00, "days_31_60": 14500.00, "days_61_90": 7300.00, "days_90_plus": 14200.00, "total": 87400.00, "status": "" }
    ]
  }
}
```

## Receivables vs Payables

Determine which report to produce based on the user's request:

### Aged Receivables (AR)
- Header column: "Customer"
- Counterparties: customers who owe the business
- Data source: outstanding sales invoices, unpaid customer invoices
- Status values: "Current" (all within 0-30), "Overdue" (any amount in 31-60 or 61-90), "At Risk" (any amount in 90+)

### Aged Payables (AP)
- Header column: "Vendor"
- Counterparties: vendors/suppliers the business owes
- Data source: outstanding purchase invoices, unpaid bills
- Status values: "Current" (all within 0-30), "Due Soon" (any amount in 31-60), "Overdue" (any amount in 61-90 or 90+)
- For payables, change the `counterparty` column header to "Vendor" and the identifier prefix to `ap-aging-`

If the user request is ambiguous (e.g., "aging report"), default to receivables and mention that payables are also available.

## How to compute aging data
1. Identify all outstanding (unpaid) invoices or bills from workspace_tasks
2. Calculate the age of each item: age_days = today - due_date (if past due) or 0 (if not yet due)
3. Bucket each amount by age: current (0-30 days), 31-60 days, 61-90 days, 90+ days
4. Items not yet due go into the "current" bucket
5. Group by counterparty (customer or vendor) and sum each bucket
6. Compute total = current + days_31_60 + days_61_90 + days_90_plus for each counterparty
7. Assign status based on the oldest bucket with a non-zero amount
8. Sort by total descending (largest balances first)
9. Add a totals row at the bottom summing all columns
10. Round all currency values to 2 decimal places

## Behavioral notes
- Always include a totals row as the last row, prefixed with "--- Totals ---"
- Sort rows by total amount descending by default (largest exposure first)
- Use the business profile's currency throughout
- If workspace data is sparse, acknowledge gaps and generate reasonable sample data, noting assumptions
- Mark estimated rows clearly in the counterparty name (e.g., "Acme Corp (est.)")
- The 90+ bucket is the most critical — call out any large amounts in the closing paragraph
- Concentration risk: flag if any single counterparty represents more than 30% of the total
- For receivables, suggest follow-up actions for overdue items (payment reminders, escalation)
- For payables, highlight items approaching due date and any early payment discount opportunities
