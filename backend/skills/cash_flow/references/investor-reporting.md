# Investor reporting

Forecasts circulated to investors, board members, or lenders follow conventions that differ from internal operational forecasts. Re-read the "Approval gate before sharing externally" section of `SKILL.md` before producing any investor output — and get explicit sign-off before it leaves the user's hands.

## Audience-specific expectations

| Audience | Focus | Format |
|----------|-------|--------|
| **SEIS / EIS investor** | Runway, burn, milestones | Short cashflow summary in email or PDF appendix |
| **Angel investor** | Runway, growth rate, next raise timing | 1-2 slides in update email |
| **VC seed** | Runway (18 months), net burn, CAC payback | Full monthly cashflow in board pack |
| **VC Series A+** | All of the above + cohort economics, Rule of 40 | Full pack including sensitivity / scenarios |
| **Tide / Seedrs community investors** | Plain-English summary; revenue, users, runway | Narrative-led quarterly update |
| **Commercial lender** | Covenant compliance, headroom, debt service | Specific covenant tests + projection |
| **Venture debt lender** | Gross burn, cash runway, equity cushion | Monthly covenant report |

Identify the audience before choosing the format. A Tide community update and a Series A board pack contain different numbers, formatted differently.

## Standard format — VC board pack section

The "cashflow" section of a board pack typically has four elements:

### 1. Headline metrics (single slide or top-of-section)

```
Cash position (month-end):       £<amount>
Gross burn (trailing 3m avg):    £<amount> / month
Net burn (trailing 3m avg):      £<amount> / month
Runway (from current cash):      <N> months
Runway (including committed):    <N> months
Next raise: target close <DATE>, target size £<amount>
```

### 2. Monthly cashflow — 12-18 month forecast

Indirect-method format (see `monthly-forecast.md`). Last 3 months actuals + forecast. Variance commentary on recent months.

### 3. Scenarios

Base / upside / downside summary table:
```
                          Base      Upside    Downside
Cash M12                  £450k     £820k     £180k
Runway remaining          14mo      22mo      5mo
Headline driver delta     -         +20% rev  -20% rev, top-5 late
```

Full scenario detail in backup tabs; summary in the main slide.

### 4. Narrative

Short paragraph per scenario: what has to be true for this outcome, key risks, management response if materialising.

## Format expectations by platform

### Tide / Seedrs / Crowdcube

Community investors expect:
- Revenue (actual + forecast)
- Users / customers
- Runway
- Major milestones hit / missed
- Ask (what help is needed)

They don't need a full cashflow statement. Summarise in plain English; numbers as simple table.

### Traditional VC / corporate VC

Full cashflow in indirect format (see `monthly-forecast.md`). Detail on:
- Opening → closing cash bridge
- Working capital movements (ΔAR, ΔAP, ΔInventory)
- Capex
- Financing (tranches, debt)
- Tax payments

Plus cohort retention, CAC payback, Rule of 40 if SaaS.

### Venture debt / commercial lender

Covenant-focused:
- Minimum liquidity covenant test (current cash vs minimum required)
- Debt service coverage ratio projection
- Fixed charge coverage
- Revenue covenant (if applicable)
- Headroom on each covenant, month by month

Lender may require a specific template — ask before building from scratch.

## Narrative structure

Every circulated forecast needs a written narrative. Template:

```
CASHFLOW COMMENTARY — <period>

HEADLINE
  - <runway> months of runway at current burn.
  - <next material event>, e.g. "next raise target close M06".

BASE CASE ASSUMPTIONS
  - Revenue: <key driver and value>.
  - Cost base: <headcount plan, notable cost movements>.
  - Working capital: <DSO/DPO/DIO and any changes>.
  - Tax: <next VAT, CT, PAYE due in horizon>.

VARIANCE VS LAST FORECAST
  - Revenue: <+/- £ and why>.
  - Costs: <+/- £ and why>.
  - Runway: <+/- months and primary driver>.

KEY RISKS (from sensitivity)
  - <Shock with largest cash impact>: £<impact>, mitigated by <mitigation>.
  - <Second-largest>: £<impact>, mitigated by <mitigation>.

MANAGEMENT ACTIONS
  - <Action 1>
  - <Action 2>
```

Narrative without numbers is marketing; numbers without narrative is an unusable spreadsheet. Both are required.

## Assumption locking

Every externally-circulated forecast must be snapshotted. See `scenario-building.md` for the mechanics. Investor reporting-specific requirements:

- **Version number** in the file name: `cashflow_v<major>.<minor>_<DATE>_<audience>.xlsx`.
- **Assumptions sheet** frozen and protected (Excel: Data → Data Validation; Protect Sheet with password for structure).
- **Change log** on first sheet, dated, listing deltas from previous circulated version.
- **Approved-by signature** — the user's name and date.

The lock creates a defensible reference point. If the next period's actuals miss the forecast, the variance narrative references the locked assumptions, not a moving target.

## Variance reporting next period

When the next period closes:

1. Drop the actuals into the forecast's actuals column.
2. Compute variance against the locked forecast (not the current forecast).
3. Narrate each material variance (>5% on revenue, >10% on any cost line).
4. Explain: was the assumption wrong, or was execution different?

This is the discipline that makes forecasting credible. A forecast that's never measured against actuals is a wish-list.

## Confidentiality and circulation

Forecasts are among the most sensitive documents a business produces. Default posture:

- Watermark externally-circulated PDFs with recipient name and date.
- Send via secure channel (data room, password-protected PDF) not unencrypted email.
- Label as "Confidential — Management Forecast" on every page.
- Strip backup tabs (raw ledger data, customer-level AR) unless the audience specifically needs them.

For board materials, the data room version is the reference copy; email versions are convenience copies.

## Common failure modes

- **Over-precision** — runway to 2 decimal places ("14.37 months") is not more credible than "14 months". Round appropriately.
- **Hiding the downside** — boards read the downside first. Don't bury it in an appendix; put it in the main narrative.
- **Not updating the previous period narrative** — if the last board said "we expect to hit M04 break-even" and this board says M08, the narrative must acknowledge the change, not silently move the goalposts.
- **Mixing actuals and forecasts on the same line** — always visually distinguish closed months (actuals) from open months (forecast) — bold, shading, or column labels.
- **Quoting runway without the as-of date** — runway is a point-in-time measure; always date-stamp.
- **Forgetting audience fit** — an indirect-method cashflow statement delivered to a crowdfunding community audience is useless; a high-level summary delivered to a Series A lead is underwhelming. Match format to reader.
