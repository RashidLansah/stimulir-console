import apiClient from './client';

export type CapabilityOpsDomain = 'finance_ops' | 'growth_ops' | 'engineering_ops';
export type CapabilityMode = 'chat' | 'govern';
export type CapabilityModeContext = 'workspace' | 'task' | 'swipe' | 'list' | 'board' | 'setup';

export interface CapabilityFilters {
  statuses?: string[];
  assignee?: string[];
  taskTypes?: string[];
  search?: string;
}

export interface CapabilityScope {
  businessProfileId?: string | null;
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
}

export interface ExtAppCard {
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

export interface CapabilityExecuteResponse {
  invocationId: string;
  result: CapabilityResult;
}

export interface RuntimeExtAppCard extends ExtAppCard {
  invocationId: string;
  scope: CapabilityScope;
}

export interface CapabilityUiEventRequest {
  invocationId: string;
  scope: CapabilityScope;
  eventType: 'submit' | 'dismiss' | 'oauth_callback' | 'resume';
  cardId?: string | null;
  payload?: Record<string, unknown>;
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
  }));
}

export function mergeRuntimeExtAppCards(
  current: RuntimeExtAppCard[],
  incoming: RuntimeExtAppCard[],
): RuntimeExtAppCard[] {
  if (incoming.length === 0) return current;
  const merged = new Map<string, RuntimeExtAppCard>();
  for (const card of current) {
    merged.set(`${card.invocationId}:${card.cardId}`, card);
  }
  for (const card of incoming) {
    merged.set(`${card.invocationId}:${card.cardId}`, card);
  }
  return Array.from(merged.values());
}

function cleanScope(scope: CapabilityScope): CapabilityScope {
  return {
    businessProfileId: scope.businessProfileId || undefined,
    opsDomain: scope.opsDomain,
    monthKey: scope.monthKey || undefined,
    taskId: scope.taskId || undefined,
    topicId: scope.topicId || undefined,
    sessionId: scope.sessionId || undefined,
    mode: scope.mode,
    modeContext: scope.modeContext || undefined,
    filters: scope.filters || {},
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
      payload: payload.payload || {},
    });
    return response.data;
  },
};
