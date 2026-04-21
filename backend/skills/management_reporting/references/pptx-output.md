# Producing the board pack via the pptx skill

The board pack is a .pptx file. Build it via the `pptx` skill — don't hand-roll slides in other formats. This reference covers the specifics of producing a management-reporting deck; for general pptx mechanics, the `pptx` skill has its own instructions.

## Why pptx

- Board portals (Diligent, BoardDocs, Savvy) accept PDF exports from pptx cleanly.
- PowerPoint is the universal board-meeting format — most chairs edit decks before the meeting.
- Speaker notes are where the presenting exec puts supporting detail without cluttering the slide.
- Exports to PDF for the read-ahead and stays editable for the presenter.

## Invocation pattern

Hand off to the `pptx` skill with:

1. **Structure spec** — the section list from `board-pack-structure.md`, tailored to the current company.
2. **Content per slide** — title, body bullets or table, chart reference, speaker notes.
3. **Template** — use `<COMPANY_NAME>`'s existing board-pack template if one exists (keeps branding consistent across meetings). If none, use a plain light template with consistent footer.
4. **Data sources** — pointer to the financials workbook (from the `xlsx` skill) for chart data.

## Slide patterns that work

### Title + number strip slide (exec summary, P&L summary)

- Title: conclusion, not topic.
- Horizontal numbers strip — 5-7 numbers, each with label, value, and vs-target indicator.
- Body: 3-5 bullets or a single chart.
- Footer: commentary, 2-3 lines.

### Table slide (P&L detail, BS, variance summary)

- Title: conclusion.
- Table with consistent column widths across all tables in the pack.
- Colour-coded variance column (green / red / no colour per materiality rule).
- Commentary in footer or a callout box — 3-5 lines, max.

### Chart slide (KPI trends, cash curve, cohort retention)

- Title: what the chart shows and the takeaway. "ARR up 32% YoY, retention driving the compounding" beats "ARR trend".
- One chart, full slide. Maximum two charts side-by-side.
- Axis labels, legend, data source at the bottom in small type.
- Annotations on the chart itself for key events (raise, customer churned, pricing change).

### Dashboard slide (KPI dashboard)

- Grid of KPI tiles. 3 x 4 or 4 x 3 is usually right for 12-15 KPIs.
- Each tile: KPI name, current value, trend arrow, target, status colour (green / amber / red).
- One sentence of takeaway at the top if the dashboard has a clear narrative.

### Risk / asks slide

- Table format: Risk / Likelihood / Impact / Mitigation (for risks); Ask / Owner / Deadline (for asks).
- Keep to 5-8 rows. Overflow is a signal the pack needs editing, not appendix.

## Charts

Use native PowerPoint charts (via the `pptx` skill) so they remain editable, not static images. Chart types to use:

- **Column / bar** — period comparisons, category breakdowns.
- **Line** — time-series (ARR, cash, headcount).
- **Stacked column** — revenue by segment, cost by function.
- **Waterfall** — cash movement, ARR bridge (opening → new → churn → closing).
- **Cohort table** — customer retention by cohort over time.

Avoid: pie charts with > 4 slices, 3D anything, gradient fills, drop shadows.

Colour palette: the company template's primary + accent + two greys. Don't use red for anything except genuinely-adverse variances — reserving red keeps it meaningful.

## Speaker notes

Every non-cover slide should have speaker notes. Notes contain:

- The backing story that didn't fit on the slide.
- Likely board questions and the prepared answers.
- Cross-references to other slides ("see page 11 for detail on the churned customer").
- Numbers the presenter might be asked ("top 3 customers are £X, £Y, £Z ARR; no other customer > 5%").

The read-ahead version (usually PDF) strips speaker notes. The presenter's version keeps them.

## Template and branding

- Logo top-right on every slide.
- Page number bottom-right (`X / N`).
- Footer: `<COMPANY_NAME> | <PERIOD> | CONFIDENTIAL` bottom-left.
- Consistent title style, body style, table style across the deck.
- Consistent colour for each section (e.g. P&L = navy, KPIs = teal, people = warm grey). Don't apply arbitrary colours per slide.

## Export and distribution

- Export PDF for the read-ahead version. Name: `<COMPANY_NAME>_board_pack_<PERIOD>.pdf`.
- Keep the .pptx for the presenter and for post-meeting edits.
- Version-stamp both: `v1.0 draft`, `v1.1 chair comments`, `v2.0 final`.
- Store in the board portal or dataroom — not on a personal drive.

## Approval gate

Before the pack is sent to the board:

1. Show the final slide list + audience (board members, observers) to the user.
2. Confirm the sending channel (portal / dataroom / restricted share).
3. Use `AskUserQuestion` — require explicit confirmation.
4. Only then distribute.

The pack is durable. Once sent, it's in the board record for years.

## Common pitfalls

| Pitfall | Fix |
|---------|-----|
| Slides with 20+ lines of text | Move to speaker notes. If it must be on the slide, split across two slides. |
| Charts rebuilt manually from screenshots | Use native PowerPoint charts from the workbook data. |
| Inconsistent number formatting (£1,234 on one slide, £1.2k on the next) | Lock a convention at the start: nearest £ for < £100k, £k for £100k-£10m, £m for > £10m. |
| Different colour scheme per section | Lock the palette at the start. |
| Commentary contradicts the chart | Read every slide twice before sending. |
| Numbers don't tie to the workbook | Rebuild the chart from the workbook data directly, not from typed numbers. |
