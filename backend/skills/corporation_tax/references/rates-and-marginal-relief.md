# Rates, small profits, marginal relief, associated companies

The UK Corporation Tax rate regime since 1 April 2023 has three bands. This is the single most error-prone area of a CT return because of associated-company dilution, short APs, and augmented-profits adjustments. Re-read the "Marginal relief thresholds are diluted by associated companies" section in SKILL.md before every calculation.

## The three bands (2024/25 and 2025/26)

| Augmented profits | Rate | Notes |
|-------------------|------|-------|
| ≤ £50,000 | 19% | Small profits rate. |
| > £50,000 and ≤ £250,000 | 25% then marginal relief | Effective rate rises from 19% to 25% on a sliding scale. |
| > £250,000 | 25% | Main rate, no relief. |

These thresholds apply to a standalone, UK-resident trading company with a full 12-month AP and **zero associated companies**. They are reduced in three situations, cumulatively:

1. **Associated companies** at any point in the AP (see below).
2. **Short APs** — pro-rated by days in AP / 365.
3. **Close investment holding companies (CIHCs)** — main rate only, no small-profits rate, no marginal relief. Niche but easy to trip over.

## Associated companies — the silent killer

For APs starting on or after 1 April 2023, the associated-companies rule bit back. An associated company is another company under common control (by one or more of the same participators). This includes companies controlled by the user's spouse, civil partner, or certain other relatives if there is substantial commercial interdependence.

Count the associated companies at **any point during the AP** — even one day under common control counts the other company for the whole AP.

The thresholds divide by `(1 + N)` where `N` = number of other associated companies.

| N (other companies) | Small-profits threshold | Main-rate threshold |
|---------------------|-------------------------|---------------------|
| 0 | £50,000 | £250,000 |
| 1 | £25,000 | £125,000 |
| 2 | £16,667 | £83,333 |
| 3 | £12,500 | £62,500 |
| 9 | £5,000 | £25,000 |

**Worked example — Two-company structure:**

Alice owns 100% of Company X and 100% of Company Y. Both trade for the full year 1 Apr 2024 → 31 Mar 2025.

- Associated companies for each: 1 (the other one).
- Each company's thresholds: £25k / £125k.
- Company X profit: £60,000. Over £25k, under £125k → marginal relief applies.
- Company Y profit: £30,000. Over £25k, under £125k → marginal relief applies.

Had Alice not been aware of the associated-company rule and applied £50k / £250k to each, Company Y would have been taxed at 19% (small profits rate) when in fact it should have been at marginal rate.

**Genuinely dormant companies are excluded** from the associated count for this purpose — but confirm with the user that the dormant company has filed DS01 or dormant accounts; "dormant" in the user's head is not always dormant to HMRC.

## Short APs

Thresholds pro-rate by AP length:

```
adjusted_lower_threshold = £50,000 ÷ (1 + N) × (days_in_AP ÷ 365)
adjusted_upper_threshold = £250,000 ÷ (1 + N) × (days_in_AP ÷ 365)
```

**Worked example — 6-month AP, no associated companies:**

- AP length 183 days.
- Adjusted thresholds: £50,000 × 183/365 = £25,068; £250,000 × 183/365 = £125,342.

**Worked example — 6-month AP, 1 associated company:**

- Adjusted thresholds: £25,000 × 183/365 = £12,534; £125,000 × 183/365 = £62,671.

## Augmented profits vs taxable total profits

The rate bands are checked against **augmented profits**, not TTP.

```
augmented_profits = taxable_total_profits (box 205) + exempt distributions from non-group companies
```

In practice, augmented profits = TTP for most standalone trading companies (no dividend income from non-group sources). For groups or investment companies receiving dividends from external investments, augmented profits can exceed TTP and push the company into the main rate even when TTP alone wouldn't.

This matters because marginal relief is calculated on augmented profits but applied against TTP. Get the formula wrong and the answer is off.

## Marginal relief formula

Where `lower_limit` and `upper_limit` are the adjusted thresholds after associated-companies and short-AP pro-rating:

```
marginal_relief = (upper_limit − augmented_profits) × (TTP ÷ augmented_profits) × (3 ÷ 200)
```

The fraction **3/200** is the "standard fraction" for FY24 and FY25. It is hardcoded in legislation and does not change annually like some other tax fractions.

Tax due after marginal relief:

```
tax_due = (TTP × 25%) − marginal_relief
```

**Worked example — Standalone company, 12-month AP, TTP = £100,000:**

- Augmented profits = £100,000 (no external dividends).
- Lower limit = £50,000. Upper limit = £250,000.
- Marginal relief = (£250,000 − £100,000) × (£100,000 ÷ £100,000) × (3 ÷ 200) = £150,000 × 1 × 0.015 = £2,250.
- Tax at 25% = £25,000.
- Net tax = £25,000 − £2,250 = £22,750.
- Effective rate = 22.75%.

**Worked example — Same company but 1 associated:**

- Lower limit = £25,000. Upper limit = £125,000.
- Marginal relief = (£125,000 − £100,000) × (£100,000 ÷ £100,000) × (3 ÷ 200) = £25,000 × 1 × 0.015 = £375.
- Tax at 25% = £25,000.
- Net tax = £25,000 − £375 = £24,625.
- Effective rate = 24.625%. Almost the full 25%.

The associated-company cost: £1,875 of extra tax on a £100k profit. Over multi-year planning, this is meaningful.

## Close investment holding companies (CIHCs)

A close company that does not (broadly) trade or carry on an investment business in land for rent is a **close investment holding company**. CIHCs pay the **25% main rate on all profits**, with no small-profits rate or marginal relief, regardless of profit level.

Red flags for CIHC status:

- Close company with only investment income (dividends, interest, capital gains) and no trade.
- Property company holding property for personal use of participators rather than commercial letting.

A genuine property-letting company (commercial rent, arm's length) is **not** a CIHC. A holding company sitting between a trade and its parent is **not** a CIHC if it genuinely holds shares in trading subsidiaries.

If the user's company might be a CIHC, flag it for professional review before filing — the rate difference on £50k profit is £3,000 (£12,500 at 25% vs £9,500 at 19%).

## FY-straddle calculation

For APs straddling 1 April (FY24 → FY25 or FY25 → FY26), apportion profits by days:

```
FY_n_TTP = TTP × (days_in_FY_n ÷ total_AP_days)
```

Apply each FY's rate regime separately, then sum. See `ct600-main-return.md` boxes 210-232.

For FY24 into FY25, both FYs have the 25%/19%/3-200 regime, so the sum matches applying the single regime to full TTP. But the CT600 still requires it split. Mismatches can trigger HMRC validation warnings.

## Rate-selection decision tree

```
Is company a CIHC?
  Yes → 25% on all profits, no relief. Stop.
  No ↓

Calculate adjusted_lower (£50k / (1+N) × days/365) and adjusted_upper (£250k / (1+N) × days/365).
Calculate augmented_profits.

augmented_profits ≤ adjusted_lower?
  Yes → 19% small profits rate on TTP. Stop.

augmented_profits ≥ adjusted_upper?
  Yes → 25% main rate on TTP. Stop.

Otherwise → 25% on TTP minus marginal_relief. Fill box 240 with marginal relief amount.
```

## Common mistakes

- **Forgetting associated companies.** Always ask the user: "does anyone who controls this company also control another company, including dormant ones?" Default assumption should be *at least one associated* unless confirmed otherwise.
- **Using TTP instead of augmented profits for threshold test.** Matters when the company has exempt dividend income.
- **Applying thresholds un-pro-rated to a short AP.** Every short AP must be pro-rated.
- **Treating R&D tax credit receipt as reducing augmented profits.** The credit reduces tax payable, not profits. Augmented profits and TTP are both computed before the R&D credit is applied.
- **Assuming all company groups share the £50k/£250k.** Each company has its own share (the whole £50k/£250k divided by `1+N`). They don't share a group-level pot.
