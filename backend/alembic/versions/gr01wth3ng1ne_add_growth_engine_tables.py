"""add growth engine tables

Revision ID: gr01wth3ng1ne
Revises: bb23cd45ef67
Create Date: 2026-01-16 00:00:00.000000

Growth Engine tables for:
- Demand Radar (topics, signals)
- Lead Discovery (ICPs, leads)
- Playbooks & Artifacts
- Operator Scorecard (metrics, bottlenecks)
- Experiment Lab (personas, experiments)
- Notion Integration (config)
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "gr01wth3ng1ne"
down_revision = "bb23cd45ef67"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # =========================================================================
    # DEMAND RADAR TABLES
    # =========================================================================

    # Growth Projects - workspace/grouping for topics and signals
    op.create_table(
        "growth_projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("color", sa.String(), nullable=True),
        sa.Column("icon", sa.String(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_projects_is_active", "growth_projects", ["is_active"])

    # Growth Topics - what to monitor
    op.create_table(
        "growth_topics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_projects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("keywords", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("subreddits", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("hn_tags", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("twitter_hashtags", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("linkedin_keywords", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("last_run_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_topics_is_active", "growth_topics", ["is_active"])
    op.create_index("ix_growth_topics_project_id", "growth_topics", ["project_id"])

    # Growth ICPs - Ideal Customer Profiles (needed before leads)
    op.create_table(
        "growth_icps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("industries", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("company_sizes", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("titles", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("tech_stack", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("trigger_signals", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("regions", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("scoring_weights", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_icps_is_active", "growth_icps", ["is_active"])

    # Growth Leads - qualified leads
    op.create_table(
        "growth_leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("linkedin_url", sa.String(), nullable=True),
        sa.Column("twitter_handle", sa.String(), nullable=True),
        sa.Column("company_name", sa.String(), nullable=True),
        sa.Column("company_domain", sa.String(), nullable=True),
        sa.Column("company_linkedin_url", sa.String(), nullable=True),
        sa.Column("job_title", sa.String(), nullable=True),
        sa.Column("icp_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_icps.id", ondelete="SET NULL"), nullable=True),
        sa.Column("icp_score", sa.Float(), nullable=True, server_default="0"),
        sa.Column("icp_match_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("enrichment_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("enrichment_status", sa.String(), nullable=True, server_default="'pending'"),
        sa.Column("enriched_at", sa.DateTime(), nullable=True),
        sa.Column("stage", sa.String(), nullable=False, server_default="'qualified'"),
        sa.Column("assigned_to", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("assignment_history", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("last_contacted_at", sa.DateTime(), nullable=True),
        sa.Column("last_contact_method", sa.String(), nullable=True),
        sa.Column("next_action", sa.String(), nullable=True),
        sa.Column("next_action_at", sa.DateTime(), nullable=True),
        sa.Column("activity_log", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("converted_at", sa.DateTime(), nullable=True),
        sa.Column("lost_at", sa.DateTime(), nullable=True),
        sa.Column("lost_reason", sa.String(), nullable=True),
    )
    op.create_index("ix_growth_leads_stage", "growth_leads", ["stage"])
    op.create_index("ix_growth_leads_icp_id", "growth_leads", ["icp_id"])
    op.create_index("ix_growth_leads_company_domain", "growth_leads", ["company_domain"])
    op.create_index("ix_growth_leads_created_at", "growth_leads", ["created_at"])

    # Demand Signals - captured from communities
    op.create_table(
        "demand_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_projects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("topic_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_topics.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source", sa.String(), nullable=False, server_default="'manual'"),
        sa.Column("source_url", sa.String(), nullable=True),
        sa.Column("source_id", sa.String(), nullable=True),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("author", sa.String(), nullable=True),
        sa.Column("author_profile_url", sa.String(), nullable=True),
        sa.Column("pain_points", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("buying_triggers", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("sentiment", sa.Float(), nullable=True),
        sa.Column("urgency_score", sa.Float(), nullable=True),
        sa.Column("stage", sa.String(), nullable=False, server_default="'signal'"),
        sa.Column("dismissed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("dismissed_reason", sa.String(), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("captured_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_demand_signals_project_id", "demand_signals", ["project_id"])
    op.create_index("ix_demand_signals_topic_id", "demand_signals", ["topic_id"])
    op.create_index("ix_demand_signals_source", "demand_signals", ["source"])
    op.create_index("ix_demand_signals_stage", "demand_signals", ["stage"])
    op.create_index("ix_demand_signals_dismissed", "demand_signals", ["dismissed"])
    op.create_index("ix_demand_signals_created_at", "demand_signals", ["created_at"])

    # =========================================================================
    # PLAYBOOK & ARTIFACT TABLES
    # =========================================================================

    # Growth Playbooks
    op.create_table(
        "growth_playbooks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("icp_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_icps.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("positioning_statement", sa.Text(), nullable=True),
        sa.Column("tagline", sa.String(), nullable=True),
        sa.Column("value_props", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("objection_handlers", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("proof_points", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("discovery_questions", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("competitive_matrix", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("version", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_playbooks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notion_page_id", sa.String(), nullable=True),
        sa.Column("notion_synced_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_playbooks_icp_id", "growth_playbooks", ["icp_id"])

    # Growth Artifacts
    op.create_table(
        "growth_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("playbook_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_playbooks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("artifact_type", sa.String(), nullable=False, server_default="'email_sequence'"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("status", sa.String(), nullable=False, server_default="'draft'"),
        sa.Column("version", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("growth_artifacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notion_page_id", sa.String(), nullable=True),
        sa.Column("notion_database_id", sa.String(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(), nullable=True),
    )
    op.create_index("ix_growth_artifacts_playbook_id", "growth_artifacts", ["playbook_id"])
    op.create_index("ix_growth_artifacts_artifact_type", "growth_artifacts", ["artifact_type"])
    op.create_index("ix_growth_artifacts_status", "growth_artifacts", ["status"])

    # =========================================================================
    # OPERATOR SCORECARD TABLES
    # =========================================================================

    # Growth Metrics - daily aggregated metrics
    op.create_table(
        "growth_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("signals_captured", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("signals_dismissed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_qualified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_contacted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_engaged", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("demos_booked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("conversions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("leads_lost", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("signal_to_qualified_rate", sa.Float(), nullable=True),
        sa.Column("qualified_to_contacted_rate", sa.Float(), nullable=True),
        sa.Column("contacted_to_engaged_rate", sa.Float(), nullable=True),
        sa.Column("engaged_to_demo_rate", sa.Float(), nullable=True),
        sa.Column("demo_to_conversion_rate", sa.Float(), nullable=True),
        sa.Column("by_channel", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("by_icp", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("artifact_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_metrics_date", "growth_metrics", ["date"], unique=True)

    # Growth Bottlenecks - identified issues in funnel
    op.create_table(
        "growth_bottlenecks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("funnel_stage", sa.String(), nullable=True),
        sa.Column("severity", sa.String(), nullable=False, server_default="'medium'"),
        sa.Column("impact_score", sa.Float(), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("recommendation", sa.Text(), nullable=True),
        sa.Column("recommended_actions", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("status", sa.String(), nullable=False, server_default="'open'"),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by", sa.String(), nullable=True),
        sa.Column("detected_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_bottlenecks_status", "growth_bottlenecks", ["status"])
    op.create_index("ix_growth_bottlenecks_severity", "growth_bottlenecks", ["severity"])

    # =========================================================================
    # EXPERIMENT LAB TABLES
    # =========================================================================

    # Growth Personas - simulated buyer personas
    op.create_table(
        "growth_personas",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("persona_type", sa.String(), nullable=False, server_default="'cfo'"),
        sa.Column("company_size", sa.String(), nullable=True),
        sa.Column("industry", sa.String(), nullable=True),
        sa.Column("years_experience", sa.Integer(), nullable=True),
        sa.Column("region", sa.String(), nullable=True, server_default="'us_west'"),
        sa.Column("pain_points", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("goals", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("objections", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("communication_style", sa.String(), nullable=True, server_default="'formal'"),
        sa.Column("decision_factors", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("engagement_probability", sa.Float(), nullable=True, server_default="0.5"),
        sa.Column("skepticism_level", sa.Float(), nullable=True, server_default="0.5"),
        sa.Column("research_depth", sa.String(), nullable=True, server_default="'moderate'"),
        sa.Column("preferred_platforms", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("platform_activity_levels", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_growth_personas_persona_type", "growth_personas", ["persona_type"])
    op.create_index("ix_growth_personas_is_default", "growth_personas", ["is_default"])

    # Growth Experiments - OASIS-style simulations
    op.create_table(
        "growth_experiments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("artifact_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("persona_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="[]"),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("status", sa.String(), nullable=False, server_default="'draft'"),
        sa.Column("progress", sa.Float(), nullable=True, server_default="0"),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("raw_results", postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default="{}"),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.String(), nullable=True),
    )
    op.create_index("ix_growth_experiments_status", "growth_experiments", ["status"])
    op.create_index("ix_growth_experiments_created_at", "growth_experiments", ["created_at"])

    # =========================================================================
    # NOTION INTEGRATION TABLE
    # =========================================================================

    op.create_table(
        "growth_notion_config",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("root_page_id", sa.String(), nullable=True),
        sa.Column("playbooks_db_id", sa.String(), nullable=True),
        sa.Column("artifacts_db_id", sa.String(), nullable=True),
        sa.Column("pipeline_db_id", sa.String(), nullable=True),
        sa.Column("experiments_db_id", sa.String(), nullable=True),
        sa.Column("metrics_page_id", sa.String(), nullable=True),
        sa.Column("is_connected", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True),
        sa.Column("last_sync_status", sa.String(), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    # Drop tables in reverse order (respecting foreign keys)
    op.drop_table("growth_notion_config")
    op.drop_table("growth_experiments")
    op.drop_table("growth_personas")
    op.drop_table("growth_bottlenecks")
    op.drop_table("growth_metrics")
    op.drop_table("growth_artifacts")
    op.drop_table("growth_playbooks")
    op.drop_table("demand_signals")
    op.drop_table("growth_leads")
    op.drop_table("growth_icps")
    op.drop_table("growth_topics")
    op.drop_table("growth_projects")
