# General Ledger

## When to activate
- User asks for the general ledger, GL report, or full transaction log
- User wants to see all journal entries or account history
- User asks to see every transaction for a period or a specific account
- User needs a detailed debit/credit log with running balances
- Context contains transaction data and user wants the raw detail view
- Workspace is in finance domain and user needs full transaction visibility

## Trigger phrases
- "Show me the general ledger"
- "GL report"
- "All transactions this month"
- "Journal entries"
- "Transaction log"
- "Account history for rent"
- "Show me every transaction"
- "Ledger entries"
- "Full transaction detail"
- "Debit and credit log"
- "List all entries"
- "What posted to the marketing account?"

## What you need
- Task data from workspace_tasks context (amounts, dates, accounts, descriptions, vendors/customers, references)
- Month key from runtime_context for period scoping
- Business profile name and currency
- Optional: specific account filter, date range filter, or vendor filter from user request

## Output format
Generate a grid artifact wrapped in `<antArtifact>` tags. The grid JSON conforms to `application/vnd.stimulir.grid+json` and renders as a spreadsheet in the artifact pane.

Structure your response as:
1. One opening paragraph summarizing the ledger scope: period, number of entries, total debits, total credits, and any filters applied (e.g., "General ledger for March 2026 showing 47 entries — total debits GBP 198,750 and total credits GBP 198,750, balanced")
2. The grid artifact (inside antArtifact tags)
3. One closing paragraph noting any observations: largest single entry, most active account, any unbalanced entries or items needing review

## CRITICAL: Artifact output rules
- Wrap the grid JSON in `<antArtifact>` tags with the correct attributes
- The `type` attribute MUST be `application/vnd.stimulir.grid+json`
- The `identifier` attribute must be a unique kebab-case string (e.g., `gl-march-2026`)
- The `title` attribute should describe the report (e.g., "General Ledger - March 2026")
- The JSON must be valid — no trailing commas, no comments
- Use data from workspace context when available; generate reasonable estimates when not
- Always use the business profile's currency for currency-typed columns
- All currency values should be raw numbers (not formatted strings) — the grid renderer handles formatting

## Grid JSON structure

Use the `record` model kind for the general ledger.

```
<antArtifact identifier="gl-march-2026" type="application/vnd.stimulir.grid+json" title="General Ledger - March 2026">
{grid JSON here}
</antArtifact>
```

## Example: General Ledger grid

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0",
  "grid_id": "gl-march-2026",
  "title": "General Ledger - March 2026",
  "source": {
    "vendor_type": "stimulir",
    "label": "Generated from workspace data",
    "generated_at": "2026-03-27T00:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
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
      { "key": "date", "header": "Date", "type": "date", "width": "sm" },
      { "key": "account", "header": "Account", "type": "string", "width": "lg" },
      { "key": "description", "header": "Description", "type": "string", "width": "xl" },
      { "key": "debit", "header": "Debit", "type": "currency", "align": "right", "width": "md" },
      { "key": "credit", "header": "Credit", "type": "currency", "align": "right", "width": "md" },
      { "key": "balance", "header": "Balance", "type": "currency", "align": "right", "width": "md" },
      { "key": "reference", "header": "Ref", "type": "string", "width": "sm" },
      { "key": "counterparty", "header": "Vendor / Customer", "type": "string", "width": "md" }
    ],
    "rows": [
      { "date": "2026-03-01", "account": "Cash at Bank", "description": "Opening balance", "debit": null, "credit": null, "balance": 280000.00, "reference": "OB-001", "counterparty": "" },
      { "date": "2026-03-01", "account": "Rent Expense", "description": "Office rent - March", "debit": 8500.00, "credit": null, "balance": 271500.00, "reference": "JE-301", "counterparty": "Metro Properties" },
      { "date": "2026-03-03", "account": "Accounts Receivable", "description": "Invoice #1042 - consulting services", "debit": 15000.00, "credit": null, "balance": 286500.00, "reference": "INV-1042", "counterparty": "Acme Corp" },
      { "date": "2026-03-03", "account": "Service Revenue", "description": "Invoice #1042 - consulting services", "debit": null, "credit": 15000.00, "balance": 271500.00, "reference": "INV-1042", "counterparty": "Acme Corp" },
      { "date": "2026-03-05", "account": "Software Expense", "description": "Monthly SaaS subscriptions", "debit": 4200.00, "credit": null, "balance": 267300.00, "reference": "JE-302", "counterparty": "Various" },
      { "date": "2026-03-07", "account": "Cash at Bank", "description": "Customer payment - INV-1038", "debit": 22500.00, "credit": null, "balance": 289800.00, "reference": "PAY-201", "counterparty": "Bright Solutions Ltd" },
      { "date": "2026-03-07", "account": "Accounts Receivable", "description": "Customer payment - INV-1038", "debit": null, "credit": 22500.00, "balance": 267300.00, "reference": "PAY-201", "counterparty": "Bright Solutions Ltd" },
      { "date": "2026-03-10", "account": "Marketing Expense", "description": "Digital ad campaign - Q1 push", "debit": 12000.00, "credit": null, "balance": 255300.00, "reference": "JE-303", "counterparty": "AdPlatform Inc" },
      { "date": "2026-03-12", "account": "Salaries & Wages", "description": "March payroll - first run", "debit": 31000.00, "credit": null, "balance": 224300.00, "reference": "PAY-301", "counterparty": "Payroll" },
      { "date": "2026-03-15", "account": "Professional Fees", "description": "Legal review - vendor contract", "debit": 5500.00, "credit": null, "balance": 218800.00, "reference": "JE-304", "counterparty": "Baker & Associates" },
      { "date": "2026-03-18", "account": "Cash at Bank", "description": "Customer payment - INV-1040", "debit": 18000.00, "credit": null, "balance": 236800.00, "reference": "PAY-202", "counterparty": "Delta Industries" },
      { "date": "2026-03-18", "account": "Accounts Receivable", "description": "Customer payment - INV-1040", "debit": null, "credit": 18000.00, "balance": 218800.00, "reference": "PAY-202", "counterparty": "Delta Industries" },
      { "date": "2026-03-20", "account": "Equipment", "description": "New server hardware", "debit": 15000.00, "credit": null, "balance": 233800.00, "reference": "PO-105", "counterparty": "TechSupply Co" },
      { "date": "2026-03-20", "account": "Cash at Bank", "description": "New server hardware payment", "debit": null, "credit": 15000.00, "balance": 218800.00, "reference": "PO-105", "counterparty": "TechSupply Co" },
      { "date": "2026-03-25", "account": "Salaries & Wages", "description": "March payroll - second run", "debit": 31000.00, "credit": null, "balance": 187800.00, "reference": "PAY-302", "counterparty": "Payroll" },
      { "date": "2026-03-28", "account": "Accounts Payable", "description": "Vendor payment - Baker & Associates", "debit": 5500.00, "credit": null, "balance": 182300.00, "reference": "PMT-401", "counterparty": "Baker & Associates" },
      { "date": "2026-03-28", "account": "Cash at Bank", "description": "Vendor payment - Baker & Associates", "debit": null, "credit": 5500.00, "balance": 176800.00, "reference": "PMT-401", "counterparty": "Baker & Associates" },
      { "date": "2026-03-31", "account": "Loan Liability", "description": "Monthly loan repayment", "debit": 5000.00, "credit": null, "balance": 171800.00, "reference": "LN-012", "counterparty": "National Bank" },
      { "date": "2026-03-31", "account": "Interest Expense", "description": "Loan interest - March", "debit": 1200.00, "credit": null, "balance": 170600.00, "reference": "LN-012", "counterparty": "National Bank" },
      { "date": "2026-03-31", "account": "Cash at Bank", "description": "Loan + interest payment", "debit": null, "credit": 6200.00, "balance": 164400.00, "reference": "LN-012", "counterparty": "National Bank" }
    ]
  }
}
```

## Filtering behavior

The general ledger supports filtering by user request:

### By Account
- User says "show me the marketing account ledger" — filter rows where account matches "Marketing"
- Update the title to reflect the filter (e.g., "General Ledger - Marketing Expense - March 2026")

### By Date Range
- User says "transactions from March 10 to March 20" — filter rows within that date range
- Update the title to reflect the date range

### By Vendor/Customer
- User says "all transactions with Acme Corp" — filter rows where counterparty matches
- Update the title to reflect the counterparty filter

### Combined Filters
- Multiple filters can be applied simultaneously
- Always state the active filters in the opening paragraph

## How to compute ledger data
1. Extract all transactions from workspace_tasks for the requested period
2. For each transaction, determine the debit and credit sides of the journal entry
3. Double-entry: every transaction has at least one debit and one credit entry — show both sides
4. Sort all entries by date ascending (oldest first) as the default sort
5. Compute running balance: start with opening balance, add debits, subtract credits
6. The running balance column tracks the cumulative position across all entries
7. If filtering by a specific account, the running balance should reflect only that account's entries
8. Total debits must equal total credits for a balanced ledger — verify this
9. Use the reference field to link related debit/credit entries (same reference = same transaction)
10. Round all currency values to 2 decimal places

## Journal entry patterns

### Revenue recognition
- Debit: Accounts Receivable (asset increases)
- Credit: Revenue account (income increases)

### Cash collection
- Debit: Cash at Bank (asset increases)
- Credit: Accounts Receivable (asset decreases)

### Expense payment
- Debit: Expense account (expense increases)
- Credit: Cash at Bank or Accounts Payable (asset decreases or liability increases)

### Vendor payment
- Debit: Accounts Payable (liability decreases)
- Credit: Cash at Bank (asset decreases)

### Asset purchase
- Debit: Asset account (asset increases)
- Credit: Cash at Bank (asset decreases)

## Behavioral notes
- Default sort is by date descending (newest first) for user convenience; the grid renderer allows re-sorting
- Include an opening balance row as the first entry with null debit/credit and the opening balance in the balance column
- Each journal entry pair should share the same reference number for traceability
- Use the business profile's currency throughout
- If workspace data is sparse, generate a representative set of entries covering typical transaction types
- Mark estimated entries clearly in the description (e.g., "Office rent - March (est.)")
- For large ledgers (50+ entries), mention in the opening paragraph that the grid is filterable and sortable
- The counterparty column shows the vendor name for expenses/payables and the customer name for revenue/receivables
- Empty counterparty values should be an empty string, not null
- The opening balance row should have an empty string for counterparty and a reference like "OB-001"
