import type { CapabilityModeContext, CapabilityOpsDomain, CapabilityScope } from './api';
import type { MobileTaskFiltersState } from '../hooks/useMobileOpsTasks';

export function toCapabilityOpsDomain(domain: string | null | undefined): CapabilityOpsDomain {
  const raw = String(domain || '').trim().toLowerCase();
  if (raw === 'growth' || raw === 'growth_ops') return 'growth_ops';
  if (raw === 'engineering' || raw === 'engineering_ops') return 'engineering_ops';
  if (raw === 'legal' || raw === 'legal_ops') return 'legal_ops';
  return 'finance_ops';
}

export function toCapabilityModeContext(value: string | null | undefined): CapabilityModeContext | undefined {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'workspace' || raw === 'task' || raw === 'swipe' || raw === 'list' || raw === 'board' || raw === 'setup') {
    return raw;
  }
  if (raw === 'kanban') return 'board';
  return undefined;
}

export function buildGovernCapabilityScope(input: {
  businessProfileId?: string | null;
  opsWorkspace?: string | null;
  opsDomain: string;
  monthKey?: string | null;
  taskId?: string | null;
  modeContext?: string | null;
  filters?: MobileTaskFiltersState | null;
}): CapabilityScope {
  const filters = input.filters || undefined;
  const opsWorkspace = toCapabilityOpsDomain(input.opsWorkspace || input.opsDomain);
  return {
    businessProfileId: input.businessProfileId || undefined,
    opsWorkspace,
    opsDomain: opsWorkspace,
    monthKey: input.monthKey || undefined,
    taskId: input.taskId || undefined,
    mode: 'govern',
    modeContext: toCapabilityModeContext(input.modeContext) || 'swipe',
    filters: filters
      ? {
          statuses: filters.status,
          taskTypes: filters.type,
        }
      : {},
  };
}
