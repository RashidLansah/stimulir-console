---
name: self-assessment
description: End-to-end UK Self Assessment filing for individuals and partnerships via the HMRC Self Assessment APIs. Covers SA100 plus SA101-SA110 supplementaries (employment, self-employment, partnership, UK property, foreign, trusts, capital gains, residence/non-dom), partnership returns SA800/SA800(PS)/SA801-SA804, SA303 to reduce payments on account, and SA302 output for mortgage lenders. Trigger on "file SA100", "self assessment", "directors tax return", "31 January deadline", "payments on account", "reduce payment on account", "SA303", "SA302 for mortgage", "partnership return", "SA800", "rental income tax", "capital gains tax return", "SA109", "non-resident director", "non-dom", "remittance basis", "FIG regime", "dividend allowance", "MTD ITSA", or any SAxxx form code. Also handles Class 2 / Class 4 NI and payments on account / balancing payment. Depends on hmrc-gateway-auth for Government Gateway / OAuth credentials. Do not use for Companies House filings, VAT, PAYE RTI, or Corporation Tax (CT600).
---

# UK Self Assessment filing

## What this skill does

File a UK Self Assessment return end-to-end against the HMRC Self Assessment APIs: collect the taxpayer's data, build the right combination of SA100 + supplementary pages (or SA800 for partnerships), retrieve HMRC's tax calculation, show the taxpayer what they owe and when, gate on explicit approval, submit the final declaration, and capture the submission receipt plus downloadable SA302.

This is **API-first**, not a screen-scrape of the HMRC personal tax account. It depends on the `hmrc-gateway-auth` skill for Government Gateway authentication, OAuth 2.0 user-restricted tokens, and fraud-prevention headers. Authentication is never handled here — pause and invoke that skill when credentials are needed.

Self Assessment covers individuals (sole traders, directors, landlords, investors, trustees, non-residents) and partnerships. It does **not** cover Corporation Tax (CT600), PAYE real-time information, or VAT — those are separate HMRC regimes with their own skills.

## When to use which form

Pick the main return plus any supplementary pages the taxpayer's income sources require. Full catalogue in `references/sa100-main-return.md`.

**Individual returns (SA100 family):**

- **SA100** — main individual return (always required)
- **SA101** — additional information (share schemes, life insurance gains, other reliefs)
- **SA102** — employment (one page per employment)
- **SA103S / SA103F** — self-employment short (turnover <£90k) / full
- **SA104S / SA104F** — partnership short / full (the partner's share)
- **SA105** — UK property (rental)
- **SA106** — foreign income
- **SA107** — trusts, settlements and estates
- **SA108** — capital gains
- **SA109** — residence, remittance basis, non-domicile
- **SA110** — tax calculation summary (produced alongside the main return)

**Partnership returns (SA800 family):**

- **SA800** — partnership return (filed by the nominated partner)
- **SA800(PS)** — partnership statement (one per partner, full or short)
- **SA801** — partnership UK property supplementary
- **SA802** — partnership foreign supplementary
- **SA803** — partnership savings and investments
- **SA804** — partnership disposal of chargeable assets

**Ad hoc:**

- **SA303** — claim to reduce payments on account
- **SA302** — tax calculation output (commonly requested by mortgage lenders)

If the user mentions only the *intent* ("file my tax return", "I've got rental income", "my partnership's tax return"), map it to the right form combination — don't make them name codes. Map self-employment + rental + dividends + interest → SA100 + SA103 + SA105 + SA100 dividends/interest boxes.

## Core workflow

Every Self Assessment filing follows the same skeleton. Per-form detail lives in `references/`.

1. **Identify the taxpayer and year.** Confirm with the user: full name, **UTR** (`<UTR>` — 10 digits), **NINO** (`<NINO>` — e.g. `QQ123456C`), tax year being filed (e.g. `2024-25` covering 6 April 2024 – 5 April 2025), and the **filing deadline** (31 Oct paper, **31 Jan online**). For partnerships also confirm the partnership UTR and the nominated partner's details.

2. **Pause for credentials.** Invoke the `hmrc-gateway-auth` skill to obtain a user-restricted OAuth token with the `read:self-assessment write:self-assessment` scopes, the Government Gateway ID, and the fraud-prevention header set (`Gov-Client-*`, `Gov-Vendor-*`). **Never type the password or 2FA code yourself** — the user signs in through their own browser. Store the access token in session memory only.

3. **Decide which forms are needed.** Walk the taxpayer's income sources against the list above. Common combinations:
   - **Director, salary + dividends only** → SA100 (employment box set + dividend boxes) + SA102. See `references/director-return.md`.
   - **Sole trader** → SA100 + SA103S or SA103F. Class 2 voluntary under threshold; Class 4 auto-calculated.
   - **Landlord** → SA100 + SA105. See `references/rental-income.md`.
   - **CGT disposal** → SA100 + SA108. See `references/capital-gains.md`.
   - **Non-resident / non-dom** → SA100 + SA109. See `references/non-resident-domicile.md`.
   - **Partner** → partnership files SA800 + SA800(PS); each partner files SA100 + SA104 referencing their partnership share. See `references/partnership-return.md`.

4. **Gather data.** For each form section, collect the numeric inputs in **pounds and pence**, not rounded. Figures reference **2024/25** and **2025/26** rates (see `references/rates-and-allowances.md`). Where the user has third-party data (P60, P45, P11D, dividend vouchers, broker statements, letting-agent statements) prefer exact figures over estimates.

5. **Build the return payload.** Use the HMRC Self Assessment API endpoints — walkthrough in `references/api-walkthrough.md`. High-level sequence:
   - `POST /individuals/self-assessment/api/{taxYear}/...` to submit each section (employment, self-employment, property, dividends, CGT, foreign, etc.).
   - `POST /individuals/calculations/{nino}/self-assessment` — trigger HMRC's calculation.
   - `GET /individuals/calculations/{nino}/self-assessment/{calculationId}` — retrieve the computed tax, payments on account, and balancing payment.

6. **Show the summary — approval gate.** Before final declaration, present a summary table: total income (by source), total allowances used, total tax & NI due, **payments on account** for the following year, **balancing payment** due 31 January, **second payment on account** due 31 July. Call this out explicitly; the amount and date both matter. See "Approval gate before submit" below.

7. **Submit the final declaration.** Only after the user says **"Yes, submit now"** (or equivalent), call the submission endpoint — for SA this is typically the "crystallise" / final declaration step: `POST /individuals/calculations/{nino}/self-assessment/{calculationId}/final-declaration`. Capture the HMRC receipt reference.

8. **Retrieve the SA302 and payment reference.** `GET /individuals/calculations/.../tax-calculation` for the SA302 output (PDF or JSON — mortgage lenders usually want the stylised HMRC version). Give the user their payment reference (their UTR followed by `K` — e.g. `1234567890K`) and the payment URL: `https://www.tax.service.gov.uk/pay/self-assessment`.

9. **Verify acceptance.** Poll `GET /individuals/self-assessment/api/.../submission-status` or re-check the calculation endpoint for `status: "accepted"`. For partnerships, verify the partner-level SA100 filings separately — each partner's return is independent of SA800.

## Cross-cutting principles (read before every filing)

### Deadlines are strict and penalties stack

- **31 October** — paper return deadline (very rarely used; online is default).
- **31 January** — online return deadline **and** balancing payment **and** first payment on account all due the same day.
- **31 July** — second payment on account.
- **Late filing**: £100 automatic penalty the day after 31 Jan. Daily penalties of £10/day from 3 months late (up to £900). Further 5% or £300 penalties at 6 and 12 months.
- **Late payment**: interest accrues from 1 Feb. 5% surcharge if unpaid at 30 days, 6 months, 12 months.
- If the user is close to or past the deadline, surface this in the summary before submit.

### Payments on account

Payments on account (POA) are advance payments towards next year's tax. Each POA is **50% of the prior year's tax liability**, excluding CGT and excluding Student Loan. POA are **not due** if:

- The prior year's SA tax liability was **under £1,000**, **or**
- **80% or more** of that liability was collected at source (usually via PAYE).

If the taxpayer's income will fall (retirement, stopped trading, one-off bonus year), they can file **SA303** to reduce the POA. Over-reduction triggers interest; under-reduction is fine. Default to reducing only when evidence supports it, and always document the reason given to HMRC.

Full detail in `references/payments-on-account.md`.

### Personal Allowance taper and dividend allowance

- **Personal Allowance**: £12,570 (2024/25 and 2025/26), tapered £1 for every £2 of adjusted net income above **£100,000**, fully gone by **£125,140**.
- **Dividend allowance**: **£500** from 2024/25 (reduced from £1,000 in 2023/24 and £2,000 before that).
- **Starting rate for savings**: £5,000 — available only when non-savings income is below the Personal Allowance + £5,000 band.
- **Personal Savings Allowance**: £1,000 basic rate / £500 higher rate / £0 additional rate.
- **CGT Annual Exempt Amount**: **£3,000** from 2024/25 (was £6,000 in 2023/24, £12,300 in 2022/23).

Full rate table in `references/rates-and-allowances.md`.

### Non-domicile regime replacement (from 6 April 2025)

The remittance basis and non-dom status are **abolished from 6 April 2025**. Replaced by the **4-year Foreign Income and Gains (FIG) regime** for new UK arrivals (no UK tax residence in any of the prior 10 tax years). Transitional rules apply for existing non-doms.

- **Until 2024/25**: file SA109 with arising vs remittance basis claim; RBC of £30k (7 of last 9 years) or £60k (12 of last 14).
- **From 2025/26**: file SA109 with FIG claim if eligible; no RBC.

See `references/non-resident-domicile.md`.

### Residential property CGT — 60-day reporting

A disposal of **UK residential property** generating a gain must be reported **within 60 days of completion** via the standalone CGT on UK Property service — **and** included on the SA108 on the annual return. The two filings are not alternatives. If the taxpayer missed the 60-day report, flag it — late-reporting penalties apply separately from SA late-filing penalties.

Full detail in `references/capital-gains.md`.

### Finance cost restriction (landlords)

Residential-property mortgage interest and other finance costs are **not deductible** from rental income. Instead the landlord gets a **basic-rate (20%) tax credit** against their tax liability. Report the gross rental income, deduct non-finance expenses only, then compute the credit on SA105.

### MTD for ITSA — phased in from April 2026

**Making Tax Digital for Income Tax Self Assessment** becomes mandatory:

- **6 April 2026** — sole traders and landlords with **gross income > £50,000** (combined self-employment + property).
- **6 April 2027** — the threshold drops to **£30,000**.
- **6 April 2028** — expected to extend to **£20,000** (subject to confirmation).

Under MTD ITSA the taxpayer must:

1. Keep digital records in compatible software.
2. Submit **quarterly updates** (per income source) to HMRC.
3. Submit an **end-of-period statement (EOPS)** for each source.
4. Submit a **final declaration** replacing the old SA100.

SA100 continues for anyone outside the thresholds or excluded (partners in partnerships, non-residents, certain trustees). See `references/mtd-itsa-2026.md`.

### Approval gate before submit

Before calling the final declaration endpoint, build a summary and ask explicitly:

> Ready to submit Self Assessment for **[name]**, **UTR `<UTR>`**, tax year **2024/25**.
>
> **Total income**: £X (employment £a, self-employment £b, property £c, dividends £d, interest £e, CGT £f, foreign £g).
> **Total tax and NI**: £Y.
> **Balancing payment due 31 January 2026**: £Z1.
> **First payment on account due 31 January 2026**: £Z2.
> **Second payment on account due 31 July 2026**: £Z3.
> **Total due on 31 Jan 2026**: £(Z1+Z2).
>
> Confirm to submit.

Wait for the user to reply with explicit confirmation — "Yes, submit now" or equivalent. Don't proceed on a tentative "ok" or "looks fine". After submission, amendments require a formal amended return and — if the changed figure lowers tax — can be challenged by HMRC.

### Never handle credentials

- Never type the Government Gateway password, 2FA code, or HMRC OTP.
- OAuth access tokens live in session memory only — never write them to `tasks/`, `.env`, or commit them.
- When a token expires mid-session, pause and re-invoke `hmrc-gateway-auth` for a refresh.

### Always verify acceptance and capture receipts

After the final declaration:

- Capture the **HMRC submission reference** (CRN-style identifier from the API response).
- Retrieve and store the **SA302** (plain-JSON calculation *and* the formatted PDF if the user wants mortgage-lender proof).
- Share the **payment reference** (`<UTR>K`) and payment URL with the user.
- Log the filing in `tasks/` if operating in a project-management context.

## Per-form instructions

Read only the references relevant to the current filing. SKILL.md plus one or two references is usually enough.

- Main return structure and SA100 sections: `references/sa100-main-return.md`
- Typical director (salary + dividends): `references/director-return.md`
- Partnership returns — SA800 and SA104: `references/partnership-return.md`
- Landlords — SA105: `references/rental-income.md`
- Capital gains — SA108 and 60-day property rule: `references/capital-gains.md`
- Non-resident / domicile / FIG regime — SA109: `references/non-resident-domicile.md`
- Payments on account, balancing payment, SA303: `references/payments-on-account.md`
- Rates, allowances, thresholds (2024/25, 2025/26): `references/rates-and-allowances.md`
- MTD ITSA from April 2026: `references/mtd-itsa-2026.md`
- API walkthrough — endpoints, payloads, final declaration: `references/api-walkthrough.md`

## Dependencies

- **`hmrc-gateway-auth` skill** — required. Provides OAuth 2.0 tokens, Government Gateway sign-in, and the `Gov-Client-*` / `Gov-Vendor-*` fraud-prevention header set. This skill will pause and invoke it whenever a call needs authentication.
- **AskUserQuestion** — for the pre-submit approval gate and for disambiguating form-combination choices.
- **TaskCreate / TaskUpdate** — optional, useful when filing multiple taxpayers' returns in a batch (household, partnership plus each partner, etc.).

## When not to use this skill

- **Corporation Tax (CT600)** — separate regime for limited companies. Different filing route (HMRC + Companies House joint filing or software-only).
- **PAYE Real-Time Information (RTI)** — the employer side of payroll. Not on SA.
- **VAT returns** — MTD for VAT, separate API, separate skill.
- **Companies House filings** — use `companies-house-filing` for AD01, CS01, AP01, etc.
- **Trust and Estate Tax Return (SA900)** — trustees of a relevant trust file SA900, not SA100. Out of scope here; SA107 covers beneficiaries receiving trust income.
- **R40 repayment claims** — for non-SA taxpayers reclaiming tax on savings interest or PPI. Different form, not an SA return.
