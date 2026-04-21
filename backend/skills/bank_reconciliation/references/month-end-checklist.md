# Month-end checklist

The sequence for closing a month cleanly. Bank reconciliation is one step in a longer close — run it in the right order or it'll report wrong numbers. The reconciliation doesn't happen first; it happens after the ledger is substantively complete.

## Close sequence

1. **Finalise sales invoices for the period**
   - Every invoice with a period-date must be raised and posted
   - Draft invoices still in the system for period-dated work get posted or explicitly deferred
   - Credit notes issued for the period get posted
   - This is the AR side being frozen

2. **Post all supplier bills for the period**
   - Every bill with an invoice date in the period gets entered
   - Expense claims for the period are approved and posted
   - Recurring bills (rent, utilities) are confirmed posted (some come in late — estimate accruals if needed)
   - This is the AP side being frozen

3. **Post payroll journal**
   - Gross pay, employer NI, pension contributions, PAYE/NIC liability
   - Payroll control account should equal next month's net pay run

4. **Post recurring accruals and prepayments**
   - Rent prepaid — this month's portion released
   - Insurance prepaid — amortise
   - Interest accrued — booked
   - Known period-end accruals for unbilled supplier costs

5. **Reconcile banks** ← this skill runs here
   - Every bank account, including card accounts and processor clearing accounts
   - Foreign-currency accounts too — revalue at period-end rate
   - Produce and sign off reconciliation report per account

6. **Reconcile AR and AP**
   - AR ageing ties to debtors control
   - AP ageing ties to creditors control
   - Clear any orphan contacts / duplicate suppliers

7. **Reconcile VAT control**
   - Input VAT per purchases + output VAT per sales = VAT control balance
   - Agrees to next VAT return draft

8. **Reconcile payroll control accounts**
   - Net pay control cleared by the payment made
   - PAYE/NIC control matches HMRC DD taken

9. **Intercompany reconciliation** (group entities only)
   - IC receivable in entity A = IC payable in entity B for every pair

10. **Trial balance check**
    - DR = CR
    - No "suspense" balances left open (except for open bank error cases — see `unmatched-triage.md`)
    - Comparatives sensible vs prior period

11. **Management accounts prep**
    - P&L, balance sheet, cashflow
    - Variance commentary
    - Reviewed by FD / CFO

12. **Period lock**
    - Once management accounts are signed off, lock the period in `<LEDGER>`
    - Set lock date
    - Revoke back-dating rights for the closed period

## Bank reconciliation's dependencies

The bank reconciliation (step 5) **depends on** 1-4 being complete. Running it earlier produces two problems:

- Unmatched items that are actually just unposted bills or invoices — a bank line appears unmatched only because the ledger side wasn't entered yet
- A reconciliation that says "tied out" but then has to be re-run after late postings — creating two reconciliations per period is a control weakness

If a bank line genuinely doesn't match anything after 1-4, that's a real unmatched item and goes to `unmatched-triage.md`. Until then, an unmatched line might just mean the ledger isn't done.

## Opening balance integrity

Before reconciling, verify:

- Ledger opening balance (start-of-period bank GL balance) = prior period's reconciled book balance
- Bank statement opening balance = prior period's reconciled bank balance

If either disagrees:

### Scenario A: Ledger opening differs from prior reconciled book balance

Someone has back-dated an entry into the closed period, OR the prior period was re-opened and re-locked without cascading a new closing balance.

- Find the entries posted after the prior period was locked but dated in it
- Either: reverse them and re-post in the current period (preferred) or formally re-open the prior period
- Do not run this period's reconciliation until opening balance integrity is restored

### Scenario B: Bank opening differs from prior reconciled bank balance

Either the prior reconciliation was wrong (a line was miscounted), or the bank has issued a corrective statement line.

- Check the bank portal — has the bank posted a correction dated in the prior period?
- If yes — the prior period needs restating (see `reconciliation-report.md` § Re-opening a locked period)
- If no — the prior reconciliation was wrong and needs correcting

Either way, **stop**. Don't mask a prior period's error with this period's work.

## Materiality for bank reconciliation

Materiality is entity-specific. Common rough guides:

- Very small Ltd (turnover <£100k): £10-£50 material at the line level, £100 material for period totals
- Small Ltd (turnover £100k-£1m): £50-£200 line, £500-£1k period
- SME (turnover £1m-£10m): £500-£2k line, £5k-£20k period
- Larger: engage the entity's stated materiality from the auditor's planning memo

Materiality matters for:

- Three-way match threshold (only material items need receipts pulled)
- Duplicate override threshold (duplicates <materiality can be handled in current period without prior period restatement)
- Suspense account tolerance (a suspense balance <materiality can carry forward; material balances block period lock)

None of this relaxes the variance rule in `reconciliation-report.md` — final variance must still be 0.00.

## Pre-reconciliation sanity checks

Run these before starting the matching engine:

- [ ] Ledger bank GL balance = sum of all bank-side journal lines in the account, from first entry to `<PERIOD_END>`
- [ ] Statement has coverage of the full period (no date gaps)
- [ ] Running balance on the statement is monotonic
- [ ] No ledger journals dated in the period are unposted or in draft
- [ ] No supplier bills dated in the period are unapproved
- [ ] Opening balance integrity check passed
- [ ] FX rate for the period-end is available from the chosen source (if multi-currency)

Any failure here means fix the underlying issue before reconciling — don't start matching on a broken ledger or a partial statement.

## Post-reconciliation wrap-up

After the period is locked and the report is filed:

- Notify downstream consumers: VAT return prep, management accounts prep, investor reporting
- Archive the reconciliation report + audit trail in the document vault per entity retention policy (usually 6 years in the UK for statutory compliance)
- Clear the working reconciliation ID from any in-progress workspace
- Roll the outstanding items list forward into next period's opening
- Note any patterns observed for the next period (recurring rules to propose, stale items to chase, FX exposure to flag)

## Monthly cadence recommendation

- Day 1-5 of the following month: steps 1-4 (finalising AR, AP, payroll, accruals)
- Day 5-7: step 5 (bank reconciliation — this skill)
- Day 7-10: steps 6-10 (other reconciliations, trial balance)
- Day 10-15: steps 11-12 (management accounts, lock)

Any entity taking longer than 15 working days to close each month has a process issue — consider a quarterly close instead of monthly, or invest in automation. Any entity closing in under 5 working days is either exceptional or cutting corners — ask which.
