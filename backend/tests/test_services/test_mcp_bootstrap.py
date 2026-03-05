from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest

from app.services import mcp_bootstrap


@pytest.mark.asyncio
async def test_bootstrap_query_filters_by_owner_user_id(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, object] = {}

    monkeypatch.setattr(mcp_bootstrap, "has_configured_key", lambda: True)

    class _Result:
        def scalars(self):  # type: ignore[no-untyped-def]
            return self

        def all(self):  # type: ignore[no-untyped-def]
            return []

    class _Db:
        async def execute(self, stmt):  # type: ignore[no-untyped-def]
            seen["stmt"] = stmt
            return _Result()

    await mcp_bootstrap.bootstrap_engineering_ops_mcp_files(
        _Db(),  # type: ignore[arg-type]
        business_profile_id=UUID("11111111-1111-1111-1111-111111111111"),
        sandbox_session_id="sandbox-1",
        owner_user_id=UUID("22222222-2222-2222-2222-222222222222"),
    )

    stmt = seen["stmt"]
    where_keys = [getattr(getattr(expr, "left", None), "key", None) for expr in getattr(stmt, "_where_criteria", ())]
    assert "business_profile_id" in where_keys
    assert "owner_user_id" in where_keys


@pytest.mark.asyncio
async def test_get_repo_for_linear_team_filters_by_owner_user_id():
    seen: dict[str, object] = {}
    expected_owner = UUID("33333333-3333-3333-3333-333333333333")
    row = SimpleNamespace(
        config={
            "repos": [
                {
                    "linear_team_id": "team-1",
                    "owner": "acme",
                    "name": "repo",
                    "clone_path": "/workspace/repo",
                }
            ]
        },
    )

    class _Result:
        def scalar_one_or_none(self):
            return row

    class _Db:
        async def execute(self, stmt):  # type: ignore[no-untyped-def]
            seen["stmt"] = stmt
            return _Result()

    repo = await mcp_bootstrap.get_repo_for_linear_team(
        _Db(),  # type: ignore[arg-type]
        business_profile_id=UUID("11111111-1111-1111-1111-111111111111"),
        linear_team_id="team-1",
        owner_user_id=expected_owner,
    )

    assert repo is not None
    assert repo.get("name") == "repo"
    stmt = seen["stmt"]
    where_keys = [getattr(getattr(expr, "left", None), "key", None) for expr in getattr(stmt, "_where_criteria", ())]
    assert "owner_user_id" in where_keys
