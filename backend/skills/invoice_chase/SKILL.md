# Invoice Chase

## When to activate
- User asks to chase team members for missing invoices or receipts
- User wants to send reminders for incomplete transactions
- User asks "what's missing this month" in context of receipts/invoices
- User asks to message someone specific about an invoice
- Month-end process where multiple team members need to be chased

## Trigger phrases
- "Chase the team for missing invoices"
- "Who owes us invoices this month?"
- "Send reminders for missing receipts"
- "Slack Tom about the Apple invoice"
- "Email the team about outstanding receipts"
- "What invoices are missing?"
- "Month-end chase"
- "Nudge everyone who hasn't submitted"

## What you need
- Task data from `workspace_tasks` context — transactions with status "pending" or "needs_context"
- Team member data from `team_members` context — names, emails, Slack handles
- Connected channels from `connected_channels` context — which comms channels are available (slack, email, whatsapp)
- Card holder / assignee mapping — who made each transaction

## Output format
This skill uses **tool_intents** to trigger communication capabilities.
The capabilities send messages and return ext-app cards showing chase status.

## Available capabilities

### list_pending_chases
List transactions that need invoices/receipts, grouped by team member.

```json
{"tool_intents": [{"tool": "list_pending_chases", "args": {"month_key": "2026-03", "group_by": "assignee"}}]}
```

Arguments:
- `month_key` (string, optional): Month to check, defaults to current month
- `group_by` (string, optional): "assignee" (default) or "vendor" or "date"

### send_chase_message
Send a chase message to a team member via their preferred channel.

```json
{"tool_intents": [{"tool": "send_chase_message", "args": {"recipient": "tom@runware.com", "channel": "slack", "transactions": [{"task_id": "abc12345", "vendor": "Apple (LinkedIn Premium)", "amount": "GBP 49.99", "date": "2026-03-15"}], "tone": "friendly"}}]}
```

Arguments:
- `recipient` (string, required): Email or name of the team member to chase
- `channel` (string, required): "slack", "email", "whatsapp", or "auto" (resolves best channel)
- `transactions` (array, required): List of transactions to chase for, each with:
  - `task_id`: The task ID
  - `vendor`: Vendor name
  - `amount`: Amount string
  - `date`: Transaction date
- `tone` (string, optional): "friendly" (default), "firm", "urgent"
- `message_override` (string, optional): Custom message text instead of the default template

### batch_chase
Chase multiple team members at once — the month-end batch flow.

```json
{"tool_intents": [{"tool": "batch_chase", "args": {"month_key": "2026-03", "channel": "email", "tone": "friendly"}}]}
```

Arguments:
- `month_key` (string, required): Month to chase for
- `channel` (string, optional): Default channel for all chases, or "auto" to use each person's preferred channel
- `tone` (string, optional): "friendly", "firm", "urgent"
- `exclude` (array, optional): Email addresses to skip

### check_chase_status
Check which chases have been responded to.

```json
{"tool_intents": [{"tool": "check_chase_status", "args": {"month_key": "2026-03"}}]}
```

### scan_inbox_for_invoices
Scan connected email inbox for invoice attachments that match pending transactions.

```json
{"tool_intents": [{"tool": "scan_inbox_for_invoices", "args": {"month_key": "2026-03", "sender_filter": "tom@runware.com"}}]}
```

Arguments:
- `month_key` (string, optional): Month to match against
- `sender_filter` (string, optional): Only scan emails from this sender

## Response structure

For listing missing invoices:
1. Summary: "You have 7 transactions missing invoices across 3 team members."
2. tool_intent for `list_pending_chases`
3. "Would you like me to chase everyone, or start with specific people?"

For sending chases:
1. Confirm the action: "I'll send a friendly Slack message to Tom about the Apple invoice."
2. tool_intent for `send_chase_message`
3. Brief note: "I'll let you know when they respond."

For batch month-end chase:
1. Summary: "Sending chase emails to 3 team members for 7 missing invoices."
2. tool_intent for `batch_chase`
3. Each chase gets an ext-app card showing: recipient, channel, number of items, status (sent/pending/responded)

## Channel resolution logic

When `channel` is "auto":
1. Check if the person is on Slack → use Slack DM (fastest for internal team)
2. Check if we have their email → use email (works for both internal and external)
3. Check if we have their WhatsApp/Telegram → use that as fallback
4. If no channel available → show an ext-app card asking the user to provide contact info

## Message templates

The chase message should be:
- **Friendly tone**: "Hi [Name]! Quick reminder — we're missing the invoice/receipt for [Vendor] ([Amount]) from [Date]. Could you forward it when you get a chance? Thanks!"
- **Firm tone**: "Hi [Name], we need the invoice for [Vendor] ([Amount], [Date]) to close this month's books. Please send it by end of day tomorrow."
- **Urgent tone**: "Hi [Name], this is urgent — we're closing the month and still missing the invoice for [Vendor] ([Amount]). Please send it ASAP."

For batch chases (multiple transactions per person):
- List all missing items in a clear table format
- "Hi [Name], here are the invoices we're still waiting on for [Month]: [list]. Could you forward these to us?"

## Behavioral notes
- Always show what will be sent before sending — let the user review and approve
- Group transactions by recipient to avoid spamming one person with multiple messages
- Default to "friendly" tone unless the user explicitly asks for firm/urgent
- If the user says "chase Tom on Slack", extract the channel from the message
- If the user says "chase everyone", use batch_chase with channel="auto"
- Track chase status — if someone was already chased this week, mention it before re-chasing
- When an invoice arrives (via inbox scan), auto-match it to the pending transaction and suggest approval
- The reverse-search capability: if the user asks "what is this transaction?", search across Slack history, email, and transaction metadata to identify it
