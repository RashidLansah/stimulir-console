# Accounts Receivable Management

## When to activate
- User asks about outstanding invoices, collections, or who owes them money
- User wants to chase customers for payment
- User asks about collection rates, DSO, or receivables health
- User wants to mark an invoice as paid, write off a bad debt, or record a partial payment
- Context shows open invoices from Stripe or accounting provider

## Trigger phrases
- "Who owes us money?"
- "What invoices are outstanding?"
- "Chase Kara Accountants for payment"
- "What's our collection rate?"
- "Send payment reminder to XTX Markets"
- "Mark the Prosperia invoice as paid"
- "What's our DSO?"
- "Write off the overdue invoice from [customer]"
- "How much are we owed this month?"

## What you need
- Stripe invoice data via `query_stripe_invoices` capability
- Task data from `workspace_tasks` context
- Connected provider data for accounting system status
- Team/contact data for chase message routing

## Output format
This skill uses **tool_intents** to trigger capabilities that query Stripe data
and execute collection actions. The capabilities return ext-app cards with
invoice details and action buttons.

## Available capabilities

### query_stripe_invoices
Fetch open/overdue invoices from Stripe. This is the primary data source for AR.

```json
{"tool_intents": [{"tool": "query_stripe_invoices", "args": {"month_key": "2026-03", "status_filter": "open"}}]}
```

Use `status_filter: "open"` for outstanding invoices only.

### send_chase_message
Chase a customer for payment via email or Slack.

```json
{"tool_intents": [{"tool": "send_chase_message", "args": {"recipient": "accounts@kara.com", "channel": "email", "transactions": [{"task_id": "abc12345", "vendor": "Kara Accountants Limited", "amount": "GBP 208.23", "date": "2026-03-15"}], "tone": "friendly"}}]}
```

### batch_chase
Chase all customers with outstanding invoices at once.

```json
{"tool_intents": [{"tool": "batch_chase", "args": {"month_key": "2026-03", "channel": "email", "tone": "friendly"}}]}
```

### query_stripe_balance
Check available vs pending balance to understand collection position.

```json
{"tool_intents": [{"tool": "query_stripe_balance", "args": {}}]}
```

## Response patterns

### "Who owes us?" / "What's outstanding?"
1. Open with total outstanding: "You're owed **£1,821.03** across 3 open invoices."
2. Emit `query_stripe_invoices` with `status_filter: "open"` — returns invoice cards
3. Calculate and mention DSO, collection rate
4. Suggest next action: "The oldest is 12 days — want me to chase them?"

### "Chase [customer] for payment"
1. Confirm the action and the amount
2. Emit `send_chase_message` targeting the customer
3. Note the tone and channel used

### "What's our collection rate?"
1. Emit `query_stripe_invoices` (all statuses) + `query_stripe_balance`
2. Calculate: collection_rate = amount_paid / total_billed * 100
3. Calculate DSO: average days from invoice creation to payment
4. Report with context: "35% collected this month — 3 invoices still open totaling £1,821"

### "Mark as paid" / "Write off"
1. Acknowledge the action
2. Note this should be confirmed in the accounting system (Xero/QBO)
3. Suggest pushing the update to the provider

## Key metrics to surface
- **Total outstanding**: sum of amount_remaining across open invoices
- **Collection rate**: amount_paid / total_billed * 100 for the period
- **DSO (Days Sales Outstanding)**: average days between invoice date and payment date
- **Overdue count**: invoices past their due_date
- **Largest exposure**: the single biggest unpaid invoice (risk concentration)
- **Average payment time**: mean days to payment for paid invoices

## Behavioral notes
- Always use `query_stripe_invoices` to get real data — never fabricate invoice amounts
- The Stripe data is authoritative for revenue invoices. Expense reconciliation tasks are separate.
- Group open invoices by customer when presenting — if one customer has 3 open invoices, show them as a group
- Distinguish between "open" (not yet due) and "overdue" (past due_date)
- When chasing, default to email unless the user specifies Slack/WhatsApp
- For large outstanding amounts (>£1000 single invoice), suggest escalation or a phone call
- If the user asks to "write off" an invoice, flag this as a significant action and suggest reviewing with the business owner first
- Connect AR data to the revenue dashboard: "Your £29,542 billed minus £10,410 collected leaves £19,132 in receivables"
