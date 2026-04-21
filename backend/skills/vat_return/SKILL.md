---
name: vat-filing
description: Complete UK VAT operations end-to-end — register (VAT1/VAT1A/VAT2), file MTD quarterly 9-box returns, reconcile VAT control accounts, manage schemes (flat-rate, cash accounting, annual accounting, margin), handle reverse-charge (CIS domestic, B2B imports), deregister (VAT7/VAT68), and change details (VAT484). API-first against the HMRC MTD VAT API; falls back to the browser for forms not on the API. Trigger on "file VAT return", "VAT threshold £90k", "register for VAT", "MTD VAT", "9-box", "flat-rate scheme", "cash accounting", "annual accounting", "VAT reverse charge", "reconcile VAT", "VAT quarterly return due", "domestic reverse charge", "deregister VAT", "VAT484", "VAT652", or any VAT form code (VAT1, VAT2, VAT7, VAT68). Also phrases like "I'm close to the VAT threshold", "my VAT return is due", "do I need to register for VAT", "VAT penalty". Do not use for Companies House filings, PAYE, or Corporation Tax.
---

# UK VAT Filing

## What this skill does

Drive UK VAT operations end-to-end. The Making Tax Digital (MTD) VAT API handles everything ongoing — obligations, quarterly returns, liabilities, payments, penalties. Registration, deregistration, and change-of-details still live on paper-ish online forms and need the browser. This skill does both, API-first wherever possible.

VAT filings submitted directly through the MTD API are free. Agents and bookkeepers often charge £50-£200 per quarterly return for what is, once reconciled, a single 9-box JSON POST.

This skill assumes the user already has a Government Gateway ID enrolled for VAT and an OAuth token from the `hmrc-gateway-auth` skill. If not, pause and run that skill first.

## When to use which form / endpoint

Pick by intent — don't make the user name codes. Full detail per reference file.

**Registration & change-of-details (browser, no API):**
- **VAT1** — new voluntary or compulsory registration. Online at `www.tax.service.gov.uk/register-for-vat`.
- **VAT1A** — EU distance-sellers registering in the UK. Mostly obsolete post-Brexit for GB; still relevant for NI under the Windsor Framework.
- **VAT2** — add a partner to an existing partnership's VAT registration.
- **VAT7** — cancel a VAT registration.
- **VAT68** — transfer of going concern, keep the existing VAT number.
- **VAT484** — change of details (trading address, bank account, business type, return dates).

**Ongoing compliance (MTD VAT API):**
- **List obligations** — `GET /organisations/vat/{vrn}/obligations` — which periods are open, fulfilled, or overdue.
- **Retrieve liabilities** — `GET /organisations/vat/{vrn}/liabilities` — what's owed and when.
- **Retrieve payments** — `GET /organisations/vat/{vrn}/payments` — what HMRC has received.
- **Submit 9-box return** — `POST /organisations/vat/{vrn}/returns` — the quarterly filing.
- **Retrieve return** — `GET /organisations/vat/{vrn}/returns/{periodKey}` — read back a submitted return.
- **View penalties** — `GET /organisations/vat/{vrn}/penalties` — late-submission and late-payment penalty points.

**Obsolete:**
- **EC Sales List** — no longer required for GB after Brexit. NI businesses selling B2B goods to EU still file it via the legacy ECSL service.

If the user mentions only the *intent* ("I need to file my VAT return", "change my VAT bank details"), map it to the endpoint or form.

## Core workflow — quarterly 9-box return (the common case)

Most sessions are quarterly returns. Every return follows the same skeleton.

1. **Confirm the period.** Ask the user which quarter ("quarter ending 31 March 2026"). Call `GET /obligations?from=…&to=…&status=O` to list open obligations. The response contains a `periodKey` (e.g. `"23A1"`) — you need the exact key for submission.

2. **Reconcile before touching the API.** Pull the VAT control account balances from the user's accounting system (Xero, QuickBooks, FreeAgent, spreadsheet). The 9-box values must agree with the VAT-on-sales and VAT-on-purchases control accounts within rounding. If they don't, stop and investigate — see `references/vat-reconciliation.md`. Submitting a wrong return is far more expensive than a one-day delay.

3. **Map to the 9 boxes.** The mapping is fixed by HMRC — get it wrong and you'll over- or under-pay:

   | Box | Meaning | Sign |
   |-----|---------|------|
   | 1 | VAT due on sales & other outputs | + |
   | 2 | VAT due on acquisitions from NI from EU member states | + |
   | 3 | Total VAT due (Box 1 + Box 2) | = |
   | 4 | VAT reclaimed on purchases & other inputs | − |
   | 5 | Net VAT to pay / reclaim (Box 3 − Box 4) | = |
   | 6 | Total sales excluding VAT | value |
   | 7 | Total purchases excluding VAT | value |
   | 8 | Total goods supplied from NI to EU, ex-VAT | value |
   | 9 | Total goods acquired by NI from EU, ex-VAT | value |

   Box 5 must equal Box 3 minus Box 4 exactly — the API rejects otherwise. Boxes 2, 8, 9 are zero for GB-only businesses; only NI under the Windsor Framework uses them.

4. **Check for duplicate submission.** Call `GET /returns/{periodKey}` first. If HMRC already has a return for this key, the POST will return **409 Conflict** and you'll have used one of your rate-limit allowances. Defensive check avoids noise. If a return already exists and it's wrong, corrections go via the next return (adjustments under £10k or 1% of Box 6, whichever is greater) or form VAT652 — see `references/mtd-quarterly-return.md`.

5. **Approval gate.** Use `AskUserQuestion` to show **all 9 boxes** with the final values. Don't summarise, don't round, show every box even if zero. The user must explicitly confirm — precedent phrasing: `"Yes, submit now"`. Submission is **irrevocable** once accepted by HMRC. This is the last reversible point.

6. **Submit.** `POST /organisations/vat/{vrn}/returns` with the 9-box JSON and the `finalised: true` flag. Include the fraud-prevention headers (inherited from `hmrc-gateway-auth`). Capture the response `formBundleNumber`, `chargeRefNumber` (if any), `paymentIndicator`, and `processingDate` — these are the legal proof of submission.

7. **Verify.** Call `GET /returns/{periodKey}` and confirm the submitted return echoes back. Call `GET /liabilities` and confirm the amount now shows as owed with a due date (1 month + 7 days after period end). Report filing reference, amount owed, and payment deadline to the user.

## Cross-cutting principles (read before every session)

### The £90k rolling threshold

Registration is compulsory when taxable turnover in **any rolling 12-month period** exceeds £90,000 (from 1 April 2024 — was £85,000 before). "Rolling" means you check every month — not the tax year, not the calendar year. The moment turnover in the last 12 months crosses £90k, the user has 30 days to register.

**Forward-look test:** also compulsory if the user reasonably expects turnover in the **next 30 days alone** to exceed £90k (e.g. signed a big contract).

**Deregistration threshold:** £88,000 anticipated in the next 12 months. Slightly below the registration threshold to stop people churning in and out.

For voluntary registration below £90k, see `references/registration.md` — it's often worth it for B2B businesses that want to reclaim input VAT, and usually not worth it for B2C businesses selling to the public.

### MTD is mandatory

Since April 2022, all VAT-registered businesses file via MTD — there is no "online portal" fallback for returns. Every return must come through digital-linked accounting software or the API directly. Paper returns (VAT100) are gone except for specifically exempted persons.

This skill's quarterly-return flow is MTD-native. If the user says "I'll just log into HMRC and type it in" — politely tell them that door is closed.

### Sandbox vs production

The HMRC API has two hosts. Toggle by prefix:

- Sandbox: `https://test-api.service.hmrc.gov.uk`
- Production: `https://api.service.hmrc.gov.uk`

Default to sandbox for any first-run or uncertain flow. Only hit production once the full flow (obligations → reconcile → submit → verify) has been rehearsed on sandbox with the user's actual VRN in test mode. **Never submit to production as a dry-run** — submission is irrevocable.

### Fraud-prevention headers

Every MTD API call must carry HMRC's required fraud-prevention headers (`Gov-Client-*`, `Gov-Vendor-*`). These are set by the `hmrc-gateway-auth` skill's session configuration. If you get HTTP 403 with `PRECONDITION_FAILED`, the headers are missing or malformed — return to `hmrc-gateway-auth` and re-establish the session.

### Submission is irrevocable

Once `POST /returns` returns 201, HMRC has the return. You cannot delete or amend it via the API. Corrections are:

- **Under £10,000 or 1% of Box 6** (whichever is greater, up to £50,000 cap) — adjust on the **next** return.
- **Over that threshold** — file **VAT652** error-disclosure form.

This is why the approval gate before POST matters so much. Show the 9 boxes, get explicit confirmation, then submit.

### Never handle credentials

- Never type the Government Gateway user ID or password.
- Never ask for the user's password.
- OAuth token acquisition runs through `hmrc-gateway-auth` — pause, hand off, resume once the token is in session.
- If the user pastes a VRN into chat, that's fine to use for API calls — it's not a secret.

### Always verify after submission

After any VAT operation, read back the change and report it to the user:

- Quarterly return submitted → `GET /returns/{periodKey}` + `GET /liabilities`
- Registration → VAT certificate arrives in the VAT Online account; also appears in the API as a live `vrn`
- Deregistration → obligations list shows no new periods after the cessation date
- Change of details (VAT484) → allow 15 working days; re-check via `GET /organisations/vat/{vrn}` once MTD shows the new info

Report to the user: filing reference / form bundle number, status, next action (pay by X, expect letter by Y).

## Per-operation instructions

Read the relevant reference for the current task. SKILL.md plus one reference is enough for most sessions.

- Registration (VAT1, VAT1A, VAT2, threshold monitoring, voluntary registration): `references/registration.md`
- MTD quarterly return (9-box submission, period keys, duplicate guard, corrections): `references/mtd-quarterly-return.md`
- Reconciliation before submitting (VAT control accounts vs 9-box, common mismatches): `references/vat-reconciliation.md`
- Schemes (flat-rate, cash accounting, annual accounting, margin schemes — eligibility, join/leave): `references/schemes.md`
- Reverse-charge handling (CIS domestic, B2B imported services, bookkeeping treatment): `references/reverse-charge.md`
- Deregistration (VAT7, VAT68 transfer-of-going-concern, stock adjustment on final return): `references/deregistration.md`
- Change-of-details (VAT484, VAT group, partnership changes): `references/scheme-changes.md`
- Full MTD VAT API walkthrough with sample JSON: `references/api-walkthrough.md`

## Tools expected

- **HTTP client / Python / TS script module** — for all MTD VAT API calls. API-first is the default.
- **OAuth token** from the `hmrc-gateway-auth` skill — required for every API call.
- **Claude in Chrome** MCP tools (`tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `find`, `read_page`, `computer`, `form_input`) — only for VAT1 / VAT7 / VAT484 / VAT68 / VAT2 / VAT1A browser forms that aren't exposed on the API.
- **AskUserQuestion** — for the pre-submit approval gate (mandatory before `POST /returns`) and to disambiguate underspecified requests.
- **TaskCreate/TaskUpdate** — useful when filing multiple VRNs in one session or when reconciliation spans several accounts.

## Dependencies on other skills

- **`hmrc-gateway-auth`** — required. Provides the OAuth2 access token and fraud-prevention header configuration for every MTD call. Pause and invoke it at the start of any session touching the API. If the token expires mid-session (typical TTL 4 hours), pause and refresh before retrying.

## When not to use this skill

- **Companies House filings** (AD01, CS01, PSC04, etc.) — use `companies-house-filing` instead.
- **PAYE / RTI** — different API, different rules. Separate skill.
- **Corporation Tax (CT600)** — different API, different cadence. Separate skill.
- **Self Assessment** for sole traders — different API.
- **Customs / Intrastat** — specialist areas, not covered here.
- **Overseas VAT** (Irish, EU OSS/IOSS, US sales tax) — UK-only skill.
