import json
from urllib.parse import parse_qs, urlparse
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services import google_workspace


def test_google_workspace_status_payload_surfaces_missing_scopes(monkeypatch):
    # Stale env/secret scopes must not expand consent by default. Only the
    # required core should drive reconnect readiness unless opt-in is enabled.
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_SCOPES",
        "https://example.com/gmail.readonly https://example.com/calendar.events",
        raising=False,
    )
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_ALLOW_EXTRA_SCOPES",
        False,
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
    assert payload["ready"] is False
    assert payload["status"] == "needs_reconnect"
    assert payload["connection_scope"] == "user"
    assert payload["connected_email"] == "hello@example.com"
    assert payload["scopes"] == ["https://example.com/gmail.readonly"]
    assert payload["missing_scopes"] == [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/drive.file",
    ]
    assert payload["docs_export_ready"] is False
    assert payload["docs_export_missing_scopes"] == []


def test_google_workspace_status_payload_treats_missing_metadata_as_unknown_not_missing_every_scope():
    row = SimpleNamespace(
        enabled=True,
        token_encrypted="encrypted-refresh-token",
        config={},
    )

    payload = google_workspace.google_workspace_status_payload(row)

    assert payload["connected"] is True
    assert payload["ready"] is False
    assert payload["status"] == "needs_reconnect"
    assert payload["scope_metadata_available"] is False
    assert payload["scopes"] == []
    assert payload["missing_scopes"] == []


def test_google_workspace_oauth_legacy_env_fallback_does_not_require_settings_attrs(monkeypatch):
    monkeypatch.setattr(
        google_workspace,
        "settings",
        SimpleNamespace(
            GOOGLE_OAUTH_CLIENT_ID="",
            GOOGLE_OAUTH_CLIENT_SECRET="",
            USE_AWS_SECRETS_MANAGER=False,
        ),
    )
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("USE_AWS_SECRETS_MANAGER", "false")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "legacy-google-client-id")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "legacy-google-client-secret")

    assert google_workspace.google_oauth_client_id() == "legacy-google-client-id"
    assert google_workspace.google_oauth_client_secret() == "legacy-google-client-secret"
    assert google_workspace.google_oauth_ready() is True


def test_google_oauth_scopes_ignore_stale_env_scopes_by_default(monkeypatch):
    # Production secrets can lag code defaults. Do not let a stale secret
    # silently re-expand consent to old broad Docs/Sheets scopes.
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_SCOPES",
        "https://example.com/gmail.readonly https://example.com/calendar.events",
        raising=False,
    )
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_ALLOW_EXTRA_SCOPES",
        False,
        raising=False,
    )

    expected = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/drive.file",
    ]
    assert google_workspace.google_capability_scopes() == expected
    assert google_workspace.google_oauth_scopes() == expected


def test_google_oauth_scopes_can_opt_in_to_extra_env_scopes(monkeypatch):
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_SCOPES",
        "https://example.com/gmail.readonly https://example.com/calendar.events",
        raising=False,
    )
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_ALLOW_EXTRA_SCOPES",
        True,
        raising=False,
    )

    expected = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/drive.file",
        "https://example.com/gmail.readonly",
        "https://example.com/calendar.events",
    ]
    assert google_workspace.google_capability_scopes() == expected
    assert google_workspace.google_oauth_scopes() == expected


def test_google_workspace_status_payload_treats_broader_drive_scope_as_docs_export_ready():
    row = SimpleNamespace(
        enabled=True,
        token_encrypted="encrypted-refresh-token",
        config={
            "oauth": {
                "scope": "https://www.googleapis.com/auth/documents https://www.googleapis.com/auth/drive",
                "connected_email": "hello@example.com",
            }
        },
    )

    payload = google_workspace.google_workspace_status_payload(row)

    assert payload["docs_export_missing_scopes"] == []


def test_google_oauth_scopes_default_to_minimal_workspace_set(monkeypatch):
    monkeypatch.setattr(
        google_workspace.settings,
        "GOOGLE_OAUTH_SCOPES",
        "",
        raising=False,
    )

    assert google_workspace.google_oauth_scopes() == [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/drive.file",
    ]


def test_build_google_authorize_url_requests_only_current_scope_bundle(monkeypatch):
    monkeypatch.setattr(
        google_workspace,
        "settings",
        SimpleNamespace(
            GOOGLE_OAUTH_CLIENT_ID="client-id",
            GOOGLE_OAUTH_CLIENT_SECRET="client-secret",
            GOOGLE_OAUTH_REDIRECT_URI="https://api.stimulir.com/api/v1/engineering-oauth/callback/google_workspace",
            GOOGLE_OAUTH_SCOPES=(
                "https://www.googleapis.com/auth/gmail.readonly "
                "https://www.googleapis.com/auth/gmail.send "
                "https://www.googleapis.com/auth/calendar.events "
                "https://www.googleapis.com/auth/drive.file"
            ),
            USE_AWS_SECRETS_MANAGER=False,
            BACKEND_PUBLIC_ORIGIN="https://api.stimulir.com",
        ),
    )

    url = google_workspace.build_google_authorize_url(state="state-123")
    parsed = parse_qs(urlparse(url).query)

    assert parsed["scope"] == [
        "https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/gmail.send "
        "https://www.googleapis.com/auth/calendar.events "
        "https://www.googleapis.com/auth/drive.file"
    ]
    assert "include_granted_scopes" not in parsed


def test_google_workspace_oauth_retries_secrets_preload_when_google_config_is_missing(monkeypatch):
    monkeypatch.setattr(
        google_workspace,
        "settings",
        SimpleNamespace(
            GOOGLE_OAUTH_CLIENT_ID="",
            GOOGLE_OAUTH_CLIENT_SECRET="",
            USE_AWS_SECRETS_MANAGER=True,
        ),
    )
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(google_workspace, "_google_oauth_secrets_retry_attempted", False)

    calls = {"count": 0}

    def fake_preload() -> None:
        calls["count"] += 1
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "reloaded-google-client-id")
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "reloaded-google-client-secret")

    monkeypatch.setattr(google_workspace, "preload_secrets_into_env", fake_preload)

    assert google_workspace.google_oauth_client_id() == "reloaded-google-client-id"
    assert google_workspace.google_oauth_client_secret() == "reloaded-google-client-secret"
    assert google_workspace.google_oauth_ready() is True
    assert calls["count"] == 1


async def test_backfill_google_workspace_oauth_metadata_populates_empty_scope_and_email(monkeypatch):
    row = SimpleNamespace(config={}, updated_at=None)

    class DummyDB:
        def __init__(self) -> None:
            self.flushed = False

        async def flush(self) -> None:
            self.flushed = True

    db = DummyDB()

    async def fake_fetch_scopes(_access_token: str) -> list[str]:
        return [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/calendar.events",
        ]

    async def fake_fetch_profile(_access_token: str) -> dict[str, str]:
        return {"emailAddress": "hello@example.com", "historyId": "12345"}

    monkeypatch.setattr(google_workspace, "fetch_google_access_token_scopes", fake_fetch_scopes)
    monkeypatch.setattr(google_workspace, "fetch_gmail_profile_from_access_token", fake_fetch_profile)

    updated = await google_workspace.backfill_google_workspace_oauth_metadata(
        db,
        row=row,
        access_token="live-access-token",
        token_payload={},
    )

    oauth = updated.config["oauth"]
    assert oauth["connected_email"] == "hello@example.com"
    assert oauth["history_id"] == "12345"
    assert oauth["scope"] == (
        "https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/calendar.events"
    )
    assert oauth["token_type"] == "Bearer"
    assert db.flushed is True


async def test_backfill_google_workspace_oauth_metadata_replaces_config_object(monkeypatch):
    original_config = {}
    row = SimpleNamespace(config=original_config, updated_at=None)

    class DummyDB:
        async def flush(self) -> None:
            return None

    async def fake_fetch_scopes(_access_token: str) -> list[str]:
        return ["https://www.googleapis.com/auth/gmail.readonly"]

    async def fake_fetch_profile(_access_token: str) -> dict[str, str]:
        return {"emailAddress": "hello@example.com"}

    monkeypatch.setattr(google_workspace, "fetch_google_access_token_scopes", fake_fetch_scopes)
    monkeypatch.setattr(google_workspace, "fetch_gmail_profile_from_access_token", fake_fetch_profile)

    updated = await google_workspace.backfill_google_workspace_oauth_metadata(
        DummyDB(),
        row=row,
        access_token="live-access-token",
        token_payload={},
    )

    assert updated.config is not original_config
    assert updated.config["oauth"]["connected_email"] == "hello@example.com"


async def test_create_google_calendar_event_normalizes_datetime_and_timezone(monkeypatch):
    captured: dict[str, object] = {}

    async def fake_access_token(*args, **kwargs):
        return "access-token", SimpleNamespace()

    async def fake_google_api_request(method, url, *, access_token, params=None, json_body=None):
        captured["method"] = method
        captured["url"] = url
        captured["access_token"] = access_token
        captured["params"] = params
        captured["json_body"] = json_body
        return {"id": "evt_123", "htmlLink": "https://calendar.google.com/event?eid=evt_123"}

    monkeypatch.setattr(google_workspace, "ensure_google_workspace_access_token", fake_access_token)
    monkeypatch.setattr(google_workspace, "_google_api_request", fake_google_api_request)

    result = await google_workspace.create_google_calendar_event(
        None,
        business_profile_id=uuid4(),
        owner_user_id=uuid4(),
        title="Meeting",
        start="2026-04-22T17:00+01:00",
        end="2026-04-22 17:30+01:00",
        timezone_name="europe/london",
        attendees=["lansah@stimulir.com", "support@stimulir.com"],
    )

    payload = captured["json_body"]
    assert payload["start"] == {"dateTime": "2026-04-22T17:00:00+01:00", "timeZone": "Europe/London"}
    assert payload["end"] == {"dateTime": "2026-04-22T17:30:00+01:00", "timeZone": "Europe/London"}
    assert payload["attendees"] == [{"email": "lansah@stimulir.com"}, {"email": "support@stimulir.com"}]
    assert result["id"] == "evt_123"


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


def test_grid_artifact_to_sheet_payloads_accepts_wrapped_loose_grid_json():
    artifact_content = """
<antArtifact identifier="grid-1" type="application/vnd.stimulir.grid+json" title="April Analysis">
{"type":"application/vnd.stimulir.grid+json","schema_version":"1.0","grid_id":"april-analysis","model":{"kind":"record","columns":[{"id":"metric","label":"Metric","type":"string"},{"id":"value","label":"Value","type":"number"},],"rows":[{"row_id":"row-1","metric":"Total pending","value":158.55},{"row_id":"row-2","metric":"Top vendor share","value":57}]}}
</antArtifact>
""".strip()

    payloads = google_workspace._grid_artifact_to_sheet_payloads(artifact_content, "April Analysis")

    assert payloads == [
        {
            "title": "April Analysis",
            "values": [
                ["Metric", "Value"],
                ["Total pending", 158.55],
                ["Top vendor share", 57],
            ],
        }
    ]


def test_grid_artifact_to_sheet_payloads_recovers_wrapped_loose_workbook_json():
    artifact_content = """
Created the workbook.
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
        "columns": [
          {"id": "A", "label": "Driver"},
          {"id": "B", "label": "Value", "type": "number"}
        ],
        "rows": [
          {"A": "Monthly Growth", "B": 0.08}
        ]
      },
      {
        "id": "fs_month",
        "name": "FS-Month",
        "columns": [
          {"id": "A", "label": "Metric"},
          {"id": "B", "label": "Apr 2026", "type": "currency"}
        ],
        "rows": [
          {"cells": {"A": {"value": "Revenue"}, "B": {"formula": "=Assumptions!B2*1000", "value": 80}}}
        ]
      }
    ]
  },
  "capabilities": {"editable": true, "formulas": true}
</antArtifact>
""".strip()

    payloads = google_workspace._grid_artifact_to_sheet_payloads(artifact_content, "Financial Model")
    assert payloads == [
        {
            "title": "Assumptions",
            "values": [
                ["Driver", "Value"],
                ["Monthly Growth", 0.08],
            ],
        },
        {
            "title": "FS-Month",
            "values": [
                ["Metric", "Apr 2026"],
                ["Revenue", "=Assumptions!B2*1000"],
            ],
        },
    ]


@pytest.mark.asyncio
async def test_publish_grid_artifact_to_google_sheet_uses_drive_import(monkeypatch):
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
                ],
            },
        }
    )
    captured: dict[str, object] = {}

    async def fake_access_token(*args, **kwargs):
        return "access-token", SimpleNamespace()

    async def fake_drive_upload(*, access_token, metadata, filename, content_type, file_bytes):
        captured["access_token"] = access_token
        captured["metadata"] = metadata
        captured["filename"] = filename
        captured["content_type"] = content_type
        captured["file_bytes"] = file_bytes
        return {
            "id": "sheet_123",
            "webViewLink": "https://docs.google.com/spreadsheets/d/sheet_123/edit",
        }

    monkeypatch.setattr(google_workspace, "ensure_google_workspace_access_token", fake_access_token)
    monkeypatch.setattr(google_workspace, "_google_drive_multipart_upload", fake_drive_upload)

    result = await google_workspace.publish_grid_artifact_to_google_sheet(
        None,
        business_profile_id=uuid4(),
        owner_user_id=uuid4(),
        artifact_title="Finance KPIs",
        artifact_content=artifact_content,
    )

    assert captured["access_token"] == "access-token"
    assert captured["metadata"] == {
        "name": "Finance KPIs",
        "mimeType": "application/vnd.google-apps.spreadsheet",
    }
    assert captured["content_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert isinstance(captured["file_bytes"], bytes)
    assert result == {
        "spreadsheet_id": "sheet_123",
        "url": "https://docs.google.com/spreadsheets/d/sheet_123/edit",
        "sheet_count": 1,
    }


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


def test_artifact_html_for_google_doc_import_wraps_rendered_html_with_document_styles():
    html_source = google_workspace._artifact_html_for_google_doc_import(
        artifact_title="March 2026 Month-End Close Report",
        artifact_type="text/markdown",
        artifact_content="# ignored",
        artifact_rendered_html="<h1>Month-End Close Status — March 2026</h1><table><tr><th>Status</th></tr><tr><td>Approved</td></tr></table>",
        artifact_rendered_text="Ignored text",
    )

    assert "<!DOCTYPE html>" in html_source
    assert "<title>March 2026 Month-End Close Report</title>" in html_source
    assert "<table><tr><th>Status</th></tr><tr><td>Approved</td></tr></table>" in html_source
    assert "border-collapse: collapse;" in html_source
