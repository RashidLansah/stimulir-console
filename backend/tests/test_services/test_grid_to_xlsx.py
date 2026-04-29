import json
from io import BytesIO

from openpyxl import load_workbook

from app.services.grid_to_xlsx import grid_artifact_to_xlsx, parse_grid_artifact_payload


def test_grid_artifact_to_xlsx_preserves_cross_sheet_formulas():
    payload = {
        "type": "application/vnd.stimulir.grid+json",
        "schema_version": "1.0",
        "grid_id": "financial-model",
        "model": {
            "kind": "sheet",
            "sheets": [
                {
                    "id": "assumptions",
                    "name": "Assumptions",
                    "columns": [
                        {"key": "A", "header": "Driver"},
                        {"key": "B", "header": "Value", "type": "number"},
                    ],
                    "rows": [
                        {"cells": {"A": {"value": "Monthly Growth"}, "B": {"value": 0.08}}},
                    ],
                },
                {
                    "id": "fs_month",
                    "name": "FS-Month",
                    "columns": [
                        {"key": "A", "header": "Metric"},
                        {"key": "B", "header": "Apr 2026", "type": "currency"},
                    ],
                    "rows": [
                        {
                            "cells": {
                                "A": {"value": "Revenue"},
                                "B": {
                                    "value": 10800,
                                    "formula": "=Revenue!B12*(1+Assumptions!B2)",
                                    "format": "currency",
                                },
                            }
                        },
                    ],
                },
            ],
        },
    }

    filename, workbook_bytes = grid_artifact_to_xlsx(json.dumps(payload), "Financial Model")
    workbook = load_workbook(BytesIO(workbook_bytes), data_only=False)

    assert filename.endswith(".xlsx")
    assert workbook.sheetnames == ["Assumptions", "FS-Month"]
    assert workbook["FS-Month"]["B2"].value == "=Revenue!B12*(1+Assumptions!B2)"


def test_parse_grid_artifact_payload_recovers_wrapped_loose_workbook_json():
    artifact_content = """
<antArtifact identifier="financial-model" type="application/vnd.stimulir.workbook+json" title="Financial Model">
{
  "type": "application/vnd.stimulir.workbook+json",
  "schema_version": "1.0",
  "workbook_id": "financial-model",
  "model": {
    "kind": "sheet",
    "sheets": [
      {
        "id": "assumptions",
        "name": "Assumptions",
        "columns": [{"id": "A", "label": "Driver"}, {"id": "B", "label": "Value"}],
        "rows": [{"A": "Growth", "B": 0.08}]
      }
    ]
  },
  "capabilities": {"editable": true, "formulas": true}
</antArtifact>
""".strip()

    payload = parse_grid_artifact_payload(artifact_content)

    assert payload is not None
    assert payload["type"] == "application/vnd.stimulir.workbook+json"
    assert payload["workbook_id"] == "financial-model"
    assert payload["model"]["kind"] == "sheet"
    assert payload["model"]["sheets"][0]["name"] == "Assumptions"
