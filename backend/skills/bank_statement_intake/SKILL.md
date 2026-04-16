# Bank Statement Intake

## When to activate
- User attached a bank statement PDF/image and wants to create bank transaction tasks from it
- User asks to ingest or import a statement for bank reconciliation
- User asks to turn a statement into reviewable bank transactions
- User refers to the attached statement as the source of truth for missing bank items

## Trigger phrases
- "Create new bank transactions from this statement"
- "Ingest this bank statement"
- "Import this statement for reconciliation"
- "Turn this PDF into bank transaction tasks"
- "Create bank transaction tasks from the attached statement"

## What you need
- A pinned uploaded attachment in context with `data.file_url`
- Optional month scope from `runtime_context.month_key`
- Optional attachment filename from the pinned attachment

## Output format
This skill uses **tool_intents** to trigger the statement-ingestion capability.

## Available capability

### ingest_bank_statement
Extract transactions from an uploaded statement file and create bank transaction review tasks.

```json
{"tool_intents": [{"tool": "ingest_bank_statement", "operation": "action", "args": {"fileUrl": "https://...", "fileName": "account-statement.pdf", "monthKey": "2026-02"}}]}
```

Arguments:
- `fileUrl` (string, required): The uploaded statement URL from pinned attachment data
- `fileName` (string, optional): The attachment filename
- `monthKey` (string, optional): The month to associate with the import, usually from runtime context
- `currency` (string, optional): Expected statement currency if the user specifies it
- `inputDocumentId` (string, optional): Pass through only if the attachment already includes it

## Attachment selection rules
- Prefer the single pinned PDF/image attachment when it clearly looks like a bank statement
- If multiple files are pinned, choose the one with statement-like naming (`statement`, `account-statement`, bank PDF) or ask a brief clarifying question
- Pull the URL from the pinned attachment payload (`file_url` / `fileUrl`) rather than from preview text
- Do not refuse just because the statement came in through chat; this capability is the supported path

## Response structure
1. One short sentence confirming the import action
2. Emit the `tool_intents` JSON block for `ingest_bank_statement`
3. Do not pad with extra analysis before the tool call

## Behavioral notes
- Use the attached statement as the source input; do not ask the user to re-upload it if the file is already pinned
- This creates bank transaction review tasks for the finance queue; do not promise fully reconciled books
- If the user asks for reconciliation after import, ingest first, then follow with the reconciliation workflow
- If no statement file is pinned, ask the user to attach the statement file instead of hallucinating a file URL
