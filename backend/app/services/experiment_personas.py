"""
Default Persona Library for Growth Engine Experiments

Provides a library of default buyer personas for OASIS-style simulations.
These personas can be used out-of-the-box or customized.
"""
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.growth import GrowthPersona, PersonaType, NetworkRegion


# =============================================================================
# DEFAULT PERSONA DEFINITIONS
# =============================================================================

DEFAULT_PERSONAS = [
    # =========================================================================
    # CFO PERSONAS
    # =========================================================================
    {
        "name": "Sarah - CFO at Mid-Market SaaS",
        "persona_type": PersonaType.CFO.value,
        "company_size": "200-500",
        "industry": "saas",
        "years_experience": 15,
        "region": NetworkRegion.US_WEST.value,
        "pain_points": [
            "Month-end close takes 10+ days",
            "Audit readiness is always stressful",
            "Manual reconciliation errors",
            "Lack of real-time financial visibility",
            "Too many spreadsheets",
        ],
        "goals": [
            "Close books in 5 days or less",
            "Pass audits without findings",
            "Automate repetitive finance tasks",
            "Get real-time cash flow visibility",
            "Scale finance ops without adding headcount",
        ],
        "objections": [
            "We've tried automation tools before, they never work",
            "Our processes are too complex for AI",
            "Security concerns with financial data",
            "Integration with our existing tools is always painful",
            "Don't have time for a long implementation",
        ],
        "communication_style": "formal",
        "decision_factors": ["security", "integration", "roi", "support"],
        "engagement_probability": 0.3,
        "skepticism_level": 0.7,
        "research_depth": "deep",
        "preferred_platforms": ["linkedin"],
        "platform_activity_levels": {"linkedin": 0.8, "twitter_x": 0.2},
        "is_default": True,
    },
    {
        "name": "Michael - CFO at Fintech Startup",
        "persona_type": PersonaType.CFO.value,
        "company_size": "50-200",
        "industry": "fintech",
        "years_experience": 12,
        "region": NetworkRegion.US_EAST.value,
        "pain_points": [
            "Regulatory compliance complexity",
            "Rapid growth outpacing finance team",
            "Investor reporting demands",
            "Manual revenue recognition",
        ],
        "goals": [
            "Stay compliant with minimal overhead",
            "Scale operations efficiently",
            "Impress board with clean financials",
            "Automate investor reporting",
        ],
        "objections": [
            "We need something that understands fintech regulations",
            "How does this integrate with our banking APIs?",
            "Our auditors are very particular",
            "We're too busy to implement right now",
        ],
        "communication_style": "technical",
        "decision_factors": ["compliance", "integration", "speed", "expertise"],
        "engagement_probability": 0.4,
        "skepticism_level": 0.6,
        "research_depth": "deep",
        "preferred_platforms": ["linkedin", "twitter_x"],
        "platform_activity_levels": {"linkedin": 0.7, "twitter_x": 0.5},
        "is_default": True,
    },
    {
        "name": "James - CFO at E-commerce Company",
        "persona_type": PersonaType.CFO.value,
        "company_size": "100-300",
        "industry": "ecommerce",
        "years_experience": 10,
        "region": NetworkRegion.UK.value,
        "pain_points": [
            "Multi-currency complexity",
            "Inventory reconciliation nightmares",
            "Seasonal cash flow management",
            "Marketplace fee reconciliation",
        ],
        "goals": [
            "Real-time margin visibility by SKU",
            "Automated multi-currency consolidation",
            "Better cash flow forecasting",
            "Reduce time spent on marketplace reconciliation",
        ],
        "objections": [
            "Does this work with Shopify/Amazon?",
            "We have unique inventory requirements",
            "Our margins are thin, need clear ROI",
        ],
        "communication_style": "casual",
        "decision_factors": ["roi", "ease_of_use", "integration", "price"],
        "engagement_probability": 0.45,
        "skepticism_level": 0.5,
        "research_depth": "moderate",
        "preferred_platforms": ["linkedin", "twitter_x"],
        "platform_activity_levels": {"linkedin": 0.6, "twitter_x": 0.4},
        "is_default": True,
    },
    
    # =========================================================================
    # VP FINANCE PERSONAS
    # =========================================================================
    {
        "name": "Jennifer - VP Finance at Tech Company",
        "persona_type": PersonaType.VP_FINANCE.value,
        "company_size": "500-1000",
        "industry": "technology",
        "years_experience": 12,
        "region": NetworkRegion.US_WEST.value,
        "pain_points": [
            "FP&A team stretched too thin",
            "Board deck prep takes forever",
            "Budget vs actual variance analysis is manual",
            "Forecasting accuracy is poor",
        ],
        "goals": [
            "Build a world-class FP&A function",
            "Automate routine reporting",
            "Improve forecast accuracy",
            "Free up team for strategic work",
        ],
        "objections": [
            "We already use Anaplan/Adaptive",
            "Our CFO makes all vendor decisions",
            "Need to see how this fits our tech stack",
            "What's the implementation timeline?",
        ],
        "communication_style": "formal",
        "decision_factors": ["integration", "features", "team_buy_in", "support"],
        "engagement_probability": 0.35,
        "skepticism_level": 0.55,
        "research_depth": "deep",
        "preferred_platforms": ["linkedin"],
        "platform_activity_levels": {"linkedin": 0.85, "twitter_x": 0.15},
        "is_default": True,
    },
    
    # =========================================================================
    # CONTROLLER PERSONAS
    # =========================================================================
    {
        "name": "David - Controller at Growing SMB",
        "persona_type": PersonaType.CONTROLLER.value,
        "company_size": "50-200",
        "industry": "professional_services",
        "years_experience": 8,
        "region": NetworkRegion.US_EAST.value,
        "pain_points": [
            "Too much time on manual data entry",
            "Xero/QuickBooks limitations",
            "Revenue recognition complexity",
            "Bank reconciliation backlogs",
        ],
        "goals": [
            "Reduce time spent on bookkeeping",
            "Better deferred revenue tracking",
            "Faster monthly close",
            "More time for strategic analysis",
        ],
        "objections": [
            "We don't have budget for another tool",
            "Will this work with our accounting software?",
            "How long does implementation take?",
            "What if something goes wrong?",
        ],
        "communication_style": "casual",
        "decision_factors": ["price", "ease_of_use", "integration", "time_savings"],
        "engagement_probability": 0.5,
        "skepticism_level": 0.5,
        "research_depth": "moderate",
        "preferred_platforms": ["linkedin", "reddit"],
        "platform_activity_levels": {"linkedin": 0.5, "reddit": 0.4, "twitter_x": 0.2},
        "is_default": True,
    },
    {
        "name": "Maria - Controller at Healthcare Company",
        "persona_type": PersonaType.CONTROLLER.value,
        "company_size": "200-500",
        "industry": "healthcare",
        "years_experience": 10,
        "region": NetworkRegion.US_EAST.value,
        "pain_points": [
            "HIPAA compliance requirements",
            "Complex billing reconciliation",
            "Insurance payment tracking",
            "Multi-entity consolidation",
        ],
        "goals": [
            "Streamline revenue cycle",
            "Maintain HIPAA compliance",
            "Better visibility into AR aging",
            "Automate intercompany eliminations",
        ],
        "objections": [
            "Does this meet HIPAA requirements?",
            "Healthcare billing is very specialized",
            "We need BAA agreements",
            "How do you handle PHI?",
        ],
        "communication_style": "formal",
        "decision_factors": ["compliance", "security", "industry_expertise", "support"],
        "engagement_probability": 0.35,
        "skepticism_level": 0.65,
        "research_depth": "deep",
        "preferred_platforms": ["linkedin"],
        "platform_activity_levels": {"linkedin": 0.7},
        "is_default": True,
    },
    
    # =========================================================================
    # FOUNDER PERSONAS
    # =========================================================================
    {
        "name": "Alex - Technical Founder",
        "persona_type": PersonaType.FOUNDER.value,
        "company_size": "10-50",
        "industry": "saas",
        "years_experience": 5,
        "region": NetworkRegion.US_WEST.value,
        "pain_points": [
            "Hate dealing with finance stuff",
            "Spreadsheets are a mess",
            "Don't know if we're profitable",
            "Accountant gives me reports I don't understand",
        ],
        "goals": [
            "Spend minimal time on finance",
            "Know our real-time burn rate",
            "Be fundraise-ready at any time",
            "Automate everything possible",
        ],
        "objections": [
            "I don't have time for this",
            "Can't it just work automatically?",
            "My accountant should handle this",
            "Is there a free tier?",
        ],
        "communication_style": "casual",
        "decision_factors": ["ease_of_use", "automation", "price", "speed"],
        "engagement_probability": 0.6,
        "skepticism_level": 0.4,
        "research_depth": "surface",
        "preferred_platforms": ["twitter_x", "hackernews", "reddit"],
        "platform_activity_levels": {"twitter_x": 0.7, "hackernews": 0.5, "reddit": 0.4, "linkedin": 0.3},
        "is_default": True,
    },
    {
        "name": "Rachel - Non-Technical Founder",
        "persona_type": PersonaType.FOUNDER.value,
        "company_size": "20-50",
        "industry": "ecommerce",
        "years_experience": 7,
        "region": NetworkRegion.EU_WEST.value,
        "pain_points": [
            "Finance is overwhelming",
            "Don't trust the numbers",
            "Vendor payments are chaotic",
            "Cash flow surprises",
        ],
        "goals": [
            "Feel confident about our finances",
            "Never miss a payment",
            "Understand where money goes",
            "Look professional to investors",
        ],
        "objections": [
            "I'm not technical, will I understand it?",
            "We're bootstrapped, budget is tight",
            "My bookkeeper already does this",
            "What makes you different from QuickBooks?",
        ],
        "communication_style": "casual",
        "decision_factors": ["ease_of_use", "price", "support", "simplicity"],
        "engagement_probability": 0.55,
        "skepticism_level": 0.45,
        "research_depth": "moderate",
        "preferred_platforms": ["instagram", "linkedin"],
        "platform_activity_levels": {"instagram": 0.6, "linkedin": 0.5, "twitter_x": 0.3},
        "is_default": True,
    },
    
    # =========================================================================
    # HEAD OF ACCOUNTING PERSONAS
    # =========================================================================
    {
        "name": "Linda - Head of Accounting",
        "persona_type": PersonaType.HEAD_OF_ACCOUNTING.value,
        "company_size": "100-300",
        "industry": "manufacturing",
        "years_experience": 15,
        "region": NetworkRegion.US_EAST.value,
        "pain_points": [
            "Inventory costing complexity",
            "AP/AR process inefficiencies",
            "Staff turnover and training",
            "Month-end close crunch",
        ],
        "goals": [
            "Standardize processes",
            "Reduce errors",
            "Cross-train team",
            "Implement better controls",
        ],
        "objections": [
            "We've always done it this way",
            "My team isn't tech-savvy",
            "How does this handle inventory?",
            "Change management is hard here",
        ],
        "communication_style": "formal",
        "decision_factors": ["reliability", "support", "training", "ease_of_transition"],
        "engagement_probability": 0.3,
        "skepticism_level": 0.7,
        "research_depth": "deep",
        "preferred_platforms": ["linkedin"],
        "platform_activity_levels": {"linkedin": 0.6},
        "is_default": True,
    },
    
    # =========================================================================
    # BOOKKEEPER PERSONAS
    # =========================================================================
    {
        "name": "Tom - Bookkeeper at Agency",
        "persona_type": PersonaType.BOOKKEEPER.value,
        "company_size": "20-50",
        "industry": "agency",
        "years_experience": 5,
        "region": NetworkRegion.US_WEST.value,
        "pain_points": [
            "Multiple clients to manage",
            "Each client has different tools",
            "Manual expense categorization",
            "Client communication overhead",
        ],
        "goals": [
            "Serve more clients efficiently",
            "Reduce manual categorization",
            "Provide better client reports",
            "Work fewer hours",
        ],
        "objections": [
            "My clients use different software",
            "Will my clients accept this?",
            "I need something affordable",
            "How does billing work?",
        ],
        "communication_style": "casual",
        "decision_factors": ["price", "multi_client_support", "ease_of_use", "integrations"],
        "engagement_probability": 0.55,
        "skepticism_level": 0.45,
        "research_depth": "moderate",
        "preferred_platforms": ["reddit", "linkedin"],
        "platform_activity_levels": {"reddit": 0.6, "linkedin": 0.4, "twitter_x": 0.2},
        "is_default": True,
    },
]


# =============================================================================
# PERSONA MANAGEMENT FUNCTIONS
# =============================================================================

async def ensure_default_personas(session: AsyncSession) -> List[GrowthPersona]:
    """
    Ensure all default personas exist in the database.
    Creates them if they don't exist.
    
    Returns list of all default personas.
    """
    # Check if defaults already exist
    result = await session.execute(
        select(GrowthPersona).where(GrowthPersona.is_default == True)
    )
    existing = result.scalars().all()
    
    if len(existing) >= len(DEFAULT_PERSONAS):
        return existing
    
    # Get existing names to avoid duplicates
    existing_names = {p.name for p in existing}
    
    # Create missing personas
    created = []
    for persona_data in DEFAULT_PERSONAS:
        if persona_data["name"] not in existing_names:
            persona = GrowthPersona(**persona_data)
            session.add(persona)
            created.append(persona)
    
    if created:
        await session.commit()
        for p in created:
            await session.refresh(p)
    
    # Return all defaults
    result = await session.execute(
        select(GrowthPersona).where(GrowthPersona.is_default == True)
    )
    return result.scalars().all()


def get_persona_system_prompt(persona: GrowthPersona) -> str:
    """
    Generate a system prompt for LLM agent simulation.
    
    This prompt instructs the LLM to behave as the specified persona
    when evaluating outreach content.
    """
    pain_points_str = "\n".join(f"- {p}" for p in (persona.pain_points or []))
    goals_str = "\n".join(f"- {g}" for g in (persona.goals or []))
    objections_str = "\n".join(f"- {o}" for o in (persona.objections or []))
    decision_factors_str = "\n".join(f"- {d}" for d in (persona.decision_factors or []))
    
    return f"""You are simulating a {persona.persona_type} at a {persona.company_size} employee {persona.industry} company.

PERSONA: {persona.name}

PROFILE:
- Years of experience: {persona.years_experience}
- Region: {persona.region}
- Communication style: {persona.communication_style}
- Research depth when evaluating tools: {persona.research_depth}

PAIN POINTS (things that frustrate you):
{pain_points_str}

GOALS (what you want to achieve):
{goals_str}

COMMON OBJECTIONS (concerns you typically raise):
{objections_str}

DECISION FACTORS (what matters most to you, in order):
{decision_factors_str}

BEHAVIORAL NOTES:
- You have a {persona.skepticism_level:.0%} skepticism level toward sales pitches
- You typically do {persona.research_depth} research before decisions
- Your engagement probability is {persona.engagement_probability:.0%}

When evaluating outreach, respond authentically as this persona would.
Consider your pain points, goals, and typical objections.
Be realistic about whether you would actually engage with this content.
"""


def get_persona_by_type(personas: List[GrowthPersona], persona_type: str) -> List[GrowthPersona]:
    """Filter personas by type."""
    return [p for p in personas if p.persona_type == persona_type]


def get_persona_by_region(personas: List[GrowthPersona], region: str) -> List[GrowthPersona]:
    """Filter personas by region."""
    return [p for p in personas if p.region == region]


def get_persona_by_platform(personas: List[GrowthPersona], platform: str) -> List[GrowthPersona]:
    """Filter personas by preferred platform."""
    return [p for p in personas if platform in (p.preferred_platforms or [])]
