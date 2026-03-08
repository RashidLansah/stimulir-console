from __future__ import annotations

import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps


def _fake_user() -> dict:
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "email": "test@example.com",
        "is_superadmin": False,
    }


def _scope_for_test() -> SimpleNamespace:
    return SimpleNamespace(
        business_profile_id=UUID("11111111-1111-1111-1111-111111111111"),
        profile=None,
    )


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

    monkeypatch.setattr(
        notion_tools,
        "resolve_authorized_business_scope",
        AsyncMock(return_value=_scope_for_test()),
    )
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


@pytest.mark.asyncio
async def test_get_notion_integration_filters_by_owner_user_id():
    from app.api.v1 import notion_tools

    seen: dict[str, object] = {}

    class _Result:
        def scalar_one_or_none(self):
            return None

    class _Db:
        async def execute(self, stmt):  # type: ignore[no-untyped-def]
            seen["stmt"] = stmt
            return _Result()

    await notion_tools._get_notion_integration(
        _Db(),  # type: ignore[arg-type]
        business_profile_id=UUID("22222222-2222-2222-2222-222222222222"),
        owner_user_id=UUID("33333333-3333-3333-3333-333333333333"),
    )

    stmt = seen["stmt"]
    where_keys = [getattr(getattr(expr, "left", None), "key", None) for expr in getattr(stmt, "_where_criteria", ())]
    assert "business_profile_id" in where_keys
    assert "provider" in where_keys
    assert "owner_user_id" in where_keys
