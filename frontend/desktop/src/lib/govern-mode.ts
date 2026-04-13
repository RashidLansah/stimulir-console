import type { BusinessProfile } from '@/components/profile/BusinessProfileCard';

export function isGovernModeEnabled(
  profile: Pick<BusinessProfile, 'approval_workflows'> | null | undefined,
): boolean {
  return profile?.approval_workflows?.govern_mode_enabled === true;
}
