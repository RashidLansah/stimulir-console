# Leavers and the P45

When an employee leaves, their final FPS carries a leaver block. The P45 produced from that data is handed to the employee so their next employer can pick up tax correctly.

## Step 1 — Final pay run for the leaver

Process the final pay run as normal:

- Include any outstanding salary, accrued holiday pay, notice payment, final bonus.
- Tax code and basis remain what they were on the last regular pay period — don't switch to W1/M1 just because they're leaving.
- Post-employment payments (termination awards within the £30,000 tax-free limit) follow their own rules — out of scope for a straightforward leaver.

## Step 2 — Set the leaver block on FPS

```json
"leaverDetails": {
  "leaveDate": "2025-08-29",
  "payAfterLeavingIndicator": false
}
```

`leaveDate` is the actual last day of employment (contractual end date), not the last pay date.

## Step 3 — Generate P45 parts

Once the FPS is accepted, produce the P45:

| Part | Recipient | Purpose |
|------|-----------|---------|
| 1 | Sent to HMRC automatically via FPS leaver block | Notifies HMRC of the leave date and final YTD figures |
| 1A | Given to employee | Their copy for their records |
| 2 | Given to employee | Hand to next employer (retained by next employer) |
| 3 | Given to employee | Next employer files this with HMRC via starter FPS |

In practice parts 1A, 2, and 3 are usually combined into one PDF the employee can forward. No paper P45 is sent to HMRC in 2025 — part 1 is effectively the FPS leaver block.

## Step 4 — Content of the P45

The printed P45 must show:

- Employer PAYE reference (`<SCHEME_REF>`)
- Employer name and address
- Employee's full name, address, DOB, `<NINO>`
- Leave date
- Tax code and basis at leaving (e.g. `1257L` cumulative, or `1257L X` for W1/M1)
- Week/month number of leaving
- **Total pay to date** in the current tax year (from all employments for the current year)
- **Total tax to date** in the current tax year
- Student loan indicator (Y/N)
- Student loan plan type

The YTD figures include pay/tax from any earlier job in the same tax year where the employee produced a P45 that was carried forward on the starter block.

## Post-leaving payments

If a payment is made after the leave date (trailing bonus, late commission, settlement of a dispute):

1. Do **not** issue a new P45 — the one already issued stands.
2. Process the post-leaving payment as an FPS entry with:
   - `leaverDetails.payAfterLeavingIndicator: true`
   - Tax code `0T` on **W1/M1** basis (flat with no allowance, period-only).
   - Same NI category as the employee's last active record (usually A).
3. Student loan continues to be deducted on post-leaving pay.
4. Give the employee a letter showing the payment, tax deducted, and NI deducted (a "statement of earnings") — not a new P45.

## Deceased employees

- Set `leaveDate` to date of death.
- Pay any outstanding wages and holiday pay to the deceased's estate.
- **No employee NI** on payments made after death (the employee's NI liability ends at death). Employer NI still applies.
- Tax continues on the normal code until the final pay run closes.
- Issue the P45 to the executor / personal representative along with a statement of any post-death payments.

## Director leaving mid-year

A director with annual earnings-period NIC method leaves mid-year:

- Continue using annual earnings period up to the leaving date.
- Final NIC reconciliation uses the annual thresholds (not pro-rated). This can produce an unusually large or small employee NI on the final period if the director's pattern of pay was lumpy.
- If the director switched to the alternative method mid-year, the final period must be reconciled back to the cumulative annual position — see `directors-nic.md`.

## Common mistakes

- **Forgetting `leaveDate` on FPS**. The FPS goes through but HMRC doesn't close the employment — they keep expecting the employee on future FPS. Causes duplicate employment records on the employee's tax account.
- **Issuing P45 before the final FPS is accepted**. Risk the numbers don't match. Always: final FPS submitted → correlation ID received → then produce the P45 with the exact figures that went to HMRC.
- **Reusing a leaver's `<PAYROLL_ID>`** for a different future starter. Use a new ID — reusing breaks HMRC's reconciliation.
- **Sending the employee all 4 parts**. Part 1 goes to HMRC via FPS; don't give it to the employee.
- **Treating a TUPE transfer as a leaver**. Under TUPE the employment continues with the new employer. Use `payrollIdChangedIndicator` on the new employer's FPS instead of issuing a P45.
