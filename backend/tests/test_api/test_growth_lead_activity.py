from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.v1 import growth
from app.models.growth import GrowthLead


class _ScalarOneResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


def _scoped_user(**overrides):
    base = {"id": "u", "business_profile_id": str(uuid4())}
    base.update(overrides)
    return base



def _build_stub_lead(**overrides):
    now = datetime.utcnow()
    base = {
        "id": uuid4(),
        "email": "lead@example.com",
        "name": "Lead",
        "linkedin_url": None,
        "twitter_handle": None,
        "company_name": "Acme",
        "company_domain": "acme.com",
        "job_title": "CFO",
        "icp_id": None,
        "icp_score": 0.0,
        "icp_match_reasons": [],
        "enrichment_data": {},
        "enrichment_status": "pending",
        "stage": "qualified",
        "assigned_to": [],
        "last_contacted_at": None,
        "next_action": None,
        "next_action_at": None,
        "activity_log": [],
        "notes": None,
        "tags": [],
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_lead_response_sorts_activity_and_sets_last_activity_at():
    older = (datetime.utcnow() - timedelta(hours=2)).isoformat()
    newer = datetime.utcnow().isoformat()
    lead = _build_stub_lead(
        activity_log=[
            {"action": "lead_updated", "timestamp": older},
            {"event": "lead_created", "timestamp": newer},
        ]
    )

    payload = growth.build_lead_response(lead)

    assert payload["activity_log"][0]["timestamp"] == newer
    assert payload["activity_log"][0]["action"] == "lead_created"
    assert payload["last_activity_at"] == newer


@pytest.mark.asyncio
async def test_create_artifact_without_lead_does_not_raise(mock_db_session):
    artifact = growth.ArtifactCreate(
        name="Manual artifact",
        artifact_type="cold_email",
        content={"subject": "Hi"},
    )

    result = await growth.create_artifact(
        artifact=artifact,
        db=mock_db_session,
        current_user=_scoped_user(email="owner@example.com"),
    )

    assert result["name"] == "Manual artifact"
    assert result["artifact_type"] == "cold_email"
    assert mock_db_session.commit.await_count == 1


@pytest.mark.asyncio
async def test_generate_artifact_for_lead_appends_activity_log(monkeypatch, mock_db_session):
    lead_id = uuid4()
    lead = GrowthLead(id=lead_id, name="Neil", company_name="Acme", job_title="CFO")
    lead.activity_log = []
    mock_db_session.execute.return_value = _ScalarOneResult(lead)

    async def _fake_generate_artifact_content(playbook, artifact_type, generation_context, lead_context_snapshot):
        assert artifact_type == "discovery_call"
        return {"script": "Discovery call content"}

    monkeypatch.setattr("app.services.growth_worker.generate_artifact_content", _fake_generate_artifact_content)

    request = growth.ArtifactGenerateRequest(
        lead_id=lead_id,
        artifact_type="discovery_call",
    )

    result = await growth.generate_artifact(
        request=request,
        db=mock_db_session,
        current_user=_scoped_user(email="owner@example.com"),
    )

    assert result["lead_name"] == "Neil"
    assert mock_db_session.commit.await_count == 2
    assert isinstance(lead.activity_log, list)
    assert lead.activity_log[-1]["action"] == "artifact_generated"
    assert lead.activity_log[-1]["details"]["artifact_type"] == "discovery_call"
