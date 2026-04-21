---
name: pension-auto-enrolment
description: Run UK workplace pension auto-enrolment (AE) compliance end-to-end for an employer under the Pensions Act 2008 — assess the workforce each pay period, enrol eligible jobholders, issue statutory letters, handle opt-ins/opt-outs, and file the Declaration of Compliance (and 3-yearly re-declaration) on The Pensions Regulator portal. Trigger on "auto-enrolment", "workplace pension", "TPR declaration of compliance", "duties start date", "pension re-enrolment", "staging date", "opt-out pension", "postponement notice", "qualifying earnings", "minimum contribution 3%", "NEST", "salary sacrifice pension", "AE re-declaration 3 years", "entitled worker", "eligible jobholder", or phrases like "I just hired someone", "my AE duties are coming up", "TPR fined me", "do I need to auto-enrol my director". Infer the workflow from intent. Do not use for personal pensions, SIPPs, SSAS, or state pension forecasts.
---

# Pension auto-enrolment

## What this skill does

Run a UK employer's workplace pension auto-enrolment (AE) duties end-to-end: assess each worker every pay period against the eligible / non-eligible / entitled categories, enrol eligible jobholders into a qualifying scheme, issue the statutory letters within the 6-week notification window, process opt-outs and opt-ins, calculate the 3% employer / 5% employee minimum contributions on the qualifying earnings band, and file the Declaration of Compliance (and 3-yearly re-declaration) on The Pensions Regulator portal.

AE compliance is mostly **process, not money** — the monthly contribution cost is predictable, but the paperwork is what trips employers up and what TPR fines them for. This skill is the paperwork.

Scope:

- **The Pensions Regulator (TPR) portal** — Declaration of Compliance and re-declaration, browser-only, no API.
- **Pension provider integrations** — NEST REST API, The People's Pension SFTP, Smart Pension REST API (others by parallel). API where available, portal where not.
- **Payroll hand-off** — integrates with the `paye-payroll` skill for contribution deduction at source. This skill calculates the contributions; `paye-payroll` posts them through PAYE alongside Income Tax and NI.

## When to use which flow

Pick the flow based on the trigger event. Full detail in the per-topic references.

- **New employer / first worker hired** — duties start date is today (the day employment started). Assess, enrol or postpone, send letters, file Declaration of Compliance within 5 months. See `references/duties-and-triggers.md` and `references/declaration-of-compliance.md`.
- **New starter at existing employer** — assess on day 1 of first pay period. Usually postpone up to 3 months, then reassess. See `references/enrolment-postponement.md`.
- **Pay rise / age birthday crossing a threshold** — reassess; a non-eligible jobholder who crosses £10,000/yr or turns 22 becomes eligible and must be enrolled from that pay period. See `references/duties-and-triggers.md`.
- **Worker wants to opt out** — 1-month window from enrolment, full refund via payroll. After 1 month, contributions stay in the pension. See `references/opt-out-opt-in.md`.
- **Non-eligible or entitled worker asks to join** — opt-in / joining notice. Employer contribution required for non-eligible jobholders; optional for entitled workers. See `references/opt-out-opt-in.md`.
- **3-year anniversary of duties start date** — cyclical re-enrolment assessment + re-declaration to TPR. Miss it → £400 fixed penalty. See `references/re-enrolment.md` and `references/declaration-of-compliance.md`.
- **Choosing or switching pension provider** — NEST vs The People's Pension vs Smart vs Aviva vs Standard Life. See `references/scheme-selection.md`.
- **Salary sacrifice setup** — contractual variation, NI savings, NMW floor. See `references/salary-sacrifice.md`.
- **TPR enforcement notice received** — check the category of breach, remediate, respond. See `references/non-compliance-penalties.md`.

If the user mentions only an intent ("I hired someone", "my pension's due"), infer the flow — don't make them pick from the list.

## Core workflow

Every AE session follows the same skeleton. Per-topic references fill in the specifics.

1. **Clarify the trigger.** Confirm with the user: which employer (PAYE reference and Accounts Office reference — `<PAYE_REF>` / `<AO_REF>`), duties start date, which scheme (`<SCHEME_ID>` with the provider), which pay period, and which worker(s) or event prompted the session. If this is a first-ever AE session, pin down the duties start date before anything else — it anchors the 5-month Declaration of Compliance deadline and the 3-year re-enrolment cycle.

2. **Assess the workforce.** For each worker in scope, classify against the three statutory categories using the thresholds in `references/duties-and-triggers.md`:
   - **Eligible jobholder** — age 22 to State Pension Age AND earning over £10,000/yr pro-rata AND working in the UK. **Must auto-enrol**, employer contributes.
   - **Non-eligible jobholder** — earns between £6,240 and £10,000, OR is aged 16-21 / SPA-74 and earns over £10,000. Right to opt in, employer must contribute if they do.
   - **Entitled worker** — earns under £6,240 (the Lower Earnings Limit). Right to join, employer contribution optional.
   - **Director-only exemption**: a single-director company with only that director as its one worker and no contract of employment has **no AE duties**. Confirm with user before claiming the exemption — see `references/duties-and-triggers.md`.

3. **Decide on postponement.** Employer can postpone assessment for up to 3 months from duties start date (for the whole workforce) or from a new starter's first day. Common default for new starters — saves the admin churn of enrolling then opting out. A postponement notice must be issued to each affected worker within 6 weeks of the postponement start date. See `references/enrolment-postponement.md`.

4. **Enrol eligible jobholders.** Post the joiner to the pension provider (NEST API / People's Pension SFTP / Smart Pension API / provider portal — see `references/scheme-selection.md`). Issue the enrolment letter to the worker within 6 weeks of their automatic enrolment date. The letter must state: enrolment date, scheme name and provider, contribution rates, their right to opt out, and the opt-out window. Template in `references/enrolment-postponement.md`.

5. **Calculate contributions for the pay period.** On the qualifying earnings band (£6,240-£50,270 in 2024/25), the minimum is **3% employer + 5% employee = 8% total**. If the scheme is certified on a different basis (Set 1 qualifying earnings / Set 2 pensionable pay ≥ 85% / Set 3 basic pay), use the certified rates — see `references/contribution-rates.md`. Hand the contribution figures off to the `paye-payroll` skill for deduction at source.

6. **Process any opt-outs / opt-ins this period.**
   - Opt-out within 1 month of enrolment date → refund the worker's contributions via the next payroll run, tell the provider to refund theirs. See `references/opt-out-opt-in.md`.
   - Opt-out after 1 month → worker leaves the scheme but contributions already paid stay invested until normal retirement.
   - Non-eligible jobholder opts in → treat as a new enrolment, employer must contribute.
   - Entitled worker joining notice → enrol in a scheme (doesn't have to be the qualifying scheme), employer contribution optional.

7. **Declaration of Compliance (first time only, within 5 months of duties start date).** Browser workflow on the TPR portal at `https://trc.thepensionsregulator.gov.uk/`. See `references/declaration-of-compliance.md` for the full walkthrough. Pause for user credentials — they sign in themselves. **Approval gate before submit** — show PAYE ref, duties start date, worker counts by category, scheme name and provider reference, then require explicit confirmation.

8. **Re-declaration of Compliance (every 3 years).** Must be completed in a 6-month window that starts 3 months before the 3rd anniversary of the duties start date. Miss it → £400 fixed penalty. Same portal, slightly different form. See `references/re-enrolment.md` and `references/declaration-of-compliance.md`.

9. **Record everything.** AE records must be retained for 6 years (most) or 4 years (opt-out notices). Store: worker assessment results per pay period, enrolment letters sent, postponement notices, opt-out notices, contribution calculations, scheme certificate (if certified), Declaration of Compliance reference. The provider stores contribution records; the employer stores the rest.

## Cross-cutting principles (read these before every session)

### The duties start date is the anchor

Everything in AE dates from the employer's **duties start date** — the day the employer first employs a worker. The old "staging date" system (2012-2017) was abolished in October 2017; any employer who started employing after that date is assessed from employment day 1.

**Why it matters:**

- **5 months** from duties start date to file the Declaration of Compliance.
- **3 years** from duties start date to the first cyclical re-enrolment date.
- **6 months** (starting 3 months before the 3rd anniversary) is the window to file the re-declaration.

If the user doesn't know their duties start date, find it from: their first employee's P45/P46 or employment contract start date; the first PAYE submission to HMRC; or if truly lost, ask TPR directly via the portal messaging system.

### Assess every pay period, not just once

AE is not set-and-forget. Every pay period, the employer must reassess every worker against the eligibility thresholds. Someone who wasn't eligible last month can become eligible this month because:

- They turned 22 (age threshold crossed).
- They got a pay rise pushing them over £10,000/yr annualised.
- They moved from part-time to full-time.
- They came back from a leave that had dropped earnings below the trigger.

Miss the reassessment → fail to enrol someone who became eligible → TPR breach. The assessment itself is cheap (a spreadsheet or a payroll software flag); forgetting it is expensive.

### Always pause for confirmation before submitting to TPR

Before clicking **Submit Declaration** on the TPR portal, use `AskUserQuestion` to confirm. Show the user:

- PAYE reference and Accounts Office reference
- Duties start date
- Total workers at duties start / assessment date
- Breakdown: eligible jobholders (enrolled / already in scheme / postponed), non-eligible jobholders, entitled workers
- Scheme name, provider, employer pension scheme reference (`<PAPDI>`)
- Contribution basis (qualifying earnings or certification set)

The user has to explicitly say yes. The Declaration is a legal statement signed by a named person (director, company secretary, or authorised agent) — if a number is wrong, correcting it means filing a new Declaration and writing to TPR to explain.

### Never handle credentials

- Never type passwords, one-time codes, or Government Gateway credentials for the TPR portal.
- Never type pension provider portal passwords (NEST, People's Pension, Smart, Aviva, Standard Life).
- Pause explicitly and ask the user to sign in themselves. Tell them when to come back.
- Provider API keys (NEST employer API key, Smart Pension API token) can be passed through config / env if the user has set them up for automation, but the user pastes the key — don't infer or invent it.

### Portal vs API — be honest about which

- **TPR Declaration of Compliance**: portal-only, no API. Browser automation via Claude in Chrome, exactly like the `companies-house-filing` skill.
- **NEST**: REST API for contributions, member enrolment, and employer admin. Portal for some admin (e.g. changing scheme group). See `references/scheme-selection.md`.
- **The People's Pension**: SFTP file-based for bulk contributions; portal for most admin. No public REST API at time of writing.
- **Smart Pension**: REST API for contributions and enrolment; portal for admin.
- **Aviva / Standard Life Workplace**: portal-only for most SMEs, API available to larger employers on request.

Tell the user which parts of the flow are API-drivable and which need a manual portal step — don't pretend everything's automatable.

## Per-topic instructions

For the detail on a specific topic, read the relevant reference file. Read only what's needed for the current session — SKILL.md plus one or two references is enough for most sessions.

- Duties start date, workforce categories, eligibility triggers: `references/duties-and-triggers.md`
- Declaration of Compliance and 3-yearly re-declaration (TPR portal walkthrough): `references/declaration-of-compliance.md`
- Contribution rates, qualifying earnings, certification sets: `references/contribution-rates.md`
- Enrolment notifications, postponement (6-week and 3-month windows): `references/enrolment-postponement.md`
- Opt-out window, opt-in for non-eligible jobholders, joining for entitled workers: `references/opt-out-opt-in.md`
- Cyclical re-enrolment every 3 years: `references/re-enrolment.md`
- Picking and integrating a provider (NEST, People's Pension, Smart, Aviva, Standard Life): `references/scheme-selection.md`
- Salary sacrifice setup, NI savings, NMW floor: `references/salary-sacrifice.md`
- Payroll integration — how AE feeds into PAYE / the `paye-payroll` skill: `references/payroll-integration.md`
- TPR enforcement: fixed £400 penalty, escalating daily fines, civil penalties: `references/non-compliance-penalties.md`

## Tools expected

- **Claude in Chrome** MCP tools: `tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `find`, `read_page`, `computer` (for clicks, typing, screenshots, waits), `form_input` — used for the TPR portal and for any provider portal that lacks an API.
- **HTTP client** (via `mcp__workspace__bash` with `curl` or a Python HTTP tool) — for NEST and Smart Pension REST APIs.
- **SFTP client** — for The People's Pension contribution files.
- **AskUserQuestion** — for the pre-submit approval gate on the Declaration of Compliance, and to disambiguate worker categories when the user's description is underspecified.
- **TaskCreate/TaskUpdate** — optional but useful when running AE across multiple employers in one session, or tracking the 5-month Declaration deadline.

## Cross-skill dependencies

- **`paye-payroll`** — AE contributions are deducted at source through PAYE. This skill calculates the contribution figures per worker per pay period; `paye-payroll` handles the actual deduction, the RTI submission to HMRC, and the payslip line items. When both skills are relevant in one session, run AE assessment first (to settle the contribution figures) then hand off to `paye-payroll` for the PAYE run. Don't duplicate the payslip logic here.

## When not to use this skill

- **Personal pensions / SIPPs / SSAS** — different regime (HMRC-regulated, not TPR). Not auto-enrolment.
- **State Pension** — DWP, not TPR; nothing to do with workplace AE.
- **Public sector schemes** (Teachers', NHS, LGPS, Civil Service) — statutory schemes with their own rules, not the AE regime this skill covers.
- **Defined benefit scheme administration** — AE applies to DB schemes too (they can be qualifying schemes), but the actuarial, funding, and member-facing admin of a DB scheme is well beyond this skill. Use only for the AE compliance wrapper, not scheme management.
- **Sole traders with no employees** — no AE duties. If the user is a sole trader asking about their own pension, point them at personal pension advice, not this skill.
- **Pension transfer / consolidation advice** — regulated financial advice territory, not an employer compliance task.
