from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.v1 import growth
from app.models.growth import ExperimentStatus, GrowthExperiment


def _scoped_user(**overrides):
    base = {"id": "u", "business_profile_id": str(uuid4())}
    base.update(overrides)
    return base


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _ScalarsResult:
    def __init__(self, values):
        self._values = values

    def scalars(self):
        return self

    def all(self):
        return self._values


@pytest.mark.asyncio
async def test_list_experiments_returns_db_rows(mock_db_session):
    exp_a = GrowthExperiment(id=uuid4(), name="A")
    exp_b = GrowthExperiment(id=uuid4(), name="B")
    mock_db_session.execute.return_value = _ScalarsResult([exp_a, exp_b])

    result = await growth.list_experiments(db=mock_db_session, current_user=_scoped_user())

    assert result == [exp_a, exp_b]


@pytest.mark.asyncio
async def test_create_experiment_serializes_uuid_lists_for_jsonb(mock_db_session):
    artifact_id = uuid4()
    persona_id = uuid4()
    request = growth.ExperimentCreate(
        name="Pain-point test",
        hypothesis="Pain-point copy improves response",
        artifact_ids=[artifact_id],
        persona_ids=[persona_id],
    )

    result = await growth.create_experiment(
        experiment=request,
        db=mock_db_session,
        current_user=_scoped_user(email="owner@example.com"),
    )

    created = mock_db_session.add.call_args[0][0]
    assert created.created_by == "owner@example.com"
    assert created.artifact_ids == [str(artifact_id)]
    assert created.persona_ids == [str(persona_id)]
    assert result is created
    mock_db_session.commit.assert_awaited_once()
    mock_db_session.refresh.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_experiment_serializes_uuid_lists_and_resets_run_state(mock_db_session):
    experiment_id = uuid4()
    existing = GrowthExperiment(
        id=experiment_id,
        name="Old name",
        status=ExperimentStatus.FAILED.value,
        progress=42.0,
        results={"old": True},
        raw_results={"trace": "x"},
        artifact_ids=[],
        persona_ids=[],
        config={},
    )
    mock_db_session.execute.return_value = _ScalarOneResult(existing)

    artifact_id = uuid4()
    persona_id = uuid4()
    update = growth.ExperimentUpdate(
        name="Updated name",
        artifact_ids=[artifact_id],
        persona_ids=[persona_id],
        config={"rounds": 7},
    )

    result = await growth.update_experiment(
        experiment_id=experiment_id,
        experiment=update,
        db=mock_db_session,
        current_user=_scoped_user(),
    )

    assert result is existing
    assert existing.name == "Updated name"
    assert existing.artifact_ids == [str(artifact_id)]
    assert existing.persona_ids == [str(persona_id)]
    assert existing.status == ExperimentStatus.DRAFT.value
    assert existing.progress == 0.0
    assert existing.results == {}
    assert existing.raw_results == {}
    mock_db_session.commit.assert_awaited_once()
    mock_db_session.refresh.assert_awaited_once_with(existing)


@pytest.mark.asyncio
async def test_update_experiment_rejects_running_experiments(mock_db_session):
    running = GrowthExperiment(id=uuid4(), name="Run", status=ExperimentStatus.RUNNING.value)
    mock_db_session.execute.return_value = _ScalarOneResult(running)

    with pytest.raises(HTTPException) as exc:
        await growth.update_experiment(
            experiment_id=running.id,
            experiment=growth.ExperimentUpdate(name="Nope"),
            db=mock_db_session,
            current_user=_scoped_user(),
        )

    assert exc.value.status_code == 400
    assert "running" in str(exc.value.detail).lower()


@pytest.mark.asyncio
async def test_run_experiment_queues_worker_task(monkeypatch, mock_db_session):
    experiment_id = uuid4()
    business_profile_id = uuid4()
    draft = GrowthExperiment(id=experiment_id, name="Run me", status=ExperimentStatus.DRAFT.value, progress=10.0)
    mock_db_session.execute.return_value = _ScalarOneResult(draft)
    task_id = uuid4()

    async def _fake_create_experiment_task(experiment_id, priority=0, business_profile_id=None):
        assert priority == 0
        assert business_profile_id is not None
        return task_id

    async def _fake_start_growth_worker():
        return None

    monkeypatch.setattr("app.services.growth_worker_executor.create_experiment_task", _fake_create_experiment_task)
    monkeypatch.setattr("app.services.growth_worker_executor.start_growth_worker", _fake_start_growth_worker)

    result = await growth.run_experiment(
        experiment_id=experiment_id,
        business_profile_id=business_profile_id,
        db=mock_db_session,
        current_user=_scoped_user(business_profile_id=str(business_profile_id)),
    )

    assert result["success"] is True
    assert result["task_id"] == str(task_id)
    assert draft.status == ExperimentStatus.RUNNING.value
    assert draft.progress == 0.0
    assert draft.started_at is not None
    mock_db_session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_experiment_results_returns_expected_payload(mock_db_session):
    experiment_id = uuid4()
    experiment = GrowthExperiment(
        id=experiment_id,
        name="Results",
        status=ExperimentStatus.COMPLETED.value,
        progress=100.0,
        results={"summary": "ok"},
        raw_results={"events": []},
    )
    mock_db_session.execute.return_value = _ScalarOneResult(experiment)

    result = await growth.get_experiment_results(
        experiment_id=experiment_id,
        db=mock_db_session,
        current_user=_scoped_user(),
    )

    assert result["status"] == ExperimentStatus.COMPLETED.value
    assert result["progress"] == 100.0
    assert result["results"] == {"summary": "ok"}
    assert result["raw_results"] == {"events": []}


@pytest.mark.asyncio
async def test_generate_society_profile_uses_personas_artifacts_signals_and_leads(monkeypatch, mock_db_session):
    persona = SimpleNamespace(id=uuid4(), name="Persona")
    artifact = SimpleNamespace(id=uuid4(), title="Artifact")
    signal = SimpleNamespace(id=uuid4(), title="Signal")
    lead = SimpleNamespace(id=uuid4(), name="Lead")

    mock_db_session.execute.side_effect = [
        _ScalarsResult([persona]),
        _ScalarsResult([artifact]),
        _ScalarsResult([signal]),
        _ScalarsResult([lead]),
    ]

    captured = {}

    async def _fake_generate_society_profile(**kwargs):
        captured.update(kwargs)
        return {
            "persona_distribution": {"cfo": 1.0},
            "platform_weights": {"linkedin": 1.0},
            "society_node_count": 120,
        }

    monkeypatch.setattr("app.services.society_generator.generate_society_profile", _fake_generate_society_profile)

    result = await growth.generate_society_profile(
        request=growth.SocietyGenerateRequest(
            name="Test Society",
            description="Desc",
            hypothesis="Hyp",
            artifact_ids=[artifact.id],
            persona_ids=[persona.id],
            platforms=["linkedin"],
            regions=["us_west"],
        ),
        db=mock_db_session,
        current_user=_scoped_user(),
    )

    assert result["society_node_count"] == 120
    assert captured["platforms"] == ["linkedin"]
    assert captured["regions"] == ["us_west"]
    assert captured["personas"] == [persona]
    assert captured["artifacts"] == [artifact]
    assert captured["signals"] == [signal]
    assert captured["leads"] == [lead]
