---
name: corporation-tax
description: File UK Corporation Tax returns end-to-end via the HMRC CT online API — CT600 main return plus supplementary pages (CT600A loans to participators, CT600B CFCs, CT600C group relief, CT600L R&D claims, others E/J/M) with iXBRL-tagged accounts and computations attached. Use to file a CT600, calculate corporation tax, claim R&D tax credits (SME or merged RDEC-style scheme from Apr 2024), claim capital allowances (AIA, Full Expensing, SBA, WDA), work out marginal relief between £50k and £250k, handle s455 close-company loans, carry back/forward trading losses, claim group relief, schedule quarterly instalments, or respond to late-filing penalties. Trigger on "CT600", "corporation tax return", "R&D tax credit", "R&D AIF", "capital allowances", "full expensing", "AIA", "marginal relief", "small profits rate", "CT payment date", "s455", "trading losses carry back", "group relief", "quarterly instalments", or codes CT600A/B/C/L. Do not use for Companies House, VAT, PAYE, or Self Assessment.
---

# Corporation Tax

## What this skill does

Drive a UK Corporation Tax filing end-to-end via the HMRC Corporation Tax online API: authenticate against HMRC, assemble the CT600 return with any required supplementary pages, attach iXBRL-tagged accounts and a tagged computation, submit, and verify acceptance and the calculated tax due. This skill is API-first — it assumes the `hmrc-gateway-auth` and `ixbrl-tagging` skills are available for credential handling and for producing the two iXBRL attachments that every CT submission requires.

It covers every return that HMRC accepts against CT online for accounting periods (APs) ending in the 2024/25 and 2025/26 regime. The core artefact is always the CT600 plus computation plus accounts; supplementary pages (CT600A, B, C, E, J, L, M) are conditional on what the company did in the AP. Claim notification and the R&D Additional Information Form (AIF) are separate pre-filing obligations that gate any R&D claim.

## When to use which return / supplementary page

Pick supplementary pages from what happened in the AP. Full catalogue in `references/ct600-main-return.md` (box-by-box on the main form) and per topic below.

- **CT600** — main return. Always required.
- **CT600A** — close company loans to participators outstanding at AP end. Triggers the 33.75% s455 charge. See `references/s455-close-company.md`.
- **CT600B** — controlled foreign companies (CFC charge). Rare for small UK companies; common for groups with overseas subs.
- **CT600C** — group and consortium relief, claims and surrenders.
- **CT600E** — charity/CASC exemption claims.
- **CT600J** — disclosable tax avoidance schemes (DOTAS/DASVOIT references).
- **CT600L** — R&D tax credits. Expanded in Apr 2024 for the merged scheme. See `references/r-and-d-claims.md`.
- **CT600M** — freeports and Investment Zone tax-site claims (enhanced SBA, enhanced capital allowances).
- **CT61** — *separate quarterly return*, not a supplementary page. Income tax withheld on interest/royalties paid. Due within 14 days of quarter end (31 Mar, 30 Jun, 30 Sep, 31 Dec).
- **Additional Information Form (AIF)** — mandatory from 8 Aug 2023 for **every** R&D claim. Filed via a separate HMRC digital form *before or with* the CT600. Missing AIF = claim rejected automatically.

If the user only mentions the *intent* ("I paid myself a director's loan I can't repay", "we built a new ML model last year"), map it to the right supplementary page — don't make them name the code.

## Core workflow

Every CT filing follows the same skeleton. Variations are covered in the references.

1. **Clarify the accounting period and entity.** Confirm with the user: `<UTR>` (10-digit Corporation Tax UTR), `<COMPANY_NUMBER>` (Companies House number), `<AP_START>`, `<AP_END>`. For long accounting periods (>12 months) this splits into two APs automatically — first 12 months then the remainder. **This is not optional** — HMRC rejects single-return submissions covering more than 12 months. See `references/ct600-main-return.md`.

2. **Check the filing and payment deadlines.** They are *different* dates, and people get this wrong constantly:
   - **Filing deadline**: 12 months after AP end.
   - **Payment deadline**: 9 months and 1 day after AP end (for non-QIP companies).
   - Quarterly instalments (QIPs): months 7, 10, 13, 16 counted from AP start for large companies (>£1.5m augmented profits, diluted by associated companies). Very-large (>£20m): months 3, 6, 9, 12. See `references/quarterly-instalments.md`.

3. **Gather the inputs.** Before touching the API, collect:
   - Signed statutory accounts for the AP (iXBRL-tagged — hand off to `ixbrl-tagging`).
   - Tax computation reconciling profit per accounts to taxable total profits (iXBRL-tagged).
   - Capital additions register (for AIA / Full Expensing / SBA claims — see `references/capital-allowances.md`).
   - Loss position: b/f losses, CY losses, any carry-back intent (see `references/loss-relief.md`).
   - Associated companies count at any point in the AP (dilutes the £50k/£250k marginal relief thresholds — see `references/rates-and-marginal-relief.md`).
   - R&D project write-ups + qualifying expenditure breakdown if claiming (see `references/r-and-d-claims.md`).
   - Directors' loan account balances at AP end (s455 — see `references/s455-close-company.md`).

4. **Authenticate to HMRC CT online.** Delegate to `hmrc-gateway-auth`. The CT API uses Government Gateway OAuth 2.0 with the `write:corporation-tax` scope. **Pause and ask the user to complete the Gateway sign-in flow themselves** — never type Gateway passwords or 2FA codes. Sandbox endpoint: `https://test-api.service.hmrc.gov.uk`. Production: `https://api.service.hmrc.gov.uk`. Always start in sandbox for a dry run before switching. See `references/api-walkthrough.md`.

5. **Draft the CT600.** Fill the main return box-by-box, then each required supplementary page. The core arithmetic flow is:
   - Box 1 — Profit per accounts (before tax)
   - → add-backs (depreciation, disallowables)
   - → deduct capital allowances (AIA + Full Expensing + WDA + SBA)
   - → deduct R&D additional deduction (SME pre-merged) *or* add RDEC/merged-scheme credit
   - → apply loss relief (CY, c/b, b/f)
   - = **Box 205 Taxable total profits**
   - → apply main rate 25% / small profits 19% / marginal relief (`references/rates-and-marginal-relief.md`)
   - = **Box 235 Tax due**
   - → deduct s455 credits, R&D payable credit, income tax deducted at source
   - = net tax payable / repayable

6. **Run an approval gate with the user.** Before submission, present a one-screen summary with the key figures: taxable profit (box 205), tax due (box 235), any R&D claim value (CT600L), s455 charge (CT600A), payment due date, any repayable credit. Use `AskUserQuestion` and wait for **explicit approval** — don't proceed on ambiguous responses. Precedent: approval must be something like `"Yes, submit"` or `"Approved, file it"`. This is the last reversible point before the return is on HMRC's ledger. Corrective action post-submit is an amended return (within 12 months of the filing deadline), which is visible on the company's CT history.

7. **Attach iXBRL accounts and iXBRL computation.** HMRC requires *both* attachments on every CT600 submission. Hand off tagging to `ixbrl-tagging` if not already done. The submission is rejected without both files, or if tagging is malformed. Common tagging errors are listed in `references/api-walkthrough.md`.

8. **Submit via the API.** `POST /organisations/corporation-tax/{utr}/returns` with the signed XML payload. Capture the HMRC correlation ID and IR mark returned on acceptance — these are the proof of filing, equivalent to a Companies House reference number. Submission status goes through `submitted` → `processing` → `accepted` or `rejected`. Poll the status endpoint until terminal.

9. **Schedule payment.** File acceptance doesn't pay the tax. Hand the user the payment reference (17-character, starts with the 10-digit UTR + `A00108A` style suffix for the specific AP), the amount, and the deadline. For QIP companies, schedule the four instalments. See `references/payments-and-late-filing.md`.

10. **Verify on the HMRC account.** Once accepted, the figures appear in the user's Business Tax Account under "Corporation Tax". Flag any discrepancy between what we submitted and what HMRC shows back — usually it matches, but if HMRC adjusts it silently (rare) you want to know.

## Cross-cutting principles (read before every filing)

### File first, pay separately

Submitting the CT600 does not trigger payment. HMRC does not debit anything. The user pays separately via bank transfer, direct debit, or card, using the AP-specific payment reference. Do not tell the user "filing is done" without the payment deadline reminder. See `references/payments-and-late-filing.md`.

### The two deadlines are different

- **Payment**: 9 months + 1 day after AP end. Interest accrues on late payment from this date at HMRC's late-payment rate (currently 7.5% — check latest rate).
- **Filing**: 12 months after AP end. £100 penalty at 1 day late; £200 at 3 months; tax-geared 10% at 6 months and a further 10% at 12 months on unpaid CT.

A company can file on time but still be fined for late payment, or vice versa. Always report both dates to the user.

### Marginal relief thresholds are diluted by associated companies

The £50k small-profits and £250k main-rate thresholds apply to a standalone company with a 12-month AP. They are divided by `(1 + number of associated companies at any point in the AP)` and pro-rated for short APs. Two companies under common control → each gets £25k / £125k. Miss this and the tax can be 6 percentage points too low. See `references/rates-and-marginal-relief.md`.

### Full Expensing and AIA stack — claim AIA on special-rate first

For APs starting on/after 1 April 2023, companies get 100% Full Expensing on main-pool plant/machinery *and* 50% First-Year Allowance on special-rate plant, *plus* the £1m Annual Investment Allowance that can be used on either. Optimal allocation: use AIA first on **special-rate** additions (integral features, long-life assets) because Full Expensing on main-rate is also 100%, so AIA is "wasted" on main-rate. See `references/capital-allowances.md`.

### R&D merged scheme applies from APs starting 1 Apr 2024

Two separate regimes still exist side-by-side:

- **Merged R&D Expenditure Credit scheme** — 20% above-the-line credit on qualifying R&D spend, treated as taxable income, net benefit ~15% for profitable companies. Replaces both the pre-merger SME enhanced deduction and the old RDEC for APs starting on/after 1 April 2024.
- **R&D-intensive SME (ERIS) scheme** — loss-making SMEs spending >30% of total expenditure on R&D get an enhanced 86% deduction and a 14.5% payable credit. This was tightened from the previous 40% intensity threshold.

For APs straddling 1 Apr 2024, spend is apportioned. **The R&D AIF is mandatory for every claim since 8 Aug 2023 — no AIF, no claim.** New claimants must submit a Claim Notification within 6 months of AP end. See `references/r-and-d-claims.md`.

### s455 loans are a timing charge, not a real cost

A close company lending money to a participator (usually a director-shareholder) that's still outstanding 9 months + 1 day after AP end triggers a 33.75% s455 tax charge, filed on CT600A. The charge is *refunded* when the loan is repaid, written off, or released — claim the refund on the CT600 for the AP in which repayment happens (timing rule: relief given 9 months + 1 day after the AP of repayment). Don't let the user panic — it's a cash-flow levy, not a permanent tax. See `references/s455-close-company.md`.

### Always approve before submission

The pre-submit approval gate is non-negotiable. Present taxable profit, tax due, R&D claim (if any), s455 charge (if any), payment date, and any refund. Use `AskUserQuestion`. Wait for explicit confirmation. Do not submit on inferred consent. Amended returns are possible within 12 months of the filing deadline but are visible on the CT history and invite additional HMRC scrutiny — avoid if possible.

### Never handle credentials

- Never type Government Gateway passwords, 2FA codes, or HMRC access tokens.
- `hmrc-gateway-auth` handles the OAuth dance — delegate to it and wait.
- Client-side tokens from `hmrc-gateway-auth` are scoped per-session; don't persist them.

## Per-topic instructions

Read only the references relevant to the current filing — SKILL.md plus one or two references is enough for most sessions.

- Main return box-by-box walkthrough: `references/ct600-main-return.md`
- Rates, small profits, marginal relief, associated companies: `references/rates-and-marginal-relief.md`
- Capital allowances (AIA, Full Expensing, SBA, WDA, asset classification): `references/capital-allowances.md`
- R&D claims (merged scheme, SME ERIS, AIF, claim notification): `references/r-and-d-claims.md`
- Loss relief (CY, carry-back, carry-forward, group relief): `references/loss-relief.md`
- s455 close company loans (CT600A): `references/s455-close-company.md`
- Quarterly instalment payments (QIPs): `references/quarterly-instalments.md`
- HMRC CT online API walkthrough (sandbox → production): `references/api-walkthrough.md`
- Payment references, late-filing penalties, discovery assessments: `references/payments-and-late-filing.md`

## Dependencies

This skill assumes:

- **`hmrc-gateway-auth`** — for Government Gateway OAuth 2.0 to obtain a `write:corporation-tax` token. Without it this skill cannot submit.
- **`ixbrl-tagging`** — for producing the two iXBRL attachments (statutory accounts + tax computation) that HMRC requires on every CT600. Without correctly tagged attachments the submission is rejected.

If either dependency is missing or the user is working manually through the GOV.UK portal instead of the API, fall back to the HMRC CT online portal walkthrough in `references/api-walkthrough.md` (section "Portal fallback") — but prefer the API route.

## Tools expected

- HMRC CT API over HTTPS — via `hmrc-gateway-auth` for the token, then direct `POST`/`GET` requests.
- **AskUserQuestion** — for the mandatory pre-submit approval gate and to disambiguate scope (which supplementary pages, which AP when long).
- **TaskCreate/TaskUpdate** — useful for multi-AP sessions, especially long-AP splits or when filing historical returns to catch up.
- **Read** / **Write** — for handling the iXBRL attachments on disk and writing submission logs.
- Sandbox-aware: always offer a dry-run against `test-api.service.hmrc.gov.uk` before production, particularly for first-time users of this skill or for returns with R&D or group-relief claims where a rejection mid-flow is expensive.

## When not to use this skill

- **Companies House filings** (AD01, CS01, etc.) — different system and credentials. Use `companies-house-filing`.
- **VAT, PAYE, Self Assessment** — separate HMRC APIs and skills. This skill is CT-only.
- **Non-resident companies with UK property income (NRCGT/ATED)** — overlaps with CT but has separate rules and forms (CT600 is used but with different supplementary pages and specialist guidance that is out of scope here).
- **Partnership or LLP returns** — LLPs file SA800 under Self Assessment, not CT600.
- **Consolidated group accounts preparation** — this skill files per-company CT600s. Group accounts preparation and intra-group eliminations are upstream of what this skill touches.
- **Tax planning or advisory work** — this skill files what the user has decided. Structural tax decisions (dividend vs salary, group restructures, demergers) require an adviser; do not invent positions in the return.
