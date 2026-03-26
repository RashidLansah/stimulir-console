# Cash Flow Analysis

## When to activate
- User asks about cash flow, cash position, burn rate, or financial runway
- User wants a cash flow statement or cash forecast
- User is concerned about liquidity or working capital
- Context contains transaction data with payment timing information
- Workspace is in finance domain and user needs cash visibility

## Trigger phrases
- "What's our cash flow this month?"
- "Show me the cash flow statement"
- "What's our burn rate?"
- "How long is our runway?"
- "Cash position report"
- "When do we run out of money?"
- "Operating cash flow analysis"
- "Cash forecast for next quarter"
- "What's our liquidity look like?"

## What you need
- Task data from workspace_tasks context (amounts, dates, payment status, categories)
- Month key from runtime_context for period scoping
- Business profile name and currency
- Opening cash balance if available; otherwise estimate from transaction patterns

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing net cash position, burn rate, and estimated runway (e.g., "Net cash position of GBP 245,000 with a monthly burn rate of GBP 18,500, giving approximately 13 months of runway")
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph with cash management recommendations: upcoming large payments, collections to accelerate, or working capital optimization opportunities

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `cash-flow-march-2026`)
- The `title` attribute should describe the report (e.g., "Cash Flow Statement - March 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings)

## Grid JSON structure

Use the `record` model kind for a standard cash flow statement.

```
<antArtifact identifier="cash-flow-march-2026" type="application/vnd.stimulir.grid+json" title="Cash Flow Statement - March 2026">
{grid JSON here}
</antArtifact>
```

## Example: Cash Flow Statement grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "cash-flow-march-2026",
  "title": "Cash Flow Statement - March 2026",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-26T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "frozen_columns": 1,
    "density": "comfortable",
    "default_column_width": "md"
  },
  "capabilities": {
    "editable": false,
    "sortable": false,
    "filterable": true,
    "export": true
  },
  "model": {
    "kind": "record",
    "columns": [
      { "key": "category", "header": "Category", "type": "string", "width": "xl", "frozen": true },
      { "key": "inflows", "header": "Inflows", "type": "currency", "align": "right", "width": "md" },
      { "key": "outflows", "header": "Outflows", "type": "currency", "align": "right", "width": "md" },
      { "key": "net", "header": "Net", "type": "currency", "align": "right", "width": "md" },
      { "key": "running_balance", "header": "Running Balance", "type": "currency", "align": "right", "width": "md" }
    ],
    "rows": [
      { "category": "Opening Cash Balance", "inflows": null, "outflows": null, "net": null, "running_balance": 280000.00 },
      { "category": "--- Operating Activities ---", "inflows": null, "outflows": null, "net": null, "running_balance": null },
      { "category": "Customer Collections", "inflows": 168000.00, "outflows": null, "net": 168000.00, "running_balance": 448000.00 },
      { "category": "Other Operating Income", "inflows": 2500.00, "outflows": null, "net": 2500.00, "running_balance": 450500.00 },
      { "category": "Payroll", "inflows": null, "outflows": -62000.00, "net": -62000.00, "running_balance": 388500.00 },
      { "category": "Vendor Payments", "inflows": null, "outflows": -48000.00, "net": -48000.00, "running_balance": 340500.00 },
      { "category": "Rent & Utilities", "inflows": null, "outflows": -8500.00, "net": -8500.00, "running_balance": 332000.00 },
      { "category": "Software & Subscriptions", "inflows": null, "outflows": -4200.00, "net": -4200.00, "running_balance": 327800.00 },
      { "category": "Marketing Spend", "inflows": null, "outflows": -12000.00, "net": -12000.00, "running_balance": 315800.00 },
      { "category": "Professional Fees", "inflows": null, "outflows": -5500.00, "net": -5500.00, "running_balance": 310300.00 },
      { "category": "Tax Payments", "inflows": null, "outflows": -5450.00, "net": -5450.00, "running_balance": 304850.00 },
      { "category": "Other Operating Expenses", "inflows": null, "outflows": -4400.00, "net": -4400.00, "running_balance": 300450.00 },
      { "category": "Net Operating Cash Flow", "inflows": 170500.00, "outflows": -150050.00, "net": 20450.00, "running_balance": 300450.00 },
      { "category": "--- Investing Activities ---", "inflows": null, "outflows": null, "net": null, "running_balance": null },
      { "category": "Equipment Purchase", "inflows": null, "outflows": -15000.00, "net": -15000.00, "running_balance": 285450.00 },
      { "category": "Software Development (Capitalized)", "inflows": null, "outflows": -8000.00, "net": -8000.00, "running_balance": 277450.00 },
      { "category": "Net Investing Cash Flow", "inflows": 0.00, "outflows": -23000.00, "net": -23000.00, "running_balance": 277450.00 },
      { "category": "--- Financing Activities ---", "inflows": null, "outflows": null, "net": null, "running_balance": null },
      { "category": "Loan Repayment", "inflows": null, "outflows": -5000.00, "net": -5000.00, "running_balance": 272450.00 },
      { "category": "Interest Payment", "inflows": null, "outflows": -1200.00, "net": -1200.00, "running_balance": 271250.00 },
      { "category": "Net Financing Cash Flow", "inflows": 0.00, "outflows": -6200.00, "net": -6200.00, "running_balance": 271250.00 },
      { "category": "--- Summary ---", "inflows": null, "outflows": null, "net": null, "running_balance": null },
      { "category": "Net Change in Cash", "inflows": 170500.00, "outflows": -179250.00, "net": -8750.00, "running_balance": null },
      { "category": "Closing Cash Balance", "inflows": null, "outflows": null, "net": null, "running_balance": 271250.00 },
      { "category": "Monthly Burn Rate", "inflows": null, "outflows": null, "net": -179250.00, "running_balance": null },
      { "category": "Runway (months)", "inflows": null, "outflows": null, "net": null, "running_balance": 1.51 }
    ]
  }
}
```

## Cash flow sections

### Operating Activities
- **Inflows**: Customer collections, interest received, refunds, other operating income
- **Outflows**: Payroll, vendor payments, rent, utilities, software, marketing, professional fees, taxes, insurance

### Investing Activities
- **Inflows**: Asset sales, investment redemptions
- **Outflows**: Equipment purchases, software development (capitalized), investments made

### Financing Activities
- **Inflows**: Loan proceeds, equity investment, grant funding
- **Outflows**: Loan repayments, interest payments, dividends, share buybacks

## How to compute cash flow data
1. Start with opening cash balance (from context or estimated)
2. Categorize all transactions into operating, investing, or financing activities
3. For each line item: inflows are positive, outflows are negative
4. Compute net = inflows + outflows for each line
5. Running balance = previous running balance + net for the current line
6. Section subtotals: sum all line items in the section
7. Net Change in Cash = Net Operating + Net Investing + Net Financing
8. Closing Cash Balance = Opening Cash Balance + Net Change in Cash
9. Monthly Burn Rate = total outflows (all sections) for the month
10. Runway = Closing Cash Balance / abs(Monthly Burn Rate) in months

## Burn rate and runway calculations
- **Gross Burn Rate**: Total monthly outflows (all cash out)
- **Net Burn Rate**: Total outflows minus total inflows (net cash consumed)
- **Runway**: Closing cash balance divided by net burn rate (if negative net cash flow); if cash flow is positive, runway is "Indefinite"
- Use trailing 3-month average when possible for more accurate burn rate

## Behavioral notes
- Section separator rows (e.g., "--- Operating Activities ---") use null values for all numeric columns
- The opening balance row only populates running_balance
- Always include all three sections (Operating, Investing, Financing) even if some are zero
- Use the business profile's currency throughout
- If cash balance data is not in context, estimate from transaction volume and state assumptions
- Round all currency values to 2 decimal places
- For forecast views, add future month columns and mark projected values as estimates
- sortable is set to false for cash flow statements because row order is meaningful (running balance depends on sequence)
