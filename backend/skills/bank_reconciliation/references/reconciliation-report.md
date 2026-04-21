# Reconciliation report

The artefact that evidences the reconciliation. Produced once per account per period, signed off, and filed as part of the period-end pack. An auditor should be able to read it and see exactly how the book balance was reconciled to the bank balance.

## Canonical format

```
BANK RECONCILIATION
<LEGAL_ENTITY>
Account: <ACCOUNT_NAME> — <ACCOUNT_ID> (<BANK_ID>)
Currency: <ISO_CCY>
Period: <PERIOD_START> to <PERIOD_END>
Prepared by: <PREPARER>
Prepared on: <PREPARATION_DATE>
Approved by: <APPROVER> (<ROLE>)
Approved on: <APPROVAL_DATE>
Reference: <RECONCILIATION_ID>

------------------------------------------------
OPENING BALANCES
  Ledger opening balance (book)          <A>
  Bank statement opening balance         <B>
  Opening outstanding items              <C>
  Opening reconciled identity            A + C = B      [CHECK: PASS / FAIL]

------------------------------------------------
MOVEMENTS IN PERIOD
  Ledger posted in period                <D>
  Bank movement in period                <E>

------------------------------------------------
CLOSING BALANCES
  Ledger closing balance (book)          A + D = <F>
  Bank statement closing balance         B + E = <G>

------------------------------------------------
OUTSTANDING ITEMS AT PERIOD END
  Uncleared cheques (book-only, deduct)  (<H>)
    <list of individual items with ID, date, counterparty, amount, age>
  Deposits in transit (book-only, add)   <I>
    <list>
  Processor settlement in progress (add) <J>
    <list>
  Bank suspense (net)                    <K>
    <list of open suspense cases>

------------------------------------------------
RECONCILED IDENTITY
  Ledger closing (F)                     <F>
  + Deposits in transit (I)              <I>
  + Processor settlement (J)             <J>
  + Bank suspense (K)                    <K>
  - Uncleared cheques (H)                (<H>)
  ± FX revaluation (L)                   <L>
  = Reconciled balance                   <M>

  Bank closing (G)                       <G>

  Variance (M - G)                       <V>      [TARGET: 0.00]

------------------------------------------------
FX (multi-currency accounts only)
  Opening rate (<ISO_CCY> to functional) <R1>
  Closing rate                           <R2>
  Realised FX in period                  <RFX>
  Unrealised FX revaluation (L)          <L>
  Rate source                            <SOURCE>

------------------------------------------------
RECONCILIATION STATISTICS
  Total bank lines:                      <N_BANK>
  Total ledger lines:                    <N_LEDGER>
  Matched (exact):                       <N_EXACT>       (<%>%)
  Matched (fuzzy):                       <N_FUZZY>       (<%>%)
  Matched (recurring auto):              <N_RECURRING>   (<%>%)
  Matched (manual):                      <N_MANUAL>      (<%>%)
  Unmatched at close:                    0               [TARGET: 0]
  Outstanding carried forward:           <N_OUTSTANDING>
  Duplicates identified & resolved:      <N_DUPLICATES>
  Bank errors flagged:                   <N_ERRORS>

------------------------------------------------
SIGN-OFF
  [ ] Opening balances agree to prior period reconciliation
  [ ] All bank lines for the period are accounted for
  [ ] All ledger lines for the period are accounted for
  [ ] Unmatched = 0 or explicitly parked with reason
  [ ] Outstanding items aged and reviewed
  [ ] FX revaluation booked (if applicable)
  [ ] Duplicates resolved with reversing journals
  [ ] Variance = 0.00
  [ ] Period locked in <LEDGER>

  Preparer signature:   _________________
  Approver signature:   _________________
  Date:                 _________________
```

## The variance rule

Variance (M - G) **must be 0.00**. The ±£0.01 tolerance from `matching-logic.md` applies to individual match decisions, not to the overall reconciliation identity.

If variance is non-zero at the end of triage:

- Check FX rounding on multi-currency accounts — aggregate rounding tolerance is £0.10 before you start worrying
- Check you haven't double-counted a transfer between two accounts being reconciled together
- Check you haven't missed a day at the start or end of the period
- Check that opening balances agree — if they don't, the problem is in a **prior** period, not this one

Do not close with a non-zero variance "just this once". It compounds and hides bigger problems.

## Outstanding items listing

For each outstanding item, capture:

- `<LEDGER_LINE_ID>` — unique identifier
- Original posting date
- Counterparty
- Amount
- Bucket (cheque / deposit-in-transit / processor-lag / suspense)
- Age in calendar days
- Expected clearing date (if known)
- Stale flag (yes/no; yes if cheque >180 days old or in-transit >10 business days)

Stale items trigger the appropriate workflow before sign-off — see `timing-differences.md` § Stale cheque write-back policy.

## Sign-off mechanics

The reconciliation isn't complete until the approver has signed off. The approver is typically:

- **CFO** or **Finance Director** for material accounts or group consolidation
- **Bookkeeper / Financial Controller** for routine SME reconciliations
- **Director** (non-finance) where the entity is too small to have dedicated finance, but only as a compensating control where the bookkeeper is external

The preparer and approver must be different people where segregation of duties is in place (mandatory in FCA-regulated entities, best practice everywhere). If the preparer and approver are the same person (e.g. a sole director), document the lack of segregation in the entity's accounting policies.

## Approval gate checklist — the skill must surface these before asking for sign-off

Before the skill asks `AskUserQuestion` for final sign-off, the preparer (the skill) confirms each of:

1. Opening balances agree to prior period reconciliation? If not, stop and investigate the prior period.
2. All bank lines for the period are accounted for? Gap check from `statement-ingestion.md` passed?
3. Ledger side: every bank GL line in the period has been considered? No orphan journals?
4. Unmatched count = 0? If not, list what's remaining and why.
5. Outstanding items aged? Any stale items flagged for write-back?
6. FX revaluation booked if multi-currency account?
7. Duplicates resolved with reversing journals, originals preserved?
8. Variance = 0.00?

Every one of these must be a yes (or a documented explicit exception) before sign-off is asked for. If any is a no, fix first, sign off second.

## Lock and archive

On approval:

1. In `<LEDGER>`, mark reconciliation complete:
   - Xero: "Reconcile and finish" on the reconciliation screen
   - QBO: "Finish now" on the reconcile panel
   - FreeAgent: "Mark as reconciled" per account
   - Jenesys: `POST /api/v1/reconciliations/<RECONCILIATION_ID>/lock`
2. Close the accounting period in the ledger so back-dated edits are blocked:
   - Xero: Lock Dates in Financial Settings
   - QBO: Close the books
   - FreeAgent: Accounting period close
   - Jenesys: `POST /api/v1/periods/<PERIOD>/lock`
3. Export the reconciliation report as PDF and store in the document vault under `reconciliations/<YYYY-MM>/<ACCOUNT_ID>.pdf`
4. Export the audit trail (matched-pair linkages, manual adjustments, FX journals) as CSV alongside the PDF
5. Capture the `<RECONCILIATION_ID>` and report back to the user with it

## Re-opening a locked period

Re-opening is a deliberate exception, not a normal workflow. Reasons that justify re-opening:

- A material error was discovered that changes the prior period's P&L by >materiality
- An auditor has requested a specific adjustment
- A duplicate from the prior period was only identified after lock (small amounts: reverse in current period; large amounts: re-open)

Mechanics:

1. Unlock the period in `<LEDGER>` (requires appropriate permission — usually the approver or above)
2. Post the adjusting entry dated in the original period
3. Re-run the reconciliation from that period forward
4. Re-lock with a new `<RECONCILIATION_ID>` that supersedes the previous
5. Document the reason for re-opening in the audit trail

Never re-open a period silently. The new reconciliation must supersede, not overwrite, the previous one.
