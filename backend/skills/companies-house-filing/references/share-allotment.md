# SH01 — Return of allotment of shares

Filed when a company issues (allots) new shares. Must be filed within one month of the allotment. Free via WebFiling.

## Before filing

Confirm with the user:

- **Allotment date** — the date the shares were actually allotted (usually the date of the board resolution, not the payment date).
- **Shares allotted** — number per class, currency, nominal value per share, premium paid per share, aggregate amount paid and unpaid per share.
- **Share class** — the name of the class (e.g. `Ordinary`, `Ordinary A`, `Preference`). If the class is new, you also need to declare the rights attaching to it.
- **Statement of capital after allotment** — the aggregate position for all share classes as at the filing date, not just the class being allotted. This catches people out: SH01 asks for the *full* statement of capital across every class, including classes that weren't touched in this allotment.
- **Consideration if not wholly in cash** — e.g. shares issued for services, IP transfer, debt conversion. If non-cash, describe the consideration.

## Steps

1. From the company overview, choose **"Return of allotment of shares (SH01)"**.
2. Enter allotment date(s). One SH01 can cover multiple allotments within the same reporting window.
3. For each allotment line:
   - Class name
   - Currency
   - Number of shares
   - Nominal value per share
   - Amount paid per share (including any premium)
   - Amount unpaid per share (0 for fully paid)
4. Statement of capital — aggregate across all classes after the allotment.
5. If the class is new, define rights: voting, dividends, capital distribution on winding up, redeemability.
6. If non-cash consideration: describe.
7. Confirm with user, submit.

Reference format `#115-XXXXXX`. Verify on the public register — the statement of capital under "More" → "Filing history" will show the new SH01, and the company overview's capital section updates.

## Coordinating with CS01

If CS01 is due around the same time, file SH01 first. Then CS01 picks up the updated statement of capital automatically. Filing CS01 with outdated capital and SH01 afterwards works but leaves the register briefly inconsistent.

## Subdivisions, consolidations, redenominations

SH01 is specifically for *allotments* (creating new shares from the company's capital). For other changes:

- **SH02** — Subdivision / consolidation / redenomination / redesignation (changing what existing shares look like without issuing new ones).
- **SH06** — Cancellation of shares following a buyback.

## Common traps

- **Premium confusion** — amount paid per share includes nominal + premium. If ordinary shares of £1 nominal are issued at £10 each, enter `£10.00` amount paid, not `£9.00` premium.
- **Forgotten classes** — if the company has multiple classes, the statement of capital section needs all of them. Only listing the class that was allotted understates the capital.
- **Missing board resolution** — the allotment must be authorised (by shareholders or under directors' power in the articles). WebFiling doesn't verify this, but the user should have it in their minute book.
- **Form is free but tax implications exist** — don't give tax advice. SH01 itself is free; whether the allotment triggers stamp duty or HMRC reporting is a separate matter.
