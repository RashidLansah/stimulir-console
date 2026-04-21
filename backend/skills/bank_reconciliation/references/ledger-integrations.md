# Ledger integrations

Ledger-specific API and UI notes for Jenesys, Xero, QuickBooks Online, and FreeAgent. Each ledger models bank reconciliation slightly differently — the concepts are the same, the endpoints and UI patterns diverge.

## Xero

Xero has the richest reconciliation primitives of the four.

### Key concepts

- **Bank account** — a Chart of Accounts account with type `BANK`
- **Bank feed** — Xero's own bank feed, delivered by Yodlee or direct API depending on the bank
- **Statement line** — an incoming line from the bank feed or an imported statement
- **Bank transaction** — a ledger-side entry (Receive Money / Spend Money / Transfer / Overpayment / Prepayment)
- **Reconciliation** — the act of matching a statement line to a bank transaction (or creating a new one on the fly)

### API surface

- `GET /api.xro/2.0/BankTransactions?where=BankAccount.AccountID=="<ACCOUNT_ID>"` — ledger lines
- `GET /api.xro/2.0/BankTransfers` — internal transfers between Xero bank accounts
- `GET /api.xro/2.0/Reports/BankStatement?bankAccountID=<ACCOUNT_ID>&fromDate=...&toDate=...` — statement lines
- `POST /api.xro/2.0/BankTransactions` — create a ledger-side entry
- The reconciliation action itself is done via **Bank Rules** or the UI's "Reconcile" screen — Xero's API exposes `ReconcileBankTransactions` only on the bank feeds API tier

### UI flow

"Business → Bank accounts → [account] → Reconcile" shows two columns: statement lines on the left, matched-or-suggested ledger entries on the right. Each row has:

- **Match** — if Xero found a candidate
- **Create** — if no match, build a ledger entry inline
- **Transfer** — if it's a movement between two Xero bank accounts
- **Discuss** — parks the line with a note for later (use this for `NEEDS_RESEARCH` from `unmatched-triage.md`)

Clicking **OK** on each row reconciles it. "Reconcile and finish" marks the whole batch complete and locks those statement lines.

### Lock dates

Xero's period lock is called **Lock Dates**, set in **Accounting → Advanced → Financial settings**. Two levels:

- **Lock Date for everyone** — blocks all users from posting on/before the date
- **Lock Date for non-advisors** — blocks regular users but not accountants

Set the reconciliation close date here. A small number of edits (e.g. re-categorisation of a reconciled line without changing the amount) are still allowed above the lock — check the user's Xero plan and permissions.

### Gotchas

- **Bank Rules** auto-apply to statement lines matching the rule conditions. Useful for recurring DDs and fees. Review rules before reconciliation — a bad rule silently miscategorises months of transactions.
- **Statement lines are deduped on import** by a composite hash. Duplicate imports are detected. But if the bank slightly changes its export format, the hash changes and the same line imports twice — check for this.
- **Multi-currency** is a paid plan feature. On single-currency Xero, foreign-currency accounts aren't supported natively.
- **Cheques** — Xero doesn't have a dedicated cheque number field; use the Reference field and a consistent format (`CHQ 001234`).

## QuickBooks Online

### Key concepts

- **Bank feed** — via Plaid or Yodlee depending on region and bank
- **Downloaded transactions** — the "For Review" tab, where unmatched lines await action
- **Match** — links a downloaded transaction to an existing QBO entry
- **Add** — creates a new QBO entry from the downloaded transaction
- **Reconcile** — the formal period-close reconciliation, run monthly

### API surface

- `GET /v3/company/<realmId>/query?query=select * from Purchase where AccountRef='<ACCOUNT_ID>'` — ledger side
- Bank feed management: `bankaccount` and `downloadedtxn` endpoints (QBO Bank Feeds API — partner-only access)
- Reconcile: **not exposed via public API** — must be done through the UI. The Reports API can retrieve a prior reconciliation report.

### UI flow

"Transactions → Banking" shows downloaded transactions. For each:

- **Match** to an existing bill / invoice / journal
- **Add** with category
- **Transfer** for inter-account
- **Exclude** (rarely — use for duplicates the bank shouldn't have sent)

Separately, **Accounting → Reconcile** runs the formal period reconciliation. You enter:

- Account
- Statement ending balance
- Statement ending date

QBO then shows every uncleared line and you tick them off. When the difference reaches zero, **Finish now**.

### Lock dates

QBO calls it **Closing the books** (Account and Settings → Advanced → Accounting). Set:

- Closing date
- Password (optional) — required to edit transactions on/before the closing date

### Gotchas

- **Reconciliation discrepancies** — if someone edits a previously-reconciled transaction, QBO surfaces it in "Previous reconciliation reports → Discrepancy Report". Review before starting a new reconciliation.
- **Undo reconciliation** — available in QBO Accountant only, not standard QBO. For standard users, re-opening requires support or manual journal.
- **For Review queue** — doesn't gate on period. A line dated March can sit in For Review until August. Sweep the queue at period close.
- **Class / Location tracking** — if enabled, every ledger entry has a Class. The reconciliation itself doesn't split by Class, but downstream reports do — make sure created entries are tagged correctly.

## FreeAgent

UK-focused, simpler model, popular with contractors and small Ltds.

### Key concepts

- **Bank account** — native to FreeAgent, with its own bank feed options
- **Bank transaction** — a line imported from the bank, awaiting explanation
- **Explanation** — the ledger-side categorisation, equivalent to a match
- **Bank statement** — a formal period statement used in the reconciliation flow

### API surface

- `GET /v2/bank_transactions?bank_account=<ACCOUNT_URL>&from_date=...&to_date=...`
- `GET /v2/bank_transaction_explanations` — explanations (the matched ledger side)
- `POST /v2/bank_transaction_explanations` — explain a transaction
- `POST /v2/bank_transactions/<ID>/mark_as_reconciled` — finalise
- Bank statements: `POST /v2/bank_statements` with opening and closing balances

### UI flow

"Banking → [account]" shows unexplained transactions. Each gets:

- **Explain** — with category, description, VAT rate
- **Explain more than one thing** — split
- **Match to an invoice/bill** — tie to an existing AR or AP entry

Once explained, transactions are reconcilable. "Banking → [account] → Reconcile" compares to an imported statement.

### Lock dates

FreeAgent has **Accounting Dates** under Settings → Accounting Dates. You can set a lock date after which entries can't be back-dated. No granular per-user override.

### Gotchas

- **Explanations vs reconciliation** are two different concepts. Explanation is what category the transaction hits; reconciliation is what says it agrees with the bank. A transaction can be explained but not reconciled, or reconciled but poorly explained.
- **Multi-currency** — FreeAgent supports a limited set of currencies and the FX handling is basic. For material multi-currency exposure, use Xero or QBO instead.
- **Open Banking** — native integrations with UK banks, 90-day consent refresh handled in-app with a prompt.

## Jenesys

Internal ledger, API-first by design.

### Key concepts

- **Bank account** — GL account of type `BANK`
- **Bank statement import** — ingestion of a period's statement lines
- **Reconciliation** — matching engine + review + lock
- **Period** — lockable unit for closing books

### API surface

- `GET /api/v1/bank/accounts` — list
- `GET /api/v1/bank/accounts/<ACCOUNT_ID>/transactions?from=<PERIOD_START>&to=<PERIOD_END>` — ledger side
- `POST /api/v1/bank/statements` — upload statement (JSON payload)
- `POST /api/v1/reconciliations` — start a reconciliation
- `POST /api/v1/reconciliations/<RECONCILIATION_ID>/match` — register a match
- `POST /api/v1/reconciliations/<RECONCILIATION_ID>/split` — split match
- `POST /api/v1/reconciliations/<RECONCILIATION_ID>/lock` — finalise
- `POST /api/v1/periods/<PERIOD>/lock` — period lock

### Conventions

- Every match body includes `match_type` from `matching-logic.md` enum
- Every manual action carries `operator_id` and `narrative`
- FX journals reference the `rate_source` explicitly
- The reconciliation ID becomes the reference on every matched pair

## Payment processors

Stripe, GoCardless, PayPal, Square, Shopify Payments, SumUp — reconcile these as **separate accounts**, typically a **clearing account** in the ledger.

### The clearing account pattern

For each processor:

1. A ledger account of type `BANK` called e.g. "Stripe Clearing — `<ISO_CCY>`"
2. Gross sales post to this account as credits (customer paid the processor)
3. Processor fees post as debits (fees deducted)
4. Payouts to the main bank post as debits on the clearing account and credits on the main bank

Reconciliation flow:

1. Reconcile the **clearing account** first against the processor's own report (Stripe Dashboard → Balance → Reports, GoCardless Dashboard → Reports → Payouts)
2. Match the payout line from the clearing account to the corresponding inbound on the main bank account
3. At period end, the clearing account balance = in-transit payouts + held reserves. This is a normal balance, not an error.

### Stripe specifics

- Stripe's Balance Transactions report is the single source of truth for the clearing account
- Fees are in the currency of the sale, then converted at settlement — watch for FX pairs
- Disputes and chargebacks appear as their own entries in Balance Transactions
- Connect platforms split balance into platform + connected accounts — reconcile each separately

### GoCardless specifics

- Settlement windows are 3-5 business days standard, can be longer for high-risk merchants
- Failed collections appear as negative entries reversing the original
- Multiple currencies require multiple clearing accounts — don't mix

### PayPal specifics

- Balance can be held in multiple currencies simultaneously — one clearing account per currency
- Fees split between cross-border fee, currency conversion fee, and transaction fee — three separate DRs
- Holds and rolling reserves appear as ledger balance but not available balance

## Cross-ledger switching

If a user migrates from one ledger to another mid-year, the reconciliation gets complicated:

- The opening balance in the new ledger must equal the reconciled closing balance in the old ledger
- The outstanding items list from the old ledger carries forward into the new
- The period just before migration and just after are both high-risk — reconcile both with extra care and cross-check

Migration reconciliations are not a standard monthly process — flag them, tell the user, and reconcile with full three-way match on material items.
