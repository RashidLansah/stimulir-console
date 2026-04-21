# Statement ingestion

How to get a bank statement into the reconciliation engine. API-first where possible; file fallback where not. Re-read `SKILL.md` § Never handle banking credentials — the user owns the auth wall.

## Preferred: Open Banking AISP feed

PSD2 gives every EU/UK authorised bank an obligation to expose a read-only transaction feed to licensed Account Information Service Providers. Use one of:

- **TrueLayer Data API** — UK + EU coverage, good for Tier 1 banks and challenger banks
- **Plaid** — broader US + UK + EU coverage, good for multi-region entities
- **Yapily / TrueLayer / Tink** — direct TPP connections
- **Direct PSD2 connection** — if the entity holds its own TPP licence (rare for SMEs, common for fintech product builds)

### Fetch pattern

```
GET <TPP_BASE>/accounts/<ACCOUNT_ID>/transactions
  ?from=<PERIOD_START>
  &to=<PERIOD_END>
Authorization: Bearer <TPP_ACCESS_TOKEN>
```

Response fields normalised across providers:

- `transaction_id` — stable identifier, use as `<BANK_STATEMENT_LINE_ID>`
- `booking_date` / `value_date` — booking is when the bank posted it, value is when funds cleared. Reconcile on `booking_date`.
- `amount` with sign convention (positive = credit to the account, negative = debit from it — confirm per provider)
- `currency` — ISO 4217 3-letter code
- `counterparty_name` / `counterparty_account` — often partial, sometimes only BIC + masked IBAN
- `reference` — free-text reference from the payer
- `merchant_category_code` — ISO 18245 MCC for card transactions
- `balance_after` — running balance; use this to verify feed completeness (no gaps)

### PSD2 SCA and re-consent

SCA (Strong Customer Authentication) is required:

- On initial consent — the user redirects to their bank, authenticates, authorises the AISP, redirects back
- Every 90 days — re-consent required under PSD2 RTS Article 10
- On any change to consent scope

When the consent is expiring or has expired:

- The TPP returns `401 consent_expired` or `403 sca_required`
- **Pause reconciliation and tell the user explicitly:** "The Open Banking consent for `<BANK_ID>` has expired. I'll pause here. Please complete the re-consent flow in your TPP dashboard (link below) and tell me when you're back."
- The re-consent redirect goes through the bank's own UI — never type credentials on the user's behalf.
- Once re-consented, refresh the `<TPP_ACCESS_TOKEN>` and resume.

### Feed completeness check

Before trusting the feed:

1. Pull `balance_before` on the first line of the period (should equal prior period closing balance)
2. Pull `balance_after` on the last line of the period (should equal bank statement closing balance)
3. For each line, verify `balance_before(line n) == balance_after(line n-1)` — gap detection

If there's a gap, the feed has dropped lines. Common causes:

- Bank outage during the gap window
- Consent re-granted mid-period and the TPP didn't backfill
- The account type isn't fully supported by the TPP (some savings products and credit cards are partial feeds)

Fall back to CSV upload for the affected window.

## Fallback: CSV upload

Every UK bank produces a CSV export, and every UK bank does it slightly differently. Canonicalise before matching.

### UK bank CSV quirks (partial list)

| Bank | Date format | Amount convention | Header row | Quirks |
|------|-------------|-------------------|------------|--------|
| Barclays | `DD/MM/YYYY` | Single `Amount` column, signed | Yes | UTF-8 with BOM — strip before parsing |
| HSBC | `DD/MM/YYYY` | Separate `Debit`/`Credit` columns, unsigned | Yes | Reference column often truncated to 18 chars |
| NatWest / RBS | `DD/MM/YYYY` | `Value` column signed | Yes | Balance column sometimes blank on pending |
| Lloyds | `DD/MM/YYYY` | Separate `Debit`/`Credit` | Yes | Trailing summary row with account totals — skip it |
| Santander | `DD/MM/YYYY` | Signed `Amount` | Yes | Encoding is Windows-1252, not UTF-8 — mojibake if parsed as UTF-8 |
| Starling | `DD/MM/YYYY` | Signed `Amount` | Yes | Rich counterparty and reference data — closest to Open Banking quality |
| Monzo | `YYYY-MM-DD` | Signed `Amount` | Yes | Includes `Category`, `Notes`, `Receipt` columns |
| Revolut | `DD/MM/YYYY HH:MM:SS` | Signed `Amount` | Yes | Per-currency CSV — one file per `<ISO_CCY>` |
| Tide | `DD/MM/YYYY` | Separate `Paid In`/`Paid Out` | Yes | Reference in both `Reference` and `Description` — dedupe |
| Wise | `YYYY-MM-DD` | Multiple currency columns | Yes | Statement per balance; FX conversions shown as two lines |

### CSV canonicalisation pipeline

1. **Detect encoding.** Read first 4 bytes — BOM? Parse as UTF-8 with BOM. No BOM and high-byte chars? Try Windows-1252.
2. **Detect date format.** Sample 20 rows; if any day-value >12, it's `DD/MM`; if any day-value >31 entirely, something's wrong.
3. **Detect amount convention.** Single `Amount` column → signed. Separate `Debit`/`Credit` → compute `amount = credit - debit`. `Paid In`/`Paid Out` → same.
4. **Normalise to canonical schema:**
   ```
   statement_line_id (hash of date + amount + running_balance + description)
   booking_date (ISO 8601)
   amount (signed, positive = credit)
   currency (ISO 4217)
   counterparty_name
   reference
   balance_after
   raw_row (original CSV row for audit)
   ```
5. **Verify running balance.** Same gap check as Open Banking.

### CSV trap: trailing summary rows

Several UK banks append a summary row at the end of the CSV with account totals. If you parse it as a transaction line, you'll double-count. Detect by:

- Description contains `Balance` / `Total` / `Summary`
- Date column is blank
- Amount column is blank

Skip these rows but log that they were found (confirms you reached the end of file).

## Fallback: OFX / QIF

**OFX** (Open Financial Exchange) — XML-based, richer than CSV, carries structured `<FITID>` transaction IDs that survive as `<BANK_STATEMENT_LINE_ID>`. Preferred over CSV when the bank offers both. UK banks producing OFX: most major high street banks, though the files are often v1.x SGML-flavoured rather than v2.x XML — parse with a tolerant OFX library.

**QIF** (Quicken Interchange Format) — legacy, flat-text. Dates are ambiguous (`!Type:Bank` header, dates formatted per local settings). Only use if nothing else is available, and always sanity-check a handful of lines against the bank portal.

## Fallback: MT940 SWIFT

Legacy business banking on HSBCnet, Barclays.Net corporate portal, and most Eurozone corporate banks. MT940 is a structured SWIFT message:

```
:20:STMT-<SEQUENCE>
:25:<ACCOUNT_ID>
:28C:<STATEMENT_NUMBER>/<SEQUENCE>
:60F:C<YYMMDD><ISO_CCY><OPENING_BALANCE>
:61:<DATE><DATE_ENTRY><DC><AMOUNT><TYPE>//<BANK_REF>
:86:<FREE_TEXT_NARRATIVE>
:62F:C<YYMMDD><ISO_CCY><CLOSING_BALANCE>
```

Key fields:

- `:60F:` opening balance — verify against prior period
- `:61:` transaction — one per line; `<DC>` is `C`/`D`/`RC`/`RD` (regular credit/debit, reversal credit/debit)
- `:86:` narrative — free-text; parse for structured subfields where possible (many banks embed `?20`-prefixed fields for counterparty)
- `:62F:` closing balance — verify against period-end expectation

Parse with a dedicated MT940 library. The spec tolerates a lot of vendor-specific deviation — hand-rolling a parser always breaks on a new bank.

## Ingestion sanity checks

Before passing the ingested statement to the matcher, verify:

- [ ] Opening balance matches prior period closing (reconciled book balance)
- [ ] Closing balance matches the bank's own statement closing figure (if available)
- [ ] Running balance is monotonic under transaction order (no gaps)
- [ ] No duplicate `<BANK_STATEMENT_LINE_ID>` within the period
- [ ] All currencies in the statement match the expected `<ISO_CCY>` for the account
- [ ] No lines dated outside `<PERIOD_START>` to `<PERIOD_END>` + bleed window

If any check fails, stop and tell the user which check failed and what the gap is. Don't try to reconcile a corrupt statement.
