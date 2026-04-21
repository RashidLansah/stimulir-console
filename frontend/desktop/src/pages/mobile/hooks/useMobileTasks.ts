import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import apiClient from '@/lib/api/client';
import { capabilitiesApi } from '@/lib/api/capabilities';
import { useBusiness } from '@/lib/business-context';
import { useAuth } from '@/lib/auth/auth-context';
import { buildGovernCapabilityScope } from '@/lib/capabilities/scope';
import { useScopeStore } from '@/lib/stores/scope-store';
import { applyMonthScopeToTasks } from '@/lib/tasks/month-filter';
import type { OpsDomain } from '../MobileOpsShell';
import type { Task } from '@/components/tasks/TaskCard';
import { leadsApi, signalsApi } from '@/lib/api/growth';
import { buildGrowthBoardCards, mapGrowthBoardCardToTask } from '@/lib/growth/board-mapper';
import { growthLaneOrder, type GrowthPipelineLane } from '@/lib/growth/board-mapper';

export type MobileViewMode = 'swipe' | 'list' | 'kanban';

export interface MobileTaskFiltersState {
  status: string[];
  type: string[];
  confidenceRange: [number, number];
}

const DEFAULT_MOBILE_TASK_FILTERS = (): MobileTaskFiltersState => ({
  status: [],
  type: [],
  confidenceRange: [0, 100],
});

function mobileTaskFiltersKey(opsDomain: OpsDomain, activeProfileId?: string): string {
  return `stimulir:mobile_task_filters:v1:${opsDomain}:${activeProfileId || 'none'}`;
}

function sanitizeMobileTaskFilters(value: unknown): MobileTaskFiltersState {
  const fallback = DEFAULT_MOBILE_TASK_FILTERS();
  if (!value || typeof value !== 'object') return fallback;
  const raw = value as Partial<MobileTaskFiltersState>;
  const status = Array.isArray(raw.status)
    ? raw.status.map((item) => String(item || '').trim()).filter(Boolean)
    : fallback.status;
  const type = Array.isArray(raw.type)
    ? raw.type.map((item) => String(item || '').trim()).filter(Boolean)
    : fallback.type;
  const range = Array.isArray(raw.confidenceRange) ? raw.confidenceRange : fallback.confidenceRange;
  const min = Number(range[0]);
  const max = Number(range[1]);
  return {
    status,
    type,
    confidenceRange: [
      Number.isFinite(min) ? Math.max(0, Math.min(100, min)) : fallback.confidenceRange[0],
      Number.isFinite(max) ? Math.max(0, Math.min(100, max)) : fallback.confidenceRange[1],
    ],
  };
}

const FINANCE_DEFAULT_LIST_STATUSES = new Set(['pending', 'approved', 'rejected', 'needs_context']);

function mapTask(raw: any): Task {
  const tags = Array.isArray(raw.tags) ? [...raw.tags] : [];
  return {
    id: raw.id,
    type: raw.task_type,
    summary: raw.summary,
    amount: raw.extracted_data?.amount,
    currency: raw.extracted_data?.currency,
    confidence: raw.confidence_score,
    status: raw.status,
    createdAt: raw.created_at,
    extractedData: raw.extracted_data,
    sourceStatus: raw.source_status || 'active',
    executionMode: raw.execution_mode,
    sessionRecordingUrl: raw.session_recording_url,
    sessionRecordingDuration: raw.session_recording_duration,
    sourceTaskId: raw.source_task_id,
    tags,
    leaseExpiresAt: raw.lease_expires_at,
    leasedBy: raw.leased_by,
    screenshotUrls: raw.screenshot_urls,
    executorType: raw.executor_type,
    executionTimeline: raw.execution_timeline,
  };
}

function isEngineeringTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ?? extracted.operation_domain ?? extracted.domain ?? ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();
  if (rawDomain === 'engineering_ops' || rawDomain === 'engineering') return true;
  if (tagSet.has('engineering_ops') || tagSet.has('engineering')) return true;
  if (taskType === 'developer_task' || taskType.startsWith('engineering_')) return true;
  return false;
}

function isGrowthTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ?? extracted.operation_domain ?? extracted.domain ?? ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();
  if (rawDomain === 'growth_ops' || rawDomain === 'growth') return true;
  if (tagSet.has('growth_ops') || tagSet.has('growth')) return true;
  if (taskType === 'growth_task' || taskType.startsWith('growth_')) return true;
  return false;
}

function isLegalTask(task: Task): boolean {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const rawDomain = (
    extracted.ops_domain ?? extracted.operation_domain ?? extracted.domain ?? ''
  )
    .toString()
    .toLowerCase()
    .trim();
  const tagSet = new Set((task.tags || []).map((tag) => String(tag).toLowerCase().trim()));
  const taskType = String(task.type || '').toLowerCase().trim();
  if (rawDomain === 'legal_ops' || rawDomain === 'legal') return true;
  if (tagSet.has('legal_ops') || tagSet.has('legal')) return true;
  if (taskType === 'companies_house_filing' || taskType.startsWith('legal_')) return true;
  return false;
}

function matchesOpsDomain(task: Task, opsDomain: OpsDomain): boolean {
  if (opsDomain === 'engineering') return isEngineeringTask(task);
  if (opsDomain === 'growth') return isGrowthTask(task);
  if (opsDomain === 'legal') return isLegalTask(task);
  return !isEngineeringTask(task) && !isGrowthTask(task) && !isLegalTask(task);
}

function getKanbanStatus(task: Task): 'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed' | null {
  if (task.status === 'failed') return 'failed';
  if (task.status === 'leased') return 'leased';
  if (task.status === 'completed' || task.status === 'booked') return null;

  const needsContextTag = task.tags?.includes('needs_context');
  const needsReauthTag = task.tags?.includes('needs_reauth');
  // Match desktop semantics: treat all human-intervention tags as Needs Context.
  if (task.status === 'needs_context' || needsContextTag || needsReauthTag) return 'needs_context';
  if (task.status === 'approved') return 'approved';
  if (task.status === 'rejected') return 'rejected';
  if (task.status === 'pending') return 'pending';

  return null;
}

export type MobileFinanceLaneId = 'leased' | 'pending' | 'needs_context' | 'failed' | 'approved' | 'rejected';

export const MOBILE_FINANCE_LANES: Array<{ id: MobileFinanceLaneId; label: string; dot: string }> = [
  { id: 'leased', label: 'Leased', dot: 'bg-blue-500' },
  { id: 'pending', label: 'Pending', dot: 'bg-yellow-500' },
  { id: 'needs_context', label: 'Needs Context', dot: 'bg-amber-600' },
  { id: 'failed', label: 'Failed', dot: 'bg-red-500' },
  { id: 'approved', label: 'Approved', dot: 'bg-emerald-600' },
  { id: 'rejected', label: 'Rejected', dot: 'bg-rose-600' },
];

export type MobileEngineeringLaneId = 'backlog' | 'executing' | 'blocked' | 'completed' | 'failed';
export const MOBILE_ENGINEERING_LANES: Array<{ id: MobileEngineeringLaneId; label: string; dot: string }> = [
  { id: 'backlog', label: 'Backlog', dot: 'bg-yellow-500' },
  { id: 'executing', label: 'Executing', dot: 'bg-blue-500' },
  { id: 'blocked', label: 'Blocked', dot: 'bg-amber-600' },
  { id: 'completed', label: 'Completed', dot: 'bg-emerald-600' },
  { id: 'failed', label: 'Failed', dot: 'bg-red-500' },
];

export const MOBILE_GROWTH_LANES: Array<{ id: GrowthPipelineLane; label: string; dot: string }> = [
  { id: 'signals', label: 'Signals', dot: 'bg-blue-500' },
  { id: 'qualified', label: 'Qualified', dot: 'bg-indigo-500' },
  { id: 'contacted', label: 'Contacted', dot: 'bg-amber-600' },
  { id: 'engaged', label: 'Engaged', dot: 'bg-orange-600' },
  { id: 'demo', label: 'Demo', dot: 'bg-yellow-600' },
  { id: 'converted', label: 'Converted', dot: 'bg-emerald-600' },
  { id: 'lost', label: 'Lost', dot: 'bg-rose-600' },
];

function getGrowthPipelineLaneFromTask(task: Task): GrowthPipelineLane {
  const extracted = (task.extractedData || {}) as Record<string, any>;
  const raw = extracted.growth_stage ?? extracted.stage ?? extracted.funnel_stage ?? extracted.lead_stage;
  const lane = String(raw || '').toLowerCase().trim();
  if (!lane) return 'signals';
  if (growthLaneOrder.includes(lane as GrowthPipelineLane)) return lane as GrowthPipelineLane;
  return 'signals';
}

function getFilterStatus(task: Task, opsDomain: OpsDomain): string {
  if (opsDomain === 'growth') {
    const extracted = (task.extractedData || {}) as Record<string, any>;
    return String(extracted.growth_stage || extracted.stage || 'signals');
  }
  const lane = getKanbanStatus(task);
  if (lane === 'pending' || lane === 'needs_context' || lane === 'approved' || lane === 'rejected') {
    return lane;
  }
  return task.status;
}

export function useMobileTasks({ opsDomain, viewMode }: { opsDomain: OpsDomain; viewMode: MobileViewMode }) {
  const { session } = useAuth();
  const { activeProfile } = useBusiness();
  const monthScope = useScopeStore((s) => s.monthScope);
  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const taskFiltersStorageKey = useMemo(
    () => mobileTaskFiltersKey(opsDomain, activeProfile?.id),
    [activeProfile?.id, opsDomain]
  );

  const [allTasks, setAllTasks] = useState<Task[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [filters, setFilters] = useState<MobileTaskFiltersState>(DEFAULT_MOBILE_TASK_FILTERS);
  const fetchRunRef = useRef(0);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(taskFiltersStorageKey);
      if (!raw) {
        setFilters(DEFAULT_MOBILE_TASK_FILTERS());
        return;
      }
      setFilters(sanitizeMobileTaskFilters(JSON.parse(raw) as unknown));
    } catch {
      setFilters(DEFAULT_MOBILE_TASK_FILTERS());
    }
  }, [taskFiltersStorageKey]);

  useEffect(() => {
    try {
      localStorage.setItem(taskFiltersStorageKey, JSON.stringify(filters));
    } catch {
      // ignore
    }
  }, [filters, taskFiltersStorageKey]);

  const fetchTasks = useCallback(
    async (manual = false) => {
      const runId = fetchRunRef.current + 1;
      fetchRunRef.current = runId;
      const isStale = () => fetchRunRef.current !== runId;
      if (manual) setRefreshing(true);
      try {
        if (opsDomain === 'growth') {
          // Growth ops: render first page fast, lazy-hydrate remaining pages.
          const pageSize = 200;
          const fetchSignalsPage = async (offset: number) => {
            return (
              await signalsApi.list({
                stage: 'signal',
                limit: pageSize,
                offset,
                business_profile_id: activeProfile?.id,
              } as any)
            ) || [];
          };
          const fetchLeadsPage = async (offset: number) => {
            return (
              await leadsApi.list({
                limit: pageSize,
                offset,
                business_profile_id: activeProfile?.id,
              } as any)
            ) || [];
          };

          const mapGrowthRows = (signalsRows: any[], leadsRows: any[]) => {
            const growthTasks = buildGrowthBoardCards(signalsRows || [], leadsRows || []).map(mapGrowthBoardCardToTask);
            return applyMonthScopeToTasks(growthTasks, monthScope, opsDomain);
          };

          const [firstSignals, firstLeads] = await Promise.all([fetchSignalsPage(0), fetchLeadsPage(0)]);
          const scopedGrowth = mapGrowthRows(firstSignals, firstLeads);
          if (isStale()) return;
          setAllTasks(scopedGrowth);
          if (!manual && (firstSignals.length >= pageSize || firstLeads.length >= pageSize)) {
            void (async () => {
              const allSignals = [...firstSignals];
              const allLeads = [...firstLeads];
              let signalOffset = pageSize;
              let leadOffset = pageSize;
              let hasMoreSignals = firstSignals.length >= pageSize;
              let hasMoreLeads = firstLeads.length >= pageSize;

              while (hasMoreSignals || hasMoreLeads) {
                if (isStale()) return;
                const [nextSignals, nextLeads] = await Promise.all([
                  hasMoreSignals ? fetchSignalsPage(signalOffset) : Promise.resolve([]),
                  hasMoreLeads ? fetchLeadsPage(leadOffset) : Promise.resolve([]),
                ]);
                if (hasMoreSignals) {
                  allSignals.push(...nextSignals);
                  hasMoreSignals = nextSignals.length >= pageSize;
                  signalOffset += pageSize;
                }
                if (hasMoreLeads) {
                  allLeads.push(...nextLeads);
                  hasMoreLeads = nextLeads.length >= pageSize;
                  leadOffset += pageSize;
                }
                const merged = mapGrowthRows(allSignals, allLeads);
                if (isStale()) return;
                setAllTasks(merged);
              }
            })().catch(() => {
              // ignore lazy hydration failures
            });
          }
          return;
        }

        // Finance/Engineering: render first page fast, lazy-hydrate remaining pages.
        const pageSize = 200;
        const fetchPage = async (offset: number) => {
          const params: Record<string, any> = { skip: offset, limit: pageSize };
          if (activeProfile?.id) params.business_profile_id = activeProfile.id;
          const resp = await apiClient.get('/api/v1/tasks/', { params });
          return (resp.data || []) as any[];
        };
        const firstRows = await fetchPage(0);
        const sortedFirst: Task[] = firstRows
          .map(mapTask)
          .filter((t: Task) => matchesOpsDomain(t, opsDomain))
          .sort((a: Task, b: Task) => (b.confidence ?? 0) - (a.confidence ?? 0));
        const scoped = applyMonthScopeToTasks(sortedFirst, monthScope, opsDomain);
        if (isStale()) return;
        setAllTasks(scoped);
        if (!manual && firstRows.length >= pageSize) {
          void (async () => {
            const allRows = [...firstRows];
            let offset = pageSize;
            while (true) {
              if (isStale()) return;
              const page = await fetchPage(offset);
              if (!page.length) break;
              allRows.push(...page);
              const sorted: Task[] = allRows
                .map(mapTask)
                .filter((t: Task) => matchesOpsDomain(t, opsDomain))
                .sort((a: Task, b: Task) => (b.confidence ?? 0) - (a.confidence ?? 0));
              const merged = applyMonthScopeToTasks(sorted, monthScope, opsDomain);
              if (isStale()) return;
              setAllTasks(merged);
              if (page.length < pageSize) break;
              offset += pageSize;
            }
          })().catch(() => {
            // ignore lazy hydration failures
          });
        }
      } finally {
        if (!isStale()) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [activeProfile, monthScope, opsDomain]
  );

  useEffect(() => {
    fetchTasks(false).catch(() => {
      setLoading(false);
      setRefreshing(false);
    });
  }, [fetchTasks]);

  useEffect(() => {
    if (!session?.access_token || !activeProfile?.id) return;
    if (opsDomain === 'growth') return;

    const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
    const params = new URLSearchParams({
      business_profile_id: activeProfile.id,
      token: session.access_token,
      poll_interval_ms: '3000',
    });
    const stream = new EventSource(`${API_URL}/api/v1/tasks/events?${params.toString()}`);
    let timer: number | null = null;

    const scheduleRefresh = () => {
      if (timer !== null) return;
      timer = window.setTimeout(() => {
        timer = null;
        void fetchTasks(false);
      }, 350);
    };

    stream.addEventListener('task_event', scheduleRefresh);

    return () => {
      if (timer !== null) {
        window.clearTimeout(timer);
      }
      stream.close();
    };
  }, [activeProfile?.id, fetchTasks, opsDomain, session?.access_token]);

  useEffect(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter((t) => filters.status.includes(getFilterStatus(t, opsDomain)));
    } else if (viewMode === 'swipe') {
      filtered = filtered.filter((t) => t.status === 'pending');
    } else if (viewMode === 'list' && opsDomain === 'finance') {
      filtered = filtered.filter((task) => FINANCE_DEFAULT_LIST_STATUSES.has(getFilterStatus(task, opsDomain)));
    }

    if (filters.type.length > 0) {
      filtered = filtered.filter((t) => filters.type.includes(t.type));
    }

    filtered = filtered.filter((t) => {
      const c = t.confidence ?? 0;
      return c >= filters.confidenceRange[0] && c <= filters.confidenceRange[1];
    });

    setTasks(filtered);
  }, [allTasks, filters, viewMode]);

  const laneCounts = useMemo(() => {
    const counts: Record<string, number> = {
      pending: 0,
      needs_context: 0,
      approved: 0,
      rejected: 0,
      leased: 0,
      failed: 0,
    };
    if (opsDomain === 'growth') {
      // Growth uses pipeline stages; keep pending-like counters empty.
      return counts as Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', number>;
    }
    for (const t of allTasks) {
      const lane = getKanbanStatus(t);
      if (!lane) continue;
      counts[lane] = (counts[lane] || 0) + 1;
    }
    return counts as Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', number>;
  }, [allTasks]);

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = {
      pending: 0,
      needs_context: 0,
      approved: 0,
      rejected: 0,
      leased: 0,
      failed: 0,
    };
    if (opsDomain === 'growth') return counts;
    for (const t of allTasks) {
      const lane = getKanbanStatus(t);
      if (!lane) continue;
      counts[lane] = (counts[lane] || 0) + 1;
    }
    return counts;
  }, [allTasks, opsDomain]);

  const groupedLanes = useMemo(() => {
    const groups: Record<string, Task[]> = {};
    for (const lane of MOBILE_FINANCE_LANES) groups[lane.id] = [];
    for (const t of allTasks) {
      const lane = getKanbanStatus(t);
      if (!lane) continue;
      groups[lane] = groups[lane] || [];
      groups[lane].push(t);
    }
    return groups as Record<'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed', Task[]>;
  }, [allTasks]);

  const board = useMemo(() => {
    if (opsDomain === 'engineering') {
      const groups: Record<MobileEngineeringLaneId, Task[]> = {
        backlog: [],
        executing: [],
        blocked: [],
        completed: [],
        failed: [],
      };
      for (const t of allTasks) {
        const lane = getKanbanStatus(t);
        if (lane === 'pending') groups.backlog.push(t);
        else if (lane === 'leased') groups.executing.push(t);
        else if (lane === 'needs_context') groups.blocked.push(t);
        else if (lane === 'approved') groups.completed.push(t);
        else if (lane === 'failed') groups.failed.push(t);
      }
      const counts: Record<MobileEngineeringLaneId, number> = {
        backlog: groups.backlog.length,
        executing: groups.executing.length,
        blocked: groups.blocked.length,
        completed: groups.completed.length,
        failed: groups.failed.length,
      };
      return { lanes: MOBILE_ENGINEERING_LANES, groups, counts };
    }

    if (opsDomain === 'growth') {
      const groups = growthLaneOrder.reduce(
        (acc, lane) => ({ ...acc, [lane]: [] as Task[] }),
        {} as Record<GrowthPipelineLane, Task[]>
      );
      for (const t of allTasks) {
        const lane = getGrowthPipelineLaneFromTask(t);
        groups[lane].push(t);
      }
      const counts = growthLaneOrder.reduce(
        (acc, lane) => ({ ...acc, [lane]: groups[lane].length }),
        {} as Record<GrowthPipelineLane, number>
      );
      return { lanes: MOBILE_GROWTH_LANES, groups, counts };
    }

    // finance
    const groups = MOBILE_FINANCE_LANES.reduce(
      (acc, lane) => ({ ...acc, [lane.id]: [] as Task[] }),
      {} as Record<MobileFinanceLaneId, Task[]>
    );
    for (const t of allTasks) {
      const lane = getKanbanStatus(t);
      if (!lane) continue;
      groups[lane as MobileFinanceLaneId].push(t);
    }
    const counts = MOBILE_FINANCE_LANES.reduce(
      (acc, lane) => ({ ...acc, [lane.id]: groups[lane.id].length }),
      {} as Record<MobileFinanceLaneId, number>
    );
    return { lanes: MOBILE_FINANCE_LANES, groups, counts };
  }, [allTasks, opsDomain]);

  const attentionCounts = useMemo(() => {
    // Mobile header only shows Pending + Context (needs_context)
    if (opsDomain === 'growth') {
      // Growth pipeline items are all actionable in mobile; treat as Pending.
      return {
        pending: allTasks.length,
        needs_context: 0,
      };
    }
    return {
      pending: statusCounts.pending || 0,
      needs_context: statusCounts.needs_context || 0,
    };
  }, [allTasks.length, opsDomain, statusCounts.needs_context, statusCounts.pending]);

  const updateTaskStatus = useCallback(async (taskId: string, newStatus: Task['status']) => {
    const task = allTasks.find((t) => t.id === taskId);
    if (!task) return;
    const old = task.status;

    setAllTasks((prev) => prev.map((t) => (t.id === taskId ? { ...t, status: newStatus } : t)));

    try {
      if (newStatus === 'approved' || newStatus === 'rejected' || newStatus === 'pending' || newStatus === 'needs_context') {
        const key =
          newStatus === 'approved'
            ? 'approve_task'
            : newStatus === 'rejected'
              ? 'reject_task'
              : newStatus === 'pending'
                ? 'requeue_task'
                : 'request_context';
        const response = await capabilitiesApi.execute({
          key,
          scope: buildGovernCapabilityScope({
            businessProfileId: activeProfile?.id,
            opsDomain,
            monthKey,
            taskId,
            modeContext: viewMode,
            filters,
          }),
          args:
            newStatus === 'needs_context'
              ? {
                  taskId,
                  message:
                    opsDomain === 'engineering'
                      ? 'Human review or missing implementation context is required before the agent can continue.'
                      : 'Additional context is required before the agent can continue.',
                }
              : { taskId },
          confirmed: true,
        });
        const nextTask = response.result.data?.task as Task | undefined;
        if (nextTask?.id === taskId) {
          setAllTasks((prev) => prev.map((item) => (item.id === taskId ? nextTask : item)));
        }
      } else {
        const payload: any = { status: newStatus };
        await apiClient.put(`/api/v1/tasks/${taskId}`, payload);
      }
    } catch {
      setAllTasks((prev) => prev.map((t) => (t.id === taskId ? { ...t, status: old } : t)));
    }
  }, [activeProfile?.id, allTasks, filters, monthKey, opsDomain, viewMode]);

  const skipTask = useCallback((taskId: string) => {
    // Pure client-side: move to the end of current queue (like desktop swipe).
    setTasks((prev) => {
      const idx = prev.findIndex((t) => t.id === taskId);
      if (idx < 0) return prev;
      const task = prev[idx];
      const rest = prev.filter((t) => t.id !== taskId);
      return [...rest, task];
    });
  }, []);

  const currentTask = tasks[0] || null;

  return {
    monthKey,
    loading,
    refreshing,
    tasks,
    allTasks,
    currentTask,
    laneCounts,
    statusCounts,
    attentionCounts,
    groupedLanes,
    board,
    filters,
    setFilters,
    fetchTasks,
    updateTaskStatus,
    skipTask,
  };
}
