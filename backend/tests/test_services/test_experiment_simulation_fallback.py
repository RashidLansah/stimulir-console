import random
from uuid import uuid4

import pytest

from app.models.growth import GrowthArtifact, GrowthExperiment, GrowthPersona, NetworkRegion
from app.services.experiment_simulation import ExperimentSimulator


@pytest.mark.asyncio
async def test_fallback_simulation_returns_extended_results_payload():
    random.seed(7)

    playbook_id = uuid4()
    experiment = GrowthExperiment(
        id=uuid4(),
        name="Fallback payload test",
        config={
            "num_personas": 12,
            "rounds": 3,
            "platforms": ["linkedin", "reddit"],
            "regions": [NetworkRegion.US_WEST.value],
            "society_node_count": 40,
        },
    )

    artifacts = [
        GrowthArtifact(
            id=uuid4(),
            name="Pain-point DM",
            artifact_type="cold_dm",
            playbook_id=playbook_id,
            content={"message": "Manual close takes too long and audit stress is high."},
        )
    ]

    personas = [
        GrowthPersona(
            id=uuid4(),
            name="Mid-market CFO",
            persona_type="cfo",
            region=NetworkRegion.US_WEST.value,
            pain_points=["Month-end close takes 10+ days", "Audit readiness is stressful"],
            objections=["We are too busy to implement right now", "How does this integrate with our banking APIs?"],
            preferred_platforms=["linkedin"],
            platform_activity_levels={"linkedin": 0.9, "reddit": 0.2},
            communication_style="formal",
            engagement_probability=0.6,
            skepticism_level=0.4,
        )
    ]

    simulator = ExperimentSimulator()
    results = await simulator.run(experiment, artifacts, personas)

    assert results["raw_reactions"]
    assert results["interview_responses"]

    artifact_scores = results["artifact_scores"]
    assert str(artifacts[0].id) in artifact_scores
    assert artifact_scores[str(artifacts[0].id)]["artifact_name"] == "Pain-point DM"
    assert 0 <= artifact_scores[str(artifacts[0].id)]["score"] <= 100

    playbook_scores = results["playbook_scores"]
    assert str(playbook_id) in playbook_scores
    assert playbook_scores[str(playbook_id)]["count"] == 1

    society_snapshot = results["society_snapshot"]
    assert society_snapshot
    assert len(society_snapshot.get("nodes", [])) == 40

    by_region = results["by_region"]
    assert by_region[NetworkRegion.US_WEST.value]["count"] > 0

    by_persona = results["by_persona_type"]
    assert by_persona["cfo"]["count"] > 0
