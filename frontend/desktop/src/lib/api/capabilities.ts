import apiClient from './client';

export type CapabilityOpsDomain = 'finance_ops' | 'growth_ops' | 'engineering_ops' | 'legal_ops';
export type CapabilityMode = 'chat' | 'govern';
export type CapabilityModeContext = 'workspace' | 'task' | 'swipe' | 'list' | 'board' | 'setup';
export type KnownExtAppCardType =
  | 'business_profile_confirm'
  | 'free_tier_active'
  | 'onboarding_goal_select'
  | 'plan_selection'
  | 'integration_connect'
  | 'integration_disconnect'
  | 'first_task_launcher'
  | 'subscription_nudge'
  | 'usage_limit_notice'
  | 'domain_preferences'
  | 'enter_workspace'
  | 'pending_confirmation'
  | 'task_detail_edit'
  | 'batch_approval_summary'
  | 'sync_status'
  | 'worker_dispatch_progress'
  | 'growth_empty_search'
  | 'growth_content_chain'
  | 'growth_research'
  | 'growth_radar_results'
  | 'growth_segment_compare'
  | 'growth_experiment_summary'
  | 'growth_analysis_report'
  | 'growth_signal_result'
  | 'growth_signal_grid'
  | 'engineering_integration_summary'
  | 'engineering_pull_request_summary'
  | 'engineering_linear_issue_summary'
  | 'growth_lead_summary'
  | 'growth_overview'
  | 'choreo_orchestrate_plan';
export type ExtAppCardType = KnownExtAppCardType | (string & {});
export type ExtAppCardStatus =
  | 'pending'
  | 'active'
  | 'in_progress'
  | 'awaiting_external'
  | 'complete'
  | 'failed'
  | 'dismissed';
export type ExtAppActionEventType =
  | 'initialize'
  | 'input'
  | 'change'
  | 'select'
  | 'submit'
  | 'step'
  | 'resume'
  | 'dismiss'
  | 'retry'
  | 'oauth_callback';

export interface ExtAppFieldOption {
  label: string;
  value: string;
  description?: string;
}

export interface ExtAppFieldDefinition {
  id: string;
  type: 'text' | 'password' | 'textarea' | 'number' | 'select' | 'radio' | 'hidden';
  label: string;
  description?: string;
  placeholder?: string;
  value?: string | number | null;
  required?: boolean;
  disabled?: boolean;
  rows?: number;
  resize?: 'vertical' | 'none';
  collapsible?: boolean;
  collapsedByDefault?: boolean;
  options?: ExtAppFieldOption[];
}

export interface ExtAppSection {
  id: string;
  title?: string;
  description?: string;
  kind?: 'summary' | 'form' | 'status' | 'list' | 'table';
  collapsed?: boolean;
  fields?: ExtAppFieldDefinition[];
  items?: Array<{ label: string; value: string; tone?: 'default' | 'success' | 'warning' | 'error' }>;
}

export interface ExtAppAction {
  id: string;
  label: string;
  kind: 'primary' | 'secondary' | 'destructive' | 'external';
  eventType: ExtAppActionEventType;
  payload?: Record<string, unknown>;
  externalUrl?: string | null;
  confirmText?: string | null;
  disabled?: boolean;
}

export interface CapabilityFilters {
  statuses?: string[];
  assignee?: string[];
  taskTypes?: string[];
  search?: string;
}

export interface CapabilityScope {
  businessProfileId?: string | null;
  opsWorkspace?: CapabilityOpsDomain;
  opsDomain: CapabilityOpsDomain;
  monthKey?: string | null;
  taskId?: string | null;
  topicId?: string | null;
  sessionId?: string | null;
  mode: CapabilityMode;
  modeContext?: CapabilityModeContext | null;
  filters?: CapabilityFilters;
}

export interface CapabilityDefinition {
  key: string;
  kind: 'query' | 'action' | 'ui';
  title: string;
  description: string;
  domains: string[];
  mutates: boolean;
  requiresConfirmation: boolean;
  auditLevel: 'none' | 'standard' | 'high';
  extAppSupported: boolean;
  inputSchema: Record<string, unknown>;
  outputSchema: Record<string, unknown>;
  version?: string;
  deprecated?: boolean;
  deprecatedMessage?: string;
}

export interface ExtAppCard {
  cardId: string;
  type: ExtAppCardType;
  status: ExtAppCardStatus;
  title: string;
  subtitle?: string | null;
  description?: string | null;
  payload: Record<string, unknown>;
  version?: number | null;
  instanceId?: string | null;
  sections?: ExtAppSection[];
  actions?: ExtAppAction[];
  viewModel?: Record<string, unknown>;
  serverState?: Record<string, unknown>;
  clientState?: Record<string, unknown>;
  resumeToken?: string | null;
  requiresConfirmation?: boolean | null;
}

export interface CapabilityUiAction {
  type: 'navigate' | 'refresh' | 'toast';
  path?: string | null;
  targets?: string[] | null;
  tone?: 'info' | 'success' | 'warning' | 'error' | null;
  message?: string | null;
}

export interface CapabilityResult {
  success: boolean;
  data?: Record<string, any>;
  uiActions?: CapabilityUiAction[];
  cards?: ExtAppCard[];
  requiresConfirmation?: {
    invocationId: string;
    title: string;
    message: string;
  } | null;
  auditId?: string | null;
  error?: string | null;
}

export interface DiagnosticCompleteness {
  confidence: number;
  hasPrimaryData: boolean;
  hasSupportingContext: boolean;
  hasAuthorization: boolean;
  shouldAskUser: boolean;
  missing: string[];
  suggestions: string[];
}

export interface CapabilityExecuteResponse {
  invocationId: string;
  chainId?: string | null;
  parentInvocationId?: string | null;
  result: CapabilityResult;
}

export interface InvocationStatusResponse {
  invocationId: string;
  status: string;
  capabilityKey: string;
  updatedAt: string;
  cards: ExtAppCard[];
  result?: Record<string, any> | null;
}

export interface GrowthWorkerTaskCardResponse {
  success: boolean;
  task_id: string;
  task_status: string;
  card?: ExtAppCard | null;
}

export interface RuntimeExtAppCard extends ExtAppCard {
  invocationId: string;
  scope: CapabilityScope;
  /** Chain identifier — cards sharing the same chainId form a multi-step sequence. */
  chainId?: string | null;
}

export interface CapabilityUiEventRequest {
  invocationId: string;
  scope: CapabilityScope;
  eventType: ExtAppActionEventType;
  cardId?: string | null;
  actionId?: string | null;
  instanceId?: string | null;
  payload?: Record<string, unknown>;
}

/**
 * Full invocation record returned by the admin list endpoint.
 * Mirrors the CapabilityInvocation model columns.
 */
export interface CapabilityInvocationRecord {
  id: string;
  capability_key: string;
  scope: Record<string, any>;
  args: Record<string, any>;
  status: string;
  result: Record<string, any>;
  resume_token: string | null;
  ui_state: Record<string, any>;
  created_by: string | null;
  confirmed_at: string | null;
  completed_at: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  parent_invocation_id: string | null;
  chain_id: string | null;
  step_number: number;
}

export interface ListInvocationsParams {
  limit?: number;
  offset?: number;
  status?: string;
  capability_key?: string;
  chain_id?: string;
}

export interface ListInvocationsResponse {
  invocations: CapabilityInvocationRecord[];
  total: number;
}

/**
 * A persisted session-card record returned by the session-cards endpoint.
 * Each record corresponds to one capability invocation that produced ext-app cards.
 */
export interface SessionCardRecord {
  invocationId: string;
  capabilityKey: string;
  status: string;
  cards: ExtAppCard[];
  createdAt: string;
}

export function toRuntimeExtAppCards(
  response: CapabilityExecuteResponse | null | undefined,
  scope: CapabilityScope,
): RuntimeExtAppCard[] {
  if (!response?.invocationId || !Array.isArray(response.result?.cards)) return [];
  return response.result.cards.map((card) => ({
    ...card,
    invocationId: response.invocationId,
    scope,
    chainId: response.chainId ?? null,
  }));
}

export function mergeRuntimeExtAppCards(
  current: RuntimeExtAppCard[],
  incoming: RuntimeExtAppCard[],
): RuntimeExtAppCard[] {
  if (incoming.length === 0) return current;
  const isTerminal = (status: RuntimeExtAppCard['status'] | undefined): boolean =>
    status === 'complete' || status === 'failed' || status === 'dismissed';
  const merged = new Map<string, RuntimeExtAppCard>();
  for (const card of current) {
    merged.set(`${card.invocationId}:${card.cardId}`, card);
  }
  for (const card of incoming) {
    const key = `${card.invocationId}:${card.cardId}`;
    const existing = merged.get(key);
    if (!existing) {
      merged.set(key, card);
      continue;
    }
    if (isTerminal(existing.status) && !isTerminal(card.status)) {
      merged.set(key, {
        ...card,
        ...existing,
        payload: { ...(card.payload || {}), ...(existing.payload || {}) },
        viewModel: { ...(card.viewModel || {}), ...(existing.viewModel || {}) },
        serverState: { ...(card.serverState || {}), ...(existing.serverState || {}) },
        clientState: { ...(card.clientState || {}), ...(existing.clientState || {}) },
      });
      continue;
    }
    merged.set(key, card);
  }
  return Array.from(merged.values());
}

function cleanScope(scope: CapabilityScope): CapabilityScope {
  const s = scope || ({} as Partial<CapabilityScope>);
  const opsWorkspace = s.opsWorkspace || s.opsDomain || 'finance_ops';
  return {
    businessProfileId: s.businessProfileId || undefined,
    opsWorkspace,
    opsDomain: opsWorkspace,
    monthKey: s.monthKey || undefined,
    taskId: s.taskId || undefined,
    topicId: s.topicId || undefined,
    sessionId: s.sessionId || undefined,
    mode: s.mode || 'chat',
    modeContext: s.modeContext || undefined,
    filters: s.filters || {},
  };
}

export const capabilitiesApi = {
  list: async (scope: CapabilityScope): Promise<CapabilityDefinition[]> => {
    const params = cleanScope(scope);
    const response = await apiClient.get('/api/v1/capabilities', { params });
    return Array.isArray(response.data?.capabilities) ? response.data.capabilities : [];
  },

  execute: async (payload: {
    key: string;
    scope: CapabilityScope;
    args?: Record<string, unknown>;
    confirmed?: boolean;
  }): Promise<CapabilityExecuteResponse> => {
    const response = await apiClient.post('/api/v1/capabilities/execute', {
      key: payload.key,
      scope: cleanScope(payload.scope),
      args: payload.args || {},
      confirmed: Boolean(payload.confirmed),
    });
    return response.data;
  },

  confirm: async (payload: {
    invocationId: string;
    scope: CapabilityScope;
  }): Promise<CapabilityExecuteResponse> => {
    const response = await apiClient.post('/api/v1/capabilities/confirm', {
      invocationId: payload.invocationId,
      scope: cleanScope(payload.scope),
    });
    return response.data;
  },

  uiEvent: async (payload: CapabilityUiEventRequest): Promise<CapabilityExecuteResponse> => {
    const response = await apiClient.post('/api/v1/capabilities/ui-events', {
      invocationId: payload.invocationId,
      scope: cleanScope(payload.scope),
      eventType: payload.eventType,
      cardId: payload.cardId || undefined,
      actionId: payload.actionId || undefined,
      instanceId: payload.instanceId || undefined,
      payload: payload.payload || {},
    });
    return response.data;
  },

  getInvocationStatus: async (invocationId: string): Promise<InvocationStatusResponse> => {
    const response = await apiClient.get(`/api/v1/capabilities/invocations/${invocationId}/status`);
    return response.data;
  },

  batchInvocationStatus: async (invocationIds: string[]): Promise<{ invocations: InvocationStatusResponse[] }> => {
    const response = await apiClient.post('/api/v1/capabilities/invocations/batch-status', {
      invocationIds,
    });
    return response.data;
  },

  getGrowthWorkerTaskCard: async (taskId: string): Promise<GrowthWorkerTaskCardResponse> => {
    const response = await apiClient.get(`/api/v1/growth/worker/tasks/${taskId}/ext-card`);
    return response.data;
  },

  /**
   * Fetch persisted ext-app cards for a given chat session.
   * Used to rehydrate cards after page refresh so they survive beyond in-memory state.
   */
  getSessionCards: async (sessionId: string): Promise<{ records: SessionCardRecord[] }> => {
    const response = await apiClient.get('/api/v1/capabilities/session-cards', {
      params: { sessionId },
    });
    return response.data;
  },

  /**
   * Admin: list capability invocations with filtering.
   * NOTE: Requires a backend `GET /api/v1/admin/capability-invocations` endpoint
   * that returns `{ invocations: [...], total: N }`.
   */
  listInvocations: async (params: ListInvocationsParams): Promise<ListInvocationsResponse> => {
    const response = await apiClient.get('/api/v1/admin/capability-invocations', { params });
    return response.data;
  },
};
