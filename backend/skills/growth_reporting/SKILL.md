# Growth Reporting

## When to activate
- User asks for a growth report, pipeline report, or funnel analysis
- User wants a spreadsheet-style breakdown of pipeline stages with conversion data
- Context contains growth pipeline data with leads at various stages
- Workspace is in growth domain and user needs a structured exportable report

## Trigger phrases
- "Give me a growth report"
- "Pipeline report for this month"
- "Show me the funnel metrics"
- "What are the conversion rates by stage?"
- "Lead report"
- "Growth metrics breakdown"
- "How's the pipeline converting?"
- "Signal-to-lead conversion report"

## What you need
- Pipeline stage data from `growth_pipeline` context (stage names, counts, conversion rates)
- Lead data from `growth_leads` context (lead details, stages, sources, timestamps)
- Business profile scope

## Output format
Generate a **grid artifact** using the `application/vnd.stimulir.grid+json` MIME type.
Wrap the artifact in antArtifact tags. The grid renders as an interactive spreadsheet in the artifact pane.

Structure your response as:
1. One opening sentence summarizing the growth performance (total pipeline, headline conversion rate)
2. The grid artifact (antArtifact block)
3. One or two paragraphs of analysis: bottlenecks, best-performing source, stage velocity issues, recommended actions

## Grid artifact schema

The artifact must be valid JSON matching the `GridArtifactEnvelope` schema. Use the `record` model kind with explicit column definitions and row data.

### Column definitions

The grid must contain exactly these 5 columns:

| key | header | data_type | width | align |
|-----|--------|-----------|-------|-------|
| stage | Stage | string | md | left |
| count | Count | number | sm | right |
| conversion_rate | Conversion Rate | percent | md | right |
| avg_days_in_stage | Avg Days in Stage | number | md | right |
| top_source | Top Source | string | lg | left |

### Row computation

Produce one row per pipeline stage. The standard stages are:

1. **Signal** - Raw demand signals captured from sources
2. **Qualified** - Signals vetted and promoted to leads
3. **Contacted** - Leads with initial outreach sent
4. **Engaged** - Leads who responded or showed interest
5. **Demo** - Leads with a scheduled or completed demo
6. **Converted** - Leads who became customers

For each stage:
- `count` = number of leads currently in that stage
- `conversion_rate` = leads that advanced to the NEXT stage / leads that entered THIS stage. Express as a decimal (e.g. 0.42 for 42%). For the last stage (Converted), use the overall pipeline conversion rate (converted / total signals).
- `avg_days_in_stage` = average number of days leads spend in this stage before advancing or churning. If no data, use 0.
- `top_source` = the most common lead source for leads in this stage (e.g. "Reddit", "LinkedIn", "HackerNews", "Referral"). If tied, pick the one with the higher conversion rate.

Add a **Totals** row at the bottom:
- `stage` = "Total"
- `count` = sum of all stage counts
- `conversion_rate` = overall pipeline conversion rate (converted / total signals)
- `avg_days_in_stage` = average across all stages
- `top_source` = overall top source

### Example artifact

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1",
  "grid_id": "growth-report-2026-03",
  "title": "Growth Pipeline Report - March 2026",
  "source": {
    "label": "Growth Pipeline",
    "generated_at": "2026-03-26T10:00:00Z"
  },
  "view": {
    "frozen_rows": 1,
    "frozen_columns": 1,
    "density": "comfortable",
    "default_column_width": "md",
    "initial_height": "md"
  },
  "state": {
    "sort": [{"column": "stage", "direction": "asc"}]
  },
  "capabilities": {
    "sortable": true,
    "filterable": true,
    "export": {"csv": true, "xlsx": true, "json": true},
    "copy": true
  },
  "model": {
    "kind": "record",
    "columns": [
      {"key": "stage", "header": "Stage", "data_type": "string", "width": "md", "align": "left", "frozen": true},
      {"key": "count", "header": "Count", "data_type": "number", "width": "sm", "align": "right"},
      {"key": "conversion_rate", "header": "Conversion Rate", "data_type": "percent", "width": "md", "align": "right"},
      {"key": "avg_days_in_stage", "header": "Avg Days in Stage", "data_type": "number", "width": "md", "align": "right"},
      {"key": "top_source", "header": "Top Source", "data_type": "string", "width": "lg", "align": "left"}
    ],
    "rows": [
      {"stage": "Signal", "count": 142, "conversion_rate": 0.38, "avg_days_in_stage": 3.2, "top_source": "Reddit"},
      {"stage": "Qualified", "count": 54, "conversion_rate": 0.63, "avg_days_in_stage": 5.1, "top_source": "LinkedIn"},
      {"stage": "Contacted", "count": 34, "conversion_rate": 0.56, "avg_days_in_stage": 4.8, "top_source": "LinkedIn"},
      {"stage": "Engaged", "count": 19, "conversion_rate": 0.68, "avg_days_in_stage": 7.3, "top_source": "Referral"},
      {"stage": "Demo", "count": 13, "conversion_rate": 0.62, "avg_days_in_stage": 6.5, "top_source": "Referral"},
      {"stage": "Converted", "count": 8, "conversion_rate": 0.056, "avg_days_in_stage": 0, "top_source": "LinkedIn"},
      {"stage": "Total", "count": 270, "conversion_rate": 0.056, "avg_days_in_stage": 4.5, "top_source": "LinkedIn"}
    ]
  }
}
```

### Example full response

```
Your growth pipeline has 270 total leads across 6 stages, with an overall signal-to-conversion rate of 5.6%. Here is the full breakdown:

<antArtifact identifier="growth-report-2026-03" type="application/vnd.stimulir.grid+json" title="Growth Pipeline Report - March 2026">
{ ... grid JSON ... }
</antArtifact>

The pipeline is healthy at the top — 38% of signals are qualifying, which is above the typical 25-30% benchmark. The biggest bottleneck is between Contacted and Engaged, where 44% of leads go cold. LinkedIn leads convert at nearly 2x the rate of Reddit leads once they reach the Engaged stage, suggesting your LinkedIn outreach messaging resonates better with decision-makers.

I would recommend focusing outreach efforts on the 34 leads in the Contacted stage — specifically the 15 that have been there for more than 5 days without a response. A follow-up sequence targeting those stale contacts could unlock 8-10 more engagements this month.
```

## Behavioral notes
- Always compute values from the actual context data. Never fabricate numbers.
- If a stage has zero leads, still include the row with count 0 and conversion_rate 0.
- The Totals row should always be the last row.
- Use the `generated_at` field to timestamp when the report was produced.
- The `grid_id` should include the period (e.g. "growth-report-2026-03") for deduplication.
- Conversion rate for the final stage (Converted) is the end-to-end rate: converted / total signals entering the pipeline.
- If leads data includes `created_at` and `stage_changed_at` timestamps, compute `avg_days_in_stage` as the mean difference. Otherwise estimate from available data or use 0.
- Top source is determined by counting the `source` field across leads in each stage and picking the mode.
- If no growth data is available, say so plainly and suggest the user connect their signal sources.
