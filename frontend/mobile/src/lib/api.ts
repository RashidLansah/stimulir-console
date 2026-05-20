import { API_URL } from './config';
import { supabase } from './supabase';
import type { SignupLegalConsentMetadata } from './legal';
import { readSelectedBusinessProfileId } from './profile-storage';
import type {
  AuditMode,
  BusinessAdaptiveExecutionLineage,
  BusinessAiAccess,
  BusinessAuditSettings,
  BusinessProfile,
  BusinessProfileMember,
  BusinessProfileStats,
  EngineeringIntegrationConfig,
  EngineeringIntegrationProvider,
  FinanceOAuthConnection,
  GrowthICP,
  GrowthLead,
  GrowthPlaybook,
  GrowthExperiment,
  GrowthArtifact,
  GrowthPersona,
  GrowthProject,
  GrowthSignal,
  GrowthSignalInsight,
  GrowthTopic,
  IntegrationConnection,
  IntegrationProvider,
  LedgerAccountRecord,
  LedgerJournalEntryRecord,
  LedgerJournalProposalRecord,
  LedgerLiquiditySourceRecord,
  LedgerOverview,
  LedgerTaxCodeRecord,
  LedgerVatPeriodRecord,
  LedgerVatReturnRecord,
  LedgerSourceObjectRecord,
  NotificationItem,
  OpsBootstrapResponse,
  OpsWorkspace,
  Task,
  TaskExecutionDetail,
} from '../types/api';

export type MeResponse = {
  id: string;
  email: string;
  full_name: string | null;
  avatar_url: string | null;
  is_superadmin: boolean;
};

export type ChatRole = 'user' | 'assistant' | 'system';

export type SimpleChatMessage = {
  role: ChatRole;
  content: string;
};

export type SimpleChatRequest = {
  messages: SimpleChatMessage[];
  mode: 'chat' | 'browser' | 'code' | 'auto' | 'channels';
  context?: Record<string, any>;
};

export type SimpleChatResponse = {
  success: boolean;
  content?: string;
  error?: string;
  model?: string;
};

function formatStrictErrorPayload(payload: Record<string, any>, fallback = 'Streaming request failed'): string {
  const message = String(payload?.error || fallback);
  const code = String(payload?.error_code || '').trim();
  const traceId = String(payload?.trace_id || '').trim();
  const failures = Array.isArray(payload?.quality_failures)
    ? payload.quality_failures.map((v: any) => String(v)).filter(Boolean)
    : [];

  const lines = [message];
  if (code) lines.push(`code: ${code}`);
  if (traceId) lines.push(`trace: ${traceId}`);
  if (failures.length > 0) lines.push(`quality: ${failures.join(', ')}`);
  return lines.join('\n');
}

export type ResearchWorkerStatus = {
  tasks_queued: number;
  tasks_executing: number;
  tasks_researched: number;
  tasks_failed: number;
  worker_running?: boolean;
  worker_last_tick?: string | null;
  worker_last_error?: string | null;
  currently_executing?: {
    id: string;
    task_type: string;
    summary: string;
  } | null;
  queued_tasks?: Array<{
    id: string;
    task_type: string;
    summary: string;
    created_at?: string;
  }>;
};

export type BookkeeperWorkerStatus = {
  orchestrator?: 'choreo' | 'legacy';
  tasks_pending: number;
  tasks_executing: number;
  tasks_booked: number;
  tasks_failed: number;
  worker_running?: boolean;
  worker_last_heartbeat?: string | null;
  worker_last_error?: string | null;
  currently_executing?: {
    id: string;
    leased_at?: string | null;
    attempt_count?: number | null;
  } | null;
  queued_tasks?: Array<{
    id: string;
    created_at?: string;
    extracted_data?: Record<string, unknown>;
  }>;
  recent_bookings?: Array<{
    id: string;
    completed_at?: string | null;
  }>;
};

export type IngestionWorkerStatus = {
  orchestrator?: 'choreo' | 'legacy';
  tasks_queued: number;
  tasks_executing: number;
  tasks_ingested: number;
  tasks_failed: number;
  worker_running?: boolean;
  worker_last_heartbeat?: string | null;
  worker_last_error?: string | null;
  currently_executing?: {
    id: string;
    task_id?: string;
    started_at?: string | null;
    attempt?: number | null;
  } | null;
};

export type DocumentAccessUrlResponse = {
  document_id: string;
  access_url: string;
  expires_at: string;
  bucket: string;
  storage_key: string;
  document_kind: string;
  content_type: string;
  size_bytes: number;
  source: string;
};

export type BankStatementJobStatus = {
  job_id: string;
  status: 'queued' | 'processing' | 'completed' | 'failed' | string;
  progress?: number;
  output_csv_url?: string | null;
  output_json_url?: string | null;
  error?: string | null;
};

export type GrowthWorkerActivity = {
  success: boolean;
  has_activity: boolean;
  tasks_pending: number;
  tasks_running: number;
  currently_executing: boolean;
  queued_tasks: Record<string, number>;
  last_tick?: string | null;
  last_error?: string | null;
  worker?: Record<string, unknown>;
  queue?: {
    by_status?: Record<string, number>;
    pending_by_type?: Record<string, number>;
    total_pending?: number;
    total_running?: number;
  };
};

export type HybriePeerRole = 'cloud' | 'desktop' | 'mobile';
export type HybriePeerStatus = 'online' | 'connecting' | 'offline';

export type HybriePeer = {
  peerId: string;
  hostname: string;
  role: HybriePeerRole;
  status: HybriePeerStatus;
  capabilities: {
    hasGpu: boolean;
    hasAdapterRuntime: boolean;
    hasD2lBridge?: boolean;
    hasEmbeddedLlm: boolean;
    hasConditioning: boolean;
    totalMemoryGb: number;
    availableMemoryGb: number;
    accessChannel?: 'web' | 'mobile' | null;
  };
  adapterCount: number;
  latencyMs: number | null;
  lastSeen: string;
};

export type HybriePeersResponse = {
  peers: HybriePeer[];
  p2p_enabled: boolean;
};

export type BusinessProfileMutation = {
  name: string;
  industry?: string | null;
  metadata?: Record<string, unknown>;
  vendor_patterns?: Record<string, unknown>;
  approval_workflows?: Record<string, unknown>;
};

export type BusinessAuditSettingsMutation = {
  finance_mode: AuditMode;
  growth_mode: AuditMode;
};

export type BillingScenario =
  | 'scheduled'
  | 'active'
  | 'new'
  | 'renew'
  | 'upgrade'
  | 'downgrade'
  | 'cancel';

export interface BillingProductProperties {
  is_one_off?: boolean;
  updateable?: boolean;
  has_trial?: boolean;
  [key: string]: unknown;
}

export interface BillingProductItem {
  feature_id?: string | null;
  usage_model?: string | null;
  billing_units?: number | null;
  included_usage?: number | string | null;
  interval?: string | null;
  price?: number | null;
  tiers?: Array<{ amount?: number | string | null; [key: string]: unknown }>;
  display?: Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface BillingProduct {
  id: string;
  name: string;
  scenario?: BillingScenario;
  properties?: BillingProductProperties;
  items?: BillingProductItem[];
  is_add_on?: boolean;
  [key: string]: unknown;
}

export interface BillingOption {
  feature_id: string;
  quantity: number;
}

export interface BillingCheckoutResult {
  url?: string | null;
  scenario?: BillingScenario;
  product?: BillingProduct;
  current_product?: BillingProduct;
  lines?: Record<string, unknown>[];
  total?: number;
  currency?: string;
  next_cycle?: {
    starts_at?: string;
    [key: string]: unknown;
  } | null;
  [key: string]: unknown;
}

export interface BillingProductsResponse {
  products: BillingProduct[];
}

export interface BillingCustomerResponse {
  customer_id: string;
  customer: Record<string, unknown>;
}

export interface BillingActionResponse {
  url: string | null;
  data: BillingCheckoutResult;
}

export interface BillingCheckoutRequest {
  product_id: string;
  product_ids?: string[];
  success_url?: string;
  options?: BillingOption[];
  business_profile_id?: string;
}

export interface BillingAttachRequest {
  product_id: string;
  product_ids?: string[];
  options?: BillingOption[];
  business_profile_id?: string;
}

export interface BillingCancelRequest {
  product_id: string;
  cancel_immediately?: boolean;
  business_profile_id?: string;
}

export interface BillingPortalRequest {
  return_url?: string;
  business_profile_id?: string;
}

export interface BillingPortalResponse {
  customer_id: string;
  url: string;
}

function normalizeAuditMode(value: unknown): AuditMode {
  return String(value || '').toLowerCase() === 'retro_video' ? 'retro_video' : 'timeline';
}

function extractBusinessAuditSettings(payload: any): BusinessAuditSettings {
  const audit = payload && typeof payload.audit === 'object' ? payload.audit : {};
  const financeMode =
    audit.finance_mode ??
    audit.financeMode ??
    payload?.audit_mode_finance ??
    payload?.auditModeFinance ??
    payload?.finance_mode ??
    payload?.financeMode;
  const growthMode =
    audit.growth_mode ??
    audit.growthMode ??
    payload?.audit_mode_growth ??
    payload?.auditModeGrowth ??
    payload?.growth_mode ??
    payload?.growthMode;
  return {
    finance_mode: normalizeAuditMode(financeMode),
    growth_mode: normalizeAuditMode(growthMode),
  };
}

function isNotFoundApiError(error: unknown): boolean {
  const status = Number((error as any)?.status || 0);
  const detail = String((error as any)?.detail || '').toLowerCase();
  const message = String((error as any)?.message || '').toLowerCase();
  return (
    status === 404 ||
    detail === 'not found' ||
    message.includes('"detail":"not found"') ||
    message.includes("'detail':'not found'") ||
    message.includes(' 404')
  );
}

function createApiError(status: number, body: string): Error & { status: number; detail?: string; body?: unknown } {
  let parsedBody: unknown = body;
  let detail = '';
  try {
    parsedBody = body ? JSON.parse(body) : null;
    detail = String((parsedBody as any)?.detail || '').trim();
  } catch {
    parsedBody = body;
  }
  const message = detail || body || `Request failed (${status})`;
  const error = new Error(message) as Error & { status: number; detail?: string; body?: unknown };
  error.status = status;
  if (detail) error.detail = detail;
  if (typeof parsedBody !== 'undefined') error.body = parsedBody;
  return error;
}

export type GrowthProjectMutation = {
  name: string;
  description?: string | null;
  color?: string | null;
  icon?: string | null;
};

export type GrowthTopicMutation = {
  project_id?: string | null;
  name: string;
  platform: 'reddit' | 'linkedin' | 'web_search' | 'twitter' | 'hackernews' | 'instagram' | 'producthunt' | 'substack';
  description?: string | null;
  keywords?: string[];
  subreddits?: string[];
  hn_tags?: string[];
  twitter_hashtags?: string[];
  linkedin_keywords?: string[];
  people_filters?: Array<'all' | 'web_search' | 'linkedin' | 'other'>;
  linkedin_groups?: Array<Record<string, unknown>>;
  substack_publications?: string[];
  is_active?: boolean;
  lookback_window?: '24h' | '3d' | '7d' | '30d';
};

export async function getAccessToken(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) {
    throw new Error('Not authenticated');
  }
  return token;
}

async function authFetch(path: string, init?: RequestInit) {
  const { data } = await supabase.auth.getSession();
  const session = data.session;
  const token = session?.access_token;
  if (!token) {
    throw new Error('Not authenticated');
  }
  const selectedProfileId = String(
    (await readSelectedBusinessProfileId(session?.user?.id || null)) || ''
  ).trim();
  let explicitProfileId = '';
  try {
    const url = new URL(path, API_URL);
    explicitProfileId = String(url.searchParams.get('business_profile_id') || '').trim();
  } catch {
    explicitProfileId = '';
  }

  const requestHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${token}`,
  };

  const extraHeaders = init?.headers;
  if (extraHeaders instanceof Headers) {
    extraHeaders.forEach((value, key) => {
      requestHeaders[key] = value;
    });
  } else if (Array.isArray(extraHeaders)) {
    for (const [key, value] of extraHeaders) {
      requestHeaders[key] = value;
    }
  } else if (extraHeaders && typeof extraHeaders === 'object') {
    Object.assign(requestHeaders, extraHeaders as Record<string, string>);
  }

  const resolvedProfileId = explicitProfileId || selectedProfileId;
  if (resolvedProfileId && (!requestHeaders['X-Business-Profile-Id'] || explicitProfileId)) {
    requestHeaders['X-Business-Profile-Id'] = resolvedProfileId;
  }

  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: requestHeaders,
  });

  if (!res.ok) {
    const body = await res.text();
    throw createApiError(res.status, body);
  }

  if (res.status === 204) return null;
  return res.json();
}

async function resolveCapabilityBusinessProfileId(explicit?: string | null): Promise<string | null> {
  const provided = String(explicit || '').trim();
  if (provided) return provided;
  const { data } = await supabase.auth.getSession();
  const selectedProfileId = String(
    (await readSelectedBusinessProfileId(data.session?.user?.id || null)) || ''
  ).trim();
  return selectedProfileId || null;
}

export async function login(email: string, password: string) {
  const { error } = await supabase.auth.signInWithPassword({ email, password });
  if (error) throw error;
}

export async function signUpWithPassword(params: {
  email: string;
  password: string;
  signupBusinessName: string;
  signupIndustry: string;
  signupJobRole: string;
  signupLegalConsent: SignupLegalConsentMetadata;
}) {
  const redirectTo = 'stimulir://auth/callback';
  const { error } = await supabase.auth.signUp({
    email: params.email,
    password: params.password,
    options: {
      emailRedirectTo: redirectTo,
      data: {
        signup_business_name: params.signupBusinessName.trim(),
        signup_industry: params.signupIndustry.trim(),
        signup_job_role: params.signupJobRole.trim(),
        ...params.signupLegalConsent,
      },
    },
  });
  if (error) throw error;
}

export async function logout() {
  await supabase.auth.signOut();
}

export async function fetchTasksPage(params: {
  skip: number;
  limit: number;
  businessProfileId?: string;
}): Promise<Task[]> {
  const qs = new URLSearchParams({
    skip: String(params.skip),
    limit: String(params.limit),
  });
  if (params.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/tasks/?${qs.toString()}`);
}

export async function fetchTaskById(taskId: string): Promise<Task> {
  return authFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}`);
}

export async function fetchOpsBootstrap(params?: {
  opsWorkspace?: OpsWorkspace;
  opsDomain?: OpsWorkspace;
  month?: string;
  businessProfileId?: string | null;
  skip?: number;
  limit?: number;
}): Promise<OpsBootstrapResponse> {
  const qs = new URLSearchParams();
  const opsWorkspace = params?.opsWorkspace || params?.opsDomain || 'finance';
  qs.set('ops_workspace', String(opsWorkspace));
  qs.set('ops_domain', String(opsWorkspace));
  if (params?.month) qs.set('month', params.month);
  const businessProfileId = String(params?.businessProfileId || '').trim();
  if (businessProfileId) qs.set('business_profile_id', businessProfileId);
  qs.set('skip', String(Math.max(0, Number(params?.skip ?? 0))));
  qs.set('limit', String(Math.max(1, Math.min(200, Number(params?.limit ?? 200)))));
  return authFetch(`/api/v1/ops/bootstrap?${qs.toString()}`);
}

export async function createDocumentAccessUrl(
  documentId: string,
  options?: {
    expiresInSeconds?: number;
    download?: boolean;
  }
): Promise<DocumentAccessUrlResponse> {
  const id = String(documentId || '').trim();
  if (!id) throw new Error('Missing document id');

  const payload: Record<string, unknown> = {};
  if (typeof options?.expiresInSeconds === 'number') {
    payload.expires_in_seconds = options.expiresInSeconds;
  }
  if (typeof options?.download === 'boolean') {
    payload.download = options.download;
  }

  return authFetch(`/api/v1/documents/${encodeURIComponent(id)}/access-url`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getBankStatementJob(jobId: string): Promise<BankStatementJobStatus> {
  const id = String(jobId || '').trim();
  if (!id) throw new Error('Missing bank statement job id');
  return authFetch(`/api/v1/bank-statements/jobs/${encodeURIComponent(id)}`);
}

export async function updateTaskDetails(params: {
  taskId: string;
  businessProfileId?: string | null;
  opsWorkspace?: CapabilityOpsDomain;
  opsDomain?: CapabilityOpsDomain;
  summary?: string | null;
  amount?: number | null;
  currency?: string | null;
  vendor?: string | null;
  category?: string | null;
  date?: string | null;
  description?: string | null;
  invoice_number?: string | null;
  due_on?: string | null;
  tax?: number | null;
  tax_code?: string | null;
  vat_number?: string | null;
}): Promise<Task> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key === 'taskId' || key === 'businessProfileId' || key === 'opsWorkspace' || key === 'opsDomain') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
  }
  if (params.businessProfileId) {
    const response = await executeCapability({
      key: 'update_task_details',
      scope: {
        businessProfileId: params.businessProfileId,
        opsWorkspace: params.opsWorkspace || params.opsDomain || 'finance_ops',
        opsDomain: params.opsWorkspace || params.opsDomain || 'finance_ops',
        mode: 'govern',
        modeContext: 'task',
        taskId: params.taskId,
      },
      args: {
        taskId: params.taskId,
        details: payload,
      },
      confirmed: true,
    });
    return response.result.data?.task as Task;
  }
  return authFetch(`/api/v1/tasks/${encodeURIComponent(params.taskId)}/details`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function fetchAllTasks(params?: {
  businessProfileId?: string;
  pageSize?: number;
}): Promise<Task[]> {
  const pageSize = Math.max(1, params?.pageSize || 200);
  const rows: Task[] = [];
  let skip = 0;

  while (true) {
    // eslint-disable-next-line no-await-in-loop
    const page = await fetchTasksPage({
      skip,
      limit: pageSize,
      businessProfileId: params?.businessProfileId,
    });
    rows.push(...(page || []));
    if (!page || page.length < pageSize) break;
    skip += pageSize;
  }

  return rows;
}

export async function fetchTasks(): Promise<Task[]> {
  return fetchAllTasks();
}

export async function fetchTasksForProfile(businessProfileId: string): Promise<Task[]> {
  return fetchAllTasks({ businessProfileId });
}

export async function fetchGrowthSignalsPage(params: {
  stage?: string;
  limit: number;
  offset: number;
  businessProfileId?: string;
}): Promise<GrowthSignal[]> {
  const qs = new URLSearchParams({
    limit: String(params.limit),
    offset: String(params.offset),
  });
  if (params.stage) qs.set('stage', params.stage);
  if (params.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/signals?${qs.toString()}`);
}

export async function fetchGrowthLeadsPage(params: {
  stage?: string;
  limit: number;
  offset: number;
  businessProfileId?: string;
}): Promise<GrowthLead[]> {
  const qs = new URLSearchParams({
    limit: String(params.limit),
    offset: String(params.offset),
  });
  if (params.stage) qs.set('stage', params.stage);
  if (params.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/leads?${qs.toString()}`);
}

export async function fetchGrowthExperiments(params?: {
  status?: string;
  businessProfileId?: string;
}): Promise<GrowthExperiment[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set('status', params.status);
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/growth/experiments${suffix}`);
}

export async function fetchGrowthIcps(params?: {
  activeOnly?: boolean;
  businessProfileId?: string;
}): Promise<GrowthICP[]> {
  const qs = new URLSearchParams({
    active_only: String(params?.activeOnly ?? true),
  });
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/icps?${qs.toString()}`);
}

export async function fetchGrowthArtifacts(params?: {
  leadId?: string;
  icpId?: string;
  playbookId?: string;
  status?: string;
  artifactType?: string;
  businessProfileId?: string;
}): Promise<GrowthArtifact[]> {
  const qs = new URLSearchParams();
  if (params?.leadId) qs.set('lead_id', params.leadId);
  if (params?.icpId) qs.set('icp_id', params.icpId);
  if (params?.playbookId) qs.set('playbook_id', params.playbookId);
  if (params?.status) qs.set('status', params.status);
  if (params?.artifactType) qs.set('artifact_type', params.artifactType);
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/growth/artifacts${suffix}`);
}

export async function fetchGrowthPersonas(params?: {
  includeDefaults?: boolean;
  businessProfileId?: string;
}): Promise<GrowthPersona[]> {
  const qs = new URLSearchParams({
    include_defaults: String(params?.includeDefaults ?? true),
  });
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/personas?${qs.toString()}`);
}

export async function createGrowthExperiment(payload: Record<string, unknown>): Promise<GrowthExperiment> {
  return authFetch('/api/v1/growth/experiments', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function generateGrowthExperimentSociety(payload: {
  name: string;
  description?: string;
  hypothesis?: string;
  artifact_ids?: string[];
  persona_ids?: string[];
  platforms?: string[];
  regions?: string[];
}): Promise<{
  persona_distribution: Record<string, number>;
  platform_weights: Record<string, number>;
  society_node_count?: number;
}> {
  return authFetch('/api/v1/growth/experiments/generate-society', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateGrowthExperiment(
  experimentId: string,
  payload: Record<string, unknown>
): Promise<GrowthExperiment> {
  return authFetch(`/api/v1/growth/experiments/${encodeURIComponent(experimentId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function runGrowthExperiment(params: {
  experimentId: string;
  businessProfileId?: string;
}): Promise<{ success: boolean; message: string; task_id?: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'run_growth_experiment',
      scope: {
        businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { experimentId: params.experimentId },
      confirmed: true,
    });
    return (response.result.data?.result || { success: true, message: 'Experiment queued.' }) as {
      success: boolean;
      message: string;
      task_id?: string;
    };
  }
  const qs = new URLSearchParams();
  if (params.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/growth/experiments/${encodeURIComponent(params.experimentId)}/run${suffix}`, {
    method: 'POST',
  });
}

export async function fetchGrowthExperimentResults(experimentId: string): Promise<Record<string, unknown>> {
  return authFetch(`/api/v1/growth/experiments/${encodeURIComponent(experimentId)}/results`);
}

export async function fetchGrowthPlaybooks(params?: {
  status?: string;
  icpId?: string;
  businessProfileId?: string;
}): Promise<GrowthPlaybook[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set('status', params.status);
  if (params?.icpId) qs.set('icp_id', params.icpId);
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/growth/playbooks${suffix}`);
}

export async function createGrowthIcp(payload: {
  name: string;
  description?: string;
  industries?: string[];
  company_sizes?: string[];
  titles?: string[];
  tech_stack?: string[];
  trigger_signals?: string[];
  regions?: string[];
  businessProfileId?: string;
}): Promise<GrowthICP> {
  const qs = new URLSearchParams();
  if (payload.businessProfileId) qs.set('business_profile_id', payload.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const { businessProfileId, ...body } = payload;
  return authFetch(`/api/v1/growth/icps${suffix}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function generateGrowthIcp(payload: {
  description: string;
  product_context?: string;
  industry_focus?: string;
  businessProfileId?: string;
}): Promise<GrowthICP> {
  const qs = new URLSearchParams();
  if (payload.businessProfileId) qs.set('business_profile_id', payload.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const { businessProfileId, ...body } = payload;
  return authFetch(`/api/v1/growth/icps/generate${suffix}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function createGrowthLead(payload: {
  name?: string;
  title?: string;
  company_name?: string;
  company_url?: string;
  email?: string;
  linkedin_url?: string;
  twitter_handle?: string;
  notes?: string;
  tags?: string[];
  icp_id?: string;
  stage?: string;
  businessProfileId?: string;
}): Promise<GrowthLead> {
  const qs = new URLSearchParams();
  if (payload.businessProfileId) qs.set('business_profile_id', payload.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const { businessProfileId, ...body } = payload;
  return authFetch(`/api/v1/growth/leads${suffix}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function createGrowthPlaybook(payload: {
  name: string;
  description?: string;
  icp_id?: string;
  positioning_statement?: string;
  tagline?: string;
  value_props?: Array<Record<string, unknown>>;
  objection_handlers?: Record<string, unknown>;
  proof_points?: Array<Record<string, unknown>>;
  discovery_questions?: string[];
  businessProfileId?: string;
}): Promise<GrowthPlaybook> {
  const qs = new URLSearchParams();
  if (payload.businessProfileId) qs.set('business_profile_id', payload.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const { businessProfileId, ...body } = payload;
  return authFetch(`/api/v1/growth/playbooks${suffix}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function generateGrowthPlaybook(payload: {
  icp_id: string;
  name?: string;
  competitors?: string[];
  sections?: string[];
  businessProfileId?: string;
}): Promise<GrowthPlaybook> {
  const qs = new URLSearchParams();
  if (payload.businessProfileId) qs.set('business_profile_id', payload.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const { businessProfileId, ...body } = payload;
  return authFetch(`/api/v1/growth/playbooks/generate${suffix}`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function fetchGrowthProjects(params?: {
  activeOnly?: boolean;
  businessProfileId?: string;
}): Promise<GrowthProject[]> {
  const qs = new URLSearchParams({
    active_only: String(params?.activeOnly ?? true),
  });
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/projects?${qs.toString()}`);
}

export async function createGrowthProject(payload: GrowthProjectMutation): Promise<GrowthProject> {
  return authFetch('/api/v1/growth/projects', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchGrowthTopics(params?: {
  activeOnly?: boolean;
  projectId?: string;
  businessProfileId?: string;
}): Promise<GrowthTopic[]> {
  const qs = new URLSearchParams({
    active_only: String(params?.activeOnly ?? true),
  });
  if (params?.projectId) qs.set('project_id', params.projectId);
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  return authFetch(`/api/v1/growth/topics?${qs.toString()}`);
}

export async function createGrowthTopic(payload: GrowthTopicMutation): Promise<GrowthTopic> {
  return authFetch('/api/v1/growth/topics', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function runGrowthRadar(payload: {
  topic_ids?: string[];
  platforms?: string[];
  business_profile_id?: string;
}): Promise<{ success: boolean; message: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(payload.business_profile_id);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'run_growth_radar',
      scope: {
        businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        topicIds: payload.topic_ids || [],
        platforms: payload.platforms || [],
      },
      confirmed: true,
    });
    return (response.result.data?.result || { success: true, message: 'Growth radar queued.' }) as {
      success: boolean;
      message: string;
    };
  }
  return authFetch('/api/v1/growth/radar/run', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getGrowthSignal(id: string): Promise<GrowthSignal> {
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}`);
}

export async function getGrowthSignalInsight(id: string): Promise<GrowthSignalInsight> {
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}/insight`);
}

export async function analyzeGrowthSignals(signalIds: string[]): Promise<{
  success: boolean;
  message?: string;
  signal_count?: number;
  tasks_created?: number;
  already_queued?: number;
}> {
  return authFetch('/api/v1/growth/insights/analyze', {
    method: 'POST',
    body: JSON.stringify({ signal_ids: signalIds }),
  });
}

export async function updateGrowthSignal(params: {
  id: string;
  businessProfileId?: string | null;
  source?: string | null;
  source_url?: string | null;
  title?: string | null;
  content?: string | null;
  author?: string | null;
  stage?: string | null;
}): Promise<GrowthSignal> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key === 'id' || key === 'businessProfileId') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
  }
  if (params.businessProfileId) {
    const response = await executeCapability({
      key: 'update_growth_signal',
      scope: {
        businessProfileId: params.businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: { signalId: params.id, signal: payload },
      confirmed: true,
    });
    return response.result.data?.signal as GrowthSignal;
  }
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(params.id)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function getGrowthLead(id: string): Promise<GrowthLead> {
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(id)}`);
}

export async function updateGrowthLead(params: {
  id: string;
  businessProfileId?: string | null;
  email?: string | null;
  name?: string | null;
  linkedin_url?: string | null;
  twitter_handle?: string | null;
  company_name?: string | null;
  company_domain?: string | null;
  job_title?: string | null;
  notes?: string | null;
  tags?: string[] | null;
}): Promise<GrowthLead> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key === 'id' || key === 'businessProfileId') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
  }
  if (params.businessProfileId) {
    const response = await executeCapability({
      key: 'update_growth_lead',
      scope: {
        businessProfileId: params.businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: { leadId: params.id, lead: payload },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  }
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(params.id)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function qualifyGrowthSignal(id: string, businessProfileId?: string | null): Promise<GrowthLead> {
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'qualify_growth_signal',
      scope: {
        businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: { signalId: id, lead: {} },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  }
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}/qualify`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function dismissGrowthSignal(id: string, reason?: string, businessProfileId?: string | null): Promise<void> {
  if (businessProfileId) {
    await executeCapability({
      key: 'dismiss_growth_signal',
      scope: {
        businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: { signalId: id, reason },
      confirmed: true,
    });
    return;
  }
  await authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}/dismiss`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function updateGrowthLeadStage(params: {
  id: string;
  businessProfileId?: string | null;
  stage: string;
  notes?: string;
}): Promise<GrowthLead> {
  if (params.businessProfileId) {
    const response = await executeCapability({
      key: 'update_growth_lead_stage',
      scope: {
        businessProfileId: params.businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: {
        leadId: params.id,
        stage: params.stage,
        notes: params.notes,
      },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  }
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(params.id)}/stage`, {
    method: 'POST',
    body: JSON.stringify({
      stage: params.stage,
      notes: params.notes,
    }),
  });
}

export async function unqualifyGrowthLead(id: string, businessProfileId?: string | null): Promise<{ success: boolean; message: string }> {
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'unqualify_growth_lead',
      scope: {
        businessProfileId,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'task',
      },
      args: { leadId: id },
      confirmed: true,
    });
    return (response.result.data?.result || { success: true }) as { success: boolean; message: string };
  }
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(id)}/unqualify`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function updateTaskStatus(params: {
  taskId: string;
  status: string;
  verifiedAt?: string | null;
}): Promise<Task> {
  const payload: any = { status: params.status };
  if (typeof params.verifiedAt !== 'undefined') {
    payload.verified_at = params.verifiedAt;
  }
  return authFetch(`/api/v1/tasks/${encodeURIComponent(params.taskId)}` , {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export type CapabilityOpsDomain = 'finance_ops' | 'growth_ops' | 'engineering_ops' | 'legal_ops';
export type CapabilityMode = 'chat' | 'govern';
export type CapabilityModeContext = 'workspace' | 'task' | 'swipe' | 'list' | 'board' | 'setup';

export type CapabilityScope = {
  businessProfileId?: string | null;
  opsWorkspace?: CapabilityOpsDomain;
  opsDomain: CapabilityOpsDomain;
  monthKey?: string | null;
  taskId?: string | null;
  topicId?: string | null;
  sessionId?: string | null;
  mode: CapabilityMode;
  modeContext?: CapabilityModeContext | null;
  filters?: {
    statuses?: string[];
    assignee?: string[];
    taskTypes?: string[];
    search?: string | null;
  };
};

function withCapabilityWorkspace(scope: CapabilityScope): CapabilityScope {
  const opsWorkspace = scope.opsWorkspace || scope.opsDomain || 'finance_ops';
  return {
    ...scope,
    opsWorkspace,
    opsDomain: opsWorkspace,
  };
}

export type ExtAppCard = {
  cardId: string;
  type:
    | 'business_profile_confirm'
    | 'plan_selection'
    | 'integration_connect'
    | 'domain_preferences'
    | 'enter_workspace'
    | 'pending_confirmation';
  status: 'pending' | 'in_progress' | 'complete' | 'failed' | 'dismissed';
  title: string;
  payload: Record<string, unknown>;
  resumeToken?: string | null;
  requiresConfirmation?: boolean | null;
};

export type CapabilityExecuteResponse = {
  invocationId: string;
  result: {
    success: boolean;
    data?: Record<string, any>;
    uiActions?: Array<{
      type: 'navigate' | 'refresh' | 'toast';
      path?: string | null;
      targets?: string[] | null;
      tone?: 'info' | 'success' | 'warning' | 'error' | null;
      message?: string | null;
    }>;
    cards?: ExtAppCard[];
    requiresConfirmation?: {
      invocationId: string;
      title: string;
      message: string;
    } | null;
    auditId?: string | null;
    error?: string | null;
  };
};

export async function executeCapability(params: {
  key: string;
  scope: CapabilityScope;
  args?: Record<string, unknown>;
  confirmed?: boolean;
}): Promise<CapabilityExecuteResponse> {
  return authFetch('/api/v1/capabilities/execute', {
    method: 'POST',
    body: JSON.stringify({
      key: params.key,
      scope: withCapabilityWorkspace(params.scope),
      args: params.args || {},
      confirmed: Boolean(params.confirmed),
    }),
  });
}

export async function confirmCapability(params: {
  invocationId: string;
  scope: CapabilityScope;
}): Promise<CapabilityExecuteResponse> {
  return authFetch('/api/v1/capabilities/confirm', {
    method: 'POST',
    body: JSON.stringify({
      invocationId: params.invocationId,
      scope: withCapabilityWorkspace(params.scope),
    }),
  });
}

export async function fetchTaskContinuation(taskId: string): Promise<any> {
  return authFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}/continuation`);
}

export async function fetchTaskExecutionDetail(taskId: string): Promise<TaskExecutionDetail> {
  return authFetch(`/api/v1/worker/execution/${encodeURIComponent(taskId)}`);
}

export async function fetchHybriePeers(): Promise<HybriePeersResponse> {
  return authFetch('/api/v1/devices/hybrie/peers');
}

export type BrowserContextTakeoverStartResponse = {
  request_id: string;
  takeover_session_id: string;
  status: string;
  expires_at: string;
  viewer_url?: string | null;
  viewer_url_desktop?: string | null;
  viewer_url_mobile?: string | null;
  agent_auth_session_id?: string | null;
};

export type BrowserContextTakeoverCompleteResponse = {
  request_id: string;
  status: string;
  resumed: boolean;
};

export type PendingBrowserContextRequest = {
  id: string;
  task_id: string;
  business_profile_id: string;
  domains: string[];
  storage_types: string[];
  status: string;
  public_key?: string | null;
  expires_at?: string | null;
  needs_reauth?: boolean;
  reauth_message?: string | null;
};

export async function startBrowserContextTakeover(
  requestId: string
): Promise<BrowserContextTakeoverStartResponse> {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return authFetch(`/api/v1/browser-context/${encodeURIComponent(id)}/takeover/start`, {
    method: 'POST',
    body: JSON.stringify({}),
    headers: { 'X-Stimulir-Client-Platform': 'mobile' },
  });
}

export async function completeBrowserContextTakeover(
  requestId: string,
  contextMetadata: Record<string, unknown> = {}
): Promise<BrowserContextTakeoverCompleteResponse> {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return authFetch(`/api/v1/browser-context/${encodeURIComponent(id)}/takeover/complete`, {
    method: 'POST',
    body: JSON.stringify({
      context_metadata: contextMetadata,
    }),
    headers: { 'X-Stimulir-Client-Platform': 'mobile' },
  });
}

export async function fetchPendingBrowserContextRequests(params: {
  businessProfileId: string;
}): Promise<PendingBrowserContextRequest[]> {
  const qs = new URLSearchParams({
    business_profile_id: params.businessProfileId,
  });
  const payload = (await authFetch(`/api/v1/browser-context/pending?${qs.toString()}`)) as {
    requests?: PendingBrowserContextRequest[];
  };
  return Array.isArray(payload?.requests) ? payload.requests : [];
}

export async function markBrowserContextNeedsReauth(requestId: string): Promise<{ status: string; request_id: string }> {
  const id = String(requestId || '').trim();
  if (!id) throw new Error('Missing browser context request id');
  return authFetch(`/api/v1/browser-context/${encodeURIComponent(id)}/mark-needs-reauth`, {
    method: 'POST',
  });
}

export async function fetchNotifications(params?: {
  businessProfileId?: string;
  unreadOnly?: boolean;
  limit?: number;
  offset?: number;
}): Promise<NotificationItem[]> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params?.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'list_notifications',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        limit: params?.limit ?? 30,
        offset: params?.offset ?? 0,
        unreadOnly: params?.unreadOnly ?? false,
      },
      confirmed: true,
    });
    return (response.result.data?.notifications || []) as NotificationItem[];
  }
  const qs = new URLSearchParams({
    limit: String(params?.limit ?? 30),
    offset: String(params?.offset ?? 0),
  });
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  if (params?.unreadOnly) qs.set('unread_only', 'true');
  const response = await authFetch(`/api/v1/notifications/?${qs.toString()}`);
  return response.notifications || [];
}

export async function markNotificationRead(notificationId: string): Promise<void> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    await executeCapability({
      key: 'mark_notification_read',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { notificationId },
      confirmed: true,
    });
    return;
  }
  await authFetch(`/api/v1/notifications/${notificationId}/read`, {
    method: 'POST',
  });
}

export async function openNotification(
  notificationId: string
): Promise<{ deep_link_path: string; continuation_context: any }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'open_notification',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { notificationId },
      confirmed: true,
    });
    return (response.result.data?.result || {
      deep_link_path: '',
      continuation_context: {},
    }) as { deep_link_path: string; continuation_context: any };
  }
  return authFetch(`/api/v1/notifications/${notificationId}/open`, {
    method: 'POST',
  });
}

export async function fetchIntegrationProviders(): Promise<IntegrationProvider[]> {
  return authFetch('/api/v1/integrations/providers');
}

export async function fetchAdminIntegrationProviderToggles(): Promise<
  Array<{ provider: string; enabled: boolean; is_preview: boolean; superadmin_only?: boolean }>
> {
  return authFetch('/api/v1/admin/integrations/providers');
}

export async function fetchIntegrations(params?: {
  businessProfileId?: string;
  scope?: 'mine' | 'business';
}): Promise<IntegrationConnection[]> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params?.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'list_integrations',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        scope: params?.scope || 'mine',
      },
      confirmed: true,
    });
    return (response.result.data?.integrations || []) as IntegrationConnection[];
  }
  const qs = new URLSearchParams();
  if (params?.businessProfileId) {
    qs.set('business_profile_id', params.businessProfileId);
  }
  qs.set('scope', params?.scope || 'mine');
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/integrations${suffix}`);
}

export async function fetchFinanceOAuthConnections(params: {
  businessProfileId: string;
  provider?: 'attio' | 'stripe';
}): Promise<FinanceOAuthConnection[]> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'list_finance_oauth_connections',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        provider: params.provider,
      },
      confirmed: true,
    });
    return (response.result.data?.connections || []) as FinanceOAuthConnection[];
  }
  const qs = new URLSearchParams();
  if (params.provider) qs.set('provider', params.provider);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/finance-oauth/${encodeURIComponent(params.businessProfileId)}/connections${suffix}`);
}

export async function startFinanceOAuth(params: {
  businessProfileId: string;
  provider: 'attio' | 'stripe';
  redirectUri?: string;
}): Promise<{ auth_url: string; state: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'connect_integration',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        provider: params.provider,
        redirectUri: params.redirectUri,
      },
      confirmed: true,
    });
    return {
      auth_url: String(response.result.data?.authUrl || ''),
      state: '',
    };
  }
  return authFetch(`/api/v1/finance-oauth/${encodeURIComponent(params.businessProfileId)}/${encodeURIComponent(params.provider)}/start`, {
    method: 'POST',
    body: JSON.stringify({
      redirect_uri: params.redirectUri,
    }),
  });
}

export async function disconnectFinanceOAuth(params: {
  businessProfileId: string;
  provider: 'attio' | 'stripe';
}): Promise<FinanceOAuthConnection> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'disconnect_integration',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { provider: params.provider },
      confirmed: true,
    });
    return (response.result.data?.connection || {}) as FinanceOAuthConnection;
  }
  return authFetch(`/api/v1/finance-oauth/${encodeURIComponent(params.businessProfileId)}/connections/${encodeURIComponent(params.provider)}`, {
    method: 'DELETE',
  });
}

export async function connectIntegration(params: {
  provider: string;
  businessProfileId: string;
  redirectUri?: string;
}): Promise<{ auth_url: string; connection_id: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'connect_integration',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        provider: params.provider,
        redirectUri: params.redirectUri,
      },
      confirmed: true,
    });
    return {
      auth_url: String(response.result.data?.authUrl || ''),
      connection_id: String(response.result.data?.connectionId || ''),
    };
  }
  return authFetch('/api/v1/integrations/connect', {
    method: 'POST',
    body: JSON.stringify({
      provider: params.provider,
      business_profile_id: params.businessProfileId,
      redirect_uri: params.redirectUri,
    }),
  });
}

export async function completeIntegrationCallback(params: {
  provider: string;
  businessProfileId: string;
  connectionId?: string;
}): Promise<{ message: string; integration?: IntegrationConnection }> {
  const qs = new URLSearchParams({
    provider: params.provider,
    business_profile_id: params.businessProfileId,
  });
  if (params.connectionId) {
    qs.set('connection_id', params.connectionId);
  }
  return authFetch(`/api/v1/integrations/callback?${qs.toString()}`, {
    method: 'POST',
  });
}

export async function startMailOAuth(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
  referrerUrl?: string;
}): Promise<{ authorization_url?: string; auth_url?: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'connect_mail_oauth',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        provider: params.provider,
        referrerUrl: params.referrerUrl,
      },
      confirmed: true,
    });
    const authUrl = String(response.result.data?.authUrl || '');
    return { authorization_url: authUrl, auth_url: authUrl };
  }
  return authFetch(`/api/v1/tool-mail/oauth/${encodeURIComponent(params.provider)}/authorize-url`, {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: params.businessProfileId,
      referrer_url: params.referrerUrl,
    }),
  });
}

export async function fetchMailOAuthStatus(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
}): Promise<{
  status: string;
  connected_email?: string | null;
  owner_user_id?: string | null;
  owner_email?: string | null;
  ownership_scope?: 'user' | 'business' | string;
}> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'get_mail_oauth_status',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        provider: params.provider,
      },
      confirmed: true,
    });
    return (response.result.data?.status || {}) as {
      status: string;
      connected_email?: string | null;
      owner_user_id?: string | null;
      owner_email?: string | null;
      ownership_scope?: 'user' | 'business' | string;
    };
  }
  const qs = new URLSearchParams({
    business_profile_id: params.businessProfileId,
  });
  return authFetch(`/api/v1/tool-mail/oauth/${encodeURIComponent(params.provider)}/status?${qs.toString()}`);
}

export async function disconnectMailOAuth(params: {
  provider: 'gmail' | 'outlook';
  businessProfileId: string;
}): Promise<{ disconnected: boolean }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(params.businessProfileId);
  if (businessProfileId) {
    await executeCapability({
      key: 'disconnect_mail_oauth',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { provider: params.provider },
      confirmed: true,
    });
    return { disconnected: true };
  }
  return authFetch(`/api/v1/tool-mail/oauth/${encodeURIComponent(params.provider)}/disconnect`, {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: params.businessProfileId,
    }),
  });
}

export async function fetchAgentPingSessions(): Promise<import('../types/api').AgentPingSession[]> {
  return authFetch('/api/v1/agent-ping/sessions');
}

export async function fetchAgentPingMessages(sessionKey: string): Promise<import('../types/api').AgentPingMessage[]> {
  return authFetch(`/api/v1/agent-ping/sessions/${encodeURIComponent(sessionKey)}/messages`);
}

export async function sendAgentPingMessage(params: {
  sessionKey: string;
  text: string;
}): Promise<{ message_id: string; status: string }> {
  return authFetch('/api/v1/agent-ping/messages/send', {
    method: 'POST',
    body: JSON.stringify({
      session_key: params.sessionKey,
      text: params.text,
    }),
  });
}

export type NotionOpsDomainTag = 'finance_ops' | 'growth_ops' | 'engineering_ops' | 'legal_ops';

export async function publishArtifactToNotion(params: {
  businessProfileId: string;
  domain: NotionOpsDomainTag;
  artifactTitle: string;
  artifactType: string;
  artifactContent: string;
}): Promise<{ success: boolean; message?: string; url?: string; id?: string; error?: string }> {
  return authFetch('/api/v1/notion/artifacts/publish', {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: params.businessProfileId,
      domain: params.domain,
      artifact_title: params.artifactTitle,
      artifact_type: params.artifactType,
      artifact_content: params.artifactContent,
    }),
  });
}

export async function sendArtifactEmail(params: {
  businessProfileId: string;
  toEmail: string;
  subject: string;
  artifactTitle: string;
  artifactType: string;
  artifactContent: string;
}): Promise<{ success: boolean; provider: string; provider_message_id?: string; error?: string }> {
  return authFetch('/api/v1/tool-mail/artifacts/send', {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: params.businessProfileId,
      to_email: params.toEmail,
      subject: params.subject,
      artifact_title: params.artifactTitle,
      artifact_type: params.artifactType,
      artifact_content: params.artifactContent,
    }),
  });
}

export async function resyncIntegration(
  connectionId: string,
  payload?: { month?: string; sync_types?: string[] }
): Promise<{ message?: string; sync_id?: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'resync_integration',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        integrationId: connectionId,
        month: payload?.month,
        syncTypes: payload?.sync_types,
      },
      confirmed: true,
    });
    return (response.result.data?.result || {}) as { message?: string; sync_id?: string };
  }
  const body: Record<string, unknown> = {};
  if (payload?.month) body.month = payload.month;
  if (Array.isArray(payload?.sync_types) && payload?.sync_types.length > 0) {
    body.sync_types = payload.sync_types;
  }
  return authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}/resync`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function updateIntegration(
  connectionId: string,
  payload: {
    sync_frequency?: 'manual' | 'weekly' | 'twice_weekly' | string;
  }
): Promise<{ message?: string }> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'update_integration_settings',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        integrationId: connectionId,
        syncFrequency: payload.sync_frequency,
      },
      confirmed: true,
    });
    return (response.result.data?.connection || {}) as { message?: string };
  }
  return authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function extendTrueLayerIntegration(
  connectionId: string,
  payload?: {
    redirect_uri?: string;
    consent_confirmed?: boolean;
  }
): Promise<{
  status: 'completed' | 'authentication_required' | string;
  connection_id?: string;
  auth_url?: string | null;
  consent_expires_at?: string | null;
}> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'renew_integration_consent',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        integrationId: connectionId,
        redirectUri: payload?.redirect_uri,
        consentConfirmed: payload?.consent_confirmed ?? true,
      },
      confirmed: true,
    });
    return {
      status: String(response.result.data?.status || ''),
      connection_id: String(response.result.data?.connectionId || '') || undefined,
      auth_url: (response.result.data?.authUrl as string | null | undefined) ?? null,
    };
  }
  return authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}/extend`, {
    method: 'POST',
    body: JSON.stringify({
      redirect_uri: payload?.redirect_uri,
      consent_confirmed: payload?.consent_confirmed ?? true,
    }),
  });
}

export async function disconnectIntegration(connectionId: string): Promise<void> {
  const businessProfileId = await resolveCapabilityBusinessProfileId();
  if (businessProfileId) {
    await executeCapability({
      key: 'disconnect_integration',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: { integrationId: connectionId },
      confirmed: true,
    });
    return;
  }
  await authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}`, {
    method: 'DELETE',
  });
}

export async function fetchLedgerOverview(businessProfileId: string): Promise<LedgerOverview> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/ledger/overview?${qs.toString()}`);
}

export async function connectLedger(businessProfileId: string): Promise<LedgerOverview['connection']> {
  return authFetch('/api/v1/ledger/connect', {
    method: 'POST',
    body: JSON.stringify({ business_profile_id: businessProfileId }),
  });
}

export async function disconnectLedger(businessProfileId: string): Promise<LedgerOverview['connection']> {
  return authFetch('/api/v1/ledger/disconnect', {
    method: 'POST',
    body: JSON.stringify({ business_profile_id: businessProfileId }),
  });
}

export async function fetchLedgerAccounts(businessProfileId: string): Promise<LedgerAccountRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/ledger/accounts?${qs.toString()}`);
}

export async function fetchLedgerTaxCodes(businessProfileId: string): Promise<LedgerTaxCodeRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/ledger/tax-codes?${qs.toString()}`);
}

export async function fetchLedgerJournalEntries(
  businessProfileId: string,
  params?: { limit?: number },
): Promise<LedgerJournalEntryRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  if (typeof params?.limit === 'number') qs.set('limit', String(params.limit));
  return authFetch(`/api/v1/ledger/journal-entries?${qs.toString()}`);
}

export async function fetchLedgerJournalProposals(
  businessProfileId: string,
  params?: { status?: string },
): Promise<LedgerJournalProposalRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  if (params?.status) qs.set('status', params.status);
  return authFetch(`/api/v1/ledger/journal-proposals?${qs.toString()}`);
}

export async function fetchLedgerSourceObjects(
  businessProfileId: string,
  params?: { limit?: number; provider?: string; objectType?: string },
): Promise<LedgerSourceObjectRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  if (typeof params?.limit === 'number') qs.set('limit', String(params.limit));
  if (params?.provider) qs.set('provider', params.provider);
  if (params?.objectType) qs.set('object_type', params.objectType);
  return authFetch(`/api/v1/ledger/source-objects?${qs.toString()}`);
}

export async function fetchLedgerVatPeriods(businessProfileId: string): Promise<LedgerVatPeriodRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/ledger/vat-periods?${qs.toString()}`);
}

export async function fetchLedgerVatReturns(
  businessProfileId: string,
  params?: { status?: string; limit?: number },
): Promise<LedgerVatReturnRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  if (params?.status) qs.set('status', params.status);
  if (typeof params?.limit === 'number') qs.set('limit', String(params.limit));
  return authFetch(`/api/v1/ledger/vat-returns?${qs.toString()}`);
}

export async function fetchLedgerLiquiditySources(
  businessProfileId: string,
  params?: { providers?: string[] },
): Promise<LedgerLiquiditySourceRecord[]> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  if (params?.providers?.length) qs.set('providers', params.providers.join(','));
  return authFetch(`/api/v1/ledger/liquidity-sources?${qs.toString()}`);
}

export async function importLedgerLiquiditySources(
  businessProfileId: string,
  providers?: string[],
): Promise<{
  imported_accounts: number;
  mapped_sources: number;
  sources: LedgerLiquiditySourceRecord[];
}> {
  return authFetch('/api/v1/ledger/liquidity-sources/import', {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: businessProfileId,
      providers,
    }),
  });
}

export async function saveLedgerAccountMapping(params: {
  businessProfileId: string;
  provider: string;
  accountId: string;
  externalAccountId: string;
  externalCode?: string | null;
  externalName?: string | null;
  metadata?: Record<string, unknown>;
}): Promise<Record<string, unknown>> {
  return authFetch('/api/v1/ledger/account-mappings', {
    method: 'POST',
    body: JSON.stringify({
      business_profile_id: params.businessProfileId,
      provider: params.provider,
      account_id: params.accountId,
      external_account_id: params.externalAccountId,
      external_code: params.externalCode,
      external_name: params.externalName,
      metadata: params.metadata || {},
    }),
  });
}

export async function fetchEngineeringIntegrations(
  businessProfileId: string
): Promise<EngineeringIntegrationConfig[]> {
  return authFetch(`/api/v1/engineering-integrations/${encodeURIComponent(businessProfileId)}`);
}

export async function updateEngineeringIntegration(params: {
  businessProfileId: string;
  provider: EngineeringIntegrationProvider;
  enabled?: boolean;
  token?: string | null;
  config?: Record<string, unknown>;
  authType?: string;
}): Promise<EngineeringIntegrationConfig> {
  const payload: Record<string, unknown> = {};
  if (typeof params.enabled !== 'undefined') payload.enabled = params.enabled;
  if (typeof params.token !== 'undefined') payload.token = params.token;
  if (typeof params.config !== 'undefined') payload.config = params.config;
  if (typeof params.authType !== 'undefined') payload.auth_type = params.authType;

  return authFetch(
    `/api/v1/engineering-integrations/${encodeURIComponent(params.businessProfileId)}/${encodeURIComponent(params.provider)}`,
    {
      method: 'PUT',
      body: JSON.stringify(payload),
    }
  );
}

export async function disconnectEngineeringIntegration(params: {
  businessProfileId: string;
  provider: EngineeringIntegrationProvider;
}): Promise<EngineeringIntegrationConfig> {
  return authFetch(
    `/api/v1/engineering-integrations/${encodeURIComponent(params.businessProfileId)}/${encodeURIComponent(params.provider)}`,
    {
      method: 'DELETE',
    }
  );
}

export async function validateEngineeringIntegration(params: {
  businessProfileId: string;
  provider: EngineeringIntegrationProvider;
}): Promise<{ ok: boolean; provider: string; validated_at: string; details?: Record<string, unknown>; error?: string }> {
  return authFetch(
    `/api/v1/engineering-integrations/${encodeURIComponent(params.businessProfileId)}/${encodeURIComponent(params.provider)}/validate`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
}

export async function syncEngineeringLinear(
  businessProfileId: string
): Promise<{ synced: number; business_profile_id: string }> {
  return authFetch(`/api/v1/engineering-integrations/${encodeURIComponent(businessProfileId)}/linear_mcp/sync`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function startEngineeringOAuth(params: {
  businessProfileId: string;
  provider: EngineeringIntegrationProvider;
}): Promise<{ auth_url: string; state: string }> {
  return authFetch(
    `/api/v1/engineering-oauth/${encodeURIComponent(params.businessProfileId)}/${encodeURIComponent(params.provider)}/start`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    }
  );
}

export async function fetchBusinessProfiles(): Promise<BusinessProfile[]> {
  return authFetch('/api/v1/business-profiles/?limit=100');
}

export async function fetchBillingProducts(params?: {
  businessProfileId?: string;
}): Promise<BillingProduct[]> {
  const qs = new URLSearchParams();
  if (params?.businessProfileId) {
    qs.set('business_profile_id', params.businessProfileId);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const payload = (await authFetch(`/api/v1/billing/products${suffix}`)) as BillingProductsResponse;
  return Array.isArray(payload?.products) ? payload.products : [];
}

export async function fetchBillingCustomer(params?: {
  businessProfileId?: string;
}): Promise<BillingCustomerResponse> {
  const qs = new URLSearchParams();
  if (params?.businessProfileId) {
    qs.set('business_profile_id', params.businessProfileId);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/billing/customer${suffix}`);
}

export async function billingCheckout(request: BillingCheckoutRequest): Promise<BillingActionResponse> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(request.business_profile_id);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'select_plan',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        productId: request.product_id,
        productIds: request.product_ids,
        successUrl: request.success_url,
        checkout: true,
        options: request.options,
      },
      confirmed: true,
    });
    return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
  }
  return authFetch('/api/v1/billing/checkout', {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function billingAttach(request: BillingAttachRequest): Promise<BillingActionResponse> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(request.business_profile_id);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'select_plan',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        productId: request.product_id,
        productIds: request.product_ids,
        checkout: false,
        options: request.options,
      },
      confirmed: true,
    });
    return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
  }
  return authFetch('/api/v1/billing/attach', {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function billingCancel(request: BillingCancelRequest): Promise<BillingActionResponse> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(request.business_profile_id);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'cancel_plan',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        productId: request.product_id,
        cancelImmediately: request.cancel_immediately,
      },
      confirmed: true,
    });
    return (response.result.data || { url: null, data: {} }) as BillingActionResponse;
  }
  return authFetch('/api/v1/billing/cancel', {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function openBillingPortal(request: BillingPortalRequest): Promise<BillingPortalResponse> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(request.business_profile_id);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'open_billing_portal',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        returnUrl: request.return_url,
      },
      confirmed: true,
    });
    return {
      customer_id: String(response.result.data?.customerId || ''),
      url: String(response.result.data?.url || ''),
    };
  }
  return authFetch('/api/v1/billing/portal', {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function fetchBusinessProfileStats(profileId: string): Promise<BusinessProfileStats> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/stats`);
}

export async function fetchBusinessProfileMembers(profileId: string): Promise<BusinessProfileMember[]> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/members`);
}

export async function fetchBusinessAuditSettings(profileId: string): Promise<BusinessAuditSettings> {
  try {
    const response = await authFetch(`/api/v1/business-settings/${encodeURIComponent(profileId)}/audit`);
    return extractBusinessAuditSettings(response);
  } catch (error) {
    if (!isNotFoundApiError(error)) throw error;
    const legacy = await authFetch(`/api/v1/business-settings/${encodeURIComponent(profileId)}`);
    return extractBusinessAuditSettings(legacy);
  }
}

export async function updateBusinessAuditSettings(
  profileId: string,
  payload: BusinessAuditSettingsMutation
): Promise<BusinessAuditSettings> {
  try {
    const response = await authFetch(`/api/v1/business-settings/${encodeURIComponent(profileId)}/audit`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return extractBusinessAuditSettings(response);
  } catch (error) {
    if (!isNotFoundApiError(error)) throw error;
    const legacy = await authFetch(`/api/v1/business-settings/${encodeURIComponent(profileId)}`, {
      method: 'PUT',
      body: JSON.stringify({ audit: payload }),
    });
    return extractBusinessAuditSettings(legacy);
  }
}

export async function fetchBusinessAiAccess(profileId: string): Promise<BusinessAiAccess> {
  return authFetch(`/api/v1/business-settings/${encodeURIComponent(profileId)}/ai-access`);
}

export async function fetchBusinessAdaptiveExecutionLineage(
  profileId: string
): Promise<BusinessAdaptiveExecutionLineage> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/adaptive-execution/lineage`);
}

export async function updateBusinessAiWorkspaceEnabled(
  profileId: string,
  workspaceKey: string,
  enabled: boolean
): Promise<BusinessAiAccess['workspaces'][number]> {
  return authFetch(
    `/api/v1/business-settings/${encodeURIComponent(profileId)}/ai-access/workspaces/${encodeURIComponent(workspaceKey)}/enabled`,
    {
      method: 'PUT',
      body: JSON.stringify({ enabled }),
    }
  );
}

export async function updateBusinessAiFeatureEnabled(
  profileId: string,
  featureKey: string,
  enabled: boolean
): Promise<BusinessAiAccess['features'][number]> {
  return authFetch(
    `/api/v1/business-settings/${encodeURIComponent(profileId)}/ai-access/features/${encodeURIComponent(featureKey)}/enabled`,
    {
      method: 'PUT',
      body: JSON.stringify({ enabled }),
    }
  );
}

export async function addBusinessProfileMember(
  profileId: string,
  payload: { email: string; role: 'owner' | 'accountant' | 'staff' | 'viewer' | string }
): Promise<{ message: string }> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/members`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function removeBusinessProfileMember(
  profileId: string,
  userId: string
): Promise<{ message: string }> {
  return authFetch(
    `/api/v1/business-profiles/${encodeURIComponent(profileId)}/members/${encodeURIComponent(userId)}`,
    {
      method: 'DELETE',
    }
  );
}

export async function createBusinessProfile(
  payload: BusinessProfileMutation
): Promise<BusinessProfile> {
  return authFetch('/api/v1/business-profiles/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateBusinessProfile(
  profileId: string,
  payload: Partial<BusinessProfileMutation>
): Promise<BusinessProfile> {
  const businessProfileId = await resolveCapabilityBusinessProfileId(profileId);
  if (businessProfileId) {
    const response = await executeCapability({
      key: 'update_business_profile',
      scope: {
        businessProfileId,
        opsDomain: 'finance_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        profileId,
        name: payload.name,
        industry: payload.industry,
        metadata: payload.metadata,
        vendorPatterns: payload.vendor_patterns,
        approvalWorkflows: payload.approval_workflows,
      },
      confirmed: true,
    });
    return (response.result.data?.businessProfile || {}) as BusinessProfile;
  }
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function fetchResearchWorkerStatus(businessProfileId: string): Promise<ResearchWorkerStatus> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/worker/status?${qs.toString()}`);
}

export async function fetchBookkeeperWorkerStatus(businessProfileId: string): Promise<BookkeeperWorkerStatus> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/worker/bookkeeper/status?${qs.toString()}`);
}

export async function fetchIngestionWorkerStatus(businessProfileId: string): Promise<IngestionWorkerStatus> {
  const qs = new URLSearchParams({ business_profile_id: businessProfileId });
  return authFetch(`/api/v1/worker/ingestion/status?${qs.toString()}`);
}

export async function fetchGrowthWorkerActivity(params?: {
  businessProfileId?: string;
}): Promise<GrowthWorkerActivity> {
  const qs = new URLSearchParams();
  if (params?.businessProfileId) qs.set('business_profile_id', params.businessProfileId);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/growth/worker/activity${suffix}`);
}

export async function syncUser(): Promise<MeResponse> {
  return authFetch('/api/v1/users/sync', {
    method: 'POST',
  });
}

export async function fetchMe(): Promise<MeResponse> {
  return authFetch('/api/v1/users/me');
}

export async function simpleChat(request: SimpleChatRequest): Promise<SimpleChatResponse> {
  const domain = String(request?.context?.domain || request?.context?.metadata?.domain || '').toLowerCase().trim();
  const base = domain === 'growth_ops'
    ? '/api/v1/growth'
    : domain === 'engineering_ops'
    ? '/api/v1/engineering-chat'
    : '/api/v1/finance-chat';
  return authFetch(`${base}/chat`, {
    method: 'POST',
    body: JSON.stringify(request),
  });
}

export async function simpleChatStream(params: {
  request: SimpleChatRequest;
  onChunk: (content: string) => void;
  onDone: () => void;
  onError: (error: string) => void;
  onEvent?: (event: Record<string, any>) => void;
  signal?: AbortSignal;
}): Promise<void> {
  const domain = String(params.request?.context?.domain || params.request?.context?.metadata?.domain || '').toLowerCase().trim();
  const base = domain === 'growth_ops'
    ? '/api/v1/growth'
    : domain === 'engineering_ops'
    ? '/api/v1/engineering-chat'
    : '/api/v1/finance-chat';
  const url = `${API_URL}${base}/chat/stream`;

  type SseDispatchResult = 'continue' | 'done' | 'error';
  interface SseParseState {
    lineBuffer: string;
    eventName: string;
    dataLines: string[];
  }

  const createSseParseState = (): SseParseState => ({
    lineBuffer: '',
    eventName: '',
    dataLines: [],
  });

  const dispatchDataLine = (dataStr: string, eventName?: string): SseDispatchResult => {
    if (dataStr.trim() === '[DONE]') {
      params.onDone();
      return 'done';
    }

    try {
      const decoded = JSON.parse(dataStr.trim());
      const parsed =
        decoded && typeof decoded === 'object' && !Array.isArray(decoded)
          ? (decoded as Record<string, any>)
          : {};
      const data =
        eventName && !String(parsed?.type || '').trim()
          ? { ...parsed, type: eventName }
          : parsed;
      const eventType = String(data?.type || '').trim().toLowerCase();

      if ((eventType === 'content' || eventType === 'text_delta' || eventType === 'text-delta') && (data.content ?? data.text)) {
        if (String(data.content_kind || '').trim().toLowerCase() === 'reasoning') {
          params.onEvent?.({ type: 'reasoning_delta', reasoning: data.content ?? data.text });
          return 'continue';
        }
        params.onChunk(String(data.content ?? data.text));
        return 'continue';
      }

      if (eventType === 'reasoning_delta' || eventType === 'reasoning-delta') {
        const reasoning = String(data.reasoning ?? data.content ?? data.text ?? '');
        if (reasoning) params.onEvent?.({ type: 'reasoning_delta', reasoning });
        return 'continue';
      }

      if (eventType === 'done') {
        params.onDone();
        return 'done';
      }

      if (eventType === 'error') {
        params.onEvent?.(data);
        params.onError(formatStrictErrorPayload(data, 'Unknown streaming error'));
        return 'error';
      }

      params.onEvent?.(data);
      return 'continue';
    } catch {
      return 'continue';
    }
  };

  const consumeSseChunk = (chunk: string, state: SseParseState): SseDispatchResult => {
    state.lineBuffer += chunk;
    let cursor = 0;

    const flushFrame = (): SseDispatchResult => {
      if (!state.dataLines.length) {
        state.eventName = '';
        return 'continue';
      }
      const payload = state.dataLines.join('\n');
      const frameEventName = state.eventName || undefined;
      state.dataLines = [];
      state.eventName = '';
      return dispatchDataLine(payload, frameEventName);
    };

    while (true) {
      const newlineIndex = state.lineBuffer.indexOf('\n', cursor);
      if (newlineIndex < 0) break;
      let line = state.lineBuffer.slice(cursor, newlineIndex);
      cursor = newlineIndex + 1;
      if (line.endsWith('\r')) line = line.slice(0, -1);

      if (line === '') {
        const result = flushFrame();
        if (result !== 'continue') {
          state.lineBuffer = state.lineBuffer.slice(cursor);
          return result;
        }
        continue;
      }
      if (line.startsWith(':')) continue;

      const colonIdx = line.indexOf(':');
      const field = colonIdx >= 0 ? line.slice(0, colonIdx) : line;
      let value = colonIdx >= 0 ? line.slice(colonIdx + 1) : '';
      if (value.startsWith(' ')) value = value.slice(1);

      if (field === 'event') {
        state.eventName = value;
        continue;
      }
      if (field === 'data') {
        state.dataLines.push(value);
      }
    }

    state.lineBuffer = state.lineBuffer.slice(cursor);
    return 'continue';
  };

  const flushSseState = (state: SseParseState): SseDispatchResult => consumeSseChunk('\n\n', state);

  try {
    const token = await getAccessToken();
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(params.request),
      signal: params.signal,
    });

    if (!response.ok) {
      const errorText = await response.text();
      params.onError(`HTTP ${response.status}: ${errorText}`);
      return;
    }

    const reader = (response as any).body?.getReader?.();
    if (reader) {
      const decoder = new TextDecoder();
      const sseState = createSseParseState();

      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            const terminal = flushSseState(sseState);
            if (terminal === 'done' || terminal === 'error') return;
            params.onDone();
            break;
          }
          const terminal = consumeSseChunk(decoder.decode(value, { stream: true }), sseState);
          if (terminal === 'done' || terminal === 'error') return;
        }
      } catch (err: any) {
        if (err?.name === 'AbortError') throw err;
        params.onError(err?.message || 'Streaming read failed');
      }
      return;
    }

    if (typeof XMLHttpRequest === 'undefined') {
      params.onError('Streaming unavailable on this platform (no fetch reader and no XMLHttpRequest support).');
      return;
    }

    await new Promise<void>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      let finished = false;
      let lastOffset = 0;
      let sawStreamBytes = false;
      let abortHandler: (() => void) | null = null;
      const sseState = createSseParseState();

      const finalize = (cb: () => void, withReject?: unknown) => {
        if (finished) return;
        finished = true;
        if (params.signal && abortHandler) {
          params.signal.removeEventListener('abort', abortHandler);
        }
        try {
          cb();
          if (withReject) {
            reject(withReject);
          } else {
            resolve();
          }
        } catch (callbackErr) {
          reject(callbackErr);
        }
      };

      const processNewText = () => {
        const responseText = String(xhr.responseText || '');
        if (responseText.length <= lastOffset) return;
        const chunk = responseText.slice(lastOffset);
        sawStreamBytes = true;
        lastOffset = responseText.length;
        const terminal = consumeSseChunk(chunk, sseState);
        if (terminal === 'done') {
          finalize(() => undefined);
        } else if (terminal === 'error') {
          finalize(() => undefined);
        }
      };

      xhr.onreadystatechange = () => {
        if (finished) return;
        if (xhr.readyState === XMLHttpRequest.HEADERS_RECEIVED) {
          if (xhr.status < 200 || xhr.status >= 300) {
            const errorBody = String(xhr.responseText || '').trim();
            finalize(() => params.onError(`HTTP ${xhr.status}: ${errorBody || xhr.statusText || 'Streaming request failed'}`));
            return;
          }
        }
        if (xhr.readyState === XMLHttpRequest.LOADING || xhr.readyState === XMLHttpRequest.DONE) {
          processNewText();
        }
        if (xhr.readyState === XMLHttpRequest.DONE && !finished) {
          if (!sawStreamBytes) {
            finalize(() => params.onError('No stream payload received from server.'));
            return;
          }
          const terminal = flushSseState(sseState);
          if (terminal === 'done' || terminal === 'error') {
            finalize(() => undefined);
            return;
          }
          finalize(() => params.onDone());
        }
      };

      xhr.onerror = () => {
        const err = new Error('Streaming request failed');
        (err as any).code = 'STREAM_XHR_ERROR';
        finalize(() => undefined, err);
      };

      xhr.ontimeout = () => {
        const err = new Error('Streaming request timed out');
        (err as any).code = 'STREAM_XHR_TIMEOUT';
        finalize(() => undefined, err);
      };

      xhr.onabort = () => {
        const abortError = new Error('Aborted');
        (abortError as any).name = 'AbortError';
        finalize(() => undefined, abortError);
      };

      abortHandler = () => xhr.abort();
      if (params.signal) {
        if (params.signal.aborted) {
          xhr.abort();
          return;
        }
        params.signal.addEventListener('abort', abortHandler);
      }

      xhr.open('POST', url, true);
      xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.setRequestHeader('Accept', 'text/event-stream');
      xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.send(JSON.stringify(params.request));
    });
  } catch (err: any) {
    if (err?.name === 'AbortError') throw err;
    params.onError(err?.message || 'Streaming request failed');
  }
}

export async function registerNotificationEndpoint(params: {
  token: string;
  platform: 'ios' | 'macos' | 'web';
  environment: 'sandbox' | 'production';
  businessProfileId?: string;
}) {
  return authFetch('/api/v1/notification-endpoints/', {
    method: 'POST',
    body: JSON.stringify({
      platform: params.platform,
      channel: 'apns',
      token: params.token,
      environment: params.environment,
      business_profile_id: params.businessProfileId || null,
      metadata: {
        app: 'mobile',
      },
    }),
  });
}
