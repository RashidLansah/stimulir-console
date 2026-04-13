import json
from types import SimpleNamespace

from app.services import google_workspace


def test_google_workspace_status_payload_surfaces_missing_scopes(monkeypatch):
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_SCOPES",
        "https://example.com/gmail.readonly https://example.com/calendar.events",
        raising=False,
    )

    row = SimpleNamespace(
        enabled=True,
        token_encrypted="encrypted-refresh-token",
        config={
            "oauth": {
                "scope": "https://example.com/gmail.readonly",
                "connected_email": "hello@example.com",
                "connected_at": "2026-04-12T15:00:00Z",
            }
        },
    )

    payload = google_workspace.google_workspace_status_payload(row)

    assert payload["connected"] is True
    assert payload["connected_email"] == "hello@example.com"
    assert payload["scopes"] == ["https://example.com/gmail.readonly"]
    assert payload["missing_scopes"] == ["https://example.com/calendar.events"]


def test_grid_artifact_to_sheet_payloads_converts_record_grids():
    artifact_content = json.dumps(
        {
            "type": "application/vnd.stimulir.grid+json",
            "model": {
                "kind": "record",
                "columns": [
                    {"id": "metric", "label": "Metric", "type": "string"},
                    {"id": "value", "label": "Value", "type": "number"},
                ],
                "rows": [
                    {"row_id": "row-1", "metric": "MRR", "value": 1250},
                    {"row_id": "row-2", "metric": "Churn", "value": 0.04},
                ],
            },
        }
    )

    payloads = google_workspace._grid_artifact_to_sheet_payloads(artifact_content, "Finance KPIs")

    assert payloads == [
        {
            "title": "Finance KPIs",
            "values": [
                ["Metric", "Value"],
                ["MRR", 1250],
                ["Churn", 0.04],
            ],
        }
    ]


def test_artifact_text_for_google_doc_prefers_rendered_text_then_html_strip():
    rendered = google_workspace._artifact_text_for_google_doc(
        artifact_type="text/markdown",
        artifact_content="# ignored",
        artifact_rendered_text="Rendered summary",
        artifact_rendered_html="<p>Ignored html</p>",
    )
    html_fallback = google_workspace._artifact_text_for_google_doc(
        artifact_type="text/html",
        artifact_content="<p>Hello<br/>world</p>",
        artifact_rendered_text=None,
        artifact_rendered_html=None,
    )

    assert rendered == "Rendered summary"
    assert html_fallback == "Hello\nworld"
