# Grid Artifact Plan

## Goal

Add a first-party typed artifact that gives chat users an Excel-like way to inspect Stripe, CRM, and other vendor JSON datasets without falling back to markdown tables or ad hoc HTML.

Artifact MIME:

`application/vnd.stimulir.grid+json`

## Recommended Envelope

Use the artifact wrapper as usual:

```xml
<antArtifact identifier="stripe-revenue-grid" type="application/vnd.stimulir.grid+json" title="Stripe revenue grid">
{ ...raw JSON... }
</antArtifact>
```

The JSON body should follow this stable envelope:

```json
{
  "type": "application/vnd.stimulir.grid+json",
  "schema_version": "1.0.0",
  "grid_id": "stripe-revenue-grid",
  "title": "Stripe revenue grid",
  "source": {
    "vendor_type": "application/vnd.stripe.revenue+json",
    "label": "Stripe",
    "generated_at": "2026-03-12T09:30:00Z"
  },
  "view": {
    "density": "comfortable",
    "default_column_width": "md",
    "frozen_rows": 1,
    "frozen_columns": 0,
    "initial_height": "md"
  },
  "state": {
    "sort": [{ "column_id": "mrr", "direction": "desc" }],
    "filters": [],
    "selection": { "row": 0, "col": 0 }
  },
  "capabilities": {
    "editable": false,
    "formulas": false,
    "sortable": true,
    "filterable": true,
    "copy": true,
    "export": { "csv": true, "json": true, "xlsx": false }
  },
  "model": {
    "kind": "record",
    "columns": [
      { "id": "customer", "label": "Customer", "data_type": "string" },
      { "id": "mrr", "label": "MRR", "data_type": "currency", "align": "right" },
      { "id": "status", "label": "Status", "data_type": "string" }
    ],
    "rows": [
      { "row_id": "row-1", "customer": "Acme", "mrr": 1240, "status": "Active" }
    ]
  },
  "delta": []
}
```

## Model Choice

Prefer `model.kind = "record"` for vendor payloads that are naturally row-based:

- Stripe customers, invoices, subscriptions, revenue summaries
- CRM records, opportunities, accounts, contacts
- Operational tables from JSON or CSV

Use `model.kind = "sheet"` only when workbook semantics matter:

- multi-sheet views
- cell-level metadata
- formulas or matrix-oriented data

## MVP Landed In This Repo

Frontend:

- Typed parser and display-model builder for `application/vnd.stimulir.grid+json`
- Spreadsheet-style artifact panel in Context Studio
- Sticky header, row numbers, keyboard navigation, cell inspection, local scratch edits
- Client-side search, sort, TSV copy, CSV export, JSON export

Backend/prompting:

- Grid MIME added to artifact validation
- Engineering, growth, and finance artifact contracts now understand the grid envelope
- Finance routing can prefer the grid artifact for explicit spreadsheet/grid/Stripe/CRM JSON asks

## Current Boundary

Implemented now:

- full snapshot rendering from `model`
- record and sheet payload support
- optional `view`, `state`, `capabilities`, and `source`

Reserved for next phase:

- applying `delta` patches during streaming
- persisted user edits and commit round-trips
- multi-sheet tab switching
- formula recomputation and authoritative server-side patch responses

## Recommendation

Use this artifact as the default structured table deliverable for “show me this as a spreadsheet/grid/Excel view” requests. Keep finance dashboard cards for KPI-heavy summaries, and use the grid artifact when the operator needs row-level inspection.
