import apiClient from './client';

export type OpsDomainTag = 'finance_ops' | 'growth_ops' | 'engineering_ops';
export type NotionObject = 'page' | 'database';

export interface NotionTarget {
  id: string;
  object: NotionObject;
  title?: string;
  url?: string;
}

export interface NotionCapabilitiesResponse {
  connected: boolean;
  enabled: boolean;
  has_token: boolean;
  defaults_by_domain: Record<string, NotionTarget>;
}

export interface NotionSearchRequest {
  business_profile_id: string;
  query: string;
  filter?: NotionObject;
}

export interface NotionSearchResponse {
  results: NotionTarget[];
}

export interface SetNotionDefaultRequest {
  business_profile_id: string;
  domain: OpsDomainTag;
  target: NotionTarget;
}

export interface SetNotionDefaultResponse {
  success: boolean;
  defaults_by_domain: Record<string, NotionTarget>;
}

export interface NotionActionProposal {
  action_type: string;
  title: string;
  description: string;
  payload: Record<string, any>;
  confidence: number;
  reasoning: string;
}

export interface ProposeNotionActionRequest {
  business_profile_id: string;
  domain: OpsDomainTag;
  instruction: string;
  target?: NotionTarget;
  context?: Record<string, any>;
}

export interface ProposeNotionActionResponse {
  success: boolean;
  requires_target: boolean;
  suggested_query?: string;
  proposal?: NotionActionProposal;
  error?: string;
  model?: string;
}

export interface ExecuteNotionActionRequest {
  business_profile_id: string;
  confirmed: boolean;
  proposal: NotionActionProposal;
}

export interface ExecuteNotionActionResponse {
  success: boolean;
  message?: string;
  urls?: string[];
  ids?: string[];
  error?: string;
}

export const notionToolsApi = {
  capabilities: async (businessProfileId: string): Promise<NotionCapabilitiesResponse> => {
    const res = await apiClient.get('/api/v1/notion/capabilities', {
      params: { business_profile_id: businessProfileId },
    });
    return res.data;
  },

  searchDestinations: async (req: NotionSearchRequest): Promise<NotionSearchResponse> => {
    const res = await apiClient.post('/api/v1/notion/destinations/search', req);
    return res.data;
  },

  setDefaultDestination: async (req: SetNotionDefaultRequest): Promise<SetNotionDefaultResponse> => {
    const res = await apiClient.put('/api/v1/notion/destinations/default', req);
    return res.data;
  },

  proposeAction: async (req: ProposeNotionActionRequest): Promise<ProposeNotionActionResponse> => {
    const res = await apiClient.post('/api/v1/notion/actions/propose', req);
    return res.data;
  },

  executeAction: async (req: ExecuteNotionActionRequest): Promise<ExecuteNotionActionResponse> => {
    const res = await apiClient.post('/api/v1/notion/actions/execute', req);
    return res.data;
  },
};
