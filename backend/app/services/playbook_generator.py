"""
LLM Playbook Generator Service

Uses HybrIE Kimi K2 Thinking model to generate:
- Value propositions tailored to ICP
- Objection handlers based on common concerns
- Discovery questions for sales conversations
- Competitive positioning statements
- Proof points and case study outlines

All operations are traced via context type: growth_playbook
"""
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.growth import (
    GrowthICP,
    GrowthPlaybook,
    GrowthLead,
    DemandSignal,
)
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# HybrIE inference (OpenAI-compatible) configuration
HYBRIE_API_URL = settings.HYBRIE_API_URL.rstrip("/")
HYBRIE_KIMI_K2_MODEL = "moonshotai/Kimi-K2.5"

# Trace context type
GROWTH_PLAYBOOK_CONTEXT = "growth_playbook"


# =============================================================================
# LLM CLIENT
# =============================================================================

async def call_kimi_k2(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.7,
    max_tokens: int = 4096,
) -> Dict[str, Any]:
    """
    Call HybrIE Kimi K2 Thinking model.
    
    Returns parsed JSON response or raw text.
    """
    api_key = settings.HYBRIE_API_KEY
    if not api_key:
        raise ValueError("HYBRIE_API_KEY is required for playbook generation")
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{HYBRIE_API_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": HYBRIE_KIMI_K2_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )
        
        response.raise_for_status()
        data = response.json()
        
        content = data["choices"][0]["message"]["content"]
        
        # Try to parse as JSON
        try:
            # Handle markdown code blocks
            if "```json" in content:
                json_str = content.split("```json")[1].split("```")[0].strip()
                return json.loads(json_str)
            elif "```" in content:
                json_str = content.split("```")[1].split("```")[0].strip()
                return json.loads(json_str)
            else:
                return json.loads(content)
        except json.JSONDecodeError:
            # Return raw content if not valid JSON
            return {"raw_content": content}


# =============================================================================
# VALUE PROPOSITION GENERATOR
# =============================================================================

async def generate_value_props(
    icp: GrowthICP,
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """
    Generate value propositions tailored to an ICP.
    
    Returns list of value props with headline, description, and proof.
    """
    context = context or {}
    
    system_prompt = """You are a B2B marketing strategist specializing in value proposition development.
Your task is to create compelling, specific value propositions that resonate with the target buyer persona.

Guidelines:
- Focus on outcomes and results, not features
- Use specific numbers and metrics when possible
- Address the persona's actual pain points
- Be concise but impactful
- Avoid generic marketing speak

Return your response as a JSON array."""

    user_prompt = f"""Create 5 compelling value propositions for this Ideal Customer Profile:

**ICP Name:** {icp.name}
**Description:** {icp.description or 'N/A'}

**Target Titles:** {', '.join(icp.titles or ['Decision Maker'])}
**Industries:** {', '.join(icp.industries or ['Technology'])}
**Company Sizes:** {', '.join(icp.company_sizes or ['Mid-market'])}

**Trigger Signals (pain points they're experiencing):**
{json.dumps(icp.trigger_signals or ['efficiency', 'cost reduction', 'growth'], indent=2)}

**Tech Stack They Use:**
{', '.join(icp.tech_stack or ['Various tools'])}

{f"**Additional Context:** {json.dumps(context)}" if context else ""}

For each value proposition, provide:
1. A punchy headline (max 10 words)
2. A supporting description (2-3 sentences)
3. A proof point or statistic

Return as JSON array:
[
  {{
    "headline": "Close Books 5x Faster",
    "description": "Automate month-end reconciliation and reduce manual data entry by 80%. Your finance team spends time on analysis, not spreadsheets.",
    "proof": "Customers report average 5-day reduction in close time"
  }},
  ...
]"""

    try:
        result = await call_kimi_k2(system_prompt, user_prompt)
        
        if isinstance(result, list):
            return result
        elif isinstance(result, dict) and "value_props" in result:
            return result["value_props"]
        elif isinstance(result, dict) and "raw_content" in result:
            logger.warning("Could not parse value props as JSON, returning empty")
            return []
        else:
            return []
            
    except Exception as e:
        logger.error(f"Failed to generate value props: {e}")
        return []


# =============================================================================
# OBJECTION HANDLER GENERATOR
# =============================================================================

async def generate_objection_handlers(
    icp: GrowthICP,
    existing_objections: Optional[List[str]] = None,
) -> Dict[str, str]:
    """
    Generate objection handlers for common sales objections.
    
    Returns dict mapping objection to response.
    """
    system_prompt = """You are a sales enablement expert specializing in objection handling.
Your task is to create empathetic, effective responses to common buyer objections.

Guidelines:
- Acknowledge the concern first (don't be dismissive)
- Reframe the objection as an opportunity
- Provide specific evidence or examples
- End with a question to continue the conversation
- Keep responses conversational, not scripted

Return your response as a JSON object."""

    common_objections = existing_objections or [
        "It's too expensive",
        "We already have a solution",
        "Now is not the right time",
        "I need to talk to my team",
        "Can you send me more information?",
        "We've tried similar tools before",
        "The implementation seems complex",
        "How is this different from X competitor?",
    ]

    user_prompt = f"""Create objection handlers for this ICP:

**ICP Name:** {icp.name}
**Target Titles:** {', '.join(icp.titles or ['Decision Maker'])}
**Industries:** {', '.join(icp.industries or ['Technology'])}

**Common Objections to Address:**
{json.dumps(common_objections, indent=2)}

For each objection, provide a response that:
1. Acknowledges the concern
2. Provides a reframe or counter-point
3. Includes evidence if applicable
4. Ends with an engaging question

Return as JSON object:
{{
  "It's too expensive": "I completely understand budget is a priority. What we've found is that [specific value]... Can I share how [similar company] saw ROI within [timeframe]?",
  ...
}}"""

    try:
        result = await call_kimi_k2(system_prompt, user_prompt, temperature=0.6)
        
        if isinstance(result, dict) and "raw_content" not in result:
            return result
        else:
            return {}
            
    except Exception as e:
        logger.error(f"Failed to generate objection handlers: {e}")
        return {}


# =============================================================================
# DISCOVERY QUESTIONS GENERATOR
# =============================================================================

async def generate_discovery_questions(
    icp: GrowthICP,
    stage: str = "initial",
) -> List[str]:
    """
    Generate discovery questions for sales conversations.
    
    Args:
        icp: Target ICP
        stage: Conversation stage (initial, qualification, demo, negotiation)
    
    Returns list of discovery questions.
    """
    system_prompt = """You are a sales methodology expert specializing in consultative selling.
Your task is to create insightful discovery questions that uncover pain, impact, and urgency.

Guidelines:
- Use open-ended questions (not yes/no)
- Progress from general to specific
- Focus on business impact, not just features
- Help the buyer articulate their own pain
- Include questions about decision process and timeline

Return your response as a JSON array of strings."""

    stage_context = {
        "initial": "early discovery call - building rapport and understanding current state",
        "qualification": "understanding fit, budget, authority, need, and timeline",
        "demo": "during product demonstration - connecting features to their needs",
        "negotiation": "final stages - addressing concerns and confirming value",
    }

    user_prompt = f"""Create 10 discovery questions for this ICP at the {stage} stage:

**ICP Name:** {icp.name}
**Target Titles:** {', '.join(icp.titles or ['Decision Maker'])}
**Industries:** {', '.join(icp.industries or ['Technology'])}

**Stage Context:** {stage_context.get(stage, stage_context['initial'])}

**Their Typical Pain Points:**
{json.dumps(icp.trigger_signals or ['efficiency', 'growth', 'cost'], indent=2)}

Create questions that:
1. Uncover current challenges and workarounds
2. Quantify the impact of their problems
3. Understand decision-making process
4. Identify timeline and urgency
5. Reveal budget considerations

Return as JSON array:
[
  "Walk me through your current process for [relevant task]. What's working well, and where do you see friction?",
  "When [pain point] happens, what's the ripple effect across your team?",
  ...
]"""

    try:
        result = await call_kimi_k2(system_prompt, user_prompt, temperature=0.7)
        
        if isinstance(result, list):
            return result
        elif isinstance(result, dict) and "questions" in result:
            return result["questions"]
        else:
            return []
            
    except Exception as e:
        logger.error(f"Failed to generate discovery questions: {e}")
        return []


# =============================================================================
# COMPETITIVE POSITIONING GENERATOR
# =============================================================================

async def generate_competitive_positioning(
    icp: GrowthICP,
    competitors: List[str],
    our_strengths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Generate competitive positioning matrix and battle cards.
    
    Returns competitive matrix with positioning against each competitor.
    """
    system_prompt = """You are a competitive intelligence analyst specializing in B2B software.
Your task is to create factual, differentiated competitive positioning.

Guidelines:
- Be factual and fair (avoid FUD)
- Focus on differentiation, not disparagement
- Highlight genuine strengths
- Acknowledge where competitors are strong
- Provide specific talk tracks for sales

Return your response as a JSON object."""

    user_prompt = f"""Create competitive positioning for this ICP against these competitors:

**ICP Name:** {icp.name}
**Target Titles:** {', '.join(icp.titles or ['Decision Maker'])}
**Industries:** {', '.join(icp.industries or ['Technology'])}

**Competitors to Position Against:**
{json.dumps(competitors, indent=2)}

**Our Key Strengths:**
{json.dumps(our_strengths or ['Ease of use', 'Fast implementation', 'Strong support'], indent=2)}

For each competitor, provide:
1. Their perceived strengths (be honest)
2. Their common weaknesses
3. Our differentiation angle
4. Suggested talk track when they come up

Return as JSON:
{{
  "competitors": {{
    "Competitor A": {{
      "their_strengths": ["Large market presence", "Enterprise features"],
      "their_weaknesses": ["Complex implementation", "High cost"],
      "our_differentiation": "We offer 80% of their features at 40% of the cost with 10x faster setup",
      "talk_track": "Many of our customers evaluated [Competitor A] and found that while they have strong enterprise features, the 6-month implementation timeline didn't fit their needs. We got them live in 2 weeks."
    }},
    ...
  }},
  "positioning_statement": "For [ICP], we are the [differentiation] that [key benefit], unlike [competitors] who [limitation]."
}}"""

    try:
        result = await call_kimi_k2(system_prompt, user_prompt, temperature=0.5)
        
        if isinstance(result, dict) and "raw_content" not in result:
            return result
        else:
            return {"competitors": {}, "positioning_statement": ""}
            
    except Exception as e:
        logger.error(f"Failed to generate competitive positioning: {e}")
        return {"competitors": {}, "positioning_statement": ""}


# =============================================================================
# FULL PLAYBOOK GENERATOR
# =============================================================================

async def generate_full_playbook(
    session: AsyncSession,
    icp_id: UUID,
    competitors: Optional[List[str]] = None,
    include_sections: Optional[List[str]] = None,
    trace: Optional[ChatTraceLogger] = None,
) -> Dict[str, Any]:
    """
    Generate a complete playbook for an ICP.
    
    Sections:
    - value_props: Value propositions
    - objection_handlers: Objection responses
    - discovery_questions: Sales discovery questions
    - competitive_positioning: Competitive matrix
    - positioning_statement: Overall positioning
    
    Returns generated playbook content.
    """
    # Get ICP
    result = await session.execute(
        select(GrowthICP).where(GrowthICP.id == icp_id)
    )
    icp = result.scalar_one_or_none()
    
    if not icp:
        raise ValueError(f"ICP {icp_id} not found")
    
    # Default sections
    sections = include_sections or [
        "value_props",
        "objection_handlers",
        "discovery_questions",
        "competitive_positioning",
    ]
    
    # Default competitors if not provided
    if not competitors:
        competitors = ["Status Quo (spreadsheets/manual)", "Incumbent Solution", "Alternative Tool"]
    
    if trace:
        await trace.log_info(f"Starting playbook generation", {
            "icp_id": str(icp_id),
            "icp_name": icp.name,
            "sections": sections,
            "competitors": competitors,
        })
    
    playbook_content = {
        "icp_id": str(icp.id),
        "icp_name": icp.name,
        "generated_at": datetime.utcnow().isoformat(),
        "model": HYBRIE_KIMI_K2_MODEL,
    }
    
    # Generate each section
    if "value_props" in sections:
        logger.info(f"Generating value props for ICP {icp.name}")
        if trace:
            await trace.log_info("Generating value propositions")
        playbook_content["value_props"] = await generate_value_props(icp)
        if trace:
            await trace.log_info(f"Generated {len(playbook_content['value_props'])} value props")
    
    if "objection_handlers" in sections:
        logger.info(f"Generating objection handlers for ICP {icp.name}")
        if trace:
            await trace.log_info("Generating objection handlers")
        playbook_content["objection_handlers"] = await generate_objection_handlers(icp)
        if trace:
            await trace.log_info(f"Generated {len(playbook_content['objection_handlers'])} handlers")
    
    if "discovery_questions" in sections:
        logger.info(f"Generating discovery questions for ICP {icp.name}")
        if trace:
            await trace.log_info("Generating discovery questions")
        playbook_content["discovery_questions"] = {
            "initial": await generate_discovery_questions(icp, "initial"),
            "qualification": await generate_discovery_questions(icp, "qualification"),
        }
        if trace:
            total_questions = len(playbook_content["discovery_questions"].get("initial", [])) + \
                             len(playbook_content["discovery_questions"].get("qualification", []))
            await trace.log_info(f"Generated {total_questions} discovery questions")
    
    if "competitive_positioning" in sections:
        logger.info(f"Generating competitive positioning for ICP {icp.name}")
        if trace:
            await trace.log_info("Generating competitive positioning")
        competitive = await generate_competitive_positioning(icp, competitors)
        playbook_content["competitive_matrix"] = competitive.get("competitors", {})
        playbook_content["positioning_statement"] = competitive.get("positioning_statement", "")
        if trace:
            await trace.log_info(f"Generated positioning for {len(playbook_content['competitive_matrix'])} competitors")
    
    return playbook_content


async def create_or_update_playbook(
    session: AsyncSession,
    icp_id: UUID,
    name: Optional[str] = None,
    competitors: Optional[List[str]] = None,
) -> GrowthPlaybook:
    """
    Generate and save a playbook for an ICP.
    
    If a playbook already exists for this ICP, creates a new version.
    """
    # Create trace for playbook generation
    trace = ChatTraceLogger(
        session,
        context_type=GROWTH_PLAYBOOK_CONTEXT,
        prompt_key="create_playbook",
    )
    
    try:
        await trace.start()
        
        # Get ICP
        result = await session.execute(
            select(GrowthICP).where(GrowthICP.id == icp_id)
        )
        icp = result.scalar_one_or_none()
        
        if not icp:
            await trace.log_error(f"ICP {icp_id} not found")
            await trace.complete(success=False, error="ICP not found")
            raise ValueError(f"ICP {icp_id} not found")
        
        trace.set_title(f"Generate Playbook: {icp.name}")
        await trace.log_info("Starting playbook generation", {
            "icp_id": str(icp_id),
            "icp_name": icp.name,
            "competitors": competitors,
        })
        
        # Generate playbook content
        content = await generate_full_playbook(session, icp_id, competitors, trace=trace)
        
        # Check for existing playbook
        result = await session.execute(
            select(GrowthPlaybook)
            .where(
                GrowthPlaybook.icp_id == icp_id,
                GrowthPlaybook.business_profile_id == icp.business_profile_id,
            )
            .order_by(GrowthPlaybook.version.desc())
            .limit(1)
        )
        existing = result.scalar_one_or_none()
        
        # Create new playbook
        new_version = (existing.version + 1.0) if existing else 1.0
        
        playbook = GrowthPlaybook(
            icp_id=icp_id,
            business_profile_id=icp.business_profile_id,
            name=name or f"{icp.name} Playbook v{new_version}",
            description=f"AI-generated playbook for {icp.name}",
            value_props=content.get("value_props", []),
            objection_handlers=content.get("objection_handlers", {}),
            discovery_questions=content.get("discovery_questions", {}).get("initial", []),
            competitive_matrix=content.get("competitive_matrix", {}),
            positioning_statement=content.get("positioning_statement"),
            version=new_version,
            parent_id=existing.id if existing else None,
        )
        
        session.add(playbook)
        await session.flush()
        
        logger.info(f"Created playbook {playbook.id} (v{new_version}) for ICP {icp.name}")
        
        await trace.log_info("Playbook created successfully", {
            "playbook_id": str(playbook.id),
            "version": new_version,
            "value_props_count": len(playbook.value_props or []),
            "objection_handlers_count": len(playbook.objection_handlers or {}),
            "discovery_questions_count": len(playbook.discovery_questions or []),
        })
        await trace.complete(success=True)
        
        return playbook
        
    except Exception as e:
        logger.error(f"Failed to create playbook: {e}")
        await trace.log_error(f"Playbook creation failed: {e}")
        await trace.complete(success=False, error=str(e))
        raise
