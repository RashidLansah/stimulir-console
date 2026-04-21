# Duplicate detection

Catching duplicate postings, bank errors, and near-identical transactions that represent genuine separate events. The goal is high recall on true duplicates with low false positive rate — a false duplicate call is annoying, a missed duplicate hides a real problem.

## The core heuristic

A pair of transactions is a **suspected duplicate** if all of:

- Same amount (to the penny)
- Same date, or same ±1 business day
- Same counterparty (after normalisation — see `matching-logic.md`)
- Same side of the ledger (both credits or both debits)

Suspected duplicates get flagged to the user before any automatic action. Never auto-void.

## Duplicate locations

Duplicates can exist in three places:

1. **Both on the bank** — the bank charged twice (bank error or merchant double-charge)
2. **Both in the ledger** — the user or upstream system posted twice (data entry error, integration retry, import run twice)
3. **One on each side** — not a duplicate; this is normal, one matches the other. Only flag if two bank lines each appear to match the same single ledger line, or vice versa.

## Duplicates on the bank (bank error or merchant error)

Symptoms:

- Two bank lines, same amount, same counterparty, same day (or adjacent days)
- Ledger only has one matching entry

Action:

1. Match the first bank line to the ledger entry as normal
2. Flag the second bank line as suspected duplicate
3. Escalate to the user: "Barclays shows two charges of £`<AMOUNT>` to `<COUNTERPARTY>` on `<DATE>`. The ledger has one. Is this a duplicate charge to raise with the bank / merchant, or two genuine purchases?"
4. If confirmed as a bank / merchant error:
   - Post a book entry for the duplicated charge pending refund: DR Debtors (name the merchant or bank) / CR Bank
   - The duplicate bank line is now matched to this new debtor entry
   - When the refund arrives, it matches off the debtor
5. If confirmed as two genuine purchases:
   - User adds the second ledger entry
   - Both bank lines now match one ledger entry each

## Duplicates in the ledger (posting error)

Symptoms:

- Two ledger entries, same amount, same counterparty, same day
- Bank only has one matching line

Action:

1. Match the bank line to **one** of the ledger entries (the earlier-posted one by default — record which)
2. Flag the second ledger entry as suspected duplicate
3. Escalate to the user: "The ledger has two postings of £`<AMOUNT>` to `<COUNTERPARTY>` on `<DATE>`. The bank has one. Void the duplicate?"
4. If confirmed as a posting error:
   - **Void via reversing journal, not deletion.** DR/CR the reverse of the duplicate, dated in the current open period, with narrative `REVERSAL of <ORIGINAL_LEDGER_LINE_ID> — duplicate posting`.
   - The original and its reversal net to zero and both are excluded from outstanding items.

**Never delete a posted ledger entry.** Even if it's a duplicate. The audit trail requires the original to stay and a reversal to net it out.

### Common sources of ledger duplicates

- **Integration retry** — Nango / webhook receiver retries after a network error, the first succeeded silently, now there are two
- **Import run twice** — CSV import ran, user thought it failed, ran it again
- **Multiple approval paths** — expense submitted by employee and by manager both
- **Cross-posted** — paid by card, then paid again by bank transfer because the card payment wasn't visible yet in the ledger

## Bank errors (not duplicates, but caught by the same sweep)

While looking for duplicates, also surface:

- **Amount mismatch** — bank shows £`<A>`, ledger has £`<B>`, same counterparty + date, difference >£0.01. Could be a partial payment, a fee taken, a rate change, or a bank error.
- **Wrong counterparty** — an amount that should go to `<COUNTERPARTY_A>` landed at `<COUNTERPARTY_B>`. Fraud or bank error.
- **Phantom credits** — money appears with no corresponding expected receipt. Don't "find" a ledger entry to match — investigate.
- **Missing debit** — a payment you know was made doesn't appear on the bank. Could be a cheque not yet cleared (see `timing-differences.md`) or a bank delay.

## False positives to suppress

Don't flag as duplicate:

- **Recurring same-day payments to the same counterparty** — e.g. multiple parking charges at the same car park on the same day are usually real
- **Processor payout splits** — Stripe can split a payout into two transfers for batching reasons
- **Round-number internal transfers** — `£1,000.00` transfer to savings, then `£1,000.00` transfer back same day, looks like duplicate amount pairs but is clearly labelled as transfers

Use the counterparty's reference field and transaction type to suppress these at detection time rather than flooding the user with flags.

## The three-way match catches duplicates too

For material transactions, the three-way match (bank ↔ ledger ↔ invoice) independently catches duplicates because:

- A duplicate ledger posting typically doesn't have its own invoice — both ledger lines point to the same invoice
- An invoice paid twice (once by card, once by bank transfer) typically has two distinct ledger payments both pointing at one invoice with the paid amount exceeding the invoice total

Flag if `paid_total > invoice_total` on any supplier bill. This is the canonical "paid twice by mistake" signal.

## Duplicate detection scoring

For ambiguous cases, compute a confidence score:

| Signal | Points |
|--------|--------|
| Same amount (exact) | 40 |
| Same amount (±£0.01) | 30 |
| Same date | 25 |
| Same date (±1 day) | 15 |
| Same counterparty (exact normalised) | 25 |
| Same counterparty (fuzzy) | 15 |
| Same reference text | 20 |
| Same MCC / transaction type | 5 |
| Bank flagged as reversal of | 50 |

Thresholds:

- Score ≥ 80 → auto-flag, block reconciliation close until resolved
- Score 50-79 → flag, allow reconciliation close with explicit override
- Score < 50 → silently record for the audit log, no user interruption

## Reverse-entry workflow

When a duplicate is confirmed and needs reversing:

1. Identify the original `<ORIGINAL_LEDGER_LINE_ID>` — the one that stays
2. Identify the duplicate `<DUPLICATE_LEDGER_LINE_ID>` — the one being reversed
3. Post the reversing journal dated in the **current open period** (not the original period, which is closed)
4. Narrative: `REVERSAL of <DUPLICATE_LEDGER_LINE_ID> — confirmed duplicate of <ORIGINAL_LEDGER_LINE_ID>`
5. Mark both duplicate and reversal as reconciled (they net to zero on the bank side)
6. Record the reverse-entry action in the reconciliation audit trail with the approver's name

The original stays on the books untouched. The duplicate and its reversal are a visible pair documenting the correction.

## Period lock considerations

Once a period is locked, back-dated duplicate reversals are disallowed — the reversal must be dated in the current open period. This is **deliberate**: back-dating into a closed period would invalidate prior-period management accounts and any VAT return already submitted.

If a duplicate is only discovered after a period is locked:

- Reverse in the current period, with a narrative linking to the original period
- Flag to the user that the prior period's reconciliation is technically incorrect by the duplicated amount and will be restated in next year's comparatives if material
- For immaterial amounts (below the user's materiality threshold — commonly £100 or 1% of pre-tax profit), the current-period reversal is the end of the story
