# EPS — Employer Payment Summary

EPS is the companion to FPS. It's how the employer tells HMRC about things that reduce the PAYE liability (recoveries, allowances) or about months where no payment was made.

**Due date**: by the 19th of the tax month following the one it covers. Tax month = 6th of one calendar month to the 5th of the next.

## When is EPS required?

File an EPS when **any** of the following apply for the tax month:

1. Claiming **Employment Allowance** for the first time this tax year (then once claimed it carries forward — but re-flag annually).
2. Recovering **statutory payments** (SMP, SPP, ShPP, SPBP). SSP is not recoverable since 2014, except Covid-related rebates (closed).
3. **Small Employer Relief** — employer qualifies and is reclaiming 103% of statutory payments instead of 92%.
4. **CIS deductions suffered** — limited company subcontractor offsetting CIS suffered against PAYE liability.
5. **Apprenticeship Levy** — employer's annual pay bill above £3m.
6. **Nil payment** month — no one was paid. Submit EPS with `periodOfInactivity` instead of an empty FPS.
7. **Ceased trading** — tells HMRC to close the scheme.

Skip EPS in a month where none of these apply — FPS alone covers it.

## Submission header

| Field | Notes |
|-------|-------|
| `schemeReference` | `<SCHEME_REF>`. |
| `accountsOfficeReference` | `<ACCOUNTS_OFFICE_REF>`. |
| `taxYear` | e.g. `2025-26`. |
| `taxMonthFrom` | First tax month covered. |
| `taxMonthTo` | Last tax month covered (same as from, unless reporting a period of inactivity). |
| `relatedFpsMessageReference` | Optional — link EPS to the FPS it complements. |
| `messageReference` | Unique idempotency key. |

## Body — Employment Allowance

```json
"employmentAllowance": {
  "claiming": true,
  "deMinimisStateAid": false,
  "sector": null
}
```

- **Claim once per tax year** on the first EPS you file that year. From 2025/26 the allowance is **£10,500** (up from £5,000 in 2024/25).
- Not available to:
  - Single-director companies where that director is the only employee paid above the ST.
  - Public bodies or >50% public-funded charities.
  - Deemed employment under IR35 (off-payroll worker payments don't count towards the EA pool).
- If the employer's business is in a sector covered by de minimis state aid (agriculture, fisheries, road freight), set `deMinimisStateAid: true` and specify the `sector`.

Once claimed, HMRC offsets it against the employer's Class 1 secondary NIC liability month-by-month until exhausted.

## Body — Statutory payment recoveries

```json
"statutoryRecoveries": {
  "SMP": { "amountRecovered": 800.00, "compensationAmount": 24.00 },
  "SPP": { "amountRecovered": 0, "compensationAmount": 0 },
  "ShPP": { "amountRecovered": 0, "compensationAmount": 0 },
  "SPBP": { "amountRecovered": 0, "compensationAmount": 0 }
}
```

- **Standard employer** (prior-year Class 1 NIC > £45,000): recover 92% of statutory payments paid. `compensationAmount` is 0.
- **Small Employer Relief** (prior-year Class 1 NIC ≤ £45,000): recover 100% + 3% NIC compensation. Use `compensationAmount` for the 3%.
- SSP is **not** recoverable (no rebate scheme since 2014).
- Recovery amounts are YTD. HMRC tracks the running total and reconciles against FPS-reported statutory payments paid.

## Body — CIS deductions suffered

```json
"cisDeductionsSuffered": {
  "amountYTD": 1250.00
}
```

Only applies if the employer is a limited company operating as a CIS subcontractor. The deductions suffered from CIS contractors can be offset against the PAYE liability. Sole traders and partnerships reclaim via Self Assessment instead.

## Body — Apprenticeship Levy

```json
"apprenticeshipLevy": {
  "amountYTD": 0,
  "taxMonthAllowanceUsedYTD": 0
}
```

- Rate: **0.5%** of the pay bill above **£3m** annual.
- Annual allowance: £15,000 (i.e. first £15k of levy offset).
- Connected companies share one £15,000 allowance — allocate at the start of the tax year.
- Only report when the employer's pay bill exceeds £3m annually (or is connected to a group that does).

## Body — Period of inactivity (nil payment)

```json
"periodOfInactivity": {
  "from": "2025-09-06",
  "to": "2025-10-05"
}
```

Use when no employees were paid in the tax month. Must be submitted by the 19th of the following tax month — failing to submit is treated the same as a late FPS.

Can also report future inactivity up to 12 months ahead (e.g. seasonal business dormant over winter). Set `from` and `to` to cover the known dormant period. HMRC won't chase for FPS in those months.

## Body — Scheme ceased

```json
"dateSchemeCeased": "2025-08-15"
```

Set when the scheme is closing (final employee left, business winding up). Pairs with the final FPS where every remaining employee has `leaverDetails`. Also set `finalSubmission: true` on that FPS.

## Example — Small employer, month 3, claiming EA and SMP recovery

```json
{
  "schemeReference": "<SCHEME_REF>",
  "accountsOfficeReference": "<ACCOUNTS_OFFICE_REF>",
  "taxYear": "2025-26",
  "taxMonthFrom": 3,
  "taxMonthTo": 3,
  "messageReference": "EPS-2025-26-M3-001",
  "employmentAllowance": { "claiming": true, "deMinimisStateAid": false },
  "statutoryRecoveries": {
    "SMP": { "amountRecovered": 2400.00, "compensationAmount": 72.00 }
  }
}
```

## Responses

Same shape as FPS responses — correlation ID on success, structured errors on 400, token issues on 401, idempotent replay on 409.

## Reconciliation

After FPS + EPS for a tax month:

```
PAYE liability (from FPS)           =  X
− Employment Allowance offset        = (EA)   [up to £10,500 cumulative vs employer NIC]
− Statutory recoveries (from EPS)    = (Y)
− CIS deductions suffered (from EPS) = (Z)
= Net HMRC payment due               =  X − EA − Y − Z
```

Pay by the **22nd** of the following tax month (electronic) / **19th** (post). Late payment interest applies; persistent lateness triggers quarterly penalty assessments.

## Common mistakes

- **Forgetting to claim EA on the first EPS of the tax year**. No automatic carry-over in the sense that HMRC expects the flag each year.
- **Claiming EA where ineligible** (single-director companies without a second paid employee above ST). HMRC will unwind it and charge interest.
- **Recovering SSP**. Only SMP/SPP/ShPP/SPBP are recoverable — SSP isn't.
- **Submitting EPS without an associated FPS** in a month where payments were made. EPS supplements FPS; it doesn't replace it.
- **Double-counting statutory recoveries** across months. Figures are YTD cumulative on EPS — don't send the period amount.
