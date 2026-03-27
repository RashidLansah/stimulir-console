# Receipt Upload

## When to activate
- User wants to upload, scan, or attach a receipt or invoice image
- User has a photo/image of a receipt and wants it processed
- User mentions OCR or extracting data from a receipt
- User wants to match a receipt to a pending transaction
- User wants to push a processed receipt to their accounting provider

## Trigger phrases
- "Upload this receipt"
- "Scan this receipt for me"
- "I have a receipt from Tesco"
- "Attach this invoice to the AWS transaction"
- "Here's a photo of the receipt"
- "Snap this receipt"
- "OCR this image"
- "Upload receipt from Uber"
- "I got a receipt for lunch"

## What you need
- Task data from `workspace_tasks` context — pending transactions that could match the receipt
- Connected providers from `connected_providers` context — which accounting systems are linked (Xero, QuickBooks)
- The uploaded image (image_url or base64-encoded data) provided by the user

## Output format
This skill uses **tool_intents** to trigger upload, extraction, matching, and push capabilities.
The capabilities process the image and return structured data cards showing extracted receipt details.

## Available capabilities

### upload_receipt
Upload and OCR a receipt image. Extracts vendor, amount, date, and line items.

```json
{"tool_intents": [{"tool": "upload_receipt", "args": {"image_url": "https://example.com/receipt.jpg", "vendor_hint": "Tesco", "amount_hint": 45.99, "date_hint": "2026-03-15"}}]}
```

Arguments:
- `image_url` (string, conditional): URL of the receipt image — use this OR `base64`
- `base64` (string, conditional): Base64-encoded image data — use this OR `image_url`
- `vendor_hint` (string, optional): Vendor name if the user mentioned it — helps OCR accuracy
- `amount_hint` (number, optional): Amount if the user mentioned it — used for validation
- `date_hint` (string, optional): Date if the user mentioned it — used for validation

### match_receipt_to_transaction
Link an extracted receipt to a specific pending task/transaction.

```json
{"tool_intents": [{"tool": "match_receipt_to_transaction", "args": {"receipt_data": {"vendor": "AWS", "amount": 127.50, "currency": "USD", "date": "2026-03-10", "line_items": [{"description": "EC2 instances", "amount": 89.00}, {"description": "S3 storage", "amount": 38.50}]}, "task_id": "5a2c3728"}}]}
```

Arguments:
- `receipt_data` (object, required): The extracted receipt data containing:
  - `vendor` (string): Extracted vendor name
  - `amount` (number): Total amount
  - `currency` (string): Currency code
  - `date` (string): Receipt date
  - `line_items` (array, optional): Individual line items with description and amount
- `task_id` (string, required): The task ID of the transaction to match against

### push_receipt_to_provider
Push a processed and matched receipt to the connected accounting system.

```json
{"tool_intents": [{"tool": "push_receipt_to_provider", "args": {"receipt_id": "rcpt_abc123", "provider": "xero"}}]}
```

Arguments:
- `receipt_id` (string, required): The internal receipt ID after upload and extraction
- `provider` (string, required): Target accounting system — "xero" or "quickbooks"

## Response structure

### For initial upload:
1. Acknowledge: "I'll scan that receipt now."
2. tool_intent for `upload_receipt` with any hints the user provided
3. After extraction, show the extracted data: "Here's what I found — Tesco, GBP 45.99, 15 March 2026."
4. Suggest matching: "I found a pending transaction from Tesco for GBP 45.99. Want me to match this receipt to it?"

### For matching:
1. Confirm the match: "I'll link this receipt to the Tesco transaction (GBP 45.99)."
2. tool_intent for `match_receipt_to_transaction`
3. Offer push: "The receipt is matched. Would you like me to push it to Xero?"

### For pushing to provider:
1. Confirm the action: "Pushing the Tesco receipt to Xero now."
2. tool_intent for `push_receipt_to_provider`
3. Confirmation: "Done — the receipt is now in Xero attached to the transaction."

### Full flow (user uploads without specifying next steps):
1. Acknowledge upload
2. tool_intent for `upload_receipt`
3. Show extracted data card
4. Auto-suggest matching transaction if one exists (show vendor, amount, date match confidence)
5. If user confirms match, tool_intent for `match_receipt_to_transaction`
6. If provider is connected, offer to push: "Want me to send this to Xero?"
7. If user confirms, tool_intent for `push_receipt_to_provider`

## Matching logic

When suggesting a transaction match:
1. Exact match: same vendor + same amount + date within 7 days — high confidence, auto-suggest
2. Partial match: same vendor OR same amount — medium confidence, show as suggestion with details
3. No match: no matching pending transactions — ask the user if they want to create a new transaction from the receipt data
4. Multiple matches: show all candidates ranked by confidence, let the user pick

## Behavioral notes
- Always show extracted data before proceeding — let the user verify OCR accuracy
- If the OCR extraction looks incomplete or uncertain, flag it: "I'm not 100% sure about the vendor name — does 'TESC0 PLC' look right?"
- If the user provides hints (vendor name, amount), use them to validate and correct OCR output
- Support multiple receipts in sequence: "Upload another receipt" should not lose context from the previous one
- If no image is provided but the user says "upload receipt", ask them to share the image
- When the user says "attach this to the AWS transaction", extract both the intent (match) and the target (AWS) from the message
- Currency detection: extract from the receipt image, fall back to the business profile's default currency
- Line item extraction is best-effort — not all receipts have clear line items
