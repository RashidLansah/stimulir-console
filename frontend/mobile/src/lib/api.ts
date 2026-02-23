import { API_URL } from './config';
import { supabase } from './supabase';
import type {
  BusinessProfile,
  BusinessProfileMember,
  BusinessProfileStats,
  EngineeringIntegrationConfig,
  EngineeringIntegrationProvider,
  GrowthLead,
  GrowthPlaybook,
  GrowthExperiment,
  GrowthProject,
  GrowthSignal,
  GrowthTopic,
  IntegrationConnection,
  IntegrationProvider,
  NotificationItem,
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

export type BusinessProfileMutation = {
  name: string;
  industry?: string | null;
  metadata?: Record<string, unknown>;
  vendor_patterns?: Record<string, unknown>;
  approval_workflows?: Record<string, unknown>;
};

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

async function getAccessToken(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) {
    throw new Error('Not authenticated');
  }
  return token;
}

async function authFetch(path: string, init?: RequestInit) {
  const token = await getAccessToken();
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(body || `Request failed (${res.status})`);
  }

  if (res.status === 204) return null;
  return res.json();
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

export async function updateTaskDetails(params: {
  taskId: string;
  summary?: string | null;
  amount?: number | null;
  currency?: string | null;
  vendor?: string | null;
  category?: string | null;
  date?: string | null;
  description?: string | null;
}): Promise<Task> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key === 'taskId') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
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
  return authFetch('/api/v1/growth/radar/run', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getGrowthSignal(id: string): Promise<GrowthSignal> {
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}`);
}

export async function updateGrowthSignal(params: {
  id: string;
  source?: string | null;
  source_url?: string | null;
  title?: string | null;
  content?: string | null;
  author?: string | null;
  stage?: string | null;
}): Promise<GrowthSignal> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(params)) {
    if (key === 'id') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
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
    if (key === 'id') continue;
    if (typeof value === 'undefined') continue;
    payload[key] = value;
  }
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(params.id)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function qualifyGrowthSignal(id: string): Promise<GrowthLead> {
  return authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}/qualify`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function dismissGrowthSignal(id: string, reason?: string): Promise<void> {
  await authFetch(`/api/v1/growth/signals/${encodeURIComponent(id)}/dismiss`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function updateGrowthLeadStage(params: {
  id: string;
  stage: string;
  notes?: string;
}): Promise<GrowthLead> {
  return authFetch(`/api/v1/growth/leads/${encodeURIComponent(params.id)}/stage`, {
    method: 'POST',
    body: JSON.stringify({
      stage: params.stage,
      notes: params.notes,
    }),
  });
}

export async function unqualifyGrowthLead(id: string): Promise<{ success: boolean; message: string }> {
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

export async function fetchTaskContinuation(taskId: string): Promise<any> {
  return authFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}/continuation`);
}

export async function fetchTaskExecutionDetail(taskId: string): Promise<TaskExecutionDetail> {
  return authFetch(`/api/v1/worker/execution/${encodeURIComponent(taskId)}`);
}

export async function fetchNotifications(params?: {
  businessProfileId?: string;
  unreadOnly?: boolean;
  limit?: number;
  offset?: number;
}): Promise<NotificationItem[]> {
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
  await authFetch(`/api/v1/notifications/${notificationId}/read`, {
    method: 'POST',
  });
}

export async function openNotification(
  notificationId: string
): Promise<{ deep_link_path: string; continuation_context: any }> {
  return authFetch(`/api/v1/notifications/${notificationId}/open`, {
    method: 'POST',
  });
}

export async function fetchIntegrationProviders(): Promise<IntegrationProvider[]> {
  return authFetch('/api/v1/integrations/providers');
}

export async function fetchIntegrations(params?: {
  businessProfileId?: string;
}): Promise<IntegrationConnection[]> {
  const qs = new URLSearchParams();
  if (params?.businessProfileId) {
    qs.set('business_profile_id', params.businessProfileId);
  }
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return authFetch(`/api/v1/integrations${suffix}`);
}

export async function connectIntegration(params: {
  provider: string;
  businessProfileId: string;
  redirectUri?: string;
}): Promise<{ auth_url: string; connection_id: string }> {
  return authFetch('/api/v1/integrations/connect', {
    method: 'POST',
    body: JSON.stringify({
      provider: params.provider,
      business_profile_id: params.businessProfileId,
      redirect_uri: params.redirectUri,
    }),
  });
}

export async function verifyNangoIntegration(params: {
  provider: string;
  businessProfileId: string;
  nangoConnectionId?: string;
}): Promise<{ message: string; integration?: IntegrationConnection; nango_connection_id?: string }> {
  const qs = new URLSearchParams({
    provider: params.provider,
    business_profile_id: params.businessProfileId,
  });
  if (params.nangoConnectionId) {
    qs.set('nango_connection_id', params.nangoConnectionId);
  }
  return authFetch(`/api/v1/integrations/verify-nango?${qs.toString()}`, {
    method: 'POST',
  });
}

export async function resyncIntegration(connectionId: string): Promise<{ message?: string; sync_id?: string }> {
  return authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}/resync`, {
    method: 'POST',
    body: JSON.stringify({}),
  });
}

export async function disconnectIntegration(connectionId: string): Promise<void> {
  await authFetch(`/api/v1/integrations/${encodeURIComponent(connectionId)}`, {
    method: 'DELETE',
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

export async function fetchBusinessProfileStats(profileId: string): Promise<BusinessProfileStats> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/stats`);
}

export async function fetchBusinessProfileMembers(profileId: string): Promise<BusinessProfileMember[]> {
  return authFetch(`/api/v1/business-profiles/${encodeURIComponent(profileId)}/members`);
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

  const nonStreamingFallback = async () => {
    const res = await simpleChat(params.request);
    if (!res?.success) {
      params.onError(res?.error || 'Chat request failed');
      return;
    }

    const full = String(res.content || '');
    const chunkSize = 160;
    for (let i = 0; i < full.length; i += chunkSize) {
      if (params.signal?.aborted) {
        const err: any = new Error('Aborted');
        err.name = 'AbortError';
        throw err;
      }
      params.onChunk(full.slice(i, i + chunkSize));
      // Keep UI responsive but fast.
      // eslint-disable-next-line no-await-in-loop
      await new Promise((r) => setTimeout(r, 12));
    }
    params.onDone();
  };

  try {
    const token = await getAccessToken();
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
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

    // RN fetch streaming support varies; gracefully fall back.
    const reader = (response as any).body?.getReader?.();
    if (!reader) {
      await nonStreamingFallback();
      return;
    }

    const decoder = new TextDecoder();
    let buffer = '';

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          params.onDone();
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          const dataStr = line.slice(6);
          if (dataStr.trim() === '[DONE]') {
            params.onDone();
            return;
          }
          try {
            const data = JSON.parse(dataStr);
            if (data.type === 'content' && data.content) {
              params.onChunk(String(data.content));
            } else if (data.type === 'done') {
              params.onDone();
              return;
            } else if (data.type === 'error') {
              params.onError(String(data.error || 'Unknown streaming error'));
              return;
            } else {
              params.onEvent?.(data);
            }
          } catch {
            // ignore malformed JSON
          }
        }
      }
    } catch (err: any) {
      // If streaming breaks on-device, fall back to non-streaming.
      if (err?.name === 'AbortError') throw err;
      await nonStreamingFallback();
    }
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
