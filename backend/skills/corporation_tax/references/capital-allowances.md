# Capital allowances (AIA, Full Expensing, SBA, WDA)

Capital allowances are the tax equivalent of depreciation: the mechanism by which the cost of capital assets is deducted over time (or immediately) against taxable profits. Accounting depreciation is always added back; tax-allowable capital allowances are deducted in its place.

Re-read the "Full Expensing and AIA stack — claim AIA on special-rate first" section in SKILL.md before allocating allowances across multiple asset categories.

## The four main allowance mechanisms (2024/25 and 2025/26)

| Mechanism | Rate | Applies to | Notes |
|-----------|------|------------|-------|
| **Annual Investment Allowance (AIA)** | 100% | Most plant and machinery (main + special rate) | £1,000,000 per 12-month AP. Permanent at £1m since Apr 2023. |
| **Full Expensing (FE)** | 100% | New and unused main-rate plant/machinery | Companies only. Permanent since Apr 2023. |
| **50% First-Year Allowance** | 50% first year | New and unused special-rate plant/machinery | Companies only. The special-rate companion to FE. |
| **Structures and Buildings Allowance (SBA)** | 3% straight-line | Qualifying non-residential buildings/structures | 33⅓ years. 10% in Freeports / Investment Zones. |
| **Writing Down Allowance (WDA)** | 18% / 6% reducing balance | Residual balance after AIA/FE | Main pool 18%; special-rate pool 6%. |

## The allocation order that minimises tax

When additions exceed the £1m AIA, allocation order matters. The optimal order:

1. **Special-rate additions** → claim **AIA** first. AIA at 100% on special rate beats the 50% FYA on special rate.
2. **Remaining AIA** (if any left after special-rate) → on main-rate additions. But this is "wasted" because Full Expensing is also 100% on main-rate.
3. **Main-rate additions above AIA** → **Full Expensing** at 100%.
4. **Special-rate additions above AIA** → **50% FYA**, remainder to special-rate pool at 6% WDA.
5. **Residual balances** → 18% (main pool) / 6% (special pool) WDA.

**Worked example — Company adds £800,000 main rate + £500,000 special rate in AP:**

Wrong allocation (AIA used on main-rate first):
- AIA £800k on main-rate (100%) = £800,000 deduction.
- AIA £200k on special-rate (100%) = £200,000 deduction.
- Remaining £300k special-rate: 50% FYA = £150,000. Pool balance £150k → 6% WDA = £9,000.
- Total allowances: £1,159,000.

Right allocation (AIA on special-rate first):
- AIA £500k on special-rate (100%) = £500,000 deduction.
- AIA £500k on main-rate (100%) = £500,000 deduction.
- Remaining £300k main-rate: Full Expensing 100% = £300,000.
- Total allowances: £1,300,000.

Difference: £141,000 of additional deductions in year 1, worth ~£35k of tax at 25% (with time-value benefit). Always allocate AIA to special rate first.

## What is "plant and machinery"?

Broadly, tangible assets used in the trade other than buildings, land, and structures. Classification determines which pool and allowance applies.

**Main rate pool (18% WDA):**
- Computers, servers, printers, monitors, peripherals.
- Office furniture (desks, chairs, filing cabinets).
- Tools, fixtures, shop fittings.
- Vehicles (cars with CO₂ emissions ≤ 50 g/km use main pool with FYA for new/unused — see below; other cars go special).
- Manufacturing plant and equipment.

**Special rate pool (6% WDA):**
- Integral features of buildings: electrical systems, cold/hot water, space/water heating, ventilation, air-conditioning, lifts, escalators, moving walkways.
- Long-life assets (expected economic life ≥ 25 years).
- Thermal insulation added to commercial buildings.
- Solar panels.
- Cars with CO₂ emissions > 50 g/km.

**Neither pool (no capital allowances):**
- Buildings and the structure thereof (SBA instead, not WDA).
- Land.
- Residential dwellings used for letting (no AIA, usually).
- Cars — no AIA or Full Expensing on cars (except zero-emission new cars which get 100% FYA).

**Zero-emission cars (new and unused):**
- 100% First-Year Allowance until 31 Mar 2026 (extended from previous 2025 sunset).
- Used / second-hand zero-emission cars: main pool 18% WDA.

## Full Expensing — the specifics

Introduced April 2023, made permanent in the November 2023 Autumn Statement. Companies only (not unincorporated businesses). Gives 100% deduction in the year of expenditure, with no cap.

**Conditions:**
- Companies subject to CT (not partnerships, sole traders).
- **New and unused** plant/machinery — no second-hand assets.
- **Main rate pool** only (separate 50% FYA exists for special rate).
- Asset is for business use.

**Exclusions:**
- Cars.
- Gifts and connected-party transactions (anti-avoidance).
- Assets acquired for leasing out (except background plant in let buildings).

**Disposal of Full-Expensed assets** triggers a balancing charge equal to the original expenditure × disposal proceeds ÷ original cost, with an immediate tax charge. This is harsher than the ordinary pool treatment (where disposal reduces the pool and only generates a charge if the pool goes negative).

**Interaction with AIA**: the same asset cannot be claimed under both. Either Full Expensing *or* AIA. Full Expensing doesn't count against the £1m AIA cap, so large capex programmes can effectively get unlimited 100% relief.

## Structures and Buildings Allowance (SBA)

Separate mechanism for non-residential buildings and structures. Not plant and machinery.

- Rate: **3% straight-line** per annum, giving full relief over 33⅓ years.
- Only for **new construction / renovation** contracts signed on or after 29 Oct 2018.
- Only on the **structure** — not plant (which goes in the P&M pools instead).
- Requires a written SBA allowance statement held by the first claimant and passed to subsequent owners.

**Enhanced SBA in Freeports / Investment Zones**: 10% straight-line (10-year write-off). Claimed on CT600M.

If the user has built or renovated commercial property, a capital allowances specialist should split the construction cost between plant (for AIA/FE), integral features (for 50% FYA / special pool), and structure (for SBA). DIY splitting leaves money on the table.

## Writing Down Allowance (WDA) on the residual pool

Whatever is left after AIA / FE / FYA goes into one of two pools and depreciates on a reducing-balance basis:

- **Main pool**: 18% per annum.
- **Special rate pool**: 6% per annum.

WDA is **pro-rated for short APs** (× days/365). Full Expensing and AIA are not pro-rated — £1m AIA is available on a 3-month AP just the same as a 12-month AP (though rarely reached).

**Small pools rule**: if the balance on either pool at year end is £1,000 or less (pro-rated for short APs), the entire pool balance can be written off in that year instead of applying WDA.

## Disposal proceeds

On sale of a pool asset, reduce the pool by the lower of:

- sale proceeds, or
- original cost (for anti-avoidance).

If the pool goes negative (proceeds > balance), a **balancing charge** is added to taxable profits. If a trade ceases, any remaining pool balance becomes a **balancing allowance** in the final AP (deduction).

Assets claimed under Full Expensing trigger a specific **immediate balancing charge** equal to proceeds (capped at original cost), not the usual pool netting.

## Structure of the capital allowances computation (iXBRL)

The computation attachment needs a schedule:

```
AIA additions (special rate first)        £ XXX,XXX
AIA additions (main rate balance)         £ XXX,XXX
Full Expensing (main rate, unused)        £ XXX,XXX
50% FYA (special rate, unused)            £ XXX,XXX
WDA — main pool (18% × opening balance)   £  XX,XXX
WDA — special pool (6% × opening balance) £   X,XXX
SBA (3% × qualifying cost)                £   X,XXX
---
Total capital allowances                  £ XXX,XXX
```

The total feeds into the trading-profit adjustment in the computation, reducing box 155 on the CT600.

## Claim mechanics

Capital allowances are **claimed** (not automatic). A company can choose to claim less than the maximum — e.g. if losses are already generous, deferring allowances to future APs may be beneficial.

**Claim window**: capital allowances must be claimed on the CT600 (or amended CT600) within **2 years** of AP end for most claims. Late claims beyond that window are generally lost.

## Asset classification matrix (quick reference)

| Asset | Pool / mechanism |
|-------|------------------|
| Laptop, desktop, monitor | Main rate (AIA or FE) |
| Office furniture | Main rate (AIA or FE) |
| Van (commercial vehicle) | Main rate (AIA or FE) |
| Car, CO₂ ≤ 50 g/km, new & unused | Main rate, 100% FYA if zero-emission |
| Car, CO₂ > 50 g/km | Special rate pool, 6% WDA |
| Used car (any emissions) | Main (≤50) or special (>50), WDA only |
| Air conditioning | Special rate (integral feature) |
| Lift | Special rate (integral feature) |
| Solar panels | Special rate |
| Building structure | SBA 3% |
| Freehold land | No allowances |
| Residential dwelling (let) | No AIA/FE; WDA on specific items rare |
| Intangibles (software, IP) | Intangibles regime, not capital allowances |

Software is a special case — bought-in software licences are often revenue (expensed immediately), but capitalised software can qualify as plant for AIA/FE if it's off-the-shelf or in specific categories. Bespoke in-house software usually sits under the intangibles regime (separate to capital allowances). Ask before assuming.
