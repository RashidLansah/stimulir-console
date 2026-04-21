---
name: paye-payroll
description: Complete UK PAYE payroll operations end-to-end via HMRC's RTI API — pay runs, Full Payment Submission (FPS) on/before pay date, monthly Employer Payment Summary (EPS), P45 leavers, Starter Checklist (A/B/C), year-end (final FPS, P60 by 31 May, P11D/P11D(b) by 6 July), statutory payments (SSP, SMP, SPP, ShPP, SPBP), directors' NIC (cumulative or alternative), payrolling benefits, Class 1A NI, Employment Allowance (£10,500 from Apr 2025), Apprenticeship Levy, off-payroll (IR35) indicators. Trigger on "run payroll", "FPS submission", "RTI", "new starter", "P45 leaver", "P60", "P11D benefits", "Class 1A NI", "director NIC", "Employment Allowance £10,500", "PAYE monthly payment", "employer NI 15%", "payroll year-end", "statutory sick pay", "maternity pay SMP", "payrolling benefits", "tax code change". Also intent — "pay my staff", "starter checklist", "someone left", "pay HMRC by the 22nd", "benefits in kind". Depends on `hmrc-gateway-auth`. Do not use for Companies House, VAT, or Corporation Tax.
---

# PAYE Payroll

## What this skill does

Operate a UK PAYE payroll scheme end-to-end against HMRC's Real Time Information (RTI) API: process pay runs, submit Full Payment Submission (FPS) on or before every pay date, submit monthly Employer Payment Summary (EPS) when required, handle the employee lifecycle (starter → ongoing → leaver), close the tax year (final FPS, P60, P11D, Class 1A), and reconcile what the employer owes HMRC by the 22nd of the following month (electronic).

This skill is API-first. All submissions go through `api.service.hmrc.gov.uk` using an OAuth 2.0 access token minted by the `hmrc-gateway-auth` skill. Browser automation is a fallback only when the API doesn't cover a flow (e.g. viewing the PAYE dashboard on HMRC's Business Tax Account).

Every employer with at least one paid employee must report under RTI. **FPS is due on or before the pay date** — late submissions incur a £100 penalty for the first offence in a tax year and escalate. EPS is due by the 19th of the following tax month. PAYE payment is due by the 22nd (electronic) or 19th (post) of the following tax month.

## When to use which submission

Pick based on what's happening in the payroll cycle. Full catalogue in `references/rti-fps.md` and `references/rti-eps.md`.

- **FPS** — every pay run, every employee paid, on or before pay date
- **EPS** — monthly by the 19th, when: claiming Employment Allowance, recovering statutory payments (SMP/SPP/ShPP/SPBP), CIS deductions suffered offset, reporting a nil payment month, or reporting apprenticeship levy
- **P45** — issued to a leaver; to HMRC via the leaver indicator on that final FPS
- **Starter Checklist** — for new starters without a P45; drives tax code selection (A/B/C declaration)
- **P60** — annual statement to employees by 31 May after tax year end
- **P11D** / **P11D(b)** — benefits in kind and Class 1A NI return, by 6 July; Class 1A payment by 22 July (electronic)
- **Payrolling benefits** — voluntary alternative to P11D until Apr 2026, then mandatory for most BIK; register with HMRC by 5 April before the tax year

P46 and Earlier Year Update (EYU) are obsolete — replaced by the Starter Checklist and FPS amendments respectively.

## Core workflow — a single pay run

Every pay run follows the same skeleton. Per-variant detail lives in the references.

1. **Establish scope.** Confirm with the user: which PAYE scheme (`<SCHEME_REF>`, e.g. `123/AB45678`), which pay frequency (weekly, 2-weekly, 4-weekly, monthly), the pay date, and which employees are in scope. If the employer has multiple schemes, pick one explicitly — FPS is per-scheme.

2. **Load employee master data.** For each employee, gather: `<PAYROLL_ID>`, `<NINO>` (or confirm NINO-absent flag), date of birth, current tax code (e.g. `1257L`, `1257L W1/M1`, `K475`, `S1257L`, `C1257L`, `BR`, `0T`), NI category (A, B, C, H, J, M, V, Z, etc.), director flag and NIC calculation method (cumulative or alternative), off-payroll indicator (IR35), starter/leaver status.

3. **Check for tax code changes.** HMRC issues P6 / P9 notices through the DPS (Data Provisioning Service) — see `references/tax-codes.md`. Apply any new codes from the effective date before calculating. A P9 at tax year start overrides the carry-forward code; a P6 mid-year is effective from the date stated on the notice.

4. **Calculate gross pay.** Salary, hours × rate, overtime, commission, bonus. Add any statutory payments due (see `references/statutory-payments.md`). Subtract salary sacrifice (pension, cycle-to-work) before tax where applicable.

5. **Apply the tax code.** Cumulative codes use year-to-date pay and tax. Week1/Month1 (W1/M1) codes ignore YTD and calculate on the period's pay alone. `K` codes add notional income. `S` / `C` prefixes apply Scottish / Welsh rates. Details in `references/tax-codes.md`.

6. **Calculate National Insurance.** Employee NI: 8% between PT (£12,570) and UEL (£50,270), 2% above UEL (2024/25 and 2025/26). Employer NI: **13.8% from 6 Apr 2024, rising to 15% from 6 Apr 2025**, with the Secondary Threshold dropping from £9,100 (2024/25) to **£5,000 (2025/26)**. Directors use annual thresholds — see `references/directors-nic.md`.

7. **Apply deductions.** Student Loan (Plan 1/2/4/5, postgraduate), pension contributions (relief at source or net pay), attachment of earnings orders, union dues. Record each separately on the FPS.

8. **Assemble the FPS payload.** Per-employee record with YTD and period figures: taxable pay, tax deducted, employee NIC, employer NIC, NI category, tax code, pay frequency, pay date, hours band, normal hours worked band, payment method. Starter and leaver indicators where applicable. Full JSON structure in `references/rti-fps.md`.

9. **Approval gate — show summary to the user.** Before hitting the API, present:
   - Pay period / pay date
   - Employee count
   - Total gross pay
   - Total PAYE (income tax) deducted
   - Total employee NIC + total employer NIC
   - Total statutory payments paid out
   - **HMRC payment due** = PAYE + employee NIC + employer NIC + student loan − statutory recoveries − Employment Allowance offset (if month 1 of the EA claim) − CIS offset

   Ask explicitly: *"Shall I submit this FPS to HMRC?"* Wait for a clear yes. FPS is the live, on-register submission — once accepted, corrections require another FPS with amended YTD figures.

10. **Submit to HMRC.** `POST` to the RTI FPS endpoint with the scheme's access token. See `references/api-walkthrough.md`. The response gives a correlation ID and a status. Store the correlation ID against the pay run for audit.

11. **Handle late submission (if applicable).** If the pay date has already passed, include a **late reason code** (A–H) in the submission header. Codes in `references/rti-fps.md`. Submitting late without a valid reason still files but exposes the employer to a Generic Notification Service (GNS) penalty warning.

12. **Record results.** Filing reference / correlation ID, period totals, HMRC payment due. Tell the user the payment deadline (22nd electronic / 19th post of the following tax month, where tax month = 6th to 5th).

## Monthly cycle — EPS and payment

1. **Decide if an EPS is needed this month.** Always required when claiming Employment Allowance (flag on the first EPS of the tax year), recovering statutory payments, reporting CIS suffered, or no employees were paid this month (nil payment). Detail in `references/rti-eps.md`.

2. **Submit EPS by the 19th.** It tells HMRC how much to reduce the PAYE liability by. Without it, HMRC expects the full FPS amount.

3. **Pay HMRC by the 22nd (electronic) / 19th (post).** Faster Payments, CHAPS, Bacs, direct debit. Reference format: `<ACCOUNTS_OFFICE_REF>` (e.g. `123PA00123456`) plus the tax-year/month suffix (`2526` + month, e.g. `25261` for tax month 1 of 2025/26 = 6 Apr – 5 May).

4. **Apprenticeship Levy.** Employers with annual pay bill > £3m pay 0.5% of the pay bill above £3m, reported monthly on EPS. See `references/rates-and-thresholds.md`.

## Cross-cutting principles (read these before every pay run)

### FPS must be on or before pay date

This is the single hardest rule. Every FPS submitted *after* the pay date must carry a late-reason code (A–H). The codes are narrow:

- **A** — notional payment (benefit that didn't involve a cash transaction at the time)
- **B** — expat/modified scheme
- **C** — notional payment, Class 1 NICs only
- **D** — payment subject to a declaration that tax will be paid
- **E** — no requirement to maintain a deductions working sheet
- **F** — impractical to report on time due to the nature of employment
- **G** — reasonable excuse
- **H** — correction to an earlier submission

"Forgot" isn't a valid reason. If a genuine reasonable excuse applies (system outage, illness), use **G** but keep evidence — HMRC can ask.

**Detection**: if the submission header's pay date is *before* `today()` and no late reason is set, stop and ask the user whether to set **G** with a reason or **H** if correcting.

### Approval gate before submit

Before submitting FPS or EPS, use `AskUserQuestion` with the full summary (employee count, totals, HMRC payment due). Require explicit user confirmation — precedent phrasing is `"Yes, submit FPS"`. Payroll submissions hit employees' tax records immediately; a wrong FPS means amendment FPS on the next pay date and awkward conversations with affected staff.

### Never handle credentials

- Never ask for, type, or retain HMRC Government Gateway user IDs or passwords.
- OAuth access tokens come from `hmrc-gateway-auth` — if no token is available, pause and ask the user to run that flow first.
- If the user pastes `<ACCOUNTS_OFFICE_REF>` or `<SCHEME_REF>` into chat, use them for the immediate submission only.

### Generalise every example

Use placeholders in guidance: `<SCHEME_REF>`, `<ACCOUNTS_OFFICE_REF>`, `<NINO>`, `<PAYROLL_ID>`, `<EMPLOYER_NAME>`. Never bake real client data into templates.

### Scheme scoping

Every FPS / EPS is scoped to one PAYE scheme. If the employer has multiple schemes (e.g. trading company + service company), confirm which one before calculating. Pay frequency is per-employee, not per-scheme — a scheme can mix weekly and monthly employees but each FPS should be one pay frequency per submission cycle.

### Always reconcile after submission

After FPS + EPS for a tax month:

- Total PAYE liability reported on FPS: `<X>`
- Statutory recoveries claimed on EPS: `<Y>`
- Employment Allowance offset (up to £10,500/year, first come first serve against employer NIC): `<Z>`
- **Net HMRC payment due** = X − Y − Z

Report this to the user with the 22nd-of-next-month deadline. If the figure is negative (very rare — happens with large SMP reclaims at small employers), it rolls forward as a credit against future months' liability.

## Per-topic instructions

For click-by-click / API-by-API on a specific area, read the relevant reference:

- Pay run cycle end-to-end: `references/pay-run-cycle.md`
- FPS payload and late reasons: `references/rti-fps.md`
- EPS payload and when required: `references/rti-eps.md`
- New starters (A/B/C declaration): `references/starter-checklist.md`
- Leavers and P45: `references/leaver-p45.md`
- Tax codes (1257L, K, S, C, W1/M1): `references/tax-codes.md`
- Directors' NIC (cumulative vs alternative): `references/directors-nic.md`
- Benefits in kind (P11D, P11D(b)): `references/benefits-in-kind.md`
- Payrolling benefits (voluntary now, mandatory Apr 2026): `references/payrolling-benefits.md`
- Statutory payments (SSP, SMP, SPP, ShPP, SPBP): `references/statutory-payments.md`
- Year-end (final FPS, P60, P11D): `references/year-end.md`
- Rates and thresholds (2024/25 and 2025/26): `references/rates-and-thresholds.md`
- Off-payroll working (IR35): `references/ir35-off-payroll.md`
- API walkthrough (FPS/EPS HTTP calls): `references/api-walkthrough.md`

Read only the references you need — SKILL.md plus two references is enough for most pay runs.

## Tools expected

- **`hmrc-gateway-auth`** skill — provides OAuth 2.0 access tokens for `write:hmrc-rti-paye` scope. Declare this dependency explicitly; pause the flow if no valid token is available.
- **HTTP client** (Python `httpx` or Node `fetch`) — for RTI API calls.
- **AskUserQuestion** — the pre-submit approval gate and disambiguation.
- **TaskCreate/TaskUpdate** — useful when running multiple pay runs or year-end in a single session.
- **Claude in Chrome** MCP tools — fallback when the API doesn't cover something (e.g. inspecting the PAYE balance on HMRC's Business Tax Account).

## When not to use this skill

- **Companies House filings** — use `companies-house-filing` for AD01, AP01, CS01, etc.
- **VAT returns** — use the `vat-mtd` skill (separate).
- **Corporation Tax (CT600)** — separate regime, separate API.
- **Self Assessment** — personal tax, not payroll.
- **Schemes with more than 250 employees on complex occupational pension, deemed employment intermediaries with heavy IR35 supply-chain reporting, or Construction Industry Scheme (CIS) deductions** — covered in principle but real-world volume needs a dedicated payroll bureau system (Sage Payroll, BrightPay, Xero Payroll, Moneysoft). Use this skill for small / mid employers (≤250 headcount) with standard PAYE.
- **Occupational pension scheme operation** — pensions under PAYE is covered, but master-trust / occupational pension administration is out of scope.
