import { fetchStartupJson } from '@/lib/api/startup-auth';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';

export type OpsWorkspace = 'finance' | 'engineering' | 'growth' | 'legal';
export type OpsDomain = OpsWorkspace;

export interface OpsBootstrapAiAccessToggle {
  scope: 'workspace' | 'worker' | 'feature';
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

export interface OpsBootstrapAiAccess {
  business_profile_id: string;
  is_superadmin: boolean;
  default_workspace: OpsWorkspace | null;
  available_workspaces: OpsWorkspace[];
  workspaces: OpsBootstrapAiAccessToggle[];
  workers: OpsBootstrapAiAccessToggle[];
  features: OpsBootstrapAiAccessToggle[];
}

export interface OpsBootstrapTaskPage {
  skip: number;
  limit: number;
  returned: number;
  total: number;
  has_more: boolean;
  next_skip?: number | null;
  items: any[];
}

export interface OpsEmptyStatePrompt {
  key: string;
  label: string;
  prompt: string;
  variant?: 'default' | 'accent';
  action_type?: 'prefill_prompt';
  /** Optional emoji or single character shown before the label */
  icon?: string;
  /** Sub-prompts shown in the expanded card when the pill is clicked */
  sub_prompts?: string[];
}

export interface OpsBootstrapResponse {
  ops_workspace: OpsWorkspace;
  ops_domain: OpsWorkspace;
  month?: string | null;
  fetched_at: string;
  profiles: BusinessProfile[];
  active_profile_id?: string | null;
  ai_access?: OpsBootstrapAiAccess | null;
  empty_state_prompts?: OpsEmptyStatePrompt[];
  task_page: OpsBootstrapTaskPage;
}

export interface OpsBootstrapParams {
  ops_workspace?: OpsWorkspace;
  ops_domain?: OpsWorkspace;
  month?: string | null;
  business_profile_id?: string | null;
  skip?: number;
  limit?: number;
}

export async function fetchOpsBootstrap(
  params: OpsBootstrapParams,
  options: { accessToken: string }
): Promise<OpsBootstrapResponse> {
  return fetchStartupJson<OpsBootstrapResponse>({
    path: '/api/v1/ops/bootstrap',
    accessToken: options.accessToken,
    businessProfileId: params.business_profile_id || null,
    params: {
      ops_workspace: params.ops_workspace || params.ops_domain || 'finance',
      ops_domain: params.ops_domain || params.ops_workspace || 'finance',
      month: params.month || undefined,
      business_profile_id: params.business_profile_id || undefined,
      skip: params.skip ?? 0,
      limit: params.limit ?? 200,
    },
  });
}
