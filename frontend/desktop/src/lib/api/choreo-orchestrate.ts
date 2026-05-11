/**
 * REST + SSE client for the choreo_orchestrate API.
 *
 * Endpoints (all multi-tenant scoped to a business profile via the
 * standard apiClient auth headers):
 *   POST  /api/v1/choreo-orchestrate/plans
 *   GET   /api/v1/choreo-orchestrate/plans/{plan_id}
 *   GET   /api/v1/choreo-orchestrate/plans/{plan_id}/events  (SSE)
 *   POST  /api/v1/choreo-orchestrate/plans/{plan_id}/andon
 *   DELETE /api/v1/choreo-orchestrate/plans/{plan_id}
 */
import apiClient from './client';
import { normalizeApiBaseUrl } from './base-url';
import { supabase } from '../supabase';

const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000');

export type HandoffStatus =
  | 'success'
  | 'partial'
  | 'blocked'
  | 'error'
  | 'failure';

export type VerifierVerdict =
  | 'live-ui-verified'
  | 'unit-test-verified'
  | 'type-check-only'
  | 'verifier-blocked'
  | 'verifier-failed'
  | 'live-doc-verified'
  | 'evidence-block-verified'
  | 'format-only';

export type FailureMode =
  | 'cap-hit'
  | 'oom'
  | 'network-drop'
  | 'tool-error'
  | 'unknown';

export type TaskRunStatus =
  | 'pending'
  | 'running'
  | 'success'
  | 'partial'
  | 'blocked'
  | 'error';

export interface ChoreoTaskSpec {
  name: string;
  type: 'worker' | 'subplanner' | 'verifier';
  scoped_goal: string;
  depends_on: string[];
  acceptance: string[];
  verifies?: string | null;
  capability?: string | null;
  args: Record<string, unknown>;
  max_attempts: number;
  timeout_seconds: number;
}

export interface ChoreoPlanSpec {
  session_id: string;
  business_profile_id?: string | null;
  root_slug: string;
  goal: string;
  summary: string;
  tasks: ChoreoTaskSpec[];
}

export interface HandoffRecord {
  task_name: string;
  attempt: number;
  status: HandoffStatus;
  summary: string;
  artifacts: Array<Record<string, unknown>>;
  notes: string[];
  follow_ups: string[];
  verdict?: VerifierVerdict | null;
  evidence: Record<string, unknown>;
  failure_mode?: FailureMode | null;
  error_text?: string | null;
}

export interface PlanResponse {
  plan_id: string;
  session_id: string;
  root_slug: string;
  goal: string;
  summary: string;
  plan: ChoreoPlanSpec;
  statuses: Record<string, TaskRunStatus>;
  andon: boolean;
  handoffs: HandoffRecord[];
}

export interface PublishPlanResponse {
  plan_id: string;
  event_id: string | null;
}

export interface PurgePlanResponse {
  plan_id: string;
  purged: boolean;
  stopped: boolean;
}

export type ChoreoStreamEvent =
  | { kind: 'handoff.written'; data: HandoffEventPayload }
  | { kind: 'failure.classified'; data: FailureEventPayload }
  | { kind: 'plan.andon_raised'; data: { plan_id: string } }
  | { kind: 'plan.quiescent'; data: { plan_id: string; statuses: Record<string, TaskRunStatus> } }
  | { kind: 'plan.timeout'; data: { plan_id: string; elapsed_seconds: number } };

export interface HandoffEventPayload extends HandoffRecord {
  plan_id: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface FailureEventPayload {
  plan_id: string;
  task_name: string;
  attempt: number;
  failure_mode: FailureMode;
  error_text: string | null;
}

export interface PlanListItem {
  plan_id: string;
  session_id: string;
  root_slug: string;
  summary: string;
  statuses: Record<string, TaskRunStatus>;
  andon: boolean;
  created_at: string;
  updated_at: string;
  is_active: boolean;
}

export interface PlanListResponse {
  plans: PlanListItem[];
  active_count: number;
  total_count: number;
  limit: number;
  offset: number;
  has_next: boolean;
}

const choreoApi = {
  async list(
    businessProfileId: string,
    options?: { activeOnly?: boolean; limit?: number; offset?: number },
  ): Promise<PlanListResponse> {
    const params = new URLSearchParams({ business_profile_id: businessProfileId });
    if (options?.activeOnly) params.set('active_only', 'true');
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));
    const { data } = await apiClient.get<PlanListResponse>(
      `/api/v1/choreo-orchestrate/plans?${params.toString()}`,
    );
    return data;
  },

  async publish(plan: ChoreoPlanSpec): Promise<PublishPlanResponse> {
    const { data } = await apiClient.post<PublishPlanResponse>(
      '/api/v1/choreo-orchestrate/plans',
      { plan },
    );
    return data;
  },

  async get(planId: string): Promise<PlanResponse> {
    const { data } = await apiClient.get<PlanResponse>(
      `/api/v1/choreo-orchestrate/plans/${planId}`,
    );
    return data;
  },

  async setAndon(planId: string, andon: boolean): Promise<{ plan_id: string; andon: boolean }> {
    const { data } = await apiClient.post(
      `/api/v1/choreo-orchestrate/plans/${planId}/andon`,
      { andon },
    );
    return data;
  },

  async purge(planId: string): Promise<PurgePlanResponse> {
    const { data } = await apiClient.delete<PurgePlanResponse>(
      `/api/v1/choreo-orchestrate/plans/${planId}`,
    );
    return data;
  },

  /**
   * Open an SSE connection to the plan's event stream.
   * The browser EventSource API doesn't allow setting custom headers,
   * so the JWT is passed as a query param. The backend accepts it via
   * the existing FastAPI auth dependency (no change needed there if
   * the dep already reads `?access_token=`; otherwise we'll fall back
   * to a streaming fetch with auth headers).
   */
  async openEventStream(planId: string, signal?: AbortSignal): Promise<Response> {
    const session = await supabase.auth.getSession();
    const token = session.data.session?.access_token;
    const url = `${API_BASE_URL}/api/v1/choreo-orchestrate/plans/${planId}/events`;
    const headers: HeadersInit = {
      Accept: 'text/event-stream',
    };
    if (token) headers.Authorization = `Bearer ${token}`;
    return fetch(url, { method: 'GET', headers, signal });
  },
};

export default choreoApi;

/**
 * Parse one SSE frame (event:foo\\ndata:{...}\\n\\n) into a typed event.
 * Returns null when the frame is unrecognized or malformed.
 */
export function parseSseFrame(frame: string): ChoreoStreamEvent | null {
  let event = '';
  const dataLines: string[] = [];
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice('event:'.length).trim();
    else if (line.startsWith('data:')) dataLines.push(line.slice('data:'.length).trim());
  }
  if (!event || dataLines.length === 0) return null;
  let data: unknown;
  try {
    data = JSON.parse(dataLines.join('\n'));
  } catch {
    return null;
  }
  switch (event) {
    case 'handoff.written':
      return { kind: 'handoff.written', data: data as HandoffEventPayload };
    case 'failure.classified':
      return { kind: 'failure.classified', data: data as FailureEventPayload };
    case 'plan.andon_raised':
      return { kind: 'plan.andon_raised', data: data as { plan_id: string } };
    case 'plan.quiescent':
      return {
        kind: 'plan.quiescent',
        data: data as { plan_id: string; statuses: Record<string, TaskRunStatus> },
      };
    case 'plan.timeout':
      return {
        kind: 'plan.timeout',
        data: data as { plan_id: string; elapsed_seconds: number },
      };
    default:
      return null;
  }
}
