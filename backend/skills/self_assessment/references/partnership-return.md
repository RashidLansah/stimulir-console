# Partnership return — SA800 plus each partner's SA100 + SA104

Partnerships (general partnerships, LLPs, Scottish partnerships) are **tax-transparent**: the partnership itself doesn't pay income tax, but it **must** file an SA800 reporting the partnership's profit/loss, and each partner must report their share on their own SA100 via SA104.

Re-read the "Approval gate before submit" section in `SKILL.md` before filing either return.

## Two layers of filing

1. **Partnership layer** — the **nominated partner** files:
   - **SA800** — partnership return covering trade income, allowable expenses, and the agreed split.
   - **SA800(PS)** — partnership statement for each partner, showing their slice of each income/expense category.
   - Supplementary as needed: **SA801** (UK property), **SA802** (trade supplementary), **SA803** (savings/investments), **SA804** (foreign).

2. **Partner layer** — each partner files:
   - **SA100** — their own individual return.
   - **SA104S** (short) or **SA104F** (full) — reporting their partnership share.

The partner-layer filings reference figures from the partnership's SA800(PS). Both layers must be consistent. HMRC cross-checks.

## SA800 main sections

- **Partnership details** — name, address, partnership UTR (separate from any partner's UTR), accounting period dates
- **Partners** — for each partner: name, individual UTR, NINO, date joined/left if mid-year
- **Trading income** — turnover, allowable expenses, capital allowances, net profit/loss
- **Trade split** — how the net profit/loss is allocated between partners (does not need to equal profit-share ratio if the agreement specifies otherwise — e.g. salary to partner A, then residual split 50/50)
- **Other income** — untaxed interest, taxed interest, dividends, rental (via SA801), foreign (via SA802)

For trading partnerships with turnover under £90k, **cash basis** can be elected at the partnership level. This locks in for all partners.

## SA800(PS) — partnership statement

One **Partnership Statement** per partner. Short version (one-page summary) for partnerships with only trading income; full version when there's rental, savings, foreign, CGT disposals, or disguised investment income.

The statement shows the partner's slice of:

- Profit or loss from trade
- Property income (from SA801)
- Savings (from SA803)
- Foreign income (from SA804)
- CGT disposals (from SA804 or noted separately)
- Tax deducted at source (e.g. CIS tax on construction-industry receipts)

The partner's SA104 just lifts these figures across.

## SA104 — the partner's side

On the individual's SA100 return, for each partnership they belong to:

- **SA104S** (short) if: the partnership has **only** trading income and profits are split simply.
- **SA104F** (full) if: the partnership has rental, investment, foreign income, or the partner's basis period is unusual (mid-year joiners/leavers, basis period reform transitions).

Enter:

- Partnership name and UTR
- Partner's share of profit or loss (matching SA800(PS))
- Class 4 NI — computed on the partner's trading share, not at partnership level
- Class 2 NI — voluntary for 2024/25 onwards if partner's share of profits is below £6,725

## Profit-sharing mechanics

The SA800 allocates profits per the **partnership agreement**. Common patterns:

- **Equal split** — profit ÷ number of partners
- **Salary + balance** — Partner A takes £X "salary" (not a real employment salary — it's a profit allocation), then balance split per ratio
- **Interest on capital + balance** — each partner allocated a notional interest on their capital account, balance per ratio
- **Special allocations** — specific income streams allocated to specific partners

The split must follow the agreement for **tax purposes**. HMRC will challenge allocations that don't match the agreement or that appear designed to shift income to a lower-rate partner without commercial substance.

## Basis period reform — 2024/25 onwards

From **2024/25** all unincorporated businesses (sole traders and partnerships) must report on a **tax-year basis** (6 April – 5 April), not their accounting period. The **2023/24 transition year** required apportioning two sets of accounts into the tax year; most transition profits can be spread over 5 years.

- For partnerships with a **31 March or 5 April year-end**, no practical impact.
- For partnerships with other year-ends (e.g. 30 April, 31 December), apportionment is needed each year.

When filing 2024/25 and later, expect the partnership to apportion if its accounting period ≠ the tax year. Flag this to the user if the partnership has a non-standard year-end.

## Class 2 and Class 4 NI for partners

Each partner is treated as self-employed for NI on their trading share:

| NI | 2024/25 | 2025/26 | Thresholds |
|----|---------|---------|------------|
| Class 2 | Voluntary £3.45/week if profits < £6,725; free credit if above | Voluntary £3.45/week if profits < £6,725; free credit if above | No longer mandatorily collected from 6 April 2024 for above-threshold partners |
| Class 4 | 6% on £12,570–£50,270, 2% above | 6% on £12,570–£50,270, 2% above | Reduced from 9% to 6% on 6 April 2024 |

Partners whose profits are **below £6,725** can opt to pay Class 2 voluntarily to maintain NI credits for state pension and contributory benefits. Flag this in the summary if the partner is near retirement or has gaps in their record.

## Limited Liability Partnerships (LLPs)

LLPs are taxed as general partnerships for income tax (not as companies), **provided** they carry on a trade or profession with a view to profit. Fixed-share or "salaried" members of an LLP may be reclassified as employees under the **Salaried Members Rules**:

- Condition A: at least 80% of their remuneration is "disguised salary"
- Condition B: no significant influence over affairs of the LLP
- Condition C: capital contribution < 25% of disguised salary

If all three apply, the member is taxed as an employee (PAYE) — not via SA as a partner. Flag this if an LLP has members with small capital contributions and profit shares that look like salary.

## CGT on partnership asset disposals

When the partnership disposes of a chargeable asset:

- **SA800 / SA804** records the gain at partnership level with the split.
- **Each partner** then reports their share on their own **SA108** — with their own annual exempt amount and own CGT rate (10%/20% non-residential, 18%/24% residential).

Business Asset Disposal Relief (BADR) is at partner level too. A partner disposing of their interest in the partnership on retirement can claim BADR on the gain attributable to qualifying assets.

## Approval gate — partnership filing

Because there are **two layers**, two approval gates. First approve the partnership-level SA800 (nominated partner confirms on behalf of all). Then each partner separately approves their own SA100 + SA104 before submission.

Show for the partnership:

- Total turnover, net profit, split by partner
- Each partner's share of each category of income
- Class 4 NI at partner level (not computed on SA800)

Show for each partner's SA100:

- Same individual summary as for any SA100 (see `director-return.md` example)
- Cross-reference to SA800 reference number

## Common partnership mistakes to catch

- **Partner's share ≠ SA800(PS)**. Figures must reconcile exactly.
- **Double-counting partnership profit** — some partners mistakenly also enter the profit as self-employment (SA103) instead of SA104.
- **Forgetting SA800 itself** — partners file SA100, but no one files SA800. HMRC issues a £100 penalty to the partnership (and in effect to each partner).
- **Mid-year partner changes** — apportion the period and allocate to joining/leaving partner correctly. Basis period reform complicates this.
- **Silent partner with no income to declare** — still need to file SA100 if issued a notice to file, even if the partnership result was zero.
- **Salaried member of an LLP** treated as a partner when they should be PAYE — reclassification can trigger multi-year assessments and penalties.
