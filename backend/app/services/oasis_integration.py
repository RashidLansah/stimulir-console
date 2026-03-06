"""
OASIS Integration Service

Integrates the OASIS (Open Agent Social Interaction Simulations) library
for running realistic multi-agent LLM simulations in the Experiment Lab.

This allows testing GTM campaigns with realistic persona responses before launch.

All operations are traced via context type: growth_experiment
"""
import asyncio
import json
import logging
import os
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.growth import (
    GrowthArtifact,
    GrowthExperiment,
    GrowthPersona,
    ArtifactType,
    SocialPlatform,
    NetworkRegion,
)
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# Trace context type
GROWTH_EXPERIMENT_CONTEXT = "growth_experiment"

# Check if OASIS is available
try:
    import oasis
    from oasis import (
        ActionType,
        AgentGraph,
        LLMAction,
        ManualAction,
        SocialAgent,
        UserInfo,
    )
    from camel.models import ModelFactory
    from camel.types import ModelPlatformType, ModelType
    from camel.prompts import TextPrompt
    
    OASIS_AVAILABLE = True
    logger.info("OASIS library loaded successfully")
except ImportError as e:
    OASIS_AVAILABLE = False
    logger.warning(
        "OASIS library not available: %s. Python=%s. "
        "Install optional deps from requirements-oasis.txt (supports Python < 3.12). "
        "Using fallback simulation.",
        e,
        sys.version.split()[0],
    )
    def TextPrompt(text: str) -> str:
        return text
    class UserInfo:  # type: ignore
        def __init__(self, *args, **kwargs):
            pass

    class AgentGraph:  # type: ignore
        pass

    class SocialAgent:  # type: ignore
        def __init__(self, *args, **kwargs):
            pass

    class ActionType:  # type: ignore
        LIKE_POST = "like_post"
        DISLIKE_POST = "dislike_post"
        CREATE_COMMENT = "create_comment"
        DO_NOTHING = "do_nothing"
        CREATE_POST = "create_post"
        INTERVIEW = "interview"

    class LLMAction:  # type: ignore
        def __init__(self, *args, **kwargs):
            pass

    class ManualAction:  # type: ignore
        def __init__(self, *args, **kwargs):
            pass

    class ModelFactory:  # type: ignore
        pass

    class ModelPlatformType:  # type: ignore
        pass

    class ModelType:  # type: ignore
        pass

# HybrIE endpoint configuration for OASIS simulation
HYBRIE_API_URL = settings.HYBRIE_API_URL.rstrip("/")
HYBRIE_KIMI_K2_MODEL = "moonshotai/Kimi-K2.5"


# =============================================================================
# PERSONA MAPPING
# =============================================================================

# Map our persona types to OASIS-compatible profiles
PERSONA_TYPE_PROFILES = {
    "cfo": {
        "profession": "Chief Financial Officer",
        "interested_topics": ["Finance", "Accounting", "Business Strategy", "Risk Management"],
        "communication_style": "formal",
        "decision_factors": ["ROI", "Cost Savings", "Risk Mitigation", "Compliance"],
    },
    "cto": {
        "profession": "Chief Technology Officer",
        "interested_topics": ["Technology", "Engineering", "Innovation", "Architecture"],
        "communication_style": "technical",
        "decision_factors": ["Scalability", "Integration", "Technical Debt", "Security"],
    },
    "cmo": {
        "profession": "Chief Marketing Officer",
        "interested_topics": ["Marketing", "Brand Strategy", "Growth", "Customer Experience"],
        "communication_style": "creative",
        "decision_factors": ["Brand Impact", "Customer Acquisition", "Market Share"],
    },
    "founder": {
        "profession": "Startup Founder/CEO",
        "interested_topics": ["Entrepreneurship", "Startups", "Fundraising", "Growth"],
        "communication_style": "direct",
        "decision_factors": ["Speed to Market", "Competitive Advantage", "Investor Relations"],
    },
    "ops_manager": {
        "profession": "Operations Manager",
        "interested_topics": ["Operations", "Process Improvement", "Efficiency", "Team Management"],
        "communication_style": "practical",
        "decision_factors": ["Efficiency Gains", "Team Adoption", "Process Simplification"],
    },
    "developer": {
        "profession": "Software Developer/Engineer",
        "interested_topics": ["Programming", "Software", "APIs", "Developer Tools"],
        "communication_style": "technical",
        "decision_factors": ["Developer Experience", "Documentation", "Performance"],
    },
    "procurement": {
        "profession": "Procurement Manager",
        "interested_topics": ["Vendor Management", "Cost Optimization", "Contracts"],
        "communication_style": "formal",
        "decision_factors": ["Total Cost", "Vendor Reliability", "Contract Terms"],
    },
    "consultant": {
        "profession": "Management Consultant",
        "interested_topics": ["Strategy", "Transformation", "Best Practices"],
        "communication_style": "analytical",
        "decision_factors": ["Client Impact", "Implementation Ease", "Case Studies"],
    },
}

# Map our platforms to OASIS platform types
PLATFORM_MAPPING = {
    "linkedin": "reddit",  # OASIS Reddit mode works well for professional content
    "twitter_x": "twitter",
    "twitter": "twitter",
    "reddit": "reddit",
    "hackernews": "reddit",  # Similar dynamics to Reddit
    "instagram": "twitter",  # Short-form content
}

# Map regions to behavioral modifiers
REGION_CONFIGS = {
    "us_west": {"language_style": "direct", "formality": 0.6, "timezone": "America/Los_Angeles"},
    "us_east": {"language_style": "direct", "formality": 0.7, "timezone": "America/New_York"},
    "uk": {"language_style": "polite", "formality": 0.8, "timezone": "Europe/London"},
    "eu_west": {"language_style": "formal", "formality": 0.85, "timezone": "Europe/Paris"},
    "apac": {"language_style": "relationship_focused", "formality": 0.9, "timezone": "Asia/Singapore"},
}


# =============================================================================
# CUSTOM PERSONA TEMPLATE
# =============================================================================

BUYER_PERSONA_TEMPLATE = TextPrompt("""You are {name}, a {title} at a {company_size} company in the {industry} industry.

BACKGROUND:
{background}

YOUR PAIN POINTS:
{pain_points}

YOUR GOALS:
{goals}

YOUR TYPICAL OBJECTIONS TO NEW SOLUTIONS:
{objections}

COMMUNICATION STYLE: {communication_style}
DECISION FACTORS: {decision_factors}

CURRENT CONTEXT:
- You're browsing {platform} during work hours
- You're {skepticism_description}
- You typically do {research_depth} research before engaging with vendors

When you see content, respond authentically as this persona would. Be realistic about:
- Whether this content would actually catch your attention
- What objections or questions you'd have
- Whether you'd engage (like, comment, follow) or scroll past
- What would make you more likely to respond positively

Remember: You're a real professional, not easily impressed by marketing speak. You value substance over hype.
""")


# =============================================================================
# OASIS SIMULATION SERVICE
# =============================================================================

class OASISSimulator:
    """
    OASIS-powered multi-agent simulation for testing GTM campaigns.
    """
    
    def __init__(self, use_oasis: bool = True):
        """Initialize the simulator."""
        self.use_oasis = use_oasis and OASIS_AVAILABLE
        self.model = None
        self.db_path = None
        
    async def initialize(self):
        """Initialize the LLM model for OASIS using HybrIE Kimi K2."""
        if not self.use_oasis:
            logger.info("Using fallback simulation (OASIS not available)")
            return
        
        try:
            # Use HybrIE AI Studio with Kimi K2 via OpenAI-compatible API
            hybrie_api_key = settings.HYBRIE_API_KEY
            if not hybrie_api_key:
                raise ValueError("HYBRIE_API_KEY is required for OASIS simulations")
            
            # CAMEL/OASIS supports OpenAI-compatible endpoints
            # Configure to use HybrIE
            os.environ["OPENAI_API_KEY"] = hybrie_api_key
            os.environ["OPENAI_API_BASE"] = HYBRIE_API_URL
            
            # Create model using HybrIE Kimi K2 (thinking model)
            self.model = ModelFactory.create(
                model_platform=ModelPlatformType.OPENAI,  # OpenAI-compatible interface
                model_type=ModelType.GPT_4O_MINI,  # Placeholder type, actual model specified below
                model_config_dict={
                    "model": HYBRIE_KIMI_K2_MODEL,
                    "api_key": hybrie_api_key,
                    "base_url": HYBRIE_API_URL,
                    "temperature": 0.7,
                    "max_tokens": 4096,
                }
            )
            logger.info(f"OASIS model initialized: HybrIE ({HYBRIE_KIMI_K2_MODEL})")
            
        except Exception as e:
            logger.error(f"Failed to initialize OASIS model: {e}")
            self.use_oasis = False
    
    def _convert_persona_to_user_info(
        self,
        persona: GrowthPersona,
        platform: str,
        variation_id: int = 0,
    ) -> UserInfo:
        """Convert our GrowthPersona to OASIS UserInfo."""
        # Get base profile for persona type
        base_profile = PERSONA_TYPE_PROFILES.get(
            persona.persona_type.lower(),
            PERSONA_TYPE_PROFILES["founder"]
        )
        
        # Build skepticism description
        skepticism = persona.skepticism_level or 0.5
        if skepticism > 0.7:
            skepticism_desc = "highly skeptical of vendor claims and marketing"
        elif skepticism > 0.4:
            skepticism_desc = "somewhat skeptical but open to good solutions"
        else:
            skepticism_desc = "generally receptive to new solutions that address your needs"
        
        # Build research depth description
        research = persona.research_depth or "moderate"
        if research == "thorough":
            research_desc = "extensive"
        elif research == "light":
            research_desc = "quick"
        else:
            research_desc = "moderate"
        
        # Build the profile dict for OASIS
        profile = {
            "nodes": [],
            "edges": [],
            "other_info": {
                "user_profile": persona.name or f"{persona.persona_type} Persona",
                "age": persona.years_experience + 25 if persona.years_experience else 35,
                "gender": "neutral",
                "mbti": self._infer_mbti(persona),
                "country": self._region_to_country(persona.region),
                "profession": base_profile["profession"],
                "interested_topics": base_profile["interested_topics"],
                # Custom fields for our template
                "pain_points": "\n".join(f"- {p}" for p in (persona.pain_points or [])),
                "goals": "\n".join(f"- {g}" for g in (persona.goals or [])),
                "objections": "\n".join(f"- {o}" for o in (persona.objections or [])),
                "decision_factors": ", ".join(persona.decision_factors or base_profile["decision_factors"]),
                "communication_style": persona.communication_style or base_profile["communication_style"],
                "skepticism_description": skepticism_desc,
                "research_depth": research_desc,
                "company_size": persona.company_size or "mid-size",
                "industry": persona.industry or "technology",
            }
        }
        
        # Create unique username
        username = f"{persona.name.lower().replace(' ', '_')}_{variation_id}"
        
        return UserInfo(
            user_name=username,
            name=persona.name or f"Persona {persona.persona_type}",
            description=f"{base_profile['profession']} at a {persona.company_size or 'company'}",
            profile=profile,
            recsys_type=PLATFORM_MAPPING.get(platform, "reddit"),
        )
    
    def _infer_mbti(self, persona: GrowthPersona) -> str:
        """Infer MBTI type based on persona characteristics."""
        # Simple heuristic based on persona type
        mbti_map = {
            "cfo": "ISTJ",  # Detail-oriented, analytical
            "cto": "INTJ",  # Strategic, technical
            "cmo": "ENFP",  # Creative, people-oriented
            "founder": "ENTJ",  # Ambitious, decisive
            "ops_manager": "ESTJ",  # Organized, practical
            "developer": "INTP",  # Analytical, independent
            "procurement": "ISFJ",  # Detail-oriented, thorough
            "consultant": "ENTP",  # Analytical, adaptable
        }
        return mbti_map.get(persona.persona_type.lower(), "INTJ")
    
    def _region_to_country(self, region: str) -> str:
        """Convert region to country code."""
        region_map = {
            "us_west": "US",
            "us_east": "US",
            "uk": "UK",
            "eu_west": "DE",
            "apac": "SG",
        }
        return region_map.get(region, "US")
    
    async def run_simulation(
        self,
        experiment: GrowthExperiment,
        artifacts: List[GrowthArtifact],
        personas: List[GrowthPersona],
    ) -> Dict[str, Any]:
        """
        Run a full OASIS simulation for the experiment.
        
        Returns aggregated results with engagement metrics, objections, and insights.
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
        platforms = [p for p in (config.get("platforms") or ["linkedin"]) if p]
        regions = [r for r in (config.get("regions") or ["us_west"]) if r]
        if not platforms:
            platforms = ["linkedin"]
        if not regions:
            regions = ["us_west"]
        
        logger.info(f"Starting OASIS simulation: {num_personas} personas, {rounds} rounds")
        
        if not self.use_oasis:
            # Fallback to deterministic simulation
            from app.services.experiment_simulation import ExperimentSimulator
            fallback = ExperimentSimulator()
            return await fallback.run(experiment, artifacts, personas)
        
        await self.initialize()
        
        results = {
            "rounds": [],
            "aggregate": {},
            "by_platform": {},
            "by_region": {},
            "by_persona_type": {},
            "insights": [],
            "raw_reactions": [],
            "interview_responses": [],
            "artifact_scores": {},
            "playbook_scores": {},
        }
        
        # Run simulation for each platform
        for platform in platforms:
            platform_results = await self._run_platform_simulation(
                artifacts=artifacts,
                personas=personas,
                platform=platform,
                regions=regions,
                num_personas=num_personas,
                rounds=rounds,
            )
            results["by_platform"][platform] = platform_results
            results["raw_reactions"].extend(platform_results.get("reactions", []))
            results["interview_responses"].extend(platform_results.get("interviews", []))

        # Aggregate results across all selected platforms.
        results["aggregate"] = self._aggregate_results(results["raw_reactions"])
        results["by_region"] = self._aggregate_by_region(results["raw_reactions"], regions)
        results["by_persona_type"] = self._aggregate_by_persona_type(results["raw_reactions"])
        results["insights"] = self._generate_insights(results)
        results["artifact_scores"] = self._score_artifacts(results["by_platform"], artifacts)
        results["playbook_scores"] = self._score_playbooks(artifacts, results["artifact_scores"])

        from app.services.society_simulation import build_society_snapshot
        results["society_snapshot"] = build_society_snapshot(
            experiment=experiment,
            personas=personas,
            aggregate=results["aggregate"],
        )

        return results

    
    async def _run_platform_simulation(
        self,
        artifacts: List[GrowthArtifact],
        personas: List[GrowthPersona],
        platform: str,
        regions: List[str],
        num_personas: int,
        rounds: int,
    ) -> Dict[str, Any]:
        """Run simulation for a specific platform."""
        # Create temp database for this simulation
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            self.db_path = f.name
        
        try:
            # Create agent graph with personas
            agent_graph = AgentGraph()
            
            # Available actions for personas
            available_actions = [
                ActionType.LIKE_POST,
                ActionType.DISLIKE_POST,
                ActionType.CREATE_COMMENT,
                ActionType.DO_NOTHING,
            ]
            
            # Create agents from personas
            agents_per_persona = max(1, num_personas // len(personas))
            agent_id = 0
            
            for persona in personas:
                for variation in range(agents_per_persona):
                    if agent_id >= num_personas:
                        break
                    
                    # Assign region (round-robin)
                    region = regions[variation % len(regions)]
                    
                    user_info = self._convert_persona_to_user_info(
                        persona=persona,
                        platform=platform,
                        variation_id=variation,
                    )
                    
                    # Create OASIS agent
                    agent = SocialAgent(
                        agent_id=agent_id,
                        user_info=user_info,
                        user_info_template=BUYER_PERSONA_TEMPLATE,
                        agent_graph=agent_graph,
                        model=self.model,
                        available_actions=available_actions,
                    )
                    agent_graph.add_agent(agent)
                    
                    # Store metadata for later analysis
                    agent._stimulir_metadata = {
                        "persona_id": str(persona.id),
                        "persona_type": persona.persona_type,
                        "persona_name": persona.name,
                        "region": region,
                        "platform": platform,
                    }
                    
                    agent_id += 1
            
            logger.info(f"Created {agent_id} OASIS agents for {platform}")
            
            # Create OASIS environment
            oasis_platform = oasis.DefaultPlatformType.REDDIT if platform in ["linkedin", "reddit", "hackernews"] else oasis.DefaultPlatformType.TWITTER
            
            env = oasis.make(
                agent_graph=agent_graph,
                platform=oasis_platform,
                database_path=self.db_path,
            )
            
            await env.reset()
            
            reactions = []
            interviews = []
            
            # Simulation rounds
            for round_num in range(rounds):
                logger.info(f"Running round {round_num + 1}/{rounds} on {platform}")
                
                # Step 1: Post artifacts as content
                for i, artifact in enumerate(artifacts):
                    # Use agent 0 as the "brand" posting content
                    content = self._artifact_to_post_content(artifact)
                    
                    await env.step({
                        env.agent_graph.get_agent(0): ManualAction(
                            action_type=ActionType.CREATE_POST,
                            action_args={"content": content}
                        )
                    })
                
                # Step 2: Let all agents react via LLM
                all_agents_actions = {
                    agent: LLMAction()
                    for _, agent in env.agent_graph.get_agents()
                }
                await env.step(all_agents_actions)
                
                # Step 3: Interview a sample of agents about the content
                if round_num == rounds - 1:  # Final round
                    sample_size = min(10, agent_id)
                    for sample_id in range(1, sample_size + 1):
                        try:
                            agent = env.agent_graph.get_agent(sample_id)
                            await env.step({
                                agent: ManualAction(
                                    action_type=ActionType.INTERVIEW,
                                    action_args={
                                        "prompt": "What did you think of the posts you saw? Would you engage with this content or company? What would make you more interested?"
                                    }
                                )
                            })
                        except Exception as e:
                            logger.warning(f"Interview failed for agent {sample_id}: {e}")
            
            await env.close()
            
            # Extract results from database
            reactions, interviews = self._extract_simulation_results(agent_graph)
            aggregate = self._aggregate_results(reactions)
            
            return {
                "platform": platform,
                "reactions": reactions,
                "interviews": interviews,
                "aggregate": aggregate,
                "agent_count": agent_id,
            }
            
        except Exception as e:
            logger.error(f"OASIS simulation failed for {platform}: {e}")
            return {
                "platform": platform,
                "reactions": [],
                "interviews": [],
                "error": str(e),
            }
        finally:
            # Cleanup temp database
            if self.db_path and os.path.exists(self.db_path):
                try:
                    os.remove(self.db_path)
                except:
                    pass
    
    def _artifact_to_post_content(self, artifact: GrowthArtifact) -> str:
        """Convert an artifact to post content for simulation."""
        content = artifact.content or {}
        
        if artifact.artifact_type == ArtifactType.EMAIL_SEQUENCE.value:
            # Use subject line and first paragraph
            emails = content.get("emails", [content])
            if emails:
                first_email = emails[0] if isinstance(emails, list) else emails
                subject = first_email.get("subject", "")
                body = first_email.get("body", first_email.get("content", ""))[:500]
                return f"{subject}\n\n{body}"
        
        elif artifact.artifact_type == ArtifactType.LINKEDIN_POST.value:
            return content.get("post", content.get("content", str(content)))[:1000]
        
        elif artifact.artifact_type == ArtifactType.TWITTER_THREAD.value:
            tweets = content.get("tweets", [content])
            if tweets:
                return "\n\n".join(t.get("text", str(t))[:280] for t in tweets[:5])
        
        elif artifact.artifact_type == ArtifactType.COLD_DM.value:
            return content.get("message", content.get("content", str(content)))[:500]
        
        else:
            # Generic handling
            if isinstance(content, str):
                return content[:1000]
            return json.dumps(content, indent=2)[:1000]
    
    def _extract_simulation_results(self, agent_graph: AgentGraph) -> tuple:
        """Extract simulation results from the database."""
        reactions = []
        interviews = []
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Get all trace records
            cursor.execute("""
                SELECT user_id, action, info, created_at 
                FROM trace 
                ORDER BY created_at
            """)
            
            for user_id, action, info_json, timestamp in cursor.fetchall():
                info = json.loads(info_json) if info_json else {}
                
                # Get agent metadata
                agent = agent_graph.get_agent(user_id)
                metadata = getattr(agent, '_stimulir_metadata', {}) if agent else {}
                
                if action == "interview":
                    interviews.append({
                        "agent_id": user_id,
                        "persona_type": metadata.get("persona_type"),
                        "persona_name": metadata.get("persona_name"),
                        "region": metadata.get("region"),
                        "platform": metadata.get("platform"),
                        "response": info.get("response", ""),
                        "timestamp": timestamp,
                    })
                else:
                    reactions.append({
                        "agent_id": user_id,
                        "persona_type": metadata.get("persona_type"),
                        "persona_name": metadata.get("persona_name"),
                        "region": metadata.get("region"),
                        "platform": metadata.get("platform"),
                        "action": action,
                        "info": info,
                        "timestamp": timestamp,
                        "would_engage": action in ["like_post", "create_comment", "repost"],
                        "would_click": action in ["like_post", "create_comment"],
                    })
            
            # Get post engagement stats
            cursor.execute("""
                SELECT post_id, num_likes, num_dislikes, num_shares 
                FROM post
            """)
            
            post_stats = {}
            for post_id, likes, dislikes, shares in cursor.fetchall():
                post_stats[post_id] = {
                    "likes": likes or 0,
                    "dislikes": dislikes or 0,
                    "shares": shares or 0,
                }
            
            conn.close()
            
            # Enrich reactions with post stats
            for reaction in reactions:
                if "post_id" in reaction.get("info", {}):
                    post_id = reaction["info"]["post_id"]
                    if post_id in post_stats:
                        reaction["post_stats"] = post_stats[post_id]
            
        except Exception as e:
            logger.error(f"Failed to extract simulation results: {e}")
        
        return reactions, interviews
    
    def _aggregate_results(self, reactions: List[Dict]) -> Dict[str, Any]:
        """Aggregate all reactions into summary metrics."""
        if not reactions:
            return {}
        
        total = len(reactions)
        
        # Count engagement types
        engages = sum(1 for r in reactions if r.get("would_engage"))
        clicks = sum(1 for r in reactions if r.get("would_click"))
        likes = sum(1 for r in reactions if r.get("action") == "like_post")
        dislikes = sum(1 for r in reactions if r.get("action") == "dislike_post")
        comments = sum(1 for r in reactions if r.get("action") == "create_comment")
        do_nothing = sum(1 for r in reactions if r.get("action") == "do_nothing")
        
        return {
            "total_reactions": total,
            "engagement_rate": engages / total if total > 0 else 0,
            "click_rate": clicks / total if total > 0 else 0,
            "like_rate": likes / total if total > 0 else 0,
            "dislike_rate": dislikes / total if total > 0 else 0,
            "comment_rate": comments / total if total > 0 else 0,
            "ignore_rate": do_nothing / total if total > 0 else 0,
            "net_sentiment": (likes - dislikes) / max(likes + dislikes, 1),
        }
    
    def _aggregate_by_region(self, reactions: List[Dict], regions: List[str]) -> Dict[str, Dict]:
        """Aggregate results by region."""
        results = {}
        
        for region in regions:
            region_reactions = [r for r in reactions if r.get("region") == region]
            if region_reactions:
                results[region] = self._aggregate_results(region_reactions)
                results[region]["count"] = len(region_reactions)
        
        return results
    
    def _aggregate_by_persona_type(self, reactions: List[Dict]) -> Dict[str, Dict]:
        """Aggregate results by persona type."""
        results = {}
        
        # Group by persona type
        by_type = {}
        for r in reactions:
            ptype = r.get("persona_type", "unknown")
            if ptype not in by_type:
                by_type[ptype] = []
            by_type[ptype].append(r)
        
        for ptype, type_reactions in by_type.items():
            if type_reactions:
                results[ptype] = self._aggregate_results(type_reactions)
                results[ptype]["count"] = len(type_reactions)
        
        return results
    
    def _generate_insights(self, results: Dict[str, Any]) -> List[str]:
        """Generate actionable insights from simulation results."""
        insights = []
        
        aggregate = results.get("aggregate", {})
        by_platform = results.get("by_platform", {})
        by_region = results.get("by_region", {})
        by_persona = results.get("by_persona_type", {})
        interviews = results.get("interview_responses", [])
        
        # Overall engagement insight
        engagement_rate = aggregate.get("engagement_rate", 0)
        if engagement_rate >= 0.3:
            insights.append(f"Strong engagement rate ({engagement_rate*100:.0f}%). Content resonates well with target personas.")
        elif engagement_rate >= 0.15:
            insights.append(f"Moderate engagement ({engagement_rate*100:.0f}%). Room for improvement in messaging.")
        else:
            insights.append(f"Low engagement ({engagement_rate*100:.0f}%). Consider revising content strategy.")
        
        # Sentiment insight
        net_sentiment = aggregate.get("net_sentiment", 0)
        if net_sentiment > 0.3:
            insights.append("Positive sentiment overall. Messaging is well-received.")
        elif net_sentiment < -0.2:
            insights.append("Negative sentiment detected. Review content for pain point alignment.")
        
        # Platform comparison
        if len(by_platform) > 1:
            platform_engagement = {
                p: data.get("aggregate", {}).get("engagement_rate", 0) 
                for p, data in by_platform.items()
            }
            if platform_engagement:
                best = max(platform_engagement.items(), key=lambda x: x[1])
                worst = min(platform_engagement.items(), key=lambda x: x[1])
                if best[1] > worst[1] * 1.5:
                    insights.append(f"{best[0].title()} outperforms {worst[0].title()} by {((best[1]/max(worst[1],0.01))-1)*100:.0f}%.")
        
        # Regional insights
        if len(by_region) > 1:
            region_engagement = {r: data.get("engagement_rate", 0) for r, data in by_region.items()}
            if region_engagement:
                best = max(region_engagement.items(), key=lambda x: x[1])
                insights.append(f"{best[0].replace('_', ' ').title()} shows strongest engagement ({best[1]*100:.0f}%).")
        
        # Persona insights
        if by_persona:
            persona_engagement = {p: data.get("engagement_rate", 0) for p, data in by_persona.items()}
            if persona_engagement:
                best = max(persona_engagement.items(), key=lambda x: x[1])
                insights.append(f"{best[0].replace('_', ' ').title()} personas respond most positively ({best[1]*100:.0f}%).")
        
        # Interview insights
        if interviews:
            positives = [i for i in interviews if any(kw in i.get("response", "").lower() for kw in ["good", "interesting", "helpful", "useful", "yes"])]
            negatives = [i for i in interviews if any(kw in i.get("response", "").lower() for kw in ["confusing", "unclear", "not", "no", "skeptical"])]
            if positives and len(positives) > len(negatives):
                insights.append(f"Interview feedback generally positive ({len(positives)}/{len(interviews)} positive signals).")
            elif negatives and len(negatives) > len(positives):
                insights.append(f"Interview feedback suggests content improvement needed ({len(negatives)}/{len(interviews)} negative signals).")
        
        return insights

    def _score_artifacts(self, platform_results: Dict[str, Any], artifacts: List[GrowthArtifact]) -> Dict[str, Any]:
        scores = {}
        if not artifacts:
            return scores

        for artifact in artifacts:
            rate = 0.0
            counts = 0
            for data in platform_results.values():
                aggregate = data.get("aggregate", {})
                if aggregate:
                    rate += aggregate.get("engagement_rate", 0)
                    counts += 1
            avg_rate = rate / counts if counts else 0.0
            scores[str(artifact.id)] = {
                "artifact_id": str(artifact.id),
                "artifact_name": artifact.name,
                "artifact_type": artifact.artifact_type,
                "score": round(avg_rate * 100, 1),
            }
        return scores

    def _score_playbooks(self, artifacts: List[GrowthArtifact], artifact_scores: Dict[str, Any]) -> Dict[str, Any]:
        playbook_scores: Dict[str, Any] = {}
        for artifact in artifacts:
            if not artifact.playbook_id:
                continue
            key = str(artifact.playbook_id)
            artifact_score = artifact_scores.get(str(artifact.id), {}).get("score", 0)
            if key not in playbook_scores:
                playbook_scores[key] = {
                    "playbook_id": key,
                    "score": 0.0,
                    "count": 0,
                }
            playbook_scores[key]["score"] += artifact_score
            playbook_scores[key]["count"] += 1

        for value in playbook_scores.values():
            count = value.get("count", 1)
            value["score"] = round(value.get("score", 0.0) / max(count, 1), 1)

        return playbook_scores



# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def run_oasis_experiment(experiment_id: UUID) -> Dict[str, Any]:
    """
    Entry point for running an OASIS experiment.
    
    This is called from the experiment endpoint as a background task.
    """
    from app.core.database import get_async_session
    from app.models.growth import GrowthExperiment, GrowthArtifact, GrowthPersona, ExperimentStatus
    from app.services.experiment_personas import ensure_default_personas
    
    logger.info(f"Starting OASIS experiment {experiment_id}")
    
    async with get_async_session() as session:
        try:
            # Get experiment
            result = await session.execute(
                select(GrowthExperiment).where(GrowthExperiment.id == experiment_id)
            )
            experiment = result.scalar_one_or_none()
            
            if not experiment:
                logger.error(f"Experiment {experiment_id} not found")
                return {"error": "Experiment not found"}

            # Resolve experiment scope before starting the trace so the chat row is tenant-scoped.
            trace = ChatTraceLogger(
                session,
                business_profile_id=experiment.business_profile_id,
                context_type=GROWTH_EXPERIMENT_CONTEXT,
                prompt_key="oasis_simulation",
            )
            await trace.start()
            
            trace.set_title(f"OASIS Simulation: {experiment.name}")
            await trace.log_info("Starting OASIS experiment", {
                "experiment_id": str(experiment_id),
                "experiment_name": experiment.name,
                "config": experiment.config,
            })
            
            config = experiment.config or {}
            scan_enabled = config.get("platform_scan_enabled", True)
            scan_mode = config.get("platform_scan_mode", "signals_db")
            scan_lookback_days = config.get("platform_scan_lookback_days", 30)
            if scan_enabled:
                if scan_mode == "browser":
                    from app.services.platform_scan_worker import run_platform_scan
                    try:
                        await asyncio.wait_for(run_platform_scan(session, experiment), timeout=120.0)
                    except asyncio.TimeoutError:
                        logger.warning("Platform scan timed out; falling back to signals snapshot")
                        from app.services.platform_scan import update_experiment_platform_scan
                        await update_experiment_platform_scan(session, experiment, scan_lookback_days)
                else:
                    from app.services.platform_scan import update_experiment_platform_scan
                    await update_experiment_platform_scan(session, experiment, scan_lookback_days)

            # Update status
            experiment.status = ExperimentStatus.RUNNING.value
            experiment.started_at = datetime.utcnow()
            await session.commit()
            
            # Get artifacts
            artifacts = []
            for aid in (experiment.artifact_ids or []):
                result = await session.execute(
                    select(GrowthArtifact).where(GrowthArtifact.id == aid)
                )
                artifact = result.scalar_one_or_none()
                if artifact:
                    artifacts.append(artifact)
            
            await trace.log_info(f"Loaded {len(artifacts)} artifacts for simulation", {
                "artifact_ids": [str(a.id) for a in artifacts],
                "artifact_types": [a.artifact_type for a in artifacts],
            })
            
            if not artifacts:
                experiment.status = ExperimentStatus.FAILED.value
                experiment.results = {"error": "No artifacts found"}
                await session.commit()
                await trace.log_error("No artifacts found for experiment")
                await trace.complete(success=False, error="No artifacts found")
                return {"error": "No artifacts found"}
            
            # Get personas
            personas = []
            if experiment.persona_ids:
                for pid in experiment.persona_ids:
                    result = await session.execute(
                        select(GrowthPersona).where(GrowthPersona.id == pid)
                    )
                    persona = result.scalar_one_or_none()
                    if persona:
                        personas.append(persona)
            
            if not personas:
                personas = await ensure_default_personas(
                    session,
                    business_profile_id=experiment.business_profile_id,
                )
                await trace.log_info("Using default personas", {"persona_count": len(personas)})
            else:
                await trace.log_info(f"Loaded {len(personas)} custom personas", {
                    "persona_ids": [str(p.id) for p in personas],
                    "persona_types": [p.persona_type for p in personas],
                })

            if not personas:
                experiment.status = ExperimentStatus.FAILED.value
                experiment.results = {"error": "No personas found"}
                await session.commit()
                await trace.log_error("No personas found for experiment")
                await trace.complete(success=False, error="No personas found")
                return {"error": "No personas found"}
            
            # Run OASIS simulation
            await trace.log_info("Starting OASIS simulation", {
                "oasis_available": OASIS_AVAILABLE,
                "use_fallback": not OASIS_AVAILABLE,
            })
            
            simulator = OASISSimulator(use_oasis=OASIS_AVAILABLE)
            results = await simulator.run_simulation(experiment, artifacts, personas)

            from app.services.society_simulation import predict_lead_outcomes
            results["lead_outcomes"] = await predict_lead_outcomes(
                session,
                aggregate=results.get("aggregate", {}),
                limit=20,
            )
            
            run_history = experiment.results.get("run_history", []) if isinstance(experiment.results, dict) else []
            run_history.append({
                "run_id": str(trace.chat.id) if trace.chat else None,
                "started_at": experiment.started_at.isoformat() if experiment.started_at else None,
                "completed_at": datetime.utcnow().isoformat(),
                "status": ExperimentStatus.COMPLETED.value,
                "summary": results.get("aggregate", {}),
            })

            # Update experiment with results
            experiment.results = {
                "aggregate": results.get("aggregate", {}),
                "insights": results.get("insights", []),
                "run_history": run_history,
                "society_snapshot": results.get("society_snapshot", {}),
                "lead_outcomes": results.get("lead_outcomes", []),
            }
            experiment.raw_results = results
            experiment.status = ExperimentStatus.COMPLETED.value
            experiment.progress = 100.0
            experiment.completed_at = datetime.utcnow()
            
            await session.commit()
            logger.info(f"OASIS experiment {experiment_id} completed successfully")
            
            await trace.log_info("OASIS experiment completed", {
                "experiment_id": str(experiment_id),
                "aggregate_results": results.get("aggregate", {}),
                "insights_count": len(results.get("insights", [])),
                "reaction_count": len(results.get("raw_reactions", [])),
            })
            await trace.complete(success=True)
            
            return results
            
        except Exception as e:
            logger.error(f"OASIS experiment failed: {e}")
            await trace.log_error(f"OASIS experiment failed: {e}")
            await trace.complete(success=False, error=str(e))
            try:
                experiment.status = ExperimentStatus.FAILED.value
                experiment.results = {"error": str(e)}
                await session.commit()
            except:
                pass
            return {"error": str(e)}
