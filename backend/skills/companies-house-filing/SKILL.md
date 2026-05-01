---
name: companies-house-filing
description: Complete UK Companies House filings for limited companies via WebFiling and the Registered Email Address service, using a connected browser. Use whenever the user wants to change a registered office, change director/secretary details or service address, change PSC details, update registered email, appoint or terminate officers, file a confirmation statement, file a share allotment, or change company name. Trigger on any mention of WebFiling, ewf.companieshouse.gov.uk, a Companies House form code (AD01, AD02-04, AP01-04, TM01-02, CH01-04, PSC01-09, CS01, SH01-19, NM01-06, DS01, MR01-05), the company authentication code, PROOF, GOV.UK One Login, or wanting to avoid paying an accountant/bank/Tide for company-secretarial filings. Also trigger on less explicit phrases like "change my company's address", "add a director", "remove a director", "update Companies House", or "annual filing due". Infer the form from intent — don't make the user name a code. Do not use for HMRC filings, VAT, PAYE, or Corporation Tax.
---

# Companies House Filing

## What this skill does

Drive UK Companies House filings end-to-end from a connected browser: authenticate via GOV.UK One Login, enter the company authentication code when needed, fill the relevant form, submit it, and verify acceptance on the public register. These filings are **free** when submitted directly — accountants and banks often charge £10-£50 per filing to do the exact same thing.

This skill covers every form that lives on WebFiling (`ewf.companieshouse.gov.uk`) plus the separate Registered Email Address service (`find-and-update.company-information.service.gov.uk/registered-email-address`). Address changes, officer appointments, PSC changes, share allotments, confirmation statements, and company name changes all follow a common pattern, with specifics per form captured in `references/`.

## Output format

Use **tool_intents** for filing preparation work. Do not emit raw HTML widgets or long filing packets directly in chat.

When the user asks to prepare a filing, emit `generate_companies_house_filing_packet` with structured values you have inferred and `sourcePromptRef: "latest_user_message"` when the latest user message contains the source instructions:

```json
{"tool_intents":[{"tool":"generate_companies_house_filing_packet","operation":"action","args":{"filingIntent":"change registered office address","formCode":"AD01","companyName":"Example Ltd","companyNumber":"12345678","currentValues":{},"proposedValues":{},"sourcePromptRef":"latest_user_message"}}]}
```

The capability returns a queued worker card and a reviewable Markdown filing packet. Actual WebFiling submission is still a separate browser-confirmed workflow: pause for credentials, show the Check your answers screen, and ask for explicit confirmation before clicking Submit.

## When to use which form

Pick the form based on what's changing. Full catalogue in `references/forms-catalog.md`. The most common:

- **AD01** — Change of registered office address
- **CH01 / CH03** — Change a director's / secretary's details (including service/correspondence address)
- **PSC04** — Change a Person with Significant Control's details
- **AP01 / AP03** — Appoint a director / secretary
- **TM01 / TM02** — Terminate appointment of a director / secretary
- **CS01** — Confirmation statement (annual)
- **NM01** — Change company name
- **SH01** — Return of allotment of shares
- **Registered email change** — separate service, not a WebFiling form

If the user mentions only the *intent* ("change my address", "add a director"), map it to the form — don't make them name a code.

## Core workflow

Every filing follows the same skeleton. The variations between forms are covered in the per-form references.

1. **Clarify what's changing.** Confirm with the user: which company (number), which form, old values, new values. For address changes always confirm the exact split between "Building name or number", "Address line 1", "Address line 2", "Town", "Postcode" — see the duplicate-display gotcha below.

2. **Open the connected browser and establish a working tab.** Use the Claude in Chrome tools: `tabs_context_mcp` to see what exists, `tabs_create_mcp` for a fresh tab if needed. Navigate to `https://ewf.companieshouse.gov.uk/` (WebFiling) for all forms except the registered email change, which goes to `https://find-and-update.company-information.service.gov.uk/registered-email-address`.

3. **Authenticate.** The user signs in through GOV.UK One Login. **Pause and ask the user to enter passwords, 2FA codes, and the company authentication code themselves** — never type credentials on their behalf. The company authentication code is a 6-character code (e.g. `3E3CTD`) unique per company; the user will have it from their incorporation paperwork, their bank's company formation portal (Tide/Mettle/etc.), or from Companies House directly. Once signed in, confirm which company is selected before filing.

4. **Select the form.** Pick from WebFiling's company-overview page. If the user already filed one form this session and needs to file another, look for a "File for a different company" / "Back to company overview" link rather than starting over from the dashboard.

5. **Fill the form.** See the per-form reference for fields. Cross-cutting rules:
   - **Avoid address duplication.** See "Duplicate address display" below — this is the most common public-register cosmetic bug.
   - **Check for cascade-link warnings.** See "The cascade link" below — this determines whether CH01/PSC04 is even needed.
   - **Tick the statutory declaration.** AD01 requires Section 86(2) Companies Act 2006 ("appropriate address"). REA requires Section 88A(2) ("appropriate email address"). Officer-appointment forms have similar declarations. These checkboxes are easy to miss — the Submit button stays disabled until they're ticked. Use `computer.left_click` on the checkbox coordinates; `form_input` with a boolean sometimes fails silently on Companies House's checkbox markup.
   - **Decline PROOF** (PROtected Online Filing) unless the user has explicitly asked for anti-fraud paper-filing protection. It adds friction to all future filings and is rarely the right default for a small active company.

6. **Review before submitting.** WebFiling and the REA service both have a "Check your answers" screen. Screenshot it, summarise the diff (old → new) back to the user, and **ask for explicit confirmation before clicking Submit**. This is the last reversible point — after submission, reversing a change requires another filing.

7. **Record the reference number.** Every accepted filing gets a reference like `#115-410286` (WebFiling) or `133419-823117-767715` (REA). Capture it in your reply to the user.

8. **Verify on the public register.** Open `https://find-and-update.company-information.service.gov.uk/company/<NUMBER>` **in a separate tab** (use `tabs_create_mcp`). Don't verify from the WebFiling tab — WebFiling sometimes shows a "Leave site?" dialog that blocks navigation. Acceptance usually shows within a few minutes for address changes; officer changes and confirmation statements can take an hour or more.

## Cross-cutting principles (read these before every filing)

### The cascade link

Companies House links a director's correspondence address and a PSC's correspondence address **to the registered office by default**. When you file an AD01 changing the registered office, both addresses cascade automatically. You don't need CH01 or PSC04 in that case.

**How to detect the link is active** — on the CH01 or PSC04 form, look for the banner:

> The correspondence address is currently linked to the registered office. Entering an address will break this link.

If you see that warning and the displayed correspondence address already matches the new registered office, **cancel the form**. Filing CH01/PSC04 with an explicit address breaks the cascade, meaning future AD01 filings will no longer propagate automatically — you'll have to file CH01/PSC04 every time.

**When CH01/PSC04 is actually needed:**
- The correspondence address should be *different* from the registered office (e.g. director's home address kept private).
- The link was previously broken and needs re-establishing with a deliberate address.
- You're changing non-address details (name change, occupation, nationality).

This insight alone saves two filings per company per move. We learned it mid-session and it's the single most valuable thing in this skill.

### Duplicate address display

Public-register pages show the address fields concatenated. Certain field combinations produce ugly duplicates:

**Broken:** Building name/number = `"66 Paul Street"`, Address line 1 = `"66 Paul Street"` → displays `"66, 66 Paul Street, London..."`.

**Broken:** Building name/number = `"Office 18659"`, Address line 1 = `"Office 18659, 182-184 High Street North"` → displays `"Office 18659, Office 18659, 182-184 High Street North..."`.

**Correct:**
- Put the number/unit only in "Building name or number" (e.g. `"66"` or `"Office 18659"`).
- Put the street address only in "Address line 1" (e.g. `"Paul Street"` or `"182-184 High Street North"`).
- Use Address line 2 for the locality/district (e.g. `"East Ham"`) if needed.
- Town goes in Town (`"London"`), country in Country (`"England"`), postcode in Postcode.

Or alternatively: leave "Building name or number" blank and put the whole street address ("66 Paul Street") in Address line 1. Both approaches display cleanly.

**If you've already filed with duplication**, file a corrective AD01 with clean fields. Example from real use: corrected `#115-410286` → `#115-410857` within the same day.

### Always pause for confirmation

Before clicking **Submit**, use `AskUserQuestion` to confirm. The user needs to see the summary and explicitly say yes. Precedent: the user's exact phrasing has been `"Yes, submit now"` — don't proceed without something equivalent. This matters because filings are public and corrective filings add visible noise to the company's filing history.

### Never handle credentials

- Never type passwords, one-time codes, or the company authentication code.
- If the user pastes an authentication code into chat for you to use on a non-WebFiling form that accepts it as input (some do), use it for that filing only.
- GOV.UK One Login is SSO — wait for the user to complete the redirect flow themselves.

### Always verify on the public register

After submission, open the public register in a separate tab and screenshot the relevant section. Report to the user: filing reference, accepted/pending status, what the register now shows. This is the proof of completion.

## Per-form instructions

For the detailed click-by-click on a specific form, read the relevant reference file:

- Address changes (AD01, CH01, CH03, PSC04): `references/address-changes.md`
- Registered email (REA): `references/registered-email.md`
- Officer changes (AP01, AP03, TM01, TM02, CH01 non-address, CH03 non-address): `references/officer-changes.md`
- PSC non-address changes (PSC01, PSC02, PSC07): `references/psc-changes.md`
- Confirmation statement (CS01): `references/confirmation-statement.md`
- Share allotments (SH01): `references/share-allotment.md`
- Company name (NM01): `references/name-change.md`
- Forms catalogue with brief notes on everything else: `references/forms-catalog.md`
- Browser-automation gotchas specific to WebFiling: `references/browser-tips.md`

Read only the references relevant to the current filing — SKILL.md plus one reference is enough for most sessions.

## Tools expected

- **Claude in Chrome** MCP tools: `tabs_context_mcp`, `tabs_create_mcp`, `navigate`, `find`, `read_page`, `computer` (for clicks, typing, screenshots, waits), `form_input`.
- **AskUserQuestion** — for the pre-submit confirmation gate and to disambiguate when the user's request is underspecified.
- **TaskCreate/TaskUpdate** — optional but useful when filing across multiple companies or forms in one session.

## When not to use this skill

- **HMRC filings** (VAT, PAYE, Corporation Tax, Self Assessment) — different system, different auth, different rules.
- **Overseas or Scottish LP/LLP-only filings** — some forms differ. This skill is written for England & Wales limited companies; LLPs and Scottish variants have parallel forms (e.g. LLAD01) that mostly follow the same pattern but aren't verified here.
- **Incorporation** (IN01) — possible via WebFiling but usually faster through a formation agent.
- **Bulk / API filings** — use the Companies House API for volume, not browser automation.
