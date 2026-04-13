import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import EventSource from 'react-native-sse';

import {
  dismissGrowthSignal,
  executeCapability,
  fetchTasksPage,
  fetchGrowthLeadsPage,
  fetchGrowthSignalsPage,
  qualifyGrowthSignal,
  unqualifyGrowthLead,
  updateGrowthLeadStage,
  updateTaskStatus as updateNativeTaskStatus,
} from '../lib/api';
import { API_URL } from '../lib/config';
import { buildGovernCapabilityScope } from '../lib/capabilities';
import {
  buildGrowthBoardCards,
  growthLaneOrder,
  mapGrowthBoardCardToTask,
  type GrowthPipelineLane,
} from '../lib/growth-board-mapper';
import type { OpsDomain } from '../lib/ops-domain';
import { matchesOpsDomain } from '../lib/ops-domain';
import { readBootstrapTaskPage } from '../lib/ops/bootstrap-cache';
import { fixturesEnabled, getFixtureTasks } from '../lib/parity-fixtures';
import { useAuth } from '../state/auth';
import { monthScopeKey, type MonthScope } from '../state/month-scope';
import type { GrowthLead, GrowthSignal, Task } from '../types/api';

export type MobileViewMode = 'swipe' | 'list' | 'board';
export type { MonthScope } from '../state/month-scope';

export interface MobileTaskFiltersState {
  status: string[];
  type: string[];
  confidenceRange: [number, number];
}

export type MobileFinanceLaneId = 'leased' | 'pending' | 'needs_context' | 'failed' | 'approved' | 'rejected';
export type MobileEngineeringLaneId = 'backlog' | 'executing' | 'blocked' | 'completed' | 'failed';

export const MOBILE_FINANCE_LANES: Array<{ id: MobileFinanceLaneId; label: string; dot: string }> = [
  { id: 'leased', label: 'Leased', dot: '#3b82f6' },
  { id: 'pending', label: 'Pending', dot: '#f59e0b' },
  { id: 'needs_context', label: 'Needs Context', dot: '#d97706' },
  { id: 'failed', label: 'Failed', dot: '#ef4444' },
  { id: 'approved', label: 'Approved', dot: '#16a34a' },
  { id: 'rejected', label: 'Rejected', dot: '#e11d48' },
];

export const MOBILE_ENGINEERING_LANES: Array<{ id: MobileEngineeringLaneId; label: string; dot: string }> = [
  { id: 'backlog', label: 'Backlog', dot: '#f59e0b' },
  { id: 'executing', label: 'Executing', dot: '#3b82f6' },
  { id: 'blocked', label: 'Blocked', dot: '#d97706' },
  { id: 'completed', label: 'Completed', dot: '#16a34a' },
  { id: 'failed', label: 'Failed', dot: '#ef4444' },
];

export const MOBILE_GROWTH_LANES: Array<{ id: GrowthPipelineLane; label: string; dot: string }> = [
  { id: 'signals', label: 'Signals', dot: '#3b82f6' },
  { id: 'qualified', label: 'Qualified', dot: '#6366f1' },
  { id: 'contacted', label: 'Contacted', dot: '#d97706' },
  { id: 'engaged', label: 'Engaged', dot: '#ea580c' },
  { id: 'demo', label: 'Demo', dot: '#ca8a04' },
  { id: 'converted', label: 'Converted', dot: '#16a34a' },
  { id: 'lost', label: 'Lost', dot: '#e11d48' },
];

function filterTasksByMonth(tasks: Task[], monthScope: MonthScope): Task[] {
  return tasks.filter((task) => {
    const date = new Date(task.created_at || '');
    if (Number.isNaN(date.getTime())) return false;
    return date.getFullYear() === monthScope.year && date.getMonth() + 1 === monthScope.month;
  });
}

function getKanbanStatus(task: Task): 'pending' | 'needs_context' | 'approved' | 'rejected' | 'leased' | 'failed' | null {
  const status = String(task.status || '').toLowerCase().trim();
  const tags = Array.isArray(task.tags) ? task.tags.map((t) => String(t).toLowerCase().trim()) : [];

  if (status === 'failed') return 'failed';
  if (status === 'leased') return 'leased';
  if (status === 'needs_context' || tags.includes('needs_context') || tags.includes('needs_reauth') || status === 'needs_human') {
    return 'needs_context';
  }
  if (status === 'approved') return 'approved';
  if (status === 'rejected') return 'rejected';
  if (status === 'pending') return 'pending';
  return null;
}

function getGrowthPipelineLaneFromTask(task: Task): GrowthPipelineLane {
  const extracted = (task.extracted_data || {}) as Record<string, unknown>;
  const raw = String(extracted.growth_stage || extracted.stage || '').toLowerCase().trim();
  if (!raw) return 'signals';
  if (growthLaneOrder.includes(raw as GrowthPipelineLane)) return raw as GrowthPipelineLane;
  return 'signals';
}

function getFilterStatus(task: Task, opsDomain: OpsDomain): string {
  if (opsDomain === 'growth') {
    const extracted = (task.extracted_data || {}) as Record<string, unknown>;
    return String(extracted.growth_stage || extracted.stage || 'signals').toLowerCase();
  }
  const lane = getKanbanStatus(task);
  if (lane === 'pending' || lane === 'needs_context' || lane === 'approved' || lane === 'rejected' || lane === 'failed') {
    return lane;
  }
  return String(task.status || '').toLowerCase();
}

function filterTasksBySelectedProfile(tasks: Task[], selectedProfileId: string | null): Task[] {
  if (!selectedProfileId) return tasks;
  const withProfile = tasks.filter((task) => typeof task.business_profile_id === 'string' && task.business_profile_id.length > 0);
  if (withProfile.length === 0) return tasks;
  return withProfile.filter((task) => task.business_profile_id === selectedProfileId);
}

function buildGrowthTasks(
  signals: GrowthSignal[],
  leads: GrowthLead[],
  workspaceProfileId: string,
  month: MonthScope
): Task[] {
  const growthTasks = buildGrowthBoardCards(signals || [], leads || []).map(mapGrowthBoardCardToTask);
  const profileScoped = filterTasksBySelectedProfile(growthTasks, workspaceProfileId);
  return filterTasksByMonth(profileScoped, month);
}

export function useMobileOpsTasks(params: {
  opsDomain: OpsDomain;
  selectedProfileId: string | null;
  profilesLoading?: boolean;
  viewMode: MobileViewMode;
  monthScope: MonthScope;
  enabled?: boolean;
}) {
  const { opsDomain, selectedProfileId, profilesLoading = false, viewMode, monthScope, enabled = true } = params;
  const { session } = useAuth();

  const [allTasks, setAllTasks] = useState<Task[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(enabled);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refreshVersionRef = useRef(0);

  const [filters, setFilters] = useState<MobileTaskFiltersState>({
    status: [],
    type: [],
    confidenceRange: [0, 100],
  });

  const refresh = useCallback(
    async (manual = false) => {
      if (!enabled) {
        setAllTasks([]);
        setTasks([]);
        setLoading(false);
        setRefreshing(false);
        setError(null);
        return;
      }
      const refreshVersion = ++refreshVersionRef.current;
      const isStale = () => refreshVersion !== refreshVersionRef.current;
      if (!manual) setLoading(true);
      if (manual) setRefreshing(true);
      setError(null);

      try {
        const workspaceProfileId = selectedProfileId;

        if (opsDomain !== 'growth') {
          if (profilesLoading && !workspaceProfileId) {
            setAllTasks([]);
            return;
          }
          if (!workspaceProfileId) {
            setAllTasks([]);
            setError('Select a business profile to load workspace tasks');
            return;
          }
        }

        if (fixturesEnabled) {
          setAllTasks(filterTasksBySelectedProfile(getFixtureTasks(opsDomain), workspaceProfileId));
          return;
        }

        if (opsDomain === 'growth') {
          if (profilesLoading && !workspaceProfileId) {
            setAllTasks([]);
            return;
          }
          if (!workspaceProfileId) {
            setAllTasks([]);
            setError('Select a business profile to load workspace tasks');
            return;
          }
          const pageSize = 200;
          const [initialSignals, initialLeads] = await Promise.all([
            fetchGrowthSignalsPage({
              stage: 'signal',
              limit: pageSize,
              offset: 0,
              businessProfileId: workspaceProfileId,
            }),
            fetchGrowthLeadsPage({
              limit: pageSize,
              offset: 0,
              businessProfileId: workspaceProfileId,
            }),
          ]);

          const allSignals = [...(initialSignals || [])];
          const allLeads = [...(initialLeads || [])];
          if (isStale()) return;
          setAllTasks(buildGrowthTasks(allSignals, allLeads, workspaceProfileId, monthScope));

          const hydrateRemaining = async () => {
            let signalOffset = pageSize;
            let leadOffset = pageSize;
            let hasMoreSignals = (initialSignals || []).length >= pageSize;
            let hasMoreLeads = (initialLeads || []).length >= pageSize;

            while (hasMoreSignals || hasMoreLeads) {
              if (isStale()) return;
              const [nextSignals, nextLeads] = await Promise.all([
                hasMoreSignals
                  ? fetchGrowthSignalsPage({
                      stage: 'signal',
                      limit: pageSize,
                      offset: signalOffset,
                      businessProfileId: workspaceProfileId,
                    })
                  : Promise.resolve([] as GrowthSignal[]),
                hasMoreLeads
                  ? fetchGrowthLeadsPage({
                      limit: pageSize,
                      offset: leadOffset,
                      businessProfileId: workspaceProfileId,
                    })
                  : Promise.resolve([] as GrowthLead[]),
              ]);

              if (isStale()) return;
              if (nextSignals.length > 0) {
                allSignals.push(...nextSignals);
              }
              if (nextLeads.length > 0) {
                allLeads.push(...nextLeads);
              }
              setAllTasks(buildGrowthTasks(allSignals, allLeads, workspaceProfileId, monthScope));

              hasMoreSignals = nextSignals.length >= pageSize;
              hasMoreLeads = nextLeads.length >= pageSize;
              if (hasMoreSignals) signalOffset += pageSize;
              if (hasMoreLeads) leadOffset += pageSize;
            }
          };

          void hydrateRemaining().catch(() => undefined);
          return;
        }

        const pageSize = 200;
        const currentMonthKey = monthScopeKey(monthScope);
        const cachedBootstrapPage = manual
          ? null
          : await readBootstrapTaskPage(workspaceProfileId as string, opsDomain, currentMonthKey);

        let rows: Task[] = [];
        let nextSkip = 0;
        let hasMore = false;
        if (cachedBootstrapPage?.items?.length) {
          rows = [...cachedBootstrapPage.items];
          nextSkip = Number(cachedBootstrapPage.next_skip ?? cachedBootstrapPage.returned ?? rows.length);
          hasMore = Boolean(cachedBootstrapPage.has_more);
        } else {
          const firstPage = await fetchTasksPage({
            skip: 0,
            limit: pageSize,
            businessProfileId: workspaceProfileId as string,
          });
          rows = [...(firstPage || [])];
          nextSkip = rows.length;
          hasMore = rows.length >= pageSize;
        }

        if (isStale()) return;
        const scoped = rows
          .filter((task) => matchesOpsDomain(task, opsDomain))
          .sort((a, b) => (b.confidence_score || 0) - (a.confidence_score || 0));
        const monthScoped = opsDomain === 'finance' ? filterTasksByMonth(scoped, monthScope) : scoped;
        setAllTasks(monthScoped);

        if (hasMore) {
          const hydrateRemaining = async () => {
            let skip = Math.max(0, nextSkip);
            while (true) {
              if (isStale()) return;
              const page = await fetchTasksPage({
                skip,
                limit: pageSize,
                businessProfileId: workspaceProfileId as string,
              });
              if (!page || page.length === 0) return;

              rows.push(...page);
              const merged = rows
                .filter((task) => matchesOpsDomain(task, opsDomain))
                .sort((a, b) => (b.confidence_score || 0) - (a.confidence_score || 0));
              const monthScopedMerged = opsDomain === 'finance' ? filterTasksByMonth(merged, monthScope) : merged;
              if (isStale()) return;
              setAllTasks(monthScopedMerged);

              if (page.length < pageSize) return;
              skip += page.length;
            }
          };
          void hydrateRemaining().catch(() => undefined);
        }
      } catch (err: any) {
        setError(err?.message || 'Failed to load tasks');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [enabled, monthScope, opsDomain, profilesLoading, selectedProfileId]
  );

  useEffect(() => {
    if (!enabled) {
      refreshVersionRef.current += 1;
      setAllTasks([]);
      setTasks([]);
      setLoading(false);
      setRefreshing(false);
      setError(null);
      return;
    }
    void refresh(false);
  }, [enabled, refresh]);

  useEffect(() => {
    return () => {
      refreshVersionRef.current += 1;
    };
  }, []);

  useEffect(() => {
    if (!enabled || !session?.access_token || !selectedProfileId || opsDomain === 'growth') return;
    if (fixturesEnabled) return;

    const params = new URLSearchParams({
      business_profile_id: selectedProfileId,
      token: session.access_token,
      poll_interval_ms: '1400',
    });
    const stream = new EventSource<'task_event'>(`${API_URL}/api/v1/tasks/events?${params.toString()}`, {
      withCredentials: false,
    });
    let timer: ReturnType<typeof setTimeout> | null = null;

    const scheduleRefresh = () => {
      if (timer) return;
      timer = setTimeout(() => {
        timer = null;
        void refresh(false);
      }, 350);
    };

    stream.addEventListener('task_event', scheduleRefresh);
    stream.addEventListener('error', () => undefined);

    return () => {
      if (timer) clearTimeout(timer);
      stream.removeAllEventListeners();
      stream.close();
    };
  }, [enabled, opsDomain, refresh, selectedProfileId, session?.access_token]);

  useEffect(() => {
    let filtered = [...allTasks];

    if (filters.status.length > 0) {
      filtered = filtered.filter((task) => filters.status.includes(getFilterStatus(task, opsDomain)));
    } else if (viewMode === 'swipe') {
      filtered = filtered.filter((task) => String(task.status || '').toLowerCase() === 'pending');
    }

    if (filters.type.length > 0) {
      const typeSet = new Set(filters.type.map((t) => String(t).toLowerCase()));
      filtered = filtered.filter((task) => typeSet.has(String(task.task_type || '').toLowerCase()));
    }

    filtered = filtered.filter((task) => {
      const confidence = typeof task.confidence_score === 'number' ? task.confidence_score : 0;
      return confidence >= filters.confidenceRange[0] && confidence <= filters.confidenceRange[1];
    });

    setTasks(filtered);
  }, [allTasks, filters, opsDomain, viewMode]);

  const laneCounts = useMemo(() => {
    const counts: Record<string, number> = {
      pending: 0,
      needs_context: 0,
      approved: 0,
      rejected: 0,
      leased: 0,
      failed: 0,
    };

    if (opsDomain === 'growth') return counts;

    for (const task of allTasks) {
      const lane = getKanbanStatus(task);
      if (!lane) continue;
      counts[lane] = (counts[lane] || 0) + 1;
    }

    return counts;
  }, [allTasks, opsDomain]);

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

    for (const task of allTasks) {
      const lane = getKanbanStatus(task);
      if (!lane) continue;
      counts[lane] = (counts[lane] || 0) + 1;
    }

    return counts;
  }, [allTasks, opsDomain]);

  const board = useMemo(() => {
    if (opsDomain === 'engineering') {
      const groups: Record<MobileEngineeringLaneId, Task[]> = {
        backlog: [],
        executing: [],
        blocked: [],
        completed: [],
        failed: [],
      };

      for (const task of allTasks) {
        const lane = getKanbanStatus(task);
        if (lane === 'pending') groups.backlog.push(task);
        else if (lane === 'leased') groups.executing.push(task);
        else if (lane === 'needs_context') groups.blocked.push(task);
        else if (lane === 'approved') groups.completed.push(task);
        else if (lane === 'failed') groups.failed.push(task);
      }

      const counts: Record<MobileEngineeringLaneId, number> = {
        backlog: groups.backlog.length,
        executing: groups.executing.length,
        blocked: groups.blocked.length,
        completed: groups.completed.length,
        failed: groups.failed.length,
      };

      return {
        lanes: MOBILE_ENGINEERING_LANES,
        groups,
        counts,
      };
    }

    if (opsDomain === 'growth') {
      const groups = growthLaneOrder.reduce(
        (acc, lane) => ({ ...acc, [lane]: [] as Task[] }),
        {} as Record<GrowthPipelineLane, Task[]>
      );

      for (const task of allTasks) {
        const lane = getGrowthPipelineLaneFromTask(task);
        groups[lane].push(task);
      }

      const counts = growthLaneOrder.reduce(
        (acc, lane) => ({ ...acc, [lane]: groups[lane].length }),
        {} as Record<GrowthPipelineLane, number>
      );

      return {
        lanes: MOBILE_GROWTH_LANES,
        groups,
        counts,
      };
    }

    const groups = MOBILE_FINANCE_LANES.reduce(
      (acc, lane) => ({ ...acc, [lane.id]: [] as Task[] }),
      {} as Record<MobileFinanceLaneId, Task[]>
    );

    for (const task of allTasks) {
      const lane = getKanbanStatus(task);
      if (!lane) continue;
      groups[lane as MobileFinanceLaneId].push(task);
    }

    const counts = MOBILE_FINANCE_LANES.reduce(
      (acc, lane) => ({ ...acc, [lane.id]: groups[lane.id].length }),
      {} as Record<MobileFinanceLaneId, number>
    );

    return {
      lanes: MOBILE_FINANCE_LANES,
      groups,
      counts,
    };
  }, [allTasks, opsDomain]);

  const attentionCounts = useMemo(() => {
    if (opsDomain === 'growth') {
      const growthCounts = board.counts as Record<GrowthPipelineLane, number>;
      return {
        pending: growthCounts.signals || 0,
        needs_context: growthCounts.qualified || 0,
      };
    }

    return {
      pending: statusCounts.pending || 0,
      needs_context: statusCounts.needs_context || 0,
    };
  }, [board.counts, opsDomain, statusCounts.needs_context, statusCounts.pending]);

  const updateTaskStatus = useCallback(
    async (taskId: string, newStatus: string): Promise<boolean> => {
      const prev = allTasks.find((task) => task.id === taskId) || null;
      if (!prev) return false;

      setAllTasks((current) => current.map((task) => (task.id === taskId ? { ...task, status: newStatus } : task)));

      try {
        if (!fixturesEnabled) {
          if (taskId.startsWith('growth-signal:')) {
            const signalId = taskId.split(':')[1] || '';
            if (newStatus === 'approved') {
              await qualifyGrowthSignal(signalId, selectedProfileId);
              await refresh(false);
              return true;
            }
            if (newStatus === 'rejected') {
              await dismissGrowthSignal(signalId, undefined, selectedProfileId);
              await refresh(false);
              return true;
            }
            await refresh(false);
            return true;
          }

          if (taskId.startsWith('growth-lead:')) {
            const leadId = taskId.split(':')[1] || '';
            if (newStatus === 'approved') {
              await updateGrowthLeadStage({ id: leadId, stage: 'converted', businessProfileId: selectedProfileId });
              await refresh(false);
              return true;
            }
            if (newStatus === 'rejected') {
              await unqualifyGrowthLead(leadId, selectedProfileId);
              await refresh(false);
              return true;
            }
            await refresh(false);
            return true;
          }

          const verifiedAt =
            newStatus === 'approved' || newStatus === 'rejected'
              ? new Date().toISOString()
              : newStatus === 'pending'
                ? null
                : undefined;
          if (newStatus === 'approved' || newStatus === 'rejected' || newStatus === 'pending' || newStatus === 'needs_context') {
            const key =
              newStatus === 'approved'
                ? 'approve_task'
                : newStatus === 'rejected'
                  ? 'reject_task'
                  : newStatus === 'pending'
                    ? 'requeue_task'
                    : 'request_context';
            const response = await executeCapability({
              key,
              scope: buildGovernCapabilityScope({
                businessProfileId: selectedProfileId,
                opsDomain,
                monthKey: monthScopeKey(monthScope),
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
            const nextTask = response.result?.data?.task as Task | undefined;
            if (nextTask?.id === taskId) {
              setAllTasks((current) => current.map((task) => (task.id === taskId ? nextTask : task)));
            }
          } else {
            await updateNativeTaskStatus({ taskId, status: newStatus, verifiedAt });
          }
        }

        return true;
      } catch {
        setAllTasks((current) => current.map((task) => (task.id === taskId ? prev : task)));
        return false;
      }
    },
    [allTasks, filters, monthScope, opsDomain, refresh, selectedProfileId, viewMode]
  );

  const skipTask = useCallback((taskId: string) => {
    setTasks((current) => {
      const index = current.findIndex((task) => task.id === taskId);
      if (index < 0) return current;
      const task = current[index];
      const rest = current.filter((item) => item.id !== taskId);
      return [...rest, task];
    });
  }, []);

  const currentTask = tasks[0] || null;

  return {
    loading,
    refreshing,
    error,
    tasks,
    allTasks,
    currentTask,
    filters,
    setFilters,
    laneCounts,
    statusCounts,
    attentionCounts,
    board,
    refresh,
    updateTaskStatus,
    skipTask,
  };
}
