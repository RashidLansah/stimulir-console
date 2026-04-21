# Unmatched triage

Flow for every line the matcher didn't close. Every unmatched line gets classified into one of five buckets; each bucket has a defined follow-up action. By end of reconciliation there should be zero unmatched lines — every line is either matched, carried forward as an outstanding item, or reversed.

## The five buckets

1. **Bank-only, create book entry** — real money moved, books need catching up
2. **Book-only, outstanding** — genuine timing difference, carry forward
3. **Duplicate** — needs reversing (see `duplicate-detection.md`)
4. **Bank error** — bank needs to correct it; book a suspense entry pending resolution
5. **Needs human** — ambiguous, escalate for decision

## Triage decision tree

For each unmatched line:

```
Is there a corresponding entry on the other side, within ±7 days, ±£0.01?
├─ Yes → it's a match that the engine missed — manual match with match type MANUAL
└─ No → is this a type the bank typically originates?
        ├─ Bank fee / interest / DD / SO → Bank-only, create book entry (§ 1)
        ├─ Stripe / GoCardless payout / card settlement → Bank-only, match to processor clearing
        ├─ Unknown credit → Needs human (§ 5) — don't guess where money came from
        └─ Unknown debit → Needs human — but first check for fraud signals (see below)

Is this a ledger entry with no bank line?
├─ Recent outbound cheque → Book-only, outstanding (§ 2)
├─ Recent customer receipt not yet cleared → Book-only, outstanding (settlement lag)
├─ Aged >90 days outbound → investigate: lost cheque, cancelled, paid a different way
├─ Aged >180 days outbound → stale cheque write-back (see timing-differences.md)
├─ Voided/reversed already → reconciled as closed pair, not outstanding
└─ Anything else → Needs human
```

## Bucket 1 — Bank-only, create book entry

For bank fees, interest, direct debits, standing orders, scheme chargebacks — categorise and create a ledger entry, then reconcile.

### Categorisation defaults

| Bank line pattern | Default category | VAT treatment |
|-------------------|------------------|---------------|
| `SERVICE CHARGE` / `MONTHLY FEE` / `ACCOUNT FEE` | Bank Charges | Exempt |
| `INTEREST PAID` | Interest Paid | Exempt |
| `INTEREST EARNED` | Interest Received | Exempt |
| `CHAPS FEE` / `FASTER PAYMENT FEE` | Bank Charges | Exempt |
| `CARD FEE` | Bank Charges | Exempt (card scheme fees usually exempt) |
| `FX CONVERSION FEE` | FX Charges | Exempt |
| DD to HMRC — PAYE | PAYE/NIC Liability | Outside scope |
| DD to HMRC — VAT | VAT Liability | Outside scope |
| DD to HMRC — CT | Corporation Tax Liability | Outside scope |
| DD to utility (Octopus, British Gas, etc.) | Utilities | Standard VAT — check invoice for exact rate |
| DD to subscription (SaaS) | Software & Subscriptions | Standard VAT if UK-supplied, reverse charge if EU B2B |
| Payroll BACS | Net Pay Control | Outside scope |

Always offer the default to the user and let them override. The categorisation drives VAT return accuracy, not just the reconciliation.

### Split lines

A single bank line may need splitting across categories. Example: a supplier DD of £120 that's £100 goods (standard VAT) + £20 delivery (standard VAT) + £0.50 payment processing fee (exempt). Use the ledger's split transaction feature, not separate entries.

## Bucket 2 — Book-only, outstanding

Genuine timing difference. Carry forward. See `timing-differences.md` for the specific aging and write-back rules. Action here is:

1. Tag the ledger line with `OUTSTANDING_ITEM` and a bucket (cheque / deposit-in-transit / processor-lag)
2. Set expected clearing date if known
3. Add to the outstanding items list on the reconciliation report (see `reconciliation-report.md`)
4. Exclude from the "unmatched" count — it's a known-good carry-forward, not an unresolved problem

## Bucket 3 — Duplicate

Follow the reverse-entry workflow in `duplicate-detection.md`. The duplicate and its reversal net to zero, both are reconciled as a closed pair, neither appears on outstanding items.

## Bucket 4 — Bank error

Real cases:

- Bank charged a fee that shouldn't apply (e.g. overseas usage fee on a UK-only transaction)
- Bank duplicated a charge (see `duplicate-detection.md`)
- Bank processed a wrong amount
- Bank processed a chargeback incorrectly
- Phantom credit or debit with no documented cause

Treatment:

1. Post a book entry matching the bank line, using a **Bank Suspense** holding account: DR/CR Bank / CR/DR Bank Suspense
2. Narrative: `SUSPECTED BANK ERROR — <DESCRIPTION>`, with the bank line ID
3. Escalate to the user to raise with the bank (specific case number / reference)
4. When the bank corrects it (usually a reversing credit/debit), match the correction to clear the Bank Suspense

**Never leave a bank error unreconciled.** The ledger needs to mirror what the bank did, even if what the bank did was wrong — the Bank Suspense account is how you record "the bank did this, and we disagree."

### Fraud signals

If a bank line has any of these signals, treat as potential fraud, not a routine error:

- Counterparty the user doesn't recognise
- Card-not-present transaction in a country the business doesn't operate in
- Round-number outbound to a new beneficiary
- Sequence of small test transactions followed by a large one

**Stop the reconciliation. Tell the user to review the specific line(s) with the bank's fraud team.** Don't book the entry until there's a decision on whether it's fraud or legitimate.

## Bucket 5 — Needs human

Lines where the matcher, the categoriser, and the error heuristic all gave up. Typically:

- A receipt from a counterparty not in the ledger's contact list
- A payment out to a counterparty with an unusual reference
- A transaction that could be one of several existing ledger entries and the fuzzy matcher couldn't disambiguate

Treatment:

1. Surface to the user with full context: bank line detail, top 3 candidate ledger matches (if any), suggested categories, any related history
2. Ask a specific question — not "what is this?" but "is this the XYZ invoice from `<COUNTERPARTY>` you raised on `<DATE>`?"
3. Record the user's answer in the audit trail as match type `MANUAL` or category `MANUAL_CATEGORISED`
4. If the user also doesn't know, park the line with a `NEEDS_RESEARCH` tag and carry forward — but **not** into outstanding items. A `NEEDS_RESEARCH` line blocks period lock by default.

## Batch resolution

When there are many unmatched lines, don't go one-by-one. Group them:

- All bank fees from the same bank → bulk-categorise as Bank Charges
- All DDs to the same counterparty → confirm the recurring rule once, auto-categorise all
- All processor payouts → reconcile against the processor clearing balance in one journal, not per payout

A 200-line unreconciled CSV collapses to 20-30 user decisions when grouped properly. Present the groups, not the raw lines.

## Zero-unmatched target

Target state at period close:

```
Unmatched (needs resolution):     0
Carried forward (outstanding):    N  (cheques, in-transit, processor-lag — all aged and accepted)
Suspense (bank error awaiting):   M  (with open cases)
Reconciled:                     100%
```

If unmatched ≠ 0 at the approval gate, **do not lock the period**. Show the user each remaining line and ask for a decision. Zero is the only acceptable number.

The one narrow exception: a single `NEEDS_RESEARCH` line explicitly parked with the user's acknowledgement that they'll resolve it next period. Must be <= materiality threshold, documented with a reason, and cleared by the next period's reconciliation.
