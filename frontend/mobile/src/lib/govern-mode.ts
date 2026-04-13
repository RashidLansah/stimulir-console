import type { BusinessProfile } from '../types/api';

export function isGovernModeEnabled(profile?: BusinessProfile | null): boolean {
  return profile?.approval_workflows?.govern_mode_enabled === true;
}
