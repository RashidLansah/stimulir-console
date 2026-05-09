import pytest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from app.api.v1 import growth
from app.models.growth import GrowthTaskStatus, GrowthTaskType
from app.services.growth_worker_executor import (
    COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS,
    CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS,
    GrowthWorkerExecutor,
    RUNNING_TIMEOUT_SECONDS,
)


def _scoped_user():
    return {"id": "test", "business_profile_id": "11111111-1111-1111-1111-111111111111"}


def test_growth_worker_runtime_card_promotes_completed_content_chain_to_artifact_card():
    task_id = uuid4()
    artifact_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.ARTIFACT_GENERATION.value,
        platform="multi_platform",
        prompt_name="content_skill_graph_chain",
        config={
            "skill_id": "growth.content_chain.v1",
            "topic": "Adaptive intelligence is anti scaling law",
            "platforms": ["x", "linkedin", "newsletter"],
        },
        result={
            "artifact_id": str(artifact_id),
            "summary": "Three platform-native drafts are ready.",
        },
        artifact_id=artifact_id,
        signals_captured=0,
        attempt_count=1,
        max_attempts=2,
        last_error=None,
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        name="Adaptive intelligence - Content Chain",
        artifact_type="content_chain",
        content={
            "skill_id": "growth.content_chain.v1",
            "topic": "Adaptive intelligence is anti scaling law",
            "summary": "Three platform-native drafts are ready.",
            "platforms": ["x", "linkedin", "newsletter"],
            "markdown_artifact": {
                "identifier": f"growth-content-chain-{artifact_id}",
                "title": "Adaptive intelligence - Content Chain",
                "type": "text/markdown",
                "content": "# stale broken markdown\n",
            },
            "platform_outputs": [
                {
                    "platform": "x",
                    "title": "Scaling is not the whole game",
                    "format": "thread",
                    "body": "```\ninner block\n```",
                },
                {"platform": "linkedin", "title": "The end of compute-only thinking", "format": "post"},
                {"platform": "newsletter", "title": "Why adaptability beats scale", "format": "newsletter"},
            ],
        },
    )

    card = growth._growth_worker_runtime_card(task, artifact=artifact)

    assert card["type"] == "growth_content_chain"
    assert card["status"] == "complete"
    assert card["payload"]["artifactId"] == str(artifact_id)
    assert card["payload"]["artifactType"] == "content_chain"
    assert card["payload"]["platforms"] == ["x", "linkedin", "newsletter"]
    assert card["payload"]["markdownArtifact"]["type"] == "text/markdown"
    assert card["payload"]["markdownArtifact"]["identifier"] == f"growth-content-chain-{artifact_id}"
    assert "Scaling is not the whole game" in card["payload"]["markdownArtifact"]["content"]
    assert "stale broken markdown" not in card["payload"]["markdownArtifact"]["content"]
    assert "````\n```\ninner block\n```\n````" in card["payload"]["markdownArtifact"]["content"]
    assert card["sections"][1]["items"][2]["label"] == "Newsletter"


def test_growth_worker_runtime_card_promotes_completed_company_research_to_artifact_card():
    task_id = uuid4()
    artifact_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.COMPANY_RESEARCH.value,
        platform="signal",
        prompt_name="growth_research",
        config={
            "skill_id": "research_company",
            "query": "AI finance operations companies",
        },
        result={
            "artifact_id": str(artifact_id),
            "row_count": 1,
            "summary": "Researched 1 company.",
        },
        artifact_id=artifact_id,
        signals_captured=0,
        attempt_count=1,
        max_attempts=2,
        last_error=None,
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        name="AI finance operations companies - Research",
        artifact_type="research_company",
        content={
            "skill_id": "research_company",
            "query": "AI finance operations companies",
            "summary": "Researched 1 company.",
            "row_count": 1,
            "companies": [
                {
                    "company_name": "Acme AI",
                    "website": "https://acme.example",
                    "product_description": "AI workflow automation for finance teams",
                    "industry": "B2B SaaS",
                    "target_audience": "Finance operators",
                    "key_features": ["Month-end close", "Workflow routing"],
                    "icp_fit_score": 88,
                    "icp_fit_reasoning": "Strong finance workflow match.",
                }
            ],
        },
    )

    card = growth._growth_worker_runtime_card(task, artifact=artifact)

    assert card["type"] == "growth_research"
    assert card["status"] == "complete"
    assert card["subtitle"] == "Signal · Research"
    assert card["payload"]["artifactId"] == str(artifact_id)
    assert card["payload"]["artifactType"] == "research_company"
    assert card["payload"]["rowCount"] == 1
    assert card["payload"]["gridArtifact"]["type"] == "application/vnd.stimulir.grid+json"
    assert card["payload"]["gridArtifact"]["identifier"] == f"growth-company-research-grid-{task_id}"
    assert card["payload"]["artifactPayload"]["type"] == "text/html"
    assert card["payload"]["artifactPayload"]["identifier"] == f"growth-company-research-html-{task_id}"
    assert card["payload"]["topCompanies"][0]["companyName"] == "Acme AI"


def test_growth_worker_runtime_card_exposes_pending_company_research_artifacts():
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        status=GrowthTaskStatus.RUNNING.value,
        task_type=GrowthTaskType.COMPANY_RESEARCH.value,
        platform="signal",
        prompt_name="growth_research",
        config={
            "skill_id": "research_company",
            "query": "AI finance operations companies",
            "artifact_name": "AI Finance Research",
        },
        result={
            "progress": {
                "phase": "researching",
                "status_text": "Researching target companies",
                "result_count": 3,
                "total_count": 50,
            }
        },
        artifact_id=None,
        signals_captured=0,
        attempt_count=1,
        max_attempts=2,
        last_error=None,
    )

    card = growth._growth_worker_runtime_card(task)

    assert card["type"] == "worker_dispatch_progress"
    assert card["status"] == "in_progress"
    assert card["payload"]["workerType"] == "Research"
    assert card["payload"]["gridArtifact"] == {
        "id": f"growth-company-research-grid-{task_id}",
        "identifier": f"growth-company-research-grid-{task_id}",
        "title": "AI Finance Research - Grid",
        "type": "application/vnd.stimulir.grid+json",
        "content": "",
    }
    assert card["payload"]["artifactPayload"] == {
        "id": f"growth-company-research-html-{task_id}",
        "identifier": f"growth-company-research-html-{task_id}",
        "title": "AI Finance Research",
        "type": "text/html",
        "content": "",
    }
    summary_items = card["sections"][0]["items"]
    assert {"label": "Grid", "value": "Queued"} in summary_items
    assert {"label": "HTML report", "value": "Queued"} in summary_items


def test_growth_tool_intent_skill_stays_on_skill_lane_for_platform_content_request():
    prompt = (
        "Take the content engine for a spin on Adaptive Intelligence. Generate a content chain "
        "for X, LinkedIn, Substack, YouTube, Instagram, TikTok, Threads, and Facebook."
    )

    assert growth._growth_requires_advanced_analysis_runtime(
        prompt,
        {
            "_active_skill": {
                "skill_id": "growth_content_chain",
                "skill_name": "Growth Content Chain",
                "output_format": "tool_intents",
            }
        },
    ) is False


def test_growth_tool_intent_skill_can_still_use_runtime_for_explicit_python_request():
    assert growth._growth_requires_advanced_analysis_runtime(
        "Use Python and pandas to analyze this CSV dataset before drafting the growth recommendation.",
        {
            "_active_skill": {
                "skill_id": "growth_reporting",
                "skill_name": "Growth Reporting",
                "output_format": "tool_intents",
            }
        },
    ) is True


def test_content_chain_worker_progress_card_omits_radar_lookback_fields():
    task = SimpleNamespace(
        id=uuid4(),
        status=GrowthTaskStatus.RUNNING.value,
        task_type=GrowthTaskType.ARTIFACT_GENERATION.value,
        platform="multi_platform",
        config={
            "skill_id": "growth.content_chain.v1",
            "topic": "Adaptive intelligence is anti scaling law",
            "platforms": ["x", "linkedin", "newsletter"],
        },
        result={
            "progress": {
                "phase": "generating_content",
                "status_text": "Generated 1/3 platform draft(s)",
                "platform_count": 3,
                "completed_platforms": ["x"],
                "completed_platform_count": 1,
                "current_platform": "x",
            }
        },
        signals_captured=0,
        attempt_count=1,
        max_attempts=2,
        last_error=None,
    )

    card = growth._growth_worker_runtime_card(task)

    assert card["payload"]["workerType"] == "Content Skill Graph"
    assert card["payload"]["lookbackLabel"] == ""
    assert card["payload"]["resultCount"] == 0
    assert card["payload"]["platformCount"] == 3
    assert card["payload"]["completedPlatformCount"] == 1
    assert card["payload"]["completedPlatforms"] == ["x"]
    assert card["payload"]["currentPlatform"] == "x"
    assert {"label": "Platforms requested", "value": "3"} in card["sections"][0]["items"]
    assert {"label": "Platforms completed", "value": "1 / 3"} in card["sections"][0]["items"]
    assert {"label": "Current platform", "value": "X"} in card["sections"][0]["items"]
    assert not any(item["label"] == "Lookback" for item in card["sections"][0]["items"])


def test_content_chain_worker_uses_longer_task_timeout():
    task = SimpleNamespace(
        task_type=GrowthTaskType.ARTIFACT_GENERATION.value,
        config={"skill_id": "growth.content_chain.v1"},
    )

    assert GrowthWorkerExecutor._task_running_timeout_seconds(task) == CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS
    assert CONTENT_CHAIN_RUNNING_TIMEOUT_SECONDS > RUNNING_TIMEOUT_SECONDS


def test_company_research_worker_uses_longer_task_timeout():
    task = SimpleNamespace(
        task_type=GrowthTaskType.COMPANY_RESEARCH.value,
        config={"skill_id": "research_company"},
    )

    assert GrowthWorkerExecutor._task_running_timeout_seconds(task) == COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS
    assert COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS > RUNNING_TIMEOUT_SECONDS


@pytest.mark.asyncio
async def test_stale_company_research_task_is_marked_failed_on_card_poll():
    now = datetime.utcnow()
    task = SimpleNamespace(
        id=uuid4(),
        task_type=GrowthTaskType.COMPANY_RESEARCH.value,
        config={"skill_id": "research_company"},
        status=GrowthTaskStatus.RUNNING.value,
        started_at=now - timedelta(seconds=COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS + 1),
        leased_at=now - timedelta(seconds=COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS + 1),
        updated_at=now - timedelta(seconds=COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS + 1),
        created_at=now - timedelta(seconds=COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS + 2),
        completed_at=None,
        last_error=None,
        lease_id=uuid4(),
        leased_by="growth-worker-test",
        lease_expires_at=now - timedelta(seconds=1),
    )
    db = AsyncMock()

    changed = await growth._mark_stale_growth_worker_task_if_needed(db, task, now=now)

    assert changed is True
    assert task.status == GrowthTaskStatus.FAILED.value
    assert task.completed_at == now
    assert task.lease_id is None
    assert task.leased_by is None
    assert task.lease_expires_at is None
    assert task.last_error == f"Task timed out after {COMPANY_RESEARCH_RUNNING_TIMEOUT_SECONDS}s in RUNNING state"
    db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_complete_task_links_generated_artifact_from_result():
    artifact_id = uuid4()
    task = SimpleNamespace(
        id=uuid4(),
        status=GrowthTaskStatus.RUNNING.value,
        result={},
        artifact_id=None,
        signals_captured=0,
        lease_id=uuid4(),
        leased_by="growth-worker-test",
        lease_expires_at=None,
        config={},
        task_type=GrowthTaskType.ARTIFACT_GENERATION.value,
        platform="multi_platform",
        prompt_name="content_skill_graph_chain",
        topic_id=None,
        lead_id=None,
        signal_id=None,
        experiment_id=None,
    )

    class _FakeDb:
        async def refresh(self, refreshed_task):
            refreshed_task.artifact_id = None

        async def commit(self):
            pass

    await GrowthWorkerExecutor()._complete_task(
        _FakeDb(),
        task,
        {"success": True, "artifact_id": str(artifact_id)},
    )

    assert task.status == GrowthTaskStatus.COMPLETED.value
    assert task.artifact_id == artifact_id
    assert task.result["artifact_id"] == str(artifact_id)


@pytest.mark.asyncio
async def test_growth_worker_activity_reports_has_activity(monkeypatch):
    async def _fake_queue_stats(_business_profile_id):
        return {
            "by_status": {"pending": 3, "leased": 2, "running": 1},
            "pending_by_type": {"radar_scan": 3},
            "total_pending": 3,
            "total_running": 3,
        }

    def _fake_worker_status():
        return {
            "running": True,
            "heartbeat": "2026-02-20T11:00:00",
            "last_error": None,
            "tasks_processed": 10,
            "tasks_failed": 1,
            "max_parallel": 10,
            "lease_batch_size": 10,
            "lease_duration_seconds": 600,
        }

    monkeypatch.setattr("app.services.growth_worker_executor.get_task_queue_stats", _fake_queue_stats)
    monkeypatch.setattr("app.services.growth_worker_executor.get_worker_status", _fake_worker_status)

    result = await growth.get_growth_worker_activity(current_user=_scoped_user())

    assert result["success"] is True
    assert result["has_activity"] is True
    assert result["tasks_pending"] == 3
    assert result["tasks_running"] == 3
    assert result["currently_executing"] is True
    assert result["queued_tasks"] == {"radar_scan": 3}


@pytest.mark.asyncio
async def test_growth_worker_activity_reports_idle(monkeypatch):
    async def _fake_queue_stats(_business_profile_id):
        return {
            "by_status": {},
            "pending_by_type": {},
            "total_pending": 0,
            "total_running": 0,
        }

    def _fake_worker_status():
        return {
            "running": False,
            "heartbeat": None,
            "last_error": None,
            "tasks_processed": 0,
            "tasks_failed": 0,
            "max_parallel": 10,
            "lease_batch_size": 10,
            "lease_duration_seconds": 600,
        }

    monkeypatch.setattr("app.services.growth_worker_executor.get_task_queue_stats", _fake_queue_stats)
    monkeypatch.setattr("app.services.growth_worker_executor.get_worker_status", _fake_worker_status)

    result = await growth.get_growth_worker_activity(current_user=_scoped_user())

    assert result["success"] is True
    assert result["has_activity"] is False
    assert result["tasks_pending"] == 0
    assert result["tasks_running"] == 0
    assert result["currently_executing"] is False


@pytest.mark.asyncio
async def test_queue_platform_search_request_creates_durable_worker_task(monkeypatch):
    created = {"task_id": "task-123", "platform": "reddit", "keywords": ["close process"]}

    monkeypatch.setattr(
        "app.services.growth_worker_executor.create_adhoc_radar_search_task",
        AsyncMock(return_value=created),
    )
    monkeypatch.setattr(
        "app.services.growth_worker_executor.start_growth_worker",
        AsyncMock(return_value=None),
    )

    result = await growth.queue_platform_search_request(
        request=growth.PlatformSearchRequest(
            platform="reddit",
            keywords=["close process"],
            subreddits=["accounting"],
        ),
        business_profile_id=growth.UUID("11111111-1111-1111-1111-111111111111"),
    )

    assert result["success"] is True
    assert result["task_count"] == 1
    assert result["task_ids"] == ["task-123"]
    assert result["worker_started"] is True


@pytest.mark.asyncio
async def test_execute_platform_search_request_supplies_reddit_lookback_prompt_variables(monkeypatch):
    """Reddit search now uses the JSON API path first.

    The browser-use prompt loader is only hit as a fallback when the JSON API
    returns zero results. This test verifies the primary JSON API path succeeds
    and falls back to browser-use with correct prompt variables when it doesn't.
    """
    json_api_calls = []

    async def _mock_json_search(subreddit, keyword, **kwargs):
        json_api_calls.append((subreddit, keyword, kwargs))
        return [
            {
                "source": "reddit",
                "source_id": "test123",
                "source_url": "https://old.reddit.com/r/accounting/comments/test123/post/",
                "title": "Test post",
                "content": "test",
                "author": "tester",
                "score": 10,
                "num_comments": 2,
                "posted_ago": "2h ago",
                "comments": [],
                "captured_at": None,
                "pain_points": [],
                "buying_triggers": [],
                "sentiment": None,
                "urgency_score": None,
            },
        ]

    monkeypatch.setattr(
        "app.services.reddit_json_search.reddit_multi_source_search",
        _mock_json_search,
    )
    # Mock Exa to return empty (best-effort, not required)
    monkeypatch.setattr(
        "app.services.exa_search.search_exa",
        AsyncMock(return_value=[]),
    )
    # Mock reddit_graph to skip expansion
    monkeypatch.setattr(
        "app.services.reddit_graph.get_reddit_graph",
        AsyncMock(side_effect=Exception("graph not loaded")),
    )

    loader_calls = []

    class _Loader:
        def get_prompt(self, platform, template, **kwargs):
            loader_calls.append((platform, template, kwargs))
            return SimpleNamespace(name="Reddit Search", prompt="search reddit")

    monkeypatch.setattr("app.services.growth_prompt_loader.get_prompt_loader", lambda: _Loader())
    monkeypatch.setattr(
        "app.services.growth_worker.execute_growth_browser_task",
        AsyncMock(return_value={"ok": True}),
    )
    monkeypatch.setattr("app.services.growth_worker.parse_browser_result", lambda _result: {"signals": []})

    class _Session:
        def add(self, _value):
            return None

        async def execute(self, _stmt):
            return SimpleNamespace(scalar_one_or_none=lambda: None)

        commit = AsyncMock(return_value=None)

    result = await growth.execute_platform_search_request(
        request=growth.PlatformSearchRequest(
            platform="reddit",
            keywords=["month end close"],
            subreddits=["accounting"],
            lookback_window="7d",
        ),
        business_profile_id=growth.UUID("11111111-1111-1111-1111-111111111111"),
        db=_Session(),
    )

    assert result["success"] is True
    # JSON API was called (primary path)
    assert len(json_api_calls) >= 1
    assert json_api_calls[0][0] == "accounting"
    assert json_api_calls[0][1] == "month end close"
    # Browser-use prompt loader was NOT called (JSON API returned results)
    assert loader_calls == []


@pytest.mark.asyncio
async def test_execute_platform_search_request_supplies_linkedin_lookback_prompt_variables(monkeypatch):
    loader_calls = []

    class _Loader:
        def get_prompt(self, platform, template, **kwargs):
            loader_calls.append((platform, template, kwargs))
            return SimpleNamespace(name="LinkedIn Search", prompt="search linkedin")

    monkeypatch.setattr("app.services.growth_prompt_loader.get_prompt_loader", lambda: _Loader())
    monkeypatch.setattr(
        "app.services.growth_worker.execute_growth_browser_task",
        AsyncMock(return_value={"ok": True}),
    )
    monkeypatch.setattr("app.services.growth_worker.parse_browser_result", lambda _result: {"signals": []})

    class _Session:
        def add(self, _value):
            return None

        commit = AsyncMock(return_value=None)

    result = await growth.execute_platform_search_request(
        request=growth.PlatformSearchRequest(
            platform="linkedin",
            keywords=["erp pain"],
            lookback_window="3d",
        ),
        business_profile_id=growth.UUID("11111111-1111-1111-1111-111111111111"),
        db=_Session(),
    )

    assert result["success"] is True
    assert loader_calls == [
        (
            "linkedin",
            "signal_search",
            {
                "keyword": "erp pain",
                "lookback_label": "last 3 days",
            },
        )
    ]


def test_growth_worker_runtime_card_reports_queued_phase():
    task = SimpleNamespace(
        id=growth.UUID("11111111-1111-1111-1111-111111111111"),
        status=GrowthTaskStatus.PENDING.value,
        task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
        platform="reddit",
        config={"keywords": ["month end close"], "lookback_window": "7d"},
        result={},
        signals_captured=0,
        attempt_count=0,
        max_attempts=3,
        last_error=None,
    )

    card = growth._growth_worker_runtime_card(task)

    assert card["type"] == "worker_dispatch_progress"
    assert card["status"] == "active"
    assert card["payload"]["phase"] == "queued"


def test_growth_worker_runtime_card_promotes_completed_radar_to_results_card():
    task = SimpleNamespace(
        id=growth.UUID("22222222-2222-2222-2222-222222222222"),
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
        platform="reddit",
        config={"keywords": ["erp pain"], "lookback_window": "7d"},
        result={"signal_ids": ["sig-1", "sig-2"]},
        signals_captured=2,
        attempt_count=1,
        max_attempts=3,
        last_error=None,
    )

    signal = SimpleNamespace(
        id=growth.UUID("44444444-4444-4444-4444-444444444444"),
        title="Controllers are still reconciling three systems by hand",
        summary=None,
        source="reddit",
        source_url="https://reddit.com/r/accounting/example",
        author="financeops42",
        author_company="Acme Corp",
        author_title="Controller",
        urgency_score=0.81,
        posted_ago="2h ago",
        stage="signal",
        pain_points=["manual reconciliation", "erp mismatch"],
        created_at="2026-04-06T01:00:00",
    )

    card = growth._growth_worker_runtime_card(task, signal_models=[signal])

    assert card["type"] == "growth_radar_results"
    assert card["status"] == "complete"
    assert card["payload"]["signalCount"] == 2
    assert len(card["payload"]["signalHighlights"]) == 1
    assert card["payload"]["gridArtifact"]["type"] == "application/vnd.stimulir.grid+json"
    assert "Controllers are still reconciling" in card["payload"]["gridArtifact"]["content"]
    assert "Top signals" in [section["title"] for section in card["sections"]]


def test_growth_worker_runtime_card_reports_empty_completed_radar_search():
    task = SimpleNamespace(
        id=growth.UUID("33333333-3333-3333-3333-333333333333"),
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
        platform="reddit",
        config={"keywords": ["erp pain"], "lookback_window": "7d"},
        result={"signal_ids": []},
        signals_captured=0,
        attempt_count=1,
        max_attempts=3,
        last_error=None,
    )

    card = growth._growth_worker_runtime_card(task, signal_models=[])

    assert card["type"] == "growth_radar_results"
    assert card["status"] == "complete"
    assert card["title"] == "No signals found"
    assert card["payload"]["signalCount"] == 0
    assert card["payload"]["gridArtifact"] is None
    summary_items = card["sections"][0]["items"]
    assert {"label": "Outcome", "value": "No qualifying signals found"} in summary_items
    assert "No qualifying signals were found" in card["description"]


@pytest.mark.asyncio
async def test_get_growth_worker_task_card_allows_business_scoped_user(monkeypatch):
    task = SimpleNamespace(
        id=UUID("55555555-5555-5555-5555-555555555555"),
        business_profile_id=UUID("11111111-1111-1111-1111-111111111111"),
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
        platform="reddit",
        config={"keywords": ["erp pain"], "lookback_window": "7d"},
        result={"signal_ids": []},
        signals_captured=0,
        attempt_count=1,
        max_attempts=3,
        last_error=None,
        experiment_id=None,
    )

    class _Result:
        def __init__(self, value):
            self._value = value

        def scalar_one_or_none(self):
            return self._value

    class _DB:
        async def execute(self, _query):
            return _Result(task)

    async def _fake_scope(**_kwargs):
        return SimpleNamespace(business_profile_id=UUID("11111111-1111-1111-1111-111111111111"))

    monkeypatch.setattr(growth, "resolve_authorized_business_scope", _fake_scope)

    response = await growth.get_growth_worker_task_card(
        task_id=task.id,
        request=SimpleNamespace(),
        x_business_profile_id=str(task.business_profile_id),
        db=_DB(),
        current_user={"id": "user-1"},
    )

    assert response.success is True
    assert response.task_id == str(task.id)
    assert response.card["type"] == "growth_radar_results"


def test_growth_worker_runtime_card_uses_partial_result_phase_from_progress_payload():
    task = SimpleNamespace(
        id=growth.UUID("33333333-3333-3333-3333-333333333333"),
        status=GrowthTaskStatus.RUNNING.value,
        task_type=GrowthTaskType.ADHOC_RADAR_SEARCH.value,
        platform="reddit",
        config={"keywords": ["month end close"], "lookback_window": "7d"},
        result={
            "progress": {
                "phase": "partial_result",
                "status_text": 'Finished r/accounting sweep for "month end close"',
                "result_count": 4,
                "stored_count": 0,
            }
        },
        signals_captured=0,
        attempt_count=1,
        max_attempts=3,
        last_error=None,
    )

    card = growth._growth_worker_runtime_card(task)

    assert card["type"] == "worker_dispatch_progress"
    assert card["status"] == "in_progress"
    assert card["payload"]["phase"] == "partial_result"
    assert card["payload"]["resultCount"] == 4
    assert card["description"] == 'Finished r/accounting sweep for "month end close"'


def test_growth_worker_runtime_card_promotes_completed_experiment_to_summary_card():
    task = SimpleNamespace(
        id=growth.UUID("55555555-5555-5555-5555-555555555555"),
        status=GrowthTaskStatus.COMPLETED.value,
        task_type=GrowthTaskType.EXPERIMENT_RUN.value,
        experiment_id=growth.UUID("66666666-6666-6666-6666-666666666666"),
        platform=None,
        config={},
        result={
            "result": {
                "aggregate": {
                    "conversion_score": 6.7,
                    "open_rate": 0.31,
                    "click_rate": 0.14,
                    "reply_rate": 0.07,
                },
                "by_platform": {
                    "linkedin": {"conversion_score": 7.1},
                    "reddit": {"conversion_score": 5.9},
                },
                "by_region": {"uk": {"conversion_score": 6.8}},
                "by_persona_type": {"cfo": {"avg_score": 7.2}},
                "insights": ["LinkedIn outperformed Reddit for CFO personas."],
            }
        },
        signals_captured=0,
        attempt_count=1,
        max_attempts=3,
        last_error=None,
    )
    experiment = SimpleNamespace(
        id=task.experiment_id,
        name="Close automation experiment",
        hypothesis="Controllers respond better to close-automation language than ERP replacement framing.",
    )

    card = growth._growth_worker_runtime_card(task, experiment=experiment)

    assert card["type"] == "growth_experiment_summary"
    assert card["status"] == "complete"
    assert card["payload"]["experimentName"] == "Close automation experiment"
    assert card["payload"]["topPlatform"] == "Linkedin"
    assert "Top insights" in [section["title"] for section in card["sections"]]
