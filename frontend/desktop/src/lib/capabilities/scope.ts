import type { CapabilityModeContext, CapabilityOpsDomain, CapabilityScope } from '@/lib/api/capabilities';
import type { TaskFiltersState } from '@/components/tasks/TaskFilters';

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
  filters?: TaskFiltersState | null;
}): CapabilityScope {
  const filters = input.filters || undefined;
  return {
    businessProfileId: input.businessProfileId || undefined,
    opsWorkspace: toCapabilityOpsDomain(input.opsWorkspace || input.opsDomain),
    opsDomain: toCapabilityOpsDomain(input.opsWorkspace || input.opsDomain),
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

export function buildChatCapabilityScopeFromMetadata(metadata: Record<string, unknown> | null | undefined): CapabilityScope {
  const meta = metadata && typeof metadata === 'object' ? metadata : {};
  const rawFilters = meta.filters && typeof meta.filters === 'object' ? (meta.filters as Record<string, unknown>) : {};
  const normalizeList = (value: unknown): string[] => (
    Array.isArray(value)
      ? value.map((item) => String(item || '').trim()).filter(Boolean)
      : []
  );
  const rawWorkspace = String(
    meta.opsWorkspace ||
    meta.ops_workspace ||
    meta.domain ||
    meta.defaultOpsWorkspace ||
    meta.default_ops_workspace ||
    meta.defaultOpsDomain ||
    meta.default_ops_domain ||
    ''
  ).trim();
  const opsWorkspace = toCapabilityOpsDomain(rawWorkspace);
  return {
    businessProfileId: String(meta.businessProfileId || meta.business_profile_id || '').trim() || undefined,
    opsWorkspace,
    opsDomain: opsWorkspace,
    monthKey: String(meta.monthKey || meta.month_key || '').trim() || undefined,
    taskId: String(meta.taskId || meta.task_id || '').trim() || undefined,
    topicId: String(meta.topicId || meta.topic_id || '').trim() || undefined,
    sessionId: String(meta.sessionId || meta.session_id || '').trim() || undefined,
    mode: 'chat',
    modeContext: toCapabilityModeContext(String(meta.modeContext || meta.mode_context || meta.threadType || '').trim()) || undefined,
    filters: {
      statuses: normalizeList(rawFilters.statuses || rawFilters.status),
      assignee: normalizeList(rawFilters.assignee || rawFilters.assignees),
      taskTypes: normalizeList(rawFilters.taskTypes || rawFilters.task_types || rawFilters.type),
      search: String(rawFilters.search || '').trim() || undefined,
    },
  };
}
