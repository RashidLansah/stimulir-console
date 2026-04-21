# Sensitivity analysis

Sensitivity analysis is separate from scenario analysis. A **scenario** is a consistent bundle of driver changes; a **sensitivity** is a single-variable shock to the base case with everything else held constant. Both are useful, for different questions.

- *"What if the world goes badly?"* → scenario (see `scenario-building.md`).
- *"Which single driver has the biggest impact on cash?"* → sensitivity (this file).

## Single-variable shock set

For any base case, run the following standard shocks:

| Shock | Change | Question answered |
|-------|--------|-------------------|
| Revenue −20% | Apply to monthly revenue only | How cash-sensitive is revenue? |
| Revenue −10% | Smaller version of above | Sensitivity gradient |
| Costs +10% | Apply to opex only | How cash-sensitive is cost discipline? |
| Largest customer pays 30 days late | Shift Customer A receipts by 4 weeks | Concentration risk |
| Top 5 customers all 30 days late | Shift top 5 receipts by 4 weeks | Broader payment risk |
| Largest customer churns (month 1) | Remove MRR from M01+ | Loss of anchor customer |
| Hire delayed 1 month | Push hiring plan +1 month | Bearable hire slip |
| Hire delayed 3 months | Push hiring plan +3 months | Hiring freeze |
| Raise delayed 3 months | Shift funding tranche +3 months | Raise timing risk |
| Raise delayed 6 months | Shift funding tranche +6 months | Severe raise slip |
| FX −5% on non-GBP revenue | Apply to FX-exposed revenue | Currency risk |
| FX −10% on non-GBP revenue | Larger version of above | Severe FX move |
| Tax payment +25% | Scale VAT/CT by 1.25 | Tax assessment surprise |
| Customer bad debt: top-1 written off | Remove top-1 AR from receipts | Bad debt shock |

Pick the shocks relevant to the business. A zero-FX-exposure UK-only business doesn't need FX shocks; a multi-customer business with even distribution doesn't need "largest customer" shocks (but does need concentration sensitivities).

## Running a sensitivity

For each shock:

1. Start from the approved base case (not downside, not upside).
2. Change one input cell. Do not touch anything else.
3. Read the new closing cash at horizon end (or new runway).
4. Compute delta from base: `Δcash = sensitivity_closing − base_closing`.
5. Record in a sensitivity table.

The output is always a single delta per shock, not a full re-forecast.

## Tornado chart

The tornado chart is the standard visualisation: one horizontal bar per shock, sorted by absolute impact on cash (or runway). Largest impact at the top.

Structure:
- Y-axis: shocks, sorted by impact magnitude.
- X-axis: Δ cash at horizon end (£ or months of runway).
- Bars extend left (negative impact) or right (positive).
- Base case is zero on the X-axis.

Example:

```
Shock                               Δ runway (months)
Largest customer churns M01         -3.2  ████████████
Revenue -20%                        -2.1  ████████
Raise delayed 6 months              -1.8  ███████
Top 5 customers late 30 days        -1.2  █████
Costs +10%                          -1.0  ████
Revenue -10%                        -0.9  ████
Hire delayed 3 months               +0.7  ███ (positive: cost saving)
Largest customer 30 days late       -0.5  ██
FX -5%                              -0.3  █
Tax payment +25%                    -0.3  █
```

Read: the business is most exposed to losing its largest customer. Revenue shocks and raise timing are tier-2 risks. FX and tax variation are noise at this scale. The hire delay is the only positive-direction shock (delaying a cost).

The tornado chart drives **where the management team should focus risk-mitigation effort**. Big bars deserve a mitigation plan; small bars are disclosures.

## Monte Carlo for VC-grade models

For Series A+ companies or lender covenant modelling, a Monte Carlo over driver distributions is sometimes requested. This is heavier machinery than most UK SMBs need, and overkill for sub-£5m ARR businesses.

Approach when warranted:

1. Define probability distribution for each key driver (revenue growth: normal, μ=base, σ=10%; churn: beta distribution; etc.).
2. Run 1,000-10,000 simulations pulling random values per driver.
3. For each run, compute closing cash / runway.
4. Report the distribution: P10, P50 (median), P90 runway; probability of running out of cash within horizon.

Output format:
```
P90 runway:  22 months (optimistic decile)
P50 runway:  15 months (median)
P10 runway:   8 months (pessimistic decile)
Probability of cash < 3 months within 18 months: 14%
```

Tools: Excel with `@RISK`, `Crystal Ball`, or Python (`numpy`, `scipy`) for implementation. Flag the assumption that driver correlations are zero unless modelled explicitly — real correlations (e.g. churn and revenue both deteriorate in a downturn) amplify downside probabilities.

**Do not present Monte Carlo output to audiences unfamiliar with it.** A non-technical board will misread probability statements. For most UK SMBs, the tornado chart does the job.

## Interpreting sensitivities

Questions the sensitivity output should answer:

1. **Concentration risk** — is a single shock (one customer, one product, one raise) able to move runway by >3 months? If yes, concentration is the headline risk.
2. **Cost lever effectiveness** — does a 10% cost cut materially extend runway? If yes, costs are discretionary; if no, costs are mostly fixed.
3. **Revenue fragility** — how far does revenue have to drop before runway goes below guardrail? If it's a small number, fragility is the headline.
4. **Timing risk** — do timing shifts (raise 3 months late, big contract 2 months late) matter more than absolute amount shifts? If yes, pipeline timing management is the focus.

## What sensitivities don't do

- **Don't test combinations** — that's scenarios. Combining shocks compounds errors in ways single-variable tests hide.
- **Don't inform probability** — sensitivities show magnitude, not likelihood. A 5% probability of a 10-month runway hit matters more than a 50% probability of a 1-month hit, but sensitivity alone doesn't say which is which.
- **Don't replace scenarios** — sensitivities are a diagnostic; scenarios are a narrative. Boards need both.

## Common failure modes

- **Shock size not calibrated to history** — a 50% revenue drop in 1 month is uninformative (it would never happen). Calibrate shock size to realistic variance — typically 10-20%.
- **Shocking the wrong input** — a 10% cost shock on total cost base is less informative than a 10% shock on a specific line (e.g. marketing); pick inputs the business has control over.
- **Holding correlated variables constant** — if revenue drops 20%, variable costs should also drop. A pure "revenue −20%, costs unchanged" shock overstates the impact. Worth running both the strict-single-variable and a "with natural co-movement" version.
- **Tornado chart without base case reference** — readers need the base runway number to contextualise the bars. Always include it.
- **Monte Carlo without disclosing assumptions** — distributions and correlations are subjective; hidden assumptions make output misleading.
