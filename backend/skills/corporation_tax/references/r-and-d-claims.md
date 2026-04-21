# R&D tax credits (merged scheme, SME ERIS, AIF, claim notification)

UK R&D tax relief went through a major structural change in April 2024. There are now two parallel regimes and a set of new procedural gates. Getting any of them wrong — especially the Additional Information Form (AIF) — causes HMRC to reject the claim automatically without assessment.

Re-read the "R&D merged scheme applies from APs starting 1 Apr 2024" section in SKILL.md before drafting any R&D figures into a CT600L.

## The two regimes (post-April 2024)

For APs starting on or after 1 April 2024:

| Scheme | Who qualifies | Rate |
|--------|---------------|------|
| **Merged R&D Expenditure Credit** | All companies (previous SME claimants + previous RDEC claimants) | 20% above-the-line credit on qualifying expenditure, treated as taxable income. Net ~15% for profitable companies (after 25% CT). |
| **R&D-Intensive SME (ERIS)** | Loss-making SMEs with qualifying R&D spend ≥ **30%** of total expenditure | 86% enhanced deduction + 14.5% payable credit on surrenderable loss. Effective benefit ~27%. |

For APs starting before 1 April 2024, the old separate SME scheme and RDEC applied, with different rates (SME enhanced deduction 86% + 10% payable credit; RDEC 20%). For APs straddling 1 April 2024, qualifying expenditure is apportioned by date incurred.

The **R&D-intensive SME intensity threshold was tightened**: 40% before 1 April 2024 → 30% from 1 April 2024. Track carefully for straddle APs — the threshold that applies to expenditure is the one in force on the date of the expenditure.

## What qualifies as R&D

The BEIS definition (unchanged by the merger): activities seeking an advance in science or technology through the resolution of scientific or technological uncertainty. The advance must be in the overall field, not just for the company.

**Qualifying projects** typically:
- Develop new products, processes, services, materials, or devices.
- Extend capability of existing products/processes in a non-obvious way.
- Duplicate the effect of an existing process/product/service in a substantially improved way.

**Not qualifying:**
- Routine engineering, deployment of existing technology in a new context without advancement.
- Cosmetic enhancements, style changes, market research.
- Work in arts, humanities, or social sciences (economics, sociology, psychology — specific exclusion from April 2023).

Software work qualifies if the uncertainty is in the underlying algorithms / architecture / performance rather than "how to use this framework". Applied machine learning, novel data pipelines at scale, novel UX primitives, etc. can qualify; CRUD applications over standard stacks typically don't.

## Qualifying expenditure categories

For both merged scheme and SME ERIS:

| Category | Notes |
|----------|-------|
| **Staffing costs** | Salary, employer NI, employer pension contributions for employees directly engaged in R&D. Apportion by time spent on R&D. |
| **Externally provided workers (EPWs)** | Agency or umbrella workers assigned to the company for R&D. Connected-party rule: only lower of cost to EPW provider or amount paid. |
| **Subcontracted R&D** | From 1 April 2024 the **decision-maker** claims — typically the company commissioning the work. This is a major change vs. the old SME scheme. Connected-party cap applies. |
| **Consumables** | Materials, power, fuel, water consumed or transformed in R&D. Not items merely used (office rent is not consumed). |
| **Software** | Licences and cloud-computing services used directly in R&D (cloud/compute costs became qualifying from Apr 2023). |
| **Data licences** | Costs of datasets used in R&D (eligible from Apr 2023). |
| **Clinical trials volunteers** | Payments to trial participants. Pharma-specific. |

**Overseas restriction** (from APs starting 1 April 2024): subcontracted R&D and EPWs performed overseas are generally **excluded** unless specific conditions apply (geography, regulatory, environmental reasons that make UK performance not possible). Salary and consumables are unaffected. This tightened the old regime significantly.

## Mandatory Additional Information Form (AIF)

**From 8 August 2023, an AIF must be filed digitally via HMRC before or alongside any R&D claim.** If it is not filed, the claim is removed from the CT600 by HMRC automatically. No AIF = no claim. This is the single most common reason R&D claims disappear.

The AIF captures:

- Unique Taxpayer Reference, AP start/end, PAYE reference if any.
- Contact details of the main R&D contact, any agent.
- Project-by-project descriptions: for each **qualifying project** (up to the number required — see below):
  - The field of science or technology.
  - The baseline of existing knowledge at project start.
  - The advance the project sought.
  - The scientific/technological uncertainties.
  - How the uncertainties were resolved or sought to be.
- Qualifying expenditure broken down by category.
- Scheme under which claim is made (merged / ERIS).

**How many projects to describe:**
- 1-3 qualifying projects: describe all of them.
- 4-10: describe 3 covering ≥50% of total qualifying expenditure.
- 11+: describe 10 covering ≥50% of total.

The AIF is filed at: HMRC online digital form, authenticated via Government Gateway. Delegate login to `hmrc-gateway-auth`. Save a copy of the submission receipt — it proves the AIF was filed on a specific date (important if HMRC later claims it wasn't).

## Claim Notification — the 6-month gate for new claimants

A separate, pre-claim notification required in specific circumstances. Applies to APs starting on or after 1 April 2023.

**Who must submit a Claim Notification:**
- First-time claimants (never claimed R&D before), OR
- Companies whose last claim was more than 3 years before the first day of the claim notification period, OR
- Companies amending a return to add an R&D claim where they hadn't claimed on the original return.

**Window**: starts at the beginning of the AP, ends **6 months after AP end**. Miss the window and the R&D claim is lost for that AP — not deferred, not carried, lost.

**Exemption**: if an R&D claim has been made in the previous three APs on the original return (not an amended return), no notification is needed.

**How to check**: ask the user when they last claimed R&D, and whether that claim was on the original return or an amendment. If uncertain, assume notification is required and submit it defensively. Submission is low-cost; missing it is catastrophic.

## CT600L — the supplementary page

CT600L became the consolidated R&D supplementary page in April 2021 and was expanded in 2024 to handle the merged scheme. It has sections for:

- **Part 1** — SME scheme (pre-merger or ERIS) claim details.
- **Part 2** — RDEC / merged scheme claim details. Includes the step-by-step "seven-step" credit calculation: gross credit, offset against tax, PAYE cap, group set-off, etc.
- **Part 3** — Summary totals feeding back to CT600 boxes 525 (merged/RDEC credit) and 528 (SME payable credit).

## PAYE/NIC cap

The payable credit (both SME ERIS and merged scheme payable element) is capped at:

```
PAYE/NIC cap = £20,000 + (300% × total PAYE/NIC liability for the AP)
```

With an exception for companies that:
1. Have employees creating or managing IP *and*
2. Whose connected-party R&D expenditure is ≤ 15% of total R&D expenditure.

Exempt companies have no cap. Most genuinely active R&D companies with UK employees meet the exemption. Paper "connected-party SPV" arrangements that were the target of the cap do not.

## The "seven-step" merged-scheme calculation

For the merged scheme, the credit works through a seven-step process:

1. Compute gross credit = 20% × qualifying expenditure.
2. Apply notional tax at 25% (main rate) to reduce credit (it's above-the-line, so grossed-up to taxable).
3. Offset against current CT liability.
4. Surrender to group companies if eligible.
5. Apply PAYE/NIC cap.
6. Deduct prior-year tax payable amounts.
7. Remainder becomes payable credit.

In practice the iXBRL computation lays this out in the schedule; CT600L part 2 collects the totals at each step.

## R&D payable credit receipt — bank details

If the claim produces a payable credit:
- Populate boxes 920-935 on the CT600 (bank sort code, account number, holder name, postcode).
- HMRC pays within 40 working days on clean claims from its published service standards, with longer for enquiry-selected claims.
- Since 2022 HMRC has been much more active in enquiring into R&D claims — expect a 4-8 week enquiry letter on ~10-15% of claims as a rough base rate.

## Claim amount approval gate

Before submitting a return with R&D, the pre-submission summary must include:

```
R&D claim summary
Scheme:                       Merged R&D Expenditure Credit / SME ERIS
Qualifying expenditure:       £ XXX,XXX
  — Staff                     £ XXX,XXX
  — EPW                       £ XXX,XXX
  — Subcontracted (UK)        £ XXX,XXX
  — Subcontracted (overseas, qualifying under exception): £ XXX,XXX
  — Consumables               £ XXX,XXX
  — Software / cloud / data   £ XXX,XXX

Gross credit (merged 20%):    £ XX,XXX
Notional tax (25%):           £ (X,XXX)
Net credit to tax charge:     £ XX,XXX
Payable credit (if any):      £ XX,XXX

Projects described in AIF:    N of M
AIF submitted:                YES / NO
Claim notification required:  YES / NO — submitted on <DATE> / NOT REQUIRED (claimed in prior 3 APs)
```

If AIF = NO, **stop**. Do not submit the CT600 with R&D figures before the AIF is filed. HMRC will remove the claim automatically.

## Common R&D claim mistakes

- **Missing AIF**. The #1 reason claims vanish. Check submission receipt before CT600 submit.
- **Missing Claim Notification for new claimants**. Window closes 6 months after AP end, hard cutoff.
- **Claiming overseas subcontractors post-Apr 2024** without qualifying under a narrow exception.
- **Double-counting connected-party EPW/subcontractor costs** — must cap at the lower of cost incurred by the connected party or amount paid.
- **Claiming routine software development** as R&D. The uncertainty test has teeth in HMRC enquiries.
- **Ignoring the 30% intensity threshold** when claiming under ERIS. A company at 28% intensity is on the merged scheme, not ERIS.
- **Forgetting R&D credit is taxable income** in the merged scheme. Gross credit increases taxable profit, which is then taxed, then credit is applied. The computation needs this loop.
