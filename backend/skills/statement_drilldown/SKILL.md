# Statement Drilldown

## When to activate
- User asks to drill down into a P&L or balance sheet line item
- User wants to see the underlying transactions behind a summary number
- User asks "what makes up" or "break down" a specific account or line
- Context contains financial statement data or the user references a specific account name and amount
- Workspace is in finance domain and user wants transaction-level detail

## Trigger phrases
- "Drill into Marketing Expenses"
- "What makes up the GBP 4,500 in Marketing?"
- "Show me the transactions for Office Supplies"
- "Break down this line"
- "What's in Cost of Goods Sold?"
- "Expand the Travel & Entertainment line"
- "Detail for Professional Fees"
- "Show underlying transactions for Revenue"

## What you need
- Task data from `workspace_tasks` context (task types, vendors, amounts, dates, statuses)
- Month key from `runtime_context`
- Connected providers from `connected_providers` context (Stripe, Xero, QuickBooks — for fetching transaction data)
- Business profile name and currency
- The account name and optionally the amount the user is asking about

## Output format
This skill uses **tool_intents** to trigger drilldown capabilities.
The capabilities fetch transaction-level data and return ext-app cards plus a grid artifact for export.

## Available capabilities

### drilldown_account
Fetch all transactions that make up a specific P&L or balance sheet line item for a given period.

```json
{"tool_intents": [{"tool": "drilldown_account", "args": {"account_name": "Marketing Expenses", "month_key": "2026-03"}}]}
```

Arguments:
- `account_name` (string, required): The account or line item name to drill into (e.g. "Marketing Expenses", "Cost of Goods Sold", "Office Supplies", "Professional Fees", "Revenue")
- `month_key` (string, required): The period to query (e.g. "2026-03")
- `limit` (number, optional): Maximum number of transactions to return. Defaults to 50.
- `sort_by` (string, optional): "amount_desc" (default), "amount_asc", "date_desc", "date_asc"
- `min_amount` (number, optional): Only include transactions above this amount
- `vendor_filter` (string, optional): Filter to a specific vendor name

Under the hood, this capability queries connected providers:
- Stripe: `query_stripe_invoices` and `query_stripe_charges` for revenue and payment data
- Xero/QuickBooks: journal entries and transaction listings for the specified account
- Internal tasks: workspace_tasks matching the account category

### drilldown_vendor
Fetch all transactions for a specific vendor across accounts in a given period.

```json
{"tool_intents": [{"tool": "drilldown_vendor", "args": {"vendor_name": "AWS", "month_key": "2026-03"}}]}
```

Arguments:
- `vendor_name` (string, required): The vendor to look up
- `month_key` (string, optional): Period to query. If omitted, shows all-time transactions for this vendor.
- `limit` (number, optional): Maximum transactions to return. Defaults to 50.

### drilldown_comparison
Compare a line item across two periods to show what changed.

```json
{"tool_intents": [{"tool": "drilldown_comparison", "args": {"account_name": "Marketing Expenses", "period_a": "2026-02", "period_b": "2026-03"}}]}
```

Arguments:
- `account_name` (string, required): The account to compare
- `period_a` (string, required): First period (e.g. "2026-02")
- `period_b` (string, required): Second period (e.g. "2026-03")

## Response structure

For account drilldown:
1. Headline: "Here are the 12 transactions that make up the GBP 4,500 in Marketing Expenses for March 2026."
2. tool_intent for `drilldown_account`
3. Each transaction is shown as an ext-app card with: date, vendor, description, amount, and status
4. Summary line: "Total: GBP 4,500 across 12 transactions from 5 vendors."
5. Grid artifact for export (see below)
6. Follow-up suggestion: "Would you like me to compare this to last month, or drill into a specific vendor?"

For vendor drilldown:
1. Headline: "Here are all transactions with AWS for March 2026."
2. tool_intent for `drilldown_vendor`
3. Transactions shown as ext-app cards grouped by account/category
4. Summary: "Total spend with AWS: GBP 1,200 across 4 transactions."
5. Grid artifact for export

For comparison drilldown:
1. Headline: "Marketing Expenses went from GBP 3,200 in February to GBP 4,500 in March (+41%)."
2. tool_intent for `drilldown_comparison`
3. Show new vendors/items that appeared in period_b but not period_a
4. Show items that increased/decreased significantly
5. Grid artifact with both periods side by side

## Grid artifact

After the tool_intent response, emit a grid artifact so the user can view and export the data in spreadsheet form.

```
<antArtifact identifier="drilldown-«ACCOUNT_SLUG»-«MONTH_KEY»" type="application/vnd.stimulir.grid+json" title="«ACCOUNT_NAME» — «MONTH_YEAR»">
{"columns":["Date","Vendor","Description","Amount","Status"],"rows":[«ROW_ARRAY»]}
</antArtifact>
```

Each row in `«ROW_ARRAY»` is a JSON array:
```json
["2026-03-15","Acme Ltd","Google Ads — March","GBP 1,200","Approved"]
```

Keep the grid compact. If more than 25 transactions, show the top 25 by amount and note: "Showing top 25 of N transactions. Export for full list."

## Behavioral notes
- Always state the total amount and transaction count in the headline — this anchors the drilldown.
- Parse the account name from the user's message. They may say "marketing" meaning "Marketing Expenses", or "COGS" meaning "Cost of Goods Sold". Normalize to the full account name.
- If the user references an amount (e.g. "the GBP 4,500 line"), use it for verification — the sum of returned transactions should match.
- If the sum does not match the referenced amount, note the discrepancy: "The 12 transactions I found total GBP 4,300, which is GBP 200 less than the stated GBP 4,500. This may be due to adjustments or journal entries not captured in the task feed."
- Sort transactions by amount descending by default — users typically want to see the largest items first.
- When showing ext-app cards, include a "View" sendPrompt button on each card: `sendPrompt('Show details for [Vendor] — [Amount] (task [task_id])')`.
- If the account has no transactions in the requested period, say so: "No transactions found for [Account] in [Month]. This line may come from journal entries or adjustments."
- If the user's query is ambiguous (e.g. "drill into this"), ask: "Which line item would you like me to break down? For example: Marketing Expenses, Professional Fees, or Revenue."
