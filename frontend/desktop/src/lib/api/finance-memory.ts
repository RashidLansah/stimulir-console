import apiClient from './client';

export interface DailyBriefRefreshResponse {
  success: boolean;
  daily_note_id: string;
  title: string;
  summary: string;
  freshness_status: string;
}

export interface FinancePulseRunResponse {
  success: boolean;
  heartbeat_run_id: string;
  status: string;
  summary: string | null;
}

export interface EvidencePathResponse {
  success: boolean;
  path: Array<{
    label?: string;
    id?: number | string;
    properties?: Record<string, unknown>;
  }>;
}

export interface SimilarTransaction {
  id: string;
  provider: string;
  object_type: string;
  description: string;
  amount: number;
  currency: string;
}

export interface SimilarTransactionsResponse {
  success: boolean;
  similar_transactions: SimilarTransaction[];
}

export interface KnowledgeSummaryResponse {
  success: boolean;
  business_profile_id: string;
  total_nodes: number;
  total_edges: number;
  node_types: Record<string, number>;
  edge_types: Record<string, number>;
}

export interface ProfilePattern {
  id: string;
  pattern_type: string;
  pattern_key: string;
  summary: string;
  confidence: number;
  evidence_count: number;
}

export interface ProfilePatternsResponse {
  success: boolean;
  patterns: ProfilePattern[];
}

export interface RebuildResponse {
  success: boolean;
  business_profile_id: string;
  counts: Record<string, number>;
}

export const financeMemoryApi = {
  async refreshDailyBrief(businessProfileId: string): Promise<DailyBriefRefreshResponse> {
    const { data } = await apiClient.post<DailyBriefRefreshResponse>(
      `/api/v1/finance-memory/${businessProfileId}/daily-brief/refresh`
    );
    return data;
  },

  async runFinancePulse(businessProfileId: string): Promise<FinancePulseRunResponse> {
    const { data } = await apiClient.post<FinancePulseRunResponse>(
      `/api/v1/finance-memory/${businessProfileId}/finance-pulse/run`
    );
    return data;
  },

  async getEvidencePath(
    businessProfileId: string,
    opts: { patternId?: string; sourceId?: string } = {}
  ): Promise<EvidencePathResponse> {
    const { data } = await apiClient.post<EvidencePathResponse>(
      `/api/v1/finance-memory/${businessProfileId}/query/evidence-path`,
      { pattern_id: opts.patternId, source_id: opts.sourceId }
    );
    return data;
  },

  async getSimilarTransactions(
    businessProfileId: string,
    entityId: string,
    limit = 10
  ): Promise<SimilarTransactionsResponse> {
    const { data } = await apiClient.post<SimilarTransactionsResponse>(
      `/api/v1/finance-memory/${businessProfileId}/query/similar-transactions`,
      { entity_id: entityId, limit }
    );
    return data;
  },

  async getKnowledgeSummary(businessProfileId: string): Promise<KnowledgeSummaryResponse> {
    const { data } = await apiClient.get<KnowledgeSummaryResponse>(
      `/api/v1/finance-memory/${businessProfileId}/query/knowledge-summary`
    );
    return data;
  },

  async getProfilePatterns(
    businessProfileId: string,
    opts: { patternType?: string; limit?: number } = {}
  ): Promise<ProfilePatternsResponse> {
    const { data } = await apiClient.post<ProfilePatternsResponse>(
      `/api/v1/finance-memory/${businessProfileId}/query/profile-patterns`,
      {
        business_profile_id: businessProfileId,
        pattern_type: opts.patternType,
        limit: opts.limit ?? 10,
      }
    );
    return data;
  },

  async rebuild(businessProfileId: string): Promise<RebuildResponse> {
    const { data } = await apiClient.post<RebuildResponse>(
      `/api/v1/finance-memory/${businessProfileId}/rebuild`
    );
    return data;
  },
};
