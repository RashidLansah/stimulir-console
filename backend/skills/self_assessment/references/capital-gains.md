# Capital gains — SA108 plus the 60-day UK-residential-property return

CGT on SA is reported on **SA108**. UK residential property with a gain has an **additional** 60-day reporting requirement that sits outside the annual SA return.

Re-read "Residential property CGT — 60-day reporting" in `SKILL.md` before filing.

## Annual Exempt Amount (AEA)

| Tax year | Individual AEA | Trust AEA |
|----------|----------------|-----------|
| 2022/23 | £12,300 | £6,150 |
| 2023/24 | £6,000 | £3,000 |
| 2024/25 | **£3,000** | £1,500 |
| 2025/26 | **£3,000** | £1,500 |

The AEA is applied to total gains across all disposals in the year. Unused AEA is **not carried forward**.

## CGT rates (2024/25)

| Asset type | Basic-rate taxpayer (gains within unused basic-rate band) | Higher/additional rate |
|------------|-----------------------------------------------------------|------------------------|
| Other assets (shares, business assets, crypto) | 10% | 20% |
| Residential property | **18%** | **24%** |
| Carried interest | 28% | 28% |
| Business Asset Disposal Relief (BADR) | 10% up to £1m lifetime limit | 10% up to £1m |

Note: residential property upper rate was reduced from 28% to **24% from 30 October 2024** (Autumn Budget 2024). Pre-30 Oct 2024 disposals stay at 28%. The return should correctly apportion disposals split across that date.

For **2025/26**, BADR rate rises to **14%** (from April 2025), then **18%** from April 2026. Flag this planning point if a disposal could be brought forward into 2024/25.

Investors' Relief has the same trajectory: 10% → 14% → 18% with a reduced £1m lifetime limit (down from £10m from 30 Oct 2024).

## What goes on SA108

- **Listed shares and securities** — one entry per class/company, aggregated; include date acquired, date disposed, proceeds, allowable costs
- **Unlisted shares** — incl. own-company share sale; often with BADR claim
- **Residential property** — own-home may qualify for Private Residence Relief (PRR) and partial relief if let
- **Non-residential property** (commercial, mixed-use)
- **Other assets** — crypto, art, antiques (chattel rules for items under £6,000), business assets on cessation

For each disposal:

- Description
- Date acquired
- Date disposed
- Proceeds
- Allowable costs (acquisition cost + enhancement + incidental costs of acquisition and disposal)
- Gain or loss
- Reliefs claimed (PRR, BADR, Investors' Relief, rollover, holdover)

## 60-day UK-residential-property return

A UK residential property disposal with a **chargeable gain** must be reported within **60 days of completion**:

- Filed via the separate **Capital Gains Tax on UK Property Service** (`https://www.gov.uk/capital-gains-tax/report-and-pay-capital-gains-tax-uk-property`).
- The tax is **paid at the same time** (estimate using prior-year's income for rate banding).
- Each disposal is its own return (or combined if multiple disposals complete within the same 60-day window).
- Penalties: £100 immediate, then daily penalties after 3 months, 5% surcharges on unpaid tax.

Then **also** include the same disposal on the **SA108** at year-end. The SA calculation will reconcile the estimate against the final tax figure — any overpayment is repaid; any shortfall is due 31 January.

**Non-residents** must report **any** UK property disposal (residential, commercial, indirect via property-rich company) within 60 days, regardless of gain or loss.

## Private Residence Relief (PRR)

Exempts the gain on disposal of a dwelling that was the taxpayer's only or main residence throughout ownership. Partial relief where use was mixed:

- Fully occupied period: exempt
- Final **9 months** of ownership: always exempt (reduced from 18 months from April 2020, from 36 months before that)
- Periods of absence: exempt only if the taxpayer returned and occupied before disposal, and subject to the "working abroad" or "up to 3 years for any reason" rules
- **Letting relief**: restricted from April 2020 — only available when the taxpayer shared occupation with a tenant. The old £40,000 standalone letting relief is gone for most landlords.

For a property that was partly PPR and partly let, compute the non-exempt fraction (period of non-occupation / total ownership period) and apply it to the gain.

## Business Asset Disposal Relief (BADR)

Formerly Entrepreneurs' Relief. Reduces CGT to **10% for 2024/25**, **14% from 6 April 2025**, **18% from 6 April 2026**. Lifetime limit £1m.

Qualifying disposals:

- Sale of an **owner-managed trading company** where the taxpayer held **≥5% of ordinary shares and voting rights**, was an **officer or employee**, and both conditions held for **at least 2 years** before disposal.
- Sale of a **sole trader's business** or share in a **partnership**.
- Associated disposal (assets used by the business, sold together).

Claim on SA108 by ticking the BADR box for the relevant disposal. The relief doesn't reduce the gain; it reduces the rate.

## Reliefs and deferrals

- **EIS / SEIS reinvestment relief** — defer a gain by reinvesting in qualifying EIS/SEIS shares. SEIS gives 50% CGT exemption on gains reinvested.
- **Gift holdover (s165)** — gifts of business assets or to trusts defer gain to the recipient.
- **Rollover relief (s152)** — trading assets replaced by new qualifying assets within 3 years.
- **Incorporation relief (s162)** — sole trader transferring business to a company in exchange for shares.

All claimed on SA108 with cross-reference notes.

## Shares — the pooling and matching rules

For listed shares and unlisted shares of the same class:

1. **Same-day matching** — shares sold on day of purchase match first.
2. **30-day rule** — shares bought in the following 30 days match next (the "bed and breakfasting" anti-avoidance rule).
3. **Section 104 holding** — remaining shares match against the pooled average cost.

Crypto follows share-pooling rules per HMRC guidance — same-day, 30-day, s104 pool.

## Losses

- Current-year losses offset current-year gains first (before AEA).
- Unused losses carry forward indefinitely.
- **Allowable losses** must be reported on SA108 within **4 years** of the year of loss to be claimed in future.
- **Clogged losses** — losses to connected parties can only offset gains from the same connected party.

Negligible value claim (`s24 TCGA`): treat worthless shares as disposed of at nil, generating an allowable loss.

## Crypto

- Each disposal is a CGT event: selling for GBP, swapping for another crypto, spending on goods/services, gifting (except to spouse).
- Pool by token type; apply the share-pooling rules.
- Mining / staking rewards are typically income (SA103 or miscellaneous income) at receipt; the receipt value becomes the base cost for CGT on eventual disposal.
- Report aggregated on SA108 — don't list every trade. Keep the detailed workings in case HMRC asks.

Frequent-trader threshold: HMRC's DMB-era guidance suggests a very active trader *might* be carrying on a trade (taxed as trading income, not CGT). Bar is high — occasional active trading is still CGT.

## Approval gate — CGT summary

For a taxpayer selling a BTL in 2024/25 (completion 15 June 2024):

| Item | Amount |
|------|--------|
| Proceeds | £400,000 |
| Acquisition cost (2010) | £220,000 |
| Enhancement (extension 2015) | £30,000 |
| Incidental costs (solicitor, EA) | £7,500 |
| Gain | £142,500 |
| AEA 2024/25 | (£3,000) |
| Taxable gain | £139,500 |
| Rate (higher-rate, residential, pre-30 Oct 2024) | 28% |
| CGT due | £39,060 |

60-day return due **14 August 2024**. Same gain also enters SA108 on the 2024/25 return due 31 January 2026. The 2024/25 SA reconciles against the 60-day payment.

For a post-30 October 2024 completion, the rate drops to 24%: CGT = £33,480. Flag this timing question when the taxpayer has control over completion date.

## Common CGT mistakes to catch

- Missing the 60-day property return.
- Computing CGT at 28% for residential disposals completing after 30 October 2024 (now 24%).
- Using 2023/24 AEA (£6,000) for a 2024/25 return (should be £3,000).
- Forgetting share-pooling matching rules — treating each sale in isolation.
- Claiming full PRR on a property that wasn't the taxpayer's main residence throughout.
- BADR claim when the 2-year holding / 5% / officer-or-employee conditions don't all hold.
- Crypto-swap disposals not recognised as CGT events.
