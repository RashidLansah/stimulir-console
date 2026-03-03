from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps


def _fake_user() -> dict:
    return {"id": "user-1", "email": "test@example.com", "is_superadmin": False}


def test_artifact_content_to_markdown_preserves_markdown_source_when_present():
    from app.api.v1 import notion_tools

    out = notion_tools._artifact_content_to_markdown(
        "text/markdown",
        "# Raw heading\nRaw body",
        artifact_rendered_text="Rendered heading\nRendered body",
    )

    assert out == "# Raw heading\nRaw body"


def test_artifact_content_to_markdown_uses_rendered_html_for_non_markdown():
    from app.api.v1 import notion_tools

    out = notion_tools._artifact_content_to_markdown(
        "text/html",
        "<h1>Raw heading</h1><p>Raw body</p>",
        artifact_rendered_html="<h1>Rendered heading</h1><p>Rendered body</p>",
    )

    assert "Rendered heading" in out
    assert "Rendered body" in out
    assert "Raw heading" not in out


def test_blocks_from_markdown_parses_table_block():
    from app.api.v1 import notion_tools

    markdown = """
| Metric | Value |
| --- | --- |
| Pending | 3 |
| Approved | 1 |
""".strip()

    blocks = notion_tools._blocks_from_markdown(markdown)
    assert blocks
    assert blocks[0]["type"] == "table"
    rows = blocks[0]["table"]["children"]
    assert len(rows) == 3
    first_row_cells = rows[0]["table_row"]["cells"]
    assert first_row_cells[0][0]["text"]["content"] == "Metric"


def test_publish_artifact_returns_disabled_when_feature_off(monkeypatch):
    from app.api.v1 import notion_tools

    monkeypatch.setattr(notion_tools, "check_business_access", AsyncMock(return_value=None))
    monkeypatch.setattr(
        notion_tools,
        "is_business_ai_feature_accessible",
        AsyncMock(return_value=False),
    )

    async def _fake_db():
        yield object()

    app = FastAPI()
    app.dependency_overrides[deps.get_current_user] = _fake_user
    app.dependency_overrides[notion_tools.get_db] = _fake_db
    app.include_router(notion_tools.router, prefix="/api/v1")

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/notion/artifacts/publish",
            headers={"Authorization": "Bearer test"},
            json={
                "business_profile_id": "11111111-1111-1111-1111-111111111111",
                "domain": "finance_ops",
                "artifact_title": "Summary",
                "artifact_type": "text/markdown",
                "artifact_content": "# Hello",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is False
        assert "disabled" in str(body.get("error", "")).lower()

    app.dependency_overrides.clear()
