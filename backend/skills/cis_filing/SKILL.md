---
name: cis-filing
description: Complete UK Construction Industry Scheme (CIS) compliance for contractors via the HMRC CIS API. Use to file a monthly CIS300 return, verify a subcontractor, assign a deduction rate (0% gross / 20% registered / 30% unregistered), issue CIS302 payment-and-deduction statements, register or de-register as contractor (CIS305/CIS341), onboard a new subcontractor, file a nil return, or offset CIS suffered against PAYE (Ltd subs via EPS). Trigger on "CIS return", "CIS300", "construction industry scheme", "subcontractor verification", "CIS deduction 20%", "30% deduction unregistered", "gross payment status", "CIS monthly return due", "contractor PAYE", "offset CIS suffered", "CIS statement", "CIS registration", UTR verification, or a contractor paying subcontractors. Infer the sub-flow from intent. Depends on hmrc-gateway-auth; cross-refs paye-payroll (EPS offset) and self-assessment (sole-trader credit).
---

# CIS Filing

## What this skill does

Drive UK Construction Industry Scheme filings end-to-end via the HMRC CIS API: verify subcontractors, calculate deductions, submit monthly CIS300 returns by the 19th of the following tax month, issue payment-and-deduction statements, and (for limited-company subcontractors) offset CIS suffered against PAYE liabilities via EPS. Filing on time and correctly avoids the standard late-filing penalty ladder (£100 → £200 → greater of £300 or 5% → repeat), which stacks fast for dormant nil months.

This skill covers every CIS obligation a UK contractor carries monthly. The tax month runs **6th to 5th** and the CIS300 is due by the **19th of the following month**. API-first: all submissions go through HMRC's CIS API authenticated via `hmrc-gateway-auth`. We only fall back to the HMRC online service (PTA / BTA) when an endpoint isn't exposed on the API — registration is the main example.

## When to use which form

Pick the form based on what the user is trying to do. Full detail is in `references/`.

- **CIS300** — monthly contractor return, one per tax month. Due by the 19th. See `references/cis-monthly-return.md`.
- **CIS301** — subcontractor verification, returns a verification reference + deduction rate (gross / net 20% / net 30%). See `references/subcontractor-verification.md`.
- **CIS302** — payment & deduction statement to an individual subcontractor. Usually auto-generated from the CIS300. Must reach the subcontractor within 14 days of the end of the tax month. See `references/statements-to-subcontractors.md`.
- **CIS305** — register as a contractor (sole trader, partnership, or company). Usually added to an existing PAYE scheme. See `references/contractor-registration.md`.
- **CIS341** — de-register as a contractor when no longer engaging subcontractors.
- **EPS (PAYE RTI)** — for limited-company subcontractors, used monthly to offset CIS suffered against PAYE due. Delegated to `paye-payroll`. See `references/subcontractor-suffered-offset.md` for the CIS-side hand-off.
- **Subcontractor registration** — sole traders register for CIS as part of Self Assessment; companies through CT. Covered briefly in `references/contractor-registration.md` and the bulk in `self-assessment`.

If the user mentions only the *intent* ("file my CIS return", "verify a new subbie", "get gross status"), map it to the right sub-flow — don't make them name CIS300 / CIS301 / CIS305.

## Core workflow

Every monthly cycle follows the same skeleton. Per-form variations live in the references.

1. **Clarify scope.** Confirm with the user:
   - Which contractor scheme (`<SCHEME_REF>` — 3 digits / alphanumeric suffix, e.g. `123/AB456`)?
   - Which tax month (tax-month reference `YYYY-MM`, where the month is the month of the 5th — e.g. payments made 6 Mar – 5 Apr file under tax month ending 5 Apr)?
   - How many subcontractors paid this month?
   - Is this a nil month? (Still file — see `references/nil-returns.md`.)

2. **Authenticate.** Invoke `hmrc-gateway-auth` to obtain a bearer token scoped to `write:cis` / `read:cis`. **Pause and ask the user to complete Government Gateway sign-in + 2FA themselves** — never type their credentials. Confirm which contractor UTR / scheme is selected before any write call.

3. **Verify every subcontractor paid this month.** For each `<SUB_UTR>`:
   - If previously verified and active (paid within last 2 years, not marked inactive), reuse the stored deduction rate + verification reference.
   - If new, inactive >2 years, or no payment for 6 months (inactive indicator), call the CIS301 verification endpoint. Outcomes: `gross` (0%), `netStandard` (20%), or `netHigher` (30% — HMRC could not match the subcontractor; this is the fallback).
   - Record the **verification reference** (format `V` + 10 digits, e.g. `V1234567890`). Required on the CIS300 and on the CIS302 statement.

4. **Compute deductions per subcontractor.** For each line:
   - Gross payment total for the tax month (labour + materials + VAT if applicable — though CIS calculations strip VAT out).
   - **Labour element** (CIS applies only to labour). Materials are excluded — either the subcontractor supplies a breakdown or the contractor estimates reasonably.
   - Apply the verified deduction rate to the labour element: 0% / 20% / 30%.
   - CIS deduction = `labour_element × deduction_rate`. Net payment = `gross − deduction`.

5. **Approval gate — show totals and wait for explicit confirmation.** Before calling the CIS300 submit endpoint, present a table:

   | Subcontractor | UTR | Verification ref | Rate | Gross | Materials | Labour | Deduction | Net |
   |---|---|---|---|---|---|---|---|---|
   | `<NAME>` | `<SUB_UTR>` | `V...` | 20% | £x | £x | £x | £x | £x |
   | ... | ... | ... | ... | ... | ... | ... | ... | ... |
   | **TOTAL** |  |  |  | **£X** | **£X** | **£X** | **£X** | **£X** |

   Also state the month reference and the tax month dates. Ask `AskUserQuestion`: *"Submit CIS300 for tax month ending 5 `<MONTH>` `<YEAR>`? Totals above. Reply 'Yes, submit now' to proceed."* Do not proceed without an affirmative answer equivalent to "Yes, submit now".

6. **Submit the CIS300.** POST to the CIS API submission endpoint (see `references/api-walkthrough.md`). Capture the returned `submissionId` / IR-mark.

7. **Issue payment & deduction statements (CIS302).** Within 14 days of the tax month end, send each subcontractor their statement with: contractor name + address + scheme ref, subcontractor UTR + name, verification reference (if net-deducted), tax month, gross amount, materials, labour, deduction. See `references/statements-to-subcontractors.md`.

8. **Pay HMRC.** CIS deductions are due to HMRC by the **22nd** (electronic) or **19th** (post) of the following tax month — same window as PAYE. If the contractor also runs PAYE, the CIS deductions are combined into a single payment against the PAYE accounts office reference. If the contractor is *also* a limited-company subcontractor suffering CIS, the EPS offset happens before payment — see `references/subcontractor-suffered-offset.md`.

9. **Record and verify.** Store the submission ID, IR-mark, and per-subcontractor statement references. Retrieve the return via the CIS API's read endpoint a few minutes after submission to confirm HMRC has it. Report back to the user with submission ID + totals + next due date.

## Cross-cutting principles (read these before every filing)

### Always file something — nil returns matter

If the contractor is registered and made **no** payments to subcontractors in the tax month, you must still file a **nil return**. Missing a nil return triggers the same £100 penalty as missing a real one, and the ladder compounds. See `references/nil-returns.md`. The right guardrail: at the start of every tax month, ask the user *"Did you pay any subcontractors between 6 `<PREV>` and 5 `<CURR>`? If no, we file nil."*

### Labour vs materials — CIS only bites labour

Only the labour element suffers deduction. Materials (including plant hire where agreed, consumables, fuel for plant, manufactured-off-site components) are excluded. The deduction base is `gross − materials`, i.e. the labour element.

- If the subcontractor provides a materials breakdown on their invoice, use it.
- If not, the contractor must make a **reasonable estimate**. Document the basis (e.g. "industry-standard 30% materials for brickwork") in case of HMRC enquiry.
- **Overstating materials understates the deduction** and is the commonest CIS mistake HMRC flags. When in doubt, err toward a lower materials figure.

### Deduction rate fallback defaults to 30%

When the CIS301 verification call returns `netHigher` or when HMRC cannot match the subcontractor's UTR + name combination, **default to 30%**. Don't assume 20% because "they're probably registered" — HMRC would rather you over-deduct than under-deduct. The subcontractor reclaims any excess via their SA return or CT return. Details in `references/deduction-rates.md`.

### Gross payment status requires three tests

To pay a subcontractor at 0%, they must hold gross payment status (GPS). HMRC applies three tests annually:

- **Business test** — runs a construction business in the UK, has a business bank account.
- **Turnover test** — £30k/year per sole trader or partner, or £100k/company (net of materials).
- **Compliance test** — all HMRC filings + payments up to date for the last 12 months.

Full detail in `references/deduction-rates.md`. GPS is revoked if any test fails on HMRC's annual Tax Treatment Qualification Test (TTQT) — the subcontractor drops to 20%. Always **re-verify** if you've been told a subcontractor has changed status, even mid-year.

### The EPS offset link (Ltd company subcontractors)

If the user's company is **both** a contractor (paying subs) and a subcontractor (suffering CIS from main contractors):

- CIS **deducted from them** (suffered) is recorded monthly on the **EPS** via `paye-payroll` (`<EPS_CIS_SUFFERED>` field).
- HMRC offsets the suffered amount against the PAYE/CIS due for the same month.
- If suffered > due, the credit rolls forward. At year-end (5 April), any net credit can be **refunded** — the claim goes through `self-assessment` for the SA side or direct to the PAYE/CT unit.

Sole traders can't use EPS — their CIS suffered is credited through `self-assessment` against SA income tax + Class 4 NI at year-end. See `references/subcontractor-suffered-offset.md`.

### Re-verify inactive subcontractors

- **No payment for 6 months** → mark inactive. Re-verify before the next payment.
- **No payment for 2 years** → HMRC auto-marks inactive. Always re-verify.
- A change of business structure (sole trader → Ltd, partnership → Ltd) is a new entity — verify the new UTR, don't reuse the old verification reference.

### Never handle credentials

- Never type Government Gateway IDs, passwords, or 2FA codes.
- Subcontractor UTRs and names are fine to type — they're per-subcontractor data, not personal login credentials.
- Delegated CIS authorisation (agent code) is handled in `hmrc-gateway-auth`; don't improvise OAuth on your own.

### Always verify on HMRC side after submission

After every CIS300 submit, call the CIS API's **retrieve return** endpoint for the same scheme ref + month. Confirm the response matches what you sent (totals, subcontractor count, IR-mark). Report the submission ID to the user. If the retrieve endpoint returns 404 for more than 15 minutes, surface it — HMRC's side may be delayed or the submission may not have landed.

## Per-form instructions

For the detailed walkthrough on a specific sub-flow, read the relevant reference file. Read only the references relevant to the current task — SKILL.md plus one reference is usually enough.

- Monthly return (CIS300): `references/cis-monthly-return.md`
- Subcontractor verification (CIS301): `references/subcontractor-verification.md`
- Deduction rates (0% / 20% / 30%) and GPS tests: `references/deduction-rates.md`
- Contractor registration (CIS305): `references/contractor-registration.md`
- Offsetting CIS suffered (Ltd subs, EPS link): `references/subcontractor-suffered-offset.md`
- Statements to subcontractors (CIS302): `references/statements-to-subcontractors.md`
- Nil returns: `references/nil-returns.md`
- HMRC CIS API endpoint walkthrough: `references/api-walkthrough.md`
- VAT domestic reverse charge link: `references/domestic-reverse-charge-link.md`

## Tools expected

- **HMRC CIS API client** (REST, OAuth 2.0 bearer token via `hmrc-gateway-auth`).
- **`hmrc-gateway-auth` skill** — required dependency for Government Gateway sign-in, 2FA, and token refresh.
- **`paye-payroll` skill** — cross-reference for EPS offset of CIS suffered (Ltd-company subcontractors).
- **`self-assessment` skill** — cross-reference for sole-trader subcontractor CIS credit claim at year-end.
- **AskUserQuestion** — for the pre-submit approval gate and to disambiguate when the tax month or subcontractor list is ambiguous.
- **TaskCreate/TaskUpdate** — useful when processing multiple contractors or catching up backdated months in one session.

## When not to use this skill

- **VAT returns** — use a VAT skill. But see `references/domestic-reverse-charge-link.md` because CIS status often triggers VAT DRC applicability.
- **PAYE RTI (FPS / EPS) beyond the CIS suffered field** — use `paye-payroll`. This skill only owns the CIS side of the EPS.
- **Self Assessment / Corporation Tax** — use `self-assessment` or a CT skill. The CIS suffered credit at year-end is claimed there, not here.
- **CIS prior to 2007 legacy schemes** — historical schemes (CIS4, CIS5, CIS6 cards) are obsolete; this skill assumes the modern verification-based scheme.
- **Non-UK construction** — CIS is UK-only. Equivalent overseas withholding schemes (Ireland's RCT, etc.) are out of scope.
