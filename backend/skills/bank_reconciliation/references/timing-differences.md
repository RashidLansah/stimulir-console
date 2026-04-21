# Timing differences

Items that legitimately appear in the books but not yet on the bank, or on the bank but not yet in the books, because of the time gap between initiating a payment and the bank posting it. These are the core reason a bank reconciliation is needed at all — the book balance and bank balance disagree even when both are correct.

## Uncleared cheques (book entry, no bank)

A cheque written by the entity (outbound) sits in the ledger as a payment from the day it's posted, but doesn't appear on the bank statement until the recipient banks it. Typical clearing window: 1-7 business days for domestic cheques.

### Handling during the period

- Ledger shows the cheque payment dated `<ISSUE_DATE>`
- Bank shows nothing yet
- Classify as **outstanding cheque**, carry forward on the reconciliation as a book-only deduction

On the reconciliation report:

```
Ledger closing balance          X
Less: outstanding cheques      (Y)
Add: in-transit deposits        Z
= Reconciled bank balance       W   ← must equal bank statement closing
```

### Aging the outstanding cheque list

Every period, produce an aging of outstanding cheques:

| Age | Action |
|-----|--------|
| 0-14 days | Normal, carry forward |
| 15-90 days | Normal for some counterparties (HMRC, slow payers); flag to user |
| 91-180 days | Chase — the payee may have lost the cheque or be sitting on it |
| >180 days | **Stale** — UK banks typically refuse cheques over 6 months old |

### Stale cheque write-back policy

Once a cheque is stale:

1. Confirm with the user whether to void and reissue or void without replacement
2. Post a journal: DR Bank / CR original expense (or payable) — reverses the original payment
3. If reissuing: post a fresh cheque and a fresh payment entry with a new cheque number
4. Record a narrative on both entries linking them: `STALE_CHEQUE_WRITE_BACK of <ORIGINAL_CHEQUE_NUMBER>`

**Do not simply delete the original ledger entry** — that breaks the audit trail. Always reverse with a journal dated in the current open period.

### Cheques are dying (UK)

Faster Payments settles in seconds for domestic payments. For most SMEs incorporated after ~2015, actual paper cheques are <1% of payment volume. The "uncleared cheque" bucket in a modern UK reconciliation is more likely to be:

- Genuine paper cheques to HMRC or elderly suppliers who insist on them
- Counter withdrawals / deposits where the paying-in slip takes a day to process
- A cheque labelled as such in the ledger but actually issued as BACS (common data-entry error — check with user)

## Deposits in transit (bank entry pending, or book entry not yet cleared)

A deposit recorded in the books but not yet on the bank statement. In modern UK banking with Faster Payments this is rare for cash payments in — they're instant. Most "in-transit" items now are:

- **Stripe / GoCardless settlement lag** — sale posted day 0, payout hits bank day 2-3 for Stripe, day 3-5 for GoCardless. See § Payment processor settlement lag below.
- **Cheque paid in at a branch** — takes 1-2 business days to clear
- **Card settlement** — a card sale today settles to the merchant account tomorrow
- **Cross-border receipts** — SWIFT wires can take 1-5 business days

### Handling

- Classify as **deposit in transit** or **settlement in progress**
- Carry forward as a book-side item that increases the reconciled bank balance
- Age the list — anything >5 business days gets investigated
- Match off when the bank line appears next period

### When "deposit in transit" is actually a problem

If an item sits in-transit for more than 10 business days and isn't Stripe/GoCardless settlement-queued:

- The customer's payment may have bounced silently
- The ledger entry may be a ghost (posted but never actually paid)
- Fraud: a sale was booked to disguise a different movement

Escalate to the user. Don't carry forward indefinitely without a reason.

## Bank-only items (bank entry, no book)

Items the bank processes automatically without an invoice to prompt a ledger entry:

| Type | Action |
|------|--------|
| Bank fees, service charges | Create book entry: DR Bank Charges / CR Bank |
| Interest received | Create book entry: DR Bank / CR Interest Received |
| Interest paid (overdraft) | Create book entry: DR Interest Paid / CR Bank |
| Direct debits to suppliers | Match to existing bill if it exists, else create bill + payment |
| Standing orders | Match to existing recurring journal, else create |
| Card scheme chargebacks | Create book entry reversing the original sale + DR Chargeback Fees |
| Bank corrections / reversals | Investigate before booking — see duplicate-detection.md |

This is the **match-or-create pattern**: try to match to a ledger entry first, fall through to creating one if none exists. Every create needs a category and VAT treatment — offer the user the default and confirm.

## Book-only items (book entry, no bank)

Beyond uncleared cheques, book-only items include:

- **Voided payments** — posted then voided in the ledger; the void should offset the original and both should be reconciled together as a closed pair, not carried as outstanding
- **Duplicate postings** — the same payment entered twice by mistake; one needs voiding (see `unmatched-triage.md`)
- **Timing journal** — e.g. accrued bank fee estimate that will be replaced by the actual bank charge next period

If a book-only item isn't a genuine outstanding cheque or pending deposit, it's usually an error. Investigate rather than carry forward.

## Payment processor settlement lag

Stripe, GoCardless, Square, SumUp, Shopify Payments — all take gross sales in, deduct fees, and payout net to the bank on a schedule. Standard windows:

| Processor | Typical payout window (UK) |
|-----------|----------------------------|
| Stripe | T+2 business days (configurable) |
| GoCardless | T+3-5 business days (direct debit cycle) |
| Square | T+1-2 business days |
| SumUp | T+1-2 business days |
| Shopify Payments | T+3 business days |

Reconcile the processor clearing account separately (see `ledger-integrations.md` § Payment processors). The "in-transit" on the main bank reconciliation is the sum of:

```
Gross sales settled by processor in period
- Processor fees in period
- Processor payouts to bank received in period
= In-transit balance on processor clearing
```

If that in-transit balance matches the processor's dashboard "balance" figure, settlement lag is healthy.

## Pending card transactions (debit card payments out)

Debit card payments show as `pending` on the bank feed for up to 7 days until the merchant claims them. Some Open Banking feeds expose pending lines with a flag, others suppress them entirely.

Rule: **reconcile on posted transactions only**. Pending transactions aren't yet real money movements and will shift. If the user sees a pending transaction in the bank app but you don't see it in the feed, that's expected.

Exception: if a pending transaction has been pending for >14 days, it's usually stuck. Ask the user to check with the merchant.

## Carry-forward discipline

At period close, the outstanding items list has three buckets:

1. **Outstanding cheques** (book-only, carry forward as deduction)
2. **Deposits in transit** (book-only, carry forward as addition)
3. **Processor settlement in progress** (book-only, carry forward as addition)

These three get handed to next period as the opening "outstanding items". When they clear next period, they match off — they never hit the matching engine again as unmatched.

Record each carry-forward item with:
- Ledger line ID
- Amount
- Age (days since original posting)
- Reason bucket
- Expected clearing date (if known)

This list is part of the period-end reconciliation pack.
