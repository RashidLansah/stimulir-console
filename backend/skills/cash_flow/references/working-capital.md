# Working capital

Working capital is the single most common reason a cashflow forecast misses. Re-read the "Working capital mismatch flags growth risk" section of `SKILL.md` before signing off a forecast that projects significant growth.

## The three metrics

### DSO — Days Sales Outstanding

> `DSO = (AR / revenue_period) × days_in_period`

How long, on average, it takes to collect cash after raising an invoice. A DSO of 45 means customers pay 45 days after being billed (on average, blended across all customers).

- Use trailing 3-month revenue as the denominator for smoothing.
- Exclude one-off receipts (grants, refunds) from revenue.
- For seasonal businesses, compute on a trailing 12-month basis to avoid distortion.

### DPO — Days Payables Outstanding

> `DPO = (AP / cost_base_period) × days_in_period`

How long, on average, the business takes to pay suppliers. Cost base = COGS + opex excluding payroll (payroll isn't an accounts-payable item).

- DPO higher than contractual terms = the business is stretching suppliers. Flag it — it's a short-term cash lever but damages supplier relationships.
- DPO lower than contractual terms = the business is paying early. Worth asking why (early payment discount? risk-averse AP team?).

### DIO — Days Inventory Outstanding

> `DIO = (inventory / COGS_period) × days_in_period`

How long inventory sits before being sold. Only relevant for product businesses.

- Service / SaaS companies: DIO = 0 or near-zero.
- Product companies: DIO is the largest working capital variable; inventory build is the classic growth-kills-cash trap.

## Cash Conversion Cycle

> `CCC = DSO + DIO − DPO`

The number of days between paying for inputs and collecting from customers. The lower the CCC, the less working capital investment needed to grow.

- **Negative CCC** (e.g. Amazon, supermarkets) = customers pay before suppliers get paid. Growth generates cash.
- **Positive CCC** (most B2B service businesses) = cash tied up in working capital. Growth consumes cash.
- **High positive CCC** (manufacturers, contractors) = growth is cash-intensive; financing requirements grow with revenue.

Typical CCC ranges as a diagnostic (not a benchmark — every sector differs):

- SaaS with annual prepay: near zero or negative.
- SaaS with monthly billing: 30-45 days.
- B2B services (consulting, agencies): 45-75 days.
- Product businesses with UK distribution: 60-120 days.
- Manufacturers: 90-180+ days.

## How working capital feeds the forecast

In the **indirect method** (see `monthly-forecast.md`), working capital changes are explicit cashflow adjustments:

```
ΔAR  = (DSO_forecast × revenue_monthly / 30) − AR_opening
ΔAP  = (DPO_forecast × cost_base_monthly / 30) − AP_opening
ΔInv = (DIO_forecast × COGS_monthly / 30) − Inv_opening
```

Cash from operations is reduced by `ΔAR + ΔInv − ΔAP`.

In the **direct method** (see `13-week-direct.md`), working capital is implicit in the timing of receipts and disbursements — there's no explicit line, but if DSO creeps up, receipt timing slips and the forecast shows it automatically.

## The working capital investment ratio

For a growing business, working capital investment ≈ `ΔWorking_capital / ΔRevenue`.

Rule of thumb: a business growing 50% year-over-year with typical UK SMB CCC (60-90 days) needs **10-15% of incremental revenue as working capital investment**. If the forecast shows £2m of incremental revenue, expect £200-300k of additional cash tied up in AR / inventory net of AP.

Diagnostic: divide the forecast's total working capital movement by the forecast's revenue growth. If the ratio is materially below the historical trailing ratio, either growth is overstated or the forecast has missed the working capital build. Either way, flag it to the user.

## Leading indicators of deterioration

Watch for these in the ledger export before they show up in DSO:

- **AR ageing mix shifting** — if the 61+ day bucket is growing as a % of total AR, cash collection is slowing even before DSO moves.
- **Top-5 customer payment pattern** — if historically-on-time customers are slipping by 1-2 weeks, DSO will jump next month.
- **Dispute volume** — rising invoice disputes delay cash and usually precede a DSO jump.
- **Supplier payment stretch** — rising DPO without a deliberate policy change means the business is managing cash through AP, often a symptom of AR issues on the other side.

Flag all four in the monthly forecast narrative when they appear. They're the leading edge of a working capital problem.

## Worked example — growth eating cash

A consultancy with:

- Current revenue: £200k/mo
- DSO: 55 days
- DPO: 30 days
- DIO: 0 (service business)
- Forecast revenue M12: £400k/mo (100% growth over year)
- No inflation assumed in cost base; cost base scales with revenue at 80% gross margin

AR at M00: `200,000 × 55 / 30 = £366,667`
AR at M12: `400,000 × 55 / 30 = £733,333`
ΔAR over 12 months: `£366,666` — cash tied up in AR growth.

AP at M00: `(200,000 × 0.20 + 200,000 × 0.60) × 30/30 = £160,000` (assuming 20% COGS, 60% opex-ex-payroll which is supplier-facing — stylised)
AP at M12: `(400,000 × 0.20 + 400,000 × 0.60) × 30/30 = £320,000`
ΔAP over 12 months: `£160,000` — partial offset.

Net working capital investment: `366,666 − 160,000 = £206,666` — over 12 months.

As a ratio: £206,666 / (annualised revenue growth of £2.4m) ≈ 8.6% — inside the 10-15% rule of thumb but close to the low end; would tighten if DSO drifts up.

**Where this bites**: if the forecast P&L shows 100% growth at break-even, cash will still be £200k+ worse than P&L suggests — because cash is funding the AR build. Founders regularly miss this and then wonder why a break-even business needs a raise.

## Cash levers from working capital

When cash is tight, working capital is faster to unlock than revenue is to grow. Options, in order of ease:

1. **Invoice immediately on milestone completion** (don't batch to month-end).
2. **Shorten payment terms on new contracts** (30 → 14 days for new deals).
3. **Early-payment discount** (1-2% for payment within 10 days) — model per customer; only offer where NPV-positive.
4. **Direct debit / card-on-file** for new customers — eliminates late payment.
5. **Stretch DPO within contractual terms** — if suppliers allow 30 days and the business is paying at 20, move to 30. Do not stretch beyond contract.
6. **AR factoring / invoice finance** — last resort; expensive and signals distress.

Each lever has a modelled cash impact — quantify it in the scenario, don't just assert it.

## Common failure modes

- **Using trailing DSO on a changed customer mix** — if the business just won a large customer on 60-day terms, blended DSO will lag the reality. Segment DSO by customer class.
- **Ignoring seasonality** — a retailer's DIO in January looks different from November. Use the same month year-over-year for comparison.
- **Double-counting** — if the direct 13-week forecast already slows receipts for a specific customer, don't also increase DSO in the monthly forecast feeding the same working capital line.
- **Inventory hidden in opex** — some product businesses book inventory purchases to opex rather than working capital. Check the accounting policy before assuming DIO = 0.
- **Prepayments missed** — customer prepayments are negative working capital (cash in advance). A SaaS business on annual prepay has materially different working capital than the same business on monthly billing.
