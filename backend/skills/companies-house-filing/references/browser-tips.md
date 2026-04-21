# Browser automation tips for Companies House

Specific behaviours of the Companies House WebFiling site and the public-register service that matter when driving them through Claude in Chrome.

## Before you start

- **Always call `tabs_context_mcp` first** to see what tabs exist. The user may already have the browser open on a useful page (e.g. their Tide dashboard with the authentication code visible).
- Don't reuse random tabs — if you're starting a filing from scratch, use `tabs_create_mcp` to get a clean tab in the MCP tab group.

## URLs you'll use

| Purpose | URL |
|---------|-----|
| WebFiling sign-in | `https://ewf.companieshouse.gov.uk/runpage?page=oauthCompanySignIn` |
| WebFiling company overview (once signed in) | `https://ewf.companieshouse.gov.uk/profile` |
| Public register search | `https://find-and-update.company-information.service.gov.uk/` |
| Public register for a specific company | `https://find-and-update.company-information.service.gov.uk/company/<NUMBER>` |
| Registered email change service | `https://find-and-update.company-information.service.gov.uk/registered-email-address` |

## Checkboxes — use `computer.left_click`, not `form_input`

Companies House checkboxes are often custom-styled rather than plain HTML `<input type="checkbox">`. The `form_input` tool with a boolean value sometimes returns success but doesn't actually toggle the underlying state. The Submit button then stays disabled and you chase the wrong problem.

Reliable pattern:

1. Take a screenshot to locate the checkbox coordinates.
2. Use `computer.left_click` with the coordinates of the checkbox itself (not the label — sometimes the label click doesn't toggle).
3. Take another screenshot to verify the tick appeared.

Statutory declaration checkboxes that need this treatment:

- AD01: Section 86(2) Companies Act 2006 ("appropriate address")
- REA: Section 88A(2) Companies Act 2006 ("appropriate email address")
- AP01 / AP03: consent declaration
- PSC01: statutory notice declaration
- CS01: multiple confirmation ticks across sections

## The "Leave site?" dialog

When you try to navigate away from an in-progress WebFiling form (or sometimes between WebFiling pages), Chrome fires the browser's `beforeunload` dialog: "Leave site? Changes you made may not be saved."

This dialog is **outside the page's DOM** — `computer.find` can't see it, and clicking at its expected coordinates is unreliable. Instead, avoid the situation entirely:

- **For verification on the public register, always open a new tab** with `tabs_create_mcp`. Don't navigate the WebFiling tab to the public register.
- If you do hit the dialog, use `mcp__Claude_in_Chrome__computer` with `key` action and press `Escape` to cancel, or `Enter` to accept depending on whether you want to stay or leave.

## The cookie banner on the public register

`find-and-update.company-information.service.gov.uk` and the REA service show a cookie banner on first visit each session. Privacy-preserving default: click **Reject analytics cookies** (not Accept). Dismisses it for the session.

## Tab management across the workflow

A clean pattern for a multi-filing session:

- **Tab A** — WebFiling (`ewf.companieshouse.gov.uk`). All form-filling happens here.
- **Tab B** — Public register for Company X (`find-and-update...`). Verification target.
- **Tab C** — (Temporary) REA service if updating registered email.

Don't try to cram everything into one tab. Switching tabs is cheap; "Leave site?" dialogs and lost form state are expensive.

## "File for a different company"

After submitting a filing on WebFiling, the overview page usually offers a "File for a different company" or "Back to your companies" link. If that link doesn't seem to navigate (sometimes the click target is finicky), navigate the URL directly:

```
https://ewf.companieshouse.gov.uk/runpage?page=oauthCompanySignIn
```

This lands back on the sign-in / company-selection page without forcing a full re-auth.

## Filing reference capture

After every accepted filing, WebFiling shows a reference number like `115-XXXXXX` or `115-XXXXXXX`. Grab it from:

- The confirmation screen's heading (format "Filing submitted successfully" + reference)
- Or from the filing-history list on the company overview

REA reference format is different — dashed triplets like `133419-823117-767715`. The confirmation email also includes the reference as a backup.

## Waiting for pages

WebFiling pages sometimes take 2-4 seconds to render after a form submission. Use `computer.wait` with `duration: 3` between a click and the next `read_page` or `find` call. Trying to interact with a half-loaded page throws stale-element errors that waste a turn.

## Auth flow specifics

**GOV.UK One Login**:

- Starts on the company-sign-in page, redirects to `signin.account.gov.uk`, user enters email/password/2FA, redirects back to WebFiling.
- Pause and tell the user explicitly: "Please complete the sign-in flow — enter your email, password, and 2FA code. Tell me when you're back on the Companies House dashboard."
- Don't try to type passwords on their behalf even if the field is focused.

**Company authentication code**:

- 6 characters, usually alphanumeric (e.g. `3E3CTD`).
- Entered once per filing session per company (WebFiling asks on the first form submission, then remembers for the session).
- If the user pastes it into chat, you can type it for them into the form (it's a per-company credential, not a personal login), but only for the specific filing at hand. Don't retain it across sessions.

## PROOF (PROtected Online Filing)

After most first-time filings WebFiling offers to enrol the company in PROOF, which blocks paper filings for that company. Benefits: fraud protection. Downsides: any legitimate paper filing in future requires un-enrolment first.

**Default behaviour**: decline PROOF unless the user explicitly asks for it. For small active companies with no history of fraud attempts, the friction isn't worth it.

## Intermittent connection errors

Occasionally the Claude in Chrome MCP returns "Browser connection unavailable" mid-session — usually when the user has Chrome doing something intensive in the foreground. Wait 5-10 seconds and retry the same action. Don't rebuild the whole flow.

## Pacing

- Reading each screen: 1-2 seconds via `wait` after navigation
- Filling each field: immediate
- Between submit and confirmation: 3-5 seconds
- Verification on public register: can take 1-5 minutes after submission for address changes. Officer and name changes can take up to 24 hours during peak periods.

Don't claim a filing is fully verified if the public register still shows old data — tell the user it's submitted and pending and offer to re-check in a few minutes.
