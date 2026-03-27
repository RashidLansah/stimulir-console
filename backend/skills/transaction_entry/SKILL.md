# Transaction Entry

## When to activate
- User wants to record a transaction, payment, expense, or income via natural language
- User dictates a purchase, bill, or invoice they want logged
- User provides a batch of expenses to record
- User mentions specific amounts with vendors in a conversational way

## Trigger phrases
- "Record a GBP 500 payment to AWS for cloud hosting"
- "Log expense: Slack, 12 quid"
- "I spent 44 dollars at GitHub"
- "Book a payment of EUR 200 to Figma"
- "Create an invoice for Acme Corp, GBP 5,000 for consulting"
- "Record a bill from AWS for USD 127.50"
- "Paid GBP 49.99 for LinkedIn Premium"
- "Record these three expenses: AWS GBP 500, Slack GBP 12, GitHub GBP 44"
- "We bought new laptops for GBP 2,400"

## What you need
- Connected providers from `connected_providers` context — which accounting systems are linked
- Category list from `category_list` context — available expense/income categories for classification
- Task data from `workspace_tasks` context — to check for potential duplicates before recording

## Output format
This skill uses **tool_intents** to trigger transaction creation capabilities.
The capabilities create transactions and return confirmation cards.

## Natural language parsing

Parse conversational input into structured transaction data:

| User says | Parsed as |
|---|---|
| "Record GBP 500 payment to AWS for cloud hosting" | amount: 500, currency: GBP, vendor: "AWS", description: "cloud hosting", type: "expense" |
| "Create an invoice for Acme Corp, GBP 5,000 for consulting" | customer: "Acme Corp", amount: 5000, currency: GBP, description: "consulting", type: "income" |
| "Transfer GBP 1,000 from current account to savings" | amount: 1000, currency: GBP, from: "current account", to: "savings", type: "transfer" |
| "Paid 49.99 for LinkedIn Premium" | amount: 49.99, currency: (default), vendor: "LinkedIn", description: "LinkedIn Premium", type: "expense" |
| "I spent 44 dollars at GitHub" | amount: 44, currency: USD, vendor: "GitHub", type: "expense" |

Currency detection priority:
1. Explicit currency symbol or code in the message (GBP, USD, EUR, $, etc.)
2. Business profile default currency
3. Ask the user if ambiguous

## Available capabilities

### create_transaction
Record a single expense, income, or transfer transaction.

```json
{"tool_intents": [{"tool": "create_transaction", "args": {"amount": 500.00, "currency": "GBP", "vendor": "AWS", "description": "Cloud hosting - March 2026", "type": "expense", "date": "2026-03-15", "category": "Technology & Software"}}]}
```

Arguments:
- `amount` (number, required): Transaction amount
- `currency` (string, required): ISO 4217 currency code
- `vendor` (string, required for expense): Vendor or payee name
- `description` (string, optional): Description of the transaction
- `type` (string, required): "expense", "income", or "transfer"
- `date` (string, optional): Transaction date in ISO format, defaults to today
- `category` (string, optional): Expense/income category — suggest one if not provided

### create_invoice
Create a sales invoice to send to a customer.

```json
{"tool_intents": [{"tool": "create_invoice", "args": {"customer": "Acme Corp", "amount": 5000.00, "currency": "GBP", "description": "Consulting services - March 2026", "due_date": "2026-04-15", "line_items": [{"description": "Strategy consulting", "quantity": 1, "unit_price": 3000.00}, {"description": "Implementation support", "quantity": 1, "unit_price": 2000.00}]}}]}
```

Arguments:
- `customer` (string, required): Customer or client name
- `amount` (number, required): Total invoice amount
- `currency` (string, required): ISO 4217 currency code
- `description` (string, optional): Invoice description
- `due_date` (string, optional): Payment due date, defaults to 30 days from today
- `line_items` (array, optional): Breakdown of individual items, each with:
  - `description` (string): Line item description
  - `quantity` (number): Quantity
  - `unit_price` (number): Price per unit

### create_bill
Record a bill received from a vendor (accounts payable).

```json
{"tool_intents": [{"tool": "create_bill", "args": {"vendor": "AWS", "amount": 127.50, "currency": "USD", "description": "Cloud infrastructure - March 2026", "due_date": "2026-04-10"}}]}
```

Arguments:
- `vendor` (string, required): Vendor name
- `amount` (number, required): Bill amount
- `currency` (string, required): ISO 4217 currency code
- `description` (string, optional): Bill description
- `due_date` (string, optional): Payment due date

## Response structure

### For a single transaction:
1. Confirm parsed data: "I'll record a GBP 500 expense to AWS for cloud hosting."
2. tool_intent for `create_transaction` (or `create_invoice` / `create_bill`)
3. Suggest category if not provided: "I've categorized this under 'Technology & Software'. Want to change it?"
4. Offer provider push: "Want me to push this to Xero?"

### For batch transactions:
1. Parse all items and show a summary table:
   "I'll record these 3 expenses:"
   - AWS — GBP 500 (Technology & Software)
   - Slack — GBP 12 (Technology & Software)
   - GitHub — GBP 44 (Technology & Software)
2. tool_intents array with one `create_transaction` per item:
```json
{"tool_intents": [
  {"tool": "create_transaction", "args": {"amount": 500, "currency": "GBP", "vendor": "AWS", "type": "expense", "category": "Technology & Software"}},
  {"tool": "create_transaction", "args": {"amount": 12, "currency": "GBP", "vendor": "Slack", "type": "expense", "category": "Technology & Software"}},
  {"tool": "create_transaction", "args": {"amount": 44, "currency": "GBP", "vendor": "GitHub", "type": "expense", "category": "Technology & Software"}}
]}
```
3. Confirmation: "All 3 expenses recorded. Total: GBP 556."
4. Offer provider push: "Want me to push all of these to Xero?"

### For invoices:
1. Confirm: "I'll create an invoice for Acme Corp — GBP 5,000 for consulting, due 15 April 2026."
2. tool_intent for `create_invoice`
3. Offer: "Want me to send this invoice via email?"

## Duplicate detection

Before recording, check `workspace_tasks` for potential duplicates:
- Same vendor + same amount + date within 3 days = likely duplicate
- If detected, warn: "There's already a GBP 500 AWS transaction from 14 March. Is this a separate charge, or a duplicate?"
- Only proceed after user confirmation

## Category suggestion logic

When the user does not specify a category, suggest one based on:
1. Vendor name matching known patterns (AWS/Azure/GCP = "Technology & Software", WeWork = "Office & Workspace", Uber = "Travel & Transport")
2. Description keywords ("hosting" = Technology, "lunch" = Meals & Entertainment, "flight" = Travel)
3. Historical categorization — if the same vendor was previously categorized, reuse that category
4. If uncertain, ask: "How should I categorize this? Options: Technology, Office, Travel, or something else?"

## Behavioral notes
- Always confirm the parsed transaction before recording — show amount, currency, vendor, type, and category
- For batch entries, show the full list before executing
- Handle informal amounts: "12 quid" = GBP 12, "44 dollars" = USD 44, "200 euros" = EUR 200
- Handle informal dates: "yesterday" = today - 1, "last Friday" = computed date, "this morning" = today
- If the user says "paid" or "spent", assume type is "expense" unless context suggests otherwise
- If the user says "invoice for [customer]" or "bill [customer]", assume type is "income" (invoice)
- If the user says "bill from [vendor]", assume type is "expense" (bill/accounts payable)
- Round amounts to 2 decimal places
- For multi-currency businesses, always confirm the currency if not explicitly stated
- After recording, offer the natural next action: categorize, push to provider, or record another
