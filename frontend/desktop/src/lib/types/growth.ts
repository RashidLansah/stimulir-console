/**
 * Growth Engine Type Definitions
 * Matches backend Pydantic schemas from backend/app/api/v1/growth.py
 */

// =============================================================================
// ENUMS
// =============================================================================

export type SignalSource =
  | 'reddit'
  | 'hackernews'
  | 'twitter_x'
  | 'linkedin'
  | 'web_search'
  | 'people'
  | 'company'
  | 'instagram'
  | 'producthunt'
  | 'substack'
  | 'g2'
  | 'manual';

export type PipelineStage =
  | 'signal'
  | 'qualified'
  | 'contacted'
  | 'engaged'
  | 'demo'
  | 'converted'
  | 'lost';

export type ArtifactType =
  | 'cold_email'
  | 'linkedin_message'
  | 'linkedin_sequence'
  | 'blog_post'
  | 'case_study'
  | 'one_pager'
  | 'battlecard'
  | 'roi_calculator'
  | 'demo_script'
  | 'discovery_call'
  | 'email_sequence'
  | 'landing_page'
  | 'objection_handler'
  | 'onboarding_guide'
  | 'content_chain'
  | 'company_research';

export type ArtifactStatus = 'draft' | 'review' | 'published' | 'archived';

export type ExperimentStatus = 'draft' | 'running' | 'completed' | 'failed' | 'cancelled';

export type PersonaType =
  | 'cfo'
  | 'vp_finance'
  | 'controller'
  | 'founder'
  | 'head_of_accounting'
  | 'finance_manager'
  | 'bookkeeper'
  | 'head_of_revops';

export type NetworkRegion = 'us_west' | 'us_east' | 'eu_west' | 'eu_central' | 'uk' | 'apac' | 'latam';

export type SocialPlatform = 'linkedin' | 'twitter_x' | 'reddit' | 'instagram' | 'hackernews' | 'producthunt';

export type BottleneckSeverity = 'critical' | 'high' | 'medium' | 'low' | 'warning' | 'info';

// =============================================================================
// PROJECT TYPES
// =============================================================================

export interface GrowthProject {
  id: string;
  name: string;
  description?: string;
  color?: string;
  icon?: string;
  is_active: boolean;
  is_default: boolean;
  topic_count: number;
  signal_count: number;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreate {
  name: string;
  description?: string;
  color?: string;
  icon?: string;
}

export interface ProjectUpdate {
  name?: string;
  description?: string;
  color?: string;
  icon?: string;
  is_active?: boolean;
}

// =============================================================================
// TOPIC & SIGNAL TYPES
// =============================================================================

export interface GrowthTopic {
  id: string;
  project_id?: string;
  name: string;
  description?: string;
  platform?: string;  // reddit, linkedin, web_search, twitter, hackernews, instagram, producthunt, substack
  keywords: string[];
  subreddits: string[];
  hn_tags: string[];
  twitter_hashtags: string[];
  linkedin_keywords: string[];
  people_filters?: string[];
  exa_max_results?: number;
  linkedin_groups?: Array<{ name: string; url?: string; members?: number }>;
  substack_publications?: string[];
  lookback_window?: '24h' | '3d' | '7d' | '30d';
  is_active: boolean;
  signal_count?: number;
  last_run_at?: string;  // Backend uses 'last_run_at'
  created_at: string;
  updated_at?: string;
}

export interface TopicCreate {
  project_id?: string;
  name: string;
  platform: string;  // Required: reddit, linkedin, web_search, twitter, hackernews, instagram, producthunt, substack
  description?: string;
  keywords?: string[];
  subreddits?: string[];
  hn_tags?: string[];
  twitter_hashtags?: string[];
  linkedin_keywords?: string[];
  people_filters?: string[];
  exa_max_results?: number;
  linkedin_groups?: Array<{ name: string; url?: string; members?: number }>;
  substack_publications?: string[];
  lookback_window?: '24h' | '3d' | '7d' | '30d';
  is_active?: boolean;
}

export interface TopicUpdate {
  project_id?: string;
  name?: string;
  description?: string;
  keywords?: string[];
  subreddits?: string[];
  hn_tags?: string[];
  twitter_hashtags?: string[];
  linkedin_keywords?: string[];
  people_filters?: string[];
  exa_max_results?: number;
  substack_publications?: string[];
  lookback_window?: '24h' | '3d' | '7d' | '30d';
  is_active?: boolean;
}

export interface SignalComment {
  author: string;
  text: string;
  score?: number;
  posted_ago?: string;
}

export interface DemandSignal {
  id: string;
  project_id?: string;
  topic_id?: string;
  source?: SignalSource;
  source_id?: string;
  source_url?: string;
  author?: string;  // Backend uses 'author', not 'author_handle'
  author_profile_url?: string;
  author_title?: string;  // Job title extracted from profile (LinkedIn/Twitter)
  author_company?: string;  // Company extracted from profile
  author_bio?: string;  // Bio/headline from profile
  author_data?: {  // Additional profile metadata
    followers?: number;
    connections?: number;
    location?: string;
    [key: string]: any;
  };
  title?: string;
  content?: string;
  comments?: SignalComment[];  // Structured comments array
  score?: number;  // Post score/upvotes
  num_comments?: number;  // Total comment count
  posted_ago?: string;  // Original relative time e.g. "22h ago", "2d ago"
  pain_points?: string[];
  buying_triggers?: string[];
  sentiment?: number;  // Backend returns float, not string
  urgency_score?: number;
  engagement?: {  // Optional engagement metrics (legacy)
    likes?: number;
    comments?: number;
    shares?: number;
  };
  stage: PipelineStage;  // Backend uses 'stage' instead of is_qualified
  dismissed: boolean;  // Backend uses 'dismissed', not 'is_dismissed'
  dismissed_reason?: string;
  lead_id?: string;  // Backend uses 'lead_id', not 'converted_lead_id'
  captured_at?: string;
  created_at: string;
  // Analysis insight
  has_insight?: boolean;  // True if AI analysis exists for this signal
  insight_id?: string;    // ID of the insight if exists
}

export interface SignalCreate {
  topic_id?: string;
  source: SignalSource;
  source_url?: string;
  author?: string;
  title?: string;
  content?: string;
  pain_points?: string[];
  buying_triggers?: string[];
}

export interface SignalUpdate {
  source?: SignalSource | string;
  source_url?: string;
  author?: string;
  title?: string;
  content?: string;
  stage?: PipelineStage;
  pain_points?: string[];
  buying_triggers?: string[];
}

// =============================================================================
// ICP & LEAD TYPES
// =============================================================================

export interface GrowthICP {
  id: string;
  name: string;
  description?: string;
  industries: string[];
  company_sizes: string[];
  titles: string[];
  regions: string[];
  tech_stack: string[];
  trigger_signals: string[];
  scoring_weights?: Record<string, number>;
  is_active: boolean;
  created_at: string;
}

export interface ICPCreate {
  name: string;
  description?: string;
  industries?: string[];
  company_sizes?: string[];
  titles?: string[];
  regions?: string[];
  tech_stack?: string[];
  trigger_signals?: string[];
  scoring_weights?: Record<string, number>;
  is_active?: boolean;
}

export interface ICPUpdate extends Partial<ICPCreate> {
  is_active?: boolean;
}

export interface LeadAssignee {
  id: string;
  name: string;
  email?: string;
  avatar?: string;
}

export interface GrowthLead {
  id: string;
  name: string;
  title?: string;
  company_name?: string;
  company_url?: string;
  email?: string;
  phone?: string;
  linkedin_url?: string;
  twitter_handle?: string;
  source_signal_id?: string;
  icp_id?: string;
  icp_name?: string;
  icp_score?: number;
  stage: PipelineStage;
  deal_value?: number;
  assigned_to: string[];
  assignees?: LeadAssignee[];
  enrichment_data?: Record<string, any>;
  enrichment_status?: 'pending' | 'in_progress' | 'completed' | 'failed';
  activity_log?: Array<{
    action: string;
    timestamp: string;
    user_id?: string;
    details?: any;
    notes?: string;
  }>;
  notes?: string;
  tags?: string[];
  last_contacted_at?: string;
  next_action?: string;
  next_action_at?: string;
  last_activity_at?: string;
  created_at: string;
  updated_at: string;
}

export interface LeadCreate {
  name: string;
  title?: string;
  company_name?: string;
  company_url?: string;
  email?: string;
  phone?: string;
  linkedin_url?: string;
  twitter_handle?: string;
  source_signal_id?: string;
  icp_id?: string;
  stage?: PipelineStage;
  deal_value?: number;
  notes?: string;
  tags?: string[];
  assigned_to?: string[];
}

export interface LeadUpdate extends Partial<LeadCreate> {}

export interface LeadStageUpdate {
  stage: PipelineStage;
  reason?: string;
}

export interface LeadAssignUpdate {
  assigned_to: string[];
  assigned_by: string;
}

// =============================================================================
// PLAYBOOK & ARTIFACT TYPES
// =============================================================================

export interface GrowthPlaybook {
  id: string;
  name: string;
  description?: string;
  icp_id?: string;
  icp_name?: string;
  stages?: string[];
  positioning_statement?: string;
  tagline?: string;
  value_props?: any[];
  objection_handlers?: Record<string, string>;
  proof_points?: any[];
  discovery_questions?: string[];
  status: 'draft' | 'active' | 'archived';
  conversion_rate?: number;
  artifacts_count?: number;
  version?: number;
  notion_page_id?: string;
  created_at: string;
  updated_at: string;
}

export interface PlaybookCreate {
  name: string;
  description?: string;
  icp_id?: string;
  stages?: string[];
  positioning_statement?: string;
  tagline?: string;
  value_props?: any[];
  objection_handlers?: Record<string, string>;
  proof_points?: any[];
  discovery_questions?: string[];
}

export interface PlaybookUpdate extends Partial<PlaybookCreate> {
  status?: 'draft' | 'active' | 'archived';
}

export interface GrowthArtifact {
  id: string;
  name: string;  // Backend uses 'name', not 'title'
  artifact_type: ArtifactType;
  description?: string;
  content?: string | Record<string, any>;
  playbook_id?: string;
  playbook_name?: string;
  icp_id?: string;
  icp_name?: string;
  lead_id?: string;
  lead_name?: string;
  lead_context?: {
    name?: string;
    company?: string;
    title?: string;
    email?: string;
    linkedin_url?: string;
    industry?: string;
    company_size?: string;
    location?: string;
    signals?: any[];
    notes?: string;
  };
  status: ArtifactStatus;
  version?: number;
  metrics?: {
    views?: number;
    clicks?: number;
    conversions?: number;
    response_rate?: number;
  };
  notion_page_id?: string;
  published_at?: string;
  created_at: string;
  updated_at: string;
}

export interface ArtifactCreate {
  name: string;  // Backend uses 'name', not 'title'
  artifact_type: ArtifactType;
  description?: string;
  content?: string | Record<string, any>;
  playbook_id?: string;
  icp_id?: string;
  lead_id?: string;
  status?: ArtifactStatus;
}

export interface ArtifactUpdate extends Partial<ArtifactCreate> {
  status?: ArtifactStatus;
}

export interface ArtifactGenerateRequest {
  artifact_type: ArtifactType;
  icp_id?: string;
  playbook_id?: string;
  lead_id?: string;
  name?: string;  // Optional name for the artifact
  context?: string;  // Additional text context for LLM
  // Lead context snapshot for personalization (auto-populated from lead or provided)
  lead_context?: {
    name?: string;
    company?: string;
    title?: string;
    email?: string;
    linkedin_url?: string;
    industry?: string;
    company_size?: string;
    location?: string;
    signals?: any[];
    notes?: string;
  };
}

// =============================================================================
// PIPELINE TYPES
// =============================================================================

export interface PipelineView {
  [stage: string]: GrowthLead[];
}

export interface PipelineStats {
  total_leads: number;
  by_stage: Record<string, number>;
  by_icp: Record<string, number>;
  avg_time_in_stage: Record<string, number>;
}

export interface BulkMoveRequest {
  lead_ids: string[];
  target_stage: PipelineStage;
  reason?: string;
}

// =============================================================================
// METRICS & BOTTLENECK TYPES
// =============================================================================

export interface GrowthMetric {
  id: string;
  date: string;
  signals_captured: number;
  signals_dismissed: number;
  leads_qualified: number;
  leads_contacted: number;
  leads_engaged: number;
  demos_booked: number;
  conversions: number;
  leads_lost: number;
  signal_to_qualified_rate?: number;
  qualified_to_contacted_rate?: number;
  contacted_to_engaged_rate?: number;
  engaged_to_demo_rate?: number;
  demo_to_conversion_rate?: number;
  by_channel: Record<string, number>;
  by_icp: Record<string, number>;
}

export interface MetricTrends {
  '7d': {
    signals: number;
    leads: number;
    conversions: number;
  };
  '30d': {
    signals: number;
    leads: number;
    conversions: number;
  };
}

export interface GrowthBottleneck {
  id: string;
  title: string;
  description?: string;
  funnel_stage?: string;
  severity: BottleneckSeverity;
  impact_score?: number;
  evidence: Record<string, any>;
  recommendation?: string;
  recommended_actions: string[];
  status: string;
  detected_at: string;
}

export interface GrowthRecommendation {
  priority: 'high' | 'medium' | 'low';
  action?: string;
  impact?: string;
  source?: string;
  bottleneck_id?: string;
}

// =============================================================================
// PERSONA & EXPERIMENT TYPES
// =============================================================================

export interface GrowthPersona {
  id: string;
  name: string;
  persona_type: string;
  company_size?: string;
  industry?: string;
  years_experience?: number;
  region: string;
  pain_points: string[];
  goals: string[];
  objections: string[];
  communication_style: string;
  decision_factors: string[];
  engagement_probability: number;
  skepticism_level: number;
  research_depth: string;
  preferred_platforms: string[];
  platform_activity_levels: Record<string, number>;
  is_default: boolean;
  created_at: string;
}

export interface PersonaCreate {
  name: string;
  persona_type?: string;
  company_size?: string;
  industry?: string;
  years_experience?: number;
  region?: string;
  pain_points?: string[];
  goals?: string[];
  objections?: string[];
  decision_factors?: string[];
  communication_style?: string;
  engagement_probability?: number;
  skepticism_level?: number;
  research_depth?: string;
  preferred_platforms?: string[];
  platform_activity_levels?: Record<string, number>;
}

export interface PersonaUpdate extends Partial<PersonaCreate> {}

export interface ExperimentConfig {
  num_personas?: number;
  rounds: number;
  personas_per_round?: number;
  platforms: SocialPlatform[];
  regions: NetworkRegion[];
  simulation_mode?: 'manual' | 'scheduled';
  schedule?: {
    cron?: string;
    interval_minutes?: number;
  } | null;
  platform_weights?: Partial<Record<SocialPlatform, number>>;
  persona_distribution?: Record<string, number>;
  scenario_templates?: string[];
  lead_outcomes?: Record<string, number>;
  playbook_variants?: string[];
  artifact_variants?: string[];
  platform_scan_enabled?: boolean;
  platform_scan_mode?: 'signals_db' | 'browser';
  platform_scan_lookback_days?: number;
  society_node_count?: number;
}

export interface ExperimentResults {
  total_interactions: number;
  positive_responses: number;
  negative_responses: number;
  neutral_responses: number;
  response_rate: number;
  by_platform: Record<SocialPlatform, {
    interactions: number;
    positive: number;
    negative: number;
    neutral: number;
    response_rate: number;
  }>;
  by_region: Record<NetworkRegion, {
    interactions: number;
    positive: number;
    negative: number;
    neutral: number;
    response_rate: number;
  }>;
  by_persona_type: Record<PersonaType, {
    interactions: number;
    positive: number;
    negative: number;
    neutral: number;
    response_rate: number;
  }>;
  key_insights: string[];
  recommendations: string[];
  confidence_score: number;
  raw_interactions?: Array<{
    persona_id: string;
    platform: SocialPlatform;
    region: NetworkRegion;
    response: 'positive' | 'negative' | 'neutral';
    reasoning?: string;
  }>;
}

export interface GrowthExperiment {
  id: string;
  name: string;
  description?: string;
  hypothesis: string;
  artifact_ids: string[];
  artifact_titles?: string[];
  persona_ids: string[];
  persona_names?: string[];
  config: ExperimentConfig;
  status: ExperimentStatus;
  progress?: number;
  results?: ExperimentResults;
  raw_results?: Record<string, any>;
  error_message?: string;
  started_at?: string;
  completed_at?: string;
  created_at: string;
  updated_at: string;
}

export interface ExperimentCreate {
  name: string;
  description?: string;
  hypothesis: string;
  artifact_ids?: string[];
  persona_ids: string[];
  config: ExperimentConfig;
}

export interface ExperimentUpdate {
  name?: string;
  description?: string;
  hypothesis?: string;
  artifact_ids?: string[];
  persona_ids?: string[];
  config?: Partial<ExperimentConfig>;
}

// =============================================================================
// NOTION TYPES
// =============================================================================

export interface NotionConfig {
  id: string;
  root_page_id: string;
  page_ids: Record<string, string>;
  integration_token?: string;
  setup_completed_at?: string;
  last_sync_at?: string;
  created_at: string;
  updated_at: string;
}

export interface NotionSetupRequest {
  root_page_id: string;
  integration_token?: string;
}

export interface NotionStatus {
  configured: boolean;
  setup_completed: boolean;
  root_page_id?: string;
  page_ids: Record<string, string>;
  last_sync?: string;
  setup_completed_at?: string;
}

export interface NotionSyncResult {
  success: boolean;
  leads_synced: number;
  artifacts_synced: number;
  playbooks_synced: number;
  errors: string[];
}

// =============================================================================
// API RESPONSE TYPES
// =============================================================================

export interface ApiResponse<T> {
  success: boolean;
  data?: T;
  error?: {
    code: string;
    message: string;
    details?: any;
  };
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

// =============================================================================
// BROWSER WORKER POOL TYPES (Multi-worker mode)
// =============================================================================

export type WorkerStatus = 'starting' | 'idle' | 'busy' | 'streaming' | 'error' | 'stopping' | 'stopped';

export interface WorkerInfo {
  id: string;
  status: WorkerStatus;
  task_id: string | null;
  task_name: string | null;
  platform: string | null;
  started_at: string | null;
  last_active_at: string;
  recording: boolean;
  stream_clients: number;
}

export interface WorkerThumbnail {
  id: string;
  status: WorkerStatus;
  task_id: string | null;
  thumbnail: string; // base64 JPEG
}

export interface ThumbnailsMessage {
  workers: WorkerThumbnail[];
}

export interface WorkerPoolStats {
  total_workers: number;
  min_workers: number;
  max_workers: number;
  idle_timeout: number;
  by_status: Record<string, number>;
  thumbnail_subscribers: number;
}

export interface WorkerListResponse {
  workers: WorkerInfo[];
  pool_stats: WorkerPoolStats;
  error?: string;
}

// =============================================================================
// GROWTH RECORDINGS TYPES
// =============================================================================

export interface GrowthRecording {
  task_id: string;
  video_url: string | null;
  trace_url: string | null;
  video_size_bytes: number;
  trace_size_bytes: number;
  created_at: string;
}

export interface ActiveGrowthTask {
  task_id: string;
  worker_id?: string;
  platform?: string;
  topic_name?: string;
  started_at: string | null;
}

export interface ActiveTasksResponse {
  active_tasks: ActiveGrowthTask[];
  count: number;
}
