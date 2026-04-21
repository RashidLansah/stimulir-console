# Nil returns

If the contractor is registered for CIS but paid **no subcontractors** in a tax month, a **nil return** is still required. Missing a nil return triggers the same penalty ladder as missing a real return — £100 on day 1, escalating fast. Re-read the "Always file something — nil returns matter" section in `SKILL.md`.

## Why nil returns exist

HMRC has no way to distinguish "didn't file because no subs paid" from "didn't file because forgot" from "didn't file because trying to hide payments". The nil return is the explicit declaration: *we were registered, we made no payments, here's the formal statement of that*.

## The penalty ladder — same whether nil or real

| Days late | Penalty |
|---|---|
| 1 day | £100 |
| 2 months | £200 additional (£300 cumulative) |
| 6 months | Greater of £300 or 5% of unpaid tax |
| 12 months | Greater of £300 or 5% of unpaid tax (again — repeated, not replaced) |

For a nil return there's no unpaid tax, so the 6- and 12-month penalties fall back to the £300 flat. Still — two missed nil months compound to hundreds of pounds very quickly.

## When a nil return is due

Same deadline as a real CIS300: **19th of the month following the tax month**.

| Tax month | Nil return due |
|---|---|
| 6 Mar – 5 Apr | 19 Apr |
| 6 Apr – 5 May | 19 May |

## How to file a nil return

Via the CIS API (see `api-walkthrough.md`). The payload is the same structure as a real CIS300 but with no subcontractor lines and the inactivity flag optionally set:

```json
{
  "schemeRef": "<SCHEME_REF>",
  "taxYear": "YYYY-YY",
  "taxMonth": "YYYY-MM",
  "employmentStatus": true,
  "subcontractorVerification": true,
  "inactivity": false,
  "subcontractors": []
}
```

- `subcontractors: []` — empty array is the signal.
- `employmentStatus: true` — trivially true when there were no payments.
- `subcontractorVerification: true` — trivially true.
- `inactivity` — see below.

## The inactivity flag — suspend future filings

If the contractor knows **no payments will be made for the next six months** (e.g. seasonal work, project pipeline gap, winding down without formally de-registering), set `inactivity: true` on the nil return. HMRC suspends the monthly return requirement for the next six months.

- During the six-month window, **no nil returns required**.
- If a payment is made during the window, the inactivity flag is void — file a CIS300 for that month as normal and the clock resets.
- After six months, HMRC resumes expecting monthly returns. Set inactivity again on the next nil return if the gap continues.

**When to use it:**

- Long project gap with no near-term subcontractor work.
- Seasonal contractor (e.g. summer-only groundworks) between seasons.
- Contractor considering de-registration but not ready to commit.

**When not to use it:**

- You expect to pay a subcontractor next month — just file a real CIS300 next month.
- The contractor has actually ceased trading — de-register via CIS341 instead.

## Approval gate for nil returns

Apply the same pre-submit approval gate as a real CIS300, but scaled down:

> Filing nil CIS300 for tax month ending 5 `<MONTH>` `<YEAR>`.
> Scheme ref: `<SCHEME_REF>`.
> No subcontractors paid this month.
> Inactivity flag: `true` / `false`.
> Reply 'Yes, submit now' to proceed.

Still wait for affirmative confirmation — nil returns are cheap, but a mistakenly-filed nil return when you *did* pay someone is an under-declaration.

## Automated monthly guardrail

At the start of every tax month (on or just after the 6th), ask the user explicitly:

> Tax month 6 `<PREV>` – 5 `<CURR>` is closed. Did you pay any subcontractors between those dates? If no, I'll file a nil return before the 19th.

This catches both nil months and months where the user forgot to tell you about payments.

## Worked example — nil return with inactivity

Contractor `<SCHEME_REF>` `123/AB456`, tax month ending 5 June, no payments, expects no work until autumn:

```json
{
  "schemeRef": "123/AB456",
  "taxYear": "2025-26",
  "taxMonth": "2025-06",
  "employmentStatus": true,
  "subcontractorVerification": true,
  "inactivity": true,
  "subcontractors": []
}
```

Submitted 7 June. HMRC suspends return requirement until 5 December. If the contractor pays someone on 10 September, file a CIS300 for tax month ending 5 October and the suspension ends — next month needs a return.

## If you missed a nil return

As soon as noticed:

1. File the missing nil return immediately (retrospectively) via the same endpoint.
2. Pay the £100 late-filing penalty when HMRC raises it (they auto-generate the notice).
3. Check no other months were missed.
4. Appeal if reasonable excuse exists — use the HMRC SA/PAYE appeal form adapted for CIS. "Forgot" is not a reasonable excuse; "illness", "pandemic-related", "HMRC system error" sometimes are.

## If the contractor is permanently inactive

Don't keep filing nil returns forever. If the contractor has genuinely stopped engaging subcontractors with no intention of resuming, de-register via CIS341 — see `contractor-registration.md`. The inactivity flag is for temporary gaps, not permanent cessation.
