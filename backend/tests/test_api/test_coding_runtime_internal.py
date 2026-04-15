from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import coding_runtime_internal


def test_require_internal_runtime_key_accepts_bearer(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal.settings,
        "CODE_RUNTIME_API_KEY",
        "sandbox-secret",
        raising=False,
    )

    coding_runtime_internal._require_internal_runtime_key(
        SimpleNamespace(headers={"Authorization": "Bearer sandbox-secret"})
    )


def test_require_internal_runtime_key_rejects_invalid_token(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal.settings,
        "CODE_RUNTIME_API_KEY",
        "sandbox-secret",
        raising=False,
    )

    with pytest.raises(HTTPException) as exc_info:
        coding_runtime_internal._require_internal_runtime_key(
            SimpleNamespace(headers={"X-Internal-API-Key": "wrong"})
        )

    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_resolve_runtime_github_context_returns_token_and_default_branch(monkeypatch):
    business_profile_id = uuid4()
    user_id = uuid4()
    config_row = SimpleNamespace(config={"repos": [{"owner": "stimulir", "name": "stimulir-console"}]})
    get_config = AsyncMock(return_value=config_row)

    monkeypatch.setattr(
        coding_runtime_internal,
        "_get_engineering_integration_config",
        get_config,
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_github_access_token",
        AsyncMock(return_value="github-oauth-token"),
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_github_repo_targets",
        lambda config, repo: [{"owner": "stimulir", "name": "stimulir-console", "full_name": "stimulir/stimulir-console"}],
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_github_api_request",
        AsyncMock(return_value={"default_branch": "main", "full_name": "stimulir/stimulir-console"}),
    )

    payload = await coding_runtime_internal._resolve_runtime_github_context(
        db=AsyncMock(),
        user_id=str(user_id),
        business_profile_id=str(business_profile_id),
        repo_full_name="stimulir/stimulir-console",
    )

    assert payload["token"] == "github-oauth-token"
    assert payload["repo_full_name"] == "stimulir/stimulir-console"
    assert payload["default_branch"] == "main"
    get_config.assert_awaited_once_with(
        db=ANY,
        business_profile_id=business_profile_id,
        provider="github_mcp",
        current_user={"id": str(user_id)},
        repo_full_name="stimulir/stimulir-console",
    )


@pytest.mark.asyncio
async def test_create_github_draft_pr_uses_default_branch(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_runtime_github_context",
        AsyncMock(
            return_value={
                "token": "github-oauth-token",
                "repo_full_name": "stimulir/stimulir-console",
                "default_branch": "main",
            }
        ),
    )
    github_api_request = AsyncMock(
        side_effect=[
            {"number": 42, "html_url": "https://github.com/stimulir/stimulir-console/pull/42", "title": "docs: add Code Runtime section"},
            [
                {
                    "number": 42,
                    "html_url": "https://github.com/stimulir/stimulir-console/pull/42",
                    "title": "docs: add Code Runtime section",
                    "head": {"ref": "stm-12-readme"},
                    "base": {"ref": "main"},
                    "draft": True,
                }
            ],
        ]
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_github_api_request",
        github_api_request,
    )

    response = await coding_runtime_internal.create_github_draft_pr(
        payload=coding_runtime_internal.GitHubDraftPrRequest(
            user_id=str(uuid4()),
            business_profile_id=str(uuid4()),
            repo_full_name="stimulir/stimulir-console",
            title="docs: add Code Runtime section",
            head_branch="stm-12-readme",
        ),
        request=SimpleNamespace(headers={}),
        db=AsyncMock(),
    )

    assert response["number"] == 42
    assert response["base_branch"] == "main"
    assert response["head_branch"] == "stm-12-readme"
    assert response["url"] == "https://github.com/stimulir/stimulir-console/pull/42"
    assert github_api_request.await_count == 2
    verify_call = github_api_request.await_args_list[1]
    assert verify_call.kwargs["method"] == "GET"
    assert verify_call.kwargs["params"] == {
        "state": "open",
        "head": "stimulir:stm-12-readme",
        "base": "main",
    }


@pytest.mark.asyncio
async def test_create_github_draft_pr_verifies_against_canonical_repo_from_create_response(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_runtime_github_context",
        AsyncMock(
            return_value={
                "token": "github-oauth-token",
                "repo_full_name": "tosi-n/smart-form",
                "default_branch": "main",
            }
        ),
    )
    github_api_request = AsyncMock(
        side_effect=[
            {
                "number": 9,
                "html_url": "https://github.com/stimulir/smart-form/pull/9",
                "title": "[SBCCI] BE-11: Status Endpoint",
                "head": {
                    "ref": "feature/be-11-status-endpoint",
                    "user": {"login": "stimulir"},
                },
                "base": {
                    "ref": "main",
                    "repo": {"full_name": "stimulir/smart-form"},
                },
                "draft": True,
            },
            [
                {
                    "number": 9,
                    "html_url": "https://github.com/stimulir/smart-form/pull/9",
                    "title": "[SBCCI] BE-11: Status Endpoint",
                    "head": {"ref": "feature/be-11-status-endpoint"},
                    "base": {"ref": "main"},
                    "draft": True,
                }
            ],
        ]
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_github_api_request",
        github_api_request,
    )

    response = await coding_runtime_internal.create_github_draft_pr(
        payload=coding_runtime_internal.GitHubDraftPrRequest(
            user_id=str(uuid4()),
            business_profile_id=str(uuid4()),
            repo_full_name="tosi-n/smart-form",
            title="[SBCCI] BE-11: Status Endpoint",
            head_branch="feature/be-11-status-endpoint",
        ),
        request=SimpleNamespace(headers={}),
        db=AsyncMock(),
    )

    assert response["number"] == 9
    verify_call = github_api_request.await_args_list[1]
    assert verify_call.kwargs["path"] == "/repos/stimulir/smart-form/pulls"
    assert verify_call.kwargs["params"] == {
        "state": "open",
        "head": "stimulir:feature/be-11-status-endpoint",
        "base": "main",
    }


@pytest.mark.asyncio
async def test_create_github_draft_pr_recovers_from_incomplete_github_payload_when_pr_exists(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_runtime_github_context",
        AsyncMock(
            return_value={
                "token": "github-oauth-token",
                "repo_full_name": "stimulir/stimulir-console",
                "default_branch": "main",
            }
        ),
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_github_api_request",
        AsyncMock(
            side_effect=[
                {"id": 12345, "title": "docs: add Code Runtime section"},
                [
                    {
                        "number": 42,
                        "html_url": "https://github.com/stimulir/stimulir-console/pull/42",
                        "title": "docs: add Code Runtime section",
                        "head": {"ref": "stm-12-readme"},
                        "base": {"ref": "main"},
                        "draft": True,
                    }
                ],
            ]
        ),
    )

    response = await coding_runtime_internal.create_github_draft_pr(
        payload=coding_runtime_internal.GitHubDraftPrRequest(
            user_id=str(uuid4()),
            business_profile_id=str(uuid4()),
            repo_full_name="stimulir/stimulir-console",
            title="docs: add Code Runtime section",
            head_branch="stm-12-readme",
        ),
        request=SimpleNamespace(headers={}),
        db=AsyncMock(),
    )

    assert response["number"] == 42
    assert response["url"] == "https://github.com/stimulir/stimulir-console/pull/42"


@pytest.mark.asyncio
async def test_create_github_draft_pr_rejects_when_created_pr_cannot_be_verified(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_resolve_runtime_github_context",
        AsyncMock(
            return_value={
                "token": "github-oauth-token",
                "repo_full_name": "stimulir/stimulir-console",
                "default_branch": "main",
            }
        ),
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_github_api_request",
        AsyncMock(
            side_effect=[
                {"number": 42, "html_url": "https://github.com/stimulir/stimulir-console/pull/42", "title": "docs: add Code Runtime section"},
                [],
            ]
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await coding_runtime_internal.create_github_draft_pr(
            payload=coding_runtime_internal.GitHubDraftPrRequest(
                user_id=str(uuid4()),
                business_profile_id=str(uuid4()),
                repo_full_name="stimulir/stimulir-console",
                title="docs: add Code Runtime section",
                head_branch="stm-12-readme",
            ),
            request=SimpleNamespace(headers={}),
            db=AsyncMock(),
        )

    assert exc_info.value.status_code == 502
    assert "persisted draft PR" in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_growth_run_radar_search_delegates_to_runtime_capability(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    execute_mock = AsyncMock(
        return_value={
            "invocation_id": str(uuid4()),
            "success": True,
            "cards": [{"cardId": "growth-signal:test", "type": "growth_signal_result"}],
        }
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_execute_runtime_growth_capability",
        execute_mock,
    )

    response = await coding_runtime_internal.growth_run_radar_search(
        payload=coding_runtime_internal.GrowthRadarSearchRuntimeRequest(
            user_id=str(uuid4()),
            business_profile_id=str(uuid4()),
            platform="reddit",
            keywords=["month end close"],
            subreddits=["accounting"],
            use_auth=False,
            max_results=5,
        ),
        request=SimpleNamespace(headers={}),
        db=AsyncMock(),
    )

    assert response["success"] is True
    assert response["cards"][0]["type"] == "growth_signal_result"
    execute_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_growth_create_lead_delegates_to_runtime_capability(monkeypatch):
    monkeypatch.setattr(
        coding_runtime_internal,
        "_require_internal_runtime_key",
        lambda _request: None,
    )
    execute_mock = AsyncMock(
        return_value={
            "invocation_id": str(uuid4()),
            "success": True,
            "data": {
                "lead": {
                    "id": str(uuid4()),
                    "name": "Ilai Szpiezak",
                    "company_name": "Pretty Prompt",
                }
            },
        }
    )
    monkeypatch.setattr(
        coding_runtime_internal,
        "_execute_runtime_growth_capability",
        execute_mock,
    )

    response = await coding_runtime_internal.growth_create_lead(
        payload=coding_runtime_internal.GrowthLeadCreateRuntimeRequest(
            user_id=str(uuid4()),
            business_profile_id=str(uuid4()),
            lead={
                "name": "Ilai Szpiezak",
                "company_name": "Pretty Prompt",
                "title": "Co-founder & CEO",
            },
        ),
        request=SimpleNamespace(headers={}),
        db=AsyncMock(),
    )

    assert response["success"] is True
    execute_mock.assert_awaited_once()
    kwargs = execute_mock.await_args.kwargs
    assert kwargs["capability_key"] == "create_growth_lead"
    assert kwargs["args"]["lead"]["name"] == "Ilai Szpiezak"
