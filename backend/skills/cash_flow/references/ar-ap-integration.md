# AR / AP integration

The forecast's accuracy on receipts and disbursements depends on how invoice-level data is folded into week or month buckets. Re-read the "Collection probability by ageing bucket" section of `SKILL.md` before starting.

## Inputs needed from the ledger

Export from Jenesys / Xero / QuickBooks / Sage:

### AR ageing export
Per open invoice:
- `invoice_id`, `customer_id`, `customer_name`
- `invoice_date`, `invoice_due_date`, `invoice_amount`, `invoice_currency`
- `amount_outstanding`
- `ageing_bucket` — derived or pre-computed
- `payment_terms` — e.g. `Net 30`, `Net 60`

### AP ageing export
Per open bill:
- `bill_id`, `supplier_id`, `supplier_name`
- `bill_date`, `bill_due_date`, `bill_amount`, `bill_currency`
- `amount_outstanding`
- `supplier_payment_terms` — from supplier master or the bill itself

## Collection probability by ageing bucket

Default starting probabilities for a healthy UK SMB AR book. **Calibrate per customer** before applying blindly — these are the starting point, not ground truth.

| Ageing bucket | Collection probability | Expected collection timing (from forecast start) |
|---------------|------------------------|-------------------------------------------------|
| Current — not yet due | 95% | On due date |
| 0-30 days overdue | 90% | Within 2 weeks |
| 31-60 days overdue | 75% | Within 4 weeks |
| 61-90 days overdue | 55% | Within 8 weeks |
| 91-120 days overdue | 35% | Within 12 weeks |
| 120+ days overdue | 15% | Not within horizon (treat as recovery) |

Expected weekly receipt from a given invoice:
```
expected_receipt = amount_outstanding × collection_probability
booked to: expected_collection_week
```

For material customers (top 5 by AR balance), override the bucket default with customer-specific history. A large corporate paying at 60+3 days on every invoice deserves a customer-specific rule, not a bucket default.

## Calibrating per customer

Method:

1. Pull the last 12 months of paid invoices per top-5 customer.
2. For each, compute `days_late = payment_date - due_date`.
3. Distribution: median, 75th percentile, max.
4. Model the customer on the median; add a conservative buffer toward the 75th if the customer is trending worse.

Outcomes typically cluster:

- **Reliable payers** — pay on or before due date. Model at bucket defaults, or even above (98% current bucket).
- **Structurally late** — pay 20-30 days late by policy. Shift expected collection forward by 4 weeks regardless of ageing bucket.
- **Deteriorating payers** — trending later over time. Drop one probability tier and watch.
- **Distressed** — 90+ days overdue with no recent payment. Treat as recovery, book at 15% with long tail.

Document the override in the assumptions sheet so the next forecast rebuild doesn't forget.

## Supplier payment policy

Disbursements are easier to model than receipts because they're the company's own policy. Default assumptions:

- Pay supplier on `bill_date + payment_terms_days` (e.g. Net 30 → 30 days after bill date).
- Round to nearest weekly payment run if the company runs weekly payments.
- Monthly direct debits (subscriptions, insurance) on their contract date.
- Overdue bills (AP ageing >0 days) — escalate to user; either the company has disputed, is stretching, or is in genuine trouble.

Supplier categories worth modelling separately:

- **Critical suppliers** — losing them stops operations (hosting, core SaaS). Never stretch. Pay on time always.
- **Discretionary suppliers** — professional services, consultants. Can be stretched 1-2 weeks without relationship damage.
- **HMRC** — non-negotiable deadlines. See `hmrc-deadlines-in-forecast.md`. Never stretch.
- **Landlord** — contractual date. Late rent triggers lease clauses; don't stretch.
- **Payroll** — pay on time, always. Late payroll is a legal breach and destroys morale.

## Early payment discounts

Some customers offer discounts for early settlement (or the company can offer them to its customers). Typical structure: `2/10 Net 30` — 2% discount if paid within 10 days, otherwise due in 30.

NPV-positive test (for offering to customers):
```
discount_cost = discount_rate × invoice_amount
interest_cost_saved = invoice_amount × (20 / 365) × annual_cost_of_capital
offer if: discount_cost < interest_cost_saved + late_payment_risk_adjustment
```

A 2% discount to pull payment forward by 20 days is equivalent to an annualised financing cost of `2% × (365 / 20) = 36.5%` — very expensive financing. Only offer when the alternative is overdraft at similar or higher cost, or when avoiding non-payment risk.

The same maths applies inversely when suppliers offer the discount to the company. Take the discount only if the opportunity cost of cash is below the implicit rate.

## Modelling new invoicing

New sales during the forecast horizon also generate AR and therefore future receipts. Model flow:

1. **Invoicing plan** — monthly revenue forecast converted to invoicing schedule.
2. **Collection lag** — apply the blended DSO to lag new invoices to receipts.
3. **Apply probability** — for new invoices, use the "Current" bucket probability (95%) since they're not yet overdue.

Example: a £50k contract signed in M01, invoiced M01 on Net 30, expected receipt M02 at 95% = £47,500 booked in M02. Remaining 5% goes to M03 or M04 depending on customer class.

## AR write-offs

Invoices aged 120+ days with no collection activity are candidates for write-off:

- Don't include in receipts (book at 15% if recovery is plausible, 0% otherwise).
- Flag to user for P&L write-off decision — write-offs hit P&L but don't affect cash (cash is already missing).
- Keep a separate "recovery" line for cash that genuinely arrives on previously-written-off invoices — it's a pleasant surprise, not a plan.

## Worked slice — AR probability-weighted receipts

AR ageing for a B2B services company at forecast start:

| Customer | Current | 0-30 | 31-60 | 61-90 | 91-120 | 120+ |
|----------|---------|------|-------|-------|--------|------|
| Customer A (top 5, reliable) | 24,000 | 0 | 0 | 0 | 0 | 0 |
| Customer B (top 5, late) | 18,000 | 12,000 | 0 | 0 | 0 | 0 |
| Customer C (mid, reliable) | 8,000 | 0 | 0 | 0 | 0 | 0 |
| Customer D (mid, distressed) | 0 | 0 | 0 | 6,000 | 0 | 4,000 |
| Long tail | 14,500 | 7,800 | 3,200 | 1,400 | 800 | 500 |
| **Total** | **64,500** | **19,800** | **3,200** | **7,400** | **800** | **4,500** |

Probability-weighted expected receipts within 12 weeks:

| Bucket | Total | × Prob | Expected | Timing |
|--------|-------|--------|----------|--------|
| Current | 64,500 | 95% | 61,275 | Per customer due dates |
| 0-30 | 19,800 | 90% | 17,820 | W01-W02 |
| 31-60 | 3,200 | 75% | 2,400 | W02-W04 |
| 61-90 | 7,400 | 55% (→ override D to 40%) | 3,920 | W04-W08 |
| 91-120 | 800 | 35% | 280 | W08-W12 |
| 120+ | 4,500 | 15% | 675 | Out of horizon |
| **Total** | **100,200** | — | **86,370** | — |

£86,370 of the £100,200 gross AR is expected in within 12 weeks. The remaining £13,830 either slips out of horizon, gets written off, or eventually lands as recovery.

## Common failure modes

- **Modelling gross AR as receipts** — booking £100k AR as £100k cash ignores collection risk. Always probability-weight.
- **Applying bucket defaults to material customers** — overrides for top-5 by balance are mandatory, not optional.
- **Missing new invoicing** — the forecast has 12 months of revenue but only current AR as receipts; by M06 the cash has nowhere to come from. Model new invoicing separately with collection lag.
- **Ignoring customer distress signals** — a customer that missed one payment is a yellow flag; two in a row is red. Override probability downward the instant the pattern appears, don't wait for the bucket to shift.
- **Stretching AP in base case** — if the company is stretching suppliers, that's either a deliberate cash lever (model as a scenario) or a problem (flag it). Not a silent base-case assumption.
