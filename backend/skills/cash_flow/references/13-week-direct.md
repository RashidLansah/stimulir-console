# 13-week direct forecast

The 13-week direct forecast is the operating finance lead's primary cash tool. Weekly granularity, every expected receipt and disbursement listed explicitly, rebuilt weekly with actuals rolled in. Re-read the "13 weeks is the standard short-term horizon" and "Collection probability by ageing bucket" sections in `SKILL.md` before building one.

## Why 13 weeks specifically

Thirteen weeks ≈ one quarter. That window always contains:

- The next VAT payment (if VAT-registered).
- At least three monthly PAYE/NIC runs.
- Three monthly payrolls.
- Typically one quarter-end and its associated bonus / commission / customer true-up.

Shorter than 13 weeks and the forecast is a bank-balance tracker. Longer than 13 weeks at weekly granularity and you're fabricating detail — switch to monthly (see `monthly-forecast.md`).

## Inputs required

| Input | Source | Refresh frequency |
|-------|--------|-------------------|
| Opening cash balance (all accounts) | Reconciled bank ledger | Weekly, Monday morning |
| AR ageing by customer | Jenesys / Xero / QuickBooks | Weekly |
| AP ageing by supplier | Same | Weekly |
| Payroll schedule (next 13 pay dates) | Payroll system | On any headcount change |
| Tax calendar disbursements | `hmrc-tax-calendar` | On any VAT/CT assessment |
| Recurring subscription list | Accounting ledger | Monthly |
| Capex plan | Ops / user | Per engagement |
| Signed sales contracts pending invoicing | CRM / user | Weekly |
| Pipeline (weighted, for disclosure only — not in base) | CRM | Weekly |

## Sheet structure

One column per week, 13 columns (`W01`–`W13`) plus an opening column and a rolling total column. Rows grouped into blocks:

1. **Opening cash** (single row)
2. **Receipts**
   - Invoiced AR collections (by ageing bucket, probability-weighted)
   - New invoicing this week → collections lag
   - Other receipts (grants, loan drawdowns, tax refunds, interest)
   - **Total receipts**
3. **Disbursements**
   - Payroll (gross, employer NI, pension — by pay date)
   - Supplier payments (by policy, from AP ageing)
   - Rent / property
   - Recurring subscriptions
   - VAT payment (on exact due date)
   - PAYE/NIC (on 22nd of each month)
   - Corporation Tax (if instalment payer)
   - Capex (by scheduled date)
   - Financing (loan repayments, interest)
   - Other discretionary
   - **Total disbursements**
4. **Net cashflow** (receipts − disbursements)
5. **Closing cash** (opening + net)
6. **Minimum cash this week** (intra-week low point if payroll is mid-week)
7. **Headroom vs covenant / minimum policy balance**

## Timing of receipts — collection probability

Receipts are the hardest row to get right. For each open invoice:

1. Read `invoice_due_date` from the ledger.
2. Assign to an ageing bucket relative to the forecast start date.
3. Apply the bucket's collection probability (see `ar-ap-integration.md`).
4. Assign an expected collection week (bucket default or customer override).
5. Sum `invoice_amount × probability` into the relevant week.

For material customers (top 5 by balance), override the bucket default with history:
- If customer has paid within 10 days of due date for the last 6 invoices, assume week-of-due.
- If customer routinely pays 30 days late (common with larger corporates), shift by 4 weeks.

## Timing of disbursements — policy over history

Disbursements should reflect **written payment policy**, not historical lateness. If the company pays suppliers 30 days from invoice date, schedule the payment 30 days from the invoice date in the AP ageing — even if the actual run has been stretched. If the user wants to model a payment stretch as a cash-management lever, that belongs in a downside scenario (see `scenario-building.md`), not the base case.

Fixed-date disbursements (anchor these first):
- Payroll on the contracted pay date (often 25th or last working day).
- VAT on the 7th of the second month after quarter-end for digital payments.
- PAYE on the 22nd after the tax month (tax month ends 5th).
- Rent on the contracted rent date.
- Loan repayments on contracted dates.

## Weekly rebuild process

A 13-week forecast is a rolling artefact. Every Monday:

1. Drop `W01`, add a new `W13` on the right.
2. Pull fresh opening cash from bank reconciliation.
3. Re-age AR and AP.
4. Update payroll for any headcount change.
5. Roll last week's actuals into a variance line against forecast.
6. Update any known new inputs (signed contract, supplier dispute, tax assessment).
7. Recompute scenarios.

Variance analysis on the closed week is the feedback loop that makes the next week more accurate. A consistent +£X receipts variance probably means collection probability is too conservative for a given customer bucket.

## Common failure modes

- **Forgetting the VAT payment** — 13-week always spans one. Cross-check against `hmrc-tax-calendar` every rebuild.
- **Invoicing revenue as receipts** — revenue is P&L; this is a cashflow. An invoice raised on week 1 with 30-day terms is a receipt on week 5, maybe.
- **Booking pipeline in the base case** — pipeline goes in an upside scenario, never the base. See `scenario-building.md`.
- **Missing intra-week lows** — if payroll lands mid-week and a big customer receipt lands end-of-week, the closing balance looks fine but the company overdraws on Wednesday. Track minimum cash, not just closing cash.
- **Using monthly averages for payroll** — payroll is a single-day disbursement; spreading it evenly hides the cliff.
- **Inventory missing** — product companies need inventory purchase timing modelled, not just AP for existing bills.

## Worked slice — weekly block

```
                              W01      W02      W03      W04
Opening cash                120,000  118,500   96,200  104,800
Receipts
  AR current bucket          12,500    8,000   15,000    6,000
  AR 0-30 overdue             4,200    2,100        0    3,500
  AR 31-60 overdue                0    1,800        0      800
  New invoicing (lag 4w)          0        0        0   10,000
  Grant drawdown                  0        0   20,000        0
  Total receipts             16,700   11,900   35,000   20,300
Disbursements
  Payroll + ER NI                 0        0        0   22,000
  Supplier payments           8,200   12,400    6,500    4,900
  Rent                            0        0        0    3,500
  Subscriptions               1,100    1,800    1,200    1,400
  VAT                             0        0   18,700        0
  PAYE/NIC                    8,900        0        0        0
  Capex                           0        0        0        0
  Total disbursements        18,200   14,200   26,400   31,800
Net cashflow                 (1,500)  (2,300)   8,600  (11,500)
Closing cash                118,500  116,200  124,800  113,300
Min cash this week          116,800  116,200   96,200   91,300
```

The "Min cash this week" row is the one that shows the user the Wednesday-morning scare even though the Friday close looks fine.
