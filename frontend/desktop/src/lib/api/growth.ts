/**
 * Growth Engine API Client
 * Provides typed API calls for all Growth Engine endpoints
 */

import apiClient, { getRuntimeBusinessProfileId } from './client';
import { capabilitiesApi } from './capabilities';
import type {
  GrowthProject,
  ProjectCreate,
  ProjectUpdate,
  GrowthTopic,
  TopicCreate,
  TopicUpdate,
  DemandSignal,
  SignalCreate,
  SignalUpdate,
  GrowthICP,
  ICPCreate,
  ICPUpdate,
  GrowthLead,
  LeadCreate,
  LeadUpdate,
  LeadStageUpdate,
  LeadAssignUpdate,
  GrowthPlaybook,
  PlaybookCreate,
  PlaybookUpdate,
  GrowthArtifact,
  ArtifactCreate,
  ArtifactUpdate,
  ArtifactGenerateRequest,
  PipelineView,
  PipelineStats,
  BulkMoveRequest,
  GrowthMetric,
  MetricTrends,
  GrowthBottleneck,
  GrowthRecommendation,
  GrowthPersona,
  PersonaCreate,
  PersonaUpdate,
  GrowthExperiment,
  ExperimentCreate,
  ExperimentUpdate,
  ExperimentResults,
  NotionConfig,
  NotionSetupRequest,
  NotionStatus,
  NotionSyncResult,
  SignalSource,
  PipelineStage,
  ArtifactType,
  ArtifactStatus,
  ExperimentStatus,
  SocialPlatform,
  NetworkRegion,
} from '../types/growth';

const GROWTH_BASE = '/api/v1/growth';
const ACTIVE_PROFILE_STORAGE_KEY = 'stimulir_active_profile_id';

function resolveGrowthBusinessProfileId(explicit?: string): string | undefined {
  if (explicit && explicit.trim().length > 0) return explicit.trim();
  const fromRuntime = getRuntimeBusinessProfileId();
  if (fromRuntime && fromRuntime.trim().length > 0) return fromRuntime.trim();
  if (typeof window === 'undefined') return undefined;
  const fromStorage = String(window.localStorage.getItem(ACTIVE_PROFILE_STORAGE_KEY) || '').trim();
  return fromStorage.length > 0 ? fromStorage : undefined;
}

function withGrowthBusinessProfile<T extends Record<string, unknown>>(params?: T, explicit?: string): T | Record<string, unknown> | undefined {
  const businessProfileId = resolveGrowthBusinessProfileId(explicit);
  if (!businessProfileId) return params;
  return {
    ...(params || {}),
    business_profile_id: businessProfileId,
  };
}

function growthConfig<T extends Record<string, unknown>>(params?: T, explicit?: string) {
  const scopedParams = withGrowthBusinessProfile(params, explicit);
  return scopedParams ? { params: scopedParams } : undefined;
}

function growthCapabilityScope(explicitBusinessProfileId?: string) {
  return {
    businessProfileId: resolveGrowthBusinessProfileId(explicitBusinessProfileId),
    opsDomain: 'growth_ops' as const,
    mode: 'govern' as const,
    modeContext: 'workspace' as const,
  };
}

// =============================================================================
// PROJECTS API
// =============================================================================

export const projectsApi = {
  list: async (activeOnly = true): Promise<GrowthProject[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/projects`,
      growthConfig({ active_only: activeOnly })
    );
    return res.data;
  },

  get: async (id: string): Promise<GrowthProject> => {
    const res = await apiClient.get(`${GROWTH_BASE}/projects/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: ProjectCreate): Promise<GrowthProject> => {
    const res = await apiClient.post(`${GROWTH_BASE}/projects`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: ProjectUpdate): Promise<GrowthProject> => {
    const res = await apiClient.put(`${GROWTH_BASE}/projects/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/projects/${id}`, growthConfig());
  },

  assignTopics: async (projectId: string, topicIds: string[]): Promise<{ success: boolean; updated_count: number }> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/projects/${projectId}/assign-topics`,
      topicIds,
      growthConfig()
    );
    return res.data;
  },

  assignSignals: async (projectId: string, signalIds: string[]): Promise<{ success: boolean; updated_count: number }> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/projects/${projectId}/assign-signals`,
      signalIds,
      growthConfig()
    );
    return res.data;
  },
};

export const topicProjectApi = {
  moveToProject: async (topicId: string, projectId: string, moveSignals = true): Promise<{
    success: boolean;
    topic_id: string;
    old_project_id: string | null;
    new_project_id: string;
    signals_moved: number;
  }> => {
    const res = await apiClient.put(
      `${GROWTH_BASE}/topics/${topicId}/move-to-project/${projectId}`,
      null,
      growthConfig({ move_signals: moveSignals })
    );
    return res.data;
  },
};

// =============================================================================
// TOPICS API
// =============================================================================

export const topicsApi = {
  list: async (activeOnly = true, projectId?: string): Promise<GrowthTopic[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/topics`,
      growthConfig({ active_only: activeOnly, project_id: projectId })
    );
    return res.data;
  },

  get: async (id: string): Promise<GrowthTopic> => {
    const res = await apiClient.get(`${GROWTH_BASE}/topics/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: TopicCreate): Promise<GrowthTopic> => {
    const res = await apiClient.post(`${GROWTH_BASE}/topics`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: TopicUpdate): Promise<GrowthTopic> => {
    const res = await apiClient.put(`${GROWTH_BASE}/topics/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/topics/${id}`, growthConfig());
  },

  runRadar: async (
    topicIds?: string[],
    platforms?: string[],
    businessProfileId?: string
  ): Promise<{ success: boolean; message: string }> => {
    const scopedBusinessProfileId = resolveGrowthBusinessProfileId(businessProfileId);
    if (scopedBusinessProfileId) {
      const response = await capabilitiesApi.execute({
        key: 'run_choreo_growth_radar',
        scope: {
          businessProfileId: scopedBusinessProfileId,
          opsDomain: 'growth_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          topicIds,
          platforms,
        },
        confirmed: true,
      });
      return (response.result.data?.result || { success: false, message: 'Failed to queue radar run' }) as {
        success: boolean;
        message: string;
      };
    }
    const res = await apiClient.post(`${GROWTH_BASE}/radar/run`, {
      topic_ids: topicIds,
      platforms: platforms,
      business_profile_id: businessProfileId,
    });
    return res.data;
  },
};

// =============================================================================
// RADAR SEARCH API (Direct Platform Searches)
// =============================================================================

export interface PlatformSearchRequest {
  platform: 'reddit' | 'linkedin' | 'web_search' | 'twitter' | 'hackernews' | 'instagram' | 'producthunt' | 'substack';
  keywords: string[];
  subreddits?: string[];
  hashtags?: string[];
  publications?: string[];  // For Substack
  use_auth?: boolean;
  max_results?: number;
}

export interface PlatformContextStatus {
  has_context: boolean;
  cookie_count: number;
  domains: string[];
}

export interface ContextStatusResponse {
  success: boolean;
  has_any_context: boolean;
  platforms: Record<string, PlatformContextStatus>;
  last_updated?: string;
  message?: string;
}

export interface CommunityDiscoveryRequest {
  platform: 'reddit' | 'linkedin' | 'twitter' | 'instagram' | 'producthunt' | 'substack' | 'hackernews';
  keywords: string[];
  seed_communities?: string[];
  use_auth?: boolean;
  max_results?: number;
}

export interface DiscoveredCommunity {
  name: string;
  platform: string;
  url?: string;
  description?: string;
  member_count?: number;
  relevance_score?: number;
  type?: string;
  discovery_method: 'browser' | 'graph';
}

export interface CommunityDiscoveryResponse {
  success: boolean;
  platform: string;
  keywords: string[];
  communities: DiscoveredCommunity[];
  count: number;
  error?: string;
  message?: string;
}

export const radarApi = {
  /**
   * Search a specific platform with custom keywords
   */
  searchPlatform: async (request: PlatformSearchRequest): Promise<{
    success: boolean;
    message: string;
    platform: string;
    keywords: string[];
  }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/radar/search`, request, growthConfig());
    return res.data;
  },

  /**
   * Check browser context availability for platforms
   */
  getContextStatus: async (platform?: string): Promise<ContextStatusResponse> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/radar/context-status`,
      growthConfig(platform ? { platform } : undefined)
    );
    return res.data;
  },

  /**
   * Discover communities using browser agent
   * Alternative to Map-of-Reddit, works for any platform
   */
  discoverCommunities: async (request: CommunityDiscoveryRequest): Promise<CommunityDiscoveryResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/radar/discover-communities`, request, growthConfig());
    return res.data;
  },
};

// =============================================================================
// WORKER API - Task queue management for Growth Engine
// =============================================================================

export interface WorkerStatus {
  orchestrator?: string;
  running: boolean;
  heartbeat: string | null;
  last_error: string | null;
  tasks_processed: number;
  tasks_failed: number;
  max_parallel?: number;
  lease_batch_size?: number;
  lease_duration_seconds?: number;
}

export interface QueueStats {
  by_status: Record<string, number>;
  pending_by_type: Record<string, number>;
  total_pending: number;
  total_running: number;
}

export interface WorkerStatusResponse {
  success: boolean;
  worker: WorkerStatus;
  queue: QueueStats;
}

export interface GrowthWorkerTask {
  id: string;
  task_type: string;
  status: string;
  platform?: string;
  prompt_name?: string;
  keyword?: string;
  subreddit?: string;
  group_name?: string;
  topic_id?: string;
  lead_id?: string;
  attempt_count: number;
  max_attempts: number;
  last_error?: string;
  signals_captured?: number;
  created_at?: string;
  started_at?: string;
  completed_at?: string;
  leased_by?: string;
}

export interface TaskListResponse {
  success: boolean;
  count: number;
  tasks: GrowthWorkerTask[];
}

export interface GrowthOpsWorkerSection {
  running: boolean;
  last_tick?: string | null;
  last_error?: string | null;
  queued: number;
  active: number;
  completed_24h: number;
  failed_24h: number;
  active_task?: Record<string, any> | null;
  milestones?: Record<string, any> | null;
}

export interface GrowthOpsRecentActivityItem {
  id: string;
  source_worker: 'radar' | 'experiment' | 'monitor' | string;
  entity_type: 'signal' | 'lead' | 'experiment' | 'monitor_event' | string;
  entity_id?: string | null;
  stage?: string | null;
  status: string;
  title: string;
  timestamp?: string | null;
  metadata?: Record<string, any>;
}

export interface GrowthOpsStatusResponse {
  success: boolean;
  pipeline_counts: Record<'signals' | 'qualified' | 'contacted' | 'engaged' | 'demo' | 'converted' | 'lost', number>;
  workers: Record<'radar' | 'experiment' | 'monitor', GrowthOpsWorkerSection>;
  recent_activity: GrowthOpsRecentActivityItem[];
}

export interface GrowthOpsWorkerTask {
  id: string;
  task_type: string;
  status: string;
  platform?: string | null;
  topic_id?: string | null;
  lead_id?: string | null;
  signal_id?: string | null;
  experiment_id?: string | null;
  attempt_count?: number;
  max_attempts?: number;
  last_error?: string | null;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  updated_at?: string | null;
}

export interface GrowthOpsWorkerTasksResponse {
  success: boolean;
  worker: 'radar' | 'experiment' | 'monitor' | string;
  count: number;
  tasks: GrowthOpsWorkerTask[];
}

export interface GrowthWorkerActivityResponse {
  success: boolean;
  has_activity: boolean;
  tasks_pending: number;
  tasks_running: number;
  currently_executing: boolean;
  queued_tasks: Record<string, number>;
  last_tick?: string | null;
  last_error?: string | null;
  worker: WorkerStatusResponse['worker'];
  queue: WorkerStatusResponse['queue'];
}

export interface ContentChainGenerateRequest {
  topic: string;
  angle?: string;
  audience?: string;
  anchor?: string;
  platforms?: string[];
  sourceTitle?: string;
  sourceUrl?: string;
  sourceMaterial?: string;
  additionalContext?: string;
  artifactName?: string;
  simulate?: boolean;
}

export interface ContentChainQueueResponse {
  success: boolean;
  message: string;
  task_id?: string;
  task_ids?: string[];
  topic?: string;
  platforms?: string[];
  platform_count?: number;
  skill_id?: string;
}

export interface GrowthResearchRequest {
  query?: string;
  companies?: string[];
  targetUrls?: string[];
  icpContext?: string;
  maxResults?: number;
  artifactName?: string;
  useBrowser?: boolean;
  browserEnrichmentLimit?: number;
  browserTimeoutSeconds?: number;
}

export interface GrowthResearchQueueResponse {
  success: boolean;
  message: string;
  task_id?: string;
  task_ids?: string[];
  query?: string;
  companies?: string[];
  target_urls?: string[];
  max_results?: number;
  skill_id?: string;
}

export const workerApi = {
  /**
   * Get the status of the growth worker and task queue
   */
  getStatus: async (options?: { businessProfileId?: string }): Promise<WorkerStatusResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/worker/status`, {
      params: withGrowthBusinessProfile(undefined, options?.businessProfileId),
    });
    return res.data;
  },

  getActivity: async (options?: { businessProfileId?: string }): Promise<GrowthWorkerActivityResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/worker/activity`, {
      params: withGrowthBusinessProfile(undefined, options?.businessProfileId),
    });
    return res.data;
  },

  /**
   * Start the growth worker if not already running
   */
  start: async (): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/worker/start`, null, growthConfig());
    return res.data;
  },

  /**
   * Stop the growth worker gracefully
   */
  stop: async (): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/worker/stop`, null, growthConfig());
    return res.data;
  },

  /**
   * List growth worker tasks with optional filtering
   */
  listTasks: async (params?: {
    status?: string;
    task_type?: string;
    limit?: number;
    offset?: number;
  }): Promise<TaskListResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/worker/tasks`, growthConfig(params));
    return res.data;
  },

  /**
   * Retry a failed task
   */
  retryTask: async (taskId: string): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/worker/tasks/${taskId}/retry`, null, growthConfig());
    return res.data;
  },

  /**
   * Cancel a pending task
   */
  cancelTask: async (taskId: string, force: boolean = false): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.delete(`${GROWTH_BASE}/worker/tasks/${taskId}`, growthConfig({ force }));
    return res.data;
  },

  /**
   * Cancel all pending and running tasks
   */
  cancelAllTasks: async (): Promise<{ success: boolean; message: string; cancelled_count: number }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/worker/tasks/cancel-all`, null, growthConfig());
    return res.data;
  },
};

export const growthOpsApi = {
  getOpsStatus: async (options?: { businessProfileId?: string }): Promise<GrowthOpsStatusResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/ops/status`, {
      params: withGrowthBusinessProfile(undefined, options?.businessProfileId),
    });
    return res.data;
  },

  getStatus: async (options?: { businessProfileId?: string }): Promise<GrowthOpsStatusResponse> => {
    return growthOpsApi.getOpsStatus(options);
  },

  runRadar: async (payload: { topic_ids?: string[]; platforms?: string[]; business_profile_id: string }): Promise<{ success: boolean; message: string }> => {
    const response = await capabilitiesApi.execute({
      key: 'run_choreo_growth_radar',
      scope: {
        businessProfileId: payload.business_profile_id,
        opsDomain: 'growth_ops',
        mode: 'govern',
        modeContext: 'workspace',
      },
      args: {
        topicIds: payload.topic_ids,
        platforms: payload.platforms,
      },
      confirmed: true,
    });
    return (response.result.data?.result || { success: false, message: 'Failed to queue radar run' }) as {
      success: boolean;
      message: string;
    };
  },

  getWorkerTasks: async (params: {
    worker: 'signal' | 'radar' | 'research' | 'experiment' | 'monitor';
    status?: string;
    limit?: number;
  }): Promise<GrowthOpsWorkerTasksResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/ops/worker-tasks`, growthConfig(params));
    return res.data;
  },
};

export const contentChainApi = {
  generate: async (
    data: ContentChainGenerateRequest,
    options?: { businessProfileId?: string }
  ): Promise<ContentChainQueueResponse> => {
    const scopedBusinessProfileId = resolveGrowthBusinessProfileId(options?.businessProfileId);
    const args = {
      topic: data.topic,
      angle: data.angle,
      audience: data.audience,
      anchor: data.anchor,
      platforms: data.platforms,
      sourceTitle: data.sourceTitle,
      sourceUrl: data.sourceUrl,
      sourceMaterial: data.sourceMaterial,
      additionalContext: data.additionalContext,
      artifactName: data.artifactName,
      simulate: data.simulate ?? true,
    };
    if (scopedBusinessProfileId) {
      const response = await capabilitiesApi.execute({
        key: 'run_choreo_growth_content_chain',
        scope: growthCapabilityScope(scopedBusinessProfileId),
        args,
        confirmed: true,
      });
      return (response.result.data?.result || { success: false, message: 'Failed to queue content chain' }) as ContentChainQueueResponse;
    }
    const res = await apiClient.post(`${GROWTH_BASE}/content-chain/generate`, {
      topic: data.topic,
      angle: data.angle,
      audience: data.audience,
      anchor: data.anchor,
      platforms: data.platforms,
      source_title: data.sourceTitle,
      source_url: data.sourceUrl,
      source_material: data.sourceMaterial,
      additional_context: data.additionalContext,
      artifact_name: data.artifactName,
      simulate: data.simulate ?? true,
    }, growthConfig());
    return res.data;
  },
};

export const growthResearchApi = {
  run: async (
    data: GrowthResearchRequest,
    options?: { businessProfileId?: string }
  ): Promise<GrowthResearchQueueResponse> => {
    const scopedBusinessProfileId = resolveGrowthBusinessProfileId(options?.businessProfileId);
    const args = {
      query: data.query,
      companies: data.companies,
      targetUrls: data.targetUrls,
      icpContext: data.icpContext,
      maxResults: data.maxResults ?? 50,
      artifactName: data.artifactName,
      useBrowser: data.useBrowser ?? true,
      browserEnrichmentLimit: data.browserEnrichmentLimit ?? 5,
      browserTimeoutSeconds: data.browserTimeoutSeconds ?? 90,
    };
    if (scopedBusinessProfileId) {
      const response = await capabilitiesApi.execute({
        key: 'run_choreo_growth_research',
        scope: growthCapabilityScope(scopedBusinessProfileId),
        args,
        confirmed: true,
      });
      return (response.result.data?.result || { success: false, message: 'Failed to queue Research' }) as GrowthResearchQueueResponse;
    }
    const res = await apiClient.post(`${GROWTH_BASE}/research/generate`, {
      query: data.query,
      companies: data.companies,
      target_urls: data.targetUrls,
      icp_context: data.icpContext,
      max_results: data.maxResults ?? 50,
      artifact_name: data.artifactName,
      use_browser: data.useBrowser ?? true,
      browser_enrichment_limit: data.browserEnrichmentLimit ?? 5,
      browser_timeout_seconds: data.browserTimeoutSeconds ?? 90,
    }, growthConfig());
    return res.data;
  },
};

// =============================================================================
// SIGNALS API
// =============================================================================

export interface SignalAutoConvertResponse {
  success: boolean;
  message?: string;
  signal_id: string;
  lead_id?: string;
  enrichment_source?: string;
  icp_score?: number;
  icp_id?: string;
  error?: string;
}

export interface BatchConvertResponse {
  success: boolean;
  message?: string;
  converted: number;
  failed: number;
  results?: SignalAutoConvertResponse[];
  errors?: SignalAutoConvertResponse[];
}

export interface SignalFetchContentResponse {
  success: boolean;
  signal_id: string;
  content?: string;
  author?: string;
  fetched_data?: {
    content?: string;
    author?: string;
    subreddit?: string;
    score?: number;
    num_comments?: number;
    top_comments?: Array<{
      author: string;
      text: string;
      score?: number;
    }>;
  };
}

export const signalsApi = {
  list: async (params?: {
    project_id?: string;
    topic_id?: string;
    source?: SignalSource;
    stage?: string;
    dismissed?: boolean;
    business_profile_id?: string;
    limit?: number;
    offset?: number;
  }): Promise<DemandSignal[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/signals`, {
      params: withGrowthBusinessProfile(params, params?.business_profile_id),
    });
    return res.data;
  },

  get: async (id: string): Promise<DemandSignal> => {
    const res = await apiClient.get(`${GROWTH_BASE}/signals/${id}`, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await capabilitiesApi.execute({
      key: 'delete_growth_signal',
      scope: growthCapabilityScope(),
      args: { signalId: id },
      confirmed: true,
    });
  },

  deleteAll: async (): Promise<{ success: boolean; deleted_count: number }> => {
    const res = await apiClient.delete(`${GROWTH_BASE}/signals`, growthConfig());
    return res.data;
  },

  create: async (data: SignalCreate): Promise<DemandSignal> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: SignalUpdate): Promise<DemandSignal> => {
    const response = await capabilitiesApi.execute({
      key: 'update_growth_signal',
      scope: growthCapabilityScope(),
      args: {
        signalId: id,
        signal: data,
      },
      confirmed: true,
    });
    return response.result.data?.signal as DemandSignal;
  },

  qualify: async (id: string, leadData?: Partial<LeadCreate>): Promise<GrowthLead> => {
    const response = await capabilitiesApi.execute({
      key: 'qualify_growth_signal',
      scope: growthCapabilityScope(),
      args: {
        signalId: id,
        lead: leadData || {},
      },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  },

  dismiss: async (id: string, reason?: string): Promise<void> => {
    await capabilitiesApi.execute({
      key: 'dismiss_growth_signal',
      scope: growthCapabilityScope(),
      args: { signalId: id, reason },
      confirmed: true,
    });
  },

  unqualify: async (id: string): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/${id}/unqualify`, null, growthConfig());
    return res.data;
  },

  /**
   * Auto-convert a signal to an enriched lead.
   * Extracts author info, searches LinkedIn, creates lead with ICP scoring.
   */
  autoConvert: async (id: string, useBrowser = true): Promise<SignalAutoConvertResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/${id}/auto-convert`, null, {
      params: withGrowthBusinessProfile({ use_browser: useBrowser }),
    });
    return res.data;
  },

  /**
   * Batch convert high-intent signals to leads.
   */
  batchConvert: async (minUrgencyScore = 0.7, limit = 10): Promise<BatchConvertResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/batch-convert`, null, {
      params: withGrowthBusinessProfile({ min_urgency_score: minUrgencyScore, limit }),
    });
    return res.data;
  },

  /**
   * Fetch full content for a signal on-demand.
   * Uses the browser agent to navigate to the source URL and extract content.
   * This can take 30-90 seconds as it requires browser automation.
   */
  fetchContent: async (id: string): Promise<SignalFetchContentResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/${id}/fetch-content`, null, {
      params: withGrowthBusinessProfile(),
      timeout: 120000, // 2 minute timeout for browser automation
    });
    return res.data;
  },
};

// =============================================================================
// ICP API
// =============================================================================

export interface ICPGenerateRequest {
  description: string;
  product_context?: string;
  industry_focus?: string;
}

export const icpsApi = {
  list: async (activeOnly = true): Promise<GrowthICP[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/icps`, growthConfig({ active_only: activeOnly }));
    return res.data;
  },

  get: async (id: string): Promise<GrowthICP> => {
    const res = await apiClient.get(`${GROWTH_BASE}/icps/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: ICPCreate): Promise<GrowthICP> => {
    const res = await apiClient.post(`${GROWTH_BASE}/icps`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: ICPUpdate): Promise<GrowthICP> => {
    const res = await apiClient.put(`${GROWTH_BASE}/icps/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/icps/${id}`, growthConfig());
  },

  /**
   * Generate an ICP using AI based on a description.
   * The AI will suggest industries, company sizes, titles, regions, and pain points.
   */
  generate: async (data: ICPGenerateRequest): Promise<GrowthICP> => {
    const res = await apiClient.post(`${GROWTH_BASE}/icps/generate`, data, growthConfig());
    return res.data;
  },
};

// =============================================================================
// LEADS API
// =============================================================================

export const leadsApi = {
  list: async (params?: {
    stage?: PipelineStage;
    icp_id?: string;
    assigned_to?: string;
    business_profile_id?: string;
    limit?: number;
    offset?: number;
  }): Promise<GrowthLead[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/leads`, {
      params: withGrowthBusinessProfile(params, params?.business_profile_id),
    });
    return res.data;
  },

  get: async (id: string): Promise<GrowthLead> => {
    const res = await apiClient.get(`${GROWTH_BASE}/leads/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: LeadCreate): Promise<GrowthLead> => {
    const res = await apiClient.post(`${GROWTH_BASE}/leads`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: LeadUpdate): Promise<GrowthLead> => {
    const response = await capabilitiesApi.execute({
      key: 'update_growth_lead',
      scope: growthCapabilityScope(),
      args: {
        leadId: id,
        lead: data,
      },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  },

  delete: async (id: string): Promise<void> => {
    await capabilitiesApi.execute({
      key: 'delete_growth_lead',
      scope: growthCapabilityScope(),
      args: { leadId: id },
      confirmed: true,
    });
  },

  updateStage: async (id: string, data: LeadStageUpdate): Promise<GrowthLead> => {
    const response = await capabilitiesApi.execute({
      key: 'update_growth_lead_stage',
      scope: growthCapabilityScope(),
      args: {
        leadId: id,
        stage: data.stage,
        notes: data.reason,
      },
      confirmed: true,
    });
    return response.result.data?.lead as GrowthLead;
  },

  assign: async (id: string, data: LeadAssignUpdate): Promise<GrowthLead> => {
    const res = await apiClient.post(`${GROWTH_BASE}/leads/${id}/assign`, data, growthConfig());
    return res.data;
  },

  enrich: async (id: string): Promise<{ success: boolean; message: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/leads/${id}/enrich`, null, growthConfig());
    return res.data;
  },

  unqualify: async (id: string): Promise<{ success: boolean; message: string }> => {
    const response = await capabilitiesApi.execute({
      key: 'unqualify_growth_lead',
      scope: growthCapabilityScope(),
      args: { leadId: id },
      confirmed: true,
    });
    return (response.result.data?.result || { success: true }) as { success: boolean; message: string };
  },

  bulkUpload: async (
    file: File,
    options?: { icp_id?: string; default_stage?: string },
  ): Promise<{ created: number; skipped: number; duplicates: number; errors: Array<{ row?: number; error: string }> }> => {
    const formData = new FormData();
    formData.append('file', file);
    if (options?.icp_id) formData.append('icp_id', options.icp_id);
    if (options?.default_stage) formData.append('stage', options.default_stage);
    const res = await apiClient.post(`${GROWTH_BASE}/leads/bulk-upload`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return res.data;
  },

  downloadTemplate: async (): Promise<void> => {
    const res = await apiClient.get(`${GROWTH_BASE}/leads/bulk-upload/template`, {
      responseType: 'blob',
    });
    const url = window.URL.createObjectURL(new Blob([res.data]));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'lead_upload_template.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },
};

// =============================================================================
// PLAYBOOKS API
// =============================================================================

export interface PlaybookGenerateRequest {
  icp_id: string;
  name?: string;
  competitors?: string[];
  sections?: ('value_props' | 'objection_handlers' | 'discovery_questions' | 'competitive_positioning')[];
  context?: string;  // Additional context from prompt template or user input
  prompt_template_key?: string;  // Key of the prompt template to use
}

export interface PlaybookRegenerateSectionResponse {
  success: boolean;
  section: string;
  playbook_id: string;
  message: string;
}

export const playbooksApi = {
  list: async (icpId?: string): Promise<GrowthPlaybook[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/playbooks`,
      growthConfig(icpId ? { icp_id: icpId } : undefined)
    );
    return res.data;
  },

  get: async (id: string): Promise<GrowthPlaybook> => {
    const res = await apiClient.get(`${GROWTH_BASE}/playbooks/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: PlaybookCreate): Promise<GrowthPlaybook> => {
    const res = await apiClient.post(`${GROWTH_BASE}/playbooks`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: PlaybookUpdate): Promise<GrowthPlaybook> => {
    const res = await apiClient.put(`${GROWTH_BASE}/playbooks/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/playbooks/${id}`, growthConfig());
  },

  /**
   * Generate a playbook using LLM (HybrIE Kimi K2).
   * Creates value props, objection handlers, discovery questions, and competitive positioning.
   */
  generate: async (data: PlaybookGenerateRequest): Promise<GrowthPlaybook> => {
    const res = await apiClient.post(`${GROWTH_BASE}/playbooks/generate`, data, growthConfig());
    return res.data;
  },

  /**
   * Regenerate a specific section of a playbook using LLM.
   */
  regenerateSection: async (
    id: string,
    section: 'value_props' | 'objection_handlers' | 'discovery_questions' | 'competitive_positioning'
  ): Promise<PlaybookRegenerateSectionResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/playbooks/${id}/regenerate-section`, null, {
      params: withGrowthBusinessProfile({ section }),
    });
    return res.data;
  },
};

// =============================================================================
// ARTIFACTS API
// =============================================================================

export const artifactsApi = {
  list: async (params?: {
    playbook_id?: string;
    icp_id?: string;
    lead_id?: string;
    artifact_type?: ArtifactType;
    status?: ArtifactStatus;
    limit?: number;
    offset?: number;
  }): Promise<GrowthArtifact[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/artifacts`, growthConfig(params));
    return res.data;
  },

  /**
   * List artifacts for a specific lead
   */
  listForLead: async (leadId: string): Promise<GrowthArtifact[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/artifacts`, growthConfig({ lead_id: leadId }));
    return res.data;
  },

  get: async (id: string): Promise<GrowthArtifact> => {
    const res = await apiClient.get(`${GROWTH_BASE}/artifacts/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: ArtifactCreate): Promise<GrowthArtifact> => {
    const res = await apiClient.post(`${GROWTH_BASE}/artifacts`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: ArtifactUpdate): Promise<GrowthArtifact> => {
    const res = await apiClient.put(`${GROWTH_BASE}/artifacts/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/artifacts/${id}`, growthConfig());
  },

  generate: async (data: ArtifactGenerateRequest): Promise<GrowthArtifact> => {
    const res = await apiClient.post(`${GROWTH_BASE}/artifacts/generate`, data, growthConfig());
    return res.data;
  },

  publish: async (id: string): Promise<{ success: boolean; notion_page_id?: string }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/artifacts/${id}/publish`, null, growthConfig());
    return res.data;
  },
};

// =============================================================================
// PIPELINE API
// =============================================================================

export const pipelineApi = {
  getKanban: async (): Promise<PipelineView> => {
    const res = await apiClient.get(`${GROWTH_BASE}/pipeline`, growthConfig());
    return res.data;
  },

  getStats: async (): Promise<PipelineStats> => {
    const res = await apiClient.get(`${GROWTH_BASE}/pipeline/stats`, growthConfig());
    return res.data;
  },

  bulkMove: async (data: BulkMoveRequest): Promise<{ success: boolean; moved: number }> => {
    const params = new URLSearchParams();
    data.lead_ids.forEach((id) => params.append('lead_ids', id));
    params.set('target_stage', data.target_stage);
    const businessProfileId = resolveGrowthBusinessProfileId();
    if (businessProfileId) {
      params.set('business_profile_id', businessProfileId);
    }
    const res = await apiClient.post(`${GROWTH_BASE}/pipeline/bulk-move?${params.toString()}`);
    return res.data;
  },
};

// =============================================================================
// METRICS API
// =============================================================================

export const metricsApi = {
  list: async (days = 7): Promise<GrowthMetric[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/metrics`, growthConfig({ days }));
    return res.data;
  },

  getCurrent: async (): Promise<GrowthMetric> => {
    const res = await apiClient.get(`${GROWTH_BASE}/metrics/current`, growthConfig());
    return res.data;
  },

  getTrends: async (): Promise<MetricTrends> => {
    const res = await apiClient.get(`${GROWTH_BASE}/metrics/trends`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// BOTTLENECKS & RECOMMENDATIONS API
// =============================================================================

export const bottlenecksApi = {
  list: async (includeResolved = false): Promise<GrowthBottleneck[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/bottlenecks`,
      growthConfig({ include_resolved: includeResolved })
    );
    return res.data;
  },

  resolve: async (id: string): Promise<void> => {
    await apiClient.post(`${GROWTH_BASE}/bottlenecks/${id}/resolve`, null, growthConfig());
  },
};

export const recommendationsApi = {
  list: async (): Promise<GrowthRecommendation[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/recommendations`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// PERSONAS API
// =============================================================================

export const personasApi = {
  list: async (includeDefaults = true): Promise<GrowthPersona[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/personas`,
      growthConfig({ include_defaults: includeDefaults })
    );
    return res.data;
  },

  get: async (id: string): Promise<GrowthPersona> => {
    const res = await apiClient.get(`${GROWTH_BASE}/personas/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: PersonaCreate): Promise<GrowthPersona> => {
    const res = await apiClient.post(`${GROWTH_BASE}/personas`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: PersonaUpdate): Promise<GrowthPersona> => {
    const res = await apiClient.put(`${GROWTH_BASE}/personas/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/personas/${id}`, growthConfig());
  },

  getDefaults: async (): Promise<GrowthPersona[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/personas/defaults`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// EXPERIMENTS API
// =============================================================================

export const experimentsApi = {
  list: async (status?: ExperimentStatus): Promise<GrowthExperiment[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/experiments`,
      growthConfig(status ? { status } : undefined)
    );
    return res.data;
  },

  get: async (id: string): Promise<GrowthExperiment> => {
    const res = await apiClient.get(`${GROWTH_BASE}/experiments/${id}`, growthConfig());
    return res.data;
  },

  create: async (data: ExperimentCreate): Promise<GrowthExperiment> => {
    const res = await apiClient.post(`${GROWTH_BASE}/experiments`, data, growthConfig());
    return res.data;
  },

  update: async (id: string, data: ExperimentUpdate): Promise<GrowthExperiment> => {
    const res = await apiClient.put(`${GROWTH_BASE}/experiments/${id}`, data, growthConfig());
    return res.data;
  },

  delete: async (id: string): Promise<void> => {
    await apiClient.delete(`${GROWTH_BASE}/experiments/${id}`, growthConfig());
  },

  run: async (
    id: string,
    options?: { businessProfileId?: string }
  ): Promise<{ success: boolean; message: string }> => {
    const scopedBusinessProfileId = resolveGrowthBusinessProfileId(options?.businessProfileId);
    if (scopedBusinessProfileId) {
      const response = await capabilitiesApi.execute({
        key: 'run_choreo_growth_experiment',
        scope: {
          businessProfileId: scopedBusinessProfileId,
          opsDomain: 'growth_ops',
          mode: 'govern',
          modeContext: 'workspace',
        },
        args: {
          experimentId: id,
        },
        confirmed: true,
      });
      return (response.result.data?.result || { success: false, message: 'Failed to queue experiment run' }) as {
        success: boolean;
        message: string;
      };
    }
    const res = await apiClient.post(`${GROWTH_BASE}/experiments/${id}/run`, null, {
      params: withGrowthBusinessProfile(undefined, options?.businessProfileId),
    });
    return res.data;
  },

  getResults: async (id: string): Promise<{
    status: ExperimentStatus;
    progress?: number;
    results?: ExperimentResults;
    raw_results?: Record<string, any>;
    error_message?: string;
    started_at?: string;
    completed_at?: string;
  }> => {
    const res = await apiClient.get(`${GROWTH_BASE}/experiments/${id}/results`, growthConfig());
    return res.data;
  },
  generateSociety: async (data: {
    name: string;
    description?: string;
    hypothesis?: string;
    artifact_ids?: string[];
    persona_ids?: string[];
    platforms?: SocialPlatform[];
    regions?: NetworkRegion[];
  }): Promise<{ persona_distribution: Record<string, number>; platform_weights: Record<string, number>; society_node_count?: number }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/experiments/generate-society`, data, growthConfig());
    return res.data;
  },
};

// =============================================================================
// NOTION API
// =============================================================================

export const notionApi = {
  setup: async (data: NotionSetupRequest): Promise<NotionConfig> => {
    const res = await apiClient.post(`${GROWTH_BASE}/notion/setup`, data, growthConfig());
    return res.data;
  },

  getStatus: async (): Promise<NotionStatus> => {
    const res = await apiClient.get(`${GROWTH_BASE}/notion/status`, growthConfig());
    return res.data;
  },

  sync: async (options?: {
    sync_leads?: boolean;
    sync_artifacts?: boolean;
    sync_playbooks?: boolean;
  }): Promise<NotionSyncResult> => {
    const res = await apiClient.post(`${GROWTH_BASE}/notion/sync`, options || {}, growthConfig());
    return res.data;
  },
};

// =============================================================================
// SUBREDDIT DISCOVERY API (Map of Reddit Integration)
// =============================================================================

export interface SubredditResult {
  name: string;
  score: number;
  connection_count: number;
  via?: string[];  // For discover - shows which seeds led here
  total_weight?: number;  // For popular
}

export interface SubredditDiscoverResponse {
  success: boolean;
  seeds: string[];
  count: number;
  subreddits: SubredditResult[];
}

export interface SubredditSuggestResponse {
  success: boolean;
  keywords: string[];
  existing: string[];
  count: number;
  subreddits: SubredditResult[];
}

export interface SubredditSearchResponse {
  success: boolean;
  query: string;
  count: number;
  subreddits: SubredditResult[];
}

export interface GraphStatusResponse {
  success: boolean;
  loaded: boolean;
  node_count?: number;
  source?: string;
  error?: string;
}

// =============================================================================
// BROWSER SERVICE API
// =============================================================================

export interface BrowserServiceStatus {
  success: boolean;
  configured: boolean;
  running?: boolean;
  browser_url: string | null;
  novnc_url: string | null;
  message: string;
}

export const browserServiceApi = {
  /**
   * Check if the growth browser service is running and reachable.
   */
  getStatus: async (): Promise<BrowserServiceStatus> => {
    const res = await apiClient.get(`${GROWTH_BASE}/browser-service/status`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// SUBREDDIT DISCOVERY API (Map of Reddit Integration)
// =============================================================================

// =============================================================================
// MAP OF LINKEDIN API (LinkedIn Community Discovery)
// =============================================================================

export interface LinkedInDiscoveryRequest {
  keywords: string[];
  seed_companies?: string[];
  seed_groups?: string[];
  industry_filter?: string;
  max_results?: number;
}

export interface LinkedInCommunity {
  name: string;
  type: 'group' | 'company' | 'influencer' | 'hashtag';
  url?: string;
  description?: string;
  member_count?: number;
  follower_count?: number;
  relevance_score?: number;
  industry?: string;
}

export interface LinkedInDiscoveryResponse {
  success: boolean;
  keywords: string[];
  communities: LinkedInCommunity[];
  count: number;
  breakdown?: {
    groups: number;
    companies: number;
    influencers: number;
    hashtags: number;
  };
  error?: string;
  message?: string;
}

export interface LinkedInGraphStatus {
  success: boolean;
  platform: string;
  discovery_method: string;
  has_auth: boolean;
  cookie_count: number;
  status: 'ready' | 'needs_auth';
  message: string;
  capabilities: string[];
}

export const linkedinApi = {
  /**
   * Discover LinkedIn communities, groups, companies, and influencers.
   * Map of LinkedIn - similar to Map of Reddit but uses browser agent.
   */
  discoverCommunities: async (request: LinkedInDiscoveryRequest): Promise<LinkedInDiscoveryResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/radar/linkedin-discover`, request, growthConfig());
    return res.data;
  },

  /**
   * Check if LinkedIn discovery is ready (browser auth status).
   */
  getGraphStatus: async (): Promise<LinkedInGraphStatus> => {
    const res = await apiClient.get(`${GROWTH_BASE}/radar/linkedin-graph-status`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// SUBREDDIT DISCOVERY API (Map of Reddit Integration)
// =============================================================================

export const subredditsApi = {
  /**
   * Discover related subreddits from seed subreddits using the Map of Reddit graph.
   * Uses data from ~115K subreddits with relationships based on user overlap.
   */
  discover: async (params: {
    seeds: string[];
    depth?: number;
    min_weight?: number;
    max_results?: number;
  }): Promise<SubredditDiscoverResponse> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/subreddits/discover`,
      growthConfig({
        seeds: params.seeds.join(','),
        depth: params.depth ?? 2,
        min_weight: params.min_weight ?? 10.0,
        max_results: params.max_results ?? 30,
      })
    );
    return res.data;
  },

  /**
   * Discover related subreddits (POST version with request body).
   */
  discoverPost: async (params: {
    seed_subreddits: string[];
    depth?: number;
    min_weight?: number;
    max_results?: number;
  }): Promise<SubredditDiscoverResponse> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/subreddits/discover`,
      {
        seed_subreddits: params.seed_subreddits,
        depth: params.depth ?? 2,
        min_weight: params.min_weight ?? 10.0,
        max_results: params.max_results ?? 30,
      },
      growthConfig()
    );
    return res.data;
  },

  /**
   * Suggest subreddits for a topic based on keywords and existing selections.
   * Combines keyword search with graph traversal for intelligent suggestions.
   */
  suggest: async (params: {
    keywords: string[];
    existing_subreddits?: string[];
    max_results?: number;
  }): Promise<SubredditSuggestResponse> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/subreddits/suggest`,
      {
        keywords: params.keywords,
        existing_subreddits: params.existing_subreddits ?? [],
        max_results: params.max_results ?? 20,
      },
      growthConfig()
    );
    return res.data;
  },

  /**
   * Search subreddits by name (partial match).
   */
  search: async (query: string, maxResults = 20): Promise<SubredditSearchResponse> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/subreddits/search`,
      growthConfig({ q: query, max_results: maxResults })
    );
    return res.data;
  },

  /**
   * Get the most connected (popular) subreddits in the graph.
   */
  getPopular: async (maxResults = 50): Promise<{
    success: boolean;
    count: number;
    total_subreddits: number;
    subreddits: SubredditResult[];
  }> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/subreddits/popular`,
      growthConfig({ max_results: maxResults })
    );
    return res.data;
  },

  /**
   * Get the status of the Reddit graph (loaded, node count, etc.)
   */
  getGraphStatus: async (): Promise<GraphStatusResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/subreddits/graph-status`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// AGENT ACTIONS API (Human-in-the-Loop Workflow)
// =============================================================================

export type ActionType =
  | 'send_email'
  | 'send_linkedin_message'
  | 'send_twitter_dm'
  | 'schedule_call'
  | 'post_linkedin'
  | 'post_twitter'
  | 'post_reddit'
  | 'reply_to_thread'
  | 'update_lead_stage'
  | 'assign_lead'
  | 'create_lead'
  | 'enrich_lead'
  | 'qualify_signal'
  | 'dismiss_signal'
  | 'generate_artifact'
  | 'update_playbook';

export type ActionStatus = 'pending' | 'approved' | 'rejected' | 'executed' | 'failed' | 'expired';
export type ActionPriority = 'low' | 'medium' | 'high' | 'urgent';

export interface AgentAction {
  id: string;
  action_type: ActionType;
  title: string;
  description?: string;
  target_type?: 'lead' | 'signal' | 'playbook' | 'artifact';
  target_id?: string;
  payload: Record<string, unknown>;
  reasoning?: string;
  confidence: number;
  context: Record<string, unknown>;
  status: ActionStatus;
  reviewed_by?: string;
  reviewed_at?: string;
  review_notes?: string;
  executed_at?: string;
  execution_result?: Record<string, unknown>;
  error_message?: string;
  priority: ActionPriority;
  expires_at?: string;
  batch_id?: string;
  sequence: number;
  created_at: string;
  updated_at: string;
}

export interface ActionBatch {
  id: string;
  name: string;
  description?: string;
  action_count: number;
  pending_count: number;
  approved_count: number;
  rejected_count: number;
  status: 'pending' | 'partial' | 'approved' | 'rejected' | 'executed';
  reviewed_by?: string;
  reviewed_at?: string;
  created_at: string;
  updated_at: string;
  actions?: AgentAction[];
}

export interface SuggestedAction {
  action_type: ActionType;
  title: string;
  description: string;
  payload: Record<string, unknown>;
  reasoning: string;
  confidence: number;
  priority: ActionPriority;
}

export interface AgentActionsListResponse {
  actions: AgentAction[];
  total: number;
  pending_count: number;
}

export interface ApproveActionResponse {
  success: boolean;
  action_id: string;
  status: ActionStatus;
  message: string;
}

export interface RejectActionResponse {
  success: boolean;
  action_id: string;
  status: ActionStatus;
  message: string;
}

export interface ExecuteActionsResponse {
  success: boolean;
  executed: number;
  failed: number;
  results: Array<{
    action_id: string;
    success: boolean;
    error?: string;
  }>;
}

export interface SuggestActionsResponse {
  success: boolean;
  signal_id: string;
  suggestions: SuggestedAction[];
  count: number;
}

export interface CreateProposedActionsResponse {
  success: boolean;
  signal_id: string;
  actions_created: number;
  action_ids: string[];
}

export const agentActionsApi = {
  /**
   * List agent actions (pending by default).
   */
  list: async (params?: {
    status?: ActionStatus;
    action_type?: ActionType;
    priority?: ActionPriority;
    target_type?: string;
    limit?: number;
    offset?: number;
  }): Promise<AgentActionsListResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/agent-actions`, growthConfig(params));
    return res.data;
  },

  /**
   * Get a single agent action by ID.
   */
  get: async (id: string): Promise<AgentAction> => {
    const res = await apiClient.get(`${GROWTH_BASE}/agent-actions/${id}`, growthConfig());
    return res.data;
  },

  /**
   * Approve an agent action.
   */
  approve: async (id: string, notes?: string): Promise<ApproveActionResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/agent-actions/${id}/approve`, { notes }, growthConfig());
    return res.data;
  },

  /**
   * Reject an agent action.
   */
  reject: async (id: string, reason?: string): Promise<RejectActionResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/agent-actions/${id}/reject`, { reason }, growthConfig());
    return res.data;
  },

  /**
   * Execute all approved actions.
   */
  executeApproved: async (): Promise<ExecuteActionsResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/agent-actions/execute-approved`, null, growthConfig());
    return res.data;
  },

  /**
   * Get AI-suggested actions for a signal.
   */
  suggestForSignal: async (signalId: string): Promise<SuggestActionsResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/${signalId}/suggest-actions`, null, growthConfig());
    return res.data;
  },

  /**
   * Create proposed actions from AI suggestions for a signal.
   */
  createProposedForSignal: async (signalId: string): Promise<CreateProposedActionsResponse> => {
    const res = await apiClient.post(`${GROWTH_BASE}/signals/${signalId}/create-proposed-actions`, null, growthConfig());
    return res.data;
  },

  /**
   * Batch approve multiple actions.
   */
  batchApprove: async (actionIds: string[], notes?: string): Promise<{
    success: boolean;
    approved: number;
    failed: number;
  }> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/agent-actions/batch-approve`,
      {
        action_ids: actionIds,
        notes,
      },
      growthConfig()
    );
    return res.data;
  },

  /**
   * Batch reject multiple actions.
   */
  batchReject: async (actionIds: string[], reason?: string): Promise<{
    success: boolean;
    rejected: number;
    failed: number;
  }> => {
    const res = await apiClient.post(
      `${GROWTH_BASE}/agent-actions/batch-reject`,
      {
        action_ids: actionIds,
        reason,
      },
      growthConfig()
    );
    return res.data;
  },
};

// =============================================================================
// ACTION BATCHES API
// =============================================================================

export const actionBatchesApi = {
  /**
   * List action batches.
   */
  list: async (status?: string): Promise<ActionBatch[]> => {
    const res = await apiClient.get(
      `${GROWTH_BASE}/action-batches`,
      growthConfig(status ? { status } : undefined)
    );
    return res.data;
  },

  /**
   * Get a single batch with its actions.
   */
  get: async (id: string): Promise<ActionBatch> => {
    const res = await apiClient.get(`${GROWTH_BASE}/action-batches/${id}`, growthConfig());
    return res.data;
  },

  /**
   * Approve entire batch.
   */
  approve: async (id: string, notes?: string): Promise<{
    success: boolean;
    batch_id: string;
    approved_count: number;
  }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/action-batches/${id}/approve`, { notes }, growthConfig());
    return res.data;
  },

  /**
   * Reject entire batch.
   */
  reject: async (id: string, reason?: string): Promise<{
    success: boolean;
    batch_id: string;
    rejected_count: number;
  }> => {
    const res = await apiClient.post(`${GROWTH_BASE}/action-batches/${id}/reject`, { reason }, growthConfig());
    return res.data;
  },
};

// =============================================================================
// BROWSER WORKERS API (Multi-worker mode)
// =============================================================================

import type {
  WorkerInfo,
  WorkerListResponse,
  GrowthRecording,
  ActiveTasksResponse,
} from '../types/growth';

export const workersApi = {
  /**
   * List all browser workers and their status.
   */
  list: async (): Promise<WorkerListResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/workers`, growthConfig());
    return res.data;
  },

  /**
   * Get a specific worker's status.
   */
  get: async (workerId: string): Promise<WorkerInfo> => {
    const res = await apiClient.get(`${GROWTH_BASE}/workers/${workerId}`, growthConfig());
    return res.data;
  },

  /**
   * Force terminate a worker.
   */
  terminate: async (workerId: string): Promise<{ terminated: boolean; worker_id: string }> => {
    const res = await apiClient.delete(`${GROWTH_BASE}/workers/${workerId}`, growthConfig());
    return res.data;
  },

  /**
   * Get WebSocket URL for worker stream.
   * Connects directly to browser-service for MJPEG streaming.
   */
  getStreamUrl: (workerId: string): string => {
    // Connect directly to browser-service for WebSocket streaming
    // The browser-service exposes WebSocket endpoints on port 8889
    const browserServiceUrl = import.meta.env.VITE_GROWTH_BROWSER_SERVICE_URL || 'http://localhost:8889';
    const wsUrl = browserServiceUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    return `${wsUrl}/ws/workers/${workerId}/stream`;
  },

  /**
   * Get WebSocket URL for thumbnails stream.
   * Connects directly to browser-service for thumbnail updates.
   */
  getThumbnailsUrl: (): string => {
    // Connect directly to browser-service for WebSocket streaming
    const browserServiceUrl = import.meta.env.VITE_GROWTH_BROWSER_SERVICE_URL || 'http://localhost:8889';
    const wsUrl = browserServiceUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    return `${wsUrl}/ws/workers/thumbnails`;
  },

  /**
   * Get currently active growth tasks.
   */
  getActiveTasks: async (): Promise<ActiveTasksResponse> => {
    const res = await apiClient.get(`${GROWTH_BASE}/active-tasks`, growthConfig());
    return res.data;
  },
};

// =============================================================================
// GROWTH RECORDINGS API
// =============================================================================

export const recordingsApi = {
  /**
   * List all growth recordings.
   */
  list: async (): Promise<GrowthRecording[]> => {
    const res = await apiClient.get(`${GROWTH_BASE}/recordings`, growthConfig());
    return res.data;
  },

  /**
   * Get a specific recording's URLs.
   */
  get: async (taskId: string): Promise<{ task_id: string; video_url: string | null; trace_url: string | null }> => {
    const res = await apiClient.get(`${GROWTH_BASE}/recordings/${taskId}`, growthConfig());
    return res.data;
  },

  /**
   * Delete a recording (video + trace).
   */
  delete: async (taskId: string): Promise<{ deleted: boolean; task_id: string }> => {
    const res = await apiClient.delete(`${GROWTH_BASE}/recordings/${taskId}`, growthConfig());
    return res.data;
  },

  /**
   * Delete all recordings. Requires confirmation.
   */
  deleteAll: async (): Promise<{ deleted: number; failed: number; total: number }> => {
    const res = await apiClient.delete(`${GROWTH_BASE}/recordings`, growthConfig({ confirm: true }));
    return res.data;
  },

  /**
   * Format bytes to human-readable string.
   */
  formatSize: (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  },
};

// =============================================================================
// COMBINED EXPORT
// =============================================================================

export const growthApi = {
  projects: projectsApi,
  topics: topicsApi,
  signals: signalsApi,
  icps: icpsApi,
  leads: leadsApi,
  playbooks: playbooksApi,
  artifacts: artifactsApi,
  pipeline: pipelineApi,
  metrics: metricsApi,
  bottlenecks: bottlenecksApi,
  recommendations: recommendationsApi,
  personas: personasApi,
  experiments: experimentsApi,
  notion: notionApi,
  subreddits: subredditsApi,
  linkedin: linkedinApi,
  radar: radarApi,
  browserService: browserServiceApi,
  agentActions: agentActionsApi,
  actionBatches: actionBatchesApi,
  workers: workersApi,
  ops: growthOpsApi,
  contentChain: contentChainApi,
  research: growthResearchApi,
  recordings: recordingsApi,
};

// =============================================================================
// PROMPT TEMPLATES API (for Playbook Generation)
// =============================================================================

export interface PromptTemplate {
  id: string;
  key: string;
  name: string;
  content: string;
  prompt_type: string | null;
  variables: Record<string, any>;
  version: number;
  label: string | null;
  active: boolean;
  change_notes: string | null;
  created_at: string;
  updated_at: string;
}

export const promptTemplatesApi = {
  /**
   * List all prompt templates, optionally filtered by type
   * Uses type=playbook-template to get playbook generation templates
   */
  list: async (promptType?: string): Promise<PromptTemplate[]> => {
    let res;
    try {
      res = await apiClient.get('/api/v1/admin/prompts', {
        params: promptType ? { prompt_type: promptType } : undefined,
      });
    } catch (error: any) {
      if (error?.response?.status === 403) {
        return [];
      }
      throw error;
    }
    // Filter by prompt_type if specified (in case backend doesn't filter)
    const templates = res.data as PromptTemplate[];
    if (promptType) {
      return templates.filter(t => t.prompt_type === promptType);
    }
    return templates;
  },

  /**
   * Get playbook prompt templates specifically
   */
  listPlaybookTemplates: async (): Promise<PromptTemplate[]> => {
    return promptTemplatesApi.list('playbook-template');
  },

  /**
   * Get a specific prompt template by key
   */
  get: async (key: string): Promise<PromptTemplate | null> => {
    let res;
    try {
      res = await apiClient.get('/api/v1/admin/prompts');
    } catch (error: any) {
      if (error?.response?.status === 403) {
        return null;
      }
      throw error;
    }
    const templates = res.data as PromptTemplate[];
    return templates.find(t => t.key === key) || null;
  },
};

export default growthApi;
