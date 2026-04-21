# Treasury integration

Treasury management is what the business does with its cash once the forecast has told it what's coming and going. This skill produces forecasts; it doesn't execute treasury decisions. But the forecast should inform and integrate with the treasury policy.

## The forecast's job vs treasury's job

| Forecast job | Treasury job |
|--------------|--------------|
| Project future cash balance and runway | Decide where cash should sit |
| Identify FX exposure | Execute FX hedges |
| Flag minimum balance breaches | Maintain a cash management policy |
| Surface surplus cash periods | Sweep surplus to yield |
| Test sensitivities | Implement mitigations |

The forecast flags what needs doing; execution is out of scope for this skill. When treasury actions are needed (e.g. buy an FX forward, open a high-yield account), point the user to the right professional or tool.

## FX exposure

Flag a forecast as FX-exposed if **>10% of revenue or >10% of costs are in a currency other than the functional currency**. A GBP-reporting UK business with USD customers or EUR contractor costs needs FX modelling.

### Modelling FX in the forecast

Baseline approach:

1. **Split the P&L by currency** — revenue lines tagged with source currency, cost lines the same.
2. **Set a forecast rate** — either spot at forecast date (simplest) or a forward curve (more defensible). Don't average over an arbitrary period.
3. **Translate each line at the forecast rate** — not at budget rate, not at a wished-for rate.
4. **Disclose the rate on the assumptions sheet** so variance vs actual is explicable.

### FX sensitivity

Always run ±5% and ±10% FX shocks as sensitivities (see `sensitivity-analysis.md`) for FX-exposed businesses. A 10% move is within annual volatility for major pairs and should be stress-tested.

### Hedging considerations (informational, not advisory)

When the forecast reveals FX exposure, options the treasury team or CFO may consider:

- **Forward contracts** — lock in an FX rate for a future date. Simple, zero cost at inception (bank earns on the bid-ask spread).
- **Natural hedging** — match receipts and disbursements in the same currency (USD revenue pays USD contractors).
- **Currency accounts** — hold cash in the non-functional currency, converting only when necessary.
- **Options** — more expensive, preserve upside. Rarely worth it for SMBs.

This skill doesn't recommend which to use — that's the CFO's call or an FX broker's advice. But the forecast should make the exposure visible enough to trigger the conversation.

## Cash management policy

Most UK SMBs don't have a written cash management policy. Once cash exceeds ~£250k of operating buffer, one is worth having. The policy typically covers:

### Minimum operating balance

The lowest balance the operating account may hold, sized to cover:
- Next payroll
- Next VAT / PAYE / CT payment
- Next rent
- Plus buffer (typically 2-4 weeks of opex)

Formula: `min_balance = next_payroll + next_tax + next_rent + (2 × weekly_opex)`.

The forecast should show this minimum on every week; weeks that dip below are treasury alerts.

### Surplus threshold

Cash above a surplus threshold (typically `min_balance × 2` or a fixed £ amount) gets swept to:
- **High-yield business savings account** — typically 2-4% annualised for UK business deposits in current rate environment. User must check current rates.
- **Money market fund** — higher yield, marginally less liquid. Typically not worth the complexity below £500k.
- **Fixed-term deposits** — only if the forecast confirms the cash isn't needed for the deposit term.

### Counterparty limits

For cash above the FSCS protection limit (£85,000 per institution), spread across multiple banks. A forecast holding £2m at a single challenger bank has a concentration risk the user should be aware of.

### FX policy

- Which currencies the business holds.
- Hedging policy (e.g. "hedge >70% of next-quarter USD exposure with forwards").
- Who is authorised to execute.

## Sweeping to high-yield accounts

Practical rules of thumb:

- **Sweep only if the yield differential × duration > sweep cost**. Most business savings accounts are free to open but have transfer delays (1-3 business days).
- **Don't sweep cash needed within 5 business days** — settlement risk.
- **Model the yield in the forecast** as an "interest income" line, not a reduction to burn.
- **Keep 2-4 weeks of opex in the operating account** — the sweep target is surplus above that, not total cash.

### Example

Forecast shows cash balance rising to £1.5m by M02 end, needed again M05 for a large capex event. Operating minimum is £300k.

- Keep £300k in operating.
- Sweep £1.2m to a high-yield business savings account at (say) 3.5% AER.
- Expected interest over 3 months: `1,200,000 × 3.5% × 3/12 = £10,500`.
- Book that £10,500 in the forecast as interest income in M05 (or accrual over M02-M05).

Without the sweep, that interest is forfeited. With frequent sweeps on modest surpluses, compounding adds up to a non-trivial line item over 12-18 months.

## Debt and facility management

The forecast should show:

- **Undrawn facility headroom** — if the business has an overdraft or revolving credit facility, show the available limit.
- **Covenant tests** — if facilities carry covenants (minimum liquidity, DSCR), test them against the forecast each month.
- **Interest costs** — explicit line, based on drawn balance × rate.
- **Repayment schedule** — contractual, don't prepay in the base case unless policy-driven.

Venture debt and lender facilities typically have strict covenants — breach usually triggers default. The forecast is the early warning system.

## Integration points with other skills

- **`hmrc-tax-calendar`** — for scheduled outflows (VAT, PAYE, CT). These are treasury's biggest lumpy movements.
- **`bank-reconciliation`** — for the opening cash position. Unreconciled balances → wrong treasury signals.
- **`xlsx`** — for the workbook structure; the treasury policy document itself is usually a Word/docx deliverable, not this skill.

## When to involve a treasury professional

Escalate to a qualified treasury consultant or the company's bank if the forecast reveals:

- FX exposure >25% of revenue/costs — hedging strategy needed.
- Cash balance consistently above £5m — active treasury management adds material value.
- Multi-currency operations with intercompany flows — transfer pricing and cash pooling complexity.
- Debt facility with complex covenants — covenant engineering warrants expert review.
- Acquisition or funding round of scale — treasury of deal proceeds is a specialised workstream.

This skill flags the need; it doesn't replace the specialist.

## Common failure modes

- **Budget FX rate vs spot FX rate** — a forecast built at a budget rate set 6 months ago is translating at a fiction. Use current spot or forward.
- **Ignoring yield on surplus cash** — a £1m idle balance at 0% is forfeiting ~£30k/year at current rates. Model the sweep.
- **Covenant tests missing** — a forecast that doesn't check covenants is blind to the most common cause of forced refinancing.
- **Single-bank concentration** — a forecast showing all cash at one institution above FSCS limit is an unflagged risk.
- **Treasury actions baked silently into base case** — if the base case assumes a £500k sweep is earning yield, that's a treasury decision that must be explicit and approved, not an assumption.
