# Registered email address change (REA service)

The registered email is a mandatory field for every UK company since the Economic Crime and Corporate Transparency Act 2023. Changing it does **not** happen on WebFiling — it's a separate beta service on the public register domain.

## Service URL

`https://find-and-update.company-information.service.gov.uk/registered-email-address`

Entry point can also be reached by clicking **"Change email address (link opens in a new tab)"** next to the "Registered email address is …" line on the WebFiling company-overview / profile page. That link opens a fresh tab on the public-register domain.

## What the user needs

- A Companies House account (same GOV.UK One Login as WebFiling)
- The 8-character company number (pad with leading zeros if fewer digits)
- The 6-character company authentication code
- The new email address

Total time: ~3 minutes plus the accept/reject email from Companies House which arrives within a few days.

## Steps

1. Open the service URL in a fresh tab (`tabs_create_mcp`). Reject analytics cookies.
2. Click **"Start now"**.
3. Sign in via GOV.UK One Login if prompted (pause for the user).
4. **"What is the company number?"** — type the 8-character number (e.g. `16870529`), click Continue.
5. **"Confirm this is the correct company"** — check name/number/status/registered office match expectations. Click **"Confirm and continue"**.
6. **"What is the new registered email address?"** — the page shows the current email for reference. Type the new email. Click Continue.
7. **"Check your answer before submitting this filing"** — shows the new email.
   - Tick the **Section 88A(2) Companies Act 2006** declaration: "The new email address is an appropriate email address."
   - Use `computer.left_click` on the checkbox; `form_input` with boolean sometimes doesn't register.
   - **Pause and confirm with the user** via `AskUserQuestion` before clicking Continue.
8. Click Continue.
9. **"Registered email address update submitted"** — capture the reference number (format `XXXXXX-XXXXXX-XXXXXX`, e.g. `133419-823117-767715`). A confirmation email goes to the user's GOV.UK One Login email.
10. Tell the user: filing submitted, reference number, expect accept/reject email within a few days, and that the public register page will show the new email once accepted.

## Worked example — TD Labs Consulting Limited (16870529)

- Old email: `hello@t-d.awsapps.com`
- New email: `hello@stimulir.com`
- Section 88A(2) declaration: ticked
- Reference: `133419-823117-767715`
- Confirmation sent to: `tosin94.td@gmail.com`

## What "appropriate email address" means

Section 88A(2) requires the company to believe, on reasonable grounds, that emails sent to it will come to the attention of someone acting on behalf of the company. In practice this means:

- A shared company inbox someone actually reads (e.g. `hello@`, `admin@`, `contact@`)
- A personal inbox of a director is fine for small companies
- Catch-all / disposable / auto-forward-to-spam addresses aren't appropriate

Don't advise the user on what's appropriate unless asked — it's their declaration to make.

## Common failure modes

- **Wrong company shown at confirm step** — back out, re-enter the number. Don't proceed if the name doesn't match.
- **Email rejected as invalid format** — the field validates basic syntax. Check for typos.
- **Service unavailable / 500 error** — the beta service does occasionally go down. Retry in an hour.
- **No confirmation email received** — check spam, then check that the GOV.UK One Login email in the top-right of the service matches what the user expected.
