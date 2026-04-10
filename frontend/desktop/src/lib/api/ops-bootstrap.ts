import { fetchStartupJson } from '@/lib/api/startup-auth';
import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';

export type OpsDomain = 'finance' | 'engineering' | 'growth';

export interface OpsBootstrapAiAccessToggle {
  scope: 'workspace' | 'worker' | 'feature';
  key: string;
  label: string;
  workspace?: OpsDomain | null;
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
  default_workspace: OpsDomain | null;
  available_workspaces: OpsDomain[];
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
  action_type?: 'prefill_prompt' | 'open_business_profile_confirm' | 'open_first_task_launcher';
}

export interface OpsBootstrapResponse {
  ops_domain: OpsDomain;
  month?: string | null;
  fetched_at: string;
  profiles: BusinessProfile[];
  active_profile_id?: string | null;
  ai_access?: OpsBootstrapAiAccess | null;
  empty_state_prompts?: OpsEmptyStatePrompt[];
  task_page: OpsBootstrapTaskPage;
}

export interface OpsBootstrapParams {
  ops_domain: OpsDomain;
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
      ops_domain: params.ops_domain,
      month: params.month || undefined,
      business_profile_id: params.business_profile_id || undefined,
      skip: params.skip ?? 0,
      limit: params.limit ?? 200,
    },
  });
}
