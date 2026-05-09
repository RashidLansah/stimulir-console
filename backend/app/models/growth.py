"""
Growth Engine Models

Database models for the Growth Engine feature including:
- Demand Radar (topics, signals)
- Lead Discovery (ICPs, leads)
- Playbooks & Artifacts
- Pipeline management
- Operator Scorecard metrics
- Experiment Lab (simulations, personas)
"""
from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Integer, Boolean, Text, Date, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from app.core.database import Base
import uuid
from datetime import datetime
import enum


# =============================================================================
# ENUMS
# =============================================================================

class SignalSource(str, enum.Enum):
    """Sources for demand signals."""
    REDDIT = "reddit"
    HACKERNEWS = "hackernews"
    TWITTER_X = "twitter_x"
    LINKEDIN = "linkedin"
    WEB_SEARCH = "web_search"
    PEOPLE = "people"
    COMPANY = "company"
    INSTAGRAM = "instagram"
    PRODUCTHUNT = "producthunt"
    SUBSTACK = "substack"
    MANUAL = "manual"


class PipelineStage(str, enum.Enum):
    """Pipeline stages for signals and leads."""
    SIGNAL = "signal"
    QUALIFIED = "qualified"
    CONTACTED = "contacted"
    ENGAGED = "engaged"
    DEMO = "demo"
    CONVERTED = "converted"
    LOST = "lost"


class ArtifactType(str, enum.Enum):
    """Types of GTM artifacts."""
    EMAIL_SEQUENCE = "email_sequence"
    LANDING_PAGE = "landing_page"
    DEMO_SCRIPT = "demo_script"
    LINKEDIN_SEQUENCE = "linkedin_sequence"
    OBJECTION_HANDLER = "objection_handler"
    CASE_STUDY = "case_study"
    ONE_PAGER = "one_pager"
    COMPANY_RESEARCH = "research_company"


class ArtifactStatus(str, enum.Enum):
    """Status of artifacts."""
    DRAFT = "draft"
    APPROVED = "approved"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class ExperimentStatus(str, enum.Enum):
    """Status of experiments."""
    DRAFT = "draft"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class PersonaType(str, enum.Enum):
    """Types of buyer personas for simulation."""
    CFO = "cfo"
    VP_FINANCE = "vp_finance"
    CONTROLLER = "controller"
    HEAD_OF_REVOPS = "head_of_revops"
    BOOKKEEPER = "bookkeeper"
    FOUNDER = "founder"
    HEAD_OF_ACCOUNTING = "head_of_accounting"
    FINANCE_MANAGER = "finance_manager"


class NetworkRegion(str, enum.Enum):
    """Geographic regions for network simulation."""
    US_WEST = "us_west"
    US_EAST = "us_east"
    EU_WEST = "eu_west"
    EU_CENTRAL = "eu_central"
    UK = "uk"
    APAC = "apac"
    LATAM = "latam"


class SocialPlatform(str, enum.Enum):
    """Social platforms for simulation."""
    LINKEDIN = "linkedin"
    TWITTER_X = "twitter_x"
    REDDIT = "reddit"
    INSTAGRAM = "instagram"
    HACKERNEWS = "hackernews"
    PRODUCTHUNT = "producthunt"


class AnalysisAction(str, enum.Enum):
    """Recommended actions from signal analysis."""
    RESPOND = "respond"       # High intent - draft response ready
    QUALIFY = "qualify"       # Needs enrichment to determine fit
    MONITOR = "monitor"       # Interesting but not actionable yet
    IGNORE = "ignore"         # Not relevant to ICP


class AnalysisStep(str, enum.Enum):
    """Steps in the analysis agent pipeline."""
    QUEUED = "queued"
    LOADING_CONTEXT = "loading_context"
    LOADING_PLAYBOOK = "loading_playbook"
    ANALYZING = "analyzing"
    GENERATING_RESPONSE = "generating_response"
    STORING = "storing"
    COMPLETED = "completed"
    FAILED = "failed"


class QueueStatus(str, enum.Enum):
    """Status for queue-based job processing."""
    PENDING = "pending"       # Waiting to be picked up
    PROCESSING = "processing" # Currently being processed by worker
    COMPLETED = "completed"   # Successfully completed
    FAILED = "failed"         # Failed after retries


# =============================================================================
# DEMAND RADAR MODELS
# =============================================================================

class GrowthProject(Base):
    """
    Projects for organizing topics and signals.
    Acts as a workspace filter to group related research efforts.
    """
    __tablename__ = "growth_projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String, nullable=False)  # e.g., "Q1 Bookkeeping Campaign"
    description = Column(Text, nullable=True)
    color = Column(String, nullable=True)  # Hex color for UI (e.g., "#FF6B6B")
    icon = Column(String, nullable=True)  # Icon name or emoji

    # Status
    is_active = Column(Boolean, default=True)
    is_default = Column(Boolean, default=False)  # Default project for new topics/signals

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    topics = relationship("GrowthTopic", back_populates="project")
    signals = relationship("DemandSignal", back_populates="project")


class GrowthTopic(Base):
    """
    Tracked topics for demand radar.
    Defines what keywords/subreddits/channels to monitor.
    """
    __tablename__ = "growth_topics"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    project_id = Column(UUID(as_uuid=True), ForeignKey("growth_projects.id"), nullable=True)
    name = Column(String, nullable=False)  # e.g., "month-end close pain"
    description = Column(Text, nullable=True)

    # Platform this topic targets (required)
    platform = Column(String, nullable=True)  # reddit, linkedin, web_search, twitter, hackernews, instagram, producthunt, substack

    # Search configuration
    keywords = Column(JSONB, default=[])  # ["month-end close", "reconciliation nightmare"]
    subreddits = Column(JSONB, default=[])  # ["accounting", "bookkeeping", "smallbusiness"]
    hn_tags = Column(JSONB, default=[])  # ["Ask HN", "Show HN"]
    twitter_hashtags = Column(JSONB, default=[])  # ["#fintech", "#accounting"]
    linkedin_keywords = Column(JSONB, default=[])
    people_filters = Column(JSONB, default=[])  # ["all", "web_search", "linkedin", "other"]
    exa_max_results = Column(Integer, nullable=False, default=10, server_default="10")
    linkedin_groups = Column(JSONB, default=[])  # [{"name": "Accounting Professionals", "url": "..."}]
    substack_publications = Column(JSONB, default=[])  # ["fintech-weekly", "cfo-insights"]

    # Status
    is_active = Column(Boolean, default=True)
    # How far back radar scans should look when searching/scraping.
    # Supported values: 24h, 3d, 7d, 30d.
    lookback_window = Column(String, default="30d")
    last_run_at = Column(DateTime, nullable=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    project = relationship("GrowthProject", back_populates="topics")
    signals = relationship("DemandSignal", back_populates="topic")


class DemandSignal(Base):
    """
    Captured demand signals from communities.
    Each signal represents a post/comment showing buying intent or pain.
    """
    __tablename__ = "demand_signals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    project_id = Column(UUID(as_uuid=True), ForeignKey("growth_projects.id"), nullable=True)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("growth_topics.id"), nullable=True)

    # Source information
    source = Column(String, default=SignalSource.MANUAL.value)  # reddit, hackernews, etc.
    source_url = Column(String, nullable=True)
    source_id = Column(String, nullable=True)  # Post/comment ID from source platform

    # Content
    title = Column(String, nullable=True)
    content = Column(Text, nullable=True)  # Full post body text
    author = Column(String, nullable=True)
    author_profile_url = Column(String, nullable=True)

    # Extended author info (captured from LinkedIn, Twitter, etc.)
    author_title = Column(String, nullable=True)  # Job title e.g. "CFO at Acme Corp"
    author_company = Column(String, nullable=True)  # Company name
    author_bio = Column(String, nullable=True)  # Profile bio/summary
    author_data = Column(JSONB, default={})  # Additional author metadata

    # Structured comments - stored as JSON array
    # [{"author": "user1", "text": "comment text", "score": 10, "posted_ago": "2h ago"}, ...]
    comments = Column(JSONB, default=[])

    # Engagement metrics
    score = Column(Integer, nullable=True)  # Upvotes/points
    num_comments = Column(Integer, nullable=True)  # Total comment count
    posted_ago = Column(String, nullable=True)  # Original relative time e.g. "22h ago", "2d ago"

    # LLM-extracted insights
    pain_points = Column(JSONB, default=[])  # ["manual reconciliation", "audit trail missing"]
    buying_triggers = Column(JSONB, default=[])  # ["mentioned budget", "asked for recommendations"]
    sentiment = Column(Float, nullable=True)  # -1 to 1
    urgency_score = Column(Float, nullable=True)  # 0-1

    # Pipeline status
    stage = Column(String, default=PipelineStage.SIGNAL.value)
    dismissed = Column(Boolean, default=False)
    dismissed_reason = Column(String, nullable=True)

    # Link to lead if qualified
    lead_id = Column(UUID(as_uuid=True), ForeignKey("growth_leads.id"), nullable=True)

    # Timestamps
    captured_at = Column(DateTime, nullable=True)  # When the original post was made
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    project = relationship("GrowthProject", back_populates="signals")
    topic = relationship("GrowthTopic", back_populates="signals")
    lead = relationship("GrowthLead", back_populates="signals")


# =============================================================================
# ICP & LEAD MODELS
# =============================================================================

class GrowthICP(Base):
    """
    Ideal Customer Profile definitions.
    Used for lead scoring and playbook targeting.
    """
    __tablename__ = "growth_icps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String, nullable=False)  # "CFO at Mid-Market Fintech"
    description = Column(Text, nullable=True)

    # Constraints for matching
    industries = Column(JSONB, default=[])  # ["fintech", "saas", "ecommerce"]
    company_sizes = Column(JSONB, default=[])  # ["50-200", "200-500"]
    titles = Column(JSONB, default=[])  # ["CFO", "VP Finance", "Controller"]
    tech_stack = Column(JSONB, default=[])  # ["xero", "quickbooks", "netsuite"]
    trigger_signals = Column(JSONB, default=[])  # ["hiring finance", "funding round", "compliance mention"]
    regions = Column(JSONB, default=[])  # ["us_west", "uk", "eu_west"]

    # Scoring weights
    scoring_weights = Column(JSONB, default={})  # {"industry": 0.2, "title": 0.3, ...}

    # Status
    is_active = Column(Boolean, default=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    leads = relationship("GrowthLead", back_populates="icp")
    playbooks = relationship("GrowthPlaybook", back_populates="icp")
    artifacts = relationship("GrowthArtifact", back_populates="icp")


class GrowthLead(Base):
    """
    Qualified leads from signal discovery.
    Tracks through the sales pipeline.
    """
    __tablename__ = "growth_leads"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Identity
    email = Column(String, nullable=True)
    name = Column(String, nullable=True)
    linkedin_url = Column(String, nullable=True)
    twitter_handle = Column(String, nullable=True)

    # Company
    company_name = Column(String, nullable=True)
    company_domain = Column(String, nullable=True)
    company_linkedin_url = Column(String, nullable=True)
    job_title = Column(String, nullable=True)

    # ICP match
    icp_id = Column(UUID(as_uuid=True), ForeignKey("growth_icps.id"), nullable=True)
    icp_score = Column(Float, default=0.0)  # 0-100
    icp_match_reasons = Column(JSONB, default=[])  # Why they matched

    # Enrichment data (from browser agent)
    enrichment_data = Column(JSONB, default={})
    # Example: {
    #   "linkedin": {"title": "CFO", "company_size": "200-500", ...},
    #   "crunchbase": {"funding": "$10M Series A", ...},
    #   "g2": {"tools_used": ["Xero", "Slack"], ...},
    #   "twitter": {"followers": 5000, "recent_topics": [...], ...},
    #   "github": {"repos": [...], "languages": [...], ...},
    #   "website": {"team_size": 50, "open_roles": [...], ...}
    # }
    enrichment_status = Column(String, default="pending")  # pending, in_progress, completed, failed
    enriched_at = Column(DateTime, nullable=True)

    # Pipeline
    stage = Column(String, default=PipelineStage.QUALIFIED.value)

    # Multiple assignees (list of user emails/IDs)
    assigned_to = Column(JSONB, default=[])
    assignment_history = Column(JSONB, default=[])  # [{assignee, assigned_at, assigned_by}]

    # Outreach tracking
    last_contacted_at = Column(DateTime, nullable=True)
    last_contact_method = Column(String, nullable=True)  # email, linkedin, twitter
    next_action = Column(String, nullable=True)
    next_action_at = Column(DateTime, nullable=True)

    # Activity log
    activity_log = Column(JSONB, default=[])  # [{action, timestamp, by, notes}]

    # Notes
    notes = Column(Text, nullable=True)
    tags = Column(JSONB, default=[])

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    converted_at = Column(DateTime, nullable=True)
    lost_at = Column(DateTime, nullable=True)
    lost_reason = Column(String, nullable=True)

    # Relationships
    icp = relationship("GrowthICP", back_populates="leads")
    signals = relationship("DemandSignal", back_populates="lead")
    artifacts = relationship("GrowthArtifact", back_populates="lead")


# =============================================================================
# PLAYBOOK & ARTIFACT MODELS
# =============================================================================

class GrowthPlaybook(Base):
    """
    Per-ICP playbooks with messaging and positioning.
    Contains value props, objection handlers, and links to artifacts.
    """
    __tablename__ = "growth_playbooks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    icp_id = Column(UUID(as_uuid=True), ForeignKey("growth_icps.id"), nullable=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)

    # Positioning
    positioning_statement = Column(Text, nullable=True)
    tagline = Column(String, nullable=True)

    # Value propositions
    value_props = Column(JSONB, default=[])
    # Example: [
    #   {"headline": "Close books 5x faster", "description": "...", "proof": "..."},
    #   ...
    # ]

    # Objection handlers
    objection_handlers = Column(JSONB, default={})
    # Example: {
    #   "too expensive": "Our ROI calculator shows...",
    #   "already have a tool": "Unlike X, we...",
    # }

    # Proof points
    proof_points = Column(JSONB, default=[])
    # Example: [
    #   {"type": "stat", "content": "87% reduction in close time"},
    #   {"type": "case_study", "content": "Acme Corp saved 40 hours/month"},
    # ]

    # Discovery questions
    discovery_questions = Column(JSONB, default=[])

    # Competitive positioning
    competitive_matrix = Column(JSONB, default={})

    # Version control
    version = Column(Float, default=1.0)
    parent_id = Column(UUID(as_uuid=True), ForeignKey("growth_playbooks.id"), nullable=True)

    # Notion sync
    notion_page_id = Column(String, nullable=True)
    notion_synced_at = Column(DateTime, nullable=True)

    # Status: draft, active, archived
    status = Column(String, default="active")

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    icp = relationship("GrowthICP", back_populates="playbooks")
    artifacts = relationship("GrowthArtifact", back_populates="playbook")


class GrowthArtifact(Base):
    """
    Generated GTM artifacts (sequences, pages, scripts).
    Versioned and publishable to Notion.
    Can be linked to a specific lead for personalized outreach.
    """
    __tablename__ = "growth_artifacts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    playbook_id = Column(UUID(as_uuid=True), ForeignKey("growth_playbooks.id"), nullable=True)
    lead_id = Column(UUID(as_uuid=True), ForeignKey("growth_leads.id"), nullable=True)
    icp_id = Column(UUID(as_uuid=True), ForeignKey("growth_icps.id"), nullable=True)

    # Basic info
    name = Column(String, nullable=False)
    artifact_type = Column(String, default=ArtifactType.EMAIL_SEQUENCE.value)
    description = Column(Text, nullable=True)

    # Content (structured based on type)
    content = Column(JSONB, default={})
    # Examples by type:
    # email_sequence: {"steps": [{"day": 1, "subject": "...", "body": "...", "cta": "..."}]}
    # landing_page: {"hero": {...}, "features": [...], "testimonials": [...], "cta": {...}}
    # demo_script: {"intro": "...", "discovery": [...], "demo_flow": [...], "close": "..."}
    # linkedin_sequence: {"connection_request": "...", "followups": [...]}

    # Lead context snapshot (captured at generation time for reference)
    lead_context = Column(JSONB, default={})
    # Example: {"name": "John", "title": "VP Sales", "company": "Acme", "signal": "..."}

    # Status
    status = Column(String, default=ArtifactStatus.DRAFT.value)

    # Version control
    version = Column(Float, default=1.0)
    parent_id = Column(UUID(as_uuid=True), ForeignKey("growth_artifacts.id"), nullable=True)

    # Publishing
    notion_page_id = Column(String, nullable=True)
    notion_database_id = Column(String, nullable=True)
    published_at = Column(DateTime, nullable=True)

    # Performance tracking
    metrics = Column(JSONB, default={})
    # Example: {"opens": 150, "clicks": 45, "replies": 12, "conversions": 3}

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(String, nullable=True)  # User email

    # Relationships
    playbook = relationship("GrowthPlaybook", back_populates="artifacts")
    lead = relationship("GrowthLead", back_populates="artifacts")
    icp = relationship("GrowthICP", back_populates="artifacts")


# =============================================================================
# OPERATOR SCORECARD MODELS
# =============================================================================

class GrowthMetric(Base):
    """
    Daily metrics for operator scorecard.
    Aggregated from pipeline activity.
    """
    __tablename__ = "growth_metrics"
    __table_args__ = (
        UniqueConstraint(
            "business_profile_id",
            "date",
            name="uq_growth_metrics_business_profile_date",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    date = Column(Date, nullable=False, index=True)

    # Funnel metrics
    signals_captured = Column(Integer, default=0)
    signals_dismissed = Column(Integer, default=0)
    leads_qualified = Column(Integer, default=0)
    leads_contacted = Column(Integer, default=0)
    leads_engaged = Column(Integer, default=0)
    demos_booked = Column(Integer, default=0)
    conversions = Column(Integer, default=0)
    leads_lost = Column(Integer, default=0)

    # Conversion rates (calculated)
    signal_to_qualified_rate = Column(Float, nullable=True)
    qualified_to_contacted_rate = Column(Float, nullable=True)
    contacted_to_engaged_rate = Column(Float, nullable=True)
    engaged_to_demo_rate = Column(Float, nullable=True)
    demo_to_conversion_rate = Column(Float, nullable=True)

    # Channel breakdown
    by_channel = Column(JSONB, default={})
    # Example: {"reddit": {"signals": 10, "leads": 5}, "linkedin": {...}}

    # ICP breakdown
    by_icp = Column(JSONB, default={})

    # Artifact performance
    artifact_metrics = Column(JSONB, default={})

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)


class GrowthBottleneck(Base):
    """
    Identified bottlenecks in the growth funnel.
    Generated by analysis of metrics.
    """
    __tablename__ = "growth_bottlenecks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # What's broken
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)

    # Where in the funnel
    funnel_stage = Column(String, nullable=True)  # signal, qualified, contacted, etc.

    # Severity
    severity = Column(String, default="medium")  # low, medium, high, critical
    impact_score = Column(Float, nullable=True)  # Estimated impact on conversions

    # Evidence
    evidence = Column(JSONB, default={})
    # Example: {"metric": "signal_to_qualified_rate", "current": 0.15, "target": 0.25, "delta": -0.10}

    # Recommendation
    recommendation = Column(Text, nullable=True)
    recommended_actions = Column(JSONB, default=[])

    # Status
    status = Column(String, default="open")  # open, acknowledged, resolved
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String, nullable=True)

    # Metadata
    detected_at = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)


# =============================================================================
# EXPERIMENT LAB MODELS
# =============================================================================

class GrowthPersona(Base):
    """
    Simulated buyer personas for campaign testing (OASIS-style agents).
    Configurable with regional and platform behaviors.
    """
    __tablename__ = "growth_personas"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String, nullable=False)  # "CFO at Mid-Market Fintech"
    persona_type = Column(String, default=PersonaType.CFO.value)

    # Demographic profile
    company_size = Column(String, nullable=True)  # "50-200", "200-500"
    industry = Column(String, nullable=True)
    years_experience = Column(Integer, nullable=True)
    region = Column(String, default=NetworkRegion.US_WEST.value)

    # Psychographic profile
    pain_points = Column(JSONB, default=[])
    goals = Column(JSONB, default=[])
    objections = Column(JSONB, default=[])  # Common objections this persona has
    communication_style = Column(String, default="formal")  # formal, casual, technical
    decision_factors = Column(JSONB, default=[])  # ["price", "features", "support", "integration"]

    # Behavioral tendencies
    engagement_probability = Column(Float, default=0.5)  # 0-1, likelihood to engage
    skepticism_level = Column(Float, default=0.5)  # 0-1, how skeptical of sales
    research_depth = Column(String, default="moderate")  # surface, moderate, deep

    # Platform preferences
    preferred_platforms = Column(JSONB, default=[])  # ["linkedin", "twitter"]
    platform_activity_levels = Column(JSONB, default={})  # {"linkedin": 0.8, "twitter": 0.3}

    # Is this a default/template persona?
    is_default = Column(Boolean, default=False)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class GrowthExperiment(Base):
    """
    Experiment definitions and results (OASIS-style multi-agent simulation).
    Tests artifacts against simulated personas across platforms and regions.
    """
    __tablename__ = "growth_experiments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String, nullable=False)
    hypothesis = Column(Text, nullable=True)
    description = Column(Text, nullable=True)

    # What we're testing
    artifact_ids = Column(JSONB, default=[])  # UUIDs of artifacts being tested
    persona_ids = Column(JSONB, default=[])  # UUIDs of personas to use (empty = use defaults)

    # Simulation configuration
    config = Column(JSONB, default={})
    # Example config:
    # {
    #   "num_personas": 50,
    #   "rounds": 10,
    #   "regions": ["us_west", "eu_west", "uk"],
    #   "platforms": ["linkedin", "twitter_x", "reddit", "instagram"],
    #   "platform_weights": {"linkedin": 0.4, "twitter_x": 0.3, "reddit": 0.2, "instagram": 0.1},
    #   "persona_distribution": {"cfo": 0.2, "vp_finance": 0.3, "controller": 0.3, "bookkeeper": 0.2},
    #   "network_effects": true,
    #   "time_simulation": true
    # }

    # Status
    status = Column(String, default=ExperimentStatus.DRAFT.value)
    progress = Column(Float, default=0.0)  # 0-100 completion percentage

    # Results (populated after completion)
    results = Column(JSONB, default={})
    # Example results:
    # {
    #   "aggregate": {
    #     "open_rate": 0.32,
    #     "click_rate": 0.15,
    #     "reply_rate": 0.08,
    #     "conversion_score": 6.5,
    #     "objections_raised": [{"text": "...", "frequency": 15}, ...],
    #     "confusion_points": [...],
    #     "sticky_language": [...]
    #   },
    #   "by_platform": {
    #     "linkedin": {"open_rate": 0.35, "engagement": 0.22, ...},
    #     "twitter_x": {"engagement_rate": 0.12, ...},
    #     "reddit": {"upvote_ratio": 0.65, "comment_sentiment": 0.3, ...},
    #     "instagram": {"save_rate": 0.05, ...}
    #   },
    #   "by_region": {
    #     "us_west": {"conversion_score": 7.2, ...},
    #     "eu_west": {"conversion_score": 5.8, ...},
    #     "uk": {"conversion_score": 6.1, ...}
    #   },
    #   "by_persona_type": {
    #     "cfo": {"avg_score": 6.8, "top_objections": [...], ...},
    #     "controller": {"avg_score": 7.2, ...}
    #   },
    #   "insights": [
    #     "LinkedIn outperforms Twitter for CFO personas by 40%",
    #     "UK region shows lower engagement - consider localizing language",
    #     ...
    #   ]
    # }

    # Raw simulation data (for detailed analysis)
    raw_results = Column(JSONB, default={})

    # Timestamps
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = Column(String, nullable=True)


# =============================================================================
# GROWTH WORKER TASK QUEUE MODELS
# =============================================================================

class GrowthTaskType(str, enum.Enum):
    """Types of growth worker tasks."""
    RADAR_SCAN = "radar_scan"  # Scan a topic for signals
    ADHOC_RADAR_SEARCH = "adhoc_radar_search"  # Run a rich ad hoc radar search brief
    COMPANY_RESEARCH = "research_company"  # Research target companies and generate artifacts
    LEAD_ENRICHMENT = "lead_enrichment"  # Enrich a lead
    SIGNAL_ANALYSIS = "signal_analysis"  # Analyze a signal with LLM
    ARTIFACT_GENERATION = "artifact_generation"  # Generate an artifact
    EXPERIMENT_RUN = "experiment_run"  # Run an OASIS experiment


class GrowthTaskStatus(str, enum.Enum):
    """Status of growth worker tasks."""
    PENDING = "pending"  # Waiting to be picked up
    LEASED = "leased"  # Worker has leased this task
    RUNNING = "running"  # Actively being processed
    COMPLETED = "completed"  # Successfully finished
    FAILED = "failed"  # Failed after retries
    CANCELLED = "cancelled"  # Manually cancelled


class GrowthWorkerTask(Base):
    """
    Task queue for growth worker operations.

    Modeled after the research worker's Task model with lease-based execution:
    - Tasks are created with PENDING status
    - Worker leases a task (LEASED status) with SELECT FOR UPDATE SKIP LOCKED
    - Lease expires after timeout, task returns to PENDING for retry
    - After max_attempts, task moves to FAILED

    This enables:
    - Reliable execution with retries
    - Visibility into pending/running tasks
    - Recovery from worker crashes
    - Multiple workers (horizontal scaling)
    """
    __tablename__ = "growth_worker_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Task type and reference
    task_type = Column(String, default=GrowthTaskType.RADAR_SCAN.value, index=True)

    # References to related entities (based on task_type)
    topic_id = Column(UUID(as_uuid=True), ForeignKey("growth_topics.id"), nullable=True, index=True)
    lead_id = Column(UUID(as_uuid=True), ForeignKey("growth_leads.id"), nullable=True)
    signal_id = Column(UUID(as_uuid=True), ForeignKey("demand_signals.id"), nullable=True)
    artifact_id = Column(UUID(as_uuid=True), ForeignKey("growth_artifacts.id"), nullable=True)
    experiment_id = Column(UUID(as_uuid=True), ForeignKey("growth_experiments.id"), nullable=True)

    # Task configuration
    platform = Column(String, nullable=True)  # For radar_scan: reddit, hackernews, etc.
    prompt_name = Column(String, nullable=True)  # Name of the prompt being executed
    config = Column(JSONB, default={})  # Additional task-specific configuration

    # Status and execution tracking
    status = Column(String, default=GrowthTaskStatus.PENDING.value, index=True)
    priority = Column(Integer, default=0)  # Higher = more urgent

    # Lease management (for distributed execution)
    lease_id = Column(UUID(as_uuid=True), nullable=True)
    leased_by = Column(String, nullable=True)  # Worker ID that holds the lease
    leased_at = Column(DateTime, nullable=True)
    lease_expires_at = Column(DateTime, nullable=True, index=True)

    # Retry management
    attempt_count = Column(Integer, default=0)
    max_attempts = Column(Integer, default=3)
    last_attempt_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)

    # Results
    result = Column(JSONB, default={})
    signals_captured = Column(Integer, default=0)  # For radar_scan tasks

    # Trace integration
    trace_id = Column(UUID(as_uuid=True), nullable=True)  # Link to ChatTrace for debugging

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    topic = relationship("GrowthTopic", foreign_keys=[topic_id])
    lead = relationship("GrowthLead", foreign_keys=[lead_id])
    signal = relationship("DemandSignal", foreign_keys=[signal_id])
    artifact = relationship("GrowthArtifact", foreign_keys=[artifact_id])
    experiment = relationship("GrowthExperiment", foreign_keys=[experiment_id])


# =============================================================================
# ANALYSIS WORKER MODELS
# =============================================================================

class GrowthAnalysisConfig(Base):
    """
    Per-project configuration for the Analysis Worker.
    Controls when and how signals are analyzed.
    """
    __tablename__ = "growth_analysis_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    project_id = Column(UUID(as_uuid=True), ForeignKey("growth_projects.id"), unique=True, nullable=False)

    # Analysis toggle
    enabled = Column(Boolean, default=True)

    # Filtering rules - which signals to analyze
    min_engagement_score = Column(Integer, default=0)  # 0 = analyze all signals
    required_keywords = Column(JSONB, default=[])      # Must contain at least one
    excluded_keywords = Column(JSONB, default=[])      # Skip if contains any

    # Analysis features
    analyze_pain_points = Column(Boolean, default=True)
    analyze_competitors = Column(Boolean, default=True)
    analyze_trends = Column(Boolean, default=True)
    generate_responses = Column(Boolean, default=True)  # Draft responses using playbook

    # Playbook integration
    use_playbook = Column(Boolean, default=True)       # Feed playbook context to agent
    playbook_id = Column(UUID(as_uuid=True), ForeignKey("growth_playbooks.id"), nullable=True)  # Override default ICP playbook

    # Model configuration
    model_name = Column(String, default="MiniMaxAI/MiniMax-M2.5")
    temperature = Column(Float, default=0.7)
    max_tokens = Column(Integer, default=4096)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    project = relationship("GrowthProject", backref="analysis_config")
    playbook = relationship("GrowthPlaybook")


class GrowthInsight(Base):
    """
    Analysis results for a demand signal.
    Generated by the Analysis Worker using OpenCode + Playbook context.
    """
    __tablename__ = "growth_insights"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    signal_id = Column(UUID(as_uuid=True), ForeignKey("demand_signals.id"), nullable=False, index=True)
    project_id = Column(UUID(as_uuid=True), ForeignKey("growth_projects.id"), nullable=True, index=True)

    # Core analysis results
    intent_score = Column(Integer, default=0)  # 0-100, how likely to convert
    recommended_action = Column(String, default=AnalysisAction.MONITOR.value)
    action_rationale = Column(Text, nullable=True)  # Why this action

    # Pain points analysis (matched to ICP trigger signals)
    pain_points = Column(JSONB, default=[])
    # Example: [
    #   {"pain": "manual reconciliation", "matched_trigger": "accounting pain", "severity": "high", "icp_match": true},
    #   {"pain": "audit trail missing", "matched_trigger": null, "severity": "medium", "icp_match": false}
    # ]

    # Draft response (generated using playbook language)
    suggested_response = Column(Text, nullable=True)
    response_platform = Column(String, nullable=True)  # reddit, hackernews, etc.
    response_rationale = Column(Text, nullable=True)   # Why this response approach

    # Competitor intelligence
    competitor_mentions = Column(JSONB, default=[])
    # Example: [
    #   {"competitor": "Xero", "sentiment": "negative", "context": "too complex",
    #    "positioning_advice": "Emphasize ease of use - from playbook battlecard"}
    # ]

    # Content opportunities (for marketing team)
    content_opportunities = Column(JSONB, default=[])
    # Example: [
    #   {"topic": "month-end close automation", "format": "blog_post", "urgency": "high",
    #    "seed_content": "User mentioned struggling with...", "target_keywords": ["close automation"]}
    # ]

    # Trend analysis tags (for clustering signals)
    trend_tags = Column(JSONB, default=[])
    # Example: ["month-end-close", "audit-compliance", "startup-finance"]

    # Analysis metadata
    playbook_used = Column(Boolean, default=False)
    playbook_id = Column(UUID(as_uuid=True), ForeignKey("growth_playbooks.id"), nullable=True)
    model_used = Column(String, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    analysis_duration_ms = Column(Integer, nullable=True)

    # Raw LLM response (for debugging)
    raw_analysis = Column(JSONB, default={})

    # Status tracking
    status = Column(String, default=AnalysisStep.COMPLETED.value)
    error_message = Column(Text, nullable=True)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    # Relationships
    signal = relationship("DemandSignal", backref="insights")
    project = relationship("GrowthProject")
    playbook = relationship("GrowthPlaybook")


class GrowthAnalysisTask(Base):
    """
    Task queue for analysis worker operations.

    Uses DB polling pattern for reliable background processing:
    - API endpoint inserts task with status='pending'
    - Worker polls for pending tasks, claims with status='processing'
    - Worker updates to 'completed' or 'failed' when done

    Tracks analysis progress with step-by-step status for UI streaming.
    """
    __tablename__ = "growth_analysis_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    signal_id = Column(UUID(as_uuid=True), ForeignKey("demand_signals.id"), nullable=False, index=True)
    project_id = Column(UUID(as_uuid=True), ForeignKey("growth_projects.id"), nullable=True)

    # Queue status (for worker polling)
    status = Column(String, default=QueueStatus.PENDING.value, index=True)
    priority = Column(Integer, default=0)  # Higher = processed first
    worker_id = Column(String, nullable=True)  # Which worker claimed this task

    # Current step (for UI streaming)
    current_step = Column(String, default=AnalysisStep.QUEUED.value)
    step_progress = Column(Integer, default=0)  # 0-100 within current step
    step_message = Column(String, nullable=True)  # Human-readable status

    # Steps completed (for progress tracking)
    # Example: ["loading_context", "loading_playbook", "analyzing"]
    completed_steps = Column(JSONB, default=[])
    total_steps = Column(Integer, default=6)  # Total steps in pipeline

    # Result
    insight_id = Column(UUID(as_uuid=True), ForeignKey("growth_insights.id"), nullable=True)

    # Error handling
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    max_retries = Column(Integer, default=3)

    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    claimed_at = Column(DateTime, nullable=True)  # When worker claimed task

    # Relationships
    signal = relationship("DemandSignal")
    project = relationship("GrowthProject")
    insight = relationship("GrowthInsight")


# =============================================================================
# NOTION INTEGRATION MODELS
# =============================================================================

class GrowthNotionConfig(Base):
    """
    Notion workspace configuration for Growth Engine.
    Stores IDs of created pages/databases for syncing.
    """
    __tablename__ = "growth_notion_config"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("business_profiles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        unique=True,
    )

    # Root page
    root_page_id = Column(String, nullable=True)

    # Database IDs (created by setup)
    playbooks_db_id = Column(String, nullable=True)
    artifacts_db_id = Column(String, nullable=True)
    pipeline_db_id = Column(String, nullable=True)
    experiments_db_id = Column(String, nullable=True)
    metrics_page_id = Column(String, nullable=True)

    # Connection status
    is_connected = Column(Boolean, default=False)
    last_sync_at = Column(DateTime, nullable=True)
    last_sync_status = Column(String, nullable=True)  # success, partial, failed
    last_sync_error = Column(Text, nullable=True)

    # Metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
