# 12-24 month monthly forecast (indirect method)

The monthly forecast is the planning and investor-reporting view. It covers 12-24 months at monthly granularity and is built with the **indirect method**: start from a P&L forecast, adjust for non-cash items, layer working capital movements, then capex and financing.

Re-read the "When to use which horizon and method" and "Scenarios are a mutually exclusive tree" sections in `SKILL.md` before building one.

## Horizon choice

- **12 months** — annual budget, standard internal planning.
- **18 months** — VC-funded startups targeting next raise (18-month runway target).
- **24 months** — Series A+ audiences, board strategic planning.
- **36 months** — rarely useful for cash forecasting; becomes a strategic model (different exercise).

Beyond 24 months, the assumption density defeats the forecast's usefulness — move to scenario-based strategic modelling instead.

## Indirect method structure

The indirect method bridges from the P&L forecast to cash by four adjustments:

```
Operating profit (EBIT)
  + Depreciation & Amortisation         (non-cash)
  + Other non-cash items                (share-based payments, impairments)
  - Change in accounts receivable (ΔAR) (cash out when AR grows)
  + Change in accounts payable (ΔAP)    (cash in when AP grows)
  - Change in inventory (ΔInventory)    (cash out when inventory builds)
  - Tax paid                            (from hmrc-tax-calendar, not P&L accrual)
= Cash from operations

  - Capital expenditure
  - Investments / acquisitions
= Cash from investing

  + Equity raises (net of fees)
  + Debt drawdowns
  - Debt repayments
  - Interest paid
  - Dividends paid
= Cash from financing

Net change in cash = Operating + Investing + Financing
Closing cash = Opening cash + Net change
```

This is the standard IFRS / FRS 102 cashflow statement structure. Investors expect this format — deviating from it creates friction in the diligence process.

## Building the P&L bridge

The monthly forecast depends on a P&L forecast existing first. Typical sheet stack:

1. **Assumptions sheet** — driver inputs (prices, volumes, headcount plan, cost inflation, FX).
2. **Revenue build** — by product line / customer segment / MRR roster.
3. **Cost of sales build** — per-unit costs, gross margin.
4. **Opex build** — by function (S&M, R&D, G&A), driven by headcount + non-headcount.
5. **Headcount schedule** — by role, start date, salary, employer NI, pension, bonus.
6. **P&L** — aggregates 2-5 into monthly P&L.
7. **Balance sheet roll-forward** — AR, AP, inventory, fixed assets, cash, equity, debt.
8. **Cashflow statement** — built from P&L + BS movements (this sheet).
9. **Scenario switcher** — single cell that flips assumptions (see `scenario-building.md`).

## Working capital feeds

The three balance-sheet lines that drive the largest cash adjustments:

| Line | Driver | Typical formula |
|------|--------|-----------------|
| Accounts Receivable | DSO × revenue | `AR_end = revenue_monthly × (DSO / 30)` |
| Accounts Payable | DPO × cost base | `AP_end = (COGS + opex ex-payroll) × (DPO / 30)` |
| Inventory | DIO × COGS | `Inv_end = COGS_monthly × (DIO / 30)` |

Then:
- ΔAR = AR_end − AR_start. Positive ΔAR means cash out.
- ΔAP = AP_end − AP_start. Positive ΔAP means cash in.
- ΔInventory = Inv_end − Inv_start. Positive means cash out.

For a growing business, AR and inventory typically grow, AP partially offsets. Net working capital investment is a real cash drain that a pure P&L view hides. See `working-capital.md`.

## Link to management accounts

The forecast must tie to the last closed management accounts:

1. **Opening balance sheet** — month 1 opening = last month-end actuals.
2. **Historical P&L** — last 6-12 months as actuals, continuing into forecast.
3. **Actual-vs-forecast variance** — as each month closes, replace the forecast column with actuals and compute variance. The variance narrative drives the next re-forecast.

If management accounts aren't closed and reconciled, the opening position is wrong and every downstream number is wrong. Defer to the `bank-reconciliation` and `management-accounts` skills before forecasting.

## Re-forecast cadence

- **Monthly** — swap the closed month to actuals, roll forward, variance narrative.
- **Quarterly** — full re-basing after VAT quarter closes; update DSO/DPO/DIO from actuals.
- **Ad-hoc** — on any material event: lost customer, won customer, new raise, headcount change, supplier dispute.

The 12-month forecast becomes an 11-month forecast if you don't add a new month on the right when rolling — don't let the horizon shrink.

## Common failure modes

- **P&L growth without working capital drag** — the P&L shows £5m revenue at 30% growth but the cash forecast doesn't show AR building. Cross-check DSO × revenue.
- **Tax paid = tax accrued** — tax in the P&L accrues evenly; tax paid is lumpy (VAT quarterly, CT annually or instalments). The indirect method bridges this correctly only if tax-paid comes from the tax calendar, not the P&L accrual.
- **Depreciation missing** — easy miss if capex was modelled as a cash disbursement but D&A wasn't added back. The cashflow will double-count.
- **Grant income in cash from operations** — UK R&D tax credits, Innovate UK grants, SEIS/EIS advance-assurance refunds land in financing or other, not operations. Get the categorisation right — investors read the cashflow statement carefully.
- **Share-based payment expense as cash** — SBP is a non-cash charge; it reduces P&L profit but doesn't move cash. Must be added back.

## Worked slice — monthly indirect

```
                              M01       M02       M03       M04
Operating profit (EBIT)    (48,000)  (42,000)  (38,000)  (32,000)
+ D&A                         3,500     3,500     3,700     3,700
+ Share-based payments        2,000     2,000     2,000     2,000
- ΔAR                        (6,000)   (4,500)   (7,200)   (5,800)
+ ΔAP                         2,400     1,800     3,100     2,200
- ΔInventory                      0         0         0         0
- Tax paid                        0   (18,700)        0         0
Cash from operations        (46,100)  (57,900)  (36,400)  (29,900)

- Capex                      (2,500)        0    (5,000)        0
Cash from investing          (2,500)        0    (5,000)        0

+ Equity raise                    0         0   500,000         0
+ Debt drawdown                   0         0         0         0
- Debt repayment             (3,000)   (3,000)   (3,000)   (3,000)
Cash from financing          (3,000)   (3,000)  497,000    (3,000)

Net change                  (51,600)  (60,900)  455,600   (32,900)
Opening cash                180,000   128,400    67,500   523,100
Closing cash                128,400    67,500   523,100   490,200
```

M03 shows why indirect is the right format for investor audiences: the raise is clearly flagged in financing, the working capital drag is visible, and the tax payment shows separately from the P&L tax accrual.
