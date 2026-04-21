# CS01 — Confirmation statement

An annual filing (plus whenever the user chooses to file one interim) confirming that the public register data is up to date. Replaces the old "Annual Return".

## Fees

**CS01 is the one WebFiling filing with a fee.**

- £13 online via WebFiling
- £40 by paper

The fee covers a 12-month review period. You can file CS01 as many times as you like during the period and only pay once. After the period ends, the next CS01 starts a new £13 period.

Warn the user about the fee before proceeding. Don't silently incur a charge.

## When to file

- **Statutory deadline**: within 14 days of the end of the review period (the review period is the 12 months after the last confirmation statement, or after incorporation for the first one).
- **Trigger events that may prompt an earlier filing**: share capital changes, PSC changes, changes to SIC codes, changes to share class rights, trading on a market. You can update these on the CS01 itself.

Companies House emails a reminder about 2 weeks before the deadline to the registered email address.

## What CS01 confirms or updates

The form walks through each section and asks "is this still correct?". Wherever possible, leave the existing data unchanged — only update where something has actually changed.

Sections typically shown:

- **SIC codes** — Standard Industrial Classification, at least one, up to four. Covers what the company does. Choosing the right code matters less than people think; be broadly correct.
- **Statement of capital** — number of shares in issue per class, aggregate nominal value, aggregate unpaid amount. Only changes if shares have been allotted (SH01) or cancelled during the period.
- **Trading on a market** — almost always "No" for small companies.
- **Shareholders** — list of every shareholder (not just PSCs). For CS01 you only need to confirm the list at the confirmation date — no need to list interim transfers.
- **PSC register confirmation** — confirm the PSC register is up to date.
- **Register of members** — confirm the company keeps this at the registered office or SAIL.

## Steps

1. From the company overview on WebFiling, choose **"File a confirmation statement (CS01)"**.
2. **Confirmation date** — defaults to today. Can be up to 14 days in the past. Usually leave as today.
3. Walk each section — confirm or update.
4. If share capital is changing: enter new numbers. If there was an allotment in the period, an SH01 should already have been filed separately — CS01 just reflects the current state.
5. Shareholder list — existing list is pre-populated from the last CS01. Add/remove as needed.
6. Payment step — £13 via card. **Pause and ask the user** to enter payment details themselves — never type card numbers on their behalf.
7. Declaration ticking and submission.
8. Reference format `#115-XXXXXX`. Verify on the public register under "Filing history" → the new CS01 should be listed.

## Common traps

- **Forgetting interim changes** — CS01 doesn't *cause* updates to officer or PSC data; those need their own AP01/TM01/PSC01/PSC07 filings. CS01 just confirms the current register is correct. If the user says "file a CS01 with my new director added", they need AP01 first, then CS01.
- **Treating CS01 as optional** — it's mandatory annually. Missing the deadline risks the company being struck off.
- **Misreading the review period** — it's 12 months after the *last* confirmation date, not 12 months after the last filing date. Most small companies have review period end ≈ incorporation anniversary, but after filing a CS01 the clock resets.

## What shows on the public register

A filing-history entry: "CS01 – Confirmation statement made on [date] with updates" or "with no updates". The statement of capital page refreshes if changed.
