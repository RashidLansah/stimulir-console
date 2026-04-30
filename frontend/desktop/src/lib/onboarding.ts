import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';
import { hasCompletedPlanOnboarding, type SyncedUser } from '@/lib/auth/auth-context';

export type OnboardingOpsWorkspace = 'finance' | 'engineering' | 'growth' | 'legal';
export type OnboardingOpsDomain = OnboardingOpsWorkspace;

export type AppAccessPhase =
  | 'needs_details'
  | 'needs_approval'
  | 'needs_setup'
  | 'ready';

export type SetupStepType =
  | 'business_profile_confirm'
  | 'onboarding_goal_select'
  | 'free_tier_active'
  | 'integration_connect'
  | 'first_task_launcher'
  | 'domain_preferences'
  | 'enter_workspace';

export type SetupStepStatus = 'pending' | 'in_progress' | 'complete';

export interface SetupStepDescriptor {
  type: SetupStepType;
  status: SetupStepStatus;
  payload: Record<string, unknown>;
  resumeToken?: string;
  requiresConfirmation: boolean;
}

function readUserMetadata(user: SyncedUser | null | undefined): Record<string, unknown> {
  const metadata = user?.user_metadata;
  return metadata && typeof metadata === 'object' ? (metadata as Record<string, unknown>) : {};
}

function readNullableString(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed || null;
}

export function isDraftBusinessProfile(profile: BusinessProfile | null | undefined): boolean {
  const metadata = profile?.metadata;
  if (!metadata || typeof metadata !== 'object') return false;
  return metadata.setup_draft === true || metadata.onboarding_status === 'draft';
}

export function hasNonDraftBusinessProfile(profiles: BusinessProfile[]): boolean {
  return profiles.some((profile) => !isDraftBusinessProfile(profile));
}

export function getDefaultOpsWorkspace(
  user: SyncedUser | null | undefined,
  fallback: OnboardingOpsWorkspace = 'finance',
): OnboardingOpsWorkspace {
  const metadata = readUserMetadata(user);
  const stored =
    readNullableString(metadata.default_ops_workspace) ||
    readNullableString(metadata.stimulir_default_ops_workspace) ||
    readNullableString(metadata.default_ops_domain) ||
    readNullableString(metadata.stimulir_default_ops_domain);
  if (stored === 'finance' || stored === 'engineering' || stored === 'growth' || stored === 'legal') {
    return stored;
  }
  return fallback;
}

export function hasExplicitDefaultOpsDomain(user: SyncedUser | null | undefined): boolean {
  return hasExplicitDefaultOpsWorkspace(user);
}

export const getDefaultOpsDomain = getDefaultOpsWorkspace;

export function hasExplicitDefaultOpsWorkspace(user: SyncedUser | null | undefined): boolean {
  const metadata = readUserMetadata(user);
  const stored =
    readNullableString(metadata.default_ops_workspace) ||
    readNullableString(metadata.stimulir_default_ops_workspace) ||
    readNullableString(metadata.default_ops_domain) ||
    readNullableString(metadata.stimulir_default_ops_domain);
  return stored === 'finance' || stored === 'engineering' || stored === 'growth' || stored === 'legal';
}

export function hasCompletedSetupCheckpoint(user: SyncedUser | null | undefined): boolean {
  const metadata = readUserMetadata(user);
  return Boolean(
    readNullableString(metadata.stimulir_setup_completed_at) ||
      readNullableString(metadata.setup_workspace_entered_at),
  );
}

export function getOnboardingGoal(user: SyncedUser | null | undefined): string | null {
  const metadata = readUserMetadata(user);
  return readNullableString(metadata.onboarding_goal) || readNullableString(metadata.stimulir_onboarding_goal);
}

export function hasCompletedFreeTierBootstrap(user: SyncedUser | null | undefined): boolean {
  const metadata = readUserMetadata(user);
  return Boolean(
    readNullableString(metadata.signup_plan_selected_id) ||
    readNullableString(metadata.stimulir_subscription_tier) ||
    readNullableString(metadata.signup_plan_selected_at)
  );
}

export function resolveAppAccessPhase(input: {
  user: SyncedUser | null | undefined;
  profiles: BusinessProfile[];
  featureEnabled: boolean;
}): AppAccessPhase {
  const { user, profiles, featureEnabled } = input;
  if (!user) return 'needs_approval';

  const needsBusinessDetails =
    user.signup_status === 'pending_approval' &&
    (!user.signup_business_name || !user.signup_industry || !user.signup_job_role);
  if (needsBusinessDetails) return 'needs_details';

  if (user.signup_status === 'pending_approval' || user.signup_status === 'rejected' || user.signup_status === null) {
    return 'needs_approval';
  }

  if (user.signup_status !== 'approved') {
    return 'needs_approval';
  }

  if (!featureEnabled) {
    return 'ready';
  }

  const hasAnyProfile = profiles.length > 0;
  const hasPlan = hasCompletedPlanOnboarding(user) || hasCompletedFreeTierBootstrap(user) || !user.signup_requested_at;
  const hasSetupDomain = hasExplicitDefaultOpsDomain(user);
  const completedSetup = hasCompletedSetupCheckpoint(user);
  const legacyReady = hasNonDraftBusinessProfile(profiles) && hasPlan;

  if (legacyReady || (hasAnyProfile && hasPlan && hasSetupDomain && completedSetup)) {
    return 'ready';
  }

  return 'needs_setup';
}
