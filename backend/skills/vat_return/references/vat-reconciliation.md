# VAT reconciliation (before submitting the 9-box)

Reconciliation is the single biggest source of VAT errors — and the single cheapest thing to fix. Always reconcile before calling `POST /returns`. If you can't make the control accounts agree with the 9-box within pennies, stop and investigate. A wrong return costs more than a one-day delay.

## What you're reconciling

The accounting system carries two VAT control accounts:

- **VAT on sales (output VAT)** — credited when an invoice with VAT is raised, debited when the return is filed.
- **VAT on purchases (input VAT)** — debited when a VAT-bearing bill is entered, credited when the return is filed.

At the end of the period:

- Closing balance of sales control account ≈ Box 1.
- Closing balance of purchases control account ≈ Box 4.
- Sales ledger net totals for the period ≈ Box 6.
- Purchases ledger net totals for the period ≈ Box 7.

Small rounding differences (under £1) are normal from individual-invoice VAT rounding. Anything larger deserves investigation.

## The reconciliation procedure

1. **Pull balances as at the period end date** (not today). Use the accounting system's dated balance report, not the current trial balance.
2. **Reverse out any VAT journal postings** already made for prior returns — the control account should only hold unfiled VAT.
3. **Tie out Box 1** — output VAT control account closing balance. Drill down into the transactions list and spot-check a handful.
4. **Tie out Box 4** — input VAT control account closing balance. Same drill-down.
5. **Tie out Box 6** — sum of net (pre-VAT) sales in the period. Exclude out-of-scope items — see below. Include zero-rated and exempt sales.
6. **Tie out Box 7** — sum of net (pre-VAT) purchases in the period. Exclude out-of-scope items. Include zero-rated purchases.
7. **Cross-check Box 5** — must equal Box 3 − Box 4 to the penny.
8. **Document the reconciliation** — the accounting system should keep a contemporaneous note of any manual adjustments. MTD requires digital links all the way through.

## Common mismatches

### Out-of-scope transactions included in Box 6 / Box 7

"Out of scope" means the transaction has no VAT relevance at all — outside the UK VAT system entirely. Common examples:

- Dividends paid or received
- Wages and salaries
- PAYE/NIC payments to HMRC
- Bank transfers between own accounts
- Loan principal repayments
- Shares issued
- Sales to customers outside the UK (exports are zero-rated, not out-of-scope — watch the distinction)

These should **not** appear in Box 6 or Box 7. If the accounting system is set up with an "Out of scope" or "No VAT" code, filter those out before summing. If it's using "Zero-rated" for out-of-scope transactions by mistake, you'll see Box 6 / Box 7 over-inflated — investigate the VAT-code configuration.

### Reverse-charge double-count

Reverse-charge transactions appear on both the sales AND purchases side — the recipient accounts for the output VAT (Box 1) AND reclaims it as input VAT (Box 4), often netting to zero. Common triggers: CIS domestic reverse charge on construction, imported B2B services, some gold and mobile phone transactions.

**The bug:** the bookkeeper enters the invoice with a 20% VAT code, then also manually posts the reverse-charge journal. Result: Box 1 and Box 4 each overstate by the reverse-charge VAT.

**The fix:** reverse-charge transactions should use a dedicated VAT code (Xero: "Domestic Reverse Charge @ 20% (VAT on Expenses)" etc.) that generates both the output and input VAT entries automatically. No manual journal needed. See `reverse-charge.md`.

### FX rounding on foreign-currency bills

An invoice from a US supplier for $1,000 gets translated to £800 at the invoice date, then paid at £810 a month later. The VAT treatment uses the invoice-date rate; the payment FX gain/loss doesn't affect VAT.

**The bug:** the accounting system revalues the bill at the payment date and adjusts Box 4 retrospectively. Small per-invoice, but compounds over many transactions.

**The fix:** confirm the VAT code on foreign-currency bills uses the invoice-date FX rate (HMRC's monthly published rate, the period spot rate, or the system rate — consistently). Don't let the system "helpfully" revalue.

### Opening-balance carry-overs

The first quarter after migrating accounting systems, or the first quarter after a chart-of-accounts cleanup, often has VAT control account opening balances that don't match what HMRC has. Usually from a prior return where the VAT journal reversed the wrong amount.

**The fix:** trace back to the last clean period. If the user switched from Xero to QuickBooks mid-year, the carry-over is often the culprit. Document it as a one-off adjustment and net-correct on the current return (if under £10k) or file VAT652 (if over) — see `mtd-quarterly-return.md`.

### Partial exemption clawbacks

If the user is partially exempt (makes both taxable and exempt supplies — rental of residential property, financial services, education), input VAT on overheads must be apportioned. The default method is the turnover-based standard method.

**The bug:** the user reclaims 100% of input VAT on overheads instead of the apportioned amount. Box 4 over-claims.

**The fix:** run the partial-exemption calculation. Input VAT directly attributable to taxable supplies is fully reclaimable. Input VAT directly attributable to exempt supplies is irrecoverable. Overheads are apportioned by the taxable-to-total turnover ratio, rounded up to the nearest whole percent. De-minimis rules apply: if total exempt input VAT is under £625/month average AND less than 50% of total input VAT, all exempt VAT is reclaimable. Annual adjustment required at year-end.

Partial exemption is a specialist area — if reconciliation surfaces partial-exemption issues, flag to the user that they may need professional advice.

### Bad debt relief claimed too early

VAT can be reclaimed on bad debts — but only after the debt is 6 months old from the later of the invoice date or the due date, AND written off in the books. Claiming earlier is a mistake.

**The fix:** filter the bad-debt journals and check the age. Adjust Box 4 downwards if premature claims are found.

### Cash accounting mixed with invoice accounting

The cash accounting scheme (see `schemes.md`) accounts for VAT when money moves, not when invoices are raised. If the user is on cash accounting but their accounting system is configured for accrual VAT, the control account balances will be nonsensical.

**The fix:** confirm the scheme (`GET /organisations/vat/{vrn}` returns the scheme) and the accounting software configuration match. If they don't, fix the software configuration before the next return.

## When numbers still don't agree

If reconciliation surfaces a mismatch you can't resolve in the current session:

- **Don't submit.** Submitting a wrong return compounds the problem.
- Report the variance to the user with specific numbers: expected Box 1 £X, control account says £Y, difference £Z.
- Suggest the user get their accountant involved if the variance is over a few hundred pounds.
- If the deadline is imminent and the variance is small and auditable, submit the best-available figure and flag it for next-return adjustment — but only with explicit user consent.

A reconciliation that fails is not a failure of the skill. It's the skill working correctly.
