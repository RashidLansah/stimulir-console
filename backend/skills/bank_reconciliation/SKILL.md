---
name: bank-reconciliation
description: Run a month-end bank reconciliation end-to-end against Jenesys / Xero / QuickBooks / FreeAgent — pull the statement (Open Banking AISP preferred, CSV/OFX fallback), match to the ledger, triage unmatched items, handle timing differences (uncleared cheques, Stripe/GoCardless settlement lag), revalue multi-currency balances with realised/unrealised FX, detect duplicates, produce the report proving book balance equals bank balance, and lock the period. Trigger on "reconcile bank", "bank reconciliation", "match bank statement", "uncleared cheques", "deposit in transit", "bank rec", "month-end close bank", "multi-currency rec", "FX gain loss", "Open Banking feed", "CSV bank import", "reconcile Xero", "reconcile QuickBooks", or loose phrases like "my bank doesn't agree with the books" or "tie out the bank". Do not use for VAT, payroll, management accounts, or intercompany reconciliations.
---

# Bank Reconciliation

## What this skill does

Drive a month-end bank reconciliation end-to-end against `<LEDGER>` (Jenesys / Xero / QuickBooks Online / FreeAgent). Pull the bank statement via Open Banking AISP feed where available, fall back to CSV/OFX/QIF/MT940 upload where not. Match bank lines to ledger entries, triage unmatched items, revalue multi-currency positions, and produce the reconciliation report that proves **reconciled book balance = bank balance** for period `<PERIOD>`.

This skill reads from and writes to Jenesys / Xero / QuickBooks / FreeAgent via their APIs. The upstream source of truth for the cash position is the bank itself (accessed through Open Banking TPPs such as TrueLayer, Plaid, or direct PSD2 connections). The downstream artefact is a locked reconciliation in the ledger with every matched line linked to both a bank statement line and a ledger entry, plus an audit trail of every manual adjustment.

Bank reconciliations are the single most important internal control over cash. A reconciled ledger is the foundation for VAT returns, management accounts, statutory accounts, and any financing covenant. A broken reconciliation hides fraud, missed income, and duplicated costs. Every number in this skill must be defensible to an auditor.

## When to use which approach

Pick the ingestion path based on what the user has and what the account supports. Full detail in `references/statement-ingestion.md`.

- **Open Banking AISP feed** — preferred. Direct PSD2 connection via TrueLayer / Plaid / TrueLayer Data API / direct bank TPP. Pulls transactions in near real time with structured merchant and category data.
- **Ledger-native bank feed** — Xero bank feeds, QuickBooks Online bank feeds, FreeAgent bank feeds. Already ingested — the skill just reconciles what's there.
- **CSV / OFX / QIF upload** — fallback for banks without Open Banking or where the feed has broken. Every UK bank has a CSV quirk. See `references/statement-ingestion.md`.
- **MT940 SWIFT** — legacy business banking (HSBCnet, Barclays.Net corporate). Structured but dense.
- **Stripe / GoCardless / payment processor** — reconcile the processor **clearing account** separately, then reconcile the payout to the actual bank. See `references/ledger-integrations.md` § Payment processors.

If the user says "reconcile my Stripe" they almost always mean two reconciliations: the Stripe clearing account, and the bank account that receives the Stripe payouts. Ask which one they mean, or do both.

## Core workflow

Every bank reconciliation follows the same skeleton. Variations per ledger and per statement format are covered in the per-topic references.

1. **Clarify scope.** Confirm with the user: which `<LEGAL_ENTITY>`, which `<ACCOUNT_ID>`, `<BANK_ID>`, `<ISO_CCY>`, the period start and end dates, and which `<LEDGER>` holds the books. For multi-currency entities, confirm the functional currency and whether a period-end revaluation is in scope. See `references/multi-currency-fx.md`.

2. **Pull the bank statement.** Preferred path: Open Banking AISP via the configured TPP. On first use per account, the user goes through an SCA redirect — **pause and ask the user to complete SCA themselves**. Never handle banking credentials. If SCA consent has expired (PSD2 requires re-auth every 90 days) the feed will 401/403 — warn the user and walk them through re-consent. Fallback: CSV/OFX/QIF upload. See `references/statement-ingestion.md`.

3. **Pull the ledger side.** From `<LEDGER>`, fetch all journal lines posted to the bank GL for the period, plus outstanding items from the prior period's reconciliation (uncleared cheques, in-transit deposits, stale outstanding items). These carry forward into this period's matching set. See `references/ledger-integrations.md`.

4. **Reconcile the opening balance.** Confirm the opening book balance equals the prior period's reconciled book balance and the opening bank balance on the statement matches the prior period's reconciled bank balance. If they don't agree, stop — something has been back-dated or a prior period has been reopened. Investigate before going further. See `references/month-end-checklist.md` § Opening balance integrity.

5. **Match.** Run the matching engine: exact match first (date + amount + counterparty reference), then fuzzy (amount ±£0.01 tolerance, date ±2 days for cheques, description similarity). Auto-reconcile recurring standing orders and direct debits by counterparty + amount pattern. See `references/matching-logic.md`.

6. **Triage unmatched items.** Every unmatched line goes into one of five buckets: bank-only item to create in books (bank fees, interest, DD), book-only item genuinely outstanding (uncleared cheque, deposit in transit, Stripe settlement lag), duplicate, bank error, or needs-human. See `references/unmatched-triage.md`.

7. **Handle timing differences.** Uncleared cheques >6 months go to the stale-cheque write-back policy. In-transit deposits >5 business days get investigated. Stripe/GoCardless settlement lag is normal at 2-3 business days. See `references/timing-differences.md`.

8. **Multi-currency revaluation (if applicable).** For any foreign-currency bank account, revalue the closing balance at the period-end spot rate into the functional currency. Book the difference to realised or unrealised FX gain/loss. See `references/multi-currency-fx.md`.

9. **Duplicate + error detection sweep.** Before closing, run the duplicate heuristic across matched and unmatched. Flag suspected bank errors (amount mismatch, duplicated charge, wrong counterparty). See `references/duplicate-detection.md`.

10. **Produce the reconciliation report.** Opening book balance → transactions in period → closing book balance → add/(deduct) outstanding items → reconciled bank balance → should equal bank statement closing balance. Any variance must be £0.00 exactly or explained. See `references/reconciliation-report.md`.

11. **Approval gate — pause for sign-off.** Show the user the reconciled balance, the unmatched count (target: zero), the outstanding items list, any FX gain/loss booked this period, and any duplicate or bank-error flags. **Ask for explicit confirmation before locking the period.** The user's sign-off is what converts a draft reconciliation into a closed one. Do not proceed without something equivalent to "Yes, lock the period".

12. **Lock the period.** Mark the reconciliation as complete in `<LEDGER>` (Xero "Reconcile and finish", QuickBooks "Finish now", FreeAgent "Mark as reconciled", Jenesys period lock). Close the accounting period so no back-dated edits can alter this month's books. Capture the reconciliation ID / lock reference.

13. **Write the audit trail.** Every matched pair gets a reconciliation entry linking `<BANK_STATEMENT_LINE_ID>` ↔ `<LEDGER_LINE_ID>`. Every manual adjustment gets a narrative, the approver, and the timestamp. Every FX journal gets the rate used and the source (ECB, Bank of England, provider-specific). File the signed reconciliation report as the period-end artefact.

## Cross-cutting principles (read these before every reconciliation)

### The reconciled identity is non-negotiable

The entire point of a bank reconciliation is this equation:

```
reconciled book balance
= ledger closing balance
    + bank-only items not yet in books (book will increase when posted)
    - book-only items not yet cleared by bank (cheques, in-transit)
    ± FX revaluation (for foreign-currency accounts)
= bank statement closing balance
```

If the two sides don't agree to £0.00 (or `<ISO_CCY> 0.00`), **do not close the period**. A "small unreconciled variance" is a red flag for duplicate postings, rate errors, or truncation bugs. Chase it to zero every time. The ±1 penny tolerance applies to individual matches for rounding; it does not apply to the final reconciliation identity.

### Open Banking SCA is the auth wall

PSD2 requires Strong Customer Authentication and 90-day re-consent for AISP feeds. The user must complete SCA themselves through the bank's redirect flow. You never see their banking password, 2FA code, or biometric. If the feed starts returning 401/403 mid-reconciliation, the consent has expired — tell the user explicitly: "The Open Banking consent for `<BANK_ID>` has expired. Please complete re-consent through the TPP redirect and tell me when you're back." See `references/statement-ingestion.md` § PSD2 SCA and re-consent.

### Preserve the cascade: don't break existing matches

If the ledger already has reconciled transactions for the period (e.g. the user reconciled week 1 then stopped), **don't re-reconcile those lines**. Pick up from the first unmatched bank line. Re-reconciling already-matched lines creates duplicate reconciliation entries and corrupts the audit trail. Every `<LEDGER>` exposes a "reconciled" flag on bank lines — respect it.

### Three-way match where documents exist

For material transactions (the threshold depends on the entity — commonly >£500 or >1% of period volume), verify the three-way match: bank line ↔ ledger entry ↔ supporting document (invoice, receipt, bill). This is what catches:

- Paid the wrong supplier
- Paid twice (once by card, once by bank transfer)
- Paid the right amount to the wrong account (fraud or error)
- Invoice amount changed between approval and payment

For high-volume low-value lines (coffee, parking, small card payments) the two-way match (bank ↔ ledger) is enough — the receipt lives in the expense management system as evidence but doesn't need to be pulled for every reconciliation.

### Always pause for approval before locking

Before clicking **Reconcile and finish** / **Finish now** / **Mark as reconciled**, use `AskUserQuestion` to confirm. The user must see the reconciliation summary and say yes. Once a period is locked, unlocking it is a deliberate act that leaves an audit trail — and in some regimes (SOX-adjacent, FCA regulated entities) requires a documented reason.

### Never handle banking credentials

- Never type bank passwords, card PINs, 2FA codes, or biometric prompts.
- Open Banking consent always goes through the user's own device.
- API keys for `<LEDGER>` and the TPP provider are stored server-side and injected by the integration layer — you reference them by name, you don't transcribe them.
- If the user pastes credentials into chat, refuse to use them and ask them to complete the flow themselves.

### Audit trail is the deliverable, not the match

A reconciliation that ties out but has no audit trail is worthless to an auditor. Every match must record: bank statement line ID, ledger line ID, match type (exact / fuzzy / manual / auto-recurring), match timestamp, matcher identity (human or rule). Every adjustment must record: reason, approver, timestamp, reversal of (if it reverses a prior entry). Export the audit trail as part of the period-end pack.

## Per-topic instructions

For the detail on a specific aspect of the reconciliation, read the relevant reference file:

- Matching logic (exact, fuzzy, recurring auto-reconcile): `references/matching-logic.md`
- Statement ingestion (Open Banking, CSV, OFX, QIF, MT940): `references/statement-ingestion.md`
- Timing differences (uncleared cheques, in-transit, settlement lag): `references/timing-differences.md`
- Multi-currency and FX gain/loss: `references/multi-currency-fx.md`
- Duplicate and bank-error detection: `references/duplicate-detection.md`
- Unmatched triage flow: `references/unmatched-triage.md`
- Reconciliation report template and sign-off: `references/reconciliation-report.md`
- Ledger-specific integration notes (Xero / QBO / FreeAgent / Jenesys): `references/ledger-integrations.md`
- Month-end close sequence and dependencies: `references/month-end-checklist.md`

Read only the references relevant to the current reconciliation — SKILL.md plus two or three references is enough for most sessions. Multi-currency and unusual statement formats are the two most common reasons to open a reference.

## Tools expected

- **`<LEDGER>` API client** — Xero (`accounting.transactions`, `accounting.bankstatementsplus`), QuickBooks Online (`/v3/company/<realmId>/reconciliation`), FreeAgent (`/v2/bank_transactions`, `/v2/bank_transaction_explanations`), Jenesys API (`/api/v1/bank`, `/api/v1/reconciliations`).
- **Open Banking TPP client** — TrueLayer Data API, Plaid `/transactions/get`, or a direct PSD2 AISP connection where the entity holds its own TPP licence.
- **CSV / OFX / QIF / MT940 parsers** — for fallback ingestion when API feeds aren't available.
- **FX rate source** — ECB reference rates (end-of-day), Bank of England daily spot, or a provider-specific rate feed. Pick one per entity and stick to it across periods.
- **AskUserQuestion** — for the SCA pause, the approval gate, and disambiguation when the user's scope is underspecified.
- **TaskCreate/TaskUpdate** — useful when reconciling multiple accounts or multi-entity groups in one session.

## When not to use this skill

- **Management accounts preparation** — reconciliation is an input to the mgmt accounts, not the whole thing. Use a management-accounts skill downstream.
- **VAT return reconciliation** — separate control reconciliation (VAT control account vs HMRC submission). Different logic.
- **Payroll reconciliations** — salary control, PAYE control, pension control. Use a payroll-reconciliation skill.
- **Intercompany reconciliations** — matching IC receivables to IC payables across entities. Different matching keys, different process.
- **Balance sheet reconciliations (non-bank)** — debtors, creditors, accruals, prepayments. Adjacent but out of scope here.
- **Forensic investigation of suspected fraud** — if the reconciliation surfaces a material suspected fraud, stop, escalate to the user and their auditor, and preserve the evidence. Don't "fix" it.
