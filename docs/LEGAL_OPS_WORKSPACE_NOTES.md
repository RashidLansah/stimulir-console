# LegalOps Workspace Notes

## Scope (v0)

**LegalOps = Companies House filings only.** Narrow by design for now. All other statutory / regulatory filings (HMRC in particular) belong elsewhere — see `FINANCE_OPS_HMRC_SKILLS.md`.

Future pillars that may move into LegalOps (not now, explicitly deferred):

- Contracts / CLM (NDAs, MSAs, vendor and employment agreements)
- Compliance (GDPR/ICO, SOC2, industry-specific)
- IP & licensing (trademarks, patents, open-source license compliance)

## Shipped skill — `companies-house-filing`

Built 2026-04-21. Packaged as `.skill` at `~/Documents/Stimulir/companies-house-filing.skill`.

### What it does

Drives UK Companies House filings end-to-end through a connected browser (Claude in Chrome). Covers the WebFiling surface (`ewf.companieshouse.gov.uk`) and the separate Registered Email Address service on the public-register domain.

### Forms covered

Detailed references bundled with the skill cover:

- **AD01** — registered office address change (verified end-to-end)
- **CH01 / CH03** — director / secretary detail change incl. service address (verified for address variant)
- **PSC04** — individual PSC detail change (verified)
- **REA** — registered email address change (verified)
- **AP01-04, TM01-02, PSC01-09, CS01, SH01-06, NM01-06, DS01, MR01-05** — documented via reference files; not all directly exercised

### Key insights baked in

1. **The cascade link.** By default, director and PSC correspondence addresses are *linked to* the registered office. Filing AD01 cascades the new address automatically. Filing CH01/PSC04 explicitly **breaks the cascade**, forcing manual filings on every future move. Skill detects the "currently linked to the registered office" warning and cancels the form in that case.

2. **Duplicate address display bug.** Putting the building number in both "Building name or number" and "Address line 1" produces public-register renders like `"66, 66 Paul Street, London..."`. Skill's address-changes reference documents the correct field split.

3. **Checkbox click pattern.** Section 86(2) and 88A(2) Companies Act declarations use custom-styled checkboxes where `form_input` with a boolean silently fails. Must use `computer.left_click` on the checkbox coordinates.

4. **"Leave site?" dialog avoidance.** Always verify on the public register in a *new tab* via `tabs_create_mcp`. Never navigate the WebFiling tab to the public register.

5. **PROOF decline by default.** The anti-fraud paper-filing block adds friction to legitimate future filings. Decline unless the user explicitly requests it.

## Filings completed during build session

- **Stimulir Technology Limited (16834317)**
  - AD01 #115-410286 (with duplicate-display bug) → corrective AD01 #115-410857 (clean)
  - CH01 #115-410765 (director correspondence)
  - PSC04: intentionally skipped — cascade preserved
- **TD Labs Consulting Limited (16870529)**
  - AD01 #115-411611 (Office 18659, 182-184 High Street North, East Ham, London, E6 2JA)
  - CH01 / PSC04: intentionally skipped — cascade preserved
  - REA change `hello@t-d.awsapps.com` → `hello@stimulir.com`, ref `133419-823117-767715`

Total spend: £0. Tide company-secretary tier (£12.50/mo or £39/one-off) avoided.

## Integration hooks for Stimulir

When this skill surfaces inside the LegalOps workspace:

- Needs a UK-company-number field as first-class entity metadata
- Needs to pick up the company authentication code from encrypted secrets store (user-supplied per-company)
- Should emit a filing reference into the filing history knowledge graph for audit
- Calendar: confirmation statement due dates auto-populate 12 months after last filing

## Dependencies

- Claude in Chrome MCP (browser automation)
- GOV.UK One Login for user auth — never typed on behalf of user
- Company authentication code — per-company, per-filing-session
