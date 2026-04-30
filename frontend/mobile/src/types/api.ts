export interface Task {
  id: string;
  summary: string;
  status: string;
  task_type: string;
  confidence_score: number | null;
  created_at?: string | null;
  verified_at?: string | null;
  extracted_data?: Record<string, any>;
  tags?: string[];
  business_profile_id?: string | null;
  deep_link_path?: string;
}

export interface GrowthSignal {
  id: string;
  business_profile_id?: string | null;
  title?: string | null;
  content?: string | null;
  source?: string | null;
  source_url?: string | null;
  source_id?: string | null;
  author?: string | null;
  stage?: string | null;
  dismissed?: boolean;
  lead_id?: string | null;
  confidence_score?: number | null;
  urgency_score?: number | null;
  icp_match_score?: number | null;
  relevance_score?: number | null;
  fit_score?: number | null;
  score?: number | null;
  num_comments?: number | null;
  comments?: Array<Record<string, unknown>> | null;
  captured_at?: string | null;
  created_at?: string | null;
  posted_ago?: string | null;
  fetched_data?: Record<string, unknown> | null;
  engagement?: Record<string, unknown> | null;
}

export interface GrowthInsightPainPoint {
  pain: string;
  matched_trigger?: string | null;
  severity?: string;
  icp_match?: boolean;
}

export interface GrowthInsightCompetitorMention {
  competitor: string;
  sentiment?: string;
  context?: string | null;
  positioning_advice?: string | null;
}

export interface GrowthInsightContentOpportunity {
  topic: string;
  format?: string;
  urgency?: string;
  seed_content?: string;
  target_keywords?: string[];
}

export interface GrowthSignalInsight {
  id: string;
  signal_id: string;
  intent_score: number;
  recommended_action: string;
  action_rationale?: string | null;
  pain_points: GrowthInsightPainPoint[];
  suggested_response?: string | null;
  response_platform?: string | null;
  response_rationale?: string | null;
  competitor_mentions: GrowthInsightCompetitorMention[];
  content_opportunities: GrowthInsightContentOpportunity[];
  trend_tags: string[];
  playbook_used?: boolean;
  model_used?: string | null;
  analysis_duration_ms?: number | null;
  status?: string;
  created_at: string;
}

export interface GrowthICP {
  id: string;
  business_profile_id?: string | null;
  name: string;
  description?: string | null;
  industries?: string[];
  company_sizes?: string[];
  titles?: string[];
  tech_stack?: string[];
  trigger_signals?: string[];
  regions?: string[];
  scoring_weights?: Record<string, unknown>;
  is_active?: boolean;
  created_at?: string | null;
}

export interface GrowthLead {
  id: string;
  business_profile_id?: string | null;
  name?: string | null;
  company_name?: string | null;
  company_domain?: string | null;
  company_url?: string | null;
  title?: string | null;
  job_title?: string | null;
  email?: string | null;
  linkedin_url?: string | null;
  twitter_handle?: string | null;
  stage?: string | null;
  notes?: string | null;
  tags?: string[] | null;
  deal_value?: number | null;
  icp_score?: number | null;
  enrichment_data?: Record<string, unknown> | null;
  activity_log?: Array<{
    action?: string | null;
    event?: string | null;
    timestamp?: string | null;
    by?: string | null;
    user_id?: string | null;
    notes?: string | null;
    details?: Record<string, unknown> | string | null;
    from?: string | null;
    to?: string | null;
  }> | null;
  last_activity_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  converted_at?: string | null;
  closed_at?: string | null;
}

export interface GrowthProject {
  id: string;
  name: string;
  description?: string | null;
  color?: string | null;
  icon?: string | null;
  is_active?: boolean;
  is_default?: boolean;
  topic_count?: number;
  signal_count?: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface GrowthTopic {
  id: string;
  project_id?: string | null;
  name: string;
  description?: string | null;
  platform?: string | null;
  keywords?: string[];
  subreddits?: string[];
  hn_tags?: string[];
  twitter_hashtags?: string[];
  linkedin_keywords?: string[];
  people_filters?: string[];
  linkedin_groups?: Array<Record<string, unknown>>;
  substack_publications?: string[];
  is_active?: boolean;
  lookback_window?: string;
  signal_count?: number;
  last_run_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface GrowthArtifact {
  id: string;
  name: string;
  artifact_type?: string | null;
  description?: string | null;
  content?: Record<string, unknown> | string | null;
  status?: string | null;
  lead_id?: string | null;
  lead_name?: string | null;
  icp_id?: string | null;
  icp_name?: string | null;
  metrics?: Record<string, unknown> | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface GrowthPersona {
  id: string;
  name: string;
  persona_type?: string | null;
  region?: string | null;
  is_default?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface GrowthExperiment {
  id: string;
  name: string;
  hypothesis?: string | null;
  description?: string | null;
  status: string;
  progress?: number | null;
  config?: Record<string, unknown>;
  results?: Record<string, unknown>;
  started_at?: string | null;
  completed_at?: string | null;
  created_at?: string | null;
}

export interface GrowthPlaybook {
  id: string;
  name: string;
  description?: string | null;
  icp_id?: string | null;
  icp_name?: string | null;
  positioning_statement?: string | null;
  tagline?: string | null;
  value_props?: Array<Record<string, unknown>>;
  objection_handlers?: Record<string, unknown>;
  proof_points?: Array<Record<string, unknown>>;
  discovery_questions?: string[];
  status?: string;
  version?: number;
  notion_page_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface IntegrationProvider {
  key: string;
  display_name: string;
  logo: string;
  available: boolean;
  platform_enabled?: boolean;
  is_preview?: boolean;
  superadmin_only?: boolean;
  scopes: string[];
  source?: 'accountingcli' | 'truelayer' | 'finance_oauth' | 'agent_ping' | string;
  ownership_scope?: 'user' | 'business' | string;
}

export interface IntegrationConnection {
  id: string;
  business_profile_id: string;
  provider: string;
  connection_id: string;
  owner_user_id?: string;
  owner_email?: string | null;
  ownership_scope?: 'user' | 'business' | string;
  tenant_id?: string | null;
  tenant_name?: string | null;
  status: 'active' | 'expired' | 'error' | 'disconnected' | string;
  error_message?: string | null;
  connected_at?: string | null;
  last_sync_at?: string | null;
  consent_expires_at?: string | null;
  credentials_status?: string | null;
  connected_account_count?: number | null;
  sync_frequency?: string | null;
  enabled_syncs?: string[];
  source?: 'accountingcli' | 'truelayer' | 'finance_oauth' | 'agent_ping' | string;
}

export interface AgentPingSession {
  session_key: string;
  agent_id: string;
  business_profile_id?: string | null;
  user_id?: string | null;
  last_route?: Record<string, unknown> | null;
  updated_at: string;
}

export interface AgentPingMessage {
  id: string;
  session_key: string;
  direction: 'inbound' | 'outbound';
  channel: string;
  content?: string | null;
  attachments?: Array<Record<string, unknown>>;
  created_at: string;
}

export interface FinanceOAuthConnection {
  id: string;
  business_profile_id: string;
  provider: 'attio' | 'stripe' | string;
  status: 'active' | 'expired' | 'error' | 'disconnected' | string;
  enabled: boolean;
  scopes: string[];
  owner_user_id?: string | null;
  external_account_id?: string | null;
  external_account_name?: string | null;
  external_workspace_id?: string | null;
  external_workspace_name?: string | null;
  is_livemode?: boolean | null;
  access_token_expires_at?: string | null;
  refresh_token_expires_at?: string | null;
  last_validated_at?: string | null;
  last_error?: string | null;
  connected_at?: string | null;
  disconnected_at?: string | null;
  updated_at?: string | null;
  metadata?: Record<string, unknown>;
}

export interface LedgerConnection {
  business_profile_id: string;
  enabled: boolean;
  status: 'connected' | 'disconnected' | string;
  connected_at?: string | null;
  disconnected_at?: string | null;
}

export interface LedgerOverviewSummary {
  accounts_count: number;
  tax_codes_count: number;
  source_objects_count: number;
  liquidity_sources_count: number;
  journal_proposals_count: number;
  pending_journal_proposals_count: number;
  journal_entries_count: number;
  vat_periods_count: number;
  draft_vat_returns_count: number;
  last_posted_at?: string | null;
}

export interface LedgerOverview {
  connection: LedgerConnection;
  summary: LedgerOverviewSummary;
}

export interface LedgerAccountRecord {
  id: string;
  business_profile_id: string;
  code: string;
  name: string;
  account_type: string;
  default_tax_code?: string | null;
  normal_balance?: string | null;
  reporting_group?: string | null;
  conversation_tags?: string[];
  external_mappings?: Record<string, unknown>;
  currency?: string | null;
  active: boolean;
  metadata?: Record<string, unknown>;
}

export interface LedgerTaxCodeRecord {
  id: string;
  business_profile_id: string;
  code: string;
  name: string;
  label?: string;
  regime: string;
  direction: string;
  rate: number;
  price_basis?: string;
  treatment_kind: string;
  box_mapping?: Record<string, unknown>;
  allowed_account_types?: string[];
  posting_components?: Array<Record<string, unknown>>;
  recoverability: number;
  review_required?: boolean;
  active: boolean;
  metadata?: Record<string, unknown>;
}

export interface LedgerJournalProposalRecord {
  id: string;
  business_profile_id: string;
  source_object_id?: string | null;
  provider?: string | null;
  summary: string;
  status: string;
  confidence_score: number;
  currency?: string | null;
  gross_amount?: number | null;
  net_amount?: number | null;
  tax_amount?: number | null;
  explanation?: Record<string, unknown>;
  proposed_entry?: Record<string, unknown>;
  task_id?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  rejected_by?: string | null;
  rejected_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface LedgerJournalEntryRecord {
  id: string;
  business_profile_id: string;
  posting_batch_id?: string | null;
  proposal_id?: string | null;
  reversal_of_id?: string | null;
  status: string;
  entry_date: string;
  memo?: string | null;
  currency?: string | null;
  posted_at?: string | null;
  created_at?: string | null;
  line_count?: number;
  debit_total?: number;
  credit_total?: number;
}

export interface LedgerSourceObjectRecord {
  id: string;
  business_profile_id: string;
  source_stream_id?: string | null;
  provider: string;
  object_type: string;
  external_id: string;
  provider_updated_at?: string | null;
  observed_at?: string | null;
  description?: string | null;
  currency?: string | null;
  amount?: number | null;
  tax_amount?: number | null;
  tax_code_hint?: string | null;
}

export interface LedgerLiquiditySourceRecord {
  id: string;
  provider: string;
  source_kind: string;
  external_account_id: string;
  external_code?: string | null;
  display_name: string;
  provider_label?: string | null;
  currency?: string | null;
  connection_status?: string | null;
  mapped_account_id?: string | null;
  mapped_account_code?: string | null;
  mapped_account_name?: string | null;
  suggested_account_id?: string | null;
  suggested_account_code?: string | null;
  suggested_account_name?: string | null;
  metadata?: Record<string, unknown>;
}

export interface LedgerVatPeriodRecord {
  id: string;
  business_profile_id: string;
  regime: string;
  start_date: string;
  end_date: string;
  due_date?: string | null;
  status: string;
}

export interface LedgerVatReturnRecord {
  id: string;
  business_profile_id: string;
  tax_period_id: string;
  status: string;
  summary?: Record<string, unknown>;
  variance?: Record<string, unknown>;
  task_id?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export type EngineeringIntegrationProvider = 'github_mcp' | 'linear_mcp' | 'notion_mcp' | 'google_workspace';

export interface EngineeringIntegrationConfig {
  provider: EngineeringIntegrationProvider;
  enabled: boolean;
  auth_type: string;
  has_token: boolean;
  config: Record<string, unknown>;
  last_validated_at?: string | null;
  last_error?: string | null;
  updated_at?: string | null;
}

export interface NotificationItem {
  id: string;
  title: string;
  message?: string | null;
  type: string;
  is_read: boolean;
  created_at: string;
  task_id?: string | null;
  business_profile_id?: string | null;
  data?: Record<string, unknown>;
}

export interface BusinessProfile {
  id: string;
  name: string;
  industry?: string | null;
  metadata?: {
    size?: string | null;
    location?: string | null;
    [key: string]: unknown;
  };
  vendor_patterns?: Record<string, unknown>;
  approval_workflows?: Record<string, unknown>;
  entity_mappings?: Record<string, unknown>;
  context_patterns?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
  version?: number;
  task_count?: number;
  approved_count?: number;
  rejected_count?: number;
  integration?: {
    provider: string;
    status: 'active' | 'expired' | 'error' | 'disconnected' | 'pending' | string;
    tenant_name?: string | null;
    last_sync_at?: string | null;
  } | null;
  integrations?: Array<{
    provider: string;
    status: 'active' | 'expired' | 'error' | 'disconnected' | 'pending' | string;
    tenant_name?: string | null;
    last_sync_at?: string | null;
  }> | null;
}

export interface BusinessProfileMember {
  id: string;
  email: string;
  full_name?: string | null;
  avatar_url?: string | null;
  role: string;
  joined_at: string;
}

export interface BusinessProfileStats {
  total_tasks: number;
  pending_tasks: number;
  approved_tasks: number;
  rejected_tasks: number;
  needs_context_tasks: number;
  avg_confidence: number;
  top_vendors: Array<{ name: string; count: number }>;
  top_categories: Array<{ name: string; count: number }>;
  verification_rate: number;
}

export interface TaskExecutionFlowStep {
  step_number: number;
  task?: string;
  label: string;
  outcome?: string;
  source?: string;
  timestamp?: string | null;
  details?: Record<string, unknown>;
}

export interface TaskExecutionTimelineStep {
  step_number: number;
  action: string;
  success?: boolean;
  duration_ms?: number;
  timestamp?: string | null;
  url?: string;
  error?: string;
  data?: Record<string, unknown>;
}

export type AuditMode = 'timeline' | 'retro_video';

export interface AuditVideoEntry {
  worker: string;
  stage: string;
  url?: string | null;
  duration_seconds?: number | null;
  available: boolean;
}

export interface WorkerFlowSection {
  worker: string;
  worker_label: string;
  source?: string | null;
  flow_steps?: TaskExecutionFlowStep[];
  videos?: AuditVideoEntry[];
}

export interface TaskExecutionDetail {
  task_id: string;
  task_type?: string;
  summary?: string;
  status?: string;
  execution_mode?: string | null;
  confidence_score?: number;
  leased_by?: string | null;
  timeline_state?: string;
  timeline_source?: 'browser_execution' | 'execution_timeline' | 'durable_events' | 'none' | string;
  timeline_event_count?: number;
  timeline_missing_reason?: string | null;
  flow_steps?: TaskExecutionFlowStep[];
  customer_flow_steps?: TaskExecutionFlowStep[];
  execution_timeline?: TaskExecutionTimelineStep[] | null;
  graduation_confidence?: number | null;
  graduation_threshold?: number | null;
  graduation_reason?: string | null;
  auth_state?: 'authenticated' | 'unauthenticated' | 'unknown' | string;
  reauth_handoff_required?: boolean;
  blocked_reason?: string | null;
  context_freshness_seconds?: number | null;
  context_quality_score?: number | null;
  auth_policy?: string;
  auth_probe_final_url?: string | null;
  auth_probe_at?: string | null;
  auth_profile_state?: 'healthy' | 'stale' | 'blocked' | 'unknown' | string;
  reauth_requested_at?: string | null;
  managed_auth_provider?: 'xero' | 'google' | 'unknown' | string;
  browser_context_request_id?: string | null;
  fork_created_by?: string | null;
  audit_mode_preference?: AuditMode;
  audit_mode_effective?: AuditMode;
  audit_fallback_applied?: boolean;
  audit_fallback_reason?: string | null;
  audit_videos?: AuditVideoEntry[];
  worker_flows?: WorkerFlowSection[];
  audit_domain?: 'finance' | 'growth' | 'engineering' | 'unknown' | string;
}

export interface BusinessAuditSettings {
  finance_mode: AuditMode;
  growth_mode: AuditMode;
}

export type AiAccessScope = 'workspace' | 'worker' | 'feature';
export type OpsWorkspace = 'finance' | 'engineering' | 'growth' | 'legal';

export interface BusinessAiAccessToggle {
  scope: AiAccessScope;
  key: string;
  label: string;
  workspace?: OpsWorkspace | null;
  business_enabled: boolean;
  platform_enabled: boolean;
  effective_enabled: boolean;
  is_preview: boolean;
  superadmin_only: boolean;
  business_admin_toggleable: boolean;
  accessible: boolean;
}

export interface BusinessAiAccess {
  business_profile_id: string;
  is_superadmin: boolean;
  default_workspace: OpsWorkspace | null;
  available_workspaces: OpsWorkspace[];
  workspaces: BusinessAiAccessToggle[];
  workers: BusinessAiAccessToggle[];
  features: BusinessAiAccessToggle[];
}

export interface AdaptiveExecutionLineageSummary {
  active_patterns: number;
  internalization_packs: number;
  active_manifests: number;
  active_policies: number;
  runtime_activations: number;
  failed_activations: number;
}

export interface AdaptiveExecutionLineageNode {
  id: string;
  column: string;
  kind: string;
  label: string;
  status?: string | null;
  health?: string | null;
  timestamp?: string | null;
  meta?: Record<string, unknown>;
}

export interface AdaptiveExecutionLineageEdge {
  source: string;
  target: string;
  label?: string | null;
}

export interface AdaptiveExecutionLineageEvent {
  id: string;
  kind: string;
  title: string;
  status?: string | null;
  severity?: string | null;
  timestamp?: string | null;
  related_node_id?: string | null;
  duration_ms?: number | null;
  detail?: string | null;
}

export interface BusinessAdaptiveExecutionLineage {
  business_id: string;
  summary: AdaptiveExecutionLineageSummary;
  nodes: AdaptiveExecutionLineageNode[];
  edges: AdaptiveExecutionLineageEdge[];
  events: AdaptiveExecutionLineageEvent[];
}

export interface OpsBootstrapTaskPage {
  skip: number;
  limit: number;
  returned: number;
  total: number;
  has_more: boolean;
  next_skip?: number | null;
  items: Task[];
}

export interface OpsEmptyStatePrompt {
  key: string;
  label: string;
  prompt: string;
  variant?: 'default' | 'accent';
}

export interface OpsBootstrapResponse {
  ops_workspace: OpsWorkspace;
  ops_domain: OpsWorkspace;
  month?: string | null;
  fetched_at: string;
  profiles: BusinessProfile[];
  active_profile_id?: string | null;
  ai_access?: BusinessAiAccess | null;
  empty_state_prompts?: OpsEmptyStatePrompt[];
  task_page: OpsBootstrapTaskPage;
}
