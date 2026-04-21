# Matching logic

Rules for turning a bank statement line and a ledger line into a reconciled pair. Re-read the "Audit trail is the deliverable, not the match" section of `SKILL.md` — every match needs an ID-to-ID link and a match type, not just a tick.

## Match types, in order of confidence

Run them in this order. A higher-confidence match beats a lower one — once a line is matched, remove it from the candidate pool.

### 1. Exact match

Bank line and ledger line agree on all of:

- Amount (to the minor unit, e.g. pence)
- Date (same calendar date in the entity's local timezone)
- Counterparty reference (bank's `counterparty_name` or `reference` field equals the ledger's `contact_name` or `reference`)

Auto-reconcile with match type `EXACT`. No human review needed. This is typically 70-90% of lines for an SME on mainstream banks.

### 2. Amount + date fuzzy

Amount and date agree, counterparty reference differs (e.g. bank shows `AMZN MKTPLACE`, ledger shows `Amazon UK Services Ltd`). Auto-reconcile only if:

- There is exactly **one** candidate on each side
- The amounts agree to the minor unit
- The dates agree within ±1 business day

Match type `FUZZY_DATE_AMOUNT`. If multiple candidates exist, fall through to manual review — never guess.

### 3. Amount only, with rounding tolerance

Amounts agree to within **±£0.01** (or ±`<ISO_CCY> 0.01`) on a single line, dates within ±2 business days. This catches:

- FX conversion rounding (bank rounds HALF_EVEN, ledger rounds HALF_UP — see `multi-currency-fx.md`)
- Card processor rounding on split payments
- Manual ledger entries typed with a penny off

Match type `FUZZY_ROUNDING`. The ±1 penny tolerance is per-match, **not cumulative across the reconciliation** — see `SKILL.md` § The reconciled identity is non-negotiable.

### 4. Cheque match (date ±7 days)

Cheques clear on the bank's timeline, not the writer's. A cheque written on `<DATE>` may clear 1-7 business days later. For cheque matching:

- Match on cheque number (usually in the bank's `reference` or `description` field as `CHQ 001234`)
- Amount must be exact
- Date tolerance is **±7 calendar days** (drop to ±2 for Faster Payments, keep ±7 for cheques only)

Match type `CHEQUE`. Cheques older than 6 months that never cleared go to the stale-cheque write-back — see `timing-differences.md`.

### 5. Recurring pattern match (auto-reconcile)

Standing orders, direct debits, subscription charges, payroll BACS — these repeat on a predictable schedule with a stable counterparty. Once the user has confirmed a recurring pattern (e.g. "HMRC PAYE DD on the 22nd of every month, £`<AMOUNT>`"), auto-reconcile all future occurrences without asking.

Detection heuristic: same counterparty + amount within ±5% + appears at least 3 times in the trailing 12 months on a monthly / weekly / quarterly cadence. Surface the first detection to the user and ask to confirm the rule before auto-applying.

Match type `RECURRING`. Store the rule as `<RECURRING_RULE_ID>` in the ledger's reconciliation config so it persists across periods.

### 6. Split match (one-to-many)

Some bank lines correspond to multiple ledger entries or vice versa. Common cases:

- A single batch payment to a payroll bureau covers 20 employee salary journals
- A single Stripe payout covers hundreds of sales lines and a fees line
- An expense reimbursement covers multiple receipts

Match type `SPLIT`. The total of the N side must equal the single on the other side to the penny. If it doesn't, **don't split** — investigate.

Ledger-specific support:

- Xero: "Match" tab → "Find & Match" → tick multiple invoices
- QBO: the reconcile screen doesn't natively split — match through the "Receive payment" flow first, then reconcile the aggregate
- FreeAgent: "Explain transaction" → "More than one thing"
- Jenesys: `POST /api/v1/reconciliations/split` with an array of ledger line IDs

### 7. Manual match (human-selected)

Last resort. A human operator picks both sides. Match type `MANUAL`. Record the operator's identity in the audit trail. This is the bucket for genuinely ambiguous cases — don't use it as a lazy fallback for things the fuzzy matcher could handle.

## Tolerances summary

| Dimension | Tolerance | Applies to |
|-----------|-----------|------------|
| Amount | Exact | Exact match |
| Amount | ±£0.01 | Rounding fuzzy |
| Amount | ±5% | Recurring pattern detection only |
| Date | Exact | Exact match |
| Date | ±1 business day | Date fuzzy |
| Date | ±2 business days | Rounding fuzzy |
| Date | ±7 calendar days | Cheques |
| Split total | Exact | Split match |

## Candidate pool scoping

Match across the current period plus a "bleed window" on either side:

- **7 days before period start** — catches in-transit items from the prior period that cleared just after the cutoff
- **10 business days after period end** — catches items posted on the last day that cleared in the next period

Anything outside that window is not a candidate for this period's match, but it does surface as an outstanding item carried forward. See `timing-differences.md`.

## Counterparty normalisation

Before running fuzzy matches, normalise both sides:

- Strip common prefixes/suffixes: `LTD`, `LIMITED`, `LLP`, `PLC`, `INC`, `GMBH`
- Strip card processor wrappers: `SQ *`, `PAYPAL *`, `STRIPE *`, `GOCARDLESS`
- Normalise casing and whitespace
- Strip reference numbers inside the counterparty string (`AMAZON EU-12345`, `UBER 14 MAR`)

Keep the raw original alongside the normalised form — the audit trail wants what the bank actually showed.

## What not to auto-match

Do not auto-match, even on exact amount + date:

- Round-number amounts with no reference (`£1,000.00` with description `TRANSFER`) — too many false positives across director's loan, intercompany, cash top-up
- Reversals (negative and positive of the same amount on same day) — these often represent a failed payment + retry, not a real offset; handle in `unmatched-triage.md`
- Lines flagged `BANK_CORRECTION` or `REVERSAL_OF` in the feed — always human review

## What to do when no match exists

Fall through to `references/unmatched-triage.md`. Do not force a match to make the numbers tie — a forced match hides the real issue and creates a bigger problem next period.
