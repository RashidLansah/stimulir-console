# Month-end close checklist

The ledger must be fully closed before running management reports. An open or partially-closed ledger produces numbers that look right and aren't — and variance analysis built on those numbers is worse than no analysis. Run this checklist for every `<PERIOD>` before touching anything downstream.

## Target cadence

State the target explicitly at the start of close:

- **SMB** — 10-15 working days post month-end.
- **VC-backed startup** — 5-7 working days.
- **Enterprise / PE-backed** — 3-5 working days.

If the current close is slower than the target, flag it and record the bottleneck — it's usually one or two steps (bank rec, accruals) that hold everything else.

## Pre-close — data into the ledger

Before anything else, confirm the source data is in.

1. **Bank statements imported and reconciled.** Every bank, credit card, and merchant account (Stripe, GoCardless, PayPal) reconciled to ledger for the full period. Any unreconciled item is a close blocker. Depends on the `bank-reconciliation` skill.
2. **Supplier bills posted.** All AP invoices with a `<PERIOD>` service date or earlier received and booked. Check the supplier inbox for invoices that arrived after month-end but relate to the period — those need accruing (see step 7).
3. **Sales invoices raised and posted.** All revenue earned in `<PERIOD>` billed or, where billing lags delivery, accrued. For subscription revenue, check the billing platform (Stripe, Chargebee, Recurly) matches the ledger — deferred-revenue releases should flow automatically but often don't.
4. **Expense claims processed.** Employee expenses (Pleo, Spendesk, Expensify, manual) submitted, approved, and posted with the correct period date.
5. **Payroll journal posted.** Gross pay, employer NI, employer pension, PAYE, student loan, salary sacrifice. If payroll runs on a different cycle than the ledger cutoff, accrue the portion earned in `<PERIOD>` but paid in the following month (see step 7).

## Core close adjustments

6. **Depreciation and amortisation.** Post the monthly D&A journal per the fixed-asset register. New additions during the period get pro-rated. Intangibles (capitalised dev, software licences) get the same treatment if accounting policy is to amortise.
7. **Accruals.** Post a journal for each expense incurred but not yet invoiced: utilities straddling the period end, professional fees not yet billed, performance bonuses pro-rated, marketing spend committed but unbilled. Same period reversal convention — usually reversed at start of next period.
8. **Prepayments.** Post a journal for each expense paid but relating to a future period: annual insurance, software annual subscriptions, rent paid in advance. Amortise over the benefit period.
9. **Deferred / unearned revenue.** For any revenue billed but not yet earned (annual SaaS contracts, advance deposits, non-refundable prepayments), move to deferred revenue on the BS and release to the P&L over the service period.
10. **Stock / inventory movement.** If the business holds inventory, post the closing-stock adjustment. Confirm the count method (perpetual vs periodic) and that cost-of-goods-sold reconciles.
11. **Intercompany eliminations.** For groups, ensure any IC balances agree and eliminate. IC mismatches are a top-three audit finding — don't leave them.

## Control account reconciliations

12. **VAT control.** Reconcile the output VAT and input VAT ledgers to the VAT return working. Any variance here usually means a posting to the wrong code — fix it now, not next quarter when the return is due.
13. **Payroll control.** PAYE/NI payable, pension payable, salary control. Cleared balances should be zero after payment; live balances should match HMRC and pension-provider statements.
14. **Receivables ageing.** Review AR ageing. Anything > 90 days needs either a chase, a provision, or a write-off. Don't carry a bad debt into management accounts without a provision.
15. **Payables ageing.** Review AP ageing. Anything past due suggests a cash-flow squeeze worth flagging to the user.
16. **Fixed-asset register.** Agrees to the ledger NBV. Disposals processed. Additions capitalised correctly (above threshold, e.g. £500, or per policy).

## Review and lock

17. **Trial balance review.** Eyeball the TB for anomalies: debits where there should be credits, unexpected zero balances, new accounts with no policy, negative balances on asset or expense accounts. Anything suspicious, investigate.
18. **Comparative review.** Compare P&L and BS to the prior period. Explain big movements *before* they become variance commentary. If a line moves materially (per the 5%/£500 rule), understand why now — not when the board asks.
19. **Lock the period.** In the ledger, close the period so no retrospective postings can corrupt the numbers. Xero: "Lock Dates". QuickBooks: "Close the books". Jenesys: per-period lock. If the ledger doesn't support locking, at least export the final TB to a dated file and reference it in every downstream report.

## Handover to reporting

Once the period is locked:

- Export final TB, P&L, BS, CF statement to the reporting workbook.
- Snapshot the AR and AP ageing for the working-capital schedule.
- Export payroll and headcount for the department P&L allocation.
- Export the ARR / MRR schedule from the billing platform for the KPI dashboard.

Now you have a clean ledger. Move to `management-accounts-template.md`.

## Common close blockers

| Symptom | Usual cause | Fix |
|---------|-------------|-----|
| Bank won't reconcile | Unposted fees, FX rounding, duplicate transactions | Post fees, use the FX adjustment account, find duplicates |
| VAT control variance | Posting to the wrong VAT code | Run a VAT transaction report, re-code outliers |
| Deferred revenue wrong | Billing platform not syncing | Manual journal to true up, then fix the integration |
| Payroll journal missing | Payroll cutoff ≠ ledger cutoff | Post an accrual for the earned-not-paid portion |
| AR showing negative | Unapplied customer credit | Allocate the credit to the open invoice |
| AP showing negative | Supplier refund posted as a bill | Reclass as a credit note |

## If the ledger is on cash basis

Management accounts on cash basis miss timing. Post accrual adjustments before reporting:

- Accrue unbilled revenue (services delivered but not invoiced).
- Accrue unpaid expenses (bills received after month-end relating to the period).
- Capitalise and amortise prepayments (don't expense annual prepaid items in the month paid).
- Defer and release subscription revenue over the service period.

Flag to the user that the management accounts are accrual-adjusted from a cash-basis ledger. It affects prior-period comparatives unless the same adjustments were made historically.
