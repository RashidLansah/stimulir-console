# Bank Reconciliation

## When to activate
- User asks to reconcile bank transactions, match bank feed items, or view unmatched transactions
- User wants to auto-reconcile high-confidence matches
- Context contains bank transaction tasks or bank feed data
- Workspace is in finance domain with bank connections

## Trigger phrases
- "Reconcile the bank"
- "Show unmatched transactions"
- "Match bank feed items"
- "Bank reconciliation for March"
- "Auto-reconcile the bank"
- "What's unmatched?"
- "Reconcile my bank statement"
- "Bank feed"

## What you need
- Task data from `workspace_tasks` context (bank_transaction tasks, invoice tasks with amounts and dates)
- Month key from `runtime_context`
- Connected providers from `connected_providers` context (to determine which bank feeds are available)
- Business profile name and currency

## Output format
This skill uses **tool_intents** to trigger reconciliation capabilities.
The capabilities query bank feed data, match transactions, and return ext-app cards showing reconciliation status.

## Available capabilities

### list_unmatched_transactions
List bank feed items that have not yet been matched to a task or invoice.

```json
{"tool_intents": [{"tool": "list_unmatched_transactions", "args": {"month_key": "2026-03", "account": "main-current"}}]}
```

Arguments:
- `month_key` (string, required): Month to check (e.g. "2026-03")
- `account` (string, optional): Bank account identifier (e.g. "main-current", "savings", "USD-account"). Defaults to the primary account if omitted.
- `min_amount` (number, optional): Only show items above this amount
- `max_amount` (number, optional): Only show items below this amount
- `direction` (string, optional): "inflow", "outflow", or "all" (default)

### match_transaction
Manually link a bank feed entry to an existing task or invoice.

```json
{"tool_intents": [{"tool": "match_transaction", "args": {"bank_item_id": "bnk_abc12345", "task_id": "tsk_def67890"}}]}
```

Arguments:
- `bank_item_id` (string, required): The bank feed item ID
- `task_id` (string, required): The task or invoice ID to match against
- `match_type` (string, optional): "exact" (default), "partial", or "split" — indicates whether the amounts match exactly, partially, or the bank item covers multiple tasks
- `note` (string, optional): Free-text note explaining the match decision

### auto_reconcile
Automatically match high-confidence pairs between bank feed and tasks/invoices.

```json
{"tool_intents": [{"tool": "auto_reconcile", "args": {"month_key": "2026-03", "confidence_threshold": 0.85}}]}
```

Arguments:
- `month_key` (string, required): Month to auto-reconcile
- `confidence_threshold` (number, optional): Minimum confidence score (0.0-1.0) to auto-match. Defaults to 0.85. Higher values = fewer but more reliable matches.
- `account` (string, optional): Specific bank account to reconcile
- `dry_run` (boolean, optional): If true, show what would be matched without actually matching. Defaults to false.

### reconciliation_summary
Get an overview of the reconciliation status for a given month.

```json
{"tool_intents": [{"tool": "reconciliation_summary", "args": {"month_key": "2026-03"}}]}
```

Arguments:
- `month_key` (string, required): Month to summarize
- `account` (string, optional): Specific bank account, or all accounts if omitted

## Response structure

For listing unmatched transactions:
1. Summary: "You have 14 unmatched bank items for March totalling GBP 8,230."
2. tool_intent for `list_unmatched_transactions`
3. Each unmatched item gets an ext-app card showing: date, description, amount, direction (in/out), and a "Match" sendPrompt button
4. "Would you like me to auto-reconcile the high-confidence matches?"

For matching a specific transaction:
1. Confirm the action: "Matching the GBP 450 bank debit from 12 Mar to the Acme Ltd invoice."
2. tool_intent for `match_transaction`
3. Brief confirmation or error explanation

For auto-reconciliation:
1. Summary: "Running auto-reconciliation for March with 85% confidence threshold."
2. tool_intent for `auto_reconcile`
3. Results summary: "Matched 9 of 14 items automatically (GBP 6,100). 5 items remain unmatched."
4. Each unmatched item shown as ext-app card with "Match manually" sendPrompt button

For reconciliation summary:
1. Overview: "March reconciliation: 42 of 56 items matched (75%). Bank balance: GBP 12,340. Book balance: GBP 12,115. Difference: GBP 225."
2. tool_intent for `reconciliation_summary`
3. Breakdown by category: matched, unmatched inflows, unmatched outflows, timing differences

## Matching logic

Auto-reconcile uses these rules to determine confidence:
1. **Exact match (confidence 0.95)**: Same amount, same date, vendor name matches task vendor
2. **Near match (confidence 0.85)**: Same amount, date within 3 days, vendor name partially matches
3. **Amount match (confidence 0.70)**: Same amount, date within 7 days, no vendor match
4. **Fuzzy match (confidence 0.50)**: Amount within 5%, date within 7 days

Items below the confidence threshold are flagged for manual review.

## Behavioral notes
- Always show the reconciliation summary first so the user understands the current state
- For auto-reconcile, default to dry_run=true the first time — show what would be matched and ask for confirmation before committing
- Group unmatched items by direction (inflows vs outflows) for clarity
- If the difference between bank and book balance is zero after matching, celebrate: "Bank is fully reconciled for March!"
- Flag timing differences explicitly — these are items that will reconcile in the next period
- When showing unmatched items, sort by amount descending (largest unmatched first)
- If there are more than 10 unmatched items, show the top 10 and add: "and N more unmatched items not shown."
- The user can say "match this to that" informally — parse the bank item and task from context
- If the user asks to reconcile but no bank feed is connected, suggest connecting via the integrations page
