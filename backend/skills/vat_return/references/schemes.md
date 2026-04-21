# VAT schemes (flat-rate, cash accounting, annual accounting, margin)

Scheme choice affects every return from the effective date onwards. Get it right at registration (VAT1) or change via VAT484 later. This reference covers eligibility, join/leave rules, and trade-offs.

## Standard (accrual) VAT accounting

The default. VAT is accounted for on the **invoice date**, not payment date. Output VAT is due when you raise a sale invoice; input VAT is reclaimable when the bill is entered, regardless of whether the bill is paid.

**Use when:** no special scheme applies, or the business's circumstances don't fit flat-rate / cash accounting / annual accounting.

**Pros:** matches standard accounting, most accounting software defaults to this.

**Cons:** cash-flow mismatch — you owe HMRC for invoices raised but not paid by customers.

## Flat-rate scheme (FRS)

Instead of tracking input VAT on every purchase, the user applies a fixed percentage (industry-dependent, 4%–16.5%) to their VAT-inclusive turnover and pays that to HMRC. Most input VAT on purchases is not separately reclaimable.

### Eligibility

- VAT-taxable turnover (excluding VAT) is expected to be **£150,000 or less** in the next 12 months.
- Not already in another scheme that's incompatible (e.g. can't combine with cash accounting's scheme rules — though flat-rate itself is cash-based).
- Not a tour operator, not connected to another business, and no membership of a VAT group.

### Rate

Depends on the business sector. HMRC publishes a table. Examples:

- IT consultancy: 14.5%
- Accountancy or book-keeping: 14.5%
- Management consultancy: 14%
- Labour-only building or construction: 14.5%
- Catering services: 12.5%
- Retailing food, confectionery, tobacco, newspapers: 4%

### First-year discount

1% off the sector rate for the **first 12 months** from the VAT registration effective date (not the flat-rate join date — so if you register and join flat-rate on day one, you get the discount; if you join flat-rate a year later, you don't).

### Limited Cost Trader (LCT) rule

If total VAT-inclusive spend on **goods** (not services) in the return period is less than:

- 2% of VAT-inclusive turnover, **or**
- £1,000 per year (£250 per quarter),

...the user is classified as a Limited Cost Trader and must use the **16.5% rate** regardless of sector. This effectively kills the scheme for most service-only businesses — 16.5% of 120% gross is 19.8%, basically the same as standard-rate output VAT with no input VAT reclaim.

Goods that **don't** count towards the 2%/£1,000 test: capital items, food/drink for own consumption, fuel for a vehicle, services.

### Input VAT under flat-rate

Can't reclaim input VAT on purchases except:

- **Capital assets over £2,000 including VAT** in a single transaction — reclaim as usual in Box 4. (Separate sale of such assets must go in Box 1 at standard rate, not via the flat rate.)
- Pre-registration input VAT still reclaimable as usual on the first return.

### How it maps to the 9 boxes

- Box 1 = flat-rate % × VAT-inclusive turnover.
- Box 4 = zero (or only the capital-asset VAT if applicable).
- Box 6 = VAT-inclusive turnover (the scheme is the exception to "Box 6 is ex-VAT").
- Box 7 = VAT-exclusive purchases as usual.

This is a common source of first-return-on-flat-rate errors. The accounting system must be configured to know it's on flat-rate.

### When flat-rate pays

Low-cost service businesses where the sector rate is meaningfully below 20%, the LCT rule doesn't apply, and the first-year 1% discount is in effect. Often worth £1,000-£3,000 in year one for small consultancies.

### When flat-rate doesn't pay

LCT-rated businesses. Any business with significant input VAT to reclaim (equipment-heavy, stock-holding retail). Once you hit £230k VAT-inclusive turnover, you must leave.

## Cash accounting scheme

Account for VAT on the **payment date**, not the invoice date. Output VAT is due when the customer pays; input VAT is reclaimable when you pay your supplier.

### Eligibility

- Expected VAT-taxable turnover in the next 12 months is **£1.35 million or less**.
- Tax returns and payments are up to date.
- Not using the flat-rate scheme's special turnover rules (flat-rate is itself cash-based on turnover, so you don't combine them — but the flat-rate scheme handles cash-basis internally).

### Must leave when

VAT-taxable turnover in the previous 12 months exceeds **£1.6 million** (the exit threshold is higher than the entry threshold to prevent churn).

### Pros

- Cash-flow friendly — no need to pay HMRC for output VAT on unpaid invoices.
- Automatic bad-debt relief — if the customer never pays, you never owed the output VAT in the first place.

### Cons

- Can't reclaim input VAT on unpaid bills either — hurts if you're usually on 60-day payment terms with suppliers but get paid in 14 days by customers.
- Adjustment needed on exit: account for VAT on all outstanding debtors/creditors in the exit return.

## Annual accounting scheme

File one return per year instead of four. Pay 9 equal monthly instalments of the estimated annual liability, then a balancing payment with the annual return.

### Eligibility

- Expected VAT-taxable turnover in the next 12 months is **£1.35 million or less**.
- Not a VAT group, not a divisional registration.

### Must leave when

VAT-taxable turnover in the previous 12 months exceeds **£1.6 million**.

### Cadence

- Pay 9 monthly instalments of 10% of the prior year's liability (or HMRC's estimate) from month 4 to month 12 of the accounting year.
- Annual return due **2 months** after the accounting year-end (not 1 month + 7 days).
- Balancing payment due with the return.

### Pros

- One return per year, less administrative load.
- Predictable cash-flow from fixed monthly instalments.

### Cons

- Still need to keep VAT records quarterly-equivalent — HMRC can ask.
- Instalments can be wrong if trading changes significantly year-on-year; may need to ask HMRC to adjust.
- Can combine with flat-rate or cash accounting (but not both).

## Margin schemes

For second-hand goods, works of art, antiques, and collectors' items. VAT is charged only on the **margin** (selling price minus purchase price) rather than the full selling price. Different rules for:

- **Standard margin scheme** — per-item record keeping.
- **Global accounting** — pooled calculation for low-value items.
- **Auctioneers' margin scheme** — specialist.
- **Tour Operators Margin Scheme (TOMS)** — for travel agents / tour operators.

If the user mentions second-hand goods, art, antiques, or travel packages, margin-scheme rules likely apply. These are specialist — summarise the basics and refer to professional advice if the user has meaningful volume.

## How to join / leave a scheme

### Joining at registration

Select the scheme during VAT1 — see `registration.md`.

### Joining later

- Flat-rate: apply via form VAT600 FRS (online or paper). Join date is usually the start of the next VAT period.
- Cash accounting: no application — just start using it from the next VAT period, provided eligible.
- Annual accounting: apply via form VAT600 AA (online or paper). Join date is usually the start of the next accounting year.

### Leaving

- Any scheme: notify HMRC at the point of leaving. Cash accounting: no form, just adjust the next return. Flat-rate: write to HMRC or cancel in the VAT Online account. Annual accounting: similar.
- Compulsory leave when thresholds are exceeded — see each scheme above.

### Checking current scheme

```http
GET {baseUrl}/organisations/vat/{vrn}
Accept: application/vnd.hmrc.1.0+json
```

The response includes the current scheme details. Use this to confirm what the user thinks they're on matches reality before giving scheme-dependent advice.

## Scheme combinations

- **Flat-rate + annual accounting** — allowed. Common for very small service businesses.
- **Cash accounting + annual accounting** — allowed.
- **Flat-rate + cash accounting** — not separately elected; flat-rate is already cash-basis on turnover.
- **Margin scheme + flat-rate** — not allowed for the margin-scheme transactions.

When in doubt, check with the user's accountant before a scheme change — the switch itself is free, but a wrong scheme change can cost a year of returns.
