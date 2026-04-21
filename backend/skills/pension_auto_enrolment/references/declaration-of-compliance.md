# Declaration of Compliance (TPR portal)

The Declaration of Compliance is the employer's legal statement to The Pensions Regulator that they've met their AE duties. It's filed once at the end of the initial duties-start window, then every 3 years as a re-declaration. The portal is browser-only — no API — so this is a Claude-in-Chrome flow, similar in shape to the `companies-house-filing` skill.

## URLs

| Purpose | URL |
|---------|-----|
| TPR portal sign-in | `https://trc.thepensionsregulator.gov.uk/` |
| Declaration of Compliance landing | `https://trc.thepensionsregulator.gov.uk/en/employers/declaration-of-compliance` |
| Re-declaration landing | `https://trc.thepensionsregulator.gov.uk/en/employers/re-declaration-of-compliance` |
| Not an employer (claim exemption) | `https://trc.thepensionsregulator.gov.uk/en/employers/i-don-t-need-a-pension-scheme/` |
| Guidance — Declaration checklist | `https://www.thepensionsregulator.gov.uk/en/employers/declare-your-compliance` |

## The 5-month window (first Declaration)

The first Declaration of Compliance must be filed **within 5 calendar months of the duties start date**. The deadline falls on the last day of the 5th month after duties start.

Example: duties start date **2024-03-15** → Declaration deadline **2024-08-14**.

File late → fixed £400 penalty. Escalating daily penalties (£50-£10,000/day depending on PAYE scheme size) kick in if the breach persists. See `references/non-compliance-penalties.md`.

## Before you start

You need to hand:

- **Government Gateway ID** for the employer (the user signs in — don't handle credentials).
- **PAYE reference** and **Accounts Office reference** — the same `<PAYE_REF>` / `<AO_REF>` used on PAYE submissions (e.g. `<PAYE_REF>` in format `123/AB12345`).
- **Letter code** from TPR — a 10-digit number on TPR correspondence, used to link the employer to their AE record. If lost, retrieve via `https://www.thepensionsregulator.gov.uk/en/employers/new-employers/letter-code`.
- **Duties start date** (see `references/duties-and-triggers.md`).
- **Scheme name and provider** — e.g. NEST, The People's Pension, Smart Pension.
- **Employer Pension Scheme Reference** (`<PAPDI>` — confusingly, TPR calls this the "PAPDI" or "employer pension scheme reference"). Provider-issued.
- **Worker counts** at duties start / assessment date, broken down by category.
- **Postponement** details if used.

## Core walkthrough

1. **Open the TPR portal in a fresh tab.** Use `tabs_create_mcp` to get a clean tab. Navigate to `https://trc.thepensionsregulator.gov.uk/` and click **Sign in with Government Gateway**.

2. **Pause for sign-in.** Tell the user: "Please sign in with your Government Gateway credentials and complete 2FA. Let me know when you're on the TPR dashboard." Don't type passwords.

3. **Confirm the correct employer.** If the user's Gateway account has multiple PAYE schemes, TPR shows a picker. Verify with the user that the PAYE reference matches before proceeding.

4. **Start the Declaration.** From the dashboard, click **Declaration of Compliance**. First-time filers land on a multi-step form; re-declarers land on the re-declaration variant.

5. **Fill the form section by section.** TPR's form is broken into numbered sections:

   **Section 1 — Employer details**
   - PAYE reference: `<PAYE_REF>`
   - Accounts Office reference: `<AO_REF>`
   - Letter code: 10-digit from TPR correspondence
   - Duties start date: `YYYY-MM-DD`
   - Number of workers employed on the duties start date (total, all categories)

   **Section 2 — Scheme details**
   - Scheme name (e.g. `The People's Pension`, `NEST`, `Smart Pension Master Trust`)
   - Provider name
   - Employer Pension Scheme Reference / `<PAPDI>`
   - Scheme type: occupational / personal / master trust — the provider can tell the user; NEST, People's Pension, and Smart are all master trusts
   - Contribution basis: qualifying earnings / Set 1 / Set 2 / Set 3 — see `references/contribution-rates.md`

   **Section 3 — Worker categories**
   - Total eligible jobholders automatically enrolled
   - Total eligible jobholders already in a qualifying scheme on duties start date (no enrolment needed)
   - Total eligible jobholders enrolled via postponement
   - Total non-eligible jobholders and entitled workers
   - Total workers for whom postponement was used
   - Total workers who were in a scheme with no AE duties applying (e.g. director-only scheme)

   These numbers must sum consistently — the form validates internally. Double-check the arithmetic before submit.

   **Section 4 — Contact details for the declarer**
   - Declarer name, job title, email, phone
   - Relationship to employer: director / company secretary / payroll manager / authorised agent
   - The declarer is making a legal statement; the name here is the named signatory

6. **Review screen.** TPR shows a "Check your answers" screen. Screenshot it.

7. **Approval gate.** Before clicking **Submit**, use `AskUserQuestion` with the full summary:

   ```
   About to submit Declaration of Compliance for <EMPLOYER_NAME>:
   - PAYE: <PAYE_REF>
   - Duties start: <YYYY-MM-DD>
   - Total workers at duties start: N
     - Eligible jobholders enrolled: N
     - Already in qualifying scheme: N
     - Non-eligible jobholders: N
     - Entitled workers: N
     - Postponed: N
   - Scheme: <SCHEME_NAME> (<PROVIDER>)
   - Scheme ref (PAPDI): <PAPDI>
   - Contribution basis: <QE | Set 1 | Set 2 | Set 3>
   - Declarer: <NAME>, <JOB_TITLE>

   Submit now?
   ```

   Wait for explicit confirmation (user says "yes, submit" or equivalent). Don't proceed on silence.

8. **Submit.** Click **Submit Declaration**. TPR returns a confirmation screen with a reference number — capture it. Format is a UUID-like string, not a short code.

9. **Download the receipt.** TPR emails a PDF receipt to the declarer's email. The portal also has a "Download receipt" link on the confirmation page. Save both — the PDF is the legal record.

10. **Verify on the TPR dashboard.** The employer's dashboard should now show status **"Declaration submitted"** with the submission date. If it still shows **"Declaration outstanding"** after 5 minutes, refresh and check again; if still outstanding, TPR support at `pensions.regulator@tpr.gov.uk` is the escalation.

## Mandatory fields — don't skip

All fields in sections 1-4 above are mandatory. The form's Submit button stays disabled until every section is complete and internally consistent. Common validation errors:

- **Worker counts don't add up.** Eligible + non-eligible + entitled must equal total workers. Postponed counts overlap — they're a subset of the category totals, not a separate bucket.
- **PAPDI format.** Providers use different formats. NEST uses `EMP` followed by 7 digits (e.g. `<PAPDI>` = `EMP1234567`); People's Pension uses `B&CE` followed by 6 digits; Smart Pension uses a long UUID. Use the format the provider gave you verbatim.
- **Letter code doesn't match PAYE.** TPR cross-checks the letter code against the PAYE reference internally. If mismatched, the form rejects with "check your letter code" — usually means the user is signed in under the wrong Gateway account.
- **Duties start date in the future.** Form rejects. Must be on or before today.

## Re-declaration cadence

Every 3 years from the duties start date, the employer must file a **re-declaration** confirming they've reassessed the workforce and re-enrolled anyone who should be.

**Window:** 6 months, starting 3 months **before** the 3rd anniversary of the duties start date and ending 3 months **after**.

Example: duties start date **2022-03-15** → re-declaration window is **2024-12-15 to 2025-06-15**.

The re-declaration form is a simpler variant of the Declaration — TPR already has the baseline employer details, so it mostly asks:

- Have any workers been re-enrolled in the cycle? (Yes / No / N/A)
- Worker counts at the re-enrolment date
- Scheme details if changed since last declaration
- Confirmation the employer has reassessed

Same approval gate, same confirmation, same receipt capture. See `references/re-enrolment.md` for the re-assessment logic that feeds this.

## Penalties for late or missing Declaration

- **Fixed penalty**: £400, issued by TPR as a Fixed Penalty Notice (FPN).
- **Escalating daily penalties** if the breach persists after the FPN: £50 to £10,000 per day depending on PAYE scheme size. Small employers (1-4 workers) at the £50/day end; large employers (500+ workers) at the £10,000/day end.
- TPR's usual pattern is: deadline missed → compliance letter → FPN after ~30 days → escalating penalty if still no action.

Full detail in `references/non-compliance-penalties.md`.

## Browser-automation tips specific to the TPR portal

- **Use a fresh tab** (`tabs_create_mcp`) — don't try to share a tab with payroll software or a provider portal.
- **Checkboxes**: use `computer.left_click` on the checkbox coordinates, not `form_input`. TPR uses custom checkbox styling similar to Companies House; `form_input` with a boolean sometimes returns success without toggling.
- **Sign-in redirect**: Gateway sign-in redirects through `login.tax.service.gov.uk` before coming back to TPR. The redirect can take 10-15 seconds; wait before assuming the sign-in failed.
- **Session timeout**: TPR logs out after 15 minutes of inactivity. If you pause for user confirmation and come back after that, the session may be gone — you'll land on the sign-in page and have to re-auth. Don't leave the approval gate open overnight.
- **"Save and continue later"**: the form has a save-for-later option at each section. Use it if the user needs to go find the PAPDI or letter code mid-session. The saved form is linked to their Gateway ID and survives session timeout.
