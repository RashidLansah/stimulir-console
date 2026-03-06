"""
OASIS-Style Experiment Simulation Service

Multi-agent simulation for testing GTM campaigns before launch.
Simulates personas across different platforms and regions to predict:
- Engagement rates
- Common objections
- Confusion points
- Sticky language
- Regional/platform variations
"""
import asyncio
import json
import logging
import random
from datetime import datetime
from typing import Dict, Any, List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_async_session
from app.models.growth import (
    GrowthExperiment,
    GrowthArtifact,
    GrowthPersona,
    ExperimentStatus,
    SocialPlatform,
    NetworkRegion,
    ArtifactType,
)
from app.services.experiment_personas import (
    ensure_default_personas,
    get_persona_system_prompt,
)

logger = logging.getLogger(__name__)


# =============================================================================
# PLATFORM & REGIONAL BEHAVIOR CONFIGS
# =============================================================================

PLATFORM_CONFIGS = {
    SocialPlatform.LINKEDIN.value: {
        "name": "LinkedIn",
        "message_types": ["connection_request", "inmail", "post_comment"],
        "character_limits": {"connection_request": 300, "inmail": 1900},
        "formality_preference": "high",
        "typical_response_time_hours": 48,
        "network_effect": 0.3,
        "engagement_modifiers": {
            "formal": 1.2,
            "casual": 0.9,
            "technical": 1.0,
        },
    },
    SocialPlatform.TWITTER_X.value: {
        "name": "Twitter/X",
        "message_types": ["tweet", "reply", "dm"],
        "character_limits": {"tweet": 280, "dm": 10000},
        "formality_preference": "low",
        "typical_response_time_hours": 2,
        "virality_factor": 0.15,
        "engagement_modifiers": {
            "formal": 0.8,
            "casual": 1.2,
            "technical": 1.1,
        },
    },
    SocialPlatform.REDDIT.value: {
        "name": "Reddit",
        "message_types": ["post", "comment", "dm"],
        "formality_preference": "medium",
        "typical_response_time_hours": 4,
        "community_skepticism": 0.7,
        "engagement_modifiers": {
            "formal": 0.7,
            "casual": 1.1,
            "technical": 1.3,
        },
    },
    SocialPlatform.INSTAGRAM.value: {
        "name": "Instagram",
        "message_types": ["story_mention", "dm", "post_comment"],
        "formality_preference": "low",
        "typical_response_time_hours": 6,
        "visual_dependency": 0.8,
        "engagement_modifiers": {
            "formal": 0.7,
            "casual": 1.2,
            "technical": 0.8,
        },
    },
    SocialPlatform.HACKERNEWS.value: {
        "name": "Hacker News",
        "message_types": ["post", "comment"],
        "formality_preference": "technical",
        "typical_response_time_hours": 1,
        "technical_depth_required": 0.9,
        "engagement_modifiers": {
            "formal": 0.9,
            "casual": 0.7,
            "technical": 1.4,
        },
    },
}

REGIONAL_CONFIGS = {
    NetworkRegion.US_WEST.value: {
        "name": "US West Coast",
        "timezone": "America/Los_Angeles",
        "peak_hours": [9, 10, 11, 14, 15],
        "language_style": "direct",
        "response_speed_modifier": 1.0,
        "budget_sensitivity": 0.7,
        "engagement_modifiers": {"direct": 1.1, "polite": 0.95},
    },
    NetworkRegion.US_EAST.value: {
        "name": "US East Coast",
        "timezone": "America/New_York",
        "peak_hours": [9, 10, 11, 14, 15],
        "language_style": "direct",
        "response_speed_modifier": 1.0,
        "budget_sensitivity": 0.75,
        "engagement_modifiers": {"direct": 1.1, "polite": 1.0},
    },
    NetworkRegion.UK.value: {
        "name": "United Kingdom",
        "timezone": "Europe/London",
        "peak_hours": [9, 10, 14, 15],
        "language_style": "polite_formal",
        "response_speed_modifier": 0.85,
        "budget_sensitivity": 0.8,
        "engagement_modifiers": {"direct": 0.85, "polite": 1.15},
    },
    NetworkRegion.EU_WEST.value: {
        "name": "Western Europe",
        "timezone": "Europe/Paris",
        "peak_hours": [9, 10, 11, 14, 15],
        "language_style": "formal",
        "response_speed_modifier": 0.9,
        "budget_sensitivity": 0.85,
        "engagement_modifiers": {"direct": 0.9, "polite": 1.1},
    },
    NetworkRegion.APAC.value: {
        "name": "Asia Pacific",
        "timezone": "Asia/Singapore",
        "peak_hours": [9, 10, 11, 14, 15, 16],
        "language_style": "formal_relationship_first",
        "response_speed_modifier": 0.7,
        "budget_sensitivity": 0.9,
        "engagement_modifiers": {"direct": 0.75, "polite": 1.2},
    },
}


# =============================================================================
# SIMULATION ENGINE
# =============================================================================

async def run_experiment_simulation(experiment_id: UUID, use_oasis: bool = True):
    """
    Main entry point for running an experiment simulation.
    Called as a background task.
    
    Args:
        experiment_id: The experiment to run
        use_oasis: If True, attempt to use OASIS for LLM-powered simulation.
                   Falls back to deterministic simulation if OASIS unavailable.
    """
    # Try OASIS first if requested
    if use_oasis:
        try:
            from app.services.oasis_integration import run_oasis_experiment, OASIS_AVAILABLE
            if OASIS_AVAILABLE:
                logger.info(f"Running OASIS-powered simulation for experiment {experiment_id}")
                return await run_oasis_experiment(experiment_id)
            else:
                logger.info("OASIS not available, falling back to deterministic simulation")
        except ImportError:
            logger.info("OASIS integration not found, using deterministic simulation")
    
    logger.info(f"Starting deterministic simulation for experiment {experiment_id}")
    
    async with get_async_session() as session:
        try:
            # Get experiment
            result = await session.execute(
                select(GrowthExperiment).where(GrowthExperiment.id == experiment_id)
            )
            experiment = result.scalar_one_or_none()
            
            if not experiment:
                logger.error(f"Experiment {experiment_id} not found")
                return
            
            # Get artifacts
            artifact_ids = experiment.artifact_ids or []
            artifacts = []
            for aid in artifact_ids:
                result = await session.execute(
                    select(GrowthArtifact).where(GrowthArtifact.id == aid)
                )
                artifact = result.scalar_one_or_none()
                if artifact:
                    artifacts.append(artifact)
            
            if not artifacts:
                logger.error("No artifacts found for experiment")
                experiment.status = ExperimentStatus.FAILED.value
                experiment.results = {"error": "No artifacts found"}
                await session.commit()
                return
            
            # Get personas (use defaults if none specified)
            persona_ids = experiment.persona_ids or []
            if persona_ids:
                personas = []
                for pid in persona_ids:
                    result = await session.execute(
                        select(GrowthPersona).where(GrowthPersona.id == pid)
                    )
                    persona = result.scalar_one_or_none()
                    if persona:
                        personas.append(persona)
            else:
                personas = await ensure_default_personas(
                    session,
                    business_profile_id=experiment.business_profile_id,
                )
            
            # Run simulation
            simulator = ExperimentSimulator()
            results = await simulator.run(experiment, artifacts, personas)
            
            # Update experiment with results
            experiment.results = results.get("aggregate", {})
            experiment.raw_results = results
            experiment.status = ExperimentStatus.COMPLETED.value
            experiment.progress = 100.0
            experiment.completed_at = datetime.utcnow()
            
            await session.commit()
            logger.info(f"Simulation completed for experiment {experiment_id}")
            
        except Exception as e:
            logger.error(f"Simulation failed: {e}")
            try:
                experiment.status = ExperimentStatus.FAILED.value
                experiment.results = {"error": str(e)}
                await session.commit()
            except:
                pass


class ExperimentSimulator:
    """
    OASIS-style multi-agent simulation engine.
    """
    
    def __init__(self):
        self.llm_service = None  # Would be injected in production
    
    async def run(
        self,
        experiment: GrowthExperiment,
        artifacts: List[GrowthArtifact],
        personas: List[GrowthPersona],
    ) -> Dict[str, Any]:
        """
        Run a full simulation experiment.
        """
        config = experiment.config or {}

        def _coerce_positive_int(value: Any, default: int) -> int:
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                return default
            return max(1, parsed)

        num_personas = _coerce_positive_int(config.get("num_personas"), 50)
        rounds = _coerce_positive_int(config.get("rounds"), 5)
        regions = [r for r in (config.get("regions") or ["us_west"]) if r]
        platforms = [p for p in (config.get("platforms") or ["linkedin"]) if p]
        if not regions:
            regions = ["us_west"]
        if not platforms:
            platforms = ["linkedin"]
        
        logger.info(f"Running simulation: {num_personas} personas, {rounds} rounds, "
                   f"{len(regions)} regions, {len(platforms)} platforms")
        
        results = {
            "rounds": [],
            "aggregate": {},
            "by_platform": {p: {} for p in platforms},
            "by_region": {r: {} for r in regions},
            "by_persona_type": {},
            "insights": [],
            "raw_reactions": [],
            "interview_responses": [],
            "artifact_scores": {},
            "playbook_scores": {},
            "society_snapshot": {},
            "lead_outcomes": [],
        }
        
        # Generate persona pool
        persona_pool = self._generate_persona_pool(personas, num_personas, config)
        
        # Run simulation rounds
        for round_num in range(rounds):
            logger.info(f"Running round {round_num + 1}/{rounds}")
            
            round_results = await self._run_round(
                round_num=round_num,
                artifacts=artifacts,
                persona_pool=persona_pool,
                platforms=platforms,
                regions=regions,
            )
            results["rounds"].append(round_results)
            
            # Update progress
            progress = ((round_num + 1) / rounds) * 100
            logger.info(f"Progress: {progress:.0f}%")
        
        # Aggregate results
        results["aggregate"] = self._aggregate_all(results["rounds"])
        results["by_platform"] = self._aggregate_by_platform(results["rounds"], platforms)
        results["by_region"] = self._aggregate_by_region(results["rounds"], regions)
        results["by_persona_type"] = self._aggregate_by_persona_type(results["rounds"])
        results["insights"] = self._generate_insights(results)
        results["raw_reactions"] = [
            reaction
            for round_result in results["rounds"]
            for reaction in round_result.get("reactions", [])
        ]
        results["interview_responses"] = self._build_interview_responses(results["raw_reactions"])
        results["artifact_scores"] = self._score_artifacts(results["raw_reactions"], artifacts)
        results["playbook_scores"] = self._score_playbooks(artifacts, results["artifact_scores"])

        try:
            from app.services.society_simulation import build_society_snapshot

            results["society_snapshot"] = build_society_snapshot(
                experiment=experiment,
                personas=personas,
                aggregate=results["aggregate"],
            )
        except Exception as exc:
            logger.warning("Failed to build fallback society snapshot: %s", exc)
        
        return results
    
    def _generate_persona_pool(
        self,
        base_personas: List[GrowthPersona],
        num_personas: int,
        config: Dict,
    ) -> List[Dict]:
        """Generate a pool of personas for simulation."""
        if not base_personas:
            raise ValueError("No personas available for simulation")

        pool = []
        distribution = config.get("persona_distribution", {})
        
        # If no distribution specified, distribute evenly
        if not distribution:
            per_type = num_personas // len(base_personas)
            for persona in base_personas:
                for i in range(per_type):
                    pool.append({
                        "base": persona,
                        "variation_id": i,
                        "system_prompt": get_persona_system_prompt(persona),
                    })
        else:
            # Use specified distribution
            for persona_type, weight in distribution.items():
                count = int(num_personas * weight)
                matching = [p for p in base_personas if p.persona_type == persona_type]
                if matching:
                    for i in range(count):
                        persona = random.choice(matching)
                        pool.append({
                            "base": persona,
                            "variation_id": i,
                            "system_prompt": get_persona_system_prompt(persona),
                        })
        
        # Fill any remaining slots
        while len(pool) < num_personas:
            persona = random.choice(base_personas)
            pool.append({
                "base": persona,
                "variation_id": len(pool),
                "system_prompt": get_persona_system_prompt(persona),
            })
        
        return pool[:num_personas]
    
    async def _run_round(
        self,
        round_num: int,
        artifacts: List[GrowthArtifact],
        persona_pool: List[Dict],
        platforms: List[str],
        regions: List[str],
    ) -> Dict[str, Any]:
        """Run a single simulation round."""
        reactions = []
        
        for persona_data in persona_pool:
            persona = persona_data["base"]
            
            # Assign platform and region for this interaction
            # Weight by persona preferences if available
            platform = self._select_platform(persona, platforms)
            region = self._select_region(persona, regions)
            
            for artifact in artifacts:
                reaction = await self._simulate_reaction(
                    persona_data=persona_data,
                    artifact=artifact,
                    platform=platform,
                    region=region,
                )
                reactions.append(reaction)
        
        return {
            "round": round_num + 1,
            "reactions": reactions,
        }
    
    def _select_platform(self, persona: GrowthPersona, platforms: List[str]) -> str:
        """Select a platform weighted by persona preferences."""
        preferred = persona.preferred_platforms or []
        activity = persona.platform_activity_levels or {}
        
        # Filter to available platforms
        available = [p for p in platforms if p in preferred] or platforms
        
        # Weight by activity level
        weights = [activity.get(p, 0.5) for p in available]
        total = sum(weights)
        if total > 0:
            weights = [w / total for w in weights]
            return random.choices(available, weights=weights)[0]
        
        return random.choice(platforms)
    
    def _select_region(self, persona: GrowthPersona, regions: List[str]) -> str:
        """Select a region, preferring persona's home region."""
        if persona.region in regions:
            # 70% chance to use home region
            if random.random() < 0.7:
                return persona.region
        return random.choice(regions)
    
    async def _simulate_reaction(
        self,
        persona_data: Dict,
        artifact: GrowthArtifact,
        platform: str,
        region: str,
    ) -> Dict[str, Any]:
        """
        Simulate a persona's reaction to an artifact.
        
        In production, this would call an LLM to generate authentic responses.
        For now, we use a deterministic simulation based on persona attributes.
        """
        persona = persona_data["base"]
        
        # Get platform and region modifiers
        platform_config = PLATFORM_CONFIGS.get(platform, {})
        regional_config = REGIONAL_CONFIGS.get(region, {})
        
        # Calculate base engagement probability
        base_prob = persona.engagement_probability
        
        # Apply platform modifier based on communication style
        platform_modifiers = platform_config.get("engagement_modifiers", {})
        style_modifier = platform_modifiers.get(persona.communication_style, 1.0)
        
        # Apply skepticism penalty for promotional content
        skepticism_penalty = 1.0 - (persona.skepticism_level * 0.3)
        
        # Apply regional modifier
        regional_modifiers = regional_config.get("engagement_modifiers", {})
        # Assume "direct" style for most outreach
        region_modifier = regional_modifiers.get("direct", 1.0)
        
        # Calculate final engagement probability
        final_prob = base_prob * style_modifier * skepticism_penalty * region_modifier
        final_prob = max(0, min(1, final_prob))  # Clamp to [0, 1]
        
        # Simulate engagement decision
        would_engage = random.random() < final_prob
        would_open = random.random() < (final_prob * 1.5)  # Opens are more likely
        would_click = would_engage and random.random() < 0.5
        would_reply = would_engage and random.random() < 0.3
        
        # Generate objections (more likely for skeptical personas)
        objections = []
        if random.random() < persona.skepticism_level:
            objections = random.sample(persona.objections or [], min(2, len(persona.objections or [])))
        
        # Identify resonant elements (based on pain point matches)
        resonant = []
        artifact_content = json.dumps(artifact.content or {}).lower()
        for pain in (persona.pain_points or []):
            if any(word in artifact_content for word in pain.lower().split()[:3]):
                resonant.append(pain)
        
        # Calculate overall score
        score = (
            (3 if would_open else 0) +
            (2 if would_engage else 0) +
            (2 if would_click else 0) +
            (3 if would_reply else 0) +
            (len(resonant) * 0.5) -
            (len(objections) * 0.5)
        )
        score = max(1, min(10, score))  # Clamp to 1-10
        
        return {
            "persona_id": str(persona.id),
            "persona_type": persona.persona_type,
            "persona_name": persona.name,
            "artifact_id": str(artifact.id),
            "artifact_type": artifact.artifact_type,
            "platform": platform,
            "region": region,
            "would_open": would_open,
            "would_engage": would_engage,
            "would_click": would_click,
            "would_reply": would_reply,
            "objections": objections,
            "resonant_elements": resonant[:3],
            "overall_score": score,
            "engagement_probability": final_prob,
        }
    
    def _aggregate_all(self, rounds: List[Dict]) -> Dict[str, Any]:
        """Aggregate results across all rounds."""
        all_reactions = []
        for r in rounds:
            all_reactions.extend(r.get("reactions", []))
        
        if not all_reactions:
            return {}
        
        total = len(all_reactions)
        
        # Calculate rates
        opens = sum(1 for r in all_reactions if r.get("would_open"))
        engages = sum(1 for r in all_reactions if r.get("would_engage"))
        clicks = sum(1 for r in all_reactions if r.get("would_click"))
        replies = sum(1 for r in all_reactions if r.get("would_reply"))
        
        # Collect objections
        all_objections = []
        for r in all_reactions:
            all_objections.extend(r.get("objections", []))
        objection_counts = self._count_frequencies(all_objections)
        
        # Collect resonant elements
        all_resonant = []
        for r in all_reactions:
            all_resonant.extend(r.get("resonant_elements", []))
        resonant_counts = self._count_frequencies(all_resonant)
        
        # Average score
        avg_score = sum(r.get("overall_score", 0) for r in all_reactions) / total
        
        return {
            "total_simulations": total,
            "open_rate": opens / total,
            "engagement_rate": engages / total,
            "click_rate": clicks / total,
            "reply_rate": replies / total,
            "average_score": round(avg_score, 2),
            "top_objections": objection_counts[:10],
            "resonant_elements": resonant_counts[:10],
        }
    
    def _aggregate_by_platform(self, rounds: List[Dict], platforms: List[str]) -> Dict[str, Dict]:
        """Aggregate results by platform."""
        results = {}
        
        for platform in platforms:
            reactions = []
            for r in rounds:
                reactions.extend([
                    rx for rx in r.get("reactions", [])
                    if rx.get("platform") == platform
                ])
            
            if reactions:
                total = len(reactions)
                results[platform] = {
                    "total": total,
                    "count": total,
                    "open_rate": sum(1 for r in reactions if r.get("would_open")) / total,
                    "engagement_rate": sum(1 for r in reactions if r.get("would_engage")) / total,
                    "click_rate": sum(1 for r in reactions if r.get("would_click")) / total,
                    "reply_rate": sum(1 for r in reactions if r.get("would_reply")) / total,
                    "average_score": sum(r.get("overall_score", 0) for r in reactions) / total,
                }
        
        return results
    
    def _aggregate_by_region(self, rounds: List[Dict], regions: List[str]) -> Dict[str, Dict]:
        """Aggregate results by region."""
        results = {}
        
        for region in regions:
            reactions = []
            for r in rounds:
                reactions.extend([
                    rx for rx in r.get("reactions", [])
                    if rx.get("region") == region
                ])
            
            if reactions:
                total = len(reactions)
                results[region] = {
                    "total": total,
                    "count": total,
                    "open_rate": sum(1 for r in reactions if r.get("would_open")) / total,
                    "engagement_rate": sum(1 for r in reactions if r.get("would_engage")) / total,
                    "average_score": sum(r.get("overall_score", 0) for r in reactions) / total,
                }
        
        return results
    
    def _aggregate_by_persona_type(self, rounds: List[Dict]) -> Dict[str, Dict]:
        """Aggregate results by persona type."""
        results = {}
        
        all_reactions = []
        for r in rounds:
            all_reactions.extend(r.get("reactions", []))
        
        # Group by persona type
        by_type = {}
        for rx in all_reactions:
            ptype = rx.get("persona_type")
            if ptype not in by_type:
                by_type[ptype] = []
            by_type[ptype].append(rx)
        
        for ptype, reactions in by_type.items():
            if reactions:
                total = len(reactions)
                
                # Get all objections for this type
                all_obj = []
                for r in reactions:
                    all_obj.extend(r.get("objections", []))
                
                results[ptype] = {
                    "total": total,
                    "count": total,
                    "engagement_rate": sum(1 for r in reactions if r.get("would_engage")) / total,
                    "average_score": sum(r.get("overall_score", 0) for r in reactions) / total,
                    "top_objections": self._count_frequencies(all_obj)[:5],
                }
        
        return results
    
    def _count_frequencies(self, items: List[str]) -> List[Dict[str, Any]]:
        """Count item frequencies and return sorted list."""
        counts = {}
        for item in items:
            counts[item] = counts.get(item, 0) + 1
        
        sorted_items = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        return [{"text": text, "count": count} for text, count in sorted_items]

    def _build_interview_responses(
        self,
        reactions: List[Dict[str, Any]],
        limit: int = 24,
    ) -> List[Dict[str, Any]]:
        """Synthesize interview-style responses from deterministic reaction data."""
        if not reactions:
            return []

        interviews: List[Dict[str, Any]] = []
        seen_keys = set()
        ranked = sorted(reactions, key=lambda reaction: reaction.get("overall_score", 0), reverse=True)

        for reaction in ranked:
            key = (
                reaction.get("persona_id"),
                reaction.get("artifact_id"),
                reaction.get("platform"),
                reaction.get("region"),
            )
            if key in seen_keys:
                continue
            seen_keys.add(key)

            objections = reaction.get("objections") or []
            resonant_elements = reaction.get("resonant_elements") or []
            would_engage = bool(reaction.get("would_engage"))

            if would_engage:
                opening = "This message feels relevant and worth exploring."
            else:
                opening = "This message does not yet feel compelling for my current priorities."

            details: List[str] = []
            if resonant_elements:
                details.append(f"What resonated: {resonant_elements[0]}.")
            if objections:
                details.append(f"Main concern: {objections[0]}.")
            if reaction.get("would_click"):
                details.append("I would click through for more detail.")
            if reaction.get("would_reply"):
                details.append("I would likely reply if the next step is clear.")

            response = " ".join([opening, *details]).strip()

            interviews.append({
                "persona_type": reaction.get("persona_type"),
                "persona_name": reaction.get("persona_name"),
                "region": reaction.get("region"),
                "platform": reaction.get("platform"),
                "response": response,
            })

            if len(interviews) >= limit:
                break

        return interviews

    def _score_artifacts(
        self,
        reactions: List[Dict[str, Any]],
        artifacts: List[GrowthArtifact],
    ) -> Dict[str, Any]:
        scores: Dict[str, Any] = {}
        if not artifacts:
            return scores

        reactions_by_artifact: Dict[str, List[Dict[str, Any]]] = {}
        for reaction in reactions:
            artifact_id = reaction.get("artifact_id")
            if not artifact_id:
                continue
            reactions_by_artifact.setdefault(str(artifact_id), []).append(reaction)

        for artifact in artifacts:
            artifact_id = str(artifact.id)
            artifact_reactions = reactions_by_artifact.get(artifact_id, [])
            total = len(artifact_reactions)
            engagement_rate = (
                sum(1 for reaction in artifact_reactions if reaction.get("would_engage")) / total
                if total
                else 0.0
            )
            avg_score = (
                sum(reaction.get("overall_score", 0.0) for reaction in artifact_reactions) / total
                if total
                else 0.0
            )

            # Keep the score on a 0-100 scale for existing progress bar usage in UI.
            normalized_score = round(
                max(0.0, min(100.0, ((avg_score / 10.0) * 70.0) + (engagement_rate * 30.0))),
                1,
            )

            scores[artifact_id] = {
                "artifact_id": artifact_id,
                "artifact_name": artifact.name,
                "artifact_type": artifact.artifact_type,
                "score": normalized_score,
                "engagement_rate": round(engagement_rate, 4),
                "average_score": round(avg_score, 2),
                "simulations": total,
            }

        return scores

    def _score_playbooks(
        self,
        artifacts: List[GrowthArtifact],
        artifact_scores: Dict[str, Any],
    ) -> Dict[str, Any]:
        playbook_scores: Dict[str, Any] = {}

        for artifact in artifacts:
            if not artifact.playbook_id:
                continue

            playbook_id = str(artifact.playbook_id)
            artifact_score = artifact_scores.get(str(artifact.id), {}).get("score", 0.0)

            if playbook_id not in playbook_scores:
                playbook_scores[playbook_id] = {
                    "playbook_id": playbook_id,
                    "score": 0.0,
                    "count": 0,
                }

            playbook_scores[playbook_id]["score"] += artifact_score
            playbook_scores[playbook_id]["count"] += 1

        for value in playbook_scores.values():
            count = max(int(value.get("count", 0)), 1)
            value["score"] = round(value.get("score", 0.0) / count, 1)

        return playbook_scores
    
    def _generate_insights(self, results: Dict[str, Any]) -> List[str]:
        """Generate actionable insights from simulation results."""
        insights = []
        
        aggregate = results.get("aggregate", {})
        by_platform = results.get("by_platform", {})
        by_region = results.get("by_region", {})
        by_persona = results.get("by_persona_type", {})
        
        # Overall performance insight
        avg_score = aggregate.get("average_score", 0)
        if avg_score >= 7:
            insights.append(f"Strong overall performance (avg score: {avg_score}/10). Content resonates well with target personas.")
        elif avg_score >= 5:
            insights.append(f"Moderate performance (avg score: {avg_score}/10). Consider addressing top objections to improve.")
        else:
            insights.append(f"Below target performance (avg score: {avg_score}/10). Significant messaging adjustments recommended.")
        
        # Platform comparison
        if len(by_platform) > 1:
            best_platform = max(by_platform.items(), key=lambda x: x[1].get("engagement_rate", 0))
            worst_platform = min(by_platform.items(), key=lambda x: x[1].get("engagement_rate", 0))
            
            if best_platform[1].get("engagement_rate", 0) > worst_platform[1].get("engagement_rate", 0) * 1.3:
                insights.append(
                    f"{PLATFORM_CONFIGS.get(best_platform[0], {}).get('name', best_platform[0])} "
                    f"outperforms {PLATFORM_CONFIGS.get(worst_platform[0], {}).get('name', worst_platform[0])} "
                    f"by {((best_platform[1]['engagement_rate'] / max(worst_platform[1]['engagement_rate'], 0.01)) - 1) * 100:.0f}%. "
                    f"Consider prioritizing {best_platform[0]} channel."
                )
        
        # Regional insights
        if len(by_region) > 1:
            best_region = max(by_region.items(), key=lambda x: x[1].get("average_score", 0))
            worst_region = min(by_region.items(), key=lambda x: x[1].get("average_score", 0))
            
            if best_region[1].get("average_score", 0) > worst_region[1].get("average_score", 0) * 1.2:
                insights.append(
                    f"{REGIONAL_CONFIGS.get(best_region[0], {}).get('name', best_region[0])} "
                    f"shows stronger receptivity than {REGIONAL_CONFIGS.get(worst_region[0], {}).get('name', worst_region[0])}. "
                    f"Consider localizing messaging for lower-performing regions."
                )
        
        # Top objection insight
        top_objections = aggregate.get("top_objections", [])
        if top_objections:
            top_obj = top_objections[0]
            insights.append(
                f"Most common objection: \"{top_obj['text']}\" (raised {top_obj['count']} times). "
                f"Add specific counter-messaging in artifacts."
            )
        
        # Resonance insight
        resonant = aggregate.get("resonant_elements", [])
        if resonant:
            insights.append(
                f"Top resonating themes: {', '.join([r['text'][:30] for r in resonant[:3]])}. "
                f"Emphasize these in messaging."
            )
        
        # Persona-specific insights
        if by_persona:
            # Find highest and lowest performing persona types
            best_persona = max(by_persona.items(), key=lambda x: x[1].get("engagement_rate", 0))
            worst_persona = min(by_persona.items(), key=lambda x: x[1].get("engagement_rate", 0))
            
            if best_persona[0] != worst_persona[0]:
                insights.append(
                    f"{best_persona[0].upper()} personas show highest engagement "
                    f"({best_persona[1]['engagement_rate']*100:.0f}%). "
                    f"Consider tailoring additional content for {worst_persona[0].upper()} personas "
                    f"({worst_persona[1]['engagement_rate']*100:.0f}% engagement)."
                )
        
        return insights
