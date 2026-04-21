# Multi-currency and FX gain/loss

Reconciling foreign-currency bank accounts, period-end revaluation, and booking realised and unrealised FX differences. Get this wrong and the P&L moves in ways no one can explain; get it right and the FX line tells a clean story of operational exposure.

## Currency concepts

Three layers, often confused:

- **Transaction currency** — the currency the underlying deal was struck in (e.g. a EUR invoice to an EU customer)
- **Functional currency** — the currency of the primary economic environment the entity operates in (usually the home currency; GBP for a UK Ltd)
- **Presentation currency** — the currency the statutory accounts are presented in (usually equal to functional for SMEs, sometimes different for groups)

For bank reconciliation:

- Each foreign-currency bank account is kept in its **transaction currency** in the ledger
- At period end, the closing balance is **revalued** to functional currency
- The FX difference is booked to a P&L account — Realised FX Gain/Loss for cleared transactions, Unrealised FX Gain/Loss for open balances

UK statutory reference: Companies Act 2006 s395 requires accounts to be prepared in a currency determined under FRS 102 / IFRS — for UK SMEs this is typically GBP as functional currency. FRS 102 s30 governs foreign currency translation.

## Base, functional, presentation — pick one and stick to it

Before starting a reconciliation on a foreign-currency account, confirm with the user:

- What is the entity's **functional currency**? (usually GBP for UK Ltd; could be USD for a UK sub of a US group)
- What is the **bank account currency** `<ISO_CCY>`? (the account's own denomination)
- Are you revaluing in this reconciliation, or is revaluation a separate period-end journal?

Revaluation is **usually a period-end journal**, run once after all transactions are posted. Some ledgers (Xero Multicurrency, QBO Global) do this automatically on period close. Others (FreeAgent, some Jenesys configs) require a manual journal.

## FX rate sources

Pick one and stick to it across all reconciliations:

- **ECB reference rates** — daily end-of-day, published ~16:00 CET. Good default for EUR-denominated reporting.
- **Bank of England daily spot rates** — published end-of-day. Standard for GBP-functional UK entities.
- **HMRC monthly / yearly rates** — simplified for VAT and CT; acceptable for small entities but loses precision
- **Provider rate** — the actual rate your bank or payment provider used (OFX, Revolut, Wise). Use this for *realised* FX on individual transactions because it's what actually hit the account.
- **xe.com / Open Exchange Rates** — market data providers; convenient but pick a specific cut (midpoint, bid, ask) and document it

Record the rate source per journal. Mixing sources across a period creates unexplainable variances.

## Realised vs unrealised FX

### Realised FX (on settlement)

When a foreign-currency transaction **clears** — the invoice is paid, the bill is settled, the cash has moved — realise the FX gain or loss.

Example: UK entity (GBP functional), issues EUR invoice on `<INVOICE_DATE>` for €10,000 at rate 0.8500 → booked as £8,500 receivable. Customer pays €10,000 on `<PAYMENT_DATE>` at rate 0.8700 → £8,700 cash received.

```
DR EUR Bank                 £8,700   (at payment-date rate)
  CR EUR Debtors            £8,500   (clears original receivable)
  CR Realised FX Gain         £200   (P&L line)
```

Realised FX is **locked in** — the cash has moved at the actual rate.

### Unrealised FX (period-end revaluation)

At period end, any **open** foreign-currency balance is revalued at the period-end spot rate. The difference goes to Unrealised FX Gain/Loss.

Example: EUR bank account has closing balance €5,000. Original postings averaged rate 0.8600 → carrying value £4,300. Period-end rate 0.8750 → revalued to £4,375.

```
DR EUR Bank                   £75
  CR Unrealised FX Gain       £75
```

Unrealised FX is **temporary** — next period's revaluation reverses this and books a fresh one. Some ledgers handle this automatically as "reversing journals" on the first day of the new period. Others require a manual reversal. Confirm the ledger's behaviour — see `ledger-integrations.md`.

### Accounts to use

- `Realised FX Gain/Loss` — P&L, above operating profit or below depending on materiality and policy
- `Unrealised FX Gain/Loss` — P&L, usually grouped with realised
- Some groups separate translation FX (for foreign subsidiaries) from transaction FX — that's FRS 102 s30 territory and out of scope for bank reconciliation

## Bank reconciliation on a foreign-currency account

The reconciliation runs **in transaction currency** (`<ISO_CCY>`), not functional. You reconcile EUR to EUR, USD to USD. Only after the reconciliation is tight do you worry about the functional-currency revaluation.

Sequence:

1. Match bank lines to ledger lines in `<ISO_CCY>`. Amounts must tie in transaction currency exactly.
2. Identify outstanding items in `<ISO_CCY>`.
3. Verify the reconciled identity in `<ISO_CCY>`: ledger closing + outstanding = bank closing.
4. Only now translate the bank closing balance at period-end rate to functional currency.
5. Compare to the ledger's functional-currency carrying value. The difference is the revaluation.
6. Post the revaluation journal (DR/CR Bank, DR/CR Unrealised FX).

**Do not try to match on functional-currency amounts.** The bank line is in EUR at one rate; the ledger line is in GBP at another rate; they'll never tie. Always match in the transaction currency.

## Bank's conversion lines

Some multi-currency accounts (Wise, Revolut Business, HSBC FCA) handle FX conversions internally and show them as paired lines:

```
EUR Balance: -€1,000.00   Conversion out
GBP Balance: +£860.00     Conversion in, rate 0.8600
```

Treat as two matched bank lines on two accounts with the FX conversion rate captured on the journal. The £860 realised corresponds to the €1,000 at the conversion rate — any deviation from the original carrying rate is realised FX.

Wise in particular exports these as separate rows in each currency's CSV — make sure both sides get reconciled on their respective account reconciliations and the FX pair ties.

## Rounding in multi-currency

- Banks almost universally use **banker's rounding (HALF_EVEN)** on FX amounts
- Ledgers often use **HALF_UP** (the "normal" rounding learned in school)
- The two disagree on the .5 edge case: HALF_EVEN of 0.125 rounds to 0.12, HALF_UP rounds to 0.13

Effect: on a high-volume multi-currency account, aggregate rounding differences can accumulate to a few pence per month. The ±£0.01 tolerance from `matching-logic.md` absorbs per-line rounding. Aggregate rounding >£0.10 on an entire period is usually **not** rounding — it's a rate mismatch or a missed line.

## Companies Act 2006 s395 / FRS 102 s30 essentials

For UK Ltd statutory accounts:

- Functional currency is an accounting policy choice documented in the notes
- Year-end balance sheet: non-monetary items at historical rate, monetary items (bank, debtors, creditors, loans) at closing rate
- P&L: transactions translated at transaction-date rate, or a monthly average if immaterial
- Cumulative translation differences for foreign operations go to a separate reserve (Other Comprehensive Income), not P&L

For the bank reconciliation skill: these rules matter because the period-end revaluation we book **is** the s30 application on the bank balance. Don't describe the journal as a reconciliation adjustment; describe it as an FRS 102 s30 translation.

## Common mistakes to avoid

- **Don't revalue inside the period.** Revaluation is once per period, at the end. Revaluing mid-period double-counts.
- **Don't match across currencies.** A EUR bank line never matches a GBP ledger line directly.
- **Don't reuse last period's rate.** Period-end revaluation uses period-end spot, not prior period's spot.
- **Don't forget the reversal.** Unrealised FX from last period needs reversing before this period's revaluation, otherwise you're accumulating phantom gain/loss.
- **Don't book realised FX on a mid-flight invoice.** Realised only happens on settlement — partial payment splits the realised portion across multiple events.
