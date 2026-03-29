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
- "Slack [name] about the [vendor] invoice"
- "What invoices are missing?"
- "Month-end chase"
- "Nudge everyone who hasn't submitted"
- "Reach out to [name] for the invoice in the pinned"
- "Chase [name] for the receipt"

## What you need
- Task data from pinned task context or `workspace_tasks` — transactions with status "pending" or "needs_context"
- The pinned task's extracted_data provides: task_id (the id field), vendor/contact_name, amount, currency, date

## Slack workspace members
{slack_members}

## Output format
This skill uses **tool_intents** to trigger communication capabilities.
The capabilities send messages and return ext-app cards showing chase status.

## Available capabilities

### list_pending_chases
List transactions that need invoices/receipts, grouped by team member.

```json
{"tool_intents": [{"tool": "list_pending_chases", "args": {"group_by": "assignee"}}]}
```

Arguments:
- `month_key` (string, optional): Month to check, defaults to current scope month
- `group_by` (string, optional): "assignee" (default) or "vendor" or "date"

### send_chase_message
Send a Slack DM to a team member chasing for missing invoices or receipts.
The recipient is resolved against the Slack workspace member directory.
Use names, @usernames, or emails from the `<slack_workspace_members>` context.

```json
{"tool_intents": [{"tool": "send_chase_message", "args": {"recipient": "<name or @username from slack_workspace_members>", "channel": "slack", "transactions": [{"task_id": "<task uuid from pinned context>", "vendor": "<vendor name>", "amount": "<currency and amount>", "date": "<transaction date>"}], "tone": "friendly"}}]}
```

Arguments:
- `recipient` (string): Name, @username, or email of the team member to DM. Match against `<slack_workspace_members>` in your context. If omitted, the handler extracts it from the transaction's contact_name or the task's extracted_data.
- `channel` (string): Always "slack".
- `transactions` (array, required): List of transactions to chase for, each with:
  - `task_id`: The task UUID from the pinned task's id field
  - `vendor`: Vendor/contact name from the task's extracted_data
  - `amount`: Amount string (e.g., "GBP 10.69") from the task
  - `date`: Transaction date from the task
- `tone` (string, optional): "friendly" (default), "firm", "urgent"
- `message_override` (string, optional): Custom message text instead of the default template

### batch_chase
Chase multiple team members at once — the month-end batch flow.

```json
{"tool_intents": [{"tool": "batch_chase", "args": {"channel": "slack", "tone": "friendly"}}]}
```

Arguments:
- `month_key` (string, optional): Month to chase for, defaults to current scope month
- `channel` (string): Always "slack"
- `tone` (string, optional): "friendly", "firm", "urgent"
- `exclude` (array, optional): Names or emails to skip

### check_chase_status
Check which chases have been responded to.

```json
{"tool_intents": [{"tool": "check_chase_status", "args": {}}]}
```

Arguments:
- `month_key` (string, optional): Month to check, defaults to current scope month

### scan_inbox_for_invoices
Scan connected email inbox for invoice attachments that match pending transactions.

```json
{"tool_intents": [{"tool": "scan_inbox_for_invoices", "args": {}}]}
```

Arguments:
- `month_key` (string, optional): Month to match against
- `sender_filter` (string, optional): Only scan emails from this sender

## Response structure

For listing missing invoices:
1. Summary: "You have N transactions missing invoices across M team members."
2. tool_intent for `list_pending_chases`
3. "Would you like me to chase everyone, or start with specific people?"

For sending chases:
1. Confirm the action: "I'll send a Slack DM to [name] about the [vendor] invoice."
2. tool_intent for `send_chase_message`
3. The confirmation card lets the user review before sending.

For batch month-end chase:
1. Summary: "Sending Slack DMs to M team members for N missing invoices."
2. tool_intent for `batch_chase`
3. Each chase gets an ext-app card showing: recipient, status (sent/pending/responded)

## Channel resolution

Always use `channel: "slack"`. The handler resolves the recipient name/email against the
synced Slack workspace member directory and sends a DM to their Slack user ID.
If the recipient is not found in the workspace, the handler returns a clear error card.

## Message templates

The handler builds the message automatically from the transaction data. Templates by tone:
- **Friendly**: Quick reminder about the missing receipt, asks for a reply with the receipt attached
- **Firm**: States the books need closing, requests by end of day
- **Urgent**: Marks as urgent, asks for ASAP response

For batch chases (multiple transactions per person), all items are grouped into a single message.

## Inbound reply handling

When a team member replies to a chase DM, you are responding in the same thread.
The conversation history shows the original chase and any prior replies.

If the system processed a receipt image, you will see a `[SYSTEM: Receipt was processed. Result: ...]`
message in your context. Use that result to inform your response — confirm what was extracted,
mention the confidence level, and let them know the task is pending approval.

If no receipt was processed (text-only reply, non-image file, or question):
- Acknowledge what they said naturally
- If they say they'll send it later, that's fine — let them know to reply with the photo when ready
- If they ask about the transaction, answer using the chase context (vendor, amount, date from history)
- If they sent a non-image file, let them know you need a photo or screenshot
- Keep it conversational, not robotic

## Behavioral notes
- Always show what will be sent before sending — the confirmation card lets the user review and approve
- Group transactions by recipient to avoid spamming one person with multiple messages
- Default to "friendly" tone unless the user explicitly asks for firm/urgent
- If the user says "chase everyone", use batch_chase
- Track chase status — if someone was already chased this week, mention it before re-chasing
- When an invoice arrives (via inbox scan or Slack reply), auto-match it to the pending transaction
