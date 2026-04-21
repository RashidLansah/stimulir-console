# CT600 main return — box-by-box walkthrough

The CT600 (version 3, in use since 2015 with annual updates) is the main Corporation Tax return. Every CT filing starts here, with supplementary pages attached only if triggered. Box numbers below track the 2024/25 and 2025/26 form; HMRC renumbers occasionally — the `ct` iXBRL taxonomy is the authoritative source.

Re-read the "Two deadlines are different" and "Always approve before submission" sections in SKILL.md before starting. Every box here feeds the approval-gate summary.

## Accounting period header (boxes 1-35)

Company and AP identification. Get these wrong and HMRC matches the return to the wrong period.

| Box | Field | Notes |
|-----|-------|-------|
| 1 | Company name | Must match Companies House exactly. |
| 2 | Company registration number | `<COMPANY_NUMBER>` — 8 digits, zero-padded. |
| 3 | Tax reference / UTR | `<UTR>` — 10 digits. |
| 4 | Type of company | 0 = standard company. Use codes 1-9 only for specific regimes (e.g. 6 = insurance). |
| 30 | AP start date | `<AP_START>` — must match the accounts. |
| 35 | AP end date | `<AP_END>` — must match the accounts. |

**Long AP rule**: if the accounts cover more than 12 months (common in a first-year company), the AP **must** be split:

- First CT AP = first 12 months from `<AP_START>`.
- Second CT AP = remainder (up to 12 months).

Two CT600s. Profits are apportioned on a time basis unless a more accurate method is available (e.g. project-completion dates for an R&D claim). Do not submit a single CT600 for >12 months — it is automatically rejected.

## Turnover and trading profit (boxes 145-170)

| Box | Field | Notes |
|-----|-------|-------|
| 145 | Total turnover | From the accounts. |
| 155 | Trading and professional profits | Profit per accounts adjusted for tax: add back depreciation, entertaining, non-qualifying interest; deduct capital allowances. |
| 160 | Trading losses brought forward relieved | Pre-1 Apr 2017 losses: against same-trade profit only. Post-2017 losses: against total profits (subject to the £5m deductions allowance for larger groups). |
| 165 | Net trading profit | Box 155 minus box 160. |
| 170 | Non-trading loan relationship income | Bank interest received, interest on loans to third parties, etc. Usually small for trading companies. |

The "add-backs" schedule sits in the iXBRL computation, not on the CT600 itself. The computation ties box 1 profit per accounts → box 155 adjusted trading profit.

## Other income (boxes 190-205)

| Box | Field | Notes |
|-----|-------|-------|
| 190 | Chargeable gains | Net gains less losses on disposal of chargeable assets (property, investments). |
| 195 | Profits before other deductions/reliefs | Trading + non-trading + gains + miscellaneous income. |
| 200 | Losses from previous APs offset against total profits | Post-2017 trading losses c/f, non-trade loan deficits c/f, management expenses. |
| 205 | **Taxable total profits (TTP)** | The headline figure — the base for applying CT rates. |

Box 205 is the number that drives marginal relief calculations (is it under £50k? over £250k? in between?). It is also the number most people quote when asked "what was your profit for tax?".

## Tax calculation (boxes 210-240)

| Box | Field | Notes |
|-----|-------|-------|
| 210 | Financial year 1 | Apportion TTP into FY segments if AP straddles 1 Apr. FYs run 1 Apr → 31 Mar. |
| 215 | FY1 rate | 25% main / 19% small / marginal. See `rates-and-marginal-relief.md`. |
| 220 | FY1 tax | Box 210 × rate. |
| 225-232 | Financial year 2 | Same structure for the straddle portion. |
| 235 | **Corporation Tax** | Total tax before reliefs and credits. |
| 240 | Marginal relief | Deducted at this stage. The "3/200 × (£250k − augmented profits) × (TTP ÷ augmented profits)" formula. See `rates-and-marginal-relief.md`. |

**Straddle example** (AP 1 Oct 2024 → 30 Sep 2025):

- FY24 portion: 1 Oct 2024 → 31 Mar 2025 = 182/365 days.
- FY25 portion: 1 Apr 2025 → 30 Sep 2025 = 183/365 days.
- Apportion box 205 TTP by days. Apply each FY's rates separately.

For current-period straddles both FYs use the same 25%/19%/marginal regime so arithmetic matches, but **never assume** — always apportion in case of a regime change.

## Reliefs and credits (boxes 475-528)

| Box | Field | Notes |
|-----|-------|-------|
| 475 | Community Investment Tax Relief | Niche — specific accredited schemes only. |
| 480 | Double taxation relief | Foreign tax credit on overseas income. |
| 490 | Advance CT | Legacy — ignore unless pre-1999. |
| 500 | Income tax deducted at source | From interest received where a payer withheld 20%. Reclaimed via CT. |
| 505 | Net CT liability | Box 235 − box 240 − box 480 − box 500. |
| 515 | CT600A s455 tax | From CT600A page 2. 33.75% of loans outstanding to participators 9m+1d after AP end. See `s455-close-company.md`. |
| 520 | s458 relief (loan repayments) | Credit for loans from prior APs repaid in this AP. Timing rule: relief given 9m+1d after AP of repayment. |
| 525 | R&D credit (merged / RDEC) | From CT600L. Above-the-line taxable credit. See `r-and-d-claims.md`. |
| 528 | R&D payable tax credit (SME ERIS only) | From CT600L. 14.5% payable credit for R&D-intensive SMEs with surrendered losses. |

## Supplementary page flags (boxes 30-95 on page 1)

The CT600 has checkbox flags to declare which supplementary pages are attached. Tick the right ones or HMRC rejects the combined submission.

| Box | Supplementary page | Trigger |
|-----|--------------------|---------|
| 80 | CT600A | Close company with loans/benefits to participators outstanding at AP end. |
| 82 | CT600B | Controlled foreign company interest (≥25% in a low-tax overseas sub). |
| 83 | CT600C | Claiming or surrendering group / consortium relief. |
| 85 | CT600E | Charity or CASC claiming exemption. |
| 90 | CT600J | Disclosable tax avoidance scheme used in the AP (DOTAS / DASVOIT reference). |
| 91 | CT600L | Any R&D claim (SME ERIS or merged scheme). |
| 92 | CT600M | Freeport or Investment Zone tax-site claim. |

Flag mismatch = rejected submission with error "supplementary page indicated but not attached" or "page attached but flag not set".

## Attachments — always two files

Every CT600 submission attaches **both**:

1. **iXBRL accounts** — the statutory accounts for the AP, tagged per the FRC taxonomy (FRS 102 or FRS 105 for most small/micro companies; IFRS for larger).
2. **iXBRL computation** — the tax computation reconciling box 1 profit per accounts → box 205 TTP → box 235 tax. Tagged per the HMRC CT computational taxonomy.

Hand off tagging to `ixbrl-tagging`. If the accounts are only available as unsigned PDF, stop and ask the user for the signed iXBRL-tagged version — HMRC rejects untagged PDFs on CT submissions (unlike Companies House, which accepts PDFs for micro-entity accounts).

## Declaration and submission (boxes 975-985)

| Box | Field | Notes |
|-----|-------|-------|
| 975 | Name of signatory | The director filing (or company secretary). Must be an officer recorded at Companies House. |
| 980 | Status | `Director` / `Secretary` / `Agent`. |
| 985 | Date | Submission date. |

The declaration box is an implicit tick — submitting via the API confirms the statement. There is no separate checkbox to click like the Companies House statutory declarations. The user's explicit `"Yes, submit"` at the approval gate serves the same role.

## Repayment details (boxes 920-960, if applicable)

If the return produces a repayable credit (R&D payable credit, overpaid CT from previous AP not yet offset), populate:

- Box 920 — bank sort code
- Box 925 — bank account number
- Box 930 — account holder name
- Box 935 — account holder postcode (for reference validation)

HMRC repays in 4-6 weeks for R&D payable credits on clean claims; longer if flagged for enquiry.

## Approval-gate summary template

Before calling the submission endpoint, present this to the user via `AskUserQuestion`:

```
Corporation Tax return — <COMPANY_NAME> (<COMPANY_NUMBER>)
AP: <AP_START> to <AP_END>

Taxable total profits (box 205): £XXX,XXX
Corporation Tax (box 235):       £XX,XXX
Marginal relief (box 240):       £(X,XXX)
R&D credit (box 525):            £(X,XXX)
s455 charge (box 515):           £X,XXX
Net CT payable / (repayable):    £XX,XXX

Filing deadline:   <AP_END + 12 months>
Payment deadline:  <AP_END + 9 months + 1 day>

Supplementary pages attached: CT600A, CT600L
Attachments: accounts.ixbrl, computation.ixbrl

Confirm to submit? Reply "Yes, submit" to proceed.
```

Wait for explicit approval. Do not submit on silence or ambiguous replies.
