# Loss relief (current year, carry-back, carry-forward, group relief)

Trading and non-trading losses are one of the highest-leverage parts of a CT return. The rules split into pre-1 April 2017 losses (restrictive, same-trade-only) and post-2017 losses (flexible, against total profits), with a layer of group-relief rules on top. Losses must be **claimed** — they are not automatic — and claim elections have deadlines.

Re-read the "Two deadlines are different" section in SKILL.md. Loss claims generally follow the CT600's 12-month filing deadline (claim within 12 months of filing deadline, some exceptions below).

## The five loss-relief options

| Option | Mechanism | Window |
|--------|-----------|--------|
| **Current-year (CY)** | Set CY trading loss against CY total profits (trade, non-trade, gains). | Automatic on claim in return. |
| **Carry-back 12 months** | Set CY trading loss against profits of the prior 12 months (usually the previous AP). | Must have claimed CY first. 2-year claim window. |
| **Extended carry-back** | 3-year carry-back for losses in cessation APs (terminal loss relief). | AP of cessation + 12 months preceding. |
| **Carry-forward (post-2017)** | Against total profits of future APs, with flexibility as to which profit stream. | Indefinite until used. |
| **Group relief** | Surrender current-year losses to other group companies in the same AP. | CT600C supplementary page. |

## Current-year claim

Default for most trading companies. If the trade makes a loss in the AP:

- First, offset CY trading loss against CY other profits (non-trade income, chargeable gains).
- Then the residual loss carries back or forward.

Claim made on the CT600 in box 275 (trading loss set against total profits in the AP). No time limit issue — it's claimed on the return by definition.

CY claims are **all-or-nothing against total profits** — you cannot partially claim to preserve personal allowance / basic rate benefit (companies have no personal allowance, this is an individual thing). But you can restrict the claim to leave profits for other uses, e.g. to preserve the £1m AIA deduction, or to keep a company in the small-profits band for associated-company optimisation.

## 12-month carry-back

If the CY loss exceeds CY profits, the unused loss can be carried back to the prior 12 months (usually the preceding AP). Very useful for companies with a good year followed by a bad year — triggers a CT repayment for the prior AP.

Mechanics:

- Claim **must include** a CY claim first (can't skip CY).
- Carry-back is to the **12 months preceding the AP of the loss**. If that straddles APs (typical for irregular year-ends), apportion by days.
- Claim window: within **2 years** of the end of the AP in which the loss arose.
- The prior AP's CT becomes overpaid. HMRC repays on receipt of the amended or original return showing the claim, with interest on the overpayment from the original due date.

**Worked example:**

- AP 2023/24: profit £200,000. CT paid £38,000 (19% / marginal).
- AP 2024/25: loss £80,000.
- CY claim: offset against £0 other profits in 2024/25 → entire £80k available to c/b.
- Carry-back: £80k reduces prior AP profit to £120k. Revised CT on £120k ≈ £22,800.
- HMRC repays £38,000 − £22,800 = **£15,200** plus interest from 2023/24 payment due date.

The claim is made on the 2024/25 CT600 (not by amending the 2023/24 return), in box 280 (trading loss set against profits of earlier AP). HMRC then recalculates the prior AP automatically.

## Terminal loss relief (cessation)

If the company ceases to trade, losses of the final 12 months can be carried back **3 years** (not 1). Strictly same-trade profits in the carry-back APs.

Rules:
- "Final 12 months" includes losses in the cessation AP plus any unrelieved trading losses from the preceding AP falling within the 12-month window.
- Carry-back is against trading profits of the 3 APs preceding the cessation AP, latest first.
- Claim within 2 years of cessation.

Useful for ceasing trades where carry-forward is pointless (no future profits to relieve against).

## Post-April 2017 carry-forward (the "reform losses")

The most important change to the regime in a decade. For losses arising in APs ending on or after 1 April 2017:

- Carried forward losses can be set against **total profits** (not just same-trade profits).
- Can be **group-relieved** when carried forward (surrender to a group company).
- Subject to a £5,000,000 **deductions allowance** per group per AP, above which only 50% of profits over the allowance can be covered by c/f losses (the "loss restriction").

For most small/mid-sized companies, the £5m allowance means the restriction is irrelevant — they can fully cover their profits with losses. It bites on larger groups.

Losses arising pre-1 April 2017 remain under old rules:
- Trading losses c/f against same-trade future profits only.
- Non-trading loan relationship deficits c/f against non-trading profits only.

On a CT600, post-2017 carried-forward losses used go in box 285 (trading losses brought forward set against total profits). Pre-2017 losses used go in box 160 (trading losses b/f set against trade).

## Group relief (current-year)

If the loss-making company is in a 75% group (the "loss group" test — 75% ownership plus 75% of profits and assets on winding up), current-year losses can be surrendered to other group companies.

**Conditions:**
- Surrendering company and claimant company are both UK-resident (with specific rules for overseas losses of UK groups).
- 75% group relationship throughout the overlap of the two APs.
- APs overlap (if not coterminous, only the overlap is relievable).

**Mechanics:**
- CT600C on both surrendering and claimant returns.
- Joint amended return not required but both must file a "notice of consent" for the surrender amount.
- Claim within **2 years** of the end of the claimant company's AP.
- No cap on amount (up to the loss available and the claimant's profits to cover).

Surrendering is often done at cost (no payment) between wholly-owned subs, or at a price (payment for losses) in minority structures. Payment for group relief is not a taxable receipt for the surrendering company nor a deduction for the claimant — it's tax-neutral.

Out of scope for most single-company users of this skill; in scope as soon as the user mentions "group" or has more than one UK subsidiary.

## Non-trading loan relationship deficits

Interest paid on loans incurred for non-trading purposes (holding company interest, investment company loans) that exceeds non-trading loan relationship income produces an NTLR deficit. Relief options:

- CY against total profits (element of claim).
- Carry back 12 months against non-trading profits only.
- Carry forward against total profits (post-2017 deficit) or non-trade profits (pre-2017).
- Group relief (surrenderable).

Flagged separately on the CT600 computation, not in the trading-loss boxes.

## Capital losses

Chargeable gains and losses operate in a separate box on the CT600 (box 190). Capital losses:

- Offset first against CY gains.
- Carry forward against future gains indefinitely.
- **Cannot** be offset against trading profits or other income.
- **Cannot** be carried back.
- **Cannot** be group-relieved (different rules — capital losses stay within the company).

## Management expenses (investment companies)

Investment companies (companies with business of investment, typically holding companies earning dividends/interest only) claim **management expenses** against non-trading income, rather than trading expenses against trade. Different treatment:

- Management expenses offset total profits in the AP.
- Unused management expenses carry forward against future total profits (post-2017).
- Cannot be carried back.
- Can be group-relieved.

If the user has a company with only dividend or interest income, check whether it's classed as an investment company and use management-expenses mechanics, not trade-loss mechanics.

## Anti-avoidance: change in ownership

Two rules to watch:

- **Major change in nature or conduct of trade (MCINCT)** within 5 years either side of a change of ownership: disallows c/f losses of the pre-change period against post-change profits.
- **Post-2017 loss restriction on change of ownership**: similar restriction on the post-2017 flexible losses.

Applies when a trading company is bought out and the new owner changes the business substantially. Trips up acquirers buying loss-making companies for the tax attributes. If the user is acquiring or has recently acquired, flag for professional review.

## Claim-window summary

| Relief | Claim window (from end of AP in which loss arose) |
|--------|----------------------------------------------------|
| CY against total profits | Must be on CT600 — same as 12-month filing deadline. |
| 12-month carry-back | 2 years. |
| Terminal (3-year) carry-back | 2 years from cessation. |
| Carry-forward | Claim each year the loss is used; no separate election deadline. |
| Group relief (CY) | 2 years from end of claimant's AP. |

## Loss-claim decision tree

```
Did the company make a trading loss in the AP?
  No → stop. Use b/f losses against CY profits if available.
  Yes ↓

Does the company have other CY income or gains?
  Yes → CY claim offsets first. Residual continues.
  No ↓

Does the company expect profitable APs in the next 1-2 years?
  Yes → carry forward. Low friction, preserves flexibility.
  No ↓

Was there a profitable prior AP in the last 12 months?
  Yes → consider 12-month carry-back. CT repayment = cash now.
  No ↓

Is the trade ceasing?
  Yes → consider terminal relief (3-year carry-back).
  No ↓

Is the company in a group with profitable sister companies?
  Yes → consider group relief surrender (CT600C).
  No → carry forward only.
```

Always present the loss-relief choice to the user for approval before locking it into the return. Choices are hard to undo — an elected claim generally cannot be withdrawn once made and accepted, except by amendment within the filing deadline window.
