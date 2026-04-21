# Non-residence, remittance basis, and the FIG regime — SA109

SA109 is the supplementary page for anyone claiming:

- Non-UK residence
- Split-year treatment
- Remittance basis (until 2024/25) or the new **4-year Foreign Income and Gains (FIG) regime** (from 2025/26)
- Non-UK domicile (until 5 April 2025 — the concept is abolished thereafter)
- Double tax treaty override

Re-read "Non-domicile regime replacement" in `SKILL.md` before filing.

## Residence status — the Statutory Residence Test (SRT)

Residence is determined by the SRT, applied in order:

1. **Automatic overseas tests** — non-resident if any passes (e.g. present in UK < 16 days, or < 46 days if not UK-resident in any of the last 3 years, or full-time work overseas with < 91 UK days).
2. **Automatic UK tests** — UK-resident if any passes (e.g. present ≥ 183 days, UK home only, full-time UK work).
3. **Sufficient ties test** — combines UK days with up to 5 ties (family, accommodation, work, 90-day, country tie). Tie-count thresholds differ for arrivers vs leavers.

Track:

- UK days (midnight rule — a day counts if present at midnight; with a permitted exception for transit)
- Work days (more than 3 hours of work counts as a workday)
- Ties

HMRC's RDR3 publication is the authoritative guide. When in doubt, run through SRT explicitly and document the determination — HMRC can challenge residence years later.

## Split-year treatment

Normally residence applies to whole tax years, but SRT Case 1–8 allow splitting a year into a UK part and a non-UK part when the taxpayer arrives or leaves mid-year. Common cases:

- Case 1: starting full-time work overseas
- Case 4: starting to have a home in the UK
- Case 5: starting full-time work in the UK
- Case 8: starting to have only a home in the UK

Claim on SA109 by ticking the relevant case and entering the split date. Income/gains before/after the split date are taxed differently.

## Remittance basis (up to 5 April 2025)

For 2024/25 and earlier, a **UK-resident non-domiciled** individual can elect to be taxed on the **remittance basis**:

- Foreign income and gains are taxed only when **remitted** (brought to) the UK.
- Automatic Personal Allowance and AEA are **lost** if claiming the remittance basis.
- **Remittance Basis Charge (RBC)** for long-term residents:
  - **£30,000** — UK-resident in at least 7 of the prior 9 tax years
  - **£60,000** — UK-resident in at least 12 of the prior 14 tax years
- No RBC if UK-resident for < 7 years.
- Deemed domicile after 15 years of UK residence — forced onto the arising basis.

Claim by ticking "remittance basis" on SA109 and listing the foreign income (not remitted) plus any remittances made in the year.

## The 4-year Foreign Income and Gains (FIG) regime — from 6 April 2025

From **6 April 2025**, the remittance basis and non-dom concept are **abolished**. Replaced by the **FIG regime**, a residence-based test:

- Available for **first 4 tax years of UK residence**, provided the individual was **non-UK-resident in all 10 preceding tax years**.
- During the 4-year window: **100% relief on foreign income and gains**, regardless of remittance.
- No RBC.
- Claim year-by-year on SA109.
- After the 4 years: arising basis, full UK tax on worldwide income/gains.

**Transitional rules** for existing non-doms (resident in 2024/25 but not yet deemed dom):

- **Temporary Repatriation Facility (TRF)** — can remit pre-6 April 2025 unremitted FIG at reduced rates: **12%** for 2025/26 and 2026/27, **15%** for 2027/28.
- **Rebasing of foreign assets** to 5 April 2017 market value for CGT purposes (conditions apply).
- **50% foreign-income reduction** for 2025/26 for former remittance-basis users (only one year, transitional).

## Inheritance tax changes

Non-dom IHT was also abolished. Replaced by **residence-based IHT from 6 April 2025**:

- **Long-term resident** = UK-resident for at least **10 of the last 20** tax years.
- Worldwide estate is within UK IHT while long-term resident.
- 10-year "tail" after ceasing UK residence.

This is outside the SA return itself but clients with cross-border estates should be flagged for IHT planning — often the same year that FIG is relevant.

## Filling SA109 — key boxes

- Resident status (UK resident, non-UK resident, or split year)
- Domicile (until 2024/25)
- Number of days spent in the UK
- Country of residence (with treaty claim, if relevant)
- Overseas workday relief (OWR) — pre-2025 rules allowed 3 years of OWR for qualifying employees; reformed from 2025/26 to align with FIG
- Remittance basis claim (boxes 23–26) — for 2024/25 and earlier
- FIG claim (new box set) — for 2025/26 and later
- Double tax treaty claims — article invoked, amount relieved

## Non-resident directors

A non-resident director of a UK company is taxable on **UK director's fees** via the SRT-compliant tie to UK workdays (see `director-return.md`). On SA:

- **SA102** for each UK directorship
- **SA109** to claim non-residence and apply any treaty override
- **SA100** for any UK-source investment income

Most treaties give the UK taxing rights on UK director fees (Article 15/16 depending on treaty wording). Some grant exclusive taxation to the country of residence — read the treaty.

## Overseas Workday Relief (OWR)

For employees who are **UK-resident but non-domiciled** (or from 6 April 2025, in their FIG window) and whose duties straddle the UK and overseas. Earnings for non-UK workdays are:

- **2024/25 and earlier**: taxed only on the remittance basis, up to 3 tax years of OWR.
- **From 2025/26**: reformed to align with the 4-year FIG window, with a cap (planned £300,000 or 30% of employment income, whichever is lower, confirmed in Finance Bill 2024).

Record UK workdays vs non-UK workdays carefully. HMRC's policy on the midnight rule and transit days is strict.

## Double tax relief

Claim on SA100 / SA106 / SA109 as appropriate:

- **Unilateral relief** (s18 TIOPA 2010) — credit for foreign tax paid on the same income, capped at the UK tax on that income.
- **Treaty relief** — the DTA overrides domestic law. Specify article.
- **Exemption** — some treaty articles fully exempt certain UK-source income from UK tax (e.g. teachers, students, some pensions).

## Approval gate — non-resident summary

For a non-resident director with £80,000 UK director fees in 2024/25, zero UK days, full treaty exemption (assume resident in a country whose treaty gives exclusive taxing rights to residence country):

| Item | Amount |
|------|--------|
| Gross UK director fees | £80,000 |
| PAYE deducted | £X (varies) |
| Treaty exemption claim (SA109) | (£80,000) |
| UK tax due | £0 |
| Refund of PAYE deducted | £X |

Without a fully exclusive treaty, the fees would be taxed in the UK via SA with a credit for overseas tax.

For a new UK arrival claiming FIG in 2025/26 with £120,000 foreign income (dividends from overseas portfolio) and £30,000 UK employment:

| Item | Amount |
|------|--------|
| UK employment | £30,000 |
| Foreign dividends | £120,000 |
| FIG relief claim | (£120,000) |
| Taxable in UK | £30,000 |
| Tax at basic rate (within Personal Allowance + basic band) | £3,486 (standard) |
| Personal Allowance preserved? | **Yes** under FIG (unlike old remittance basis) |

FIG users keep their Personal Allowance and AEA — a major improvement over the old remittance basis.

## Common non-dom / non-resident mistakes to catch

- Using remittance basis for 2025/26 (no longer available).
- Forgetting to claim FIG when eligible (it's a year-by-year claim, not automatic).
- Computing SRT without tracking tie days carefully.
- Claiming Personal Allowance alongside remittance basis for 2024/25 (lost automatically).
- Ignoring the 2025/26 TRF opportunity — massive tax saving on bringing pre-April-2025 FIG into the UK.
- Missing the split-year case that applies (e.g. using Case 4 when Case 8 is correct).
- Non-resident landlords not submitting SA109 alongside SA105.
- Non-resident directors forgetting UK workdays still create liability even if few in number.
