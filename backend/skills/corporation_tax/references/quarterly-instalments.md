# Quarterly instalment payments (QIPs)

Large and very-large companies pay Corporation Tax in quarterly instalments rather than a single 9m+1d lump sum. The threshold tests use augmented profits and are diluted by associated companies, which means mid-sized groups can unexpectedly flip into QIP territory.

Re-read the "Two deadlines are different" section in SKILL.md. QIP due dates replace (not add to) the 9m+1d payment deadline — payment is much earlier, during the AP itself.

## The three payment regimes

| Regime | Augmented profits threshold (12m AP, no associates) | Payment dates |
|--------|------------------------------------------------------|---------------|
| **Non-QIP** | ≤ £1,500,000 | Single lump sum 9 months + 1 day after AP end. |
| **Large (QIP)** | > £1,500,000 and ≤ £20,000,000 | Four instalments: months 7, 10, 13, 16 counted from AP start. |
| **Very large (VLC QIP)** | > £20,000,000 | Four instalments: months 3, 6, 9, 12 counted from AP start. |

Thresholds are diluted by associated companies the same way as rate thresholds (see `rates-and-marginal-relief.md`). With N associated companies, the £1.5m and £20m thresholds divide by `(1+N)`.

## Large company QIP — instalment dates

For a company with augmented profits > £1.5m but ≤ £20m (with no associates), in a 12-month AP:

```
Instalment 1: 14th day of month 7 of AP
Instalment 2: 14th day of month 10 of AP
Instalment 3: 14th day of month 13 of AP (3 months after AP end)
Instalment 4: 14th day of month 16 of AP (6 months after AP end)
```

**Example — AP 1 Apr 2024 to 31 Mar 2025:**
- Instalment 1: 14 Oct 2024.
- Instalment 2: 14 Jan 2025.
- Instalment 3: 14 Apr 2025.
- Instalment 4: 14 Jul 2025.

Half the tax is paid before the AP ends. Cash-flow impact is the single biggest difference from non-QIP filing.

## Very-large company QIP — instalment dates

For augmented profits > £20m:

```
Instalment 1: 14th day of month 3 of AP
Instalment 2: 14th day of month 6 of AP
Instalment 3: 14th day of month 9 of AP
Instalment 4: 14th day of month 12 of AP
```

**Example — AP 1 Apr 2024 to 31 Mar 2025:**
- Instalment 1: 14 Jun 2024.
- Instalment 2: 14 Sep 2024.
- Instalment 3: 14 Dec 2024.
- Instalment 4: 14 Mar 2025.

All four instalments are paid during the AP. Tax paid before the accounts are even drawn up — forecasting becomes critical.

## Instalment amounts

Each instalment is a quarter of the estimated CT liability:

```
instalment = total_estimated_CT / number_of_instalments_remaining_in_AP
```

For a standard 12-month AP both large and very-large regimes have 4 instalments, so 25% each.

For a short AP (e.g. 6 months), fewer instalments may fall due. The formula is:

```
N = max(1, integer part of (AP months / 3))
```

Instalments split the total CT equally across N payments.

## Augmented profits — the threshold test

Augmented profits = TTP + exempt distributions received from non-group companies. Same definition as used for marginal relief. See `rates-and-marginal-relief.md`.

The QIP threshold is checked at AP level, **after** applying any associated-companies dilution. A large company in year 1 that becomes small in year 2 drops out of QIP in year 2 — but with a "one-year grace" rule: a company is only a large company if augmented profits exceed the threshold **and** either augmented profits exceeded the threshold in the prior AP, or augmented profits exceed £10m (with dilution).

Very-large companies have no grace period — one AP over £20m puts them in VLC immediately.

## New companies

A newly-formed company is not subject to large-company QIP in its first AP unless:

- Augmented profits > £10,000,000 (diluted), **OR**
- The company is a very-large company (> £20m).

The grace rule protects new companies from accidentally tripping QIP in year 1 on a spiky early-trading profit.

## Interest on QIP under- and over-payments

Instalments are due based on the **company's estimate** of its total CT liability. After year-end the actual liability is computed and compared.

- If paid **too little** at any instalment date (vs the final actual liability): interest accrues from the instalment date at HMRC's **late-payment interest rate** (currently 7.5% — check latest).
- If paid **too much**: interest credited at HMRC's repayment interest rate (lower, currently 4.0% — check latest).

The asymmetry — higher rate for underpayment than overpayment — discourages cautious over-estimation but also punishes honest under-estimation. In practice, companies run a running forecast against actual Q1/Q2/Q3 performance and adjust each instalment.

A company can **top up** any instalment at any time before the next date; overpayment is carried to the next instalment. No penalty for paying early or overpaying in an instalment, just the interest asymmetry on the final reconciliation.

## Calculation in practice

**Worked example — Large company, 12m AP, estimated CT £1,000,000:**

- Four instalments of £250,000 each.
- At instalment 3 (month 13, i.e. 3 months after AP end), the company has actual draft figures showing CT of £1,200,000.
- Cumulative due by instalment 3 = £900,000 (75% of final).
- Company has paid £750,000 (3 × £250,000 based on earlier estimate).
- Top up £150,000 at instalment 3, plus pay £250,000 for instalment 3 itself = £400,000.
- Total cash out at instalment 3 = £1,150,000 cumulative.
- Interest arises on the £150,000 late top-up from the earlier instalment dates it should have been paid at.

## Relationship to the CT600 filing

QIP affects **payment**, not filing. The CT600 filing deadline remains 12 months after AP end regardless of QIP status. But the first instalment for a very-large company is due before the AP has even ended — so for VLCs, substantial cash is paid long before any return is filed.

Filing and payment records on the Business Tax Account show instalments separately from the eventual return, with reconciliation happening once the CT600 is accepted.

## How to identify QIP status

Ask the user (in priority order):

1. What is the expected augmented profits for the AP? If ≤ £1.5m and no associated companies, non-QIP. Done.
2. How many associated companies (at any point in AP)? Calculate diluted thresholds.
3. Was the company large in the prior AP? Affects grace rule for the current AP.
4. Is augmented profits > £20m? Immediately VLC — no grace.
5. Is this the company's first trading AP? Grace rule excludes unless > £10m diluted or > £20m.

## Payment references for instalments

Each instalment uses a payment reference that includes the AP identifier. The reference structure is the same as a single CT payment (see `payments-and-late-filing.md`) — the AP is identifiable, HMRC allocates the payment to the correct instalment position automatically. The user does not need different references per instalment.

Bank transfer or Direct Debit are the usual channels. Direct Debit is recommended for QIP companies to avoid missing instalment dates — a missed instalment triggers interest even if the final liability is overpaid in aggregate.

## Common mistakes

- **Not spotting QIP entry from mid-year growth.** A company transitioning through £1.5m profits for the first time needs to forecast by Q2 to avoid under-paying instalment 1.
- **Treating the 9m+1d deadline as applicable** when the company is large. It isn't — the 9m+1d rule is for non-QIP only.
- **Ignoring associated companies in the threshold test.** Two companies each with £1m profit in a common-control structure: both are above the diluted £750k threshold (for large status with N=1), so both are QIP.
- **Assuming QIP status flows from prior year automatically.** The grace rule means a dropping-profit company may exit QIP in year 2, while a new entrant has a 1-year grace window.
- **Not updating forecast after Q3.** Instalment 3 is the last opportunity to align before penal interest runs on underpayment across all four instalments.
