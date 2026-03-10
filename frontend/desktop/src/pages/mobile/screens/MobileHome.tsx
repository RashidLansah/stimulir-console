import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Filter, RefreshCw, ChevronDown, List, Columns3, Layers, CheckSquare, Square, X, Building2, Check, Zap } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { cn } from '@/lib/utils';
import { useBusiness } from '@/lib/business-context';
import { useScopeStore } from '@/lib/stores/scope-store';
import apiClient from '@/lib/api/client';
import { useToast } from '@/components/ui/toaster';
import type { OpsDomain } from '../MobileOpsShell';
import { MobileSegmentedControl } from '../components/MobileSegmentedControl';
import { MobileFilterSheet } from '../components/MobileFilterSheet';
import { MobileActionBar } from '../components/MobileActionBar';
import { useMobileTasks, type MobileViewMode } from '../hooks/useMobileTasks';
import { useMobileBasePath } from '../MobileNavContext';
import { SwipeArea } from '@/components/tasks/SwipeArea';
import type { Task } from '@/components/tasks/TaskCard';
import { TaskCardMini } from '@/components/tasks/TaskCardMini';
import { leadsApi, signalsApi } from '@/lib/api/growth';
import type { PipelineStage } from '@/lib/types/growth';
import { useBusinessAiAccess, type OpsWorkspace } from '@/lib/hooks/useBusinessAiAccess';
import { Badge } from '@/components/ui/badge';

interface IntegrationConnectionSummary {
  id: string;
  provider?: string | null;
  source?: string | null;
  status?: string | null;
}

function monthLabel(monthKey: string) {
  const [yy, mm] = monthKey.split('-').map((v) => Number(v));
  const d = new Date(yy || 2026, Math.max(0, (mm || 1) - 1), 1);
  return d.toLocaleString(undefined, { month: 'short', year: 'numeric' });
}

function toMini(task: Task) {
  return {
    id: task.id,
    type: String(task.type || ''),
    summary: task.summary,
    amount: task.amount,
    currency: task.currency,
    confidence: task.confidence,
    status: task.status,
    createdAt: task.createdAt,
    extractedData: task.extractedData,
  } as any;
}

export function MobileHome({ opsDomain }: { opsDomain: OpsDomain }) {
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { activeProfile, profiles, setActiveProfile } = useBusiness();
  const { addToast } = useToast();
  const { availableWorkspaceDomains, getFeature, getWorkspace } = useBusinessAiAccess();
  const monthScope = useScopeStore((s) => s.monthScope);
  const setMonthScope = useScopeStore((s) => s.setMonthScope);

  const [viewMode, setViewMode] = useState<MobileViewMode>(opsDomain === 'engineering' || opsDomain === 'growth' ? 'kanban' : 'swipe');
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [selectionMode, setSelectionMode] = useState(false);
  const [growthMoveOpen, setGrowthMoveOpen] = useState(false);
  const [businessOpen, setBusinessOpen] = useState(false);
  const [monthOpen, setMonthOpen] = useState(false);
  const [leasedLaneSyncing, setLeasedLaneSyncing] = useState(false);
  const longPressTimerRef = useRef<number | null>(null);
  const ignoreNextClickRef = useRef(false);
  const viewModeStorageKey = useMemo(
    () => `stimulir:mobile_home_view_mode:v1:${opsDomain}:${activeProfile?.id || 'none'}`,
    [activeProfile?.id, opsDomain]
  );

  const {
    monthKey,
    loading,
    refreshing,
    currentTask,
    tasks,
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
  } = useMobileTasks({ opsDomain, viewMode });

  const stats = useMemo(() => {
    if (opsDomain === 'engineering') {
      return [
        { id: 'pending', label: 'Backlog', value: attentionCounts.pending || 0, tone: 'bg-yellow-100 text-yellow-900 border-yellow-200' },
        { id: 'needs_context', label: 'Blocked', value: attentionCounts.needs_context || 0, tone: 'bg-amber-100 text-amber-900 border-amber-200' },
      ];
    }

    if (opsDomain === 'growth') {
      const counts = (board?.counts || {}) as Record<string, number>;
      return [
        { id: 'signals', label: 'Signals', value: counts.signals || 0, tone: 'bg-blue-100 text-blue-900 border-blue-200' },
        { id: 'qualified', label: 'Qualified', value: counts.qualified || 0, tone: 'bg-indigo-100 text-indigo-900 border-indigo-200' },
      ];
    }

    return [
      { id: 'pending', label: 'Pending', value: attentionCounts.pending || 0, tone: 'bg-yellow-100 text-yellow-900 border-yellow-200' },
      { id: 'needs_context', label: 'Context', value: attentionCounts.needs_context || 0, tone: 'bg-[hsl(var(--accent,28_30%_95%))] text-primary border-primary/20' },
    ];
  }, [attentionCounts.needs_context, attentionCounts.pending, board, opsDomain]);

  const handleSwipe = async (taskId: string, direction: 'left' | 'right' | 'up' | 'down') => {
    if (direction === 'up') {
      skipTask(taskId);
      return;
    }
    if (direction === 'down') {
      navigate(`${basePath}/task/${taskId}?ask=1`);
      return;
    }
    if (direction === 'left') {
      await updateTaskStatus(taskId, 'rejected');
      return;
    }
    if (direction === 'right') {
      await updateTaskStatus(taskId, 'approved');
      return;
    }
  };

  const toggleSelected = (taskId: string) => {
    setSelectionMode(true);
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      if (next.size === 0) setSelectionMode(false);
      return next;
    });
  };

  const clearSelection = () => {
    setSelectedIds(new Set());
    setSelectionMode(false);
  };

  const selectAllVisible = () => {
    setSelectionMode(true);
    setSelectedIds(new Set(tasks.map((t) => t.id)));
  };

  const startLongPress = (taskId: string) => {
    if (longPressTimerRef.current) window.clearTimeout(longPressTimerRef.current);
    longPressTimerRef.current = window.setTimeout(() => {
      ignoreNextClickRef.current = true;
      setSelectionMode(true);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.add(taskId);
        return next;
      });
    }, 420);
  };

  const cancelLongPress = () => {
    if (!longPressTimerRef.current) return;
    window.clearTimeout(longPressTimerRef.current);
    longPressTimerRef.current = null;
  };

  const bulkApprove = async () => {
    const ids = Array.from(selectedIds);
    for (const id of ids) {
      // eslint-disable-next-line no-await-in-loop
      await updateTaskStatus(id, 'approved');
    }
    clearSelection();
  };

  const bulkReject = async () => {
    const ids = Array.from(selectedIds);
    for (const id of ids) {
      // eslint-disable-next-line no-await-in-loop
      await updateTaskStatus(id, 'rejected');
    }
    clearSelection();
  };

  const selectedTasks = useMemo(() => {
    if (viewMode !== 'list' || selectedIds.size === 0) return [] as Task[];
    const sel = new Set(selectedIds);
    return tasks.filter((t) => sel.has(t.id));
  }, [selectedIds, tasks, viewMode]);

  const growthSelected = useMemo(() => {
    const leads: Array<{ taskId: string; leadId: string }> = [];
    const signals: Array<{ taskId: string; signalId: string }> = [];
    for (const t of selectedTasks) {
      const extracted = (t.extractedData || {}) as Record<string, any>;
      const entityType = String(extracted.growth_entity_type || '').toLowerCase();
      const entityId = String(extracted.growth_entity_id || '').trim();
      if (!entityType || !entityId) continue;
      if (entityType === 'lead') leads.push({ taskId: t.id, leadId: entityId });
      if (entityType === 'signal') signals.push({ taskId: t.id, signalId: entityId });
    }
    return { leads, signals };
  }, [selectedTasks]);

  const growthStageOptions: Array<{ stage: PipelineStage; label: string }> = useMemo(
    () => [
      { stage: 'signal', label: 'Signals' },
      { stage: 'qualified', label: 'Qualified' },
      { stage: 'contacted', label: 'Contacted' },
      { stage: 'engaged', label: 'Engaged' },
      { stage: 'demo', label: 'Demo' },
      { stage: 'converted', label: 'Converted' },
      { stage: 'lost', label: 'Lost' },
    ],
    []
  );

  const bulkDismissSignals = async () => {
    const ids = growthSelected.signals.map((s) => s.signalId);
    for (const id of ids) {
      // eslint-disable-next-line no-await-in-loop
      await signalsApi.dismiss(id);
    }
    clearSelection();
    await fetchTasks(true);
  };

  const bulkMoveLeadsToStage = async (stage: PipelineStage) => {
    const ids = growthSelected.leads.map((l) => l.leadId);
    for (const id of ids) {
      // eslint-disable-next-line no-await-in-loop
      await leadsApi.updateStage(id, { stage });
    }
    setGrowthMoveOpen(false);
    clearSelection();
    await fetchTasks(true);
  };

  const syncLeasedLane = async () => {
    if (opsDomain !== 'finance') return;
    if (!activeProfile?.id) {
      addToast('Select a business profile before syncing bank feeds.', 'warning');
      return;
    }
    if (leasedLaneSyncing) return;
    setLeasedLaneSyncing(true);
    try {
      const integrationsRes = await (async () => {
        try {
          return await apiClient.get<IntegrationConnectionSummary[]>('/api/v1/integrations', {
            params: { business_profile_id: activeProfile.id, scope: 'business' },
          });
        } catch (error: any) {
          if (Number(error?.response?.status || 0) !== 403) {
            throw error;
          }
          return apiClient.get<IntegrationConnectionSummary[]>('/api/v1/integrations', {
            params: { business_profile_id: activeProfile.id, scope: 'mine' },
          });
        }
      })();

      const rows = Array.isArray(integrationsRes.data) ? integrationsRes.data : [];
      const activeTrueLayerRows = rows.filter((row) => {
        const provider = String(row?.provider || '').toLowerCase();
        const source = String(row?.source || '').toLowerCase();
        const status = String(row?.status || '').toLowerCase();
        const isTrueLayer = provider === 'truelayer' || source === 'truelayer';
        return isTrueLayer && status === 'active';
      });
      if (activeTrueLayerRows.length === 0) {
        addToast('Connect an active TrueLayer bank first.', 'info');
        return;
      }

      const results = await Promise.allSettled(
        activeTrueLayerRows.map((row) =>
          apiClient.post(`/api/v1/integrations/${row.id}/resync`, { month: monthKey })
        )
      );
      const successCount = results.filter((result) => result.status === 'fulfilled').length;
      if (successCount === 0) {
        addToast('Failed to start bank feed sync.', 'error');
        return;
      }
      addToast(
        successCount === activeTrueLayerRows.length
          ? `Bank feed sync started for ${monthKey}.`
          : `Started ${successCount}/${activeTrueLayerRows.length} bank feed sync jobs.`,
        successCount === activeTrueLayerRows.length ? 'success' : 'warning'
      );
      await fetchTasks(true);
    } catch (error) {
      console.warn('Mobile leased lane sync failed', error);
      addToast('Failed to start bank feed sync.', 'error');
    } finally {
      setLeasedLaneSyncing(false);
    }
  };

  const headerTitle = activeProfile?.name || 'Business';
  const workspaceOptions = useMemo(
    () =>
      availableWorkspaceDomains.map((id) => ({
        id,
        label: id === 'engineering' ? 'Engineering' : id === 'growth' ? 'Growth' : 'Finance',
        preview: Boolean(getWorkspace(id)?.is_preview),
      })),
    [availableWorkspaceDomains, getWorkspace]
  );
  const quickValidationFeature = getFeature('quick_validation');
  const quickValidationEnabled = Boolean(quickValidationFeature?.accessible);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(viewModeStorageKey);
      const value = String(raw || '').trim();
      if (value === 'swipe' || value === 'list' || value === 'kanban') {
        setViewMode(value);
      } else {
        setViewMode(opsDomain === 'engineering' || opsDomain === 'growth' ? 'kanban' : 'swipe');
      }
    } catch {
      setViewMode(opsDomain === 'engineering' || opsDomain === 'growth' ? 'kanban' : 'swipe');
    }
  }, [opsDomain, viewModeStorageKey]);

  useEffect(() => {
    try {
      localStorage.setItem(viewModeStorageKey, viewMode);
    } catch {
      // ignore
    }
  }, [viewMode, viewModeStorageKey]);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex-shrink-0 border-b border-border bg-card px-3 pt-3 pb-2">
        <div className="flex items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => setBusinessOpen(true)}
            className="min-w-0 inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold text-foreground shadow-sm"
          >
            <span className="truncate">{headerTitle}</span>
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          </button>

          <button
            type="button"
            onClick={() => setMonthOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold text-foreground shadow-sm"
          >
            {monthLabel(monthKey)}
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          </button>
        </div>

        <div className="mt-2 flex flex-nowrap items-center gap-2 min-w-0 max-[390px]:flex-wrap">
          <MobileSegmentedControl<MobileViewMode>
            value={viewMode}
            onChange={(next) => {
              if (next !== 'list') clearSelection();
              setViewMode(next);
            }}
            items={[
              { value: 'swipe', label: 'Swipe', icon: <Layers className="h-4 w-4" /> },
              { value: 'list', label: 'List', icon: <List className="h-4 w-4" /> },
              { value: 'kanban', label: 'Board', icon: <Columns3 className="h-4 w-4" /> },
            ]}
          />

          <button
            type="button"
            onClick={() => setFiltersOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60"
            aria-label="Open filters"
          >
            <Filter className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => fetchTasks(true)}
            disabled={refreshing}
            className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm font-semibold hover:bg-secondary/60 disabled:opacity-50"
            aria-label="Refresh"
          >
            <RefreshCw className={cn('h-4 w-4', refreshing && 'animate-spin')} />
          </button>

          <div className="ml-auto flex min-w-0 items-center justify-end gap-2 overflow-x-auto whitespace-nowrap pr-1 [-webkit-overflow-scrolling:touch] max-[390px]:basis-full">
            {stats.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setFilters({ ...filters, status: [s.id] })}
                className={cn('inline-flex shrink-0 items-center gap-1 rounded-xl border px-2.5 py-2 text-xs font-bold', s.tone)}
                title={s.id}
              >
                <span className="opacity-80">{s.value}</span>
                <span>{s.label}</span>
              </button>
            ))}
          </div>
        </div>
      </header>

      <main className="flex-1 min-h-0 overflow-hidden">
        {loading ? (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Loading…</div>
        ) : viewMode === 'swipe' ? (
          <div className="flex h-full flex-col overflow-hidden">
            <div className="flex-1 min-h-0 overflow-hidden px-3 py-3 pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+var(--mobile-action-h,88px)+12px)]">
              {currentTask ? (
                <div className="h-full">
                  <SwipeArea
                    task={currentTask}
                    onSwipe={(dir) => handleSwipe(currentTask.id, dir)}
                    onClick={() => navigate(`${basePath}/task/${currentTask.id}`)}
                    allowHorizontalSwipe={quickValidationEnabled}
                  />
                </div>
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                  No pending tasks.
                </div>
              )}
            </div>
          </div>
        ) : viewMode === 'list' ? (
          <div
            className={cn(
              'h-full overflow-y-auto px-3 py-3',
              selectedIds.size > 0
                ? 'pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+var(--mobile-action-h,88px)+12px)]'
                : 'pb-[calc(var(--mobile-tabs-h,4rem)+env(safe-area-inset-bottom)+12px)]'
            )}
          >
            <div className="mb-2 flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  if (selectionMode && selectedIds.size === 0) {
                    setSelectionMode(false);
                  } else {
                    setSelectionMode(true);
                  }
                }}
                className={cn(
                  'rounded-xl border px-3 py-2 text-xs font-bold',
                  selectionMode ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] text-primary' : 'border-border bg-card text-foreground'
                )}
              >
                {selectionMode ? 'Selecting' : 'Select'}
              </button>
              <button
                type="button"
                onClick={selectAllVisible}
                className="rounded-xl border border-border bg-card px-3 py-2 text-xs font-bold text-foreground"
              >
                Select all
              </button>
              {selectedIds.size > 0 ? (
                <button
                  type="button"
                  onClick={clearSelection}
                  className="ml-auto rounded-xl border border-border bg-card px-3 py-2 text-xs font-bold text-muted-foreground"
                >
                  Clear ({selectedIds.size})
                </button>
              ) : null}
            </div>
            <div className="space-y-3">
              {tasks.map((t) => (
                <div key={t.id} className="rounded-2xl border border-border bg-card p-3 shadow-sm">
                  <div className="flex items-start gap-3">
                    {selectionMode ? (
                      <button
                        type="button"
                        onClick={() => toggleSelected(t.id)}
                        className="mt-0.5 inline-flex h-8 w-8 items-center justify-center rounded-xl border border-border bg-card"
                        aria-label={selectedIds.has(t.id) ? 'Deselect' : 'Select'}
                      >
                        {selectedIds.has(t.id) ? (
                          <CheckSquare className="h-5 w-5 text-primary" />
                        ) : (
                          <Square className="h-5 w-5 text-muted-foreground" />
                        )}
                      </button>
                    ) : null}

                    <button
                      type="button"
                      onClick={() => {
                        if (ignoreNextClickRef.current) {
                          ignoreNextClickRef.current = false;
                          return;
                        }
                        if (selectionMode) {
                          toggleSelected(t.id);
                          return;
                        }
                        navigate(`${basePath}/task/${t.id}`);
                      }}
                      onTouchStart={() => startLongPress(t.id)}
                      onTouchEnd={cancelLongPress}
                      onTouchCancel={cancelLongPress}
                      className="min-w-0 flex-1 text-left"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-foreground line-clamp-2">{t.summary}</div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            {String(t.type || '').replaceAll('_', ' ')}
                            {typeof t.amount === 'number' ? ` · ${t.amount}` : ''}
                          </div>
                        </div>
                        <div className="text-xs font-bold text-muted-foreground">
                          {typeof t.confidence === 'number' ? `${Math.round(t.confidence)}%` : '—'}
                        </div>
                      </div>
                      {typeof t.confidence === 'number' ? (
                        <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-muted">
                          <div
                            className={cn(
                              'h-full rounded-full',
                              t.confidence >= 90
                                ? 'bg-green-500'
                                : t.confidence >= 70
                                  ? 'bg-yellow-500'
                                  : t.confidence >= 50
                                    ? 'bg-orange-500'
                                    : 'bg-red-500'
                            )}
                            style={{ width: `${Math.max(0, Math.min(100, t.confidence))}%` }}
                          />
                        </div>
                      ) : null}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="h-full overflow-x-auto overflow-y-hidden">
            <div className="inline-flex h-full w-max gap-3 px-3 py-3">
              {board.lanes.map((lane: any) => (
                <div
                  key={lane.id}
                  className="h-full shrink-0 rounded-3xl border border-border/70 bg-secondary/20 p-3"
                  style={{ width: '85vw', maxWidth: 420 }}
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <span className={cn('h-2 w-2 rounded-full', lane.dot)} />
                      <span className="text-sm font-semibold">{lane.label}</span>
                      <span className="rounded-full bg-card px-2 py-0.5 text-xs font-semibold text-muted-foreground border border-border">
                        {(board.counts as any)[lane.id] || 0}
                      </span>
                    </div>
                    {opsDomain === 'finance' && lane.id === 'leased' ? (
                      <button
                        type="button"
                        onClick={() => void syncLeasedLane()}
                        disabled={leasedLaneSyncing}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:bg-secondary/60 disabled:opacity-50"
                        title={`Sync bank feed tasks for ${monthKey}`}
                        aria-label={`Sync leased lane tasks for ${monthKey}`}
                      >
                        <span className="relative inline-flex h-4 w-4 items-center justify-center">
                          <RefreshCw className={cn('h-4 w-4', leasedLaneSyncing && 'animate-spin')} />
                          <Zap className="absolute h-2.5 w-2.5" />
                        </span>
                      </button>
                    ) : null}
                  </div>
                  <div className="mt-3 h-[calc(100%-36px)] overflow-y-auto pr-1">
                    <div className="space-y-3">
                      {(board.groups as any)[lane.id]?.map((t: Task) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => navigate(`${basePath}/task/${t.id}`)}
                          className="w-full text-left"
                        >
                          <TaskCardMini task={toMini(t)} className="max-w-none w-full" />
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </main>

      {viewMode === 'swipe' ? (
        <MobileActionBar
          variant="fixed"
          disabled={!currentTask}
          onReject={() => currentTask && handleSwipe(currentTask.id, 'left')}
          onSkip={() => currentTask && handleSwipe(currentTask.id, 'up')}
          onContext={() => currentTask && handleSwipe(currentTask.id, 'down')}
          onApprove={() => currentTask && handleSwipe(currentTask.id, 'right')}
        />
      ) : null}

      {viewMode === 'list' && selectedIds.size > 0 ? (
        opsDomain === 'growth' ? (
          <div className="fixed inset-x-0 z-40 bottom-[calc(4rem+env(safe-area-inset-bottom))] border-t border-border bg-card px-3 py-3">
            <div className="mx-auto flex max-w-[520px] items-center gap-2">
              <div className="text-xs font-semibold text-muted-foreground">{selectedIds.size} selected</div>
              <div className="ml-auto flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    const params = new URLSearchParams();
                    params.set('thread', 'task');
                    params.set('taskIds', Array.from(selectedIds).join(','));
                    navigate(`${basePath}/inbox/new?${params.toString()}`);
                  }}
                  className="rounded-xl border border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] px-3 py-2 text-xs font-bold text-primary"
                >
                  Chat
                </button>
                <button
                  type="button"
                  onClick={() => setGrowthMoveOpen(true)}
                  disabled={growthSelected.leads.length === 0}
                  className="rounded-xl border border-border bg-secondary/20 px-3 py-2 text-xs font-bold text-foreground disabled:opacity-40"
                >
                  Move Stage
                </button>
                <button
                  type="button"
                  onClick={bulkDismissSignals}
                  disabled={growthSelected.signals.length === 0}
                  className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-bold text-red-700 disabled:opacity-40"
                >
                  Dismiss
                </button>
              </div>
            </div>
          </div>
        ) : (
          <MobileActionBar
            variant="fixed"
            disabled={selectedIds.size === 0}
            onReject={bulkReject}
            onApprove={bulkApprove}
            onSkip={clearSelection}
            onContext={() => {
              const params = new URLSearchParams();
              params.set('thread', 'task');
              params.set('taskIds', Array.from(selectedIds).join(','));
              navigate(`${basePath}/inbox/new?${params.toString()}`);
            }}
          />
        )
      ) : null}

      <AnimatePresence>
        {opsDomain === 'growth' && growthMoveOpen ? (
          <>
            <motion.div
              key="growth-move-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-50 bg-black/20"
              onClick={() => setGrowthMoveOpen(false)}
            />
            <motion.div
              key="growth-move-sheet"
              initial={{ y: 40, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 40, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="fixed inset-x-0 bottom-0 z-[60] overflow-hidden rounded-t-3xl border border-border bg-card shadow-2xl pb-[calc(env(safe-area-inset-bottom)+12px)]"
            >
              <div className="flex items-center justify-between border-b border-border px-4 py-4">
                <div>
                  <div className="text-sm font-bold">Move Leads</div>
                  <div className="text-xs text-muted-foreground">Choose a pipeline stage</div>
                </div>
                <button
                  type="button"
                  onClick={() => setGrowthMoveOpen(false)}
                  className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="max-h-[60dvh] overflow-y-auto px-3 py-3">
                <div className="space-y-2">
                  {growthStageOptions.map((opt) => (
                    <button
                      key={opt.stage}
                      type="button"
                      onClick={() => bulkMoveLeadsToStage(opt.stage)}
                      className="w-full rounded-2xl border border-border bg-card px-4 py-3 text-left hover:bg-secondary/40"
                    >
                      <div className="text-sm font-semibold">{opt.label}</div>
                      <div className="text-xs text-muted-foreground">{opt.stage}</div>
                    </button>
                  ))}
                </div>
              </div>
            </motion.div>
          </>
        ) : null}
      </AnimatePresence>

      <MobileFilterSheet
        open={filtersOpen}
        onClose={() => setFiltersOpen(false)}
        value={filters}
        onChange={setFilters}
      />

      {/* Business popover sheet */}
      <AnimatePresence>
        {businessOpen ? (
          <>
            <motion.div
              key="business-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-50 bg-black/20"
              onClick={() => setBusinessOpen(false)}
            />
            <motion.div
              key="business-sheet"
              initial={{ y: 40, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 40, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="fixed inset-x-0 bottom-0 z-[60] overflow-hidden rounded-t-3xl border border-border bg-card shadow-2xl pb-[calc(env(safe-area-inset-bottom)+12px)]"
            >
              <div className="flex items-center justify-between border-b border-border px-4 py-4">
                <div className="flex items-center gap-2">
                  <Building2 className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <div className="text-sm font-bold">Business</div>
                    <div className="text-xs text-muted-foreground">Switch company and workspace</div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setBusinessOpen(false)}
                  className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="max-h-[65dvh] overflow-y-auto px-3 py-3 space-y-2">
                {profiles.map((p) => {
                  const isActive = activeProfile?.id === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        setActiveProfile(p);
                        setBusinessOpen(false);
                      }}
                      className={cn(
                        'w-full rounded-xl border px-3 py-2.5 text-left transition-colors',
                        isActive
                          ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]'
                          : 'border-border bg-card hover:bg-secondary/60'
                      )}
                    >
                      <div className="flex items-center justify-between">
                        <div className="min-w-0">
                          <div className="truncate text-sm font-semibold">{p.name || 'Business'}</div>
                          <div className="truncate text-xs text-muted-foreground">{p.industry || 'Profile'}</div>
                        </div>
                        {isActive ? <Check className="h-4 w-4 text-primary shrink-0" /> : null}
                      </div>
                    </button>
                  );
                })}

                <div className="rounded-2xl border border-border bg-secondary/20 p-3">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                    Ops workspace
                  </div>
                  <div
                    className={cn(
                      'mt-2 grid gap-2',
                      workspaceOptions.length <= 1
                        ? 'grid-cols-1'
                        : workspaceOptions.length === 2
                          ? 'grid-cols-2'
                          : 'grid-cols-3'
                    )}
                  >
                    {workspaceOptions.map(({ id, label, preview }) => {
                      const active = opsDomain === id;
                      const rootPrefix = basePath.startsWith('/mobile/') ? '/mobile' : '/ops';
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => {
                            setBusinessOpen(false);
                            navigate(`${rootPrefix}/${id as OpsWorkspace}`);
                          }}
                          className={cn(
                            'rounded-xl border px-2 py-2 text-xs font-bold transition-colors',
                            active
                              ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] text-foreground'
                              : 'border-border bg-card hover:bg-secondary/60 text-muted-foreground'
                          )}
                        >
                          <span className="inline-flex items-center gap-1.5">
                            <span>{label}</span>
                            {preview ? (
                              <Badge
                                variant="secondary"
                                className="border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                              >
                                Preview
                              </Badge>
                            ) : null}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                  <div className="mt-2 text-[11px] text-muted-foreground">
                    Workspace is part of the company switcher.
                  </div>
                </div>
              </div>
            </motion.div>
          </>
        ) : null}
      </AnimatePresence>

      {/* Month picker sheet */}
      <AnimatePresence>
        {monthOpen ? (
          <>
            <motion.div
              key="month-backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-50 bg-black/20"
              onClick={() => setMonthOpen(false)}
            />
            <motion.div
              key="month-sheet"
              initial={{ y: 40, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: 40, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 320, damping: 32 }}
              className="fixed inset-x-0 bottom-0 z-[60] overflow-hidden rounded-t-3xl border border-border bg-card shadow-2xl pb-[calc(env(safe-area-inset-bottom)+12px)]"
            >
              <div className="flex items-center justify-between border-b border-border px-4 py-4">
                <div>
                  <div className="text-sm font-bold">Month</div>
                  <div className="text-xs text-muted-foreground">{monthLabel(monthKey)}</div>
                </div>
                <button
                  type="button"
                  onClick={() => setMonthOpen(false)}
                  className="rounded-xl border border-border bg-card p-2 hover:bg-secondary/60"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="px-3 py-3">
                <div className="grid grid-cols-3 gap-2">
                  {Array.from({ length: 12 }).map((_, idx) => {
                    const m = idx + 1;
                    const d = new Date(monthScope.year, idx, 1);
                    const label = d.toLocaleString(undefined, { month: 'short' });
                    const active = monthScope.month === m;
                    return (
                      <button
                        key={m}
                        type="button"
                        onClick={() => {
                          setMonthScope({ year: monthScope.year, month: m });
                          setMonthOpen(false);
                        }}
                        className={cn(
                          'rounded-xl border px-2 py-3 text-xs font-bold transition-colors',
                          active
                            ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] text-foreground'
                            : 'border-border bg-card hover:bg-secondary/60 text-muted-foreground'
                        )}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
              </div>
            </motion.div>
          </>
        ) : null}
      </AnimatePresence>
    </div>
  );
}
